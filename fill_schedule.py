#!/usr/bin/env python3
"""
Fill daily assignment sheet PDFs from a weekly FoH schedule PDF.

Usage:
    python fill_schedule.py <weekly_schedule.pdf>

Input:  Place weekly schedule PDFs in the weekly_schedules/ folder.
Output: A single 7-page PDF (one page per day) is written to the outputs/ folder.
"""

import sys
import os
import re
from datetime import datetime, timedelta

import pdfplumber
import fitz  # pymupdf


# ── Template layout constants (from Daily_Assignment_Template.pdf) ──────────

# Top staff table: 12 columns (col 0 = row labels, cols 1–11 = employee slots)
TOP_TABLE_X = [36.2, 115.6, 194.8, 274.0, 353.3, 432.5, 511.9, 591.1, 670.3, 749.6, 828.8, 908.2, 987.4]
TOP_TABLE_Y = [145.6, 176.7, 207.8, 239.9, 271.0, 302.1]
# Row indices: 0=NAME, 1=SHIFT

# Bottom manager table: 6 columns (col 0 = row labels, cols 1–5 = manager slots)
BOT_TABLE_X = [29.0, 92.3, 164.2, 231.4, 298.5, 368.0, 437.5]
BOT_TABLE_Y = [486.6, 505.5, 526.5, 546.6, 567.6, 587.6]

# Header field positions (x, y baseline)
HEADER_DATE_POS = (390, 57)
HEADER_AM_MGR_POS = (195, 91)
HEADER_PM_MGR_POS = (195, 121)

FONT_SIZE_DEFAULT = 12
FONT_SIZE_SMALL = 10
FONT_SIZE_HEADER = 12

# Known regular staff (top group) and managers (bottom group)
REGULAR_STAFF = {
    "Lorraine", "Damon", "Cat", "Grey", "Bridget", "Evelyn A.", "Dinorah",
    "Bri", "Logan", "Lincoln", "Guru", "Tyler", "Mareluna", "Aaron",
    "Eddie", "Bella", "Chris",
}
MANAGERS = {"Jamaica", "Cassidy", "Michael", "Diego", "Evelyn", "Dylan"}

DAY_NAMES = ["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY"]


# ── Time parsing ────────────────────────────────────────────────────────────

def parse_time(t_str):
    """Parse time strings like '6am', '6:30am', '1:30pm' into datetime.time."""
    t_str = t_str.strip().lower()
    for fmt in ("%I:%M%p", "%I%p"):
        try:
            return datetime.strptime(t_str, fmt).time()
        except ValueError:
            continue
    return None


def parse_shift_cell(cell_text):
    """
    Parse a schedule cell like '6am-2pm Opening Barista'.
    Returns dict with keys: raw, start_time, end_time, shift_type, role, or None if OFF/R/O/blank.
    """
    if not cell_text:
        return None
    text = cell_text.strip()
    if text.upper() in ("OFF", "R/O", ""):
        return None
    # Special cases like "ON payroll", "ON"
    if text.upper() in ("ON", "ON PAYROLL"):
        return {"raw": text, "start_time": None, "end_time": None, "shift_type": "", "role": ""}

    # Match time range: e.g. "6am-2pm", "6:30am-2:30pm"
    time_range_pat = r'(\d{1,2}(?::\d{2})?[ap]m)\s*-\s*(\d{1,2}(?::\d{2})?[ap]m)'
    m = re.match(time_range_pat, text, re.IGNORECASE)
    if m:
        start = parse_time(m.group(1))
        end = parse_time(m.group(2))
        remainder = text[m.end():].strip()
    else:
        # Try just start time: "7:30am Opening"
        single_time_pat = r'(\d{1,2}(?::\d{2})?[ap]m)'
        m2 = re.match(single_time_pat, text, re.IGNORECASE)
        if m2:
            start = parse_time(m2.group(1))
            end = None
            remainder = text[m2.end():].strip()
        else:
            return {"raw": text, "start_time": None, "end_time": None, "shift_type": "", "role": ""}

    # Parse remainder for shift type and role
    shift_type = ""
    role = ""
    parts = remainder.split()
    for part in parts:
        p = part.lower()
        if p in ("opening", "closing", "mid"):
            shift_type = part.capitalize()
        else:
            role = part

    return {
        "raw": text,
        "start_time": start,
        "end_time": end,
        "shift_type": shift_type,
        "role": role,
    }


