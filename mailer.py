"""Building and sending email: the standard library's email and smtplib, nothing else."""
import smtplib
import ssl
from email.headerregistry import Address
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import formatdate, make_msgid

from flask import current_app, render_template

# Python folds long headers by encoding them, which stops mail apps reading List-Unsubscribe.
# 998 is the longest line the email standard allows.
POLICY = SMTP.clone(max_line_length=998)


def build(to: str, subject: str, template: str, unsubscribe_url: str | None = None, **context) -> EmailMessage:
    cfg = current_app.config
    user, domain = cfg["MAIL_FROM"].rsplit("@", 1)
    context["unsubscribe_url"] = unsubscribe_url
    context["public_url"] = cfg["PUBLIC_URL"].rstrip("/")
    msg = EmailMessage(policy=POLICY)
    msg["From"] = Address(cfg["SITE_NAME"], user, domain)
    msg["To"] = to
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=domain)
    if unsubscribe_url:
        msg["List-ID"] = f"{cfg['SITE_NAME']} <{user}.{domain}>"
        msg["List-Unsubscribe"] = f"<{unsubscribe_url}>"
    msg.set_content(render_template(f"email/{template}.txt", **context))
    msg.add_alternative(render_template(f"email/{template}.html", **context), subtype="html")
    return msg


def connect() -> smtplib.SMTP:
    cfg = current_app.config
    if not (cfg["MAIL_USERNAME"] and cfg["MAIL_PASSWORD"]):
        raise RuntimeError("Email isn't set up: run ./install.sh --mail")
    smtp = smtplib.SMTP_SSL(cfg["SMTP_HOST"], cfg["SMTP_PORT"], timeout=30, context=ssl.create_default_context())
    try:
        smtp.login(cfg["MAIL_USERNAME"], cfg["MAIL_PASSWORD"])
    except Exception:
        smtp.close()
        raise
    return smtp


def send(msg: EmailMessage) -> None:
    with connect() as smtp:
        smtp.send_message(msg)
