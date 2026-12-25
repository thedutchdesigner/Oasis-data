"""Builds every bike route in the world from the weekly OpenStreetMap planet file.

Usage: build_bikeroutes.py WORK_DIR OUT_DIR [extract.osm.pbf]
Writes
- OUT_DIR/lines/<n>.bin for n = 0…4095: the lines, in the same format as the walking routes
  (see build_trails.py, whose steps this reuses).
- OUT_DIR/cells/<lat>_<lon>.bin, one per 1° × 1° square: raw-deflate JSON
  {"v":1,"r":[["relation-<id>",name,tags,"<polyline>"],...]} with every route that passes through
  the square. The polyline isn't a line here: it holds one point of the route for each 0.02° (about
  2 km) it passes through, so the app can tell how close a route comes to you.
- OUT_DIR/index.json: {"v":1,"built":ISO,"source":…,"routes":…,"files":4096,"cells":{square:bytes}}.

A walk has one spot on the map, in its middle. For bike routes that doesn't work: the middle of the
Rhine route is hundreds of kilometres from most people who live next to it.
"""
import array, collections, math, os, re, sys
import numpy as np
import osmium
import shapely
from build_trails import FILES, MUST_HAVE, SIDE_ROLES, encode, join, osmium_on, pack, source_parts, way_lines, write_index, write_lines

KINDS = {"bicycle", "mtb"}
TYPES = {"route", "superroute"}
SIDE = SIDE_ROLES | {"link", "proposed", "variant"}
LINK_ROLES = {"connection", "approach", "link"}
ONE_WAY = {"forward", "backward"}
# Not there yet or no more, or only a short link to the real route.
SKIP_STATES = {"proposed", "abandoned", "disused", "construction", "connection"}
# "12-34": a stretch between two numbered junctions of a node network, not a route of its own.
BETWEEN_NODES = re.compile(r"\d{1,3}[a-z]?\s*[-–—]\s*\d{1,3}[a-z]?", re.I)
# What the app shows or uses (see PlaceInfo.keptKeys).
KEPT = ["route", "network", "ref", "ascent", "descent", "duration", "roundtrip", "from", "to", "operator", "website",
        "description", "wikipedia", "wikidata", "wikimedia_commons", "mtb:scale", "mtb:scale:imba", "surface"]
MAX_TAG = 320
STEP = 0.02
# Long routes need less detail: metres of route → how far (in degrees) the line may be off.
DETAIL = [(150_000, None), (600_000, 0.0001), (math.inf, 0.00025)]

def title(tags):
    """The route's name; one with only a number gets a name made from it. None when there's neither."""
    if tags.get("name", "").strip():
        return tags["name"].strip()
    ref = tags.get("ref", "").strip()
    if not ref or tags.get("network") not in ("icn", "ncn", "rcn", "lcn"):
        return None
    if tags.get("from") and tags.get("to"):
        return f"{ref}: {tags['from']} – {tags['to']}"
    return f"Bike route {ref}"

def usable(tags):
    return (tags.get("route") in KINDS and tags.get("type") in TYPES and tags.get("state") not in SKIP_STATES
            and tags.get("network:type") != "node_network" and title(tags) is not None
            and not any(BETWEEN_NODES.fullmatch(tags.get(k, "").strip()) for k in ("name", "ref")))

def read_routes(path):
    """Relation id → (name, tags, ways in order, which of them are for one direction only)."""
    members, wanted = {}, {}
    for r in osmium.FileProcessor(path, osmium.osm.RELATION):
        if r.tags.get("route") not in KINDS:
            continue
        members[r.id] = [(m.type, m.ref, m.role.strip()) for m in r.members if m.type in "wr"]
        tags = dict(r.tags)
        if usable(tags):
            wanted[r.id] = (title(tags), {k: tags[k][:MAX_TAG] for k in KEPT if k in tags}, tags.get("distance"),
                            tags.get("roundtrip") == "yes" or tags.get("signed_direction") == "yes")

    # A long route is often made of country parts and stages that carry its number, and has short
    # links to stations and ferries. The whole route is enough, or one road would have five pins.
    drop = set()
    for rid, (name, tags, _, _) in wanted.items():
        for kind, ref, role in members[rid]:
            if kind == "r" and ref != rid and ref in wanted:
                part, part_tags = wanted[ref][:2]
                same = tags.get("ref") and part_tags.get("ref") == tags["ref"] or part.startswith(name)
                if role in LINK_ROLES or same and (ref, rid) not in drop:
                    drop.add((rid, ref))
    parts = {ref for _, ref in drop}

    def ways(rid, seen):
        """(way, on a side trip, one direction only) for each way, with parts that are routes themselves filled in."""
        out = []
        for kind, ref, role in members.get(rid, ()):
            if kind == "w":
                out.append((ref, role in SIDE, role in ONE_WAY))
            elif ref not in seen:
                seen.add(ref)
                out += [(w, side or role in SIDE, one) for w, side, one in ways(ref, seen)]
        return out

    routes = {}
    for rid, (name, tags, distance, one_direction) in wanted.items():
        if rid in parts:
            continue
        found = ways(rid, {rid})
        found = [f for f in found if not f[1]] or found
        if found:
            # Both directions of a split road are in the list: only then does a one-way piece count half.
            half = [one and not one_direction for _, _, one in found]
            if all(half):
                half = [False] * len(half)
            routes[rid] = (name, tags, distance, array.array("q", [w for w, _, _ in found]), half)
    return routes, len(wanted)

