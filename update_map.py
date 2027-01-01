"""Merge Brian's hand-collected pantries into the map and rebuild it.

    python update_map.py              # merge, geocode, build a preview at build/index.html
    python update_map.py --publish    # same, then copy the map into the website folder

Steps:
1. Start from the July 2026 FoodPantries.org list (chicagoland_food_pantries.csv).
2. Read manual/pantries_manual.xlsx. A row at an address already on the map
   replaces that pantry; status "closed"/"moved" removes it.
3. Geocode new addresses (Census Bureau first, OpenStreetMap as a fallback),
   cached in data/geocode_cache.json so each address is looked up once.
4. Write data/pantries_merged.csv, data/review.csv (things to check by hand),
   and the map.
"""
import argparse
import json
import re
import shutil
import sys
import time
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path

import pandas as pd
import requests

from build_transit_map import SOURCE_CREDITS, WALK_DISTANCE_MILES, build

HERE = Path(__file__).resolve().parent
BASE_CSV = HERE / "chicagoland_food_pantries.csv"
BASE_SOURCE, BASE_DATE = "FoodPantries.org", "2026-07-22"
WORKBOOK = HERE / "manual" / "pantries_manual.xlsx"
DATA = HERE / "data"
CACHE = DATA / "geocode_cache.json"
PREVIEW = HERE / "build" / "index.html"
SITE_MAP = Path.home() / "gis-portfolio" / "docs" / "foodpantries" / "index.html"

FIELDS = ["name", "street", "city", "state", "zip", "phone", "hours", "source", "date_checked"]
REQUIRED = ["name", "street", "city", "source", "date_checked"]
CHICAGO = (41.88, -87.63)
MAX_KM_FROM_CHICAGO = 160  # the map covers about 90 miles (145 km); anything past this is suspect
UA = {"User-Agent": "food-pantry-transit-map/1.0 (open-source nonprofit mapping project)"}

ABBREV = {
    "street": "st", "avenue": "ave", "av": "ave", "road": "rd", "boulevard": "blvd", "drive": "dr",
    "lane": "ln", "court": "ct", "place": "pl", "parkway": "pkwy", "highway": "hwy", "terrace": "ter",
    "north": "n", "south": "s", "east": "e", "west": "w", "saint": "st",
}


def issue(r, text, blocking=True):
    row = r.get("excel_row", "")
    row = "" if row == "" or pd.isna(row) else int(row)
    return {"excel_row": row, "name": r.get("name", ""), "check": text, "blocks_publish": "yes" if blocking else "no"}


def clean(s):
    if s is None or (isinstance(s, float) and pd.isna(s)):
        return ""
    return re.sub(r"\s+", " ", str(s)).strip()


def address_key(street, city):
    s = clean(street).lower()
    s = re.sub(r"\b(suite|ste|unit|rm|room|fl|floor|#)\b.*$", "", s)  # drop suite/unit parts
    s = re.sub(r"[^\w\s]", " ", s)
    words = [ABBREV.get(w, w) for w in s.split()]
    return " ".join(words) + " | " + clean(city).lower()


def km_from_chicago(lat, lon):
    from math import asin, cos, radians, sin, sqrt
    la1, lo1, la2, lo2 = map(radians, (CHICAGO[0], CHICAGO[1], lat, lon))
    h = sin((la2 - la1) / 2) ** 2 + cos(la1) * cos(la2) * sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371 * asin(sqrt(h))


def load_base():
    b = pd.read_csv(BASE_CSV, dtype=str).fillna("")
    b["source"], b["date_checked"] = BASE_SOURCE, BASE_DATE
    b = b[FIELDS + ["latitude", "longitude"]].copy()
    b["latitude"] = pd.to_numeric(b["latitude"], errors="coerce")
    b["longitude"] = pd.to_numeric(b["longitude"], errors="coerce")
    b["status"], b["origin"] = "open", "base"
    return b


