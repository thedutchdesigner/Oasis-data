"""Events outside the Netherlands, from open lists that may be stored and used commercially with credit:

- France: DATAtourisme, the national tourism data (Licence Ouverte 2.0)
- Basque Country and Navarre: Kulturklik (Euskadi.eus, CC BY 4.0). It only has the position of the town, so an event
  is listed when its venue is in venues_euskadi.json (made from Wikidata, CC0, by venues_euskadi.py).
- South Tyrol: Open Data Hub (CC0)
- Montreal: the city's public events (CC BY 4.0)
- Hong Kong: concerts, plays, films and exhibitions in public halls, museums and libraries, from the Leisure and Cultural
  Services Department on DATA.GOV.HK (free, also commercially, with credit). It has no position for most libraries: those are
  in venues_hongkong.json, by venue number (made from Wikidata, CC0).

Too many for one file on a phone, so they are written per square of one degree: abroad/<lat>_<lon>.json, named by the
south-west corner, {"v":1,"built":ISO,"events":[...]}. events.json lists the squares there are, as "squares".
An event has the same fields as a Dutch one, and "source": fr, eus, st, mtl or hk.
"""
import collections, csv, datetime as dt, html, io, json, math, os, re, time, unicodedata
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
AHEAD = 42            # days; the app shows five weeks
LONGEST = 45          # days: longer is something that's always there, not an event
MOST_DAYS = 12        # upcoming days listed per event
FEWEST = {"fr": 3000, "eus": 200, "st": 150, "mtl": 200, "hk": 120}  # fewer than this and something is wrong with the source
PER_PLACE = 40        # events at one spot: more is a venue's booking system

FRANCE = "https://www.data.gouv.fr/api/1/datasets/r/2c6023f2-ffce-4c1a-9728-bdc020e463b5"
EUSKADI = "https://api.euskadi.eus/culture/events/v1.0/events/upcoming?_elements=100&_page={}"
TYROL = "https://tourism.api.opendatahub.com/v1/Event?pagesize=500&active=true&begindate={}&enddate={}&pagenumber={}"
MONTREAL = "https://donnees.montreal.ca/dataset/6a4cbf2c-c9b7-413a-86b1-e8f7081e2578/resource/6decf611-6f11-4f34-bb36-324d804c9bad/download/evenements.csv"
HONG_KONG = "https://www.lcsd.gov.hk/datagovhk/event/{}.xml"

# Not something to go to for fun, or sold out or cancelled.
SKIP = re.compile(r"don du sang|collecte de sang|composteur|conseil municipal|\bcomplet\b|annul[ée]|report[ée]e?\b|vœux du maire"
                  r"|blutspende|abgesagt|annullat|cancelad|permanence|braderie de vêtements|recrutement|^menus?\b|r[ée]union d.information", re.I)
CLOCK = re.compile(r"([01]?\d|2[0-3]):([0-5]\d)")


def key(text):
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def clean(text):
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>|\((?:Kopie|copia|copy)\)", " ", text or ""))).strip(" .-|")
    if len(text) > 2 and text[0] + text[-1] in ('""', "\u201c\u201d", "\u00ab\u00bb") and not re.search("[\"\u201c\u00ab]", text[1:-1]):
        text = text[1:-1].strip()
    letters = [c for c in text if c.isalpha()]
    if len(letters) > 8 and sum(c.isupper() for c in letters) > 0.8 * len(letters):
        text = text.capitalize()
    return text if len(text) <= 90 else text[:88].rsplit(" ", 1)[0].rstrip(" ,:-") + "\u2026"


def link(url):
    url = (url or "").strip()
    url = re.sub(r"[?&]utm_.*$", "", url)
    return url if re.match(r"https?://[^\s\"<>]+\.[^\s\"<>]+$", url) and len(url) < 300 else None


def soon(spans, today):
    """The days that count: still to come, close enough and not too long."""
    end = today + dt.timedelta(days=AHEAD)
    kept = set()
    for a, b in spans:
        try:
            first, last = dt.date.fromisoformat(a[:10]), dt.date.fromisoformat(b[:10])
        except ValueError:
            continue
        if today <= last and first <= end and 0 <= (last - first).days <= LONGEST:
            kept.add((first.isoformat(), last.isoformat()))
    return kept


