import csv
import json
import folium
from folium.plugins import MarkerCluster
import geopandas as gpd

WALK_DISTANCE_MILES = 0.5
WALK_DISTANCE_METERS = WALK_DISTANCE_MILES * 1609.34

CTA_COLORS = {
    "Red": "#c60c30", "Blue": "#00a1de", "Brown": "#62361b", "Green": "#009b3a",
    "Orange": "#f9461c", "Pink": "#e27ea6", "Purple": "#522398", "Yellow": "#f9e300",
}
CTA_FARE = "$2.75 per ride (Ventra or cash)"

METRA_NAMES = {
    "BNSF": "BNSF Railway", "HC": "Heritage Corridor",
    "MDN": "Milwaukee District North", "MDW": "Milwaukee District West",
    "ME": "Metra Electric", "NCS": "North Central Service",
    "RID": "Rock Island District", "SWS": "SouthWest Service",
    "UPN": "Union Pacific North", "UPNW": "Union Pacific Northwest",
    "UPW": "Union Pacific West", "SS": "South Shore Line (operated by NICTD, not Metra)",
}
METRA_FARE = "Zone-based fare (varies by origin/destination) — one-way tickets start around $4.25 for a 2-zone trip"
METRA_SCHEDULE_URL = "https://metra.com/rider-tools/schedules"

PACE_FARE = "$2.00 with Ventra/contactless, $2.25 cash (most routes) — some express routes are $4.50; check the route page for specifics"


def load_cta():
    gdf = gpd.read_file("cta_rail.geojson")
    gdf["display_name"] = gdf["COLOR"] + " Line"
    gdf["color_hex"] = gdf["COLOR"].map(CTA_COLORS).fillna("#555555")
    gdf["schedule_url"] = gdf["COLOR"].str.lower() + "line"
    gdf["schedule_url"] = "https://www.transitchicago.com/" + gdf["schedule_url"] + "/"
    gdf["fare_text"] = CTA_FARE
    gdf["agency"] = "CTA"
    return gdf


def load_metra():
    gdf = gpd.read_file("metra_rail.geojson")
    gdf["display_name"] = gdf["NAME"].map(METRA_NAMES).fillna(gdf["NAME"])
    gdf["color_hex"] = "#0071bc"
    gdf["schedule_url"] = METRA_SCHEDULE_URL
    gdf["fare_text"] = METRA_FARE
    gdf["agency"] = "Metra"
    return gdf


