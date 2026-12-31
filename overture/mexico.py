"""Pharmacies and libraries of Mexico for Oasis, used by specialist.py.

  mxdenue  DENUE, the statistics office's register of businesses and services, INEGI's terms of free use:
           name the source ("Source: INEGI, DENUE") and say that the data was changed.

The same rules as europe.py: only places Oasis doesn't have one of the same kind close by of yet. The register's
kinds are broad, so the name has to say it too. Left out on purpose: names, phone numbers and addresses of the
people behind a business, stalls, offices and warehouses, animal pharmacies, and libraries of schools.
"""
import concurrent.futures
import csv
import functools
import io
import re
import zipfile

from europe import line, new_places

STATES = [f"{n:02}" for n in range(1, 33) if n != 15] + ["15_1", "15_2"]
DENUE = "https://www.inegi.org.mx/contenidos/masiva/denue/denue_{state}_csv.zip"

KINDS = {  # activity code → category, tags, what the name must say, what it mustn't
    **dict.fromkeys(("464111", "464112"), (
        "pharmacy", {"amenity": "pharmacy"},
        r"\bFARMA(CIAS?|PRONTO|TODO|CENTER|MAS)?\b|BOTICA|DROGUER|PHARMACY|^(DR\.? )?SIMILARES",
        r"VETERIN|MASCOTA|OFICINA|BODEGA|ALMACEN|CORPORATIVO|DISTRIBUI|LABORATORIO|CEDIS|MAYOREO|NATURISTA|HOMEOPA|"
        r"DERMATOL|PRODUCTOS|CERRAD[AO]|PAPELERIA|ABARROTES|MERCADO|BAZAR|FARMACEUTIC")),
    **dict.fromkeys(("519211", "519212"), (
        "library", {"amenity": "library"},
        r"\bBIBLIOTECAS?\b",
        r"ESCUELA|ESCOLAR|UNIVERSI|FACULTAD|PRIMARIA|SECUNDARIA|PREPARATORIA|BACHILLER|COLEGIO|INSTITUTO|TECNOLOGIC|"
        r"NORMAL\b|CAMPUS|UNAM|\bIPN\b|ARCHIVO|OFICINA|DIRECCION|COORDINACION|CERRAD[AO]|TRIBUNAL|CONGRESO|JUDICIAL")),
}
SMALL = {"de", "del", "la", "las", "los", "el", "y", "e", "en", "a", "al", "con", "para", "por", "su", "tu"}
KEEP = {"IMSS", "ISSSTE", "ISSSTESON", "ISSEG", "GI", "YZA", "DIF", "II", "III", "IV", "VI", "VII", "XXI", "SA", "CV", "F", "FM"}


def tidy(name):
    """"FARMACIA DE LA PAZ" → "Farmacia de la Paz". Nothing for "FARMACIA SIN NOMBRE": it has no name."""
    name = re.sub(r"\bSIN NOMBRE\b", "", line(name, 90)).strip(" ,.-")
    words = [w if w in KEEP else w.lower() if n and w.lower() in SMALL else w.capitalize() for n, w in enumerate(name.split())]
    return "" if len(words) < 2 and name in ("FARMACIA", "FARMACIAS", "BIBLIOTECA", "BOTICA") else " ".join(words)


def mexican_place(row):
    """(category, name, tags) of a row with headings in capitals, None when it isn't a place for Oasis."""
    kind = KINDS.get(row.get("CODIGO_ACT"))
    name = row.get("NOM_ESTAB") or ""
    if not kind or row.get("TIPOUNIECO") != "Fijo":
        return None
    category, tags, says, not_says = kind
    if not re.search(says, name) or re.search(not_says, name):
        return None
    number = (row.get("NUMERO_EXT") or "").strip()
    street = " ".join(x for x in ((row.get("NOM_VIAL") or "").strip(), number if number != "0" else "") if x)
    town = (row.get("LOCALIDAD") or row.get("MUNICIPIO") or "").strip()
    tags = dict(tags)
    address = ", ".join(x for x in (tidy(street) if "NINGUNO" not in street else "", town) if x)
    if address:
        tags["description"] = line(address, 120)
    return category, tidy(name), tags


def state_places(get, state):
    """The places of one state. The files are large, so only what's needed is kept."""
    places = []
    with zipfile.ZipFile(io.BytesIO(get(DENUE.format(state=state), timeout=300))) as z:
        name = next(n for n in z.namelist() if "denue_inegi" in n and n.endswith(".csv"))
        with io.TextIOWrapper(z.open(name), encoding="latin-1", newline="") as text:
            rows = csv.reader(text)
            head = [h.strip().upper() for h in next(rows)]
            code = head.index("CODIGO_ACT")
            for values in rows:
                if len(values) != len(head) or values[code] not in KINDS:
                    continue
                row = dict(zip(head, values))
                found = mexican_place(row)
                try:
                    lat, lon = float(row["LATITUD"]), float(row["LONGITUD"])
                except ValueError:
                    continue
                if found and 14 < lat < 33 and -119 < lon < -86:
                    category, label, tags = found
                    places.append((category, f"mxdenue:{row['ID']}", lat, lon, label, tags))
    return places


def mxdenue(get):
    with concurrent.futures.ThreadPoolExecutor(3) as pool:  # a state that fails, fails the source: last week's copy stays
        for places in pool.map(functools.partial(state_places, get), STATES):
            yield from places


REGISTERS = {"mxdenue": functools.partial(new_places, name="mxdenue", source=mxdenue)}
