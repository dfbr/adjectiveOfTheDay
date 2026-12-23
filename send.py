#!/usr/bin/env python3
"""Send today's adjective by email. Run every morning by .github/workflows/email.yml.

  ./send.py --preview    write the email to preview.html and preview.txt instead

Needs FASTMAIL_USERNAME and FASTMAIL_PASSWORD (an app password with SMTP access) in the
environment. On GitHub they are repository secrets.
"""
import os
import smtplib
import ssl
import sys
from datetime import date
from email.headerregistry import Address
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import formatdate, make_msgid
from pathlib import Path

from flask import render_template

import words
from app import create_app

SENDER = "adjectives@dfbr.co.uk"
RECIPIENT = "adjectives@dfbr.co.uk"
SMTP_HOST, SMTP_PORT = "smtp.fastmail.com", 465


def build(day: date) -> EmailMessage:
    app = create_app({})
    entry = words.for_date(day)
    context = {"day": day, "entry": entry, **words.earlier(day, date.fromisoformat(app.config["FIRST_DAY"]))}
    user, domain = SENDER.split("@")
    msg = EmailMessage(policy=SMTP)
    msg["From"] = Address(app.config["SITE_NAME"], user, domain)
    msg["To"] = RECIPIENT
    msg["Subject"] = f"{entry['word'].capitalize()}: {words.long_date(day)}"
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=domain)
    with app.test_request_context():
        msg.set_content(render_template("email/daily.txt", **context))
        msg.add_alternative(render_template("email/daily.html", **context), subtype="html")
    return msg


def send(msg: EmailMessage) -> None:
    with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=60, context=ssl.create_default_context()) as smtp:
        smtp.login(os.environ["FASTMAIL_USERNAME"], os.environ["FASTMAIL_PASSWORD"])
        smtp.send_message(msg)


if __name__ == "__main__":
    message = build(date.today())
    if sys.argv[1:] == ["--preview"]:
        for kind, name in (("html", "preview.html"), ("plain", "preview.txt")):
            Path(name).write_text(message.get_body((kind,)).get_content(), encoding="utf-8")
        sys.exit()
    send(message)
    print(f"Sent: {message['Subject']}")
