"""Build the Chicagoland food pantry + transit access map.

Reads a pantry CSV (name, street, city, state, zip, phone, hours, latitude,
longitude, source, date_checked) and the RTA transit layers in transit/, then
writes a standalone Leaflet map. update_map.py calls build(); running this file
directly rebuilds from data/pantries_merged.csv into build/index.html.
"""
import argparse
import html
from pathlib import Path

import folium
import geopandas as gpd
import pandas as pd
from folium.plugins import MarkerCluster

HERE = Path(__file__).resolve().parent
TRANSIT = HERE / "transit"

WALK_DISTANCE_MILES = 0.5
WALK_DISTANCE_METERS = WALK_DISTANCE_MILES * 1609.34

CTA_COLORS = {
    "Red": "#c60c30", "Blue": "#00a1de", "Brown": "#62361b", "Green": "#009b3a",
    "Orange": "#f9461c", "Pink": "#e27ea6", "Purple": "#522398", "Yellow": "#f9e300",
}
# Fares change: check these against each agency before publishing a rebuild.
CTA_FARE = "$2.75 per ride (Ventra or cash)"
METRA_FARE = "Zone-based fare (varies by origin/destination)"
PACE_FARE = "$2.00 with Ventra/contactless, $2.25 cash (most routes); some express routes cost more, check the route page"

METRA_NAMES = {
    "BNSF": "BNSF Railway", "HC": "Heritage Corridor",
    "MDN": "Milwaukee District North", "MDW": "Milwaukee District West",
    "ME": "Metra Electric", "NCS": "North Central Service",
    "RID": "Rock Island District", "SWS": "SouthWest Service",
    "UPN": "Union Pacific North", "UPNW": "Union Pacific Northwest",
    "UPW": "Union Pacific West", "SS": "South Shore Line (operated by NICTD, not Metra)",
}
# metra.com/rider-tools/schedules is dead; each line has its own page. The South
# Shore Line is NICTD's, so it points at NICTD's site.
METRA_SCHEDULE_URLS = {
    "BNSF": "https://metra.com/train-lines/bnsf",
    "HC": "https://metra.com/train-lines/hc",
    "MDN": "https://metra.com/train-lines/md-n",
    "MDW": "https://metra.com/train-lines/md-w",
    "ME": "https://metra.com/train-lines/me",
    "NCS": "https://metra.com/train-lines/ncs",
    "RID": "https://metra.com/train-lines/ri",
    "SWS": "https://metra.com/train-lines/sws",
    "UPN": "https://metra.com/train-lines/up-n",
    "UPNW": "https://metra.com/train-lines/up-nw",
    "UPW": "https://metra.com/train-lines/up-w",
    "SS": "https://mysouthshoreline.com/plan-your-trip/train-schedules/",
}

# How each source is credited in the call-ahead note. Keys are the values
# allowed in the workbook's "source" column.
SOURCE_CREDITS = {
    "FoodPantries.org": '<a href="https://www.foodpantries.org/" style="color:#753918;" target="_blank" rel="noopener">FoodPantries.org</a>',
    "Greater Chicago Food Depository": '<a href="https://www.chicagosfoodbank.org/find-food/" style="color:#753918;" target="_blank" rel="noopener">Greater Chicago Food Depository</a>',
    "Northern Illinois Food Bank": '<a href="https://solvehungertoday.org/get-groceries-resources/" style="color:#753918;" target="_blank" rel="noopener">Northern Illinois Food Bank</a>',
    "Pantry website": "pantry websites",
    "Called the pantry": "calls to pantries",
    "Other": "other public listings",
}

BACK_BAR = (
    '<div style="position:fixed;top:0;left:0;width:100%;height:32px;z-index:2147483647;'
    'background:rgba(18,13,11,0.92);backdrop-filter:blur(6px);-webkit-backdrop-filter:blur(6px);'
    'border-bottom:1px solid rgba(255,106,82,0.35);display:flex;align-items:center;padding:0 14px;'
    "box-sizing:border-box;font-family:Georgia,'Times New Roman',serif;font-size:13px;pointer-events:none;\">"
    '<a href="../work/food-pantry-transit-map.html" style="pointer-events:auto;color:#FF9B85;'
    'text-decoration:none;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">'
    "&larr; Back to the write-up on bergstromgis.com</a></div>"
)
HEAD_EXTRA = (
    "<title>Chicagoland Food Pantries &amp; Transit Access</title>\n"
    "<style>/* keep map controls below the 32px back bar */ .leaflet-top { top: 32px; }</style>\n"
)
COUNTER = ('<script data-goatcounter="https://bergstromgis.goatcounter.com/count" '
           'async src="//gc.zgo.at/count.js"></script>\n')


def esc(x):
    return html.escape(str(x or "").strip())


