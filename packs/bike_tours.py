"""Round trips over the numbered bike junctions of the Netherlands, Belgium, Germany and others.

There the signs don't follow named routes but lead from junction to junction: "12", "34", "56". The
map holds each stretch between two junctions as a route of its own, a few kilometres long. This
makes round trips out of them, so that every stretch that can be part of one is in at least one.
Someone riding a tour follows the signs to the next number.
"""
import collections, hashlib, heapq, math, re

REF = re.compile(r"(\d{1,3}[a-z]?)\s*[-–—]\s*(\d{1,3}[a-z]?)", re.I)
# Ends this close (metres) are probably at the same junction.
SAME_PLACE = 150
# A junction is often a few crossings with the same number, at most this far apart.
SAME_NUMBER = 400
# The tours to look for, in metres: about this long, at least and at most. Each size covers the whole
# network by itself, so there's a short, a middle and a long one everywhere.
SIZES = ((20_000, 12_000, 28_000), (38_000, 28_000, 50_000), (65_000, 50_000, 85_000))
# Rounder is better: 1 is a circle, 0.79 a square, 0.1 a road there and back.
ROUND_ENOUGH = 0.18
# A tour must add at least this much road that no other tour of its size has.
NEW_ENOUGH = 0.35
# Ids for the tours, far above those of the map's own relations.
FIRST_ID = 1 << 42

def apart(a, b):
    """Metres between two points in 1/100000 degrees."""
    k = math.cos(math.radians((a[0] + b[0]) / 2e5))
    return math.hypot(a[0] - b[0], (a[1] - b[1]) * k) * 1.1132

def one_line(lines):
    """A stretch as one line. Where both directions have their own path, only the first one is used."""
    line = list(lines[0])
    for piece in lines[1:]:
        options = [(apart(line[-1], piece[0]), 1, 1), (apart(line[-1], piece[-1]), 1, -1),
                   (apart(line[0], piece[-1]), 0, 1), (apart(line[0], piece[0]), 0, -1)]
        gap, after, way = min(options)
        if gap <= SAME_PLACE:
            line = line + piece[::way] if after else piece[::way] + line
        elif len(piece) > len(line):
            line = list(piece)
    return line

class Groups:
    """Which stretch ends belong to the same junction."""
    def __init__(self, n):
        self.of = list(range(n))

    def find(self, i):
        while self.of[i] != i:
            self.of[i] = self.of[self.of[i]]
            i = self.of[i]
        return i

    def merge(self, a, b):
        a, b = self.find(a), self.find(b)
        if a != b:
            self.of[max(a, b)] = min(a, b)

def near_pairs(points, reach):
    """Every two points at most `reach` metres apart."""
    # Boxes of that size. Each row of boxes has its own width in degrees.
    def column(p, row):
        k = max(0.05, math.cos(math.radians(row * reach / 111_320)))
        return math.floor(p[1] * 1.1132 * k / reach)
    rows = [math.floor(p[0] * 1.1132 / reach) for p in points]
    boxes = collections.defaultdict(list)
    for i, p in enumerate(points):
        boxes[rows[i], column(p, rows[i])].append(i)
    for i, p in enumerate(points):
        for row in range(rows[i] - 1, rows[i] + 2):
            middle = column(p, row)
            for x in range(middle - 1, middle + 2):
                for j in boxes.get((row, x), ()):
                    if i < j and apart(p, points[j]) <= reach:
                        yield i, j

