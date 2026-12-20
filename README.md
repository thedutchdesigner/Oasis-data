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
  metro stations.
- The app adds these on top of OpenStreetMap and drops any that duplicate an OSM spot.

## Licences

Overture Maps places: © Overture Maps Foundation, under
[CDLA Permissive 2.0](https://cdla.dev/permissive-2-0/) and Apache 2.0, depending on the source
(see [Overture attribution](https://docs.overturemaps.org/attribution/)). Overture places
contain no OpenStreetMap data. The scripts in this repository are MIT licensed.
