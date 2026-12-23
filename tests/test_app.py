import csv
import re
from datetime import date, timedelta
from pathlib import Path

import pytest

import app as app_module
import mailer
import newsletter
import words

BASE = "https://pi.example.ts.net/adjectives"


class FakeDate(date):
    now = date(2027, 3, 10)

    @classmethod
    def today(cls):
        return cls.now


class FakeSMTP:
    def __init__(self, outbox):
        self.outbox = outbox

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def send_message(self, msg):
        msg.as_bytes()
        self.outbox.append(msg)


@pytest.fixture
def outbox(monkeypatch):
    sent = []
    monkeypatch.setattr(mailer, "connect", lambda: FakeSMTP(sent))
    return sent


@pytest.fixture
def app(tmp_path, monkeypatch, outbox):
    monkeypatch.setattr(app_module, "date", FakeDate)
    monkeypatch.setattr(newsletter, "date", FakeDate)
    monkeypatch.setattr(FakeDate, "now", date(2027, 3, 10))
    return app_module.create_app({"TESTING": True, "DATABASE": str(tmp_path / "s.db"), "BASE_URL": BASE})


@pytest.fixture
def client(app):
    return app.test_client()


def link(msg, kind):
    return re.search(rf"{re.escape(BASE)}(/{kind}/\S+)", msg.get_body(("plain",)).get_content())[1]


def join(client, outbox, email="reader@example.com"):
    assert client.post("/subscribe/", data={"email": email}).status_code == 200
    assert client.get(link(outbox[-1], "confirm")).status_code == 200


# ---- content

def test_every_day_of_a_leap_year_has_a_complete_entry():
    days = {(date(2028, 1, 1) + timedelta(n)).strftime("%m-%d") for n in range(366)}
    assert set(words.BY_DAY) == days and len(words.ENTRIES) == 366
    assert len({e["word"].lower() for e in words.ENTRIES}) == 366
    for e in words.ENTRIES:
        associated = e["similar"] + e["opposite"] + e["related"]
        assert len(set(associated)) >= 5 and e["word"] not in associated, e["word"]
        assert e["definition"] and e["pronunciation"] and len(e["explanation"]) > 150, e["word"]
        assert len(e["examples"]) == 2 and all(e["word"].lower() in x.lower() for x in e["examples"]), e["word"]


def test_words_come_from_the_ranked_list():
    with open(Path(words.__file__).parent / "content/adjectives-ranked.csv", newline="", encoding="utf-8") as file:
        ranks = {row["adjective"].lower(): int(row["rank"]) for row in csv.DictReader(file)}
    assert len(ranks) == 100_000
    assert all(ranks[e["word"].lower()] == e["rank"] for e in words.ENTRIES)


# ---- site

def test_today(client):
    assert ">gossamer</h1>" in client.get("/").text


def test_past_days_only(client):
    assert "auspicious" in client.get("/day/2026-12-22/").text
    assert client.get("/day/2026-12-21/").status_code == 404
    future = client.get("/day/2027-03-11/")
    assert future.status_code == 404 and "mercurial" not in future.text
    assert client.get("/day/nonsense/").status_code == 404


def test_archive(client):
    page = client.get("/archive/").text
    assert "gossamer" in page and "mercurial" not in page and "auspicious" not in page
    assert "auspicious" in client.get("/archive/2026/").text
    assert client.get("/archive/2028/").status_code == 404


def test_search_index(client):
    index = client.get("/search.json").json
    assert index[0]["word"] == "gossamer" and index[0]["url"] == "/day/2027-03-10/"
    assert index[-1]["word"] == "auspicious"
    assert "mercurial" not in [e["word"] for e in index], "tomorrow's word stays secret"


def test_repeats_after_a_year(client, monkeypatch):
    monkeypatch.setattr(FakeDate, "now", date(2029, 1, 1))
    assert "nascent" in client.get("/").text
    assert client.get("/day/2028-02-29/").status_code == 200
    index = client.get("/search.json").json
    assert len(index) == 366 and index[0]["url"] == "/day/2029-01-01/"


def test_works_under_a_path(client):
    page = client.get("/", headers={"X-Forwarded-Prefix": "/adjectives"}).text
    assert 'href="/adjectives/archive/"' in page and 'href="/archive/"' not in page


# ---- newsletter

