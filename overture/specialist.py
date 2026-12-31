"""Specialist open datasets for Oasis, merged into the same squares as the Overture layer.

Each source returns rows (category, id, lat, lon, name, tags). Ids carry a source prefix
("geodae:", "eea:", "senv:", "twtoilet:") so the app can credit each source by name.
A source that's down keeps its places from the last build that had them.

Sources and licences:
  geodae    France, Géo'DAE national defibrillator base (Atlasanté), Licence Ouverte 2.0
  eea       EU bathing water sites and their latest quality class (European Environment Agency), CC BY 4.0
  senv      Sweden, outdoor facilities in protected areas (Naturvårdsverket), CC0
  twtoilet  Taiwan, public toilets (Ministry of Environment), Open Government Data License Taiwan 1.0
  aed...    official defibrillator registers of eight more cities and regions, see defibrillators.py
  frtour, filipas, dkfa, odh  France, Finland, Denmark and South Tyrol, see europe.py
  jpopen, ildefi, twtour, hkgov, gbplay  Japan, Israel, Taiwan, Hong Kong and Great Britain, see world.py
  mxdenue   Mexico, pharmacies and libraries, see mexico.py
"""
import csv
import datetime
import functools
import gzip
import io
import json
import os
import re
import sys
import time
import zlib
import urllib.request

import defibrillators
import europe
import mexico
import world

UA = {"User-Agent": "oasis-data weekly build (github.com/thedutchdesigner/oasis-data)"}


def get(url, timeout=300, tries=3):
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
                return r.read()
        except Exception as error:  # noqa: BLE001 - network hiccups are retried
            if attempt == tries - 1:
                raise
            print(f"  retry {url[:80]}: {error}", flush=True)
            time.sleep(5 * (attempt + 1))


def num(value):
    try:
        return float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return None


# France: Géo'DAE. Working, validated, freely reachable defibrillators only (no mobile units, no duplicates).
def geodae():
    raw = get("https://www.data.gouv.fr/api/1/datasets/r/edb6a9e1-2f16-4bbf-99e7-c3eb6b90794c", timeout=600)
    csv.field_size_limit(10**9)
    for row in csv.DictReader(io.StringIO(raw.decode("utf-8-sig")), delimiter=";"):
        if row.get("c_etat_fonct") != "En fonctionnement" or row.get("c_etat_valid") != "validées":
            continue
        if row.get("c_acc_lib") != "t" or row.get("c_dae_mobile") == "t" or row.get("c_doublon") == "t":
            continue
        lat, lon = num(row.get("c_lat_coor1")), num(row.get("c_long_coor1"))
        if lat is None or lon is None or not (-90 < lat < 90 and -180 < lon < 180) or (lat == 0 and lon == 0):
            continue
        tags = {"emergency": "defibrillator", "access": "yes"}
        hours = (row.get("c_dispo_horaires") or "").strip()
        if hours and hours not in ("Mo-Su off", "OFF"):
            tags["opening_hours"] = hours
        place = row.get("c_acc") or ""
        if place == "Intérieur":
            tags["indoor"] = "yes"
        elif place == "Extérieur":
            tags["indoor"] = "no"
        where = (row.get("c_acc_complt") or "").strip()
        if where:
            tags["defibrillator:location"] = where[:160]
        if row.get("c_expt_rais"):
            tags["operator"] = row["c_expt_rais"].strip()[:80]
        street = " ".join(x for x in [(row.get("c_adr_num") or "").strip(), (row.get("c_adr_voie") or "").strip()] if x)
        town = (row.get("c_com_nom") or "").strip()
        if street or town:
            tags["description"] = ", ".join(x for x in [street, town] if x)
        yield "aed", f"geodae:{row['gid']}", lat, lon, "", tags


# EU: bathing water sites from the newest yearly EEA map service, with the latest quality class.
EEA = "https://water.discomap.eea.europa.eu/arcgis/rest/services/BathingWater"


