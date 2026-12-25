"""Builds the lines of every walk and hike in the world from the weekly OpenStreetMap planet file.

Usage: build_trails.py WORK_DIR OUT_DIR [extract.osm.pbf]
Writes OUT_DIR/lines/<n>.bin for n = 0…4095. Each holds the routes whose relation id leaves n
when divided by 4096: raw-deflate JSON {"v":1,"r":{"<relation id>":["<polyline>",...]}}, with the
lines in the usual encoded polyline format (5 decimals). OUT_DIR/index.json describes the build.

The app opens one walk at a time, so it needs one small file, wherever in the world the walk is.

The planet (~95 GB) holds points, then ways, then relations. A route is a relation made of ways
made of points, so the file is read back to front in three parts, each part once and never stored:
the relations say which ways are needed, and those say which points.
With a local extract as third argument the same steps run on that file (for testing).
"""
import array, collections, concurrent.futures, datetime, json, os, re, struct, subprocess, sys, time, urllib.request, zlib
import numpy as np
import osmium
import shapely

BUCKET = "https://osm-planet-eu-central-1.s3.eu-central-1.amazonaws.com"
FILES = 4096
# The same routes as the app's "walks" category (see categories.json).
KINDS = {"hiking", "foot", "historic", "walking"}
# Side trips and variants: left out, unless a route has nothing else.
SIDE_ROLES = {"alternative", "alternate", "excursion", "approach", "connection"}
# How far a simplified line may be from the real one: about 4 metres.
TOLERANCE = 0.00004
CHUNK, AHEAD = 32 << 20, 6
# Boxes (south, west, north, east) that must have routes, or something is badly wrong.
MUST_HAVE = {"Netherlands": (51, 4, 53, 6), "Switzerland": (46, 7, 47, 9), "California": (36, -123, 39, -119),
             "Brazil": (-24, -47, -22, -42), "South Africa": (-35, 18, -33, 20), "Japan": (35, 138, 36, 140),
             "Australia": (-38, 144, -33, 152)}

# MARK: Reading parts of the planet

class Planet:
    """The newest planet file, readable from any place in it."""
    def __init__(self):
        year = datetime.date.today().year
        names = []
        for y in (year, year - 1):
            with urllib.request.urlopen(f"{BUCKET}/?list-type=2&prefix=planet/pbf/{y}/", timeout=60) as r:
                names += re.findall(r"<Key>(planet/pbf/\d+/planet-\d{6}\.osm\.pbf)</Key>.*?<Size>(\d+)</Size>", r.read().decode())
        key, size = max(names, key=lambda n: n[0].rsplit("-", 1)[-1])
        self.url, self.size, self.name = f"{BUCKET}/{key}", int(size), key.rsplit("/", 1)[-1]
        first = self.read(0, 1 << 16)
        self.header = first[:self.block_end(first, 0)]
        self.relations = self.find(2)
        self.ways = self.find(1, self.relations)

    def read(self, start, end):
        end = min(end, self.size)
        for attempt in range(6):
            try:
                request = urllib.request.Request(self.url, headers={"Range": f"bytes={start}-{end - 1}"})
                with urllib.request.urlopen(request, timeout=120) as r:
                    data = r.read()
                if len(data) == end - start:
                    return data
            except OSError as error:
                print("retrying:", error, flush=True)
            time.sleep(2 ** attempt)
        raise SystemExit(f"could not read {self.url} at {start}")

    @staticmethod
    def block_end(data, at):
        """Where the file block starting at `at` ends: a length, a header with the data's size, the data."""
        length = struct.unpack(">I", data[at:at + 4])[0]
        size = next(value for field, value in fields(data[at + 4:at + 4 + length]) if field == 3)
        return at + 4 + length + size

    def block(self, near):
        """The first whole block after a position: where it starts, and what it holds (0 points, 1 ways, 2 relations)."""
        span = 1 << 18
        while span <= 1 << 28:
            data = self.read(near, near + span)
            at = data.find(b"\x0a\x07OSMData")
            if at >= 4 and at + 64 < len(data) and (end := self.block_end(data, at - 4)) <= len(data):
                length = struct.unpack(">I", data[at - 4:at])[0]
                return near + at - 4, kind(data[at + length:end])
            span *= 4
        raise SystemExit("no block found")

    def find(self, wanted, high=None):
        """Where the ways or relations begin."""
        low, high = 0, high or self.size - (1 << 20)
        while high - low > 1 << 20:
            middle = (low + high) // 2
            if self.block(middle)[1] >= wanted: high = middle
            else: low = middle
        # From here on a few blocks of the previous kind can still follow: harmless.
        return self.block(low)[0]

    def part(self, start, end):
        """A part of the file as a stream of its own, downloading a few pieces ahead."""
        yield self.header
        with concurrent.futures.ThreadPoolExecutor(AHEAD) as pool:
            waiting, at = collections.deque(), start
            while at < end or waiting:
                while at < end and len(waiting) < AHEAD:
                    waiting.append(pool.submit(self.read, at, min(at + CHUNK, end)))
                    at += CHUNK
                yield waiting.popleft().result()

