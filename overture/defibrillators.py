"""Official defibrillator registers for Oasis, used by specialist.py next to France's Géo'DAE.

Only registers that are open for any use (commercial too), have coordinates and are kept up to date.
Defibrillators in vehicles are left out: their position is a garage. So are those only staff may fetch.
All positions at one address become one place, the one that's always reachable first.

  aedcat  Catalonia, Generalitat de Catalunya, Departament de Salut, open information licence (name the source)
  aedmad  Community of Madrid, CC BY 4.0
  aedeus  Basque Country, Open Data Euskadi, CC BY 4.0
  aeder   Emilia-Romagna (Italy), regional register published by Comune di Bologna, CC BY 4.0
  aedvie  Vienna, Stadt Wien, CC BY 4.0
  aedbs   Basel, Kanton Basel-Stadt, CC BY 4.0
  aednyc  New York City, NYC Open Data (no restrictions on use)
  aedhk   Hong Kong, Fire Services Department, DATA.GOV.HK terms (name the source)

Looked at and left out: the Netherlands (HartslagNu), Belgium, Denmark, Norway, Sweden and the UK's The Circuit
don't allow it; Castile and León and Singapore have no coordinates; Bloemendaal's list is from 2018.
"""
import ast
import csv
import html
import io
import json
import re

DAYS = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]


def clean(text):
    """One line of text, without markup or fillers like "-" and "N/A"."""
    text = html.unescape(html.unescape(str(text or "")))
    text = re.sub(r"\s+", " ", re.sub(r"<br ?/?>", ", ", text)).strip(" ,;")
    return "" if text.lower() in ("-", "n/a", "na", "none", "null") else text


def calm(text, title=False):
    """Many registers are typed in capitals: "RECEPCIÓ" → "Recepció", and for names "Piazza Marconi"."""
    if len(re.findall(r"[^\W\d_]", text)) < 5 or text != text.upper():
        return text
    return text.title() if title else text.capitalize()


def number(value):
    try:
        return float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return None


def clock(text):
    """"8:00", "0800" → "08:00"; the last minute of the day counts as midnight. None if it isn't a time."""
    m = re.fullmatch(r"(\d{1,2}):?(\d{2})", text.strip())
    if not m or int(m[1]) > 24 or int(m[2]) > 59:
        return None
    return "24:00" if m[1] + m[2] == "2359" else f"{int(m[1]):02}:{m[2]}"


def week(ranges):
    """{day 0-6: [(from, to), ...]} as map-data hours ("Mo-Fr 08:00-14:00,15:00-17:30"). None when a time can't
    be read: unknown hours are better than wrong ones."""
    days = {}
    for day, spans in ranges.items():
        times = [(clock(a), clock(b)) for a, b in spans]
        if not times or any(not a or not b or a == b for a, b in times):
            return None
        days[day] = ",".join(f"{a}-{b}" for a, b in sorted(set(times)))
    if not days:
        return None
    if len(days) == 7 and set(days.values()) == {"00:00-24:00"}:
        return "24/7"
    rules, day = [], 0
    while day < 7:
        last = day
        while last < 6 and days.get(last + 1) == days.get(day):
            last += 1
        if day in days:
            rules.append(f"{DAYS[day]}{'-' + DAYS[last] if last > day else ''} {days[day]}")
        day = last + 1
    return "; ".join(rules)


ALWAYS = re.compile(r"(las )?24 ?(h|hs|hrs|horas|ordu)?\.?( ?[/,-]? ?(7|365)( ?d[ií]as)?( a la semana)?)?|24/7|h ?24|immer|always", re.I)


def hours_tags(text):
    """Free text as map-data hours when it says "always", else as words for the info sheet."""
    text = clean(text)
    if ALWAYS.fullmatch(text):
        return "24/7", ""
    return None, text


def place(lat, lon, name="", where="", address="", hours=None, hours_text="", indoor=None):
    return {"lat": number(lat), "lon": number(lon), "name": calm(clean(name), True)[:100], "where": calm(clean(where)),
            "address": calm(clean(address), True), "hours": hours, "hours_text": calm(clean(hours_text)), "indoor": indoor}


