# Chicagoland Food Pantries & Transit Access

An interactive map of 285+ food pantries across the Chicago metro area (within a 90-mile radius of downtown), cross-referenced against real CTA, Metra, and Pace transit lines.

- **Pantry data**: scraped and deduplicated from foodpantries.org across 156 Illinois cities, geocoded via the Census Bureau's batch geocoder (with an OpenStreetMap/Nominatim fallback)
- **Hours**: extracted and normalized from freeform pantry descriptions
- **Transit lines**: real CTA 'L', Metra, and Pace route geometries from the RTA's official ArcGIS feature service
- **Spatial join**: each pantry is checked against all transit lines to flag anything within a 0.5-mile walk
- **Interactive**: click a pantry for hours/phone/nearby transit; click a transit line for its current fare and a link to the official schedule

Built by Brian Bergstrom — [bergstromgis.com](https://bergstromgis.com)