def fields(data):
    """The fields of a protocol buffer message."""
    def number(i):
        value = shift = 0
        while True:
            value |= (data[i] & 127) << shift
            shift += 7
            i += 1
            if data[i - 1] < 128: return value, i
    i = 0
    while i < len(data):
        tag, i = number(i)
        if tag & 7 == 0:
            value, i = number(i)
        elif tag & 7 == 2:
            length, i = number(i)
            value, i = data[i:i + length], i + length
        else:
            size = 8 if tag & 7 == 1 else 4
            value, i = data[i:i + size], i + size
        yield tag >> 3, value

def kind(blob):
    parts = dict(fields(blob))
    data = parts[1] if 1 in parts else zlib.decompress(parts[3])
    for field, group in fields(data):
        if field == 2:
            for inner, _ in fields(group):
                return {1: 0, 2: 0, 3: 1, 4: 2}[inner]
    raise SystemExit("empty block")

def osmium_on(pieces, args, ok=(0,)):
    """Feeds pieces of a file to osmium. Fails if either side does."""
    print(datetime.datetime.now().strftime("%H:%M:%S"), "osmium", args[0], flush=True)
    tool = subprocess.Popen(["osmium", *args], stdin=subprocess.PIPE)
    try:
        for piece in pieces:
            tool.stdin.write(piece)
        tool.stdin.close()
    except BrokenPipeError:
        pass
    if tool.wait() not in ok:
        raise SystemExit(f"osmium {args[0]} failed ({tool.returncode})")

# MARK: Routes

def read_routes(path):
    """Relation id → its ways in order, for every named route, with parts that are routes themselves filled in."""
    members, named = {}, []
    for r in osmium.FileProcessor(path, osmium.osm.RELATION):
        if r.tags.get("route") not in KINDS:
            continue
        members[r.id] = [(m.type, m.ref, m.role.strip()) for m in r.members if m.type in "wr"]
        if r.tags.get("type") == "route" and ("name" in r.tags or r.tags.get("educational") == "yes"):
            named.append(r.id)

    def ways(rid, seen):
        out = []
        for kind_, ref, role in members.get(rid, ()):
            if kind_ == "w":
                out.append((ref, role in SIDE_ROLES))
            elif ref not in seen:
                out += [(w, side or role in SIDE_ROLES) for w, side in ways(ref, seen | {ref})]
        return out

    routes = {}
    for rid in named:
        found = ways(rid, {rid})
        if found:
            routes[rid] = array.array("q", [w for w, side in found if not side] or [w for w, _ in found])
    return routes, len(named)

def simplify(starts, lats, lons):
    """Drops the points a line doesn't need. `starts` says where each way begins in the point lists."""
    sizes = np.diff(starts)
    owner = np.repeat(np.arange(len(sizes)), sizes)
    # A degree east is shorter than a degree north, so scale it before measuring.
    scale = np.repeat(np.cos(np.radians(lats[starts[:-1]])), sizes)
    lines = shapely.simplify(shapely.linestrings(np.column_stack((lons * scale, lats)), indices=owner), TOLERANCE, preserve_topology=False)
    points, owner = shapely.get_coordinates(lines, return_index=True)
    scale = np.cos(np.radians(lats[starts[:-1]]))[owner]
    return (np.concatenate(([0], np.cumsum(np.bincount(owner, minlength=len(sizes))))),
            np.rint(points[:, 1] * 1e5).astype(np.int32), np.rint(points[:, 0] / scale * 1e5).astype(np.int32))

