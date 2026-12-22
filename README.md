# Adjective of the Day

One adjective a day, with its definition, its story, two examples and at least five
similar, opposite and related adjectives. There's a website with a searchable archive,
and a matching daily email.

It runs by itself on a Raspberry Pi Zero, visible only on the tailnet. All 366 entries
are already written, one for each date (29 February included), so nothing is generated
at run time. After a year it starts again from the beginning.

## Install

On the Pi, as the user that should run it:

```sh
git clone git@github.com:dfbr/adjectiveOfTheDay.git ~/adjectiveOfTheDay
cd ~/adjectiveOfTheDay
./install.sh
```

Have a Fastmail **app password with SMTP access** ready (in Fastmail's settings, under
Privacy & Security). The installer asks for it along with your main Fastmail username.
The site is then at `https://<pi>.<tailnet>.ts.net/adjectives/`.

Check that email works, then sign up on the site:

```sh
python3 -m flask --app app send-test you@example.com
```

| Option | Effect |
|---|---|
| `--time 07:00` | when the daily email goes out |
| `--path /adjectives` | where nginx serves the site |
| `--port 8087` | the app's local port |
| `--mail` | enter the Fastmail login again |
| `--update` | `git pull`, reinstall, restart |
| `--uninstall` | remove the services (subscribers are kept) |

The installer adds `/etc/nginx/pi-locations/adjectives.conf` and registers with pi-index,
like the other projects. nginx must include `/etc/nginx/pi-locations/*.conf`; the
installer says so if it doesn't.

## How it works

| Part | Uses |
|---|---|
| Website | Flask and Jinja templates, run by gunicorn behind nginx (`app.py`, `templates/`) |
| Content | one JSON file (`content/entries.json`), looked up by date (`words.py`) |
| Subscribers | SQLite, in `instance/subscribers.db` |
| Email | Python's `email` and `smtplib`, through Fastmail SMTP (`mailer.py`) |
| Schedule | a systemd timer, `adjectives-send.timer` |

- New subscribers must follow a link in a confirmation email. Every daily email has an
  unsubscribe link.
- If sending fails, it's retried every 15 minutes. If the Pi was off at the usual time,
  the email goes out when it's next on. Each send is recorded, so a retry doesn't send twice.
- The email contains the whole entry. Its links open only on devices on the tailnet, so
  someone without Tailscale could read it but couldn't confirm or unsubscribe.
- The app password is in `instance/config.toml` (mode 600, not in git).

```sh
python3 -m flask --app app subscribers    # who is signed up
systemctl list-timers 'adjectives-*'
journalctl -u 'adjectives-*' -f
```

To change content, edit `content/entries.json` and restart `adjectives-web`. `FIRST_DAY`
in `instance/config.toml` sets where the archive begins (default `2026-12-22`).

## The word list

`content/adjectives-ranked.tsv` holds the 100,000 most used single-word English
adjectives, most used first. The 366 daily words all come from it.

- What counts as an adjective: English Wiktionary, via [kaikki.org](https://kaikki.org)
  (CC BY-SA). Slurs, and words whose main sense is vulgar or offensive, were left out.
  So were most alternative spellings.
- How often it's used: how many times it appears *as an adjective* in the Google Books
  Ngram corpus (English, 2020 release), in books from 1980 onwards (CC BY 3.0).

The far end of the list is obscure: number 100,000 appears only 58 times. Hyphenated
words aren't included, because the corpus splits them.

## Development

```sh
pip install flask pytest
python3 -m flask --app app run --debug
python3 -m pytest
```

Fonts: Alegreya and IM Fell Double Pica, both under the SIL Open Font License
(`static/fonts/`).