def load_transit():
    cta = gpd.read_file(TRANSIT / "cta_rail.geojson")
    cta["display_name"] = cta["COLOR"] + " Line"
    cta["color_hex"] = cta["COLOR"].map(CTA_COLORS).fillna("#555555")
    cta["schedule_url"] = "https://www.transitchicago.com/" + cta["COLOR"].str.lower() + "line/"
    cta["fare_text"], cta["agency"] = CTA_FARE, "CTA"

    metra = gpd.read_file(TRANSIT / "metra_rail.geojson")
    metra["display_name"] = metra["NAME"].map(METRA_NAMES).fillna(metra["NAME"])
    metra["color_hex"] = "#0071bc"
    metra["schedule_url"] = metra["NAME"].map(METRA_SCHEDULE_URLS).fillna("https://metra.com/")
    metra["fare_text"], metra["agency"] = METRA_FARE, "Metra"

    pace = gpd.read_file(TRANSIT / "pace_routes.geojson")
    pace["display_name"] = pace["NAME"] + " (Route " + pace["ROUTE"].astype(str) + ")"
    pace["color_hex"] = "#5a2d81"
    # The RTA dataset's WEBLINK field points at Pace's old site; current pages are /route/<n>.
    pace["schedule_url"] = "https://www.pacebus.com/route/" + pace["ROUTE"].astype(str)
    pace["fare_text"], pace["agency"] = PACE_FARE, "Pace"
    return cta, metra, pace


def add_transit_layer(m, gdf, layer_name, weight=3, opacity=0.8, show=True):
    fg = folium.FeatureGroup(name=layer_name, show=show)
    for _, row in gdf.iterrows():
        if row.geometry is None:
            continue
        popup_html = f"""
        <div style="font-family:-apple-system, Helvetica, Arial, sans-serif; font-size:0.85rem; max-width:260px;">
            <div style="font-weight:600; font-size:0.95rem; margin-bottom:4px;">{row['display_name']}</div>
            <div style="margin-bottom:6px; color:#555;">{row['agency']}</div>
            <div style="margin-bottom:6px;"><b>Fare:</b> {row['fare_text']}</div>
            <a href="{row['schedule_url']}" target="_blank" rel="noopener">View schedule &amp; route info &rarr;</a>
        </div>"""
        geoms = row.geometry.geoms if row.geometry.geom_type == "MultiLineString" else [row.geometry]
        for geom in geoms:
            folium.PolyLine(
                [[lat, lon] for lon, lat in geom.coords],
                color=row["color_hex"], weight=weight, opacity=opacity,
                tooltip=row["display_name"], popup=folium.Popup(popup_html, max_width=280),
            ).add_to(fg)
    fg.add_to(m)


def near_transit(pantries, transit_all):
    """For each pantry, the sorted transit lines within the walk distance."""
    pts = gpd.GeoDataFrame(
        pantries, geometry=gpd.points_from_xy(pantries["longitude"], pantries["latitude"]), crs="EPSG:4326"
    ).to_crs("EPSG:26916")
    lines = transit_all.to_crs("EPSG:26916")
    out = []
    for geom in pts.geometry:
        close = lines[lines.geometry.distance(geom) <= WALK_DISTANCE_METERS]
        out.append(sorted({f"{a} — {n}" for a, n in zip(close["agency"], close["display_name"])}))
    return out


def month_label(d):
    d = pd.to_datetime(d, errors="coerce")
    return "" if pd.isna(d) else d.strftime("%B %Y")


def call_ahead_note(pantries):
    sources = [s for s in SOURCE_CREDITS if s in set(pantries["source"])]
    credits = [SOURCE_CREDITS[s] for s in sources]
    if len(credits) > 1:
        credit_text = ", ".join(credits[:-1]) + " and " + credits[-1]
    else:
        credit_text = credits[0] if credits else "public listings"
    first, last = month_label(pantries["date_checked"].min()), month_label(pantries["date_checked"].max())
    when = first if first == last else f"between {first} and {last}"
    return (f"<strong>Call ahead before you go.</strong> Pantry details come from {credit_text}, "
            f"checked {when}, and may have changed.")