def load_manual(problems):
    if not WORKBOOK.exists():
        sys.exit(f"No workbook at {WORKBOOK}. Run: python make_template.py")
    m = pd.read_excel(WORKBOOK, sheet_name="Pantries", dtype=str, skiprows=[1])  # row 2 holds the tips
    m = m.dropna(how="all")
    for col in FIELDS + ["status", "notes"]:
        if col not in m.columns:
            m[col] = ""
        m[col] = m[col].map(clean)
    m["excel_row"] = m.index + 3
    m["state"] = m["state"].str.upper().replace("", "IL")
    m["status"] = m["status"].str.lower().replace("", "open")
    m["date_checked"] = pd.to_datetime(m["date_checked"], errors="coerce").dt.strftime("%Y-%m-%d").fillna("")

    ok = []
    for r in m.to_dict("records"):
        missing = [c for c in REQUIRED if not r[c]]
        if missing:
            problems.append(issue(r, f"missing or unreadable: {', '.join(missing)}"))
            continue
        if r["source"] not in SOURCE_CREDITS:
            problems.append(issue(r, f"source '{r['source']}' is not one of the listed choices"))
            continue
        if r["status"] not in ("open", "closed", "moved"):
            problems.append(issue(r, f"status '{r['status']}' should be open, closed or moved"))
            continue
        if r["date_checked"] > date.today().isoformat():
            problems.append(issue(r, "date_checked is in the future"))
            continue
        ok.append(r)
    m = pd.DataFrame(ok, columns=list(m.columns))
    m["latitude"], m["longitude"], m["origin"] = float("nan"), float("nan"), "manual"
    return m


def merge(base, manual, problems):
    base = base.assign(key=[address_key(s, c) for s, c in zip(base["street"], base["city"])])
    manual = manual.assign(key=[address_key(s, c) for s, c in zip(manual["street"], manual["city"])])
    # Within the workbook, the most recently checked row for an address wins.
    manual = manual.sort_values(["date_checked", "excel_row"]).drop_duplicates("key", keep="last")
    touched = set(manual["key"])
    replaced = int(base["key"].isin(touched & set(manual.loc[manual["status"] == "open", "key"])).sum())
    removed = int(base["key"].isin(set(manual.loc[manual["status"] != "open", "key"])).sum())
    for r in manual[manual["status"] != "open"].to_dict("records"):
        if r["key"] not in set(base["key"]):
            problems.append(issue(r, f"marked {r['status']}, but no pantry on the map has that address"))
    kept = base[~base["key"].isin(touched)]
    new_open = manual[manual["status"] == "open"]
    merged = pd.concat([kept, new_open], ignore_index=True)
    merged["is_new"] = (merged["origin"] == "manual") & ~merged["key"].isin(set(base["key"]))
    stats = {"base": len(base), "replaced": replaced, "removed": removed}
    return merged, stats


def geocode_census(r):
    url = "https://geocoding.geo.census.gov/geocoder/locations/address"
    params = {"street": r["street"], "city": r["city"], "state": r["state"], "zip": r["zip"],
              "benchmark": "Public_AR_Current", "format": "json"}
    js = requests.get(url, params=params, headers=UA, timeout=30).json()
    hits = js.get("result", {}).get("addressMatches", [])
    if hits:
        c = hits[0]["coordinates"]
        return c["y"], c["x"], "census"
    return None


def geocode_osm(r):
    params = {"street": r["street"], "city": r["city"], "state": r["state"], "postalcode": r["zip"],
              "country": "us", "format": "json", "limit": 1}
    js = requests.get("https://nominatim.openstreetmap.org/search", params=params, headers=UA, timeout=30).json()
    time.sleep(1.1)  # OpenStreetMap's usage policy: at most one request per second
    if js:
        return float(js[0]["lat"]), float(js[0]["lon"]), "openstreetmap"
    return None


