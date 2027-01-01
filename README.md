# Chicagoland Food Pantries & Transit Access

An interactive map of 285+ food pantries across the Chicago metro area (within a 90-mile radius of downtown), cross-referenced against real CTA, Metra, and Pace transit lines.

- **Pantry data**: scraped and deduplicated from foodpantries.org across 156 Illinois cities, geocoded via the Census Bureau's batch geocoder (with an OpenStreetMap/Nominatim fallback)
- **Hours**: extracted and normalized from freeform pantry descriptions
- **Transit lines**: real CTA 'L', Metra, and Pace route geometries from the RTA's official ArcGIS feature service
- **Spatial join**: each pantry is checked against all transit lines to flag anything within a 0.5-mile walk
- **Interactive**: click a pantry for hours/phone/nearby transit; click a transit line for its current fare and a link to the official schedule

## Adding pantries by hand

1. `python make_template.py` creates `manual/pantries_manual.xlsx` (once; it never overwrites). The manual/ folder is not committed.
2. Fill in one row per pantry: name, street, city, source and date checked at minimum. A row at an address already on the map replaces it; status `closed` removes it.
3. `python update_map.py` merges your rows with the July 2026 list, geocodes new addresses (Census Bureau, then OpenStreetMap), and writes a preview to `build/index.html`, the merged list to `data/pantries_merged.csv`, and anything to check to `data/review.csv`.
4. `python update_map.py --publish` also copies the map into the website, once nothing in review.csv blocks publishing.

Run with the geo conda environment (folium, geopandas, openpyxl). Transit layers go in `transit/` (RTA feature service exports, not committed).

Built by Brian Bergstrom — [bergstromgis.com](https://bergstromgis.com)