def spots(prefix, box, places):
    """One row per position, inside the register's own area only."""
    south, west, north, east = box
    at = {}
    for p in places:
        if p["lat"] is None or p["lon"] is None or not (south <= p["lat"] <= north and west <= p["lon"] <= east):
            continue
        at.setdefault((round(p["lat"] * 1e5), round(p["lon"] * 1e5)), []).append(p)
    for (lat, lon), here in at.items():
        first = min(here, key=lambda p: (p["hours"] != "24/7", not p["where"]))
        # Only those with the same name and hours, so the text never mixes up two of them.
        same = [p for p in here if all(p[k] == first[k] for k in ("name", "hours", "hours_text"))]
        tags = {"emergency": "defibrillator"}
        where = []
        for text in (p["where"] for p in same):
            if text and text.lower() not in (w.lower() for w in where):
                where.append(text)
        if where:
            tags["defibrillator:location"] = "; ".join(where)[:160]
        notes = [first["address"], first["hours_text"]]
        if any(notes):
            tags["description"] = ". ".join(n for n in notes if n)[:300]
        if first["hours"]:
            tags["opening_hours"] = first["hours"]
        if first["indoor"]:
            tags["indoor"] = first["indoor"]
        yield "aed", f"{prefix}:{lat},{lon}", lat / 1e5, lon / 1e5, first["name"], tags


IN_VEHICLE_ES = re.compile(r"veh[ií]c|matr[ií]cul|patrull|\bcoche\b|\bcotxe\b|furg[oó]|\bm[oòó]vil\b|\bm[oò]bil\b|autob[uú]s urbano|ambulancia sv", re.I)


def catalonia(get):
    names = ["dilluns", "dimarts", "dimecres", "dijous", "divendres", "dissabte", "diumenge"]
    rows = json.loads(get("https://analisi.transparenciacatalunya.cat/resource/wpud-ukyg.json?$limit=100000"))

    def places():
        for r in rows:
            where = clean(r.get("espai_fisic"))
            if r.get("vehicle") != "No" or IN_VEHICLE_ES.search(where):
                continue
            week_hours, known = {}, True
            for i in range(1, 15):
                day = (r.get(f"dia_{i:02}") or "").strip().lower()
                if day:
                    known = known and day in names
                    if known:
                        week_hours.setdefault(names.index(day), []).append(
                            (r.get(f"hora_inici_{i:02}") or "", r.get(f"hora_fi_{i:02}") or ""))
            street = " ".join(calm(clean(r.get(k)), True) for k in ("tipus_via", "nom_via", "numero_via") if clean(r.get(k)))
            yield place(r.get("latitud"), r.get("longitud"), r.get("nom_centre"), where,
                        ", ".join(x for x in (street, clean(r.get("municipi"))) if x),
                        # Often only Monday is filled in for "every day", so short weeks say nothing.
                        week(week_hours) if known and len(week_hours) >= 5 else None)
    return spots("aedcat", (40.5, 0.1, 42.9, 3.4), places())


def madrid(get):
    raw = get("https://datos.comunidad.madrid/dataset/d2478503-a4ae-4753-9540-9200071803c4/resource/"
              "94756e35-3059-451d-81a6-3427d2551de4/download/desfibriladores_externos_fuera_ambito_sanitario.csv")

    def places():
        for r in csv.DictReader(io.StringIO(raw.decode("utf-8-sig")), delimiter=";"):
            where, times = clean(r["direccion_ubicacion"]), clean(r["horario_acceso"])
            # Over 2,000 are on city buses, listed at the depot.
            if IN_VEHICLE_ES.search(where) or "AUTOBUS" in times.upper():
                continue
            hours, text = hours_tags(times)
            street = " ".join(clean(r[k]) for k in ("direccion_via_codigo", "direccion_via_nombre", "direccion_portal_numero") if clean(r[k]))
            yield place(r["direccion_latitud"], r["direccion_longitud"], "", where,
                        ", ".join(x for x in (street, clean(r["municipio_nombre"])) if x), hours, text)
    return spots("aedmad", (39.8, -4.7, 41.2, -3.0), places())


def basque(get):
    data = json.loads(get("https://opendata.euskadi.eus/contenidos/ds_localizaciones/desfibriladores/opendata/"
                          "desfibriladores.geojson").decode("utf-8-sig"))

    def places():
        for f in data["features"]:
            p = f["properties"]
            if not f.get("geometry") or IN_VEHICLE_ES.search(clean(p.get("ubicacion"))):
                continue
            hours, text = hours_tags(p.get("horario"))
            lon, lat = f["geometry"]["coordinates"][:2]
            yield place(lat, lon, p.get("organismo"), p.get("ubicacion"),
                        ", ".join(x for x in (clean(p.get("direccion")), clean(p.get("municipio"))) if x), hours, text)
    return spots("aedeus", (42.4, -3.5, 43.5, -1.7), places())