def load_pace():
    gdf = gpd.read_file("pace_routes.geojson")
    gdf["display_name"] = gdf["NAME"] + " (Route " + gdf["ROUTE"].astype(str) + ")"
    gdf["color_hex"] = "#5a2d81"
    # The RTA dataset's WEBLINK field points to Pace's old pre-Drupal site (dead .asp URLs) —
    # Pace's current site uses a clean /route/{number} pattern instead.
    gdf["schedule_url"] = "https://www.pacebus.com/route/" + gdf["ROUTE"].astype(str)
    gdf["fare_text"] = PACE_FARE
    gdf["agency"] = "Pace"
    return gdf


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
        </div>
        """
        geoms = row.geometry.geoms if row.geometry.geom_type == "MultiLineString" else [row.geometry]
        for geom in geoms:
            coords = [[lat, lon] for lon, lat in geom.coords]
            folium.PolyLine(
                coords,
                color=row["color_hex"],
                weight=weight,
                opacity=opacity,
                tooltip=row["display_name"],
                popup=folium.Popup(popup_html, max_width=280),
            ).add_to(fg)
    fg.add_to(m)
    return fg


def nearest_transit_lines(pantry_lat, pantry_lon, transit_gdf_proj, pantry_gdf_proj_crs):
    pass  # replaced by vectorized approach below


def main():
    cta = load_cta()
    metra = load_metra()
    pace = load_pace()

    # Project everything to a metric CRS (Illinois East, feet-based UTM alt) for real distance math.
    all_transit = gpd.GeoDataFrame(
        __import__("pandas").concat([cta, metra, pace], ignore_index=True)
    )
    all_transit_proj = all_transit.set_crs("EPSG:4326").to_crs("EPSG:26916")  # UTM zone 16N, meters

    with open("chicagoland_food_pantries.csv") as f:
        pantries = list(csv.DictReader(f))

    mappable = [p for p in pantries if p["latitude"] and p["longitude"]]
    pantry_gdf = gpd.GeoDataFrame(
        mappable,
        geometry=gpd.points_from_xy([float(p["longitude"]) for p in mappable], [float(p["latitude"]) for p in mappable]),
        crs="EPSG:4326",
    ).to_crs("EPSG:26916")

    nearby_lines_per_pantry = []
    for geom in pantry_gdf.geometry:
        dists = all_transit_proj.geometry.distance(geom)
        close = all_transit_proj[dists <= WALK_DISTANCE_METERS]
        names = sorted(set(f"{row['agency']} — {row['display_name']}" for _, row in close.iterrows()))
        nearby_lines_per_pantry.append(names)

    m = folium.Map(location=[41.85, -87.85], zoom_start=9, tiles=None)
    folium.TileLayer(
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}",
        attr="Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ",
        name="Light gray basemap",
    ).add_to(m)

    add_transit_layer(m, pace, "Pace Bus Routes", weight=2, opacity=0.55, show=False)
    add_transit_layer(m, metra, "Metra Rail Lines", weight=4, opacity=0.85, show=True)
    add_transit_layer(m, cta, "CTA ‘L’ Lines", weight=4, opacity=0.9, show=True)

    cluster = MarkerCluster(name="Food Pantries").add_to(m)
    for p, nearby in zip(mappable, nearby_lines_per_pantry):
        hours = p["hours"].strip() or "Hours not listed"
        phone = p["phone"].strip() or "No phone listed"
        if nearby:
            transit_html = "<b>Near transit:</b><br>" + "<br>".join(nearby)
        else:
            transit_html = "<b>Near transit:</b> None within 0.5 mi"
        popup_html = f"""
        <div style="font-family:-apple-system, Helvetica, Arial, sans-serif; font-size:0.85rem; max-width:270px;">
            <div style="font-weight:600; font-size:0.95rem; margin-bottom:4px;">{p['name']}</div>
            <div style="margin-bottom:6px;">{p['street']}<br>{p['city']}, {p['state']} {p['zip']}</div>
            <div style="margin-bottom:4px;"><b>Hours:</b> {hours}</div>
            <div style="margin-bottom:6px;"><b>Phone:</b> {phone}</div>
            <div>{transit_html}</div>
        </div>
        """
        folium.Marker(
            location=[float(p["latitude"]), float(p["longitude"])],
            popup=folium.Popup(popup_html, max_width=300),
            tooltip=p["name"],
            icon=folium.Icon(color="green", icon="cutlery", prefix="fa"),
        ).add_to(cluster)

    folium.LayerControl(collapsed=False).add_to(m)

    title_html = f"""
    <div style="
        position: fixed;
        top: 10px;
        left: 50px;
        z-index: 9999;
        max-width: 340px;
        background: rgba(255, 255, 255, 0.92);
        color: #222;
        font-family: -apple-system, Helvetica, Arial, sans-serif;
        padding: 12px 16px;
        border-radius: 8px;
        box-shadow: 0 2px 8px rgba(0,0,0,0.3);
        border: 1px solid #ddd;
    ">
        <h3 style="margin: 0 0 6px; font-size: 1.35rem; font-weight: 700; color: #2F5233;">
            Chicagoland Food Pantries &amp; Transit Access
        </h3>
        <p style="margin: 0 0 8px; font-size: 0.82rem; line-height: 1.4;">
            {len(mappable)} food pantries across the Chicago area, geocoded from public directory
            data, alongside real CTA, Metra, and Pace transit routes. Click any pantry to see its
            hours, phone number, and whether it's within a {WALK_DISTANCE_MILES}-mile walk of a
            transit line. Click any transit line for its current fare and a link to the official
            schedule.
        </p>
        <p style="margin: 0 0 8px; font-size: 0.8rem; line-height: 1.4; background: #FFF4D6; border-left: 3px solid #C98A00; padding: 6px 8px;">
            <strong>Call ahead before you go.</strong> Pantry hours and details were gathered in July 2026 from
            <a href="https://www.foodpantries.org/" style="color: #753918;" target="_blank" rel="noopener">FoodPantries.org</a>
            and may have changed.
        </p>
        <p style="margin: 0; font-size: 0.78rem; color: #555;">
            By Brian Bergstrom &middot;
            <a href="https://bergstromgis.com" style="color: #753918;" target="_blank" rel="noopener">bergstromgis.com</a>
        </p>
    </div>
    """
    m.get_root().html.add_child(folium.Element(title_html))

    legend_rows = "".join(
        f"""
        <div style="display:flex; align-items:center; margin-bottom:3px;">
            <span style="display:inline-block; width:16px; height:4px; background:{color}; margin-right:8px; flex-shrink:0;"></span>
            <span>{label}</span>
        </div>"""
        for label, color in [
            ("CTA Red Line", CTA_COLORS["Red"]),
            ("CTA Blue Line", CTA_COLORS["Blue"]),
            ("CTA Brown Line", CTA_COLORS["Brown"]),
            ("CTA Green Line", CTA_COLORS["Green"]),
            ("CTA Orange Line", CTA_COLORS["Orange"]),
            ("CTA Pink Line", CTA_COLORS["Pink"]),
            ("CTA Purple Line", CTA_COLORS["Purple"]),
            ("CTA Yellow Line", CTA_COLORS["Yellow"]),
            ("Metra Rail Line", "#0071bc"),
            ("Pace Bus Route", "#5a2d81"),
        ]
    )
    legend_html = f"""
    <div style="
        position: fixed;
        bottom: 30px;
        left: 10px;
        z-index: 9999;
        background: rgba(255, 255, 255, 0.92);
        color: #222;
        font-family: -apple-system, Helvetica, Arial, sans-serif;
        font-size: 0.78rem;
        padding: 10px 14px;
        border-radius: 8px;
        box-shadow: 0 2px 8px rgba(0,0,0,0.3);
        border: 1px solid #ddd;
    ">
        <div style="font-weight:600; margin-bottom:6px; color:#2F5233;">Legend</div>
        {legend_rows}
        <div style="display:flex; align-items:center; margin-top:6px;">
            <span style="display:inline-block; width:12px; height:12px; border-radius:50%; background:#2A9D3C; margin-right:8px; flex-shrink:0;"></span>
            <span>Food Pantry</span>
        </div>
    </div>
    """
    m.get_root().html.add_child(folium.Element(legend_html))

    m.save("chicagoland_food_pantries_transit_map.html")

    n_near_transit = sum(1 for n in nearby_lines_per_pantry if n)
    print(f"Map saved. {len(mappable)} pantries plotted, {n_near_transit} within {WALK_DISTANCE_MILES} mi of a transit line.")


if __name__ == "__main__":
    main()
