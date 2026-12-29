"""Official place lists of Japan, Israel, Taiwan, Hong Kong and Great Britain for Oasis, used by specialist.py.

The same rules as europe.py: open for any use (commercial too), with coordinates, kept up to date, and only
places Oasis doesn't have one of the same kind close by of yet.

  jpopen  Japan, defibrillators and public toilets of the cities on BODIK and Tokyo's open data catalogue, CC BY.
          Each place names its city as the operator, for the credit.
  ildefi  Israel, "Where's Defi?" defibrillators, Open Data Commons Attribution License. Their notice has to stay
          with every copy, so each place carries it.
  twtour  Taiwan, Tourism Administration, attractions, Open Government Data License Taiwan 1.0
  hkgov   Hong Kong, public toilets, bathhouses and drinking water of the Food and Environmental Hygiene Department
          and the Leisure and Cultural Services Department, DATA.GOV.HK terms (name the source)
  gbplay  Great Britain, OS Open Greenspace play areas, Open Government Licence 3.0
          ("Contains OS data © Crown copyright and database right")

Left out on purpose: defibrillators in private homes and in vehicles, lists that weren't changed for three years,
attractions that charge, and Hong Kong's water points that only people who booked the place may use.
"""
import concurrent.futures
import csv
import functools
import io
import json
import re
import sqlite3
import struct
import tempfile
import time
import urllib.parse
import zipfile
import zlib

from defibrillators import week
from europe import line, new_places, web


def table(raw):
    """Rows of a CSV in one of the encodings used in Japan, headings without spaces around them."""
    for encoding in ("utf-16",) if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig", "cp932"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        return []
    return [{(k or "").strip(): (v or "").strip().strip('"') for k, v in row.items() if isinstance(v, str)}
            for row in csv.DictReader(io.StringIO(text))]


def number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


# Japan. Cities fill in the same national form, so one reader fits all.
CATALOGUES = ["https://data.bodik.jp/api/3/action/package_search", "https://catalog.data.metro.tokyo.lg.jp/api/3/action/package_search"]
CC_BY = {"cc-by-40-intl", "cc-by", "cc-by-4.0"}
JAPAN = {"aed": "AED", "toilets": "トイレ"}
MOVES = re.compile(r"公用車|救急車|消防車|貸出|貸し出し|巡回|車載")
STAFF = re.compile(r"職員のみ|関係者のみ|一般.{0,4}不可|外部.{0,4}不可|休止|使用不可|使用していない|閉鎖中|廃止")
ALL_DAY = re.compile(r"^(24時間|２４時間|24h|終日|常時)(利用|使用)?(可能|可)?$", re.I)
DAYS = "月火水木金土日"
YES = {"有", "○", "〇", "1", "2", "3", "4", "可", "true", "TRUE"}


def japanese_hours(days, start, end, remark=""):
    """Hours only when they're plain; a list with exceptions like holidays stays without."""
    if ALL_DAY.match(remark) or ALL_DAY.match(start) or (days in ("全日、全時間",)):
        return "24/7"
    if remark not in ("", "0", "なし", "－", "-"):
        return None
    days = {"毎日": DAYS, "全日": DAYS, "": ""}.get(days, days)
    if not days or set(days) - set(DAYS):
        return None
    start, end = (re.sub(r"^(\d{1,2}:\d{2}):\d{2}$", r"\1", t) for t in (start, end))
    if re.fullmatch("0?0:00", start) and re.fullmatch("0?0:00", end):
        end = "24:00"
    return week({DAYS.index(d): [(start, end)] for d in days})


def japanese_place(category, row, city):
    """(name, tags) of a row, None when it's not for everyone or moves around."""
    name = line(row.get("名称"), 90)
    where = line(row.get("設置位置"), 120)
    said = " ".join(row.get(k, "") for k in ("名称", "設置位置", "備考", "利用可能日時特記事項", "利用可能時間特記事項"))
    if MOVES.search(said) or STAFF.search(said) or row.get("外部利用不可", "") not in ("", "0", "可", "利用可", "FALSE", "false"):
        return None
    if category == "aed":
        tags = {"emergency": "defibrillator"}
        if where or name:
            tags["defibrillator:location"] = ", ".join(x for x in (name, where) if x)[:160]
        hours = japanese_hours(row.get("利用可能曜日", ""), row.get("開始時間", ""), row.get("終了時間", ""),
                               row.get("利用可能日時特記事項", ""))
    else:
        tags = {"amenity": "toilets", "fee": "no"}
        if row.get("車椅子使用者用トイレ有無") in YES:
            tags["wheelchair"] = "yes"
        if row.get("乳幼児用設備設置トイレ有無") in YES:
            tags["changing_table"] = "yes"
        remark = row.get("利用可能時間特記事項", "").strip()
        hours = japanese_hours("毎日", row.get("利用開始時間", ""), row.get("利用終了時間", ""), remark)
    if hours:
        tags["opening_hours"] = hours
    address = line(row.get("住所") or row.get("所在地_連結表記"), 120)
    if address:
        tags["description"] = address
    tags["operator"] = city
    return name, tags


