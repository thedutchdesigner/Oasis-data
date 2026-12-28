"""Events from city permits: the four biggest Dutch cities publish every event that asks for a permit in
their official gazette, with a map position (officielebekendmakingen.nl, CC0, new ones every day).

Each city writes its notices in its own way, so each has its own reader below. A city that isn't in
CITIES is left out: without a reader the dates can't be trusted. The gazette says:
- Amsterdam: applications, and whether the permit was granted, refused or withdrawn;
- Rotterdam: granted permits;
- The Hague and Utrecht: applications only, never the answer. Those stay "applied".
It never gives a price. Now and then Amsterdam's description says it's free to get in.

Left out, going by the name and Amsterdam's description: private parties, parties for one street, company
and student events, promotion, filming, and permits that cover a whole season or year.

Every notice is opened once. `state` remembers what was in it: {id: event} or {id: 0} when it's of no use.
"""
import collections, datetime as dt, html, re, time, urllib.error, urllib.parse

SEARCH = "https://repository.overheid.nl/sru?"
CITIES = {"Amsterdam": "Amsterdam", "Rotterdam": "Rotterdam", "'s-Gravenhage": "Den Haag", "Utrecht": "Utrecht"}
BACK = 270            # days: notices older than this are for events that are over, nearly always
PAGE = 100
MOST_TIME = 75 * 60   # seconds: the first run reads some 2,400 notices, and the server doesn't like haste
LONG, LONGEST = 14, 130   # days: something longer than LONG has to be a thing that's open every day
FEWEST_VISITORS = 50

MONTHS = "januari februari maart april mei juni juli augustus september oktober november december".split()
DATE = r"(\d{1,2}) (" + "|".join(MONTHS) + r")(?: (20\d\d))?"
RANGE = re.compile(r"\b(?:tot en met|t/m|tot)\b")

PRIVATE = re.compile(
    r"straat ?-?(feest|bbq|borrel|diner|speeldag)|feest\w* .*(straat|laan|hof|singel|weg)\b|burendag|buurt ?-?(bbq|lunch|camping|picknick|diner|borrel)"
    r"|woonerf|\bbbq\b|bruiloft|trouw|huwelijk|wedding|verjaardag|birthday|\bjarig|\d+ jaar\b|office|kantoor|borrel|personeel|bedrijf|business"
    r"|besloten|\bvip\b|premi[eè]re|^opening\b|ontheffing|vergunning|programma|terras|promoti|activatie|sampling|campagne|werving|informatie|demonstratie"
    r"|photo|filmop|\bschool|school\b|juffen|introductie|eureka|uit-?week|lustrum|student|geneeskunde|\bopen dag\b|familiedag|\bagency\b"
    r"|t\.b\.d|testen|ingetrokken|geannuleerd|uitvaart|\brouw|(?<!\w)evenementen\b", re.I)
PRIVATE_ABOUT = re.compile(r"besloten|genodigden|op uitnodiging|invitation|personeel|medewerkers|werknemers|collega|relaties|onze klanten|netwerk"
                           r"|zakendoen|vrienden en familie|familie en vrienden|verjaardag|bruiloft|studenten|leden van", re.I)
# Free to get in, not free drinks or free planting.
FREE = re.compile(r"gratis (toegankelijk|bekijken|toegang|entree)|(toegang|entree|deelname)(:| is)? gratis|is een gratis [^.]{0,30}(festival|concert|markt)", re.I)
EVERY_DAY = re.compile(r"ijsbaan|schaats|on ice|kerst|winter|circus|kermis|licht|light|expo|tentoonstelling", re.I)
KINDS = [("winter market", r"(kerst|winter)\w*[ -]?\w*markt"), ("market", r"markt|market|beurs|bazaar"), ("fair", r"braderie|\bfair\b"),
         ("funfair", r"kermis"), ("circus", r"circus"), ("ice rink", r"ijsbaan|schaats|on ice"), ("light art", r"light festival|lumi[eè]re|lichtjes|light walk"),
         ("sport", r"run\b|loop\b|marathon|triathlon|duathlon|tocht\b|\bwalk\b|toernooi|\bcup\b|jumping|race\b|duik\b"), ("festival", r"festival|\bfest\b"),
         ("music", r"concert|muziek|jazz|\bdj\b"), ("party", r"disco|feest|party|aftelmoment|oud (en|&) (nieuw|vanaf nu)|carniv?al")]

