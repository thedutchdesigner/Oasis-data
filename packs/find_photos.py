"""Finds a photo on Wikimedia Commons for viewpoints and beaches that the map links no photo to.

Usage: find_photos.py PACKS_REPO GEO_TAGS_SQL_GZ PAGE_SQL_GZ OUT_FILE

PACKS_REPO is a clone of oasis-data with its `data` branch fetched. The two dumps are
commonswiki-latest-geo_tags.sql.gz (0.8 GB) and commonswiki-latest-page.sql.gz (7.5 GB) from
https://dumps.wikimedia.org/commonswiki/latest/. Takes about ten minutes, not counting the downloads.
Run by hand, about once a year.

A photo counts when it was taken within a short walk of the place and its file name says so: "View
from Lindenhof" at a viewpoint, "Strandbad Mythenquai" at a beach, or the name of the place itself.
The name is all there is to go by, so it leaves out what usually shows something else: signs, statues,
trains, old pictures.

OUT_FILE is gzipped text, one place a line: its id, a tab, the file name. build_packs.py adds it to the
place as `oasis:photo`. The app asks Wikimedia Commons for the photographer and the licence when it
shows the photo, and doesn't show it without them.
"""
import collections, gzip, json, math, re, subprocess, sys, unicodedata, zlib

# How far from the place, in metres.
NEAR = {"viewpoint": 75, "swim": 250}
SAYS = {
    "viewpoint": re.compile(
        r"\b(views?|viewpoints?|viewing|lookout|overlook|panoram(a|as|ic|ica|ique|abild|ablick|afoto)|aussicht\w*|ausblick\w*|blick|fernblick"
        r"|uitzicht\w*|uitkijk\w*|vues?|vistas?|vedut[ae]|mirador\w*|miradouro\w*|belv[eé]d[eè]re\w*|widok\w*|v[ýy]hl[ií]d\w*|v[ýy]hled\w*"
        r"|kil[aá]t[oó]\w*|utsikt\w*|udsigt\w*|skyline|cityscape|razgled\w*|вид|панорама|смотров\w*)\b", re.I),
    "swim": re.compile(
        r"\b(beach(es)?|\w*strand|plages?|playas?|praias?|platjas?|spiagg(ia|e)|lidos?|badeplatz|badestelle|badi|\w*strandbad|freibad|seebad"
        r"|naturbad|zwem\w*|swimming|bathing|baignade|badesee|badplats|uimaranta|pla[żz]a|pl[áa][žz]\w*|παραλία|пляж\w*)\b", re.I)}
# What the photo is more likely of.
OTHER = re.compile(
    r"\b(map|karte|plan|logo|coat of arms|wappen|portrait|signs?|schild|bord|plaque|grave|grab|bus|tram|train|zug|locomotive|airplane|aircraft"
    r"|boeing|airbus|flug\w*|insects?|flowers?|butterfl\w*|birds?|gulls?|dogs?|hund|selfie|wedding|protest\w*|demonstration|demontage|infotafel|info"
    r"|board|tafel|toilet|wc|parking|parkplatz|construction|baustelle|cars?|menu|food|statue|memorial|monument|kirche|church|interior|inside|diagram"
    r"|screenshot|poster|soldiers?|marines?|navy|army|crash|accident|police|girls?|boys?|woman|women|children|nudes?|model"
    r"|painting|gem[äa]lde|aquarell\w*|postcard|postkarte|ansichtskarte|engraving|lithogra\w*|anefo|nationaal archief|bundesarchiv|fotocollectie"
    r"|aerial|a[ée]rienne|a[ée]rea|luftbild\w*|luchtfoto|close[- ]?up|window|triangulation|trig point|trig pillar|webcam|kmb|hut|huts|before|damage\w*|temporal"
    r"|beeldbank|eth-bib\w*|c?1[4-9]\d\ds?)\b", re.I)
# Words in a place's name that don't tell which place it is.
COMMON = set("""beach strand plage playa praia spiaggia platja lido view viewpoint point aussichtspunkt aussichtsturm aussicht mirador miradouro
belvedere uitzichtpunt uitkijktoren vista panorama lake see lago tower turm torre tour park bay cala monte mont mount berg hill town city north south
east west nord sued oost bad badi naturist nudist hundestrand recreation area zwemstrand playground observation lookout tourist scenic public
swimming bathing badestelle badeplatz grande grand petit saint santa sankt great little photo foto image panoramio""".split())