def hours(text):
    """["19:00"] when only the start is known: the app wants both, so then it goes in the note."""
    found = [f"{int(h):02}:{m}" for h, m in CLOCK.findall(text or "")]
    return found if 1 <= len(found) <= 2 and len(set(found)) == len(found) else []


def event(source, number, kind, name, town, lat, lon, days, url=None, time=None, note=None, fee=None):
    row = {"id": f"{source}-{number}", "source": source, "kind": kind, "name": clean(name), "town": clean(town),
           "lat": round(float(lat), 5), "lon": round(float(lon), 5), "days": sorted(days)}
    time = time or []
    if len(time) == 2:
        row["time"] = time
    elif time:
        note = f"Starts at {time[0]}" + (f". {note}" if note else "")
    row.update({k: v for k, v in (("url", link(url)), ("note", note), ("fee", fee)) if v})
    return row


# --- France

FRENCH = [  # the first that fits
    ("winter market", None, r"march[ée]s? de no[eë]l|village de no[eë]l"),
    ("ice rink", None, r"\bpatinoire"),
    ("light art", None, r"\billumination|f[êe]te des lumi[èe]res"),
    ("market", {"Market", "BricABrac", "GarageSale"}, r"^march[ée]\b|brocante|vide[- ]grenier|bourse aux"),
    ("music", {"Concert", "Opera"}, r"\bconcerts?\b"),
    ("fair", {"FairOrShow", "Carnival"}, r"carnaval|f[êe]te foraine"),
    ("festival", {"Festival"}, r"\bfestival"),
    ("party", None, r"\bsoir[ée]e dansante|\bbal\b|r[ée]veillon"),
    ("sport", {"SportsCompetition", "SportsDemonstration"}, r"\btrail\b|marathon"),
]
FRENCH_KINDS = {"CulturalEvent", "SaleEvent", "SportsEvent", "SocialEvent", "ShowEvent", "Concert", "Festival", "Exhibition",
                "Market", "ScreeningEvent", "TheaterEvent"}
NOT_FRENCH = {"Accommodation", "RentalAccommodation", "Traineeship", "Practice", "BusinessEvent", "Product", "Store", "FoodEstablishment"}


def french_kind(kinds, name):
    for kind, wanted, words in FRENCH:
        # Many put a plain evening under "Festival", so that needs the word itself.
        if re.search(words, name, re.I) or (wanted and wanted & kinds and kind != "festival"):
            return kind
    return "other"


def france(fetch, today, data=None):
    csv.field_size_limit(10 ** 8)
    out = []
    text = io.TextIOWrapper(io.BytesIO(data or fetch(FRANCE, 300)), encoding="utf-8-sig", newline="")
    for r in csv.DictReader(text):
        days = soon(re.findall(r"(\d{4}-\d\d-\d\d)<->(\d{4}-\d\d-\d\d)", r["Periodes_regroupees"]), today)
        if not days or not r["Latitude"] or not r["Longitude"]:
            continue
        kinds = set(re.findall(r"core#(\w+)", r["Categories_de_POI"]))
        if not kinds & FRENCH_KINDS or kinds & NOT_FRENCH:
            continue
        town = r["Code_postal_et_commune"].partition("#")[2]
        url = next(iter(re.findall(r"https?://[^#|\s]+", r["Contacts_du_POI"])), None)
        name = r["Nom_du_POI"]
        out.append(event("fr", r["URI_ID_du_POI"].rsplit("/", 1)[-1][:13], french_kind(kinds, name), name, town, r["Latitude"], r["Longitude"], days, url))
    return out


# --- Basque Country and Navarre

BASQUE = {"Concierto": "music", "Festival": "festival", "Fiestas": "festival", "Feria": "fair"}
GENERIC = {"de", "del", "la", "el", "los", "las", "y", "eta", "the", "centro", "cultural", "casa", "cultura", "kultur", "etxea", "etxe", "biblioteca",
           "liburutegia", "municipal", "udal", "udala", "teatro", "antzokia", "aretoa", "areto", "sala", "museo", "museoa", "iglesia", "eliza", "auditorio",
           "auditorioa", "civico", "gizarte", "plaza", "palacio", "jauregia", "polideportivo", "kiroldegia", "gazteluaren", "san", "santa", "cafe"}