def network(stretches):
    """The junctions (point, number) and the roads between them. A stretch is (id, ref, line, metres)."""
    ends = [p for _, _, line, _ in stretches for p in (line[0], line[-1])]
    numbers = [REF.fullmatch(ref.strip()).groups() for _, ref, _, _ in stretches]
    # "12-34" doesn't say which end is 12. The other stretches around that end do.
    votes = [collections.Counter() for _ in ends]
    for i, j in near_pairs(ends, SAME_PLACE):
        if i // 2 != j // 2:
            votes[i].update(set(numbers[j // 2]))
            votes[j].update(set(numbers[i // 2]))
    number = [None] * len(ends)
    for s, (a, b) in enumerate(numbers):
        first, last = votes[2 * s], votes[2 * s + 1]
        flipped = first[b] + last[a] > first[a] + last[b]
        number[2 * s], number[2 * s + 1] = (b, a) if flipped else (a, b)
    groups = Groups(len(ends))
    for i, j in near_pairs(ends, SAME_NUMBER):
        if i // 2 != j // 2 and number[i] == number[j]:
            groups.merge(i, j)

    members = collections.defaultdict(list)
    for i in range(len(ends)):
        members[groups.find(i)].append(i)
    junctions = {}
    for j, its in members.items():
        junctions[j] = (tuple(sum(ends[i][k] for i in its) / len(its) for k in (0, 1)), number[its[0]])
    # Junctions next to each other can be linked twice: the shortest road counts.
    roads = collections.defaultdict(dict)
    for s, (_, _, _, length) in enumerate(stretches):
        a, b = groups.find(2 * s), groups.find(2 * s + 1)
        if a != b and (b not in roads[a] or length < stretches[roads[a][b]][3]):
            roads[a][b] = roads[b][a] = s
    return junctions, roads, groups

def shortest(roads, cost, start, goal, avoid, limit):
    """The cheapest way between two junctions, as a list of junctions. None when there's none within the limit."""
    best, before, queue = {start: 0.0}, {}, [(0.0, start)]
    while queue:
        d, at = heapq.heappop(queue)
        if at == goal:
            path = [at]
            while path[-1] != start:
                path.append(before[path[-1]])
            return path[::-1]
        if d > best[at]:
            continue
        for to, s in roads[at].items():
            if to in avoid and to != goal:
                continue
            new = d + cost(s)
            if new < limit and new < best.get(to, math.inf):
                best[to], before[to] = new, at
                heapq.heappush(queue, (new, to))
    return None

def reachable(roads, length, start, limit):
    """Junction → metres by road, for all within the limit."""
    best, queue = {start: 0.0}, [(0.0, start)]
    while queue:
        d, at = heapq.heappop(queue)
        if d > best[at]:
            continue
        for to, s in roads[at].items():
            new = d + length[s]
            if new < limit and new < best.get(to, math.inf):
                best[to] = new
                heapq.heappush(queue, (new, to))
    return best

def roundness(points):
    """How much of a circle with the same outline the shape fills."""
    k = math.cos(math.radians(points[0][0] / 1e5))
    flat = [(lat * 1.1132, lon * k * 1.1132) for lat, lon in points]
    area = outline = 0.0
    for (y1, x1), (y2, x2) in zip(flat, flat[1:] + flat[:1]):
        area += x1 * y2 - x2 * y1
        outline += math.hypot(x2 - x1, y2 - y1)
    return 2 * math.pi * abs(area) / outline ** 2 if outline else 0.0

def tours(stretches):
    """Round trips as (id, junction numbers, stretches as (id, ridden backwards), metres)."""
    stretches = sorted(stretches)
    junctions, roads, groups = network(stretches)
    ends = [(groups.find(2 * s), groups.find(2 * s + 1)) for s in range(len(stretches))]
    length = [s[3] for s in stretches]
    # Long stretches first: the tours through those are the hardest to find.
    order = sorted({s for near in roads.values() for s in near.values()}, key=lambda s: (-length[s], s))
    found, everywhere = {}, set()
    for size, least, most in SIZES:
        covered = set()

        def cost(s):
            # Rather new roads than those of other tours.
            return length[s] * (1.6 if s in covered else 1)

        def through(s):
            """Round trips that use the stretch: to a junction off to one side, and back another way."""
            a, b = ends[s]
            there, back = reachable(roads, length, b, size * 0.6), reachable(roads, length, a, size * 0.6)
            middle = [(abs(there[j] + back[j] + length[s] - size), j) for j in there.keys() & back.keys() if j not in (a, b)]
            # The best few in each direction.
            sides = collections.Counter()
            (ay, ax) = junctions[a][0]
            for off, j in sorted(middle):
                y, x = junctions[j][0]
                side = round(math.atan2(y - ay, (x - ax) * math.cos(math.radians(y / 1e5))) / (math.pi / 3)) % 6
                if off > size * 0.35 or sides[side] == 2:
                    continue
                sides[side] += 1
                out = shortest(roads, cost, b, j, {a}, size * 1.6)
                home = out and shortest(roads, cost, j, a, set(out[:-1]), size * 1.6)
                if home:
                    yield out + home

        for s in order:
            if s in covered:
                continue
            best = None
            for path in through(s):
                # From the junction in the middle back to itself.
                path = [p for p, after in zip(path, path[1:] + path[:1]) if p != after]
                around = list(zip(path, path[1:] + path[:1]))
                used = [roads[x][y] for x, y in around]
                total = sum(length[u] for u in used)
                new = sum(length[u] for u in used if u not in covered) / total
                if not least <= total <= most or new < NEW_ENOUGH:
                    continue
                fit = roundness([p for (x, _), u in zip(around, used) for p in ridden(stretches[u][2], ends[u][0] != x)[::4]])
                score = min(fit, 0.6) + new
                if fit >= ROUND_ENOUGH and (best is None or score > best[0]):
                    best = (score, path, used, total)
            if not best:
                continue
            _, path, used, total = best
            covered.update(used)
            # The same tour gets the same id every week, so a saved one keeps working.
            code = hashlib.sha256(",".join(str(stretches[u][0]) for u in sorted(used)).encode()).digest()
            found[FIRST_ID + int.from_bytes(code[:5], "big")] = (
                [junctions[j][1] for j in path], [(stretches[u][0], ends[u][0] != x) for x, u in zip(path, used)], total)
        everywhere |= covered
    print(len(found), "junction tours over", len(everywhere), "of", len(order), "stretches", flush=True)
    return [(i, *tour) for i, tour in sorted(found.items())]

def ridden(line, backwards):
    return line[::-1] if backwards else line

# MARK: Names

# place=… → how close (metres) a route has to come to be named after it, and how much it's preferred.
PLACES = {"city": (4_000, 1.6), "town": (2_500, 1.3), "village": (1_500, 1.0)}

class Places:
    """Cities, towns and villages, to name the routes that have no name on the map."""
    def __init__(self, places):
        """Each is (latitude, longitude, kind, name), in 1/100000 degrees."""
        self.boxes = collections.defaultdict(list)
        for place in places:
            self.boxes[place[0] // 5_000, place[1] // 5_000].append(place)

    def along(self, line):
        """The places a line passes, in that order."""
        found = {}
        last = None
        for i, p in enumerate(line):
            if last and i < len(line) - 1 and apart(p, last) < 400:
                continue
            last = p
            y, x = p[0] // 5_000, p[1] // 5_000
            reach = min(20, math.ceil(0.8 / max(0.05, math.cos(math.radians(p[0] / 1e5)))))
            for row in (y - 1, y, y + 1):
                for column in range(x - reach, x + reach + 1):
                    for place in self.boxes.get((row, column), ()):
                        if place not in found and apart(p, place) <= PLACES[place[2]][0]:
                            found[place] = True
        return list(found)

    def name(self, line, loop, bike="Bike"):
        """"Woerden – Montfoort loop", "Woerden – Gouda". None when there's nothing near."""
        passed = self.along(line)
        if not passed:
            return None
        weight = lambda place: PLACES[place[2]][1]
        if loop:
            first = max(passed, key=weight)
        else:
            first = min(passed, key=lambda place: apart(place, line[0]) / weight(place))
        others = [place for place in passed if place[3] != first[3] and apart(place, first) > 1_500]
        if loop:
            other = max(others, key=lambda place: apart(place, first) * weight(place), default=None)
        else:
            other = min(others, key=lambda place: apart(place, line[-1]) / weight(place), default=None)
        end = " loop" if loop else ""
        return f"{first[3]} – {other[3]}{end}" if other else f"{bike} {'loop' if loop else 'route'} near {first[3]}"

def signs(numbers, most=160):
    """What to follow, short enough for the app to show."""
    text = "Follow the numbered junctions " + "-".join([*numbers, numbers[0]])
    return text if len(text) <= most else text[:most - 1].rsplit("-", 1)[0] + "…"
