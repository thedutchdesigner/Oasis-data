"""Builds the Oasis map packs from the weekly OpenStreetMap planet file.

Usage: build_packs.py categories.json WORK_DIR OUT_DIR [extract.osm.pbf]
Writes OUT_DIR/cells/<lat>_<lon>.bin (raw-deflate JSON {"v":1,"c":{category:[[id,lat_e5,lon_e5,
name,tags,edited_day],...]}}) and OUT_DIR/index.json ({"v":1,"built":ISO,"cells":{cell:bytes}}).

The planet (~95 GB) comes from the OpenStreetMap Foundation's public copy on Amazon S3 and is
streamed through osmium, never stored: a runner's disk is too small for it. It is read three
times, because the file lists points first, then ways, then relations:
  1. everything that could belong to a category (tags only),
  2. the points of the ways that do, and the ways that make up relations,
  3. the points of those last ways.
With a local extract as fourth argument the same steps run on that file (for testing); the
check that well-known cities have data is then skipped.

The app reads a square that isn't in index.json as "nothing here", so anything that goes wrong
must stop the build: a half-finished pack is never published.
"""
import array, collections, datetime, gzip, json, math, os, re, subprocess, sys, zlib
import numpy as np
import osmium
import boutiques

BUCKET, REGION = "s3://osm-planet-eu-central-1", "eu-central-1"
# Listed in every square, even when empty: the app reads a square without them as one from
# before they were added, and downloads it again (`alwaysListed` in Models.swift).
ALWAYS_LISTED = ["walks", "overnight", "indoorplay", "zoo", "minigolf", "toylibrary", "farmshops",
                 "bikeparking", "ebikecharging", "biketracks", "bikerental", "bikeshops", "foodsharing",
                 "campservice", "fuel", "boutiques", "indieshops", "paidsights"]
# Tags too common to search the planet by when the filter has another one.
COMMON = {("natural", "tree"), ("type", "route")}
# Squares that must have drinking water, or something is badly wrong: Zurich, Amsterdam, London,
# New York, San Francisco, São Paulo, Nairobi, Delhi, Tokyo, Sydney.
MUST_HAVE_WATER = ["47_8", "52_4", "51_-1", "40_-74", "37_-123", "-24_-47", "-2_36", "28_77", "35_139", "-34_151"]
SHARDS = 256
# Enough points to find the middle of an outline.
MAX_POINTS, MAX_MEMBERS = 16, 64
# Inscriptions and descriptions can be very long; the app shows at most 300 characters.
MAX_TAG = 320
# A photo on Wikimedia Commons that was taken at a viewpoint or beach, by place id (find_photos.py).
PHOTOS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "photos.tsv.gz")
WITH_PHOTO = {"viewpoint", "swim"}
# There are hundreds of thousands of trails, some with thousands of ways: a few spread along the
# route are enough for its middle, and keep the build within the runner's memory.
MAX_TRAIL_MEMBERS = 8
# Places that say how big they are: their outline is measured and kept, in square metres, as this tag
# (`PlaceSize` in the app). An outline that can't be measured has no tag, never a guess.
SIZED, AREA_TAG = {"playgrounds", "parks"}, "wf:area"
# Enough points to measure an outline, and each of the lines that together make up a big one.
MAX_OUTLINE, MAX_RING_LINES = 400, 200
# Narrowed down further than a filter can (boutiques.py). "boutiques" is what app versions up to 207 read, which
# give every one of them a T-shirt: only clothes. "indieshops" has every kind, for versions that tell them apart.
BOUTIQUES = {"boutiques": {boutiques.FASHION, boutiques.VINTAGE},
             "indieshops": {boutiques.FASHION, boutiques.VINTAGE, boutiques.JEWELLERY, boutiques.SHOES, boutiques.HOME}}

COND = re.compile(r'\[(!?)"([^"]+)"(?:(=|!=|~|!~)"([^"]*)"(,i)?)?\]')

