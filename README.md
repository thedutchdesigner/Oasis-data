# Oasis data

Open place data for the Oasis app, rebuilt every week by GitHub Actions. Nothing here is
personal data: it is only map data from open sources.

## Overture layer (`overture` branch)

`index.json` and `cells/<lat>_<lon>.bin`, one file per 1° × 1° square: raw-deflate JSON
`{"v":1,"c":{category:[[id, lat×1e5, lon×1e5, name, tags, 0], ...]}}`.

- Built by `overture/build_overture.py` from the newest [Overture Maps](https://overturemaps.org)
  places release (`.github/workflows/build-overture.yml`, Tuesdays and on demand).
- Only the categories Oasis shows: drinking fountains, public toilets, libraries, galleries, parks, hiking trails, rest stops, viewpoints, monuments and ruins,
  playgrounds, dog parks, beaches, courts and skate parks, community gardens,
  book boxes, cafés, bakeries, post offices, ice cream, pharmacies, emergency departments and
  metro stations. Also castles, forts, lighthouses, temples, waterfalls, nature reserves,
  farmers' markets, ice rinks and RV parks (whose names say so).
- `overture/specialist.py` adds official open datasets to the same squares, with an id prefix per source:
  France's defibrillators (`geodae:`), EU bathing water sites with their quality class (`eea:`),
  Swedish shelters, fire pits, privies, viewpoints and tent sites in protected areas (`senv:`)
  Taiwan's public toilets (`twtoilet:`) and eight official defibrillator registers (`aed…:`, see
  `overture/defibrillators.py` for the list and the rules for adding one). `overture/europe.py` adds the official
  place lists of France (`frtour:`), Finland (`filipas:`), Denmark (`dkfa:`) and South Tyrol (`odh:`), and only the
  places Oasis doesn't have nearby yet, in the map packs or in this layer. `overture/world.py` does the same for
  Japan (`jpopen:`), Israel (`ildefi:`), Taiwan (`twtour:`), Hong Kong (`hkgov:`) and Great Britain (`gbplay:`), and `overture/mexico.py` for
  Mexico's pharmacies and libraries (`mxdenue:`). When a source is down, its places from the last build that had them are kept
  (`specialist/` on the `overture` branch, or `overture/last-good/`).
- The app adds these on top of OpenStreetMap and drops any that duplicate an OSM spot.

## Map packs (`data` branch)

The same kind of squares, built from OpenStreetMap for every category in `packs/categories.json`.
`packs/build_packs.py` streams the weekly planet file (`.github/workflows/build-packs.yml`,
Sundays and on demand); see `packs/README.md`.

## Pop-ups and events (`events` branch)

`events.json`: `{"v":1,"built":ISO,"popups":[…],"events":[…]}`, rebuilt every night by
`events/build_events.py` (`.github/workflows/build-events.yml`).

- **Pop-ups** come from `events/popups.json`, kept by hand. To add one, add a line with its name, address, own web
  page, and `proof`: words on that page that show it's still about this shop, such as the address. Give it a last day
  (`end`) when the shop says one. The build looks up the position, opens each page again every night, and leaves a
  pop-up out when its last day is over, its page is gone, or nothing has confirmed it for 30 days and it has no last day.
  Use the shop's or organiser's page or a news article as the source; don't copy other people's lists.
- **Events** are Dutch markets, festivals, street fairs, funfairs and concerts for which a town closes a street, from
  the national road traffic database (NDW). It has the place and the days, not the programme.
  Amsterdam, Rotterdam, The Hague and Utrecht come from the event permits they publish instead (`events/permits.py`).
  `permit` says whether it's `granted` or only `applied` for. Neither source gives a price; `fee` is `no` when a permit says it's free to get in.
- **Other countries**: France, the Basque Country and Navarre, South Tyrol, Montreal and Hong Kong (`events/abroad.py`), in
  `abroad/<lat>_<lon>.json`, one file per square of one degree, named by its south-west corner. `squares` in
  `events.json` lists which there are. Basque events are listed only when their venue is found in
  `events/venues_euskadi.json`, because the source has the position of the town, not of the venue.

## Licences

