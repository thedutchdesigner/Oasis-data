"""Finds a photo on Wikimedia Commons for places that the map links no photo to.

Usage: find_photos.py PACKS_REPO GEO_TAGS_SQL_GZ PAGE_SQL_GZ OUT_FILE

PACKS_REPO is a clone of oasis-data with its `data` branch fetched. The two dumps are
commonswiki-latest-geo_tags.sql.gz (0.8 GB) and commonswiki-latest-page.sql.gz (7.5 GB) from
https://dumps.wikimedia.org/commonswiki/latest/. Takes about ten minutes, not counting the downloads.
Run by hand, about once a year.

A photo counts when it was taken within a short walk of the place and its file name says so: "View
from Lindenhof" at a viewpoint, "Strandbad Mythenquai" at a beach, or, for a park or a museum, its full name.
The name is all there is to go by, so it leaves out what usually shows something else: signs, statues,
trains, old pictures.

OUT_FILE is gzipped text, one place a line: its id, a tab, the file name. build_packs.py adds it to the
place as `oasis:photo`. The app asks Wikimedia Commons for the photographer and the licence when it
shows the photo, and doesn't show it without them.
"""
import array, collections, gzip, itertools, json, math, re, subprocess, sys, unicodedata, zlib
import numpy as np

class Kind:
    """How to recognise a photo of one kind of place. `near` and `close` are metres: how far away a photo that
    has the place's name, or only the right words, can have been taken. Without `needs`, the full name is
    enough: "Vondelpark in autumn" shows a park, but "Oerlikon station" isn't the Oerlikon library. `full` is how
    many words of the name that takes. `strict`: with a name, only a photo that says it, because the statue next to
    it may be of someone else."""
    def __init__(self, near, close, words, needs=True, allows="", full=1, strict=False):
        self.near, self.close, self.needs, self.full, self.strict = near, close, needs, full, strict
        self.says = re.compile(rf"\b({words})\b", re.I)
        # "park" says what it is, "Vondelpark" says which one.
        self.plain = re.compile(words.replace(r"\w*", "").replace(r"\w+", ""), re.I)
        self.allows = re.compile(rf"\b({allows})\b", re.I) if allows else None