IN_VEHICLE_IT = re.compile(r"\bveicol|pattugli|autopattugl|(mezzo|postazione|dae) mobile|\bsu (mezzo|auto|ambulanza)\b|interno dell' ?auto\b|\btaxi\b", re.I)


def emilia_romagna(get):
    names = ["LUNEDI", "MARTEDI", "MERCOLEDI", "GIOVEDI", "VENERDI", "SABATO", "DOMENICA"]
    rows = json.loads(get("https://opendata.comune.bologna.it/api/explore/v2.1/catalog/datasets/progetto-dae/exports/json"))

    def opening(raw):
        try:
            listed = ast.literal_eval(raw) if raw else {}
            return week({names.index(day): [tuple(span.split("-")) for span in times.split("/")] for day, times in listed.items()})
        except (ValueError, SyntaxError, AttributeError):
            return None

    def places():
        for r in rows:
            if not r.get("geo_point") or IN_VEHICLE_IT.search(" ".join(clean(r.get(k)) for k in ("nome", "ubicazione", "note"))):
                continue
            yield place(r["geo_point"]["lat"], r["geo_point"]["lon"], r.get("nome"), r.get("ubicazione"),
                        ", ".join(x for x in (clean(r.get("indirizzo")), clean(r.get("citta"))) if x),
                        opening(r.get("orari")), r.get("note"))
    return spots("aeder", (43.7, 9.1, 45.2, 12.8), places())


def vienna(get):
    data = json.loads(get("https://data.wien.gv.at/daten/geo?service=WFS&request=GetFeature&version=1.1.0"
                          "&typeName=ogdwien:DEFIBRILLATOROGD&srsName=EPSG:4326&outputFormat=json"))

    def places():
        for f in data["features"]:
            p = f["properties"]
            address, _, name = (p.get("ADRESSE") or "").partition("<br>")
            # "Mo-So 0700-1900#1900-0700" and other wording stays as text.
            first, _, rest = (p.get("HINWEIS") or "").partition("<br>")
            hours = "24/7" if first.strip() == "immer" else None
            where = ", ".join(x for x in (clean(p.get("STOCK")), clean(p.get("INFO"))) if x)
            lon, lat = f["geometry"]["coordinates"][:2]
            yield place(lat, lon, name, where, address, hours, rest if hours else p.get("HINWEIS"))
    return spots("aedvie", (48.1, 16.1, 48.4, 16.6), places())


def basel(get):
    rows = json.loads(get("https://data.bs.ch/api/explore/v2.1/catalog/datasets/100019/exports/json"))

    def places():
        for r in rows:
            if not r.get("geo_point_2d"):
                continue
            hours, text = hours_tags(r.get("verfuegbarkeit"))
            street = " ".join(clean(r.get(k)) for k in ("strasse", "hausnummer") if clean(r.get(k)))
            yield place(r["geo_point_2d"]["lat"], r["geo_point_2d"]["lon"], r.get("standort"), r.get("bemerkungen"),
                        ", ".join(x for x in (street, clean(r.get("ort"))) if x), hours, text)
    return spots("aedbs", (47.5, 7.5, 47.65, 7.75), places())


def new_york(get):
    rows = json.loads(get("https://data.cityofnewyork.us/resource/2er2-jqsx.json?$limit=50000"))

    def places():
        for r in rows:
            if r.get("location_type") == "Residences":
                continue
            yield place(r.get("latitude"), r.get("longitude"), r.get("entity_name"), r.get("floor"),
                        ", ".join(x for x in (clean(r.get("address")), clean(r.get("borough"))) if x))
    return spots("aednyc", (40.4, -74.3, 41.0, -73.6), places())


def hong_kong(get):
    raw = get("https://es.hkfsd.gov.hk/aed_api/export_aed.php?lang=EN")

    def places():
        for r in csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))):
            remark = clean(r["Service Hour Remark"])
            if r["Person who has access to the AED"] == "Staff only" or "mobile clinic" in (r["AED Name"] + remark).lower():
                continue
            if r["Person who has access to the AED"] != "Anyone":
                remark = "Ask the staff for it. " + remark
            yield place(r["Location Google Map coordinate: latitude"], r["Location Google Map coordinate: longitude"],
                        r["AED Name"], r["Detailed location of the AED installed"], r["AED Address"], None, remark)
    return spots("aedhk", (22.1, 113.8, 22.6, 114.5), places())


REGISTERS = {"aedcat": catalonia, "aedmad": madrid, "aedeus": basque, "aeder": emilia_romagna,
             "aedvie": vienna, "aedbs": basel, "aednyc": new_york, "aedhk": hong_kong}
