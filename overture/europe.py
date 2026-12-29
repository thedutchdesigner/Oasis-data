"""Official place lists of four European countries and regions for Oasis, used by specialist.py. world.py has five more, mexico.py one.

Only lists that are open for any use (commercial too), have coordinates and are kept up to date.
A place is added only when Oasis doesn't have one of the same kind close by yet (see NEAR): these lists
put a place up to a few hundred metres from where it's mapped, and the app only joins places within 25 m.

  frtour  France, DATAtourisme, the tourist offices' own list, Licence Ouverte 2.0
  filipas Finland, LIPAS, the register of sports and outdoor places (University of Jyväskylä), CC BY 4.0
  dkfa    Denmark, GeoFA, the municipalities' outdoor facilities (GeoDanmark), CC BY 4.0
  odh     South Tyrol, Open Data Hub, only the records marked CC0

Left out on purpose: campsites, museums, pools and chargers (Oasis lists only free ones and these lists don't
say what's free), places that say they cost money or aren't for everyone, and contact details of people.
"""
import concurrent.futures
import csv
import functools
import io
import json
import math
import os
import re
import subprocess
import tempfile
import time
import zlib

# Metres within which a place of the same kind (or one of the kinds named) counts as the same place.
NEAR = {
    "bakery": (80, ()), "benches": (25, ()), "bikerepair": (60, ()), "dogs": (120, ()), "gym": (150, ()),
    "icecream": (80, ()), "icerink": (250, ()), "library": (150, ()), "overnight": (150, ("camping", "campservice")),
    "pharmacy": (80, ()), "picnic": (100, ()), "playgrounds": (150, ()), "shelter": (100, ()), "sights": (120, ()), "sports": (150, ()),
    "aed": (60, ()), "museums": (200, ("galleries",)), "parks": (250, ("gardens",)), "showers": (60, ()),
    "swim": (200, ("summerswim",)), "toilets": (80, ()), "viewpoint": (200, ()), "water": (60, ()),
}
# Metres within which two rows of one list are the same place typed twice. Tables, benches and courts may be neighbours.
TWICE = {"benches": 10, "picnic": 25, "sports": 25, "icerink": 100, "overnight": 100, "library": 80}
REPOSITORY = "https://github.com/thedutchdesigner/oasis-data"


def line(text, limit=160):
    """One line of plain text, not cut in the middle of a word."""
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", str(text or ""))).strip(" ,;-")
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


def calm(name):
    """"AIRE DE JEUX" → "Aire de jeux"."""
    return name.capitalize() if len(name) > 4 and name == name.upper() else name


def web(url):
    url = str(url or "").strip()
    return url if re.fullmatch(r"https?://[^\s\"<>]{4,200}", url) else ""


# France: DATAtourisme. Its own kinds are broad ("PlayArea" also holds laser game halls), so the name must say it too.
FRANCE = "https://www.data.gouv.fr/api/1/datasets/r/cf247ad9-5bcd-4c8a-8f4d-f49f0803bca1"
CAMPER_STAY = re.compile(r"stationnement|accueil|nuit|emplacement|\bplaces?\b|aires? (de |pour )?camping.?cars?|camping.?car park|étape", re.I)
FRENCH = [  # DATAtourisme kind, what the name must say, what it mustn't, Oasis category, tags
    ("CamperVanArea", r"camping.?.?cars?|aire|stationnement|parking", r"camping(?!.?.?car)|pique|village|résidence|mobil.?home",
     "overnight", {"tourism": "caravan_site"}),
    ("PicnicArea", r"pique|picnic|\baires?\b|\btables?\b", r"camping|autoroute", "picnic", {"tourism": "picnic_site"}),
    ("PlayArea", r"aires? de jeu|\bjeux\b|playground", r"livret|laser|escape|salle|indoor|parc de loisirs|trampoline|structures? gonflable",
     "playgrounds", {"leisure": "playground"}),
    ("Library", r"biblio|m[ée]dia|lecture", r"bo[iî]te|troc|cabane", "library", {"amenity": "library"}),
    ("PublicLavatories", r"toilet|\bwc|sanitaire", r"camping", "toilets", {"amenity": "toilets"}),
]
VIEW = re.compile(r"panoram|point de vue|belv[ée]d[èe]re|table d.orientation|\bvues?\b", re.I)
POTABLE = re.compile(r"(?<!non )(?<!non-)(?<!pas )potable|halte gourde|gourde", re.I)