KINDS = {
    "viewpoint": Kind(75, 75, r"views?|viewpoints?|viewing|lookout|overlook|panoram(a|as|ic|ica|ique|abild|ablick|afoto)|aussicht\w*|ausblick\w*|blick|fernblick"
        r"|uitzicht\w*|uitkijk\w*|vues?|vistas?|vedut[ae]|mirador\w*|miradouro\w*|belv[eé]d[eè]re\w*|widok\w*|v[ýy]hl[ií]d\w*|v[ýy]hled\w*"
        r"|kil[aá]t[oó]\w*|utsikt\w*|udsigt\w*|skyline|cityscape|razgled\w*|вид|панорама|смотров\w*"),
    "swim": Kind(250, 120, r"beach(es)?|\w*strand|plages?|playas?|praias?|platjas?|spiagg(ia|e)|lidos?|badeplatz|badestelle|badi|\w*strandbad|freibad|seebad"
        r"|naturbad|zwem\w*|swimming|bathing|baignade|badesee|badplats|uimaranta|pla[żz]a|pl[áa][žz]\w*|παραλία|пляж\w*"),
    "playgrounds": Kind(100, 60, r"playgrounds?|playpark|\w*spielpl[aä]tz\w*|speeltuin\w*|speelpla\w*|aires? de jeux?|parque infantil|parc infantil|juegos infantiles"
        r"|parco giochi|plac\w* zabaw|lekplats\w*|lekeplass\w*|legeplads\w*|leikkipuisto\w*|d[eě]tsk\w* h[rř]i[sš]t\w*|j[aá]tsz[oó]t[eé]r\w*|детск\w+ площадк\w*|slides?|swings?|climbing frame"),
    "sports": Kind(100, 45, r"skate ?(park|board|bowl|plaza)\w*|skatepark\w*|half ?pipe|basketball\w*|streetball|tennis\w*|petanque|p[eé]tanque|boulodrome|boules|bocce|table tennis"
        r"|ping[- ]?pong|tischtennis\w*|volleyball\w*|beach ?volley\w*|football (pitch|field|ground)|soccer field|bolzplatz|sportplatz|fu[sß]ballplatz|voetbalveld\w*"
        r"|disc golf\w*|frisbee|running track|athletics track|sports (field|ground|court)s?|cancha\w*|campo da (calcio|basket)|boisko"),
    "biketracks": Kind(150, 100, r"pump ?tracks?|bmx\w*|bike ?park|mountain ?bike\w*|mtb|dirt ?(jump|park)\w*"),
    "gym": Kind(80, 40, r"outdoor (gym|fitness)|fitness\w*|calisthenics|street workout|workout|trimm[- ]?dich\w*|vita ?parcours|sil[lł]ownia\w*|gimnasio al aire libre|parcours sportif|exercise equipment"),
    "splash": Kind(80, 50, r"splash ?(pad|park)\w*|spray ?(park|ground)\w*|water ?(play|playground)\w*|wasserspiel\w*|waterspeel\w*|jeux d.eau|paddling pool|spetter\w*"),
    "icerink": Kind(150, 100, r"ice ?(rink|skating|hockey|arena|stadium|hall)\w*|skating rink|eisbahn\w*|eislauf\w*|eisstadion|eishalle|kunsteis\w*|ijsbaan|schaatsbaan|patinoire\w*"
        r"|pista de (patinaje|hielo)|pista di pattinaggio|lodowisko\w*|ishall\w*|isbana\w*|zimn[ií] stadion|каток"),
    "minigolf": Kind(100, 80, r"mini ?-?golf\w*|miniature golf|crazy golf|adventure golf|midget ?golf\w*|putt[- ]?putt"),
    "indoorplay": Kind(100, 60, r"indoor ?play\w*|play ?(cent(re|er)|land|house)|soft play|indoorspielplatz|speelparadijs|kinderparadijs|ludoteca"),
    "library": Kind(120, 60, r"librar(y|ies)|\w*bibliothe[ck]\w*|\w*biblioth[eè]que\w*|m[eé]diath[eè]que\w*|\w*b[ií]bliote[ck]\w*|\w*bibliotek\w*|\w*b[üu]cherei\w*|kirjasto\w*|knihovn\w*"
        r"|kni[zž]nic\w*|k[öo]nyvt[aá]r\w*|k[üu]t[üu]phane\w*|библиотек\w*|бібліотек\w*|図書館|图书馆|圖書館|도서관", strict=True),
    "books": Kind(40, 30, r"book ?(case|box|exchange|swap|shelf|shelves|cabinet)\w*|bookcase|little free library|\w*b[üu]cher ?-?(schrank|zelle|box|regal|kiste|tausch|baum|h[aä]us)\w*|b[üu]chertelefon\w*"
        r"|boekenkast\w*|boekenruil\w*|minibieb\w*|bo[iî]tes? [aà] livres?|armoire [aà] livres|cabine [aà] livres|bookcrossing|libre ?-?servi\w*|knihobudk\w*"),
    "camping": Kind(150, 80, r"huts?|cabin|shelter|bothy|refuge|refugio|rifugio|bivacco|bivouac|biwak\w*|schutzh\w*|h[üu]tte|cabane|cabana|koia|autiotupa|\w+tupa|\w+stuga|\w+stugan"
        r"|campsites?|camp ?sites?|camping|campground\w*|zeltplatz|chata|utulna|útulňa|schronisko", allows="huts?"),
    "harvest": Kind(100, 80, r"markets?|\w*markt\w*|market ?(place|hall|square)|march[eé]s?|halles?|mercad\w+|mercat\w*|merca(to|ti)|targ\w*|bazaa?r\w*|\w*torget|\w*torvet|kauppahalli|tr[zž]nic\w*|рынок|市場|市场"),
    "gardens": Kind(150, 60, r"gardens?|\w*g[aä]rten|\w*garten|\w*tuin\w*|jardins?|jard[ií]n(es)?|giardin[oi]|jardim|ogr[oó]d\w*|zahrad\w*|rosarium|arboretum|hortus|сад|庭園", needs=False, strict=True, full=2),
    "parks": Kind(200, 60, r"\w*parks?|\w*parken|parcs?|parques?|parc[oh]i?|jardins?|gardens?|\w*garten|\w*tuin|plantsoen|parkki|\w*puisto|парк|сквер|公園|公园|공원", needs=False, strict=True),
    "zoo": Kind(300, 0, r"zoo\w*|zool\w*|aquarium|aquazoo|tierpark|dierentuin|wildpark|safari\w*|oceanarium|animal park", needs=False, full=2),
    "museums": Kind(80, 0, r"\w*museums?|mus[eé]es?|muse[oui]\w*|muze\w*|музей|美術館|博物館", needs=False, full=2),
    "galleries": Kind(60, 0, r"galler(y|ies)|galer[ií][ae]?|galerij|kunsthalle|kunsthaus|art cent(re|er)|arts cent(re|er)|centre d.art|centro cultural|kulturzentrum"),
    "water": Kind(25, 15, r"(drinking|water)[- ]?(fountains?|taps?)|\w*brunnen|\w*br[uü]nneli|fountains?|fontein|drinkfontein|fontaines?|fuentes?|fontan[ae]\w*|nasone|chafariz|bebedouro|zdr[oó]j|studn\w*|źr[oó]d[lł]o|spring"),
    # What is under "gems" in the packs, by what it is.
    "mural": Kind(50, 20, r"murals?|graffiti|street ?art|wandbild\w*|wandmalerei|wandgem[aä]lde|muurschildering\w*|fresque|peinture murale|mosaic|mosaik|mosa[iï]que|мурал", needs=False, allows="mural|painting|gem[äa]lde", strict=True),
    "sculpture": Kind(50, 15, r"sculptur\w*|skulptur\w*|statues?|statua|statuja|estatuas?|esculturas?|scultura|standbeeld\w*|beeld|beelden|plastik|bronze|installation|kunstwerk\w*|artwork|rze[zź]ba|pomnik|скульптур\w*|памятник",
        needs=False, allows="statue|memorial|monument", strict=True),
    "waterfall": Kind(200, 120, r"water ?falls?|falls|wasserf[aä]lle?|waterval\w*|cascad\w+|cascat\w+|cachoeira\w*|salto|wodospad\w*|vodop[aá]d\w*|\w*foss(en)?|\w*fossen|водопад", needs=False),
    "cave": Kind(120, 60, r"caves?|caverns?|h[öo]hle\w*|\w+h[öo]hle|grottes?|grot|grott[ae]|cuevas?|cov[ae]|jaskini\w*|jeskyn[eě]|barlang|пещера", needs=False),
    "arch": Kind(150, 80, r"arch(es)?|natural bridge|felsentor|arche|arcos?", needs=False, strict=True),
    "tree": Kind(50, 25, r"trees?|\w*(linde|eiche|buche|kastanie|eibe|baum)|\w*bom(en)?|\w*(eik|beuk|plataan)|arbres?|[aá]rbol|albero|oaks?|lime|beech|plane|chestnut|yew|ch[eê]ne|tilleul|platane|ginkgo|sequoia|naturdenkmal|d[aą]b|lipa|дуб", needs=False),
    "community": Kind(80, 50, r"community garden\w*|garden\w*|gemeinschaftsgarten|urban gardening|\w*garten|buurttuin\w*|\w*tuin|jardins? (partag\w+|communautaire\w*)|allotment\w*"),
    "farm": Kind(200, 100, r"petting (zoo|farm)|city farm|farm|kinderboerderij\w*|stadsboerderij\w*|kinderbauernhof|streichel\w*|ferme|granja|goats?|sheep|ziegen?|schafe|tierpark"),
}
# Lists in the packs that show the same places.
SAME = {"summerswim": "swim", "autumnwalks": "parks"}
FEW_NAMES = 12  # A word in more names than this within a degree is the town or the river, not this place.