def near(a, b):
    return math.hypot((a[0] - b[0]) * 111_320, (a[1] - b[1]) * 111_320 * math.cos(math.radians(a[0])))


def venue(names, town, at, venues):
    """The position of the venue, when one place near the town clearly has its name. None when unsure."""
    names = [re.sub(r"\([^)]*\)", " ", n or "") for n in names]
    # "Muxikebarri - Centro de Arte": the part before the dash is its name.
    for name in names + [n.split(" - ")[0] for n in names if " - " in n]:
        words = set(key(name).split())
        if not words:
            continue
        own = words - GENERIC - set(key(town).split())
        close = [v for v in venues if near(at, v[1:3]) < 9_000]
        same = [v for v in close if key(name) in {key(n) for n in v[0]}]
        if not same and own:
            def fits(n):
                theirs = set(key(n).split())
                return own <= theirs and theirs - GENERIC - set(key(town).split()) <= own | words
            same = [v for v in close if any(fits(n) for n in v[0])]
        # A library and the culture house around it can share a name; two far apart mean it's not clear which.
        if same and all(near(same[0][1:3], v[1:3]) < 250 for v in same):
            return same[0][1:3]
    return None


def basque(fetch, today, rows=None, venues=None):
    if rows is None:
        first = json.loads(fetch(EUSKADI.format(1), 60))
        rows = first["items"]
        for page in range(2, first["totalPages"] + 1):
            rows += json.loads(fetch(EUSKADI.format(page), 60))["items"]
    if venues is None:
        with open(os.path.join(HERE, "venues_euskadi.json")) as fh:
            venues = json.load(fh)
    out, unplaced = [], collections.Counter()
    for e in rows:
        days = soon([(e["startDate"], e["endDate"])], today)
        if not days or e.get("online") or not e.get("municipalityLatitude") or e["typeEs"] == "Formación":
            continue
        names = [e.get(k) for k in ("establishmentEs", "establishmentEu", "placeEs", "placeEu") if e.get(k)]
        town = e["municipalityEs"].split(" / ")[0].split("/")[0]
        at = venue(names, e["municipalityEs"], (float(e["municipalityLatitude"]), float(e["municipalityLongitude"])), venues)
        if at is None:
            unplaced[(names or ["no venue"])[0]] += 1
            continue
        fee = "no" if re.match(r"gratis\b", e.get("priceEs") or "", re.I) and "€" not in e["priceEs"] else None
        clock = hours(e.get("openingHoursEs"))
        # "17:00 / 20:00" is two shows, or two days with their own hour.
        if len(clock) == 2 and (days != {(d, d) for d, _ in days} or not re.search(r"\d ?h?\.? ?(-|\u2013|a|hasta) ?(las )?\d", e["openingHoursEs"])):
            clock = []
        out.append(event("eus", e["id"], BASQUE.get(e["typeEs"], "other"), e["nameEs"], town, *at, days,
                         e.get("sourceUrlEs") or e.get("urlEventEs"), clock, clean(names[0]), fee))
    print("  Basque events without a clear position:", sum(unplaced.values()), unplaced.most_common(12))
    return out


# --- South Tyrol

def tyrol(fetch, today, rows=None):
    if rows is None:
        rows, page, pages = [], 1, 1
        while page <= pages:
            answer = json.loads(fetch(TYROL.format(today, today + dt.timedelta(days=AHEAD), page), 120))
            rows, page, pages = rows + answer["Items"], page + 1, answer["TotalPages"]
    out = []
    for e in rows:
        licence = e.get("LicenseInfo") or {}
        at = next(((g["Latitude"], g["Longitude"]) for g in e.get("GpsInfo") or [] if g.get("Latitude")), None)
        # "noi", "nobis" and others there list meetings in offices.
        if licence.get("License") != "CC0" or licence.get("ClosedData") or at is None or e.get("Source") not in ("lts", "trevilab"):
            continue
        detail = e.get("Detail") or {}
        name = next((detail[x]["Title"] for x in ("en", "de", "it") if (detail.get(x) or {}).get("Title")), e.get("Shortname"))
        dates = [d for d in e.get("EventDate") or [] if d.get("Cancelled") != "1" and not d.get("IsCancelled")]
        days = soon([(d["From"], d["To"]) for d in dates if d.get("From") and d.get("To")], today)
        if not name or not days:
            continue
        times = {(d.get("Begin") or "")[:5] + "-" + (d.get("End") or "")[:5] for d in dates}
        time = hours(times.pop()) if len(times) == 1 else []
        time = [] if time[:1] == ["00:00"] else time[:1] if time[1:] in (["00:00"], ["23:59"]) else time
        contact = next((c for x in ("en", "de", "it") if (c := (e.get("ContactInfos") or {}).get(x))), {})
        title = name.lower()
        kind = ("winter market" if re.search(r"christmas market|weihnachtsmarkt|christkindlmarkt", title) else "market" if re.search(r"market\b|markt\b", title)
                else "music" if re.search(r"concert|konzert|live ?music", title) else "festival" if "festival" in title
                else "sport" if re.search(r"\brace\b|world ?cup|\brun\b|marathon|hockey", title) else "other")
        out.append(event("st", e["Id"], kind, name, contact.get("City") or "South Tyrol", *at, days, contact.get("Url"), time))
    return out