def format_shift_display(shift_info):
    """Format shift for display on the assignment sheet."""
    if not shift_info or not shift_info.get("start_time"):
        return shift_info["raw"] if shift_info else ""
    s = shift_info["start_time"].strftime("%-I:%M%p").lower().replace(":00", "")
    if shift_info["end_time"]:
        e = shift_info["end_time"].strftime("%-I:%M%p").lower().replace(":00", "")
        return f"{s}-{e}"
    return s


# ── PDF schedule parsing ────────────────────────────────────────────────────

def parse_weekly_schedule(pdf_path):
    """
    Parse the weekly FoH schedule PDF.
    Returns (start_date, days_data) where days_data is a list of 7 dicts,
    each mapping employee_name -> shift_info.
    """
    with pdfplumber.open(pdf_path) as pdf:
        page = pdf.pages[0]
        tables = page.extract_tables()
        if not tables:
            raise ValueError("No tables found in the schedule PDF")
        table = tables[0]

    # Find the date header row and day names row
    # Row 0 typically has the title like "March 23, 2026"
    # Row 2 has date headers like "23-Mar"
    # Row 3 has day names

    # Parse start date from the title row
    start_date = None
    for row in table[:4]:
        for cell in row:
            if cell:
                # Try "March 23, 2026" format
                m = re.search(r'(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2}),?\s*(\d{4})', cell)
                if m:
                    start_date = datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", "%B %d %Y")
                    break
        if start_date:
            break

    if not start_date:
        raise ValueError("Could not find start date in schedule PDF")

    # Find where employee data starts (after day names row)
    data_start = None
    divider_row = None
    for i, row in enumerate(table):
        if row and row[0] == '' and any(d in str(row[1:]) for d in DAY_NAMES):
            data_start = i + 1
        # Divider row is a row with just numbers (headcount)
        if data_start and i > data_start and row and row[0] == '':
            # Check if this row has just numbers
            vals = [c for c in row[1:] if c and c.strip()]
            if vals and all(v.strip().isdigit() for v in vals):
                divider_row = i
                break

    if data_start is None:
        # Fallback: assume row 4 is first employee
        data_start = 4
    if divider_row is None:
        divider_row = len(table)

    # Build per-day data
    days_data = [{} for _ in range(7)]

    for row in table[data_start:]:
        name = (row[0] or "").strip()
        if not name:
            # Check if this is the divider row (headcount numbers)
            vals = [c for c in row[1:] if c and c.strip()]
            if vals and all(v.strip().isdigit() for v in vals):
                continue
            continue

        # Determine if this is regular staff or manager
        is_manager = name in MANAGERS

        for day_idx in range(7):
            cell = row[day_idx + 1] if day_idx + 1 < len(row) else None
            shift = parse_shift_cell(cell)
            if shift is None:
                continue

            # Tyler time correction: 9am-5pm → 8am-5pm
            if name == "Tyler" and shift.get("start_time"):
                from datetime import time
                if shift["start_time"] == time(9, 0) and shift.get("end_time") == time(17, 0):
                    shift["start_time"] = time(8, 0)
                    shift["raw"] = shift["raw"].replace("9am", "8am", 1)

            shift["is_manager"] = is_manager
            days_data[day_idx][name] = shift

    return start_date, days_data


# ── PDF filling ─────────────────────────────────────────────────────────────

def text_fits(text, font_size, col_width, fontname="helv"):
    """Check if text fits in column width, return appropriate font size."""
    # Approximate: each character ~0.5 * font_size wide for proportional font
    approx_width = len(text) * font_size * 0.5
    if approx_width <= col_width - 6:  # 3px padding each side
        return font_size
    # Try smaller font
    smaller = FONT_SIZE_SMALL
    approx_width = len(text) * smaller * 0.5
    if approx_width <= col_width - 6:
        return smaller
    # Even smaller
    return max(5.0, (col_width - 6) / (len(text) * 0.5))


