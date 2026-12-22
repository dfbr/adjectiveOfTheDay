"""The almanac: one adjective for every date in the year, 29 February included.

Entries are keyed by month and day, so the site carries on by itself: after a
year it starts again from the beginning.
"""
import json
from datetime import date, timedelta
from pathlib import Path

ENTRIES = json.loads((Path(__file__).parent / "content" / "entries.json").read_text(encoding="utf-8"))
BY_DAY = {entry["date"]: entry for entry in ENTRIES}


def for_date(day: date) -> dict:
    return BY_DAY[day.strftime("%m-%d")]


def published(first: date, today: date) -> list[tuple[date, dict]]:
    """Every (date, entry) so far, newest first."""
    days = (today - first).days + 1
    return [(d, for_date(d)) for d in (today - timedelta(n) for n in range(days))]



def long_date(day: date) -> str:
    return f"{day.day} {day:%B %Y}"


def ordinal(n: int) -> str:
    suffix = "th" if n % 100 in (11, 12, 13) else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n:,}{suffix}"
