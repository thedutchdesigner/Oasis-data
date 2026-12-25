# Oasis data

Open place data for the Oasis app, rebuilt every week by GitHub Actions. Nothing here is
personal data: it is only map data from open sources.

## Overture layer (`overture` branch)

`index.json` and `cells/<lat>_<lon>.bin`, one file per 1° × 1° square: raw-deflate JSON
`{"v":1,"c":{category:[[id, lat×1e5, lon×1e5, name, tags, 0], ...]}}`.

- Built by `overture/build_overture.py` from the newest [Overture Maps](https://overturemaps.org)
  places release (`.github/workflows/build-overture.yml`, Tuesdays and on demand).
- Only the categories Oasis shows: drinking fountains, public toilets, libraries, galleries, parks, hiking trails, rest stops, viewpoints, monuments and ruins,
  playgrounds, dog parks, beaches, courts and skate parks, community gardens, food banks,
  book boxes, cafés, bakeries, post offices, ice cream, pharmacies, emergency departments and
  metro stations. Also castles, forts, lighthouses, temples, waterfalls, nature reserves,
  farmers' markets and ice rinks.
- `overture/specialist.py` adds official open datasets to the same squares, with an id prefix per source:
  France's defibrillators (`geodae:`), EU bathing water sites with their quality class (`eea:`),
  Swedish shelters, fire pits, privies, viewpoints and tent sites in protected areas (`senv:`)
  and Taiwan's public toilets (`twtoilet:`). A source that fails one week is skipped that week.
- The app adds these on top of OpenStreetMap and drops any that duplicate an OSM spot.

## Map packs (`data` branch)

The same kind of squares, built from OpenStreetMap for every category in `packs/categories.json`.
`packs/build_packs.py` streams the weekly planet file (`.github/workflows/build-packs.yml`,
Sundays and on demand); see `packs/README.md`.

## Walking routes (`trails` branch)

The line of every named walk and hike in OpenStreetMap, in 4096 small files: `lines/<relation id % 4096>.bin`,
raw-deflate JSON `{"v":1,"r":{"<relation id>":["<encoded polyline>", ...]}}`. Built by
`packs/build_trails.py` (`.github/workflows/build-trails.yml`, Sundays and on demand).

## Bike routes (`bikes` branch)

Every signed bike and mountain bike route in OpenStreetMap that has a name or a number, and the longer ones
without. The short stretches between numbered junctions (Netherlands, Belgium, Germany and others) are made into
round trips of 12 to 85 km, whose ids are above 2^42 and not OpenStreetMap's. The lines are in `lines/<relation id % 4096>.bin`, like the walking routes.
`cells/<lat>_<lon>.bin`, one per 1° × 1° square, lists the routes that pass through it: raw-deflate JSON
`{"v":1,"r":[["relation-<id>", name, tags, "<encoded polyline>"], ...]}`, where the polyline holds one point of
the route for every 0.02° it passes through. Built by `packs/build_bikeroutes.py`
(`.github/workflows/build-bikeroutes.yml`, Sundays and on demand).

## Licences

Map packs, walking routes and bike routes: © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), under the
[Open Database License (ODbL) 1.0](https://opendatacommons.org/licenses/odbl/1-0/).

Overture Maps places: © Overture Maps Foundation, under
[CDLA Permissive 2.0](https://cdla.dev/permissive-2-0/) and Apache 2.0, depending on the source
(see [Overture attribution](https://docs.overturemaps.org/attribution/)). Overture places
contain no OpenStreetMap data.

Specialist sources:
- Géo'DAE, Base Nationale des Défibrillateurs (Atlasanté, data.gouv.fr):
  [Licence Ouverte 2.0](https://www.etalab.gouv.fr/licence-ouverte-open-licence/).
- Bathing water quality, © European Environment Agency (EEA): [CC BY 4.0](https://www.eea.europa.eu/en/legal-notice).
- Friluftsliv, anordningar (Naturvårdsverket, Sweden): CC0.
- Public toilets (Ministry of Environment, Taiwan): [Open Government Data License, version 1.0](https://data.gov.tw/license).

The scripts in this repository are MIT licensed.
