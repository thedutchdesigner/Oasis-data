"""Makes venues_euskadi.json: names and positions of theatres, culture centres, libraries, churches and halls in the
Basque Country and Navarre, from Wikidata (CC0). Run it by hand when many venues are missing: venues_euskadi.py"""
import json, os, re, urllib.parse, urllib.request
from abroad import key

QUERY = """SELECT ?i ?p ?n WHERE { SERVICE wikibase:box { ?i wdt:P625 ?p .
 bd:serviceParam wikibase:cornerSouthWest "Point(-3.45 41.9)"^^geo:wktLiteral .
 bd:serviceParam wikibase:cornerNorthEast "Point(-0.9 43.5)"^^geo:wktLiteral . }
 ?i rdfs:label ?n . FILTER(LANG(?n) IN ("es","eu")) }"""
VENUE = re.compile(r"teatro|antzoki|kultur|cultura|museo|museum|biblio|liburutegi|areto|\bsala\b|palacio|jauregi|auditori|civico|gizarte|kursaal|eliza|iglesia"
                   r"|basilica|catedral|parroquia|fronton|kirol|polideport|plaza|gaztetxe|club|zentro|centro|gune|arena|estadio|conservatorio|casino|convent"
                   r"|monasterio|alhondiga|azkuna|tabakalera|civican|baluarte|torre|castillo|etxea|cine|zinema|jazz|cafe|kafe|bar\b|civivox|muxikebarri|bilborock|bilbaoarte|gazteszena|fundacion|hotel|parque|archivo|mediateca|ciudadela|ataria|ferreria|portalea|arkitekto|arquitecto")

request = urllib.request.Request("https://query.wikidata.org/sparql?format=json&query=" + urllib.parse.quote(QUERY), headers={"User-Agent": "oasis-data/1.0"})
places = {}
for row in json.loads(urllib.request.urlopen(request, timeout=90).read())["results"]["bindings"]:
    lon, lat = map(float, row["p"]["value"][6:-1].split())
    place = places.setdefault(row["i"]["value"], [[], round(lat, 5), round(lon, 5)])
    if row["n"]["value"] not in place[0]:
        place[0].append(row["n"]["value"])
# Some are in another country's notation or without a use here: streets and hills have no events.
kept = sorted((p for p in places.values() if any(VENUE.search(key(n)) for n in p[0])), key=lambda p: (p[0][0], p[1:]))
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "venues_euskadi.json"), "w") as fh:
    fh.write("[" + ",\n".join(json.dumps(p, ensure_ascii=False) for p in kept) + "]\n")
print(len(kept), "of", len(places))
