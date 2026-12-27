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
  trails until `walks` is in that list, and for overnight parking until `overnight` is. It shows farm shops
  (`farmshops`) once they're in it. `sportsclubs` is never shown: with it the app
  can tell which sports fields belong to a club.
- `build-packs.yml`: the weekly GitHub Actions run; it publishes to the `data` branch.

The app reads `https://raw.githubusercontent.com/<owner>/oasis-data/data/index.json` and the squares around the user.
