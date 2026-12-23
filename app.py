"""Adjective of the Day: the website.

Runs in two places from the same code and templates:
  - on the Pi as a Flask app, together with the daily email (newsletter.py)
  - on GitHub Pages as static files, without the email (build.py)

  flask run                      try it locally
  flask send-daily               email today's adjective (run by a systemd timer)
  flask send-test you@example    send today's email to one address, now
  flask subscribers              list who is signed up
"""
import tomllib
from datetime import date, timedelta
from itertools import groupby
from pathlib import Path

from flask import Flask, abort, jsonify, render_template, url_for
from werkzeug.middleware.proxy_fix import ProxyFix

import words


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__, instance_path=str(Path(__file__).resolve().parent / "instance"),
                instance_relative_config=True)
    app.config.from_mapping(
        SITE_NAME="Adjective of the Day",
        PUBLIC=False,                      # True for the GitHub Pages build: no email features
        BASE_URL="http://127.0.0.1:5000",  # this site: confirm and unsubscribe links in emails
        PUBLIC_URL="https://adjectives.dfbr.co.uk",  # the public site: all other links in emails
        FIRST_DAY="2026-12-22",            # the archive begins here
        SEND_TIME="07:00",                 # only for the wording; the systemd timer does the work
        SMTP_HOST="smtp.fastmail.com",
        SMTP_PORT=465,
        MAIL_FROM="adjectives@dfbr.co.uk",
        MAIL_USERNAME="",
        MAIL_PASSWORD="",
        DATABASE=str(Path(app.instance_path) / "subscribers.db"),
        MAX_CONTENT_LENGTH=16 * 1024,
    )
    if test_config is None:
        app.config.from_file("config.toml", load=lambda f: tomllib.loads(f.read()), silent=True)
    else:
        app.config.update(test_config)
    # nginx serves the site under a path and passes it on in X-Forwarded-Prefix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

    first_day = date.fromisoformat(app.config["FIRST_DAY"])

    app.add_template_filter(words.long_date)
    app.add_template_filter(words.ordinal)

    @app.context_processor
    def site_values():
        return {"site_name": app.config["SITE_NAME"], "public": app.config["PUBLIC"],
                "send_time": app.config["SEND_TIME"], "first_day": first_day, "today": date.today()}

    @app.after_request
    def headers(response):
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; style-src 'self'; font-src 'self'; img-src 'self'; script-src 'self'; "
            "connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        return response

    @app.errorhandler(404)
    def not_found(_exc):
        return render_template("message.html", title="No such page", text="There is nothing at this address. "
                               "If you were looking for a day to come, try again when it arrives."), 404

    def entry_page(day: date):
        today = date.today()
        recent = [(d, e) for d, e in words.published(max(first_day, today - timedelta(8)), today) if d != day][:8]
        return render_template(
            "entry.html", day=day, entry=words.for_date(day), recent=recent,
            previous=day - timedelta(1) if day > first_day else None,
            following=day + timedelta(1) if day < today else None)

    @app.get("/")
    def index():
        return entry_page(max(date.today(), first_day))

    @app.get("/day/<day>/")
    def day_page(day):
        try:
            wanted = date.fromisoformat(day)
        except ValueError:
            abort(404)
        if not first_day <= wanted <= date.today():
            abort(404)
        return entry_page(wanted)

    @app.get("/archive/")
    @app.get("/archive/<int:year>/")
    def archive(year=None):
        today = date.today()
        years = list(range(today.year, first_day.year - 1, -1))
        year = year or today.year
        if year not in years:
            abort(404)
        days = [(d, e) for d, e in words.published(first_day, today) if d.year == year]
        months = [(key, list(group)) for key, group in groupby(days, key=lambda item: f"{item[0]:%B %Y}")]
        return render_template("archive.html", months=months, years=years, year=year)

    @app.get("/search.json")
    def search_index():
        """What static/archive.js searches: each past adjective once, newest first."""
        found = {}
        for day, entry in words.published(first_day, date.today()):
            found.setdefault(entry["date"], {
                "word": entry["word"], "definition": entry["definition"], "date": words.long_date(day),
                "url": url_for("day_page", day=day.isoformat()),
                "associated": entry["similar"] + entry["opposite"] + entry["related"]})
        return jsonify(list(found.values()))

    if app.config["PUBLIC"]:
        # GitHub Pages shows this file for any address that doesn't exist
        app.add_url_rule("/404.html", "missing", lambda: not_found(None)[0])
    else:
        import newsletter
        app.register_blueprint(newsletter.bp)

    return app