def words(text):
    plain = "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))
    return {w for w in re.findall(r"\w+", plain) if len(w) > 3 and w not in COMMON and not w.isdigit()}

def read_places(repo):
    """(category, id, name, lat, lon) of every place that could use a photo."""
    git = ["git", "-C", repo]
    rows = [l.split() for l in subprocess.check_output(git + ["ls-tree", "-r", "origin/data"], text=True).splitlines()]
    cat = subprocess.Popen(git + ["cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    places = []
    for _, _, blob, path in rows:
        if not path.endswith(".bin"):
            continue
        cat.stdin.write((blob + "\n").encode())
        cat.stdin.flush()
        size = int(cat.stdout.readline().split()[2])
        cell = json.loads(zlib.decompress(cat.stdout.read(size), -15))["c"]
        cat.stdout.read(1)
        for key in NEAR:
            places += [(key, r[0], r[3], r[1] / 1e5, r[2] / 1e5) for r in cell.get(key, [])
                       if not r[4].get("wikimedia_commons", "").startswith("File:")]
    return places

def taken_near(places, lines):
    """page id -> [(place, metres)] for the photos taken near one."""
    squares = collections.defaultdict(list)
    for i, (_, _, _, lat, lon) in enumerate(places):
        wide = 1 + int(0.0026 / max(0.05, math.cos(math.radians(lat))) / 0.005)
        for x in (-1, 0, 1):
            for y in range(-wide, wide + 1):
                squares[math.floor(lat * 200) + x, math.floor(lon * 200) + y].append(i)
    found = collections.defaultdict(list)
    for line in lines:
        if line[:1] != b"(":
            continue
        field = line.split(b",", 7)
        if field[2] != b"'earth'" or field[4] == b"NULL" or field[5] == b"NULL":
            continue
        lat, lon = float(field[4]), float(field[5])
        for i in squares.get((math.floor(lat * 200), math.floor(lon * 200)), ()):
            key, _, _, y, x = places[i]
            metres = 111_195 * math.hypot(lat - y, (lon - x) * math.cos(math.radians(lat)))
            if metres <= NEAR[key]:
                found[int(field[1])].append((i, metres))
    return found

def read_titles(lines):
    """(page id, file name) of every file: "(123,6,'Name.jpg',0,…"."""
    row = re.compile(rb"\((\d+),6,'((?:[^'\\]|\\.)*)',0,")
    for line in lines:
        m = row.match(line)
        if m:
            yield int(m[1]), re.sub(rb"\\(.)", rb"\1", m[2]).decode("utf8", "replace")

def score(key, name, title, metres):
    """How likely it is that a photo shows this place, or the view from it. None: not likely enough."""
    if not title.lower().endswith((".jpg", ".jpeg")):
        return None
    text = title.rsplit(".", 1)[0].replace("_", " ")
    if OTHER.search(text):
        return None
    mine = words(name)
    named = bool(mine) and len(mine & words(text)) >= (len(mine) + 1) // 2
    says = bool(SAYS[key].search(text))
    if key == "viewpoint":
        if not (says or named and metres <= 50):
            return None
        return (200 if says and named else 120 if named else 100) - metres
    if not says or not (named or metres <= 120):
        return None
    return (200 if named else 100) - metres / 2

def choose(places, found, titles):
    best = {}
    for page, title in titles:
        for i, metres in found.get(page, ()):
            points = score(places[i][0], places[i][2], title, metres)
            if points is not None and (i not in best or (points, title) > best[i]):
                best[i] = (points, title)
    return best

def main():
    repo, tags, pages, out = sys.argv[1:]
    places = read_places(repo)
    with gzip.open(tags) as f:
        found = taken_near(places, f)
    with gzip.open(pages) as f:
        best = choose(places, found, read_titles(f))
    if len(places) < 400_000 or len(best) < 20_000:
        raise SystemExit(f"too little data: {len(places)} places, {len(best)} with a photo")
    with gzip.open(out, "wt", encoding="utf8") as f:
        for place, title in sorted((places[i][1], title) for i, (_, title) in best.items()):
            f.write(f"{place}\t{title}\n")
    count = collections.Counter(places[i][0] for i in best)
    print(f"{len(places)} places, photos for {dict(count)}")

if __name__ == "__main__":
    main()