def kind_of(key, tags):
    """Which of the kinds above a row of a list is. None: nothing to look for."""
    if key != "gems":
        return key if key in KINDS else None
    if "artwork_type" in tags and tags.get("tourism") == "artwork":
        return "mural" if re.search("mural|graffiti|mosaic", tags["artwork_type"]) else "sculpture"
    for k, v, kind in (("waterway", "waterfall", "waterfall"), ("natural", "cave_entrance", "cave"), ("natural", "arch", "arch"),
                       ("natural", "tree", "tree"), ("garden:type", "community", "community"), ("zoo", "petting_zoo", "farm"), ("tourism", "zoo", "farm")):
        if tags.get(k) == v:
            return kind
    return None

# What the photo is more likely of.
OTHER = re.compile(
    r"\b(map|karte|plan|logo|coat of arms|wappen|portrait|signs?|schild|bord|plaque|grave|grab|bus|tram|train|zug|locomotive|airplane|aircraft"
    r"|boeing|airbus|flug\w*|insects?|flowers?|butterfl\w*|birds?|gulls?|dogs?|hund|selfie|wedding|protest\w*|demonstration|demontage|infotafel|info"
    r"|board|tafel|toilet|wc|parking|parkplatz|construction|baustelle|cars?|menu|food|statue|memorial|monument|kirche|church|interior|inside|diagram|kapelle|chapel|chapelle|capela|capilla|cappella|church\w*|[ée]glise|schule|school|[ée]cole|hotel|restaurant|caf[eé]|pub|patisserie"
    r"|screenshot|poster|soldiers?|marines?|navy|army|crash|accident|police|girls?|boys?|woman|women|child|children|kids?|kinder|kind|enfants?|ni[ñn][oa]s|bambini|dzieci|family|nudes?|model"
    r"|painting|gem[äa]lde|aquarell\w*|postcard|postkarte|ansichtskarte|engraving|lithogra\w*|anefo|nationaal archief|bundesarchiv|fotocollectie"
    r"|aerial|a[ée]rienne|a[ée]rea|luftbild\w*|luchtfoto|close[- ]?up|window|triangulation|trig point|trig pillar|webcam|kmb|hut|huts|before|damage\w*|temporal"
    r"|beeldbank|eth-bib\w*|c?1[4-9]\d\ds?)\b", re.I)