Map packs: © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), under the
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
- Defibrillators in Catalonia, Generalitat de Catalunya, Departament de Salut:
  [open information licence](https://analisi.transparenciacatalunya.cat/d/wpud-ukyg), source named.
- Defibrillators in Madrid (Comunidad de Madrid), the Basque Country (Open Data Euskadi), Emilia-Romagna
  (regional register, Comune di Bologna), Vienna (Stadt Wien) and Basel (Kanton Basel-Stadt):
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Changed: vehicles left out, one place per position.
- Defibrillators in New York City (NYC REMSCO): [NYC Open Data](https://data.cityofnewyork.us/d/2er2-jqsx).
- Defibrillators in Hong Kong, Fire Services Department, via
  [DATA.GOV.HK](https://data.gov.hk/en/terms-and-conditions), which owns the rights to the data.
- Places in France, DATAtourisme (tourist offices, data.gouv.fr):
  [Licence Ouverte 2.0](https://www.etalab.gouv.fr/licence-ouverte-open-licence/).
- Sports and outdoor places in Finland, contains LIPAS data, [University of Jyväskylä](https://www.lipas.fi/):
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- Outdoor facilities in Denmark, GeoFA, [@geodanmark](https://www.geodanmark.dk/home/vejledninger/vilkaar-for-data-anvendelse/):
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- Places in South Tyrol, [Open Data Hub](https://opendatahub.com/) (LTS, IDM): CC0.
- Defibrillators and public toilets in Japan, open data of the cities and prefectures named as `operator`, via
  [BODIK](https://data.bodik.jp/) and [Tokyo's open data catalogue](https://catalog.data.metro.tokyo.lg.jp/):
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- Defibrillators in Israel, "Where's Defi?": [Open Data Commons Attribution License](https://defi.co.il/openuse).
  מקור המידע מפלטפורמת ״איפה דפי?״. אין להסיר כתב זה מכל עותק חלקי או מלא של המידע. השימוש בהתאם לרישיון: https://defi.co.il/openuse
- Attractions in Taiwan, Tourism Administration: [Open Government Data License, version 1.0](https://data.gov.tw/license).
- Toilets, bathhouses and drinking water in Hong Kong, Food and Environmental Hygiene Department and Leisure and
  Cultural Services Department, via [DATA.GOV.HK](https://data.gov.hk/en/terms-and-conditions), which owns the rights to the data.
- Play areas in Great Britain, OS Open Greenspace: contains OS data © Crown copyright and database right,
  [Open Government Licence 3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/).
- Pharmacies and libraries in Mexico. Source: INEGI, Directorio Estadístico Nacional de Unidades Económicas (DENUE):
  [terms of free use](https://www.inegi.org.mx/inegi/terminos.html). Names are tidied. INEGI doesn't endorse this selection.

These ten are changed: only some kinds of places, and only those not in the map packs yet. Because the map packs
are used for that comparison, the selection itself may also be reused under the ODbL 1.0.

Dutch events: [NDW](https://opendata.ndw.nu), CC0, and event permits from the
[official gazettes](https://data.overheid.nl/dataset/officiele-bekendmakingen), CC0. Positions of pop-ups: addresses from PDOK / Kadaster (BAG, public domain)
and swisstopo, © [swisstopo](https://www.swisstopo.admin.ch/en/terms-of-use-free-geodata-and-geoservices).

Events in other countries: [DATAtourisme](https://www.data.gouv.fr/datasets/datatourisme-la-plateforme-nationale-des-donnees-touristiques),
Licence Ouverte 2.0; [Kulturklik, Open Data Euskadi](https://opendata.euskadi.eus), CC BY 4.0, with venue positions from
[Wikidata](https://www.wikidata.org), CC0; [Open Data Hub South Tyrol](https://opendatahub.com), CC0; and
[Ville de Montréal](https://donnees.montreal.ca/dataset/evenements-publics), CC BY 4.0. Hong Kong: Leisure and
Cultural Services Department, via [DATA.GOV.HK](https://data.gov.hk/en-data/dataset/hk-lcsd-event-event-cultural), which own the rights to the data. Oasis picks from them, merges repeats and shortens names.

The scripts in this repository are MIT licensed.
