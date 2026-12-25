"""Builds Oasis's Overture layer: Overture Maps places for the app's categories, one file per
1° square, in the same format as the OSM packs.

Usage: build_overture.py RELEASE OUT_DIR [west,south,east,north]
Writes OUT_DIR/cells/<lat>_<lon>.bin (raw-deflate JSON {"v":1,"c":{category:[[id,lat_e5,lon_e5,
name,tags,0],...]}}) and OUT_DIR/index.json ({"v":1,"built":ISO,"release":RELEASE,"cells":{cell:bytes}}).

Overture places: CDLA Permissive 2.0 / Apache 2.0 (no OpenStreetMap data inside).
The app adds these on top of OpenStreetMap, dropping any that duplicate an OSM spot.
specialist.py adds official open datasets (France AEDs, EU bathing water, Sweden outdoor spots,
Taiwan toilets) to the same squares; see its header for sources and licences.
"""
import datetime, json, os, re, sys, zlib
import duckdb

# App category → (exact taxonomy.primary codes, codes that count anywhere in taxonomy.hierarchy).
# Only places that are free or public by nature, or plain utilities; Overture has no fee data,
# so paid-by-default things (campgrounds, parking, chargers, museums) are left out.
CATEGORIES = {
    "water": ({"drinking_fountain"}, set()),
    "toilets": ({"public_restroom"}, set()),
    "library": ({"library"}, set()),
    "galleries": ({"art_gallery"}, set()),
    "parks": ({"park", "state_park", "national_park", "nature_reserve"}, set()),
    "playgrounds": ({"playground"}, set()),
    "dogs": ({"dog_park"}, set()),
    "viewpoint": ({"scenic_viewpoint", "skyline", "lookout"}, set()),
    "walks": ({"hiking_trail", "recreational_trail_or_path"}, set()),
    "restarea": ({"rest_stop"}, set()),
    # Can cost money; the app says "Price unknown". Campgrounds are left out: many are for tents or cabins only.
    "overnight": ({"rv_park"}, set()),
    "sights": ({"monument", "sculpture_statue", "ruin", "castle", "palace", "fort", "lighthouse", "memorial_site",
                "buddhist_place_of_worship", "hindu_place_of_worship"}, set()),
    "swim": ({"beach"}, set()),
    "sports": ({"basketball_court", "skate_park", "beach_volleyball_court"}, set()),
    "gems": ({"community_garden", "petting_zoo", "waterfall"}, set()),
    # Seasonal layers in the app: harvest markets in autumn, ice rinks in winter.
    "harvest": ({"farmers_market"}, set()),
    "icerink": ({"ice_skating_rink"}, set()),
    "food": ({"food_bank"}, set()),
    "books": ({"community_book_box"}, set()),
    "coffee": (set(), {"cafe", "coffee_shop"}),
    "bakery": (set(), {"bakery"}),
    "post": ({"post_office"}, set()),
    "icecream": ({"ice_cream_shop", "gelato_shop"}, set()),
    "pharmacy": ({"pharmacy"}, set()),
    "hospital": ({"emergency_department"}, set()),
    "subway": ({"metro_station"}, set()),
}
SPORT = {"basketball_court": "basketball", "skate_park": "skateboard", "beach_volleyball_court": "beachvolleyball"}
MIN_CONFIDENCE = 0.6
# Stricter where Overture mixes in look-alikes ("Technology Park", artist studios).
STRICTER = {"parks": 0.8, "galleries": 0.7, "sights": 0.85, "walks": 0.7,
            "harvest": 0.85, "icerink": 0.85}