def insert_cell_text(page, text, col_left, col_right, row_top, row_bottom, font_size=FONT_SIZE_DEFAULT):
    """Insert text into a table cell, reducing font size if needed."""
    if not text:
        return
    col_width = col_right - col_left
    actual_size = text_fits(text, font_size, col_width)
    # Center vertically: baseline = row_top + (row_height)/2 + font_size * 0.3
    row_height = row_bottom - row_top
    y = row_top + row_height / 2 + actual_size * 0.3
    x = col_left + 3  # left padding
    page.insert_text(
        fitz.Point(x, y),
        text,
        fontsize=actual_size,
        fontname="helv",
        color=(0, 0, 0),
    )




# ── Main ────────────────────────────────────────────────────────────────────

def fill_daily_page(template_doc, date, day_data):
    """
    Fill a single daily assignment page from the template.
    Returns a 1-page fitz.Document with the filled page.
    """
    # Create a fresh copy of the template for this day
    tmp_doc = fitz.open()
    tmp_doc.insert_pdf(template_doc)
    page = tmp_doc[0]

    # ── Header fields ───────────────────────────────────────────────────
    date_str = date.strftime("%A, %B %-d, %Y")
    page.insert_text(
        fitz.Point(*HEADER_DATE_POS), date_str,
        fontsize=FONT_SIZE_HEADER, fontname="helv", color=(0, 0, 0),
    )

    # Split into regular staff and managers
    regular = {n: s for n, s in day_data.items() if not s.get("is_manager")}
    managers = {n: s for n, s in day_data.items() if s.get("is_manager")}

    # Sort by start time (None times go last)
    def sort_key(item):
        name, shift = item
        t = shift.get("start_time")
        if t is None:
            return (1, datetime.min.time(), name)
        return (0, t, name)

    regular_sorted = sorted(regular.items(), key=sort_key)
    managers_sorted = sorted(managers.items(), key=sort_key)

    # ── AM/PM Manager ───────────────────────────────────────────────────
    mgr_with_times = [(n, s) for n, s in managers_sorted if s.get("start_time")]
    if mgr_with_times:
        am_mgr = min(mgr_with_times, key=lambda x: x[1]["start_time"])[0]
        page.insert_text(
            fitz.Point(*HEADER_AM_MGR_POS), am_mgr,
            fontsize=FONT_SIZE_HEADER, fontname="helv", color=(0, 0, 0),
        )
        mgr_with_end = [(n, s) for n, s in mgr_with_times if s.get("end_time")]
        if mgr_with_end:
            pm_mgr = max(mgr_with_end, key=lambda x: x[1]["end_time"])[0]
        else:
            pm_mgr = max(mgr_with_times, key=lambda x: x[1]["start_time"])[0]
        page.insert_text(
            fitz.Point(*HEADER_PM_MGR_POS), pm_mgr,
            fontsize=FONT_SIZE_HEADER, fontname="helv", color=(0, 0, 0),
        )

    # ── Top table: regular staff ────────────────────────────────────────
    max_top_cols = len(TOP_TABLE_X) - 2
    for idx, (name, shift) in enumerate(regular_sorted):
        if idx >= max_top_cols:
            print(f"  WARNING: More than {max_top_cols} regular staff on {date.strftime('%A')}, truncating")
            break
        col_idx = idx + 1
        col_left = TOP_TABLE_X[col_idx]
        col_right = TOP_TABLE_X[col_idx + 1]

        insert_cell_text(page, name,
                         col_left, col_right,
                         TOP_TABLE_Y[0], TOP_TABLE_Y[1])

        shift_display = format_shift_display(shift)
        insert_cell_text(page, shift_display,
                         col_left, col_right,
                         TOP_TABLE_Y[1], TOP_TABLE_Y[2])

    # ── Bottom table: managers ──────────────────────────────────────────
    max_bot_cols = len(BOT_TABLE_X) - 2
    for idx, (name, shift) in enumerate(managers_sorted):
        if idx >= max_bot_cols:
            print(f"  WARNING: More than {max_bot_cols} managers on {date.strftime('%A')}, truncating")
            break
        col_idx = idx + 1
        col_left = BOT_TABLE_X[col_idx]
        col_right = BOT_TABLE_X[col_idx + 1]

        insert_cell_text(page, name,
                         col_left, col_right,
                         BOT_TABLE_Y[0], BOT_TABLE_Y[1])

        shift_display = format_shift_display(shift)
        insert_cell_text(page, shift_display,
                         col_left, col_right,
                         BOT_TABLE_Y[1], BOT_TABLE_Y[2])

    return tmp_doc, len(regular_sorted), len(managers_sorted)


