"""The almanac: one adjective for every date, from a file of entries for each year.

content/year1.json covers 22 December 2026 to 21 December 2027, year2.json the year after,
and so on. When the files run out they start again from the first, so the site carries on by
itself. To add a year, add the next file.
"""
import json
from datetime import date, timedelta
from pathlib import Path

START = date(2026, 12, 22)
YEARS = [{entry["date"]: entry for entry in json.loads(path.read_text(encoding="utf-8"))}
         for path in sorted((Path(__file__).parent / "content").glob("year[0-9]*.json"),
                            key=lambda path: int(path.stem[4:]))]


def for_date(day: date) -> dict:
    key = day.strftime("%m-%d")
    years_since = day.year - START.year - (key < START.strftime("%m-%d"))
    # Files for years without a 29 February borrow the first file's
    return YEARS[years_since % len(YEARS)].get(key) or YEARS[0][key]


def published(first: date, today: date) -> list[tuple[date, dict]]:
    """Every (date, entry) so far, newest first."""
    days = (today - first).days + 1
    return [(d, for_date(d)) for d in (today - timedelta(n) for n in range(days))]


def long_date(day: date) -> str:
    return f"{day.day} {day:%B %Y}"


def ordinal(n: int) -> str:
    suffix = "th" if n % 100 in (11, 12, 13) else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n:,}{suffix}"
