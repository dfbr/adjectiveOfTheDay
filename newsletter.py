"""The daily email: signing up, confirming, unsubscribing and sending.

Only the Pi has this part. The public GitHub Pages site is built without it.
"""
import re
import secrets
import smtplib
import sqlite3
import sys
import time
from datetime import date
from pathlib import Path

import click
from flask import Blueprint, current_app, g, render_template, request, url_for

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

bp = Blueprint("newsletter", __name__, cli_group=None)


# ------------------------------------------------------------------ helpers

def db() -> sqlite3.Connection:
    if "db" not in g:
        path = current_app.config["DATABASE"]
        Path(path).parent.mkdir(exist_ok=True)
        g.db = sqlite3.connect(path, timeout=15)
        g.db.row_factory = sqlite3.Row
        g.db.execute(SCHEMA)
    return g.db


@bp.teardown_app_request
def close_db(_exc):
    if "db" in g:
        g.pop("db").close()


def mail_context():
    """Links in emails come from BASE_URL, never from the request's Host header."""
    return current_app.test_request_context(base_url=current_app.config["BASE_URL"].rstrip("/") + "/")


def daily_email(to: str, token: str | None, day: date):
    entry = words.for_date(day)
    with mail_context():
        unsubscribe_url = url_for("newsletter.unsubscribe", token=token, _external=True) if token else None
        return mailer.build(to, f"{entry['word'].capitalize()}: {words.long_date(day)}", "daily",
                            unsubscribe_url=unsubscribe_url, day=day, entry=entry)


def notice(title: str, text: str, status: int = 200):
    return render_template("message.html", title=title, text=text), status


# ------------------------------------------------------------------ pages

@bp.get("/subscribe/")
def subscribe_page():
    return render_template("subscribe.html")


@bp.post("/subscribe/")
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
                               confirm_url=url_for("newsletter.confirm", token=token, _external=True))
        try:
            mailer.send(msg)
        except (OSError, smtplib.SMTPException, RuntimeError) as exc:
            current_app.logger.error("Could not send confirmation: %s", exc)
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


@bp.get("/confirm/<token>/")
def confirm(token):
    with db():
        changed = db().execute("UPDATE subscribers SET confirmed = 1 WHERE token = ?", (token,)).rowcount
    if not changed:
        return notice("Link not recognised", "This link has been used to unsubscribe, or is incomplete. "
                      "You can subscribe again at any time.", 404)
    return notice("You're subscribed",
                  f"The next adjective will arrive in your inbox at {current_app.config['SEND_TIME']}.")


@bp.route("/unsubscribe/<token>/", methods=["GET", "POST"])
def unsubscribe(token):
    row = db().execute("SELECT email FROM subscribers WHERE token = ?", (token,)).fetchone()
    if row is None:
        return notice("Already unsubscribed", "This address is no longer on the list.")
    if request.method == "GET":  # ask first, so link previews can't unsubscribe anyone
        return render_template("unsubscribe.html", email=row["email"])
    with db():
        db().execute("DELETE FROM subscribers WHERE token = ?", (token,))
    return notice("Unsubscribed", f"{row['email']} has been removed and won't be sent any more adjectives.")


# ------------------------------------------------------------------ commands

@bp.cli.command("send-daily")
def send_daily():
    """Email today's adjective to everyone who hasn't had it yet."""
    today = date.today()
    if today < date.fromisoformat(current_app.config["FIRST_DAY"]):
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


@bp.cli.command("send-test")
@click.argument("address")
def send_test(address):
    """Send today's email to ADDRESS without subscribing it."""
    try:
        mailer.send(daily_email(address, None, date.today()))
    except (OSError, smtplib.SMTPException, RuntimeError) as exc:
        click.echo(f"Sending failed: {exc}", err=True)
        sys.exit(1)
    click.echo(f"Sent to {address}.")


@bp.cli.command("subscribers")
def subscribers():
    """List subscribers."""
    for row in db().execute("SELECT * FROM subscribers ORDER BY requested_at"):
        state = f"last sent {row['last_sent'] or 'never'}" if row["confirmed"] else "not confirmed"
        click.echo(f"{row['email']}: {state}")
