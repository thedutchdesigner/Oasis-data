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
  trails until `walks` is in that list, and for overnight parking until `overnight` is. Farm shops
  (`farmshops`) and paid sights (`paidsights`, of which the app shows only the well-known ones) show up once
  they're in it.
- `find_photos.py`: finds a photo on Wikimedia Commons for viewpoints and beaches, by where it was taken and its
  file name, and writes `photos.tsv.gz`. `build_packs.py` adds the file name to the place as `oasis:photo`.
  Run by hand, about once a year.
- `boutiques.py`: which shops are boutiques, what kind, and their address and Instagram. `chains.txt` (from the
  name-suggestion-index) and `chains_extra.txt` (our own additions) are the brands left out. `boutiques` holds the clothes
  shops, for the app up to version 207; `indieshops` holds every kind, told apart by `wf:shop`.
- `build-packs.yml`: the weekly GitHub Actions run; it publishes to the `data` branch.

Playgrounds and parks also get `wf:area`: the square metres inside their outline, measured while building.
The app shows "Large playground" from it (`PlaceSize.swift`). Places without an outline don't have it.

The app reads `https://raw.githubusercontent.com/<owner>/oasis-data/data/index.json` and the squares around the user.