def japanese_lists(get):
    """(category, dataset id, city, newest CSV) of every list that's CC BY and changed in the last three years."""
    since, seen = str(time.gmtime().tm_year - 3), set()
    for catalogue in CATALOGUES:
        for category, word in JAPAN.items():
            start, count = 0, 1
            while start < count:
                found = json.loads(get(f"{catalogue}?q={urllib.parse.quote(word)}&rows=100&start={start}", timeout=120))["result"]
                count, start = found["count"], start + 100
                for d in found["results"]:
                    files = [r for r in d["resources"] if (r.get("format") or "").upper() == "CSV" and r.get("url")]
                    title = d.get("title") or ""
                    if d["id"] in seen or word not in title.upper().replace("ＡＥＤ", "AED") or not files \
                            or (d.get("license_id") or "").lower() not in CC_BY:
                        continue
                    changed = [(r.get("last_modified") or r.get("created") or "", r["url"]) for r in files]
                    if max(changed)[0] >= since:
                        seen.add(d["id"])
                        yield category, d["id"], (d.get("organization") or {}).get("title") or "", max(changed)[1]


def jpopen(get):
    def read(entry):
        try:
            return entry, table(get(urllib.parse.quote(entry[3], safe=":/?&=%"), timeout=30, tries=2))
        except Exception:  # noqa: BLE001 - counted below
            return entry, None
    lists = [x for x in japanese_lists(get) if x[2]]
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        pages = list(pool.map(read, lists))
    down = sum(rows is None for _, rows in pages)
    print(f"  Japan: {len(lists)} lists, {down} down", flush=True)
    if down > len(lists) * 0.1:
        raise ValueError(f"{down} of {len(lists)} lists down")
    ids = set()
    for (category, _, city, _), rows in pages:
        for row in rows or []:
            lat, lon = number(row.get("緯度")), number(row.get("経度"))
            if lat is None or lon is None or not (20 < lat < 46 and 122 < lon < 154):
                continue
            found = japanese_place(category, row, city)
            if found:
                key = zlib.crc32(f"{category}|{city}|{found[0]}|{row.get('設置位置')}|{lat:.4f}|{lon:.4f}".encode())
                if key in ids:
                    continue
                ids.add(key)
                yield category, f"jpopen:{key:08x}", lat, lon, "" if category == "aed" else found[0], found[1]


# Israel: "Where's Defi?", volunteers map every defibrillator and publish the list weekly.
DEFI = ("https://data.gov.il/api/3/action/datastore_search?resource_id=3f60d2fa-ca4c-49b7-84b2-34ddf1cf9206"
        "&limit=5000&offset={offset}")
HOME = re.compile(r"בית פרטי|דירה|דירת|בבית של|בביתו|בביתה|בית משפחת|איש קשר")
VEHICLE = re.compile(r"רכב|אמבולנס|ניידת|אופנוע|\bנייד\b|אוטובוס|משאית")


def israeli_place(row):
    said = " ".join(str(row.get(k) or "") for k in ("locationName", "locationDescription", "locationOpenHours"))
    if HOME.search(said) or VEHICLE.search(said) or (row.get("updatedAt") or "") < str(time.gmtime().tm_year - 5):
        return None
    tags = {"emergency": "defibrillator"}
    where = line(", ".join(str(row.get(k)) for k in ("locationName", "locationDescription") if row.get(k)))
    if where:
        tags["defibrillator:location"] = where
    if row.get("locationOpenAllDay") == "True" and not re.search("סגור|אינטרקום|קוד", said):  # locked, intercom, code
        tags["opening_hours"] = "24/7"
    street = " ".join(str(row.get(k)) for k in ("locationStreet", "locationNumber") if row.get(k))
    address = line(", ".join(x for x in (street, str(row.get("locationCity") or row.get("indexCity") or "")) if x), 120)
    if address:
        tags["description"] = address
    tags["attribution"] = line(row.get("origin"), 400)
    return tags


