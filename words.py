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


def search(first: date, today: date, query: str) -> list[tuple[date, dict]]:
    """Past entries matching a word, its definition or its associated words, best first."""
    q = query.casefold().strip()
    found, seen = [], set()
    for day, entry in published(first, today):
        if entry["date"] in seen:
            continue
        seen.add(entry["date"])
        word = entry["word"].casefold()
        associated = [w.casefold() for w in entry["similar"] + entry["opposite"] + entry["related"]]
        if q == word:
            score = 0
        elif word.startswith(q):
            score = 1
        elif q in associated:
            score = 2
        elif q in word or q in entry["definition"].casefold():
            score = 3
        else:
            continue
        found.append((score, day, entry))
    found.sort(key=lambda item: item[0])  # stable, so newest first within a score
    return [(day, entry) for _, day, entry in found]