def french_place(row):
    """(category, name, tags) of a DATAtourisme row, None when it isn't a place for Oasis."""
    kinds = {k.rsplit("#", 1)[-1].rsplit("/", 1)[-1] for k in (row.get("Categories_de_POI") or "").split("|")}
    name = line(row.get("Nom_du_POI"), 90)
    about = f"{name} {row.get('Description') or ''}"
    if "PointOfView" in kinds and VIEW.search(name):
        return "viewpoint", name, {"tourism": "viewpoint"}
    if kinds & {"WaterSource", "Fountain"} and POTABLE.search(about) and not re.search(r"(non|pas)[ -]potable", about, re.I):
        return "water", name, {"amenity": "drinking_water"}
    for kind, says, not_says, category, tags in FRENCH:
        if kind in kinds and re.search(says, name, re.I) and not re.search(not_says, name, re.I):
            if category == "overnight" and not CAMPER_STAY.search(about):
                return None  # only emptying and filling the tanks
            return category, name, dict(tags)
    return None


def frtour(get):
    csv.field_size_limit(10**9)
    this_year = time.gmtime().tm_year
    for row in csv.DictReader(io.StringIO(get(FRANCE, timeout=900).decode("utf-8"))):
        if (row.get("Date_de_mise_a_jour") or "")[:4] < str(this_year - 2):
            continue
        found = french_place(row)
        try:
            lat, lon = float(row["Latitude"]), float(row["Longitude"])
        except (TypeError, ValueError):
            continue
        # The whole of France, islands and overseas too, but not 0,0 and swapped coordinates.
        if not found or not (-22 < lat < 52) or (lat == 0 and lon == 0):
            continue
        category, name, tags = found
        town = (row.get("Code_postal_et_commune") or "").split("#")[-1].strip()
        where = ", ".join(x for x in [line(row.get("Adresse_postale"), 90), town] if x)
        if where:
            tags["description"] = where
        site = next((web(p) for p in re.split(r"[#|]", row.get("Contacts_du_POI") or "") if web(p)), "")
        if site:
            tags["website"] = site
        yield category, f"frtour:{row['URI_ID_du_POI'].rstrip('/').rsplit('/', 1)[-1]}", lat, lon, calm(name), tags


# Finland: LIPAS type code → category and tags. Tennis courts and huts only when marked free to use.
LIPAS = "https://api.lipas.fi/v2/sports-sites?page-size=100&statuses=active&type-codes={codes}&page={page}"


def court(sport):
    return "sports", {"leisure": "pitch", "sport": sport}


FINLAND = {
    1310: court("basketball"), 1320: court("volleyball"), 1330: court("beachvolleyball"), 1340: court("soccer"),
    1370: court("tennis"), 1395: court("table_tennis"), 1120: court("multi"), 1150: court("skateboard"),
    1180: ("sports", {"leisure": "disc_golf_course", "sport": "disc_golf"}),
    1510: ("icerink", {"leisure": "ice_rink", "sport": "ice_skating"}), 1520: ("icerink", {"leisure": "ice_rink", "sport": "ice_skating"}),
    1530: ("icerink", {"leisure": "ice_rink", "sport": "ice_skating"}), 1540: ("icerink", {"leisure": "ice_rink", "sport": "ice_skating"}),
    1130: ("gym", {"leisure": "fitness_station"}),
    301: ("shelter", {"amenity": "shelter", "shelter_type": "lean_to"}), 302: ("shelter", {"amenity": "shelter", "shelter_type": "basic_hut"}),
    204: ("viewpoint", {"tourism": "viewpoint", "man_made": "tower"}),
}
MUST_BE_FREE = {1370, 302}
PUBLIC_OWNERS = {"city", "city-main-owner", "state", "municipal-consortium"}