def ildefi(get):
    offset, total = 0, 1
    while offset < total:
        page = json.loads(get(DEFI.format(offset=offset), timeout=120))["result"]
        total, offset = page["total"], offset + 5000
        for row in page["records"]:
            lat, lon, tags = number(row.get("lat")), number(row.get("lon")), israeli_place(row)
            if tags and lat and lon and 29 < lat < 34 and 34 < lon < 36.5:
                yield "aed", f"ildefi:{row['id']}", lat, lon, "", tags


# Taiwan: the tourism database. Its kinds are broad, so the name decides too.
ATTRACTIONS = "https://media.taiwan.net.tw/XMLReleaseAll_public/v2.0/Zh_tw/Attraction-json.zip"
TAIWAN = [  # kinds, what the name must say, what it mustn't, Oasis category, tags, only when marked free
    ({3, 4}, r"教堂|天主堂", r"博物", "sights", {"historic": "church", "amenity": "place_of_worship"}, False),
    ({3, 4}, r"[宮廟寺殿祠巖岩堂庵壇]$|城隍", r"博物|學堂|食堂|講堂|會堂|禮堂|紀念堂", "sights",
     {"historic": "temple", "amenity": "place_of_worship"}, False),
    ({3}, r"牌樓|塔$|碑|城門|古城|砲台|砲臺|遺址|古厝|古墓|墓$|雕像|古橋", r"館|餐|民宿|工作", "sights", {"historic": "monument"}, False),
    ({3, 4, 6, 7, 8, 11, 15}, r"觀景|眺望|瞭望|展望台|觀日|看夜景|天空步道", r"餐|咖啡|民宿|飯店", "viewpoint", {"tourism": "viewpoint"}, False),
    ({15, 19, 7, 11, 27}, r"公園$", r"國家|主題|樂園|遊樂|動物|水上|地質|園區", "parks", {"leisure": "park"}, False),
    ({5, 25, 3}, r"博物館|文物館|美術館|故事館|展示館|文化館|紀念館|藝術館", r"觀光工廠", "museums", {"tourism": "museum"}, True),
]


def taiwanese_place(item):
    kinds, name = set(item.get("AttractionClasses") or []), item.get("AttractionName") or ""
    fee, free = item.get("FeeInfo") or "", item.get("IsAccessibleForFree")
    if item.get("ServiceStatus") != 1 or item.get("IsPublicAccess") != 1 or free is False or free == 0:
        return None
    if re.search(r"\d+ ?元|元/|\$ ?\d", fee):
        return None
    for among, says, not_says, category, tags, must_be_free in TAIWAN:
        if kinds & among and re.search(says, name) and not re.search(not_says, name) and (free or not must_be_free):
            return category, {**tags, **({"fee": "no"} if free else {})}
    return None


def twtour(get):
    with zipfile.ZipFile(io.BytesIO(get(ATTRACTIONS, timeout=300))) as z:
        data = json.loads(z.read("AttractionList.json").decode("utf-8-sig"))
    for item in next(v for v in data.values() if isinstance(v, list)):
        found, lat, lon = taiwanese_place(item), number(item.get("PositionLat")), number(item.get("PositionLon"))
        if not found or not lat or not lon or not (21 < lat < 27 and 118 < lon < 123):
            continue
        category, tags = found
        p = item.get("PostalAddress") or {}
        address = line("".join(p.get(k) or "" for k in ("City", "Town", "StreetAddress")), 120)
        if address:
            tags["description"] = address
        if web(item.get("WebsiteURL")):
            tags["website"] = web(item["WebsiteURL"])
        yield category, f"twtour:{item['AttractionID'].removeprefix('Attraction_')}", lat, lon, line(item["AttractionName"], 90), tags


# Hong Kong.
HYGIENE = "https://www.fehd.gov.hk/english/map/fehd_map_e.xml"
WATER = {"lcsd": "https://www.lcsd.gov.hk/datagovhk/fac-wd/lcsd_wd_en.csv",
         "fehd": "https://www.fehd.gov.hk/datagovhk/water_dispenser/english/waterdispenser.csv"}
BOOKED = re.compile(r"for use by|only used for booking|suspen|closed|not in use|out of (order|service)", re.I)


def hong_kong_toilets(xml):
    """(id, lat, lon, name, address, has a bathhouse) of the public toilets that are open."""
    for block in re.findall(r"<map>.*?</map>", xml, re.S):
        def field(tag):
            m = re.search(f"<{tag}>(.*?)</{tag}>", block, re.S)
            return line((m[1] if m else "").replace("&amp;", "&").replace("&apos;", "'"), 120)
        spot = re.fullmatch(r"(2\d\.\d+),\s*(11\d\.\d+)", field("map_coordinate"))
        if field("map_type") != "toilet" or not spot or re.search(r"suspension|clos|demolish", field("remarks_e"), re.I):
            continue
        yield field("mapID"), float(spot[1]), float(spot[2]), field("name_e"), field("address_e"), field("openHr_e")