def test_signup_send_once_unsubscribe(app, client, outbox):
    runner = app.test_cli_runner()
    client.post("/subscribe/", data={"email": "reader@example.com"}, headers={"Host": "evil.example"})
    assert len(outbox) == 1 and "evil" not in outbox[0].as_string()
    runner.invoke(args=["send-daily"])
    assert len(outbox) == 1, "unconfirmed addresses get nothing"

    client.get(link(outbox[0], "confirm"))
    assert runner.invoke(args=["send-daily"]).exit_code == 0
    assert runner.invoke(args=["send-daily"]).exit_code == 0
    assert len(outbox) == 2, "one email a day, however often it runs"
    daily = outbox[1]
    assert daily["From"] == "Adjective of the Day <adjectives@dfbr.co.uk>"
    assert "gossamer" in daily.get_body(("plain",)).get_content()
    assert "gossamer" in daily.get_body(("html",)).get_content()
    assert daily["List-Unsubscribe"].startswith(f"<{BASE}/unsubscribe/")

    assert f"\nList-Unsubscribe: <{BASE}/unsubscribe/".encode() in daily.as_bytes(), "sent unencoded, on one line"

    for part in ("plain", "html"):
        text = daily.get_body((part,)).get_content()
        assert "https://adjectives.dfbr.co.uk/archive/" in text
        assert text.count(BASE) == 1, "only the unsubscribe link goes to the Pi"

    path = link(daily, "unsubscribe")
    assert "Stop sending" in client.get(path).text
    assert client.post(path).status_code == 200
    assert "no longer" in client.get(path).text


def test_repeat_signup_sends_nothing_more(client, outbox):
    join(client, outbox)
    client.post("/subscribe/", data={"email": "READER@example.com"})
    assert len(outbox) == 1


@pytest.mark.parametrize("bad", ["", "nope", "a@b", "a@b.c\nBcc: x@y.zz", "a b@c.dd", "a@b.cc,d@e.ff"])
def test_bad_addresses(client, outbox, bad):
    assert client.post("/subscribe/", data={"email": bad}).status_code == 400
    assert not outbox


def test_mail_failure_is_reported_and_retryable(app, client, outbox, monkeypatch):
    join(client, outbox)
    def broken():
        raise OSError("network is down")
    monkeypatch.setattr(mailer, "connect", broken)
    assert client.post("/subscribe/", data={"email": "new@example.com"}).status_code == 502
    assert app.test_cli_runner().invoke(args=["send-daily"]).exit_code == 1
    monkeypatch.setattr(mailer, "connect", lambda: FakeSMTP(outbox))
    assert app.test_cli_runner().invoke(args=["send-daily"]).exit_code == 0
    assert len(outbox) == 2


def test_all_emails_render(app, outbox):
    with app.test_request_context(base_url=BASE + "/"):
        for e in words.ENTRIES:
            month, day = map(int, e["date"].split("-"))
            mailer.build("a@b.cc", "x", "daily", unsubscribe_url="https://x", day=date(2028, month, day), entry=e).as_bytes()


# ---- public site

def test_public_build_has_the_same_pages_without_the_newsletter(client, tmp_path, monkeypatch):
    pytest.importorskip("flask_frozen")
    import build
    monkeypatch.setattr(app_module, "date", FakeDate)
    monkeypatch.setattr(build, "date", FakeDate)
    out = tmp_path / "site"
    build.build("https://words.example.org/sub", out)
    assert (out / "404.html").exists() and not (out / "subscribe").exists()
    assert len(list((out / "day").iterdir())) == 79
    for page in out.rglob("*.html"):
        text = page.read_text(encoding="utf-8")
        assert "ubscribe" not in text and "Daily email" not in text and "/subscribe/" not in text, page
        assert 'href="/sub/archive/"' in text
    article = lambda text: re.search(r"<article.*?</article>", text, re.S)[0]
    public = article((out / "day/2027-02-02/index.html").read_text(encoding="utf-8"))
    assert public.replace("/sub/", "/") == article(client.get("/day/2027-02-02/").text)


def test_published_log(tmp_path, monkeypatch):
    pytest.importorskip("flask_frozen")
    import build
    monkeypatch.setattr(build, "date", FakeDate)
    build.write_log(tmp_path / "log.md")
    text = (tmp_path / "log.md").read_text(encoding="utf-8")
    assert "**auspicious**" in text and "**ephemeral**" in text and "March" not in text