def first_point(geometry):
    c = geometry.get("coordinates") or []
    while c and isinstance(c[0], list):
        c = c[0]
    return c[:2] if len(c) >= 2 else None


def finnish_place(item):
    kind = (item.get("type") or {}).get("type-code")
    p = item.get("properties") or {}
    free = p.get("free-use?")
    if kind not in FINLAND or free is False or (free is None and (kind in MUST_BE_FREE or item.get("owner") not in PUBLIC_OWNERS)):
        return None
    category, tags = FINLAND[kind][0], dict(FINLAND[kind][1])
    if free:
        tags["fee"] = "no"
    if p.get("ligthing?"):  # spelled this way in LIPAS
        tags["lit"] = "yes"
    return category, tags


def filipas(get):
    url = functools.partial(LIPAS.format, codes=",".join(map(str, FINLAND)))
    first = json.loads(get(url(page=1), timeout=60))
    pages = first["pagination"]["total-pages"]
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        rest = pool.map(lambda n: json.loads(get(url(page=n), timeout=60)), range(2, pages + 1))
        for page in [first, *rest]:
            for item in page["items"]:
                found = finnish_place(item)
                where = item.get("location") or {}
                shapes = (where.get("geometries") or {}).get("features") or []
                point = first_point(shapes[0].get("geometry") or {}) if shapes else None
                if not found or not point:
                    continue
                category, tags = found
                address = ", ".join(x for x in [line(where.get("address"), 90), line(where.get("postal-office"), 40)] if x)
                if address:
                    tags["description"] = address
                if web(item.get("www")):
                    tags["website"] = web(item["www"])
                yield category, f"filipas:{item['lipas-id']}", point[1], point[0], line(item.get("name"), 90), tags


# Denmark: GeoFA facility code → category and tags.
GEOFA = ("https://geofa.geodanmark.dk/ows/fkg/fkg/?service=WFS&version=1.1.0&request=GetFeature"
         "&typename=fkg.t_5800_fac_pkt&outputformat=application/json&srsName=EPSG:4326")
# Not used: 1402 "Blafferstoppested" looks like a camper stop but is a place to hitch a ride.
DENMARK = {
    1012: ("toilets", {"amenity": "toilets"}), 1222: ("water", {"amenity": "drinking_water"}),
    1031: ("playgrounds", {"leisure": "playground"}), 1041: ("playgrounds", {"leisure": "playground"}),
    1201: ("picnic", {"leisure": "picnic_table"}), 1022: ("picnic", {"leisure": "firepit"}), 1371: ("benches", {"amenity": "bench"}),
    3012: ("shelter", {"amenity": "shelter", "shelter_type": "lean_to"}), 3091: ("shelter", {"amenity": "shelter", "shelter_type": "basic_hut"}),
    1132: ("shelter", {"amenity": "shelter", "shelter_type": "picnic_shelter"}),
    2022: ("viewpoint", {"tourism": "viewpoint"}), 2012: ("viewpoint", {"tourism": "viewpoint", "man_made": "tower"}),
    1051: ("swim", {"leisure": "bathing_place"}), 1061: ("swim", {"leisure": "bathing_place"}), 1062: ("swim", {"leisure": "bathing_place"}),
    4222: ("gym", {"leisure": "fitness_station"}),
    1122: ("bikerepair", {"amenity": "bicycle_repair_station"}), 1191: ("dogs", {"leisure": "dog_park"}),
    4111: court("soccer"), 4132: court("petanque"), 4142: court("skateboard"),
}


