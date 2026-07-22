import re
import json
import time
import csv
import requests

HEADERS = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}

def extract_hours(desc):
    if not desc:
        return ""
    desc = desc.replace(" ", " ")
    m = re.search(
        r'(hours[:\s].{0,250}?)(?:for more information|please call|location:|service area:|there is also|$)',
        desc, re.IGNORECASE | re.DOTALL
    )
    if not m:
        return ""
    hours = re.sub(r"\s+", " ", m.group(1).strip())
    return hours


with open("matched_slugs.txt") as f:
    slugs = [line.strip() for line in f if line.strip()]

print(f"Scraping {len(slugs)} city pages...")

all_entries = []
seen = set()

for i, slug in enumerate(slugs):
    url = f"https://www.foodpantries.org/ci/{slug}"
    try:
        r = requests.get(url, headers=HEADERS, timeout=20)
    except requests.RequestException as e:
        print(f"  [{i+1}/{len(slugs)}] {slug}: request failed ({e})")
        continue
    if r.status_code != 200:
        print(f"  [{i+1}/{len(slugs)}] {slug}: HTTP {r.status_code}")
        continue

    blocks = re.findall(r'<script type="application/ld\+json">(.*?)</script>', r.text, re.DOTALL)
    count_this_page = 0
    for block in blocks:
        try:
            data = json.loads(block.strip())
        except json.JSONDecodeError:
            continue
        if data.get("@type") != "LocalBusiness":
            continue
        addr = data.get("address", {})
        name = data.get("name", "").strip()
        description = data.get("description", "")
        street = addr.get("streetAddress", "").strip()
        city = addr.get("addressLocality", "").strip()
        state = addr.get("addressRegion", "").strip()
        zipcode = addr.get("postalCode", "").strip()
        if not name or not street or not city:
            continue
        key = (name.lower(), street.lower(), city.lower())
        if key in seen:
            continue
        seen.add(key)
        all_entries.append({
            "name": name,
            "street": street,
            "city": city,
            "state": state or "IL",
            "zip": zipcode,
            "phone": data.get("telephone", ""),
            "hours": extract_hours(description),
            "source_city_page": slug,
        })
        count_this_page += 1

    print(f"  [{i+1}/{len(slugs)}] {slug}: {count_this_page} new entries (total {len(all_entries)})")
    time.sleep(0.5)

with open("pantries_raw.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=["name", "street", "city", "state", "zip", "phone", "hours", "source_city_page"])
    w.writeheader()
    w.writerows(all_entries)

print(f"\nDone. {len(all_entries)} unique pantry/food-assistance entries saved to pantries_raw.csv")