# The permit has the organiser's office as the position: where it is instead, roughly, and what to say about that.
ROUTES = {"Amsterdam Light Festival": (52.3655, 4.9010, "A route along the canals in the city centre. The pin is only a rough position.")}


def kind_of(name):
    return next((kind for kind, words in KINDS if re.search(words, name, re.I)), "other")


def tidy(name):
    """The event's own name, without the codes that officials put around it."""
    name = re.sub(r"\s+", " ", name).split(" Datum van:")[0].strip()
    name = re.sub(r"^((upload_)+|(kd|[a-d]\+?)( evenement)? ?- )", "", name, flags=re.I)
    name = re.sub(r"\s*\((spec|gewijzigde versie|verzoek[^)]*|koningsdag: te laat|tweejaarlijks|werktitel)\)", "", name, flags=re.I)
    name = re.sub(r"\s+(b\.?v\.?|om \d.*uur)$", "", name, flags=re.I).strip(" .,-")
    # Some are typed without any capitals, or in nothing but.
    letters = [c for c in name if c.isalpha()]
    if len(letters) > 12 and " " in name and all(c.isupper() for c in letters):
        name = name.title()
    name = re.sub(r"\b(amsterdam|rotterdam|den haag|utrecht)\b", lambda m: m[0].title(), name)
    return (name[:1].upper() + name[1:])[:80]


def dates(text):
    """First and last day of each time it's on, from "5 juni 2026 ... tot en met 7 juni 2026", and how many
    days the longest "from ... to ..." covers: that can be a permit for a season, unlike days named one by one."""
    text = re.sub(r"(?<!\d)(\d\d?)-(\d\d?)-(20\d\d)", lambda m: f"{int(m[1])} {MONTHS[int(m[2]) - 1]} {m[3]}" if 0 < int(m[2]) < 13 else m[0], text.lower())
    # "van 9 tot en met 11 april 2027", "26 en 27 september 2026"
    text = re.sub(r"\b(\d{1,2}) (tot en met|t/m|tot|en) (?=\d{1,2} (" + "|".join(MONTHS) + r")(?: (20\d\d))?)",
                  lambda m: f"{m[1]} {m[3]} {m[4] or ''}".strip() + f" {m[2]} ", text)
    found = list(re.finditer(DATE, text))
    days, year = [], None
    for m in reversed(found):  # the year is often only written at the end
        year = int(m[3]) if m[3] else year
        if year is None:
            return [], 0
        try:
            days.insert(0, dt.date(year, MONTHS.index(m[2]) + 1, int(m[1])))
        except ValueError:
            return [], 0
    spans, i = set(), 0
    while i < len(days):
        joined = i + 1 < len(days) and RANGE.search(text[found[i].end():found[i + 1].start()])
        first, last = days[i], days[i + 1] if joined else days[i]
        if first > last:  # "28 december tot en met 3 januari 2027"
            first = first.replace(year=first.year - 1) if first.month > last.month else last
        spans.add((first, last))
        i += 2 if joined else 1
    # Days in a row are one stretch.
    merged = []
    for first, last in sorted(spans):
        if merged and first <= merged[-1][1] + dt.timedelta(days=1):
            merged[-1] = (merged[-1][0], max(last, merged[-1][1]))
        else:
            merged.append((first, last))
    return merged, max(((last - first).days for first, last in spans), default=0)


def hours(text):
    """"14:00", "20:30", when it's the same every time, and how many times that's written."""
    times = [f"{int(h):02}:{m}" for h, m in re.findall(r"\b(\d{1,2})[:.](\d\d)\b", text) if int(h) < 24 and int(m) < 60]
    pairs = list(zip(times[::2], times[1::2]))
    return (list(pairs[0]), len(pairs)) if len(times) % 2 == 0 and len(set(pairs)) == 1 and times[0] != times[1] else (None, 0)


def part(pattern, text):
    m = re.search(pattern, text, re.S)
    return m.group(1).strip() if m else ""