def encode(points):
    out, before = [], (0, 0)
    for point in points:
        for value, last in zip(point, before):
            d = value - last
            d = ~(d << 1) if d < 0 else d << 1
            while d >= 32:
                out.append(chr((32 | d & 31) + 63))
                d >>= 5
            out.append(chr(d + 63))
        before = point
    return "".join(out)

def join(pieces):
    """Glues ways that follow each other into longer lines. A piece is (first point id, last point id, points)."""
    lines, current = [], None
    for a, b, points in pieces:
        if current:
            first, last, line, single = current
            # Only the first way of a line can still turn out to run the other way.
            if single and last not in (a, b) and first in (a, b):
                first, last, line = last, first, line[::-1]
            if last == a:
                current = (first, b, line + points[1:], False)
                continue
            if last == b:
                current = (first, a, line + points[-2::-1], False)
                continue
            lines.append(line)
        current = (a, b, points, True)
    if current:
        lines.append(current[2])
    return lines

class Ways(osmium.SimpleHandler):
    def __init__(self):
        super().__init__()
        self.at, self.refs, self.starts = {}, array.array("q"), array.array("q", [0])

    def way(self, w):
        refs = [n.ref for n in w.nodes]
        if len(refs) > 1:
            self.at[w.id] = len(self.starts) - 1
            self.refs.extend(refs)
            self.starts.append(len(self.refs))

class Points(osmium.SimpleHandler):
    def __init__(self, count):
        super().__init__()
        self.ids, self.lats, self.lons = np.zeros(count, np.int64), np.zeros(count, np.int32), np.zeros(count, np.int32)
        self.count = 0

    def node(self, n):
        if n.location.valid():
            self.ids[self.count], self.lats[self.count], self.lons[self.count] = n.id, n.location.y, n.location.x
            self.count += 1

def source_parts(extract):
    """The points, ways and relations of the planet (or of a local extract) as streams, and the file's name."""
    if extract:
        parts, source = {k: lambda: [open(extract, "rb").read()] for k in "nwr"}, os.path.basename(extract)
    else:
        planet = Planet()
        source = planet.name
        print(source, "ways from", planet.ways, "relations from", planet.relations, "of", planet.size, flush=True)
        parts = {"r": lambda: planet.part(planet.relations, planet.size),
                 "w": lambda: planet.part(planet.ways, planet.block(planet.relations + (4 << 20))[0]),
                 "n": lambda: planet.part(planet.block(1)[0], planet.block(planet.ways + (4 << 20))[0])}
    return parts, source