def hong_kong_water(row):
    """Tags of a water point, None when it isn't for everyone."""
    if BOOKED.search(row.get("Remarks") or "") or "Event" in (row.get("Service Hours (From)") or ""):
        return None
    tags = {"amenity": "drinking_water"}
    where = line(row.get("Location of Water Dispenser"), 120)
    if where:
        tags["description"] = where
    if "fill" in (row.get("Type of Water Dispenser") or "").lower():
        tags["bottle"] = "yes"
    if not row.get("Service Hours (Exception)"):
        start, end = (re.sub(r":00$", "", t) if t.count(":") == 2 else t
                      for t in (row.get("Service Hours (From)") or "", row.get("Service Hours (To)") or ""))
        hours = week({d: [(start, end)] for d in range(7)})
        if hours:
            tags["opening_hours"] = hours
    return tags


def quoted_table(raw):
    """The Leisure Department's CSV wraps every whole line in quotes once more."""
    if raw[:2] not in (b"\xff\xfe", b"\xfe\xff"):
        return table(raw)
    lines = [text[1:-1].replace('""', '"') if text.startswith('"') and text.endswith('"') else text
             for text in raw.decode("utf-16").splitlines()]
    return [dict(row) for row in csv.DictReader(lines)]


def hkgov(get):
    for key, lat, lon, name, address, hours in hong_kong_toilets(get(HYGIENE).decode("utf-8", "replace")):
        tags = {"amenity": "toilets", "fee": "no"}
        if hours == "24 hours":
            tags["opening_hours"] = "24/7"
        if address:
            tags["description"] = address
        yield "toilets", f"hkgov:t{key}", lat, lon, name, tags
        if re.search("bathhouse", name, re.I):
            yield "showers", f"hkgov:b{key}", lat, lon, name, {**{k: v for k, v in tags.items() if k != "opening_hours"}, "amenity": "shower"}
    for office, url in WATER.items():
        for row in quoted_table(get(url)):
            lat, lon, tags = number(row.get("Latitude")), number(row.get("Longitude")), hong_kong_water(row)
            if tags and lat and lon and 22 < lat < 23 and 113 < lon < 115:
                name = line(row.get("Name of Building/Facility"), 90)
                key = f"{name}|{lat:.5f}|{lon:.5f}"
                yield "water", f"hkgov:w{zlib.crc32(f'{office}|{key}'.encode()):08x}", lat, lon, name, tags


# Great Britain: OS Open Greenspace, twice a year. The box around each play area is in front of its outline.
GREENSPACE = "https://api.os.uk/downloads/v1/products/OpenGreenspace/downloads?area=GB&format=GeoPackage&redirect"


def middle(shape):
    """(x, y, metres from the middle to a corner) of a GeoPackage shape with a box in its header."""
    order = "<" if shape[3] & 1 else ">"
    if (shape[3] >> 1) & 7 == 0:
        return None
    west, east, south, north = struct.unpack(order + "4d", shape[8:40])
    return (west + east) / 2, (south + north) / 2, ((east - west) ** 2 + (north - south) ** 2) ** 0.5 / 2


def gbplay(get):
    from pyproj import Transformer
    to_wgs = Transformer.from_crs("EPSG:27700", "EPSG:4326", always_xy=True)
    with zipfile.ZipFile(io.BytesIO(get(GREENSPACE, timeout=600))) as z, tempfile.NamedTemporaryFile(suffix=".gpkg") as file:
        file.write(z.read(next(n for n in z.namelist() if n.endswith(".gpkg"))))
        file.flush()
        rows = sqlite3.connect(file.name).execute(
            "select id, distinctive_name_1, geometry from greenspace_site where function = 'Play Space'").fetchall()
    for key, name, shape in rows:
        spot = middle(shape)
        # A play area of 200 m or more across is a whole park: its middle needn't be near the swings.
        if not spot or spot[2] > 100 or re.search(r"skate|bmx|golf|pump track|multi.?use", name or "", re.I):
            continue
        lon, lat = to_wgs.transform(*spot[:2])
        yield "playgrounds", f"gbplay:{key.lower()}", lat, lon, line(name, 90), {"leisure": "playground"}


REGISTERS = {name: functools.partial(new_places, name=name, source=source)
             for name, source in {"jpopen": jpopen, "ildefi": ildefi, "twtour": twtour, "hkgov": hkgov, "gbplay": gbplay}.items()}