# --- Montreal

NOT_MONTREAL = {"Informatique", "Soutien et échange", "Conseil et comité", "Rencontre avec personne élue", "Langues"}
MONTREAL_KINDS = {"Musique": "music", "Fête et marché": "festival", "Sport et plein air": "sport"}


def montreal(fetch, today, data=None):
    out = []
    for r in csv.DictReader(io.StringIO((data or fetch(MONTREAL, 120)).decode("utf-8-sig"))):
        days = soon([(r["date_debut"], r["date_fin"])], today)
        try:
            lat, lon = float(r["lat"]), float(r["long"])
        except ValueError:
            continue
        if not days or math.isnan(lat) or math.isnan(lon) or r["emplacement"] == "En ligne" or r["type_evenement"] in NOT_MONTREAL:
            continue
        at = r["titre_adresse"] if r["titre_adresse"] not in ("", "nan") else None
        out.append(event("mtl", r["url_fiche"].rsplit("-", 1)[-1], MONTREAL_KINDS.get(r["type_evenement"], "other"), r["titre"], "Montreal",
                         lat, lon, days, r["url_fiche"], None, clean(at) if at else None, "no" if r["cout"] == "Gratuit" else None))
    return out


# --- Hong Kong

HONG_KONG_KINDS = {"inc4sc1": "music", "inc4sc9": "music"}
NOT_HONG_KONG = re.compile(r"\b(class(es)?|courses?|training|audition)\b|\bself-?service\b|^(.{0,40}\W)?book display|^adult library", re.I)  # to sign up for week after week, or a shelf of books


def runs(days):
    """Days in a row are one stretch; two or three are shows of their own."""
    out, days = [], sorted(set(days))
    for day in days:
        if out and (day - out[-1][-1]).days == 1:
            out[-1].append(day)
        else:
            out.append([day])
    return [(d.isoformat(), d.isoformat()) for run in out if len(run) <= 3 for d in run] + [(r[0].isoformat(), r[-1].isoformat()) for r in out if len(r) > 3]


def hongkong(fetch, today, files=None, places=None):
    events, venues, dates = (ET.fromstring(x) for x in (files or [fetch(HONG_KONG.format(n), 60) for n in ("events", "venues", "eventDates")]))
    if places is None:
        with open(os.path.join(HERE, "venues_hongkong.json")) as fh:
            places = json.load(fh)
    halls = {}
    for v in venues:
        known, lat, lon = places.get(v.get("id")), v.findtext("latitude"), v.findtext("longitude")
        if lat and lon and 22 < float(lat) < 23 and 113 < float(lon) < 115:
            halls[v.get("id")] = (clean(v.findtext("venuee")), float(lat), float(lon))
        elif known:
            halls[v.get("id")] = (clean(v.findtext("venuee")), *known[1:])
    when = {e.get("id"): [dt.datetime.strptime(x.text, "%Y%m%d").date() for x in e if re.match(r"20[2-8]\d{5}$", x.text or "")] for e in dates}
    out = []
    for e in events:
        text = lambda tag: (e.findtext(tag) or "").strip()
        days, hall, name = soon(runs(when.get(e.get("id"), [])), today), halls.get(text("venueid")), text("titlee")
        # "... Venue Partnership Scheme: Lang Lang": the hall's scheme says nothing.
        name = clean(re.sub(r"^.*?\bScheme\b[^:\u2013\u2014-]{0,40}[:\u2013\u2014-]\s*(?=\S{3})", "", re.sub(r"^.*Proudly Sponsors:?\s*", "", name, flags=re.I)))
        if not days or not hall or NOT_HONG_KONG.search(name) or not name:
            continue
        name = re.sub(r"^\((.*)\)$", r"\1", name)
        found = CLOCK.findall(text("predateE"))
        clock = hours(text("predateE")) if len(found) == 1 or re.search(r"\d ?(-|\u2013|to) ?\d\d?:", text("predateE")) else []
        fee = "no" if re.match(r"free\b", text("pricee"), re.I) and "$" not in text("pricee") else None
        url = next((u for u in (text("urle"), text("tagenturle")) if re.match(r"https?://[^/]+/.", u)), None)
        kind = HONG_KONG_KINDS.get(text("cat2"), "music" if re.search(r"\bconcert\b", name, re.I) else "other")
        out.append(event("hk", e.get("id"), kind, name, "Hong Kong", hall[1], hall[2], days, url, clock, hall[0], fee))
    return out


