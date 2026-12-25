# Oasis map packs

Weekly files with every free spot Oasis knows about, built from OpenStreetMap
(© OpenStreetMap contributors, ODbL).

- `categories.json`: categories and their filters, taken from the app
  (`python3 extract_categories.py <app>/WaterFinder.swiftpm/App categories.json`).
  Run it after changing categories and copy the result to `oasis-data`.
- `build_packs.py`: streams the weekly planet file from OpenStreetMap's public copy on Amazon S3
  and writes `cells/<lat>_<lon>.bin` (raw-deflate JSON) and `index.json`. It stops without
  publishing when anything is missing, because the app reads an absent square as "nothing here".
  `index.json` lists the categories the packs hold; the app asks the live map servers for
  trails until `walks` is in that list.
- `build_trails.py`: the route line of every walk and hike, read from the same planet file and written
  to 4096 small `lines/<n>.bin` files by relation id. The app opens one for the walk you tap.
- `build-trails.yml`: the weekly run for those lines; it publishes to the `trails` branch.
- `build_bikeroutes.py`: every bike and mountain bike route, from the same planet file: the lines, and per square
  the routes that pass through it. Needs `build_trails.py` next to it.
- `bike_tours.py`: makes round trips from the stretches between numbered bike junctions (Netherlands, Belgium, Germany
  and others) for `build_bikeroutes.py`, and names routes after the places they pass.
- `build-bikeroutes.yml`: the weekly run for those; it publishes to the `bikes` branch.
- `build-packs.yml`: the weekly GitHub Actions run; it publishes to the `data` branch.

The app reads `https://raw.githubusercontent.com/<owner>/oasis-data/data/index.json` and the squares around the user.