# What a view may show, but what isn't a photo of a park or a library.
BESIDE = re.compile(
    r"\b(bridge|br[üu]cke|brug|pont|igreja|iglesia|chiesa|kirken|wasserturm|water tower|(rad)?wegweiser|kanaldeckel|view (north|south|east|west)\w* along|route \d+|expressway"
    r"|interstate|highway|closure|imported from inaturalist|bo[iî]tes? [aà] livres?|b[üu]cherschrank|station|bahnhof|gare|apartments?|residence|wohnhaus|streetcar|straßenbahn"
    r"|beer garden|biergarten|kriegerdenkmal|gedenktafel|war memorial|cemetery|friedhof|[ck]remator\w*|fungus|mushroom)\b", re.I)
# Words in a place's name that don't tell which place it is.
COMMON = set("""beach strand plage playa praia spiaggia platja lido view viewpoint point aussichtspunkt aussichtsturm aussicht mirador miradouro
belvedere uitzichtpunt uitkijktoren vista panorama lake see lago tower turm torre tour park bay cala monte mont mount berg hill town city north south
east west nord sued oost bad badi naturist nudist hundestrand recreation area zwemstrand playground observation lookout tourist scenic public
branch public community central municipal city county regional district local national old new area house square playing field fields recreation ground
market memorial swimming bathing badestelle badeplatz grande grand petit saint santa sankt great little photo foto image panoramio""".split())

def words(text):
    plain = "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))
    return {w for w in re.findall(r"\w+", plain) if len(w) > 3 and w not in COMMON and not w.isdigit()}