def parse(text):
    if COND.sub("", text):
        raise SystemExit(f"can't read filter {text}")
    conds = []
    for neg, k, op, v, ci in COND.findall(text):
        if neg:
            conds.append(("absent", k, None))
        elif not op:
            conds.append(("has", k, None))
        elif op in ("~", "!~"):
            conds.append((op, k, re.compile(v, re.I if ci else 0)))
        else:
            conds.append((op, k, v))
    return conds

def matches(conds, tags):
    for op, k, v in conds:
        t = tags.get(k)
        if op == "has" and t is None: return False
        if op == "absent" and t is not None: return False
        if op == "=" and t != v: return False
        if op == "!=" and t == v: return False
        if op == "~" and (t is None or not v.search(t)): return False
        if op == "!~" and t is not None and v.search(t): return False
    return True

def lead(conds):
    """The condition to search the planet by: the first one that asks for a tag."""
    wanted = [c for c in conds if c[0] in ("=", "has", "~")]
    if not wanted:
        raise SystemExit(f"filter without a tag to look for: {conds}")
    return next((c for c in wanted if (c[1], c[2]) not in COMMON), wanted[0])

class Rules:
    def __init__(self, config):
        self.kept = set(config["kept"])
        self.by_key = collections.defaultdict(list)
        self.searches = set()
        with gzip.open(PHOTOS, "rt", encoding="utf8") as lines:
            self.photos = dict(line.rstrip("\n").split("\t", 1) for line in lines)
        for number, (cat, filters) in enumerate(config["categories"].items()):
            for conds in map(parse, filters):
                op, key, value = lead(conds)
                self.by_key[key].append((number, cat, conds))
                self.searches.add(f"nwr/{key}={value}" if op == "=" else f"nwr/{key}")

    def categories(self, tags):
        found = {}
        for key in tags:
            for number, cat, conds in self.by_key.get(key, ()):
                if number not in found and matches(conds, tags) and (cat not in BOUTIQUES or boutiques.kind(tags) in BOUTIQUES[cat]):
                    found[number] = cat
        return [found[n] for n in sorted(found)]

    def row(self, oid, osm, cats, tags):
        day = int(osm.timestamp.timestamp() // 86400) if osm.timestamp else 0
        kept = {k: v[:MAX_TAG] for k, v in tags.items() if k in self.kept}
        if BOUTIQUES.keys() & set(cats):
            kept.update({k: v[:MAX_TAG] for k, v in boutiques.details(tags).items()})
        if oid in self.photos and WITH_PHOTO & set(cats):
            kept["oasis:photo"] = self.photos[oid]
        return [cats, oid, tags.get("name", ""), kept, day]

def planet():
    listing = subprocess.run(["aws", "s3", "ls", "--no-sign-request", "--region", REGION, "--recursive", BUCKET + "/planet/pbf/"],
                             check=True, capture_output=True, text=True).stdout.split("\n")
    files = [line.split()[-1] for line in listing if re.search(r"/planet-\d{6}\.osm\.pbf$", line)]
    return f"{BUCKET}/{max(files, key=lambda f: f.rsplit('-', 1)[-1])}"

def stream(source, args, ok=(0,)):
    """Runs osmium on the source without storing it. Fails if either side does."""
    print(datetime.datetime.now().strftime("%H:%M:%S"), "osmium", args[0], source, flush=True)
    if source.startswith("s3://"):
        reader = subprocess.Popen(["aws", "s3", "cp", "--no-sign-request", "--region", REGION, "--only-show-errors", source, "-"],
                                  stdout=subprocess.PIPE)
    else:
        reader = subprocess.Popen(["cat", source], stdout=subprocess.PIPE)
    tool = subprocess.run(["osmium", *args], stdin=reader.stdout)
    reader.stdout.close()
    if reader.wait() != 0 or tool.returncode not in ok:
        raise SystemExit(f"osmium {args[0]} failed (download {reader.returncode}, osmium {tool.returncode})")

def sample(items, limit):
    if len(items) <= limit:
        return items
    return [items[i * len(items) // limit] for i in range(limit)]

def sample_line(items, limit):
    """Like sample, but keeps both ends, so that lines still meet."""
    if len(items) <= limit:
        return items
    return [items[i * (len(items) - 1) // (limit - 1)] for i in range(limit)]

class Matches(osmium.SimpleHandler):
    """Pass 1: sorts candidates into places with a position (points) and without (ways, relations)."""
    def __init__(self, rules, points, ways, relations):
        super().__init__()
        self.rules, self.points, self.ways, self.relations = rules, points, ways, relations
        self.way_refs, self.way_sizes = array.array("q"), array.array("i")
        # The whole outlines of the ways to measure, and which ways those are.
        self.outline_refs, self.outline_sizes, self.outline_ways = array.array("q"), array.array("i"), array.array("i")
        self.relation_ways, self.relation_nodes, self.ring_ways = set(), set(), set()
        self.count = collections.Counter()

    def node(self, n):
        tags = dict(n.tags)
        cats = self.rules.categories(tags)
        if cats and n.location.valid():
            self.points.add(n.location.lat, n.location.lon, self.rules.row(f"node-{n.id}", n, cats, tags))
            self.count["points"] += 1

    def way(self, w):
        tags = dict(w.tags)
        cats = self.rules.categories(tags)
        if cats:
            whole = [nd.ref for nd in w.nodes]
            if len(whole) > 3 and whole[0] == whole[-1] and SIZED.intersection(cats):
                outline = sample(whole[:-1], MAX_OUTLINE)
                self.outline_refs.extend(outline)
                self.outline_sizes.append(len(outline))
                self.outline_ways.append(len(self.way_sizes))
            refs = sample(whole, MAX_POINTS)
            self.way_refs.extend(refs)
            self.way_sizes.append(len(refs))
            self.ways.write(json.dumps(self.rules.row(f"way-{w.id}", w, cats, tags), ensure_ascii=False) + "\n")
            self.count["ways"] += 1

    def relation(self, r):
        tags = dict(r.tags)
        cats = self.rules.categories(tags)
        if not cats:
            return
        members = [(m.type, m.ref) for m in r.members if m.role != "inner"]
        limit = MAX_TRAIL_MEMBERS if cats == ["walks"] else MAX_MEMBERS
        ways = sample([ref for kind, ref in members if kind == "w"], limit)
        nodes = [] if ways else sample([ref for kind, ref in members if kind == "n"], limit)
        rings = [[ref for kind, ref in members if kind == "w"], [m.ref for m in r.members if m.type == "w" and m.role == "inner"]]
        if not SIZED.intersection(cats) or not rings[0] or sum(map(len, rings)) > MAX_RING_LINES:
            rings = None
        else:
            self.ring_ways.update(*rings)
        self.relation_ways.update(ways)
        self.relation_nodes.update(nodes)
        self.relations.write(json.dumps([self.rules.row(f"relation-{r.id}", r, cats, tags), ways, nodes, rings], ensure_ascii=False) + "\n")
        self.count["relations"] += 1

class Shapes(osmium.SimpleHandler):
    """Passes 2 and 3: positions of points, and the points of ways that make up relations."""
    def __init__(self, ring_ways=()):
        super().__init__()
        self.ids, self.lats, self.lons = array.array("q"), array.array("i"), array.array("i")
        self.ring_ways = ring_ways
        self.member_ways, self.ring_lines = {}, {}

    def node(self, n):
        if n.location.valid():
            self.ids.append(n.id)
            self.lats.append(round(n.location.lat * 1e7))
            self.lons.append(round(n.location.lon * 1e7))

    def way(self, w):
        refs = [nd.ref for nd in w.nodes]
        self.member_ways[w.id] = array.array("q", sample(refs, MAX_POINTS))
        if w.id in self.ring_ways:
            self.ring_lines[w.id] = array.array("q", sample_line(refs, MAX_OUTLINE))

    def positions(self):
        ids = np.frombuffer(self.ids, dtype=np.int64) if self.ids else np.empty(0, np.int64)
        lats = np.frombuffer(self.lats, dtype=np.int32) if self.lats else np.empty(0, np.int32)
        lons = np.frombuffer(self.lons, dtype=np.int32) if self.lons else np.empty(0, np.int32)
        if len(ids) > 1 and not (ids[1:] > ids[:-1]).all():
            order = np.argsort(ids, kind="stable")
            ids, lats, lons = ids[order], lats[order], lons[order]
        return ids, lats, lons

def centres(positions, refs, sizes):
    """The average position of each group of points; NaN when none are known."""
    ids, lats, lons = positions
    groups = np.repeat(np.arange(len(sizes)), sizes)
    if not len(ids) or not len(refs):
        return np.full(len(sizes), np.nan), np.full(len(sizes), np.nan)
    at = np.minimum(np.searchsorted(ids, refs), len(ids) - 1)
    known = ids[at] == refs
    groups, at = groups[known], at[known]
    with np.errstate(invalid="ignore", divide="ignore"):
        n = np.bincount(groups, minlength=len(sizes))
        lat = np.bincount(groups, weights=lats[at], minlength=len(sizes)) / n / 1e7
        lon = np.bincount(groups, weights=lons[at], minlength=len(sizes)) / n / 1e7
    return lat, lon

def areas(positions, refs, sizes):
    """The size in square metres of each closed outline (its first point isn't repeated at the end).
    NaN when one of its points isn't known."""
    ids, lats, lons = positions
    if not len(ids) or not len(refs):
        return np.full(len(sizes), np.nan)
    groups, starts = np.repeat(np.arange(len(sizes)), sizes), np.cumsum(sizes) - sizes
    at = np.minimum(np.searchsorted(ids, refs), len(ids) - 1)
    unknown = np.bincount(groups, weights=ids[at] != refs, minlength=len(sizes)) > 0
    # Metres from the outline's first point: flat is exact enough for anything the size of a park.
    metres = math.radians(6_371_008.8) / 1e7  # per ten-millionth of a degree
    lat, lon = lats[at].astype(np.float64), lons[at].astype(np.float64)
    first = np.repeat(starts, sizes)
    y = (lat - lat[first]) * metres
    x = (lon - lon[first]) * metres * np.cos(np.radians(lat[first] / 1e7))
    after = np.arange(1, len(refs) + 1)
    after[starts + sizes - 1] = starts
    area = np.abs(np.bincount(groups, weights=x * y[after] - x[after] * y, minlength=len(sizes))) / 2
    area[unknown] = np.nan
    return area

def many_areas(positions, refs, sizes, step=500_000):
    """`areas`, some outlines at a time: there are tens of millions of points."""
    ends = np.concatenate([[0], np.cumsum(sizes, dtype=np.int64)])
    return np.concatenate([areas(positions, refs[ends[i]:ends[min(i + step, len(sizes))]], sizes[i:i + step])
                           for i in range(0, len(sizes), step)] or [np.empty(0)])

def join_rings(lines):
    """Lines that together go round, as closed outlines. None when they don't all close."""
    if any(line is None or len(line) < 2 for line in lines):
        return None
    left, rings = [list(line) for line in lines], []
    while left:
        ring = left.pop()
        while ring[0] != ring[-1]:
            i = next((i for i, line in enumerate(left) if ring[-1] in (line[0], line[-1])), None)
            if i is None:
                return None
            line = left.pop(i)
            ring += (line if line[0] == ring[-1] else line[::-1])[1:]
        if len(ring) < 4:
            return None
        rings.append(ring[:-1])
    return rings

def relation_area(positions, lines, outer, inner):
    """The size of a place drawn as several lines, without its holes. NaN when it can't be measured."""
    rings, holes = join_rings([lines.get(w) for w in outer]), join_rings([lines.get(w) for w in inner])
    if not rings or holes is None:
        return math.nan
    size = areas(positions, np.array(sum(rings + holes, []), dtype=np.int64), np.array([len(r) for r in rings + holes]))
    return size[:len(rings)].sum() - size[len(rings):].sum()

def with_area(row, area):
    if area >= 1:  # not for NaN either
        row[3][AREA_TAG] = str(round(area))
    return row

class Shards:
    """Places on disk, split so that each part fits in memory when the squares are written."""
    def __init__(self, folder):
        os.makedirs(folder, exist_ok=True)
        self.paths = [os.path.join(folder, f"{i}.ndjson") for i in range(SHARDS)]
        self.files = [open(p, "w") for p in self.paths]

    def add(self, lat, lon, row):
        y, x = math.floor(lat), math.floor(lon)
        self.files[(y * 361 + x) % SHARDS].write(
            json.dumps([f"{y}_{x}", round(lat * 1e5), round(lon * 1e5), row], ensure_ascii=False, separators=(",", ":")) + "\n")

    def close(self):
        for f in self.files:
            f.close()

def write_ids(path, nodes, ways=()):
    with open(path, "w") as fh:
        for start in range(0, len(nodes), 1_000_000):
            fh.write("".join(f"n{i}\n" for i in nodes[start:start + 1_000_000].tolist()))
        fh.writelines(f"w{i}\n" for i in ways)

def write_squares(shards, out):
    os.makedirs(os.path.join(out, "cells"), exist_ok=True)
    index, totals, watered = {}, collections.Counter(), set()
    for path in shards.paths:
        squares = collections.defaultdict(lambda: collections.defaultdict(list))
        with open(path) as fh:
            for line in fh:
                square, lat, lon, (cats, oid, name, tags, day) = json.loads(line)
                for cat in cats:
                    squares[square][cat].append([oid, lat, lon, name, tags, day])
                    totals[cat] += 1
        os.remove(path)
        for square, cats in squares.items():
            for cat in ALWAYS_LISTED:
                cats[cat]  # a defaultdict: adds an empty list when missing
            body = json.dumps({"v": 1, "c": cats}, ensure_ascii=False, separators=(",", ":")).encode()
            c = zlib.compressobj(9, zlib.DEFLATED, -15)
            blob = c.compress(body) + c.flush()
            with open(os.path.join(out, "cells", square + ".bin"), "wb") as fh:
                fh.write(blob)
            index[square] = len(blob)
            if cats.get("water"):
                watered.add(square)
    return index, totals, watered

def main():
    config, work, out = json.load(open(sys.argv[1])), sys.argv[2], sys.argv[3]
    source = sys.argv[4] if len(sys.argv) > 4 else planet()
    is_planet = source.startswith("s3://")
    os.makedirs(work, exist_ok=True)
    inside = lambda name: os.path.join(work, name)
    rules, shards = Rules(config), Shards(inside("shards"))

    stream(source, ["tags-filter", "-R", "-F", "pbf", "--overwrite", "-o", inside("matches.osm.pbf"), "-", *sorted(rules.searches)])
    with open(inside("ways.ndjson"), "w") as ways, open(inside("relations.ndjson"), "w") as relations:
        found = Matches(rules, shards, ways, relations)
        found.apply_file(inside("matches.osm.pbf"))
    os.remove(inside("matches.osm.pbf"))
    print(dict(found.count), flush=True)

    # Pass 2. osmium answers 1 when some ids don't exist (deleted points): that's fine.
    way_refs = np.frombuffer(found.way_refs, dtype=np.int64) if found.way_refs else np.empty(0, np.int64)
    way_sizes = np.frombuffer(found.way_sizes, dtype=np.int32) if found.way_sizes else np.empty(0, np.int32)
    outline_refs = np.frombuffer(found.outline_refs, dtype=np.int64) if found.outline_refs else np.empty(0, np.int64)
    outline_sizes = np.frombuffer(found.outline_sizes, dtype=np.int32) if found.outline_sizes else np.empty(0, np.int32)
    needed = np.union1d(np.union1d(way_refs, outline_refs), np.fromiter(found.relation_nodes, np.int64, len(found.relation_nodes)))
    write_ids(inside("ids.txt"), needed, sorted(found.relation_ways | found.ring_ways))
    del needed
    stream(source, ["getid", "-F", "pbf", "--overwrite", "-i", inside("ids.txt"), "-o", inside("shapes.osm.pbf"), "-"], ok=(0, 1))
    shapes = Shapes(found.ring_ways)
    shapes.apply_file(inside("shapes.osm.pbf"))
    positions = shapes.positions()
    lat, lon = centres(positions, way_refs, way_sizes)
    area = np.full(len(way_sizes), np.nan)
    area[np.frombuffer(found.outline_ways, dtype=np.int32) if found.outline_ways else []] = many_areas(positions, outline_refs, outline_sizes)
    del outline_refs
    measured = collections.Counter(ways=int((area >= 1).sum()))
    lost = collections.Counter()
    with open(inside("ways.ndjson")) as fh:
        for i, line in enumerate(fh):
            if math.isnan(lat[i]):
                lost["ways"] += 1
            else:
                shards.add(lat[i], lon[i], with_area(json.loads(line), area[i]))
    del lat, lon, area

    # Pass 3.
    member_refs = np.unique(np.fromiter((r for lines in (shapes.member_ways, shapes.ring_lines)
                                         for refs in lines.values() for r in refs), np.int64))
    write_ids(inside("ids.txt"), member_refs)
    if len(member_refs):
        stream(source, ["getid", "-F", "pbf", "--overwrite", "-i", inside("ids.txt"), "-o", inside("members.osm.pbf"), "-"], ok=(0, 1))
        corners = Shapes()
        corners.apply_file(inside("members.osm.pbf"))
        corner_positions = corners.positions()
    else:
        corner_positions = positions
    with open(inside("relations.ndjson")) as fh:
        for line in fh:
            row, ways, nodes, rings = json.loads(line)
            if rings:
                with_area(row, relation_area(corner_positions, shapes.ring_lines, *rings))
                measured["relations"] += AREA_TAG in row[3]
            refs = np.array(nodes or [r for w in ways for r in shapes.member_ways.get(w, ())], dtype=np.int64)
            lat, lon = centres(positions if nodes else corner_positions, refs, np.array([len(refs)]))
            if math.isnan(lat[0]):
                lost["relations"] += 1
            else:
                shards.add(lat[0], lon[0], row)
    shards.close()

    index, totals, watered = write_squares(shards, out)
    print("without a position:", dict(lost))
    print("measured:", dict(measured))
    for cat, n in totals.most_common():
        print(f"{cat:12} {n:>10}")
    biggest = sorted(index.items(), key=lambda kv: -kv[1])[:10]
    print(len(index), "squares,", sum(index.values()) // 1_000_000, "MB, biggest:", biggest, flush=True)
    if is_planet:
        missing = [s for s in MUST_HAVE_WATER if s not in watered]
        empty = [c for c in config["categories"] if not totals[c]]
        if missing or empty or len(index) < 10_000:
            raise SystemExit(f"not publishing: no water in {missing}, nothing for {empty}, {len(index)} squares")
        if lost["ways"] > found.count["ways"] * 0.01:
            raise SystemExit(f"not publishing: {lost['ways']} ways without a position")
        if biggest[0][1] > 95_000_000:
            raise SystemExit("not publishing: a square is too big for GitHub")
    built = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    with open(os.path.join(out, "index.json"), "w") as fh:
        json.dump({"v": 1, "built": built, "source": os.path.basename(source),
                   "categories": sorted(config["categories"]), "cells": index}, fh, separators=(",", ":"))

if __name__ == "__main__":
    main()
