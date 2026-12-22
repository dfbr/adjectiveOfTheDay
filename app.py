"""Adjective of the Day: a small Flask site and its daily email.

  flask run                      try it locally
  flask send-daily               email today's adjective (run by a systemd timer)
  flask send-test you@example    send today's email to one address, now
  flask subscribers              list who is signed up
"""
import re
import secrets
import smtplib
import sqlite3
import sys
import time
import tomllib
from datetime import date, timedelta
from itertools import groupby
from pathlib import Path

import click
from flask import Flask, abort, g, redirect, render_template, request, url_for
from werkzeug.middleware.proxy_fix import ProxyFix

import mailer
import words

EMAIL_RE = re.compile(r"[^@\s<>()\[\],;:\"\\]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")
RESEND_AFTER = 600  # seconds before another confirmation email goes to the same address
SCHEMA = """
CREATE TABLE IF NOT EXISTS subscribers (
    email        TEXT PRIMARY KEY COLLATE NOCASE,
    token        TEXT NOT NULL UNIQUE,
    requested_at REAL NOT NULL,
    confirmed    INTEGER NOT NULL DEFAULT 0,
    last_sent    TEXT
)"""


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__, instance_path=str(Path(__file__).resolve().parent / "instance"),
                instance_relative_config=True)
    app.config.from_mapping(
        SITE_NAME="Adjective of the Day",
        BASE_URL="http://127.0.0.1:5000",  # what links in emails start with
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

    # ------------------------------------------------------------ helpers

    def db() -> sqlite3.Connection:
        if "db" not in g:
            Path(app.config["DATABASE"]).parent.mkdir(exist_ok=True)
            g.db = sqlite3.connect(app.config["DATABASE"], timeout=15)
            g.db.row_factory = sqlite3.Row
            g.db.execute(SCHEMA)
        return g.db

    @app.teardown_appcontext
    def close_db(_exc):
        if "db" in g:
            g.pop("db").close()

    def mail_context():
        """Links in emails come from BASE_URL, never from the request's Host header."""
        return app.test_request_context(base_url=app.config["BASE_URL"].rstrip("/") + "/")

    def daily_email(to: str, token: str | None, day: date):
        entry = words.for_date(day)
        with mail_context():
            unsubscribe = url_for("unsubscribe", token=token, _external=True) if token else None
            return mailer.build(to, f"{entry['word'].capitalize()}: {long_date(day)}", "daily",
                                unsubscribe_url=unsubscribe, day=day, entry=entry)

    def notice(title: str, text: str, status: int = 200):
        return render_template("message.html", title=title, text=text), status

    @app.template_filter()
    def long_date(day: date) -> str:
        return f"{day.day} {day:%B %Y}"

    @app.template_filter()
    def ordinal(n: int) -> str:
        suffix = "th" if n % 100 in (11, 12, 13) else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
        return f"{n:,}{suffix}"

    @app.context_processor
    def site_values():
        return {"site_name": app.config["SITE_NAME"], "send_time": app.config["SEND_TIME"],
                "first_day": first_day, "today": date.today()}

    @app.after_request
    def headers(response):
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; style-src 'self'; font-src 'self'; img-src 'self'; "
            "form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        return response

    @app.errorhandler(404)
    def not_found(_exc):
        return notice("No such page", "There is nothing at this address. Try the past adjectives instead.", 404)

    # ------------------------------------------------------------ pages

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
        if wanted > date.today():
            return notice("Not yet", "That page hasn't been turned. Come back on the day.", 404)
        if wanted < first_day:
            return notice("Before our time", f"The first adjective appeared on {long_date(first_day)}.", 404)
        return entry_page(wanted)

    @app.get("/archive/")
    def archive():
        today = date.today()
        if picked := request.args.get("date", "").strip():
            return redirect(url_for("day_page", day=picked))
        query = request.args.get("q", "").strip()[:60]
        if query:
            return render_template("archive.html", query=query, results=words.search(first_day, today, query))
        years = list(range(today.year, first_day.year - 1, -1))
        year = request.args.get("year", today.year, type=int)
        if year not in years:
            abort(404)
        days = [(d, e) for d, e in words.published(first_day, today) if d.year == year]
        months = [(key, list(group)) for key, group in groupby(days, key=lambda item: f"{item[0]:%B %Y}")]
        return render_template("archive.html", query="", months=months, years=years, year=year)

    # ------------------------------------------------------------ newsletter

    @app.get("/subscribe/")
    def subscribe_page():
        return render_template("subscribe.html")

    @app.post("/subscribe/")
    def subscribe():
        email = request.form.get("email", "").strip()
        if len(email) > 254 or not email.isascii() or not EMAIL_RE.fullmatch(email):
            return render_template("subscribe.html", email=email,
                                   error="That doesn't look like an email address. Check it and try again."), 400
        row = db().execute("SELECT * FROM subscribers WHERE email = ?", (email,)).fetchone()
        now = time.time()
        if row is None or (not row["confirmed"] and now - row["requested_at"] > RESEND_AFTER):
            token = row["token"] if row else secrets.token_urlsafe(24)
            with mail_context():
                msg = mailer.build(email, "Confirm your subscription", "confirm",
                                   confirm_url=url_for("confirm", token=token, _external=True))
            try:
                mailer.send(msg)
            except (OSError, smtplib.SMTPException, RuntimeError) as exc:
                app.logger.error("Could not send confirmation: %s", exc)
                return render_template("subscribe.html", email=email,
                                       error="The confirmation email couldn't be sent, so you aren't signed up. "
                                             "Try again in a few minutes."), 502
            with db():
                db().execute("INSERT INTO subscribers (email, token, requested_at) VALUES (?, ?, ?) "
                             "ON CONFLICT(email) DO UPDATE SET requested_at = excluded.requested_at",
                             (email, token, now))
        return notice("Check your inbox",
                      f"If {email} isn't already subscribed, a confirmation email is on its way. "
                      "Follow the link in it to finish signing up.")

    @app.get("/confirm/<token>/")
    def confirm(token):
        with db():
            changed = db().execute("UPDATE subscribers SET confirmed = 1 WHERE token = ?", (token,)).rowcount
        if not changed:
            return notice("Link not recognised", "This link has been used to unsubscribe, or is incomplete. "
                          "You can subscribe again at any time.", 404)
        return notice("You're subscribed", "The next adjective will arrive in your inbox at "
                      f"{app.config['SEND_TIME']}.")

    @app.route("/unsubscribe/<token>/", methods=["GET", "POST"])
    def unsubscribe(token):
        row = db().execute("SELECT email FROM subscribers WHERE token = ?", (token,)).fetchone()
        if row is None:
            return notice("Already unsubscribed", "This address is no longer on the list.")
        if request.method == "GET":  # ask first, so link previews can't unsubscribe anyone
            return render_template("unsubscribe.html", email=row["email"])
        with db():
            db().execute("DELETE FROM subscribers WHERE token = ?", (token,))
        return notice("Unsubscribed", f"{row['email']} has been removed and won't be sent any more adjectives.")

    # ------------------------------------------------------------ commands

    @app.cli.command("send-daily")
    def send_daily():
        """Email today's adjective to everyone who hasn't had it yet."""
        today = date.today()
        if today < first_day:
            return click.echo("Not started yet.")
        due = db().execute("SELECT * FROM subscribers WHERE confirmed = 1 AND last_sent IS NOT ?",
                           (today.isoformat(),)).fetchall()
        if not due:
            return click.echo("Nobody is waiting for today's email.")
        failed = 0
        try:
            with mailer.connect() as smtp:
                for row in due:
                    try:
                        smtp.send_message(daily_email(row["email"], row["token"], today))
                    except (smtplib.SMTPRecipientsRefused, smtplib.SMTPDataError) as exc:
                        failed += 1
                        click.echo(f"{row['email']}: {exc}", err=True)
                        continue
                    with db():  # recorded one by one, so a retry never sends twice
                        db().execute("UPDATE subscribers SET last_sent = ? WHERE email = ?",
                                     (today.isoformat(), row["email"]))
        except (OSError, smtplib.SMTPException, RuntimeError) as exc:
            click.echo(f"Sending failed: {exc}", err=True)
            sys.exit(1)
        click.echo(f"Sent {words.for_date(today)['word']!r} to {len(due) - failed} of {len(due)}.")
        if failed:
            sys.exit(1)

    @app.cli.command("send-test")
    @click.argument("address")
    def send_test(address):
        """Send today's email to ADDRESS without subscribing it."""
        try:
            mailer.send(daily_email(address, None, date.today()))
        except (OSError, smtplib.SMTPException, RuntimeError) as exc:
            click.echo(f"Sending failed: {exc}", err=True)
            sys.exit(1)
        click.echo(f"Sent to {address}.")

    @app.cli.command("subscribers")
    def subscribers():
        """List subscribers."""
        for row in db().execute("SELECT * FROM subscribers ORDER BY requested_at"):
            state = f"last sent {row['last_sent'] or 'never'}" if row["confirmed"] else "not confirmed"
            click.echo(f"{row['email']}: {state}")

    return app