def metres(points):
    p = np.asarray(points, float) / 1e5
    if len(p) < 2:
        return 0.0
    d = np.diff(p, axis=0) * 111_320
    d[:, 1] *= np.cos(np.radians(p[:-1, 0]))
    return float(np.hypot(d[:, 0], d[:, 1]).sum())

def thin(line, tolerance):
    p = np.asarray(line, float) / 1e5
    scale = math.cos(math.radians(p[:, 0].mean()))
    slim = shapely.get_coordinates(shapely.simplify(shapely.linestrings(p[:, 1] * scale, p[:, 0]), tolerance, preserve_topology=False))
    return list(zip(np.rint(slim[:, 1] * 1e5).astype(int).tolist(), np.rint(slim[:, 0] / scale * 1e5).astype(int).tolist()))

def passes(lines):
    """Square → one point of the route for each small step it passes through there."""
    found = {}
    for line in lines:
        p = np.asarray(line, float) / 1e5
        # Extra points on long straight stretches, so no step is skipped.
        n = np.maximum(1, np.ceil(np.abs(np.diff(p, axis=0)).max(axis=1) / (STEP / 2)).astype(int))
        part = np.repeat(np.arange(len(n)), n)
        t = (np.arange(len(part)) - np.repeat(np.cumsum(n) - n, n)) / np.repeat(n, n)
        dense = np.concatenate((p[part] + (p[part + 1] - p[part]) * t[:, None], p[-1:]))
        steps = np.floor(dense / STEP + 1e-9).astype(int)
        _, first = np.unique(steps, axis=0, return_index=True)
        for i in np.sort(first):
            found.setdefault(tuple(steps[i].tolist()), dense[i])
    squares = collections.defaultdict(list)
    for lat, lon in found.values():
        squares[math.floor(lat), math.floor(lon)].append((round(lat * 1e5), round(lon * 1e5)))
    return squares

def kilometres(tagged, measured):
    """The length on the map tag when it makes sense, otherwise the measured one. Routes along both banks
    of a river measure up to twice as long as they are to ride."""
    found = re.fullmatch(r"\s*(\d+(?:[.,]\d+)?)\s*(?:km)?\s*", tagged or "")
    if found:
        km = float(found[1].replace(",", "."))
        if measured * 0.45 <= km <= measured * 1.5:
            return km
    return measured

def main():
    work, out = sys.argv[1], sys.argv[2]
    extract = sys.argv[3] if len(sys.argv) > 3 else None
    os.makedirs(work, exist_ok=True)
    inside = lambda name: os.path.join(work, name)
    parts, source = source_parts(extract)

    osmium_on(parts["r"](), ["tags-filter", "-R", "-F", "pbf", "--overwrite", "-o", inside("routes.osm.pbf"), "-",
                             "r/route=" + ",".join(sorted(KINDS))])
    routes, wanted = read_routes(inside("routes.osm.pbf"))
    print(wanted, "bike routes,", len(routes), "with ways", flush=True)
    piece = way_lines(np.unique(np.concatenate([np.frombuffer(r[3], np.int64) for r in routes.values()])), parts, inside)

    files, squares, seen, drawn = [{} for _ in range(FILES)], collections.defaultdict(list), collections.Counter(), 0
    for rid, (name, tags, distance, ways, half) in routes.items():
        pieces = [(p, h) for p, h in zip(map(piece, ways), half) if p]
        lines = join([p for p, _ in pieces])
        if not lines:
            continue
        # A road that's in the route twice counts once.
        once = {(p[0], p[1], len(p[2])): metres(p[2]) * (0.5 if h else 1) for p, h in pieces}
        length = sum(once.values())
        tolerance = next(t for limit, t in DETAIL if length <= limit)
        if tolerance:
            lines = [thin(line, tolerance) for line in lines]
        files[rid % FILES][str(rid)] = [encode(line) for line in lines]
        drawn += 1
        tags["distance"] = f"{kilometres(distance, length / 1000):.1f}".removesuffix(".0")
        for square, points in passes(lines).items():
            squares[square].append([f"relation-{rid}", name, tags, encode(points)])
        lat, lon = lines[0][0][0] / 1e5, lines[0][0][1] / 1e5
        for place, (s, w, n, e) in MUST_HAVE.items():
            seen[place] += s <= lat <= n and w <= lon <= e
    print(drawn, "routes drawn;", dict(seen), flush=True)
    if not extract and (drawn < 50_000 or any(not seen[place] for place in MUST_HAVE)):
        raise SystemExit("not publishing: routes are missing")

    total = write_lines(files, out)
    os.makedirs(os.path.join(out, "cells"), exist_ok=True)
    index = {}
    for (lat, lon), rows in sorted(squares.items()):
        blob = pack({"v": 1, "r": rows})
        index[f"{lat}_{lon}"] = len(blob)
        with open(os.path.join(out, "cells", f"{lat}_{lon}.bin"), "wb") as fh:
            fh.write(blob)
    write_index(out, source=source, routes=drawn, files=FILES, cells=index)
    print(total // 1_000_000, "MB of lines,", sum(index.values()) // 1_000_000, "MB in", len(index), "squares, largest",
          max(index.values()) // 1000, "kB", flush=True)

if __name__ == "__main__":
    main()
