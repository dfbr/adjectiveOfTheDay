#!/usr/bin/env python3
"""Build the public site as static files, for GitHub Pages.

  pip install -r requirements-build.txt
  ./build.py [https://address.the.site/will/have]     writes _site/
  ./build.py --log                                    updates PUBLISHED.md

Run daily by .github/workflows/pages.yml. The Pi doesn't use this.
"""
import sys
from datetime import date
from pathlib import Path

from flask_frozen import Freezer

import words
from app import create_app

ROOT = Path(__file__).resolve().parent


def build(base_url: str, destination: Path) -> int:
    app = create_app({"PUBLIC": True, "FREEZER_DESTINATION": str(destination),
                      "FREEZER_BASE_URL": base_url.rstrip("/") + "/"})
    first = date.fromisoformat(app.config["FIRST_DAY"])
    past = [day for day, _ in words.published(first, date.today())]

    freezer = Freezer(app)

    @freezer.register_generator
    def day_page():
        yield from ({"day": day.isoformat()} for day in past)

    @freezer.register_generator
    def archive():
        yield {}
        yield from ({"year": year} for year in {day.year for day in past})

    return len(freezer.freeze())


def write_log(path: Path) -> None:
    """A plain list of the words from every finished month."""
    first = date.fromisoformat(create_app({"PUBLIC": True}).config["FIRST_DAY"])
    this_month = date.today().replace(day=1)
    lines = ["# Published adjectives", "", "Updated automatically at the start of each month."]
    month = None
    for day, entry in words.published(first, date.today()):
        if day >= this_month:
            continue
        if (day.year, day.month) != month:
            month = (day.year, day.month)
            lines += ["", f"## {day:%B %Y}", ""]
        lines.append(f"- {day.day} {day:%b}: **{entry['word']}**, {entry['definition']}")
    if month:
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    if sys.argv[1:] == ["--log"]:
        write_log(ROOT / "PUBLISHED.md")
        sys.exit()
    address = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"
    print(f"{build(address, ROOT / '_site')} files written to _site/ for {address}")