def eea():
    services = json.loads(get(f"{EEA}?f=json"))["services"]
    years = sorted(int(m.group(1)) for s in services if (m := re.search(r"_WM_(\d{4})$", s["name"])))
    layer = f"{EEA}/BathingWater_Dyna_WM_{years[-1]}/MapServer/3"
    print(f"  EEA bathing water {years[-1]}", flush=True)
    offset = 0
    while True:
        page = json.loads(get(f"{layer}/query?where=1%3D1&outFields=bathingWaterIdentifier,bathingWaterName,"
                              f"bwWaterCategory,qualityStatus,latitude,longitude&returnGeometry=false"
                              f"&orderByFields=OBJECTID&resultOffset={offset}&resultRecordCount=2000&f=json"))
        features = page.get("features", [])
        for f in features:
            a = f["attributes"]
            lat, lon = num(a.get("latitude")), num(a.get("longitude"))
            if lat is None or lon is None or not a.get("bathingWaterIdentifier"):
                continue
            tags = {"leisure": "bathing_place"}
            quality = (a.get("qualityStatus") or "").strip()
            if quality in ("Excellent", "Good", "Sufficient", "Poor"):
                tags["water_quality"] = quality.lower()
            kind = (a.get("bwWaterCategory") or "").strip().lower()
            if kind in ("coastal", "lake", "river", "transitional"):
                tags["water"] = kind
            name = (a.get("bathingWaterName") or "").strip().title() if (a.get("bathingWaterName") or "").isupper() \
                else (a.get("bathingWaterName") or "").strip()
            yield "swim", f"eea:{a['bathingWaterIdentifier']}", lat, lon, name, tags
        if not features or not page.get("exceededTransferLimit") and len(features) < 2000:
            break
        offset += len(features)


# Sweden: Naturvårdsverket facilities in national parks and nature reserves (EPSG:3006).
SWEDEN = {
    ("Vindskydd", "Vindskydd"): ("shelter", {"amenity": "shelter", "shelter_type": "lean_to"}),
    ("Rastskydd", "Rastskydd"): ("shelter", {"amenity": "shelter"}),
    ("Raststuga", "Raststuga"): ("shelter", {"amenity": "shelter", "shelter_type": "basic_hut"}),
    ("Koja", "Koja"): ("shelter", {"amenity": "shelter", "shelter_type": "basic_hut"}),
    ("Rastplats", "Bänkbord"): ("picnic", {"leisure": "picnic_table"}),
    ("Rastplats", "Bord"): ("picnic", {"leisure": "picnic_table"}),
    ("Eldstad", "Eldstad"): ("picnic", {"amenity": "bbq", "fuel": "wood"}),
    ("Rastplats", "Bänk"): ("benches", {"amenity": "bench"}),
    ("Dass", "Dass"): ("toilets", {"amenity": "toilets", "toilets:disposal": "pitlatrine", "fee": "no"}),
    ("Toalett", "Toalett"): ("toilets", {"amenity": "toilets", "fee": "no"}),
    ("Utsikt", "Utsikt"): ("viewpoint", {"tourism": "viewpoint"}),
    ("Utsiktstorn", "Utsiktstorn"): ("viewpoint", {"tourism": "viewpoint", "man_made": "tower"}),
    ("Fågeltorn", "Fågeltorn"): ("viewpoint", {"tourism": "viewpoint", "man_made": "tower", "description": "Bird watching tower"}),
    ("Observationsplattform", "Observationsplattform"): ("viewpoint", {"tourism": "viewpoint"}),
    ("Badplats", "Badplats"): ("swim", {"leisure": "bathing_place"}),
    ("Tältplats", "Tältplats"): ("camping", {"tourism": "camp_site", "fee": "no"}),
}


def senv():
    from pyproj import Transformer
    to_wgs = Transformer.from_crs("EPSG:3006", "EPSG:4326", always_xy=True)
    data = json.loads(get("https://geodata.naturvardsverket.se/nedladdning/friluftsliv/Anordningar.geojson"))
    for f in data["features"]:
        p, g = f["properties"], f.get("geometry") or {}
        hit = SWEDEN.get(((p.get("TYP") or "").strip(), (p.get("UNDERTYP") or "").strip()))
        if not hit or g.get("type") != "Point" or not p.get("ANORDNING_ID"):
            continue
        key, base = hit
        lon, lat = to_wgs.transform(*g["coordinates"][:2])
        tags = dict(base)
        area = re.sub(r"\s*\(\d+\)$", "", p.get("SKYDDATOMRADE") or "").strip()
        if area:
            tags["note"] = area
        if p.get("BESKRIVNING"):
            tags["description"] = str(p["BESKRIVNING"]).strip()[:200]
        yield key, f"senv:{p['ANORDNING_ID']}", lat, lon, (p.get("ANORDNINGNAMN") or "").strip(), tags


# Taiwan: one row per toilet room ("Park-女廁"), so rooms at the same spot become one place.
TAIWAN = "https://data.moenv.gov.tw/api/v2/fac_p_07?api_key=af57253c-e838-46da-a1f5-12b43afd75f3&format=JSON&limit=1000&offset="


ROOM = re.compile(r"[-－\s]*(\d+F|B\d+)?[-－\s]*(男|女|混合|無障礙|性別友善|親子)?廁所?$")