def danish_place(p):
    if p.get("statuskode") != 3 or p.get("facil_ty_k") not in DENMARK or p.get("off_kode") != 1:
        return None
    category, tags = DENMARK[p["facil_ty_k"]][0], dict(DENMARK[p["facil_ty_k"]][1])
    said = f"{p.get('navn')} {p.get('beskrivels')} {p.get('lang_beskr')}"
    if p.get("betaling") == "Ja" or re.match(r"privat", said, re.I):
        return None
    if category == "water" and re.search("kirkegård", said, re.I) and not re.search("drikke", said, re.I):
        return None  # for watering the graves
    if p.get("betaling") == "Nej":
        tags["fee"] = "no"
    if p.get("doegnaab") == "Ja":
        tags["opening_hours"] = "24/7"
    access = {"Handicapegnet": "yes", "Handicapvenligt": "yes", "Delvist handicapegnet": "limited", "Ikke handicapegnet": "no"}
    if p.get("handicap") in access:
        tags["wheelchair"] = access[p["handicap"]]
    return category, tags


def dkfa(get):
    for f in json.loads(get(GEOFA, timeout=600))["features"]:
        p = f["properties"]
        found, point = danish_place(p), first_point(f.get("geometry") or {})
        if not found or not point:
            continue
        category, tags = found
        about = line(p.get("beskrivels") or p.get("lang_beskr"))
        if about:
            tags["description"] = about
        yield category, f"dkfa:{p['objekt_id']}", point[1], point[0], line(p.get("navn"), 90), tags


# South Tyrol: Open Data Hub tag → category and tags.
ODH = ("https://tourism.api.opendatahub.com/v1/ODHActivityPoi?pagesize=1000&active=true&pagenumber={page}"
       "&fields=Id,TagIds,GpsInfo,LicenseInfo,Detail.de.Title,Detail.en.Title,Detail.it.Title")
SOUTH_TYROL = {
    "wcs": ("toilets", {"amenity": "toilets"}), "refill points for drinking water": ("water", {"amenity": "drinking_water"}),
    "playgrounds": ("playgrounds", {"leisure": "playground"}), "viewpoints": ("viewpoint", {"tourism": "viewpoint"}),
    "ice skating": ("icerink", {"leisure": "ice_rink", "sport": "ice_skating"}),
    "forts castles": ("sights", {"historic": "castle", "description": "Free to see from outside. Going in may cost money."}),
    "churches monasteries": ("sights", {"historic": "church", "amenity": "place_of_worship"}),
    "monuments natural monuments": ("sights", {"historic": "monument"}),
    "bread and baked goods": ("bakery", {"shop": "bakery"}), "ice cream parlor": ("icecream", {"amenity": "ice_cream"}),
}


# The Hub's kinds hold the hotels and supermarkets that also have one, so these names must say what they are.
TYROL_NAME = {
    "bakery": (r"b[äa]ck|brot|panific|panett|konditor|pasticc", r"despar|\bspar\b|hotel"),
    "icecream": (r"\beis|gelat|ice", r"hotel|gasthaus|restaurant|pizzeria"),
    "playgrounds": (r"", r"indoor|hotel|gast(haus|hof)|restaurant|residence|camping|gehege|\balm\b|hütte"),
}


def tyrol_name(item):
    names = [line(item.get(f"Detail.{lang}.Title"), 90) for lang in ("de", "it", "en")]
    return next((n for n in names if n), "")


def tyrol_place(item):
    licence = item.get("LicenseInfo") or {}
    if licence.get("License") != "CC0" or licence.get("ClosedData"):
        return None
    tags = set(item.get("TagIds") or [])
    hit = next((SOUTH_TYROL[t] for t in SOUTH_TYROL if t in tags), None)
    if not hit:
        return None
    says, not_says = TYROL_NAME.get(hit[0], ("", "$^"))
    name = tyrol_name(item)
    if not re.search(says, name, re.I) or re.search(not_says, name, re.I):
        return None
    return hit[0], dict(hit[1])


