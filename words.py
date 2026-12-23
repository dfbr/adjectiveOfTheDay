"""The almanac: one adjective for every date, from a file of entries for each year.

content/year1.json covers 22 December 2026 to 21 December 2027, year2.json the year after,
and so on. When the files run out they start again from the first, so the site carries on by
itself. To add a year, add the next file.
"""
import json
from collections import Counter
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


# When each word is first issued, and which words mention or resemble which
ISSUED = {}
MENTIONS = {}
for _n in range(sum(map(len, YEARS))):
    _day = START + timedelta(_n)
    _entry = for_date(_day)
    if ISSUED.setdefault(_entry["word"], _day) == _day:
        for _kind, _points in (("similar", 2), ("related", 1), ("opposite", 1)):
            for _word in _entry[_kind]:
                MENTIONS.setdefault(_word, []).append((_entry["word"], _points))


def issued_before(word: str, day: date, first: date) -> date | None:
    """The day a word was issued, but only if that was before the given day."""
    issued = ISSUED.get(word)
    return issued if issued and first <= issued < day else None


def related_before(day: date, first: date, limit: int = 3) -> list[tuple[date, dict]]:
    """Earlier entries closest in meaning to this day's, never later ones.

    An entry that lists today's word counts most, then entries that share its similar words.
    Words that the page already links to under "Words nearby" are left out.
    """
    entry = for_date(day)
    listed = {*entry["similar"], *entry["opposite"], *entry["related"]}
    points = Counter({word: 4 for word, _ in MENTIONS.get(entry["word"], [])})
    for shared in entry["similar"]:
        for word, worth in MENTIONS.get(shared, []):
            points[word] += worth
    found = [(score, issued, word) for word, score in points.items()
             if score >= 2 and word not in listed and word != entry["word"]
             and (issued := issued_before(word, day, first))]
    return [(issued, for_date(issued)) for _, issued, _ in sorted(found, reverse=True)[:limit]]


def earlier(day: date, first: date) -> dict:
    """What a page or email may link to: past days only, so nothing to come is given away."""
    entry = for_date(day)
    listed = entry["similar"] + entry["opposite"] + entry["related"]
    return {"issued": {word: issued for word in listed if (issued := issued_before(word, day, first))},
            "see_also": related_before(day, first)}


def long_date(day: date) -> str:
    return f"{day.day} {day:%B %Y}"


def ordinal(n: int) -> str:
    suffix = "th" if n % 100 in (11, 12, 13) else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n:,}{suffix}"