# Stricter for one code inside a category.
CODE_STRICTER = {"nature_reserve": 0.85, "waterfall": 0.75}
# Overture has no prices: these are free to look at, but many sell tickets for the inside.
OUTSIDE_ONLY = {"castle", "palace", "fort", "lighthouse"}
# Codes that mix visitable places with offices, shops and clubs count only when the name says what it is.
# Overture's "cave" (mostly wine cellars), "historic_site" and "botanical_garden" are too noisy to use.
NAME_MUST_MATCH = {code: re.compile(pattern, re.I) for code, pattern in {
    # Overture files static holiday parks, cabins and dealers under "rv_park" too.
    "rv_park": r"\brv\b|\brvs\b|motor ?home|camper ?(park|plaats|stop|van)|wohnmobil|reisemobil|stellplatz|camping[- ]?cars?\b"
               r"|auto ?caravan|area (di )?sosta|sosta camper|rvパーク",
    "farmers_market": r"market|marché|markt|mercato|mercado|mercat|feira|marknad|torg|bazaar|pazar",
    "nature_reserve": r"reserve|réserve|reserva|riserva|reservat|naturschutz|nature|natuur|park|parc|marsh|moor|wetland|sanctuary",
    "buddhist_place_of_worship": r"temple|tempel|\bwat\b|pagoda|monastery|kloster|vihara|stupa|shrine|\bji\b|寺|วัด|chùa",
    "hindu_place_of_worship": r"temple|tempel|mandir|kovil|koil|\bpura\b|मंदिर",
}.items()}

# Overture files farms and their shops under many codes ("farm" also covers offices and private farms,
# "grocery_store" any shop), so only the name tells: name pattern → (app category, kind below).
NAMED_FARMS = [(re.compile(pattern, re.I), category, kind) for pattern, category, kind in [
    (r"kinderboerderij|stadsboerderij|petting (zoo|farm)|\bcity farm\b|streichelzoo", "gems", "petting_zoo"),
    (r"\bfarm ?shop|\bfarm store\b|hofl(a|ä)de(n|li)\b|boerderijwinkel|\blandwinkel\b|\bmelktap\b", "farmshops", "farm_shop"),
]]
FARM_CODES = {"farm", "dairy_farm", "farming_service", "produce_store", "greengrocer", "farmers_market", "grocery_store",
              "organic_grocery_store", "specialty_foods_store", "dairy_store", "cheese_shop", "butcher_shop",
              "convenience_store", "shopping"}
NOT_A_FARM_VISIT = re.compile(r"online|\.(com|ch|nl|de|at|co\.uk)\b", re.I)

# What a sight, artwork or nature spot is, as the OpenStreetMap tags the app reads (SightKind.swift).
KIND_TAGS = {
    "monument": {"historic": "monument"}, "sculpture_statue": {"historic": "memorial", "memorial": "statue"},
    "ruin": {"historic": "ruins"}, "castle": {"historic": "castle"}, "palace": {"historic": "palace"},
    "fort": {"historic": "fort"}, "lighthouse": {"historic": "lighthouse"}, "memorial_site": {"historic": "memorial"},
    "buddhist_place_of_worship": {"religion": "buddhist"}, "hindu_place_of_worship": {"religion": "hindu"},
    "community_garden": {"garden:type": "community"}, "petting_zoo": {"zoo": "petting_zoo"},
    "waterfall": {"waterway": "waterfall"}, "farm_shop": {"shop": "farm"}, "rv_park": {"tourism": "caravan_site"},
}

release, out = sys.argv[1], sys.argv[2]
bbox = [float(v) for v in sys.argv[3].split(",")] if len(sys.argv) > 3 else None
os.makedirs(os.path.join(out, "cells"), exist_ok=True)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import specialist  # noqa: E402 - specialist open datasets merged into the same squares
extra, extra_counts = specialist.load(bbox)

def named_farm(code, name):
    """(app category, kind) of a petting farm or farm shop, going by its name; None for anything else."""
    if code not in FARM_CODES or not name or NOT_A_FARM_VISIT.search(name):
        return None
    return next(((category, kind) for pattern, category, kind in NAMED_FARMS if pattern.search(name)), None)

exact = sorted(set().union(*(e for e, _ in CATEGORIES.values())))
family = sorted(set().union(*(f for _, f in CATEGORIES.values())))
con = duckdb.connect()
con.sql("INSTALL httpfs; LOAD httpfs; SET s3_region='us-west-2'; SET threads=8;")
src = f"read_parquet('s3://overturemaps-us-west-2/release/{release}/theme=places/type=place/*', hive_partitioning=1)"
cols = {r[0] for r in con.sql(f"DESCRIBE SELECT * FROM {src}").fetchall()}
print("columns:", sorted(cols), flush=True)
where = [f"confidence >= {MIN_CONFIDENCE}",
         f"(taxonomy.primary IN ({','.join(repr(c) for c in exact)}) OR list_has_any(taxonomy.hierarchy, [{','.join(repr(c) for c in family)}])"
         f" OR (taxonomy.primary IN ({','.join(repr(c) for c in sorted(FARM_CODES))})"
         f" AND regexp_matches(names.primary, '{'|'.join(p.pattern for p, _, _ in NAMED_FARMS)}', 'i')))"]