def build(pantries, out_path):
    """pantries: DataFrame with lat/lon filled. Writes the map; returns (n_plotted, n_near)."""
    pantries = pantries.dropna(subset=["latitude", "longitude"]).reset_index(drop=True)
    cta, metra, pace = load_transit()
    transit_all = gpd.GeoDataFrame(pd.concat([cta, metra, pace], ignore_index=True)).set_crs("EPSG:4326", allow_override=True)
    nearby = near_transit(pantries, transit_all)

    m = folium.Map(location=[41.85, -87.85], zoom_start=9, tiles=None)
    folium.TileLayer(
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}",
        attr="Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ", name="Light gray basemap",
    ).add_to(m)
    add_transit_layer(m, pace, "Pace Bus Routes", weight=2, opacity=0.55, show=False)
    add_transit_layer(m, metra, "Metra Rail Lines", weight=4, opacity=0.85, show=True)
    add_transit_layer(m, cta, "CTA ‘L’ Lines", weight=4, opacity=0.9, show=True)

    cluster = MarkerCluster(name="Food Pantries").add_to(m)
    for p, near in zip(pantries.to_dict("records"), nearby):
        transit_html = ("<b>Near transit:</b><br>" + "<br>".join(esc(n) for n in near)) if near \
            else f"<b>Near transit:</b> None within {WALK_DISTANCE_MILES} mi"
        checked = month_label(p.get("date_checked"))
        popup_html = f"""
        <div style="font-family:-apple-system, Helvetica, Arial, sans-serif; font-size:0.85rem; max-width:270px;">
            <div style="font-weight:600; font-size:0.95rem; margin-bottom:4px;">{esc(p['name'])}</div>
            <div style="margin-bottom:6px;">{esc(p['street'])}<br>{esc(p['city'])}, {esc(p['state'])} {esc(p['zip'])}</div>
            <div style="margin-bottom:4px;"><b>Hours:</b> {esc(p['hours']) or 'Hours not listed'}</div>
            <div style="margin-bottom:6px;"><b>Phone:</b> {esc(p['phone']) or 'No phone listed'}</div>
            <div style="margin-bottom:6px;">{transit_html}</div>
            <div style="color:#666; font-size:0.78rem;">Source: {esc(p['source'])}{', checked ' + checked if checked else ''}. Call ahead.</div>
        </div>"""
        folium.Marker(
            location=[float(p["latitude"]), float(p["longitude"])],
            popup=folium.Popup(popup_html, max_width=300), tooltip=str(p["name"]),
            icon=folium.Icon(color="green", icon="cutlery", prefix="fa"),
        ).add_to(cluster)
    folium.LayerControl(collapsed=False).add_to(m)

    box = ("position: fixed; z-index: 9999; background: rgba(255, 255, 255, 0.92); color: #222; "
           "font-family: -apple-system, Helvetica, Arial, sans-serif; border-radius: 8px; "
           "box-shadow: 0 2px 8px rgba(0,0,0,0.3); border: 1px solid #ddd;")
    title_html = f"""
    <div style="{box} top: 42px; left: 50px; max-width: 340px; padding: 12px 16px;">
        <h3 style="margin: 0 0 6px; font-size: 1.35rem; font-weight: 700; color: #2F5233;">
            Chicagoland Food Pantries &amp; Transit Access
        </h3>
        <p style="margin: 0 0 8px; font-size: 0.82rem; line-height: 1.4;">
            {len(pantries)} food pantries across the Chicago area, alongside real CTA, Metra, and Pace
            transit routes. Click any pantry to see its hours, phone number, and whether it's within a
            {WALK_DISTANCE_MILES}-mile walk of a transit line. Click any transit line for its fare and
            a link to the official schedule.
        </p>
        <p style="margin: 0 0 8px; font-size: 0.8rem; line-height: 1.4; background: #FFF4D6; border-left: 3px solid #C98A00; padding: 6px 8px;">
            {call_ahead_note(pantries)}
        </p>
        <p style="margin: 0; font-size: 0.78rem; color: #555;">
            By Brian Bergstrom &middot;
            <a href="https://bergstromgis.com" style="color: #753918;" target="_blank" rel="noopener">bergstromgis.com</a>
        </p>
    </div>"""
    m.get_root().html.add_child(folium.Element(title_html))

    legend_items = [(f"CTA {c} Line", CTA_COLORS[c]) for c in CTA_COLORS] + [
        ("Metra Rail Line", "#0071bc"), ("Pace Bus Route", "#5a2d81")]
    legend_rows = "".join(
        f'<div style="display:flex; align-items:center; margin-bottom:3px;">'
        f'<span style="display:inline-block; width:16px; height:4px; background:{c}; margin-right:8px; flex-shrink:0;"></span>'
        f"<span>{label}</span></div>" for label, c in legend_items)
    legend_html = f"""
    <div style="{box} bottom: 30px; left: 10px; font-size: 0.78rem; padding: 10px 14px;">
        <div style="font-weight:600; margin-bottom:6px; color:#2F5233;">Legend</div>
        {legend_rows}
        <div style="display:flex; align-items:center; margin-top:6px;">
            <span style="display:inline-block; width:12px; height:12px; border-radius:50%; background:#2A9D3C; margin-right:8px; flex-shrink:0;"></span>
            <span>Food Pantry</span>
        </div>
    </div>"""
    m.get_root().html.add_child(folium.Element(legend_html))

    page = m.get_root().render()
    assert page.count("</head>") == 1 and page.count("<body>") == 1 and page.count("</body>") == 1
    page = page.replace("</head>", HEAD_EXTRA + "</head>", 1)
    page = page.replace("<body>", "<body>\n" + BACK_BAR, 1)
    page = page.replace("</body>", COUNTER + "</body>", 1)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(page)
    return len(pantries), sum(1 for n in nearby if n)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pantries", default=str(HERE / "data" / "pantries_merged.csv"))
    ap.add_argument("--out", default=str(HERE / "build" / "index.html"))
    a = ap.parse_args()
    n, near = build(pd.read_csv(a.pantries, dtype=str).assign(
        latitude=lambda d: d["latitude"].astype(float), longitude=lambda d: d["longitude"].astype(float)), a.out)
    print(f"Map saved to {a.out}: {n} pantries, {near} within {WALK_DISTANCE_MILES} mi of transit.")