def read(city, title, text):
    """What a notice says: case number, name, days, hours and whether the permit is granted. None when it's unclear."""
    about, visitors = "", None
    if city == "Amsterdam":
        name = part(r"van (?:evenement|event) (.*?) ter hoogte van", text)
        when = part(r"(Datum van:.*?Datum t/m: \S+)", text).replace("Datum t/m:", "t/m")
        clock = part(r"(Tijd van:.*?Tijd tot: \S+)", text)
        about = part(r"Activiteiten: (.*?)(?:Verzonden naar|Ontvangen op|Kenmerk)", text)
        visitors = part(r"Bezoekers drukste moment: (\d+)", text)
        case = part(r"Kenmerk gemeente: (\S+)", text)
        if re.search(r"afgebroken|geweigerd|buiten behandeling|ingetrokken", title, re.I):
            status = "off"
        else:
            status = "granted" if re.search(r"\bVerleend\b", title) or re.search(r"\bVerleend: ", text) else "applied"
    elif city == "Rotterdam":
        name, case = title, part(r"Kenmerk: (\S+)", text)
        when = clock = part(r"Bijzonderheden(.*?)Kenmerk", text)
        status = "off" if re.search(r"te weigeren|in te trekken", text) else "granted" if "Verleend" in text else "applied"
    elif city == "Utrecht":
        name, case = part(r"Naam evenement ?: (.*?) Locatie", text), part(r"zaaknummer: (\S+)", text)
        when = clock = part(r"Data en tijden evenement(.*?)(?:Opbouw|De volgende|Reageren)", text)
        status = "applied"
    else:
        line, case = part(r"Algemene informatie (.*?) Ons kenmerk", text), part(r"Ons kenmerk: (\S+)", text)
        cut = re.search(r" (?:(?:op|van|vanaf|tussen) )?\d{1,2} (?:(?:tot|t/m|en|" + "|".join(MONTHS) + r")\b)", line)
        name, when, clock, status = (line[:cut.start()], line[cut.start():], "", "applied") if cut else ("", "", "", "applied")
    spans, longest = dates(when)
    if not case or (status != "off" and (not name or not spans)):
        return None
    name = tidy(name)
    clock, times = hours(clock)
    # "Van 4 juli 12:00 uur tot 6 juli 18:00 uur" has the first and the last hour, not those of each day.
    covered = sum((last - first).days + 1 for first, last in spans)
    one_night = covered == 2 and clock and clock[1] < "06:00"
    if city == "Utrecht" and times < covered and not one_night:
        clock = None
    if clock and len(spans) == 1 and clock[1] < "06:00" and clock[1] < clock[0]:  # the night after its last day
        first, last = spans[0]
        spans = [(first, max(first, last - dt.timedelta(days=1)))]
    return {"case": case, "name": name, "days": spans, "time": clock, "status": status, "longest": longest, "free": bool(FREE.search(about)),
            "private": bool(PRIVATE.search(name) or PRIVATE_ABOUT.search(about) or (visitors and int(visitors) < FEWEST_VISITORS))}


def is_wanted(e, contact):
    return not e["private"] and len(e["name"]) >= 3 and not contact.search(e["name"]) \
        and (e["longest"] <= LONG or (e["longest"] <= LONGEST and EVERY_DAY.search(e["name"])))


def notices(city, today, fetch):
    since, start = (today - dt.timedelta(days=BACK)).isoformat(), 1
    query = f'c.product-area==officielepublicaties AND dt.type==evenementenvergunning AND dt.date>={since} AND dt.creator=="{city}"'
    while True:
        page = fetch(SEARCH + urllib.parse.urlencode({"operation": "searchRetrieve", "version": "2.0", "maximumRecords": PAGE,
                                                       "startRecord": start, "query": query})).decode("utf-8", "replace")
        if "numberOfRecords" not in page:
            raise ValueError("no answer to the search")
        records = re.findall(r"<sru:record>.*?</sru:record>", page, re.S)
        yield from records
        if len(records) < PAGE:
            return
        start += PAGE