def odh(get):
    page, pages = 1, 1
    while page <= pages:
        data = json.loads(get(ODH.format(page=page), timeout=120))
        pages = data["TotalPages"]
        for item in data["Items"]:
            found, spots = tyrol_place(item), item.get("GpsInfo") or []
            spot = next((s for s in spots if s.get("Gpstype") == "position"), spots[0] if spots else {})
            if not found or not spot.get("Latitude") or not spot.get("Longitude"):
                continue
            yield found[0], f"odh:{item['Id']}", spot["Latitude"], spot["Longitude"], tyrol_name(item), found[1]
        page += 1


# --- Only what Oasis doesn't have yet ---

@functools.lru_cache(maxsize=None)
def copy_of(branch):
    """A local copy of a published branch. Reading hundreds of squares one by one gets refused by GitHub."""
    folder = tempfile.mkdtemp(prefix=f"oasis-{branch}-")
    subprocess.run(["git", "clone", "-q", "--depth", "1", "--single-branch", "--branch", branch, REPOSITORY, folder],
                   check=True, timeout=1200)
    return folder


def published(folder):
    """A function that reads one published square: {category: [[id, lat, lon, ...]]}, empty when there's none."""
    with open(os.path.join(folder, "index.json"), encoding="utf-8") as fh:
        squares = json.load(fh)["cells"]

    def square(cell):
        if cell not in squares:
            return {}
        with open(os.path.join(folder, "cells", f"{cell}.bin"), "rb") as fh:
            return json.loads(zlib.decompress(fh.read(), -15))["c"]
    return square


def metres(lat1, lon1, lat2, lon2):
    return math.hypot((lat1 - lat2) * 111_195, (lon1 - lon2) * 111_195 * math.cos(math.radians(lat1)))


def only_new(rows, name, squares):
    """The rows with no place of the same kind close by, in the published squares or earlier in the list.
    `squares` are functions from published(); places of this same source don't count."""
    step = 0.0025  # degrees: every place within 250 m is in the 3 (north-south) by a few (east-west) boxes around
    known, read = {}, set()

    def box(lat, lon):
        return math.floor(lat / step), math.floor(lon / step)

    def learn(category, lat, lon):
        known.setdefault((category, *box(lat, lon)), []).append((lat, lon))

    def seen(category, lat, lon, reach):
        y, x = box(lat, lon)
        wide = math.ceil(reach / (111_195 * step * max(0.1, math.cos(math.radians(lat)))))
        return any(metres(lat, lon, *other) < reach for dy in (-1, 0, 1) for dx in range(-wide, wide + 1)
                   for other in known.get((category, y + dy, x + dx), ()))

    rows = list(rows)
    edge = 0.01
    cells = {f"{math.floor(lat + a)}_{math.floor(lon + b)}" for _, _, lat, lon, _, _ in rows
             for a in (-edge, edge) for b in (-edge, edge)}
    for square in squares:
        for cell in sorted(cells):
            for category, places in square(cell).items():
                for place in places:
                    if not str(place[0]).startswith(f"{name}:"):
                        learn(category, place[1] / 1e5, place[2] / 1e5)
    for category, pid, lat, lon, label, tags in rows:
        reach, also = NEAR[category]
        if any(seen(kind, lat, lon, reach) for kind in (category, *also)):
            continue
        if seen(("own", category), lat, lon, TWICE.get(category, 40)):
            continue
        learn(("own", category), lat, lon)
        yield category, pid, lat, lon, label, tags


def new_places(get, name, source):
    squares = [published(copy_of("data")), published(copy_of("overture"))]
    return only_new(source(get), name, squares)


REGISTERS = {name: functools.partial(new_places, name=name, source=source)
             for name, source in {"frtour": frtour, "filipas": filipas, "dkfa": dkfa, "odh": odh}.items()}