def main():
    if len(sys.argv) < 2:
        print("Usage: python fill_schedule.py <weekly_schedule.pdf> [start_day] [end_day]")
        print("  Days: Mon, Tue, Wed, Thu, Fri, Sat, Sun (default: Mon-Sun)")
        print("  Example: python fill_schedule.py schedule.pdf Mon Fri")
        sys.exit(1)

    schedule_path = sys.argv[1]

    # Parse optional day range
    day_abbrevs = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
    start_day_idx = 0
    end_day_idx = 6
    if len(sys.argv) >= 3:
        sd = sys.argv[2].lower()[:3]
        if sd not in day_abbrevs:
            print(f"Error: Unknown day '{sys.argv[2]}'. Use Mon, Tue, Wed, Thu, Fri, Sat, Sun.")
            sys.exit(1)
        start_day_idx = day_abbrevs[sd]
    if len(sys.argv) >= 4:
        ed = sys.argv[3].lower()[:3]
        if ed not in day_abbrevs:
            print(f"Error: Unknown day '{sys.argv[3]}'. Use Mon, Tue, Wed, Thu, Fri, Sat, Sun.")
            sys.exit(1)
        end_day_idx = day_abbrevs[ed]
    if start_day_idx > end_day_idx:
        print(f"Error: Start day must be before end day.")
        sys.exit(1)
    script_dir = os.path.dirname(os.path.abspath(__file__))
    template_path = os.path.join(script_dir, "Daily_Assignment_Template.pdf")
    output_dir = os.path.join(script_dir, "outputs")

    if not os.path.exists(schedule_path):
        print(f"Error: Schedule file not found: {schedule_path}")
        sys.exit(1)
    if not os.path.exists(template_path):
        print(f"Error: Template file not found: {template_path}")
        sys.exit(1)

    os.makedirs(output_dir, exist_ok=True)

    print(f"Parsing schedule: {schedule_path}")
    start_date, days_data = parse_weekly_schedule(schedule_path)
    print(f"Week starting: {start_date.strftime('%A, %B %-d, %Y')}")

    # Build output filename from the week start date
    week_label = start_date.strftime("%m-%d-%Y")
    output_filename = f"Week_{week_label}_daily_assignments.pdf"
    output_path = os.path.join(output_dir, output_filename)

    print(f"Output: {output_path}\n")

    print(f"{'Day':<12} {'Regular Staff':>14} {'Managers':>10}")
    print("-" * 38)

    template_doc = fitz.open(template_path)
    combined = fitz.open()  # empty doc to collect all pages

    for day_idx in range(start_day_idx, end_day_idx + 1):
        day_date = start_date + timedelta(days=day_idx)
        day_name = day_date.strftime("%A")

        day_doc, num_regular, num_managers = fill_daily_page(
            template_doc, day_date, days_data[day_idx]
        )

        combined.insert_pdf(day_doc)
        day_doc.close()

        print(f"{day_name:<12} {num_regular:>14} {num_managers:>10}")

    template_doc.close()
    combined.save(output_path)
    combined.close()

    print(f"\nDone! Generated {output_path}")


if __name__ == "__main__":
    main()
