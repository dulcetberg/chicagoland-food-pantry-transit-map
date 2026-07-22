import csv
import html
import re

DAY_NAMES = {
    "mon": "Monday", "monday": "Monday",
    "tue": "Tuesday", "tues": "Tuesday", "tuesday": "Tuesday",
    "wed": "Wednesday", "weds": "Wednesday", "wednesday": "Wednesday",
    "thu": "Thursday", "thur": "Thursday", "thurs": "Thursday", "thursday": "Thursday",
    "fri": "Friday", "friday": "Friday",
    "sat": "Saturday", "saturday": "Saturday",
    "sun": "Sunday", "sunday": "Sunday",
}

# Phrases that mark the start of non-hours content — cut everything from here on.
JUNK_STARTS = [
    "for more information", "please call", "if you are a resident", "if possible",
    "requirements:", "notes:", "donations:", "call ahead", "no documentation",
    "bring a valid", "they are always", "1 family member",
    "children are not", "arrive at least", "se habla", "monetary donations",
    "if you are",
    "there is also a clothes closet", "and request assistance",
    "tries to be open", "will only help residents",
]


def strip_junk_tail(text):
    lower = text.lower()
    cut_at = len(text)
    for phrase in JUNK_STARTS:
        idx = lower.find(phrase)
        if idx != -1:
            cut_at = min(cut_at, idx)
    return text[:cut_at].strip()


def normalize_hours(raw):
    if not raw or not raw.strip():
        return ""

    text = html.unescape(raw)
    text = text.replace("\xa0", " ").replace(" ", " ")
    text = re.sub(r'[ \t]+', ' ', text)

    # Drop the redundant leading label (column is already called "hours")
    text = re.sub(r'^\s*hours(\s+of\s+operation)?\s*:?\s*', '', text, flags=re.IGNORECASE)

    text = strip_junk_tail(text)

    # Insert a space where a word runs directly into a digit (e.g. "Wednesday1:30pm")
    text = re.sub(r'(?<=[a-zA-Z])(?=\d)', ' ', text)

    # Ensure a space follows commas (e.g. "2pm,Wed" -> "2pm, Wed")
    text = re.sub(r',(?=[A-Za-z])', ', ', text)

    # Normalize dash variants in time ranges to a consistent " - "
    text = re.sub(r'\s*[-–—]\s*', ' - ', text)

    # Normalize am/pm: lowercase "am"/"pm" glued to a number -> " AM"/" PM"
    text = re.sub(r'(\d)\s*([ap])\.?m\.?(?![a-zA-Z])', lambda m: f"{m.group(1)} {m.group(2).upper()}M", text, flags=re.IGNORECASE)
    text = re.sub(r'(\d)\s*([ap])\.?m\.?(?=[a-zA-Z])', lambda m: f"{m.group(1)} {m.group(2).upper()}M ", text, flags=re.IGNORECASE)
    text = re.sub(r'\bnoon\b', 'Noon', text, flags=re.IGNORECASE)

    # Separate "PM"/"AM"/"Noon" from a directly-glued following word (e.g. "12:00 PMFriday", "NoonWednesday")
    text = re.sub(r'(AM|PM|Noon)(?=[A-Za-z])', r'\1 ', text)

    # Title-case day names/abbreviations when they appear as whole words
    def day_replacer(m):
        word = m.group(0)
        key = word.lower().rstrip('.')
        return DAY_NAMES.get(key, word)

    text = re.sub(
        r'\b(mon|monday|tues?|tuesday|weds?|wednesday|thu|thur|thurs|thursday|fri|friday|sat|saturday|sun|sunday)\b',
        day_replacer, text, flags=re.IGNORECASE
    )

    # Collapse whitespace, tidy stray punctuation left over from truncation
    text = re.sub(r'\s+', ' ', text).strip()
    text = re.sub(r'\s*,\s*$', '', text)
    text = re.sub(r'\.\.\.+$', '', text).strip()
    text = text.rstrip(',. ')

    if not text:
        return ""

    # If nothing that looks like an actual schedule signal survived, treat as no real hours listed
    has_time = re.search(r'\d', text)
    has_day_or_frequency = re.search(
        r'monday|tuesday|wednesday|thursday|friday|saturday|sunday|every|1st|2nd|3rd|4th|first|second|third|fourth|daily',
        text, re.IGNORECASE
    )
    if not (has_time or has_day_or_frequency):
        return ""

    # Capitalize first letter
    text = text[0].upper() + text[1:] if text else text

    # Safety cap on length — anything still this long after cleanup likely has residual junk
    if len(text) > 180:
        text = text[:177].rstrip() + "..."

    return text


if __name__ == "__main__":
    with open("chicagoland_food_pantries.csv") as f:
        rows = list(csv.DictReader(f))

    for row in rows:
        row["hours"] = normalize_hours(row["hours"])

    fieldnames = ["name", "street", "city", "state", "zip", "phone", "hours", "latitude", "longitude", "geocode_status"]
    with open("chicagoland_food_pantries.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)

    n_with_hours = sum(1 for r in rows if r["hours"].strip())
    print(f"Normalized. {n_with_hours}/{len(rows)} entries retain hours after cleanup.")
