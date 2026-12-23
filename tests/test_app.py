import csv
import re
from datetime import date, timedelta
from pathlib import Path

import pytest

import app as app_module
import send
import words

ENTRIES = [e for year in words.YEARS for e in year.values()]
TOTAL = 7 * 365 + 2  # 29 February in 2028 and 2032


class FakeDate(date):
    now = date(2027, 3, 10)

    @classmethod
    def today(cls):
        return cls.now


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setattr(app_module, "date", FakeDate)
    monkeypatch.setattr(FakeDate, "now", date(2027, 3, 10))
    return app_module.create_app({"TESTING": True})


@pytest.fixture
def client(app):
    return app.test_client()


# ---- content

def test_every_day_of_every_year_has_a_complete_entry():
    days = {(date(2028, 1, 1) + timedelta(n)).strftime("%m-%d") for n in range(366)}
    assert set(words.YEARS[0]) == days
    assert all(set(year) >= days - {"02-29"} for year in words.YEARS)
    assert len({e["word"].lower() for e in ENTRIES}) == len(ENTRIES), "no word is used twice"
    for e in ENTRIES:
        associated = e["similar"] + e["opposite"] + e["related"]
        assert len(set(associated)) >= 5 and e["word"] not in associated, e["word"]
        assert e["definition"] and e["pronunciation"] and len(e["explanation"]) > 150, e["word"]
        assert len(e["examples"]) == 2 and all(e["word"].lower() in x.lower() for x in e["examples"]), e["word"]


def test_seven_years_then_again():
    days = [words.START + timedelta(n) for n in range(TOTAL)]
    assert days[-1] == date(2033, 12, 21)
    assert len({words.for_date(d)["word"] for d in days}) == len(days)
    assert words.for_date(date(2033, 12, 22)) == words.for_date(words.START)
    assert words.for_date(date(2034, 1, 1)) == words.for_date(date(2027, 1, 1))


def test_words_come_from_the_ranked_list():
    with open(Path(words.__file__).parent / "content/adjectives-ranked.csv", newline="", encoding="utf-8") as file:
        ranks = {row["adjective"].lower(): int(row["rank"]) for row in csv.DictReader(file)}
    assert len(ranks) == 100_000
    assert all(ranks[e["word"].lower()] == e["rank"] for e in ENTRIES)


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


def test_search_index_lists_a_repeated_word_once(client, monkeypatch):
    monkeypatch.setattr(FakeDate, "now", date(2034, 1, 1))
    assert "nascent" in client.get("/").text
    assert client.get("/day/2028-02-29/").status_code == 200
    index = client.get("/search.json").json
    assert len(index) == len({e["word"] for e in index}) == TOTAL
    assert index[0]["url"] == "/day/2034-01-01/"


def test_works_under_a_path(client):
    page = client.get("/", headers={"X-Forwarded-Prefix": "/adjectives"}).text
    assert 'href="/adjectives/archive/"' in page and 'href="/archive/"' not in page


def test_links_only_go_back(app, monkeypatch):
    last = words.START + timedelta(2 * TOTAL)  # well into the repeat
    for day in (words.START + timedelta(n) for n in range(0, 2 * TOTAL, 5)):
        links = words.earlier(day, words.START)
        targets = [*links["issued"].values(), *(d for d, _ in links["see_also"])]
        assert all(words.START <= d < day for d in targets), day
        assert all(words.for_date(d)["word"] == word for word, d in links["issued"].items())
        assert words.for_date(day)["word"] not in [e["word"] for _, e in links["see_also"]]
    monkeypatch.setattr(FakeDate, "now", last)
    monkeypatch.setattr(send, "create_app", lambda _config: app)
    day = date(2028, 12, 26)  # charitable
    page = re.search(r"<article.*?</article>", app.test_client().get(f"/day/{day}/").text, re.S)[0]
    email = send.build(day)
    text, html = (email.get_body((kind,)).get_content() for kind in ("plain", "html"))
    see_also = words.related_before(day, words.START)
    assert see_also
    for d, entry in see_also:
        assert f'href="/day/{d}/"' in page and entry["definition"] in text + html
        assert f"https://adjectives.dfbr.co.uk/day/{d}/" in text and f"/day/{d}/" in html
    for d in map(date.fromisoformat, re.findall(r"/day/([\d-]+)/", text + html)):
        assert d < day


def test_first_day_has_no_links():
    assert words.earlier(words.START, words.START) == {"issued": {}, "see_also": []}


# ---- email

def test_email(monkeypatch):
    sent = []

    class FakeSMTP:
        def __init__(self, host, port, **_): sent.append((host, port))
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def login(self, *login): sent.append(login)
        def send_message(self, msg): sent.append(msg)

    monkeypatch.setattr(send.smtplib, "SMTP_SSL", FakeSMTP)
    monkeypatch.setenv("FASTMAIL_USERNAME", "me")
    monkeypatch.setenv("FASTMAIL_PASSWORD", "secret")
    send.send(send.build(date(2027, 3, 10)))
    assert sent[:2] == [("smtp.fastmail.com", 465), ("me", "secret")]
    msg = sent[2]
    assert msg["From"] == "Adjective of the Day <adjectives@dfbr.co.uk>" and msg["To"] == "adjectives@dfbr.co.uk"
    assert msg["Subject"] == "Gossamer: 10 March 2027"
    for part in ("plain", "html"):
        text = msg.get_body((part,)).get_content()
        assert "gossamer" in text and "https://adjectives.dfbr.co.uk/archive/" in text
        assert "ubscribe" not in text and "ts.net" not in text


def test_all_emails_render():
    for n in range(0, TOTAL, 7):
        send.build(words.START + timedelta(n)).as_bytes()


# ---- public site

def test_public_build_has_the_same_pages(client, tmp_path, monkeypatch):
    pytest.importorskip("flask_frozen")
    import build
    monkeypatch.setattr(app_module, "date", FakeDate)
    monkeypatch.setattr(build, "date", FakeDate)
    out = tmp_path / "site"
    build.build("https://words.example.org/sub", out)
    assert (out / "404.html").exists()
    assert len(list((out / "day").iterdir())) == 79
    for page in out.rglob("*.html"):
        text = page.read_text(encoding="utf-8")
        assert 'href="/sub/archive/"' in text, page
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