def geocode(merged, problems):
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    # July-list pantries that never geocoded stay off the map; listed for info only.
    for r in merged[(merged["origin"] == "base") & merged["latitude"].isna()].to_dict("records"):
        problems.append(issue(r, f"July list address '{r['street']}, {r['city']}' was never found, so it's not on the map. "
                                 "To add it, put a row in the workbook with a corrected address.", blocking=False))
    todo = merged[(merged["origin"] == "manual") & merged["latitude"].isna()]
    looked_up = 0
    for i, r in todo.iterrows():
        k = f"{r['street']}, {r['city']}, {r['state']} {r['zip']}".strip()
        if k not in cache:
            hit = None
            for fn in (geocode_census, geocode_osm):
                try:
                    hit = fn(r)
                except (requests.RequestException, ValueError) as e:
                    print(f"  {fn.__name__} failed for {k}: {e}")
                if hit:
                    break
            cache[k] = list(hit) if hit else None
            looked_up += 1
            CACHE.write_text(json.dumps(cache, indent=1))
        hit = cache[k]
        if not hit:
            problems.append(issue(r, f"couldn't find '{k}' on a map; check the address"))
            continue
        lat, lon = hit[0], hit[1]
        if km_from_chicago(lat, lon) > MAX_KM_FROM_CHICAGO:
            problems.append(issue(r, f"'{k}' landed {km_from_chicago(lat, lon):.0f} km from Chicago; check the city/state"))
            continue
        merged.at[i, "latitude"], merged.at[i, "longitude"] = lat, lon
    return looked_up


def possible_duplicates(merged, problems):
    """Same city, very similar names, different addresses: worth a look."""
    m = merged.dropna(subset=["latitude"])
    for city, g in m.groupby(m["city"].str.lower()):
        rows = g.to_dict("records")
        for a in range(len(rows)):
            for b in range(a + 1, len(rows)):
                x, y = rows[a], rows[b]
                if x["key"] == y["key"] or "manual" not in (x["origin"], y["origin"]):
                    continue
                if SequenceMatcher(None, x["name"].lower(), y["name"].lower()).ratio() >= 0.8:
                    mine, other = (x, y) if x["origin"] == "manual" else (y, x)
                    problems.append(issue(mine, f"looks like '{other['name']}' ({other['street']}); "
                                                "same pantry at two addresses? If the old one closed, mark it closed.",
                                          blocking=False))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--publish", action="store_true", help="also copy the map into ~/gis-portfolio/docs/foodpantries/")
    ap.add_argument("--force", action="store_true", help="publish even if data/review.csv lists problems")
    a = ap.parse_args()
    DATA.mkdir(exist_ok=True)

    problems = []
    base = load_base()
    manual = load_manual(problems)
    merged, stats = merge(base, manual, problems)
    looked_up = geocode(merged, problems)
    possible_duplicates(merged, problems)

    plotted = merged.dropna(subset=["latitude", "longitude"])
    plotted[FIELDS + ["latitude", "longitude"]].sort_values(["city", "name"]).to_csv(DATA / "pantries_merged.csv", index=False)
    pd.DataFrame(problems, columns=["excel_row", "name", "check", "blocks_publish"]).to_csv(DATA / "review.csv", index=False)
    blocking = [p for p in problems if p["blocks_publish"] == "yes"]

    n, near = build(plotted, PREVIEW)
    print("\nSummary")
    print(f"  Workbook rows read:         {len(manual)} usable")
    print(f"  Added (new addresses):      {int(plotted['is_new'].sum())}")
    print(f"  Updated (same address):     {stats['replaced']}")
    print(f"  Removed (closed or moved):  {stats['removed']}")
    print(f"  Addresses looked up now:    {looked_up}")
    print(f"  On the map:                 {n} pantries, {near} within {WALK_DISTANCE_MILES} mi of transit")
    print(f"  By source:                  " + ", ".join(f"{s} {c}" for s, c in plotted['source'].value_counts().items()))
    print(f"  Must fix before publishing: {len(blocking)}")
    print(f"  Worth a look (optional):    {len(problems) - len(blocking)}" + ("  (both in data/review.csv)" if problems else ""))
    print(f"  Preview:                    open {PREVIEW}")
    if a.publish:
        if blocking and not a.force:
            print("\nNot publishing: fix the rows marked blocks_publish=yes in data/review.csv, then rerun with --publish.")
            print("(To publish anyway, rerun with --publish --force.)")
            return
        shutil.copyfile(PREVIEW, SITE_MAP)
        print(f"\nCopied to {SITE_MAP}. Push it from ~/gis-portfolio when ready.")


if __name__ == "__main__":
    main()