# --- All of them

def together(events, today):
    """The same thing on several days is one event; so is the same line from two tourist offices."""
    found = {}
    for e in events:
        if len(e["name"]) < 4 or SKIP.search(e["name"]) or not (-90 < e["lat"] < 90 and -180 < e["lon"] < 180) or (abs(e["lat"]) < 1 and abs(e["lon"]) < 1):
            continue
        same = found.setdefault((key(e["name"]) or e["name"], round(e["lat"], 2), round(e["lon"], 2)), e)
        if same is not e:
            same["days"] = sorted({tuple(d) for d in same["days"] + e["days"]})
            if same.get("time") != e.get("time"):  # not the same every day
                same.pop("time", None)
            if (same.get("note") or "").startswith("Starts at") and same["note"] != e.get("note"):
                same["note"] = re.sub(r"^Starts at \d\d:\d\d(\. )?", "", same["note"])
                if not same["note"]:
                    same.pop("note")
            if same.get("fee") != e.get("fee"):
                same.pop("fee", None)
    spots = collections.Counter()
    out = []
    for e in sorted(found.values(), key=lambda e: (e["days"], e["id"])):
        # A day inside a longer stretch adds nothing.
        days = [d for d in e["days"] if not any(o != d and o[0] <= d[0] and d[1] <= o[1] for o in e["days"])]
        e["days"] = days[:MOST_DAYS]
        spot = (e["source"], round(e["lat"], 4), round(e["lon"], 4))
        spots[spot] += 1
        if spots[spot] <= PER_PLACE:
            out.append(e)
    return out


def square(lat, lon):
    return f"{math.floor(lat)}_{math.floor(lon)}"


def write(out_dir, previous, today, built, fetch):
    """Writes the squares and returns their names. A source that fails keeps its last list."""
    before = collections.defaultdict(list)
    folder = previous and os.path.join(previous, "abroad")
    if folder and os.path.isdir(folder):
        for name in os.listdir(folder):
            with open(os.path.join(folder, name)) as fh:
                for e in json.load(fh)["events"]:
                    before[e["source"]].append(e)
    squares = collections.defaultdict(list)
    for source, read in (("fr", france), ("eus", basque), ("st", tyrol), ("mtl", montreal), ("hk", hongkong)):
        began = time.time()
        try:
            events = together(read(fetch, today), today)
            if len(events) < FEWEST[source]:
                raise ValueError(f"only {len(events)} events")
            print(f"  {source}: {len(events)} events in {time.time() - began:.0f} s")
        except Exception as error:
            events = [e for e in before[source] if e["days"][-1][1] >= today.isoformat()]
            print(f"  {source} FAILED, keeping the last {len(events)}:", repr(error))
        for e in events:
            squares[square(e["lat"], e["lon"])].append(e)
    folder = os.path.join(out_dir, "abroad")
    os.makedirs(folder, exist_ok=True)
    for name, events in squares.items():
        with open(os.path.join(folder, name + ".json"), "w") as fh:
            json.dump({"v": 1, "built": built, "events": events}, fh, ensure_ascii=False, separators=(",", ":"))
    return sorted(squares)