def main():
    work, out = sys.argv[1], sys.argv[2]
    extract = sys.argv[3] if len(sys.argv) > 3 else None
    os.makedirs(work, exist_ok=True)
    inside = lambda name: os.path.join(work, name)
    parts, source = source_parts(extract)

    osmium_on(parts["r"](), ["tags-filter", "-R", "-F", "pbf", "--overwrite", "-o", inside("routes.osm.pbf"), "-",
                             "r/route=" + ",".join(sorted(KINDS))])
    routes, named = read_routes(inside("routes.osm.pbf"))
    print(named, "named routes,", len(routes), "with ways", flush=True)
    piece = way_lines(np.unique(np.concatenate([np.frombuffer(w, np.int64) for w in routes.values()])), parts, inside)

    files, seen, drawn = [{} for _ in range(FILES)], collections.Counter(), 0
    for rid, members in routes.items():
        lines = join([p for p in map(piece, members) if p])
        if not lines:
            continue
        files[rid % FILES][str(rid)] = [encode(line) for line in lines]
        drawn += 1
        lat, lon = lines[0][0][0] / 1e5, lines[0][0][1] / 1e5
        for name, (s, w, n, e) in MUST_HAVE.items():
            seen[name] += s <= lat <= n and w <= lon <= e
    print(drawn, "routes drawn;", dict(seen), flush=True)
    if not extract and (drawn < 150_000 or any(seen[name] < 20 for name in MUST_HAVE)):
        raise SystemExit("not publishing: routes are missing")

    total = write_lines(files, out)
    write_index(out, source=source, routes=drawn, files=FILES)
    print(total // 1_000_000, "MB in", FILES, "files", flush=True)

def pack(content):
    """Raw-deflate JSON, the way the app reads it."""
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    return c.compress(json.dumps(content, ensure_ascii=False, separators=(",", ":")).encode()) + c.flush()

def write_lines(files, out):
    os.makedirs(os.path.join(out, "lines"), exist_ok=True)
    total = 0
    for n, content in enumerate(files):
        blob = pack({"v": 1, "r": content})
        total += len(blob)
        with open(os.path.join(out, "lines", f"{n}.bin"), "wb") as fh:
            fh.write(blob)
    return total

def write_index(out, **facts):
    built = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    with open(os.path.join(out, "index.json"), "w") as fh:
        json.dump({"v": 1, "built": built, **facts}, fh, separators=(",", ":"))

def way_lines(needed, parts, inside):
    """Finds the ways with these ids and their points. Returns a function that gives the piece for `join`
    of a way (None when the way doesn't exist)."""
    print(len(needed), "ways", flush=True)
    # osmium answers 1 when some ids don't exist (deleted ways or points): that's fine.
    np.savetxt(inside("ids.txt"), needed, "w%d")
    osmium_on(parts["w"](), ["getid", "-F", "pbf", "--overwrite", "-i", inside("ids.txt"), "-o", inside("ways.osm.pbf"), "-"], ok=(0, 1))
    ways = Ways()
    ways.apply_file(inside("ways.osm.pbf"))
    refs, starts = np.frombuffer(ways.refs, np.int64), np.frombuffer(ways.starts, np.int64)
    if len(ways.at) < len(needed) * 0.99:
        raise SystemExit(f"not publishing: only {len(ways.at)} of {len(needed)} ways found")

    ids = np.unique(refs)
    print(len(ids), "points", flush=True)
    with open(inside("ids.txt"), "w") as fh:
        for i in range(0, len(ids), 1_000_000):
            fh.write("".join(f"n{n}\n" for n in ids[i:i + 1_000_000].tolist()))
    osmium_on(parts["n"](), ["getid", "-F", "pbf", "--overwrite", "-i", inside("ids.txt"), "-o", inside("points.osm.pbf"), "-"], ok=(0, 1))
    points = Points(len(ids))
    points.apply_file(inside("points.osm.pbf"))
    if points.count < len(ids) * 0.999:
        raise SystemExit(f"not publishing: only {points.count} of {len(ids)} points found")
    known, lats, lons = (a[:points.count] for a in (points.ids, points.lats, points.lons))
    if not (known[1:] > known[:-1]).all():
        order = np.argsort(known)
        known, lats, lons = known[order], lats[order], lons[order]

    # Simplify every way once, many at a time.
    print(datetime.datetime.now().strftime("%H:%M:%S"), "lines", flush=True)
    slim, batch = [], 200_000
    for first in range(0, len(starts) - 1, batch):
        part = starts[first:first + batch + 1]
        wanted = refs[part[0]:part[-1]]
        at = np.minimum(np.searchsorted(known, wanted), len(known) - 1)
        # A point that no longer exists: use the next known one, the line barely changes.
        slim.append(simplify(part - part[0], lats[at] / 1e7, lons[at] / 1e7))

    def piece(way):
        i = ways.at.get(way)
        if i is None:
            return None
        begin, lat, lon = slim[i // batch]
        a, b = begin[i % batch], begin[i % batch + 1]
        return int(refs[starts[i]]), int(refs[starts[i + 1] - 1]), list(zip(lat[a:b].tolist(), lon[a:b].tolist()))

    return piece

if __name__ == "__main__":
    main()