def read_places(repo):
    """(kind, id, name, lat, lon) of every place that could use a photo, and how many names each word is in per square."""
    git = ["git", "-C", repo]
    rows = [l.split() for l in subprocess.check_output(git + ["ls-tree", "-r", "origin/data"], text=True).splitlines()]
    cat = subprocess.Popen(git + ["cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    places, seen, used = [], set(), collections.Counter()
    for _, _, blob, path in rows:
        if not path.endswith(".bin"):
            continue
        cat.stdin.write((blob + "\n").encode())
        cat.stdin.flush()
        size = int(cat.stdout.readline().split()[2])
        cell = json.loads(zlib.decompress(cat.stdout.read(size), -15))["c"]
        cat.stdout.read(1)
        named = {}
        for key, found in cell.items():
            for r in found:
                if r[3]:
                    named[r[0]] = r[3]
                kind = kind_of(SAME.get(key, key), r[4])
                if kind and (kind, r[0]) not in seen and not r[4].get("wikimedia_commons", "").startswith("File:"):
                    seen.add((kind, r[0]))
                    places.append((kind, r[0], r[3], r[1] / 1e5, r[2] / 1e5))
        for name in named.values():
            used.update((square(path), w) for w in words(name))
    return places, {k for k, n in used.items() if n > FEW_NAMES}

def square(path):
    return path.rsplit("/", 1)[-1][:-4]

def taken_near(places, lines):
    """The photos taken near a place, sorted by page: page ids, places and metres."""
    squares = collections.defaultdict(list)
    for i, (kind, _, name, lat, lon) in enumerate(places):
        if KINDS[kind].close == 0 and not name:
            continue
        reach = KINDS[kind].near / 111_195
        wide = reach / max(0.05, math.cos(math.radians(lat)))
        for x in range(math.floor((lat - reach) * 500), math.floor((lat + reach) * 500) + 1):
            for y in range(math.floor((lon - wide) * 500), math.floor((lon + wide) * 500) + 1):
                squares[x, y].append(i)
    pages, which, metres = array.array("q"), array.array("i"), array.array("f")
    for line in lines:
        if line[:1] != b"(":
            continue
        field = line.split(b",", 7)
        if field[2] != b"'earth'" or field[4] == b"NULL" or field[5] == b"NULL":
            continue
        lat, lon = float(field[4]), float(field[5])
        near = squares.get((math.floor(lat * 500), math.floor(lon * 500)))
        if not near:
            continue
        shrink = math.cos(math.radians(lat))
        for i in near:
            kind, _, name, y, x = places[i]
            away = 111_195 * math.hypot(lat - y, (lon - x) * shrink)
            if away <= (KINDS[kind].near if name else KINDS[kind].close):
                pages.append(int(field[1]))
                which.append(i)
                metres.append(away)
    pages, which, metres = np.array(pages), np.array(which), np.array(metres)
    order = np.argsort(pages, kind="stable")
    return pages[order], which[order], metres[order]

def read_titles(lines):
    """(page id, file name) of every file: "(123,6,'Name.jpg',0,…"."""
    row = re.compile(rb"\((\d+),6,'((?:[^'\\]|\\.)*)',0,")
    for line in lines:
        m = row.match(line)
        if m:
            yield int(m[1]), re.sub(rb"\\(.)", rb"\1", m[2]).decode("utf8", "replace")

def score(key, name, title, metres, everywhere=lambda word: False):
    """How likely it is that a photo shows this place, or the view from it. None: not likely enough."""
    if not title.lower().endswith((".jpg", ".jpeg")):
        return None
    text, kind = title.rsplit(".", 1)[0].replace("_", " "), KINDS[key]
    if OTHER.search(kind.allows.sub(" ", text) if kind.allows else text):
        return None
    if key not in ("viewpoint", "swim", "books") and BESIDE.search(text):
        return None
    # "Library" in a library's name doesn't tell which one it is, and neither does the town.
    mine = {w for w in words(name) if key in ("viewpoint", "swim") or not kind.plain.fullmatch(w) and not everywhere(w)}
    shared = len(mine & words(text))
    named = bool(mine) and shared >= (len(mine) + 1) // 2
    says = bool(kind.says.search(text))
    if key == "viewpoint":
        if not (says or named and metres <= 50):
            return None
        return (200 if says and named else 120 if named else 100) - metres
    if says:
        if not (named or metres <= kind.close and not (kind.strict and mine)):
            return None
        return (200 if named else 100) - metres / 2
    if kind.needs or shared < max(len(mine), kind.full):
        return None
    return 120 - metres / 2

def choose(places, found, titles, common):
    pages, which, metres = found
    best = {}
    while batch := list(itertools.islice(titles, 200_000)):
        ids = np.array([page for page, _ in batch])
        starts, ends = np.searchsorted(pages, ids), np.searchsorted(pages, ids, side="right")
        for n in np.flatnonzero(ends > starts):
            title = batch[n][1]
            for i, away in zip(which[starts[n]:ends[n]].tolist(), metres[starts[n]:ends[n]].tolist()):
                kind, _, name, lat, lon = places[i]
                cell = f"{math.floor(lat)}_{math.floor(lon)}"
                points = score(kind, name, title, away, lambda w: (cell, w) in common)
                if points is not None and (i not in best or (points, title) > best[i]):
                    best[i] = (points, title)
    return best

def main():
    repo, tags, pages, out = sys.argv[1:]
    places, common = read_places(repo)
    with gzip.open(tags) as f:
        found = taken_near(places, f)
    with gzip.open(pages) as f:
        best = choose(places, found, read_titles(f), common)
    if len(places) < 400_000 or len(best) < 20_000:
        raise SystemExit(f"too little data: {len(places)} places, {len(best)} with a photo")
    with gzip.open(out, "wt", encoding="utf8") as f:
        for place, title in sorted({places[i][1]: title for i, (_, title) in sorted(best.items(), key=lambda b: b[1])}.items()):
            f.write(f"{place}\t{title}\n")
    count = collections.Counter(places[i][0] for i in best)
    print(f"{len(places)} places, photos for {dict(count)}")

if __name__ == "__main__":
    main()
