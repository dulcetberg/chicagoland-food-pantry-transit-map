"""Create the workbook Brian fills in by hand: manual/pantries_manual.xlsx.

Never overwrites an existing workbook. The manual/ folder is not committed.
"""
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

HERE = Path(__file__).resolve().parent
OUT = HERE / "manual" / "pantries_manual.xlsx"

COLUMNS = [
    ("name", 34, "Pantry or program name"),
    ("street", 30, "Street address, e.g. 4100 W Ann Lurie Pl"),
    ("city", 16, "City or village"),
    ("state", 7, "IL, IN or WI"),
    ("zip", 8, "ZIP code"),
    ("phone", 15, "Phone number"),
    ("hours", 40, "Hours as listed, e.g. Tue 10 AM - 12 PM; 2nd Sat 9 - 11 AM"),
    ("source", 30, "Where you found it (pick from the list)"),
    ("date_checked", 13, "The day you checked it (YYYY-MM-DD)"),
    ("status", 10, "open (default), closed or moved"),
    ("notes", 40, "Anything else (kept private, not shown on the map)"),
]
SOURCES = ["Greater Chicago Food Depository", "Northern Illinois Food Bank", "FoodPantries.org",
           "Pantry website", "Called the pantry", "Other"]

HOWTO = [
    "How to use this workbook",
    "",
    "1. One row per pantry or food program. Fill in name, street, city, source and date_checked at minimum.",
    "2. Copy the details exactly as listed. If the hours are unclear, copy them anyway and add a note.",
    "3. Updating a pantry that is already on the map: just add a row with the same address. Your row replaces the old one.",
    "4. A pantry closed or moved: add a row with its OLD address and set status to closed (or moved, then add another row with the new address).",
    "5. Save the file (keep it as .xlsx), then run:  python update_map.py   in the repo folder.",
    "6. Read the summary it prints and open data/review.csv for anything it wants you to check.",
    "",
    "Tips: start with one Chicago neighborhood at a time. Don't worry about exact formatting; the pipeline cleans up spacing.",
    "The notes column never appears on the map.",
]


def main():
    if OUT.exists():
        print(f"{OUT} already exists; not overwriting it.")
        return
    OUT.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "Pantries"
    head_fill = PatternFill("solid", fgColor="2F5233")
    for i, (col, width, tip) in enumerate(COLUMNS, start=1):
        c = ws.cell(row=1, column=i, value=col)
        c.font, c.fill = Font(bold=True, color="FFFFFF"), head_fill
        t = ws.cell(row=2, column=i, value=tip)
        t.font, t.alignment = Font(italic=True, color="777777", size=9), Alignment(wrap_text=True, vertical="top")
        ws.column_dimensions[c.column_letter].width = width
    ws.freeze_panes = "A3"

    lists = wb.create_sheet("Lists")
    for r, s in enumerate(SOURCES, start=1):
        lists.cell(row=r, column=1, value=s)
    for r, s in enumerate(["open", "closed", "moved"], start=1):
        lists.cell(row=r, column=2, value=s)
    for r, s in enumerate(["IL", "IN", "WI"], start=1):
        lists.cell(row=r, column=3, value=s)
    lists.sheet_state = "hidden"

    rows = "3:2000"
    for letter, ref in [("H", f"Lists!$A$1:$A${len(SOURCES)}"), ("J", "Lists!$B$1:$B$3"), ("D", "Lists!$C$1:$C$3")]:
        dv = DataValidation(type="list", formula1=f"={ref}", allow_blank=True)
        ws.add_data_validation(dv)
        a, b = rows.split(":")
        dv.add(f"{letter}{a}:{letter}{b}")
    for r in range(3, 2001):
        ws.cell(row=r, column=9).number_format = "yyyy-mm-dd"

    how = wb.create_sheet("How to", 0)
    for r, line in enumerate(HOWTO, start=1):
        c = how.cell(row=r, column=1, value=line)
        if r == 1:
            c.font = Font(bold=True, size=14, color="2F5233")
    how.column_dimensions["A"].width = 120
    wb.active = 1
    wb.save(OUT)
    print(f"Created {OUT}")


if __name__ == "__main__":
    main()