def look_up(city, record, fetch, today, contact):
    point = re.search(r"locatiepunt>([\d.]+) ([\d.]+)<", record)
    source = re.search(r'manifestation="xml">(.*?)<', record)
    link = re.search(r"<gzd:preferredUrl>(.*?)<", record)
    if not source or not link:
        return 0
    text = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", fetch(html.unescape(source[1])).decode("utf-8", "replace"))))
    e = read(city, html.unescape(part(r"<dcterms:title>(.*?)<", record)), text)
    if not e:
        return 0
    known = {"city": city, "case": e["case"], "status": e["status"], "date": part(r"<dcterms:available>(.*?)<", record)}
    if e["status"] == "off":
        return known
    if not point or not is_wanted(e, contact) or max(last for _, last in e["days"]) < today:
        return 0
    return {**known, "name": e["name"], "days": [[a.isoformat(), b.isoformat()] for a, b in e["days"]], "time": e["time"], "free": e["free"],
            "lat": round(float(point[1]), 5), "lon": round(float(point[2]), 5), "url": html.unescape(link[1])}


def patiently(job, waits=(5, 20, 60)):
    """Tries again when the server says it's too busy, or drops the connection."""
    for wait in waits:
        try:
            return job()
        except urllib.error.HTTPError as error:
            if error.code not in (429, 500, 502, 503, 504):
                raise
            after = error.headers.get("Retry-After") or ""
            time.sleep(min(int(after), 120) if after.isdigit() else wait)
        except OSError:
            time.sleep(wait)
    return job()


def permits(known, today, ahead, fetch, contact):
    """The events, and what to remember for the next run."""
    state, new = {}, {}
    for city in CITIES:
        try:
            records = {part(r"<dcterms:identifier>(.*?)<", record): record for record in patiently(lambda: list(notices(city, today, fetch)))}
        except Exception as error:
            print(f"  {city}: search failed, using what was known: {error}")
            state.update({k: v for k, v in known.items() if v and v["city"] == city})
            continue
        state.update({number: known[number] for number in records if number in known})
        unread = {number: (city, record) for number, record in records.items() if number not in known}
        new.update(unread)
        print(f"  {city}: {len(records)} notices, {len(unread)} new")
    # The latest first, whatever the city, for when there are too many for one run.
    failed, waiting, stop = collections.Counter(), 0, time.monotonic() + MOST_TIME
    for number in sorted(new, key=lambda n: [int(x) for x in re.findall(r"\d+", n)], reverse=True):
        if time.monotonic() > stop:
            waiting += 1
            continue
        try:
            state[number] = patiently(lambda: look_up(*new[number], fetch, today, contact))
        except Exception as error:  # next time
            failed[str(error)[:60]] += 1
    print(f"  {waiting} left for the next run, {sum(failed.values())} couldn't be opened", dict(failed) or "")
    return listed(state, today, ahead), state


def listed(state, today, ahead):
    # The last word on each case counts: applied for, then granted or refused.
    cases = {}
    for number, e in sorted(((k, v) for k, v in state.items() if v), key=lambda x: (x[1]["date"], x[1]["status"] != "applied", x[0])):
        cases[(e["city"], e["case"])] = (number, e)
    horizon, out = (today + dt.timedelta(days=ahead)).isoformat(), []
    for number, e in sorted(cases.values(), key=lambda x: (x[1]["status"] != "granted", x[1]["date"], x[0])):
        if e["status"] == "off":
            continue
        days = [d for d in e["days"] if d[1] >= today.isoformat() and d[0] <= horizon]
        plain = re.sub(r"\W|20\d\d", "", e["name"].lower())
        # Asked for twice, or once more after a change.
        if not days or any(o["town"] == CITIES[e["city"]] and o["plain"] == plain and overlap(o["days"], days) for o in out):
            continue
        row = {"id": number, "kind": kind_of(e["name"]), "name": e["name"], "town": CITIES[e["city"]], "lat": e["lat"], "lon": e["lon"],
               "days": days, "permit": e["status"], "url": e["url"], "plain": plain}
        route = next((at for start, at in ROUTES.items() if e["name"].startswith(start)), None)
        if route:
            row["lat"], row["lon"], row["note"] = route
        if e["time"]:
            row["time"] = e["time"]
        if e.get("free"):
            row["fee"] = "no"
        out.append(row)
    return [{k: v for k, v in row.items() if k != "plain"} for row in out]


def overlap(a, b):
    return any(x[0] <= y[1] and y[0] <= x[1] for x in a for y in b)