if "operating_status" in cols:
    where.append("coalesce(operating_status, 'open') = 'open'")
if bbox:
    w, s, e, n = bbox
    where.append(f"bbox.xmin >= {w} AND bbox.xmax <= {e} AND bbox.ymin >= {s} AND bbox.ymax <= {n}")
website = "websites[1]" if "websites" in cols else "NULL"
query = f"""
SELECT id, names.primary AS name, taxonomy.primary AS cat, taxonomy.hierarchy AS hier,
       (bbox.ymin + bbox.ymax) / 2 AS lat, (bbox.xmin + bbox.xmax) / 2 AS lon, {website} AS web, confidence AS conf,
       floor((bbox.ymin + bbox.ymax) / 2)::INT AS clat, floor((bbox.xmin + bbox.xmax) / 2)::INT AS clon
FROM {src}
WHERE {' AND '.join(where)}
ORDER BY clat, clon
"""
cur = con.execute(query)

def category(primary, hier):
    hier = set(hier or [])
    for key, (ex, fam) in CATEGORIES.items():
        if primary in ex or hier & fam:
            return key
    return None

index, cell, cats, total = {}, None, {}, 0
counts, samples = {}, {}

def flush():
    if cell is None:
        return
    for key, rows in extra.pop(cell, {}).items():
        cats.setdefault(key, []).extend(rows)
    if not cats:
        return
    body = json.dumps({"v": 1, "c": cats}, ensure_ascii=False, separators=(",", ":")).encode()
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    blob = c.compress(body) + c.flush()
    with open(os.path.join(out, "cells", cell + ".bin"), "wb") as fh:
        fh.write(blob)
    index[cell] = len(blob)

while True:
    rows = cur.fetchmany(50_000)
    if not rows:
        break
    for oid, name, primary, hier, lat, lon, web, conf, clat, clon in rows:
        farm = named_farm(primary, name)
        key, primary = farm or (category(primary, hier), primary)
        if key is None or lat is None or conf < CODE_STRICTER.get(primary, STRICTER.get(key, MIN_CONFIDENCE)):
            continue
        if primary in NAME_MUST_MATCH and not NAME_MUST_MATCH[primary].search(name or ""):
            continue
        here = f"{clat}_{clon}"
        if here != cell:
            flush()
            cell, cats = here, {}
        tags = {"source": "overture", **KIND_TAGS.get(primary, {})}
        if primary in SPORT:
            tags["sport"] = SPORT[primary]
        if primary in OUTSIDE_ONLY:
            tags["description"] = "Free to see from outside. Going in may cost money."
        if web:
            tags["website"] = web
        cats.setdefault(key, []).append([oid, round(lat * 1e5), round(lon * 1e5), name or "", tags, 0])
        total += 1
        counts[key] = counts.get(key, 0) + 1
        if len(samples.setdefault(key, [])) < 3:
            samples[key].append(f"{name} ({primary}, {lat:.4f},{lon:.4f})")
flush()
for cell in sorted(extra):  # squares with specialist places but no Overture ones
    cats = {}
    flush()
built = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
with open(os.path.join(out, "index.json"), "w") as fh:
    json.dump({"v": 1, "built": built, "release": release, "cells": index}, fh, separators=(",", ":"))
for key in sorted(counts, key=counts.get, reverse=True):
    print(f"{key:12} {counts[key]:>9}  e.g. {'; '.join(samples[key])}")
for name, n in extra_counts.items():
    print(f"specialist {name:9} {n:>9}")
total += sum(extra_counts.values())
print(total, "places in", len(index), "cells,", sum(index.values()) // 1_000_000, "MB", flush=True)