def twtoilet():
    spots, offset = {}, 0
    while True:
        page = json.loads(get(TAIWAN + str(offset)))
        records = page if isinstance(page, list) else page.get("records", [])
        if not records:
            break
        for r in records:
            lat, lon = num(r.get("latitude")), num(r.get("longitude"))
            if lat is None or lon is None or not (21 < lat < 27 and 118 < lon < 123):
                continue
            full = (r.get("name") or "").strip()
            base = ROOM.sub("", full).strip(" -－") or full
            key = (base, round(lat, 3), round(lon, 3))
            spot = spots.setdefault(key, {"lat": lat, "lon": lon, "name": base, "tags": {"amenity": "toilets", "fee": "no"}})
            if str(r.get("diaper")) == "1":
                spot["tags"]["changing_table"] = "yes"
            if "親子" in (r.get("type") or ""):
                spot["tags"]["changing_table"] = "yes"
            if "無障礙" in (r.get("type") or ""):
                spot["tags"]["wheelchair"] = "yes"
            if r.get("address"):
                spot["tags"]["description"] = r["address"].strip()[:120]
        offset += len(records)
        if len(records) < 1000:
            break
    for (base, rlat, rlon), s in sorted(spots.items()):
        yield "toilets", f"twtoilet:{rlat:.3f},{rlon:.3f}:{zlib.crc32(base.encode()):08x}", s["lat"], s["lon"], s["name"], s["tags"]


SOURCES = {"geodae": geodae, "eea": eea, "senv": senv, "twtoilet": twtoilet,
           **{name: functools.partial(register, get) for name, register in {**defibrillators.REGISTERS, **europe.REGISTERS, **world.REGISTERS,
                                                                              **mexico.REGISTERS}.items()}}


# The copy of each source that goes along with every published build, for weeks when the source is down.
PUBLISHED = "https://raw.githubusercontent.com/thedutchdesigner/oasis-data/overture/specialist/"
# Used when there's no published copy either.
LAST_GOOD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "last-good")


def fresh(name, source):
    """All rows of a source: [category, id, lat_e5, lon_e5, name, tags]. Raises when it's down or empty."""
    rows = [[key, pid, round(lat * 1e5), round(lon * 1e5), label, {k: str(v) for k, v in tags.items() if v not in (None, "")}]
            for key, pid, lat, lon, label, tags in source()]
    if not rows:
        raise ValueError("no rows")
    return {"date": datetime.date.today().isoformat(), "rows": rows}


def last_copy(name):
    """The newest copy from a week when the source worked."""
    try:
        return json.loads(gzip.decompress(get(f"{PUBLISHED}{name}.json.gz", tries=2)))
    except Exception:  # noqa: BLE001 - not published yet, or GitHub is busy
        with open(os.path.join(LAST_GOOD, f"{name}.json.gz"), "rb") as fh:
            return json.loads(gzip.decompress(fh.read()))


def load(bbox=None, out=None):
    """All specialist rows grouped by 1° square: {"lat_lon": {category: [[id, lat_e5, lon_e5, name, tags, 0]]}}.
    A source that's down keeps its places from the last build that had them. With `out`, a copy of
    every source is written to out/specialist for next time."""
    cells, counts = {}, {}
    for name, source in SOURCES.items():
        started, n = time.time(), 0
        try:
            data = fresh(name, source)
        except Exception as error:  # noqa: BLE001 - one broken source must not stop the weekly build
            print(f"specialist {name}: down ({error})", flush=True)
            try:
                data = last_copy(name)
            except Exception as missing:  # noqa: BLE001
                print(f"specialist {name}: skipped, no earlier copy ({missing})", flush=True)
                continue
            print(f"specialist {name}: using the copy of {data['date']}", flush=True)
        if out:
            os.makedirs(os.path.join(out, "specialist"), exist_ok=True)
            with open(os.path.join(out, "specialist", f"{name}.json.gz"), "wb") as fh:
                fh.write(gzip.compress(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode(), 9, mtime=0))
        for key, pid, lat, lon, label, tags in data["rows"]:
            if bbox and not (bbox[0] <= lon / 1e5 <= bbox[2] and bbox[1] <= lat / 1e5 <= bbox[3]):
                continue
            cells.setdefault(f"{lat // 100_000}_{lon // 100_000}", {}).setdefault(key, []).append(
                [pid, lat, lon, label, {**tags, "source": name}, 0])
            n += 1
        counts[name] = n
        print(f"specialist {name:9} {n:>7} rows in {time.time() - started:.0f}s", flush=True)
    return cells, counts


if __name__ == "__main__":
    only = sys.argv[1:] or list(SOURCES)
    SOURCES = {k: v for k, v in SOURCES.items() if k in only}
    cells, counts = load()
    for c in list(cells)[:1]:
        for k, rows in cells[c].items():
            print(c, k, rows[:2])
    print(counts)
