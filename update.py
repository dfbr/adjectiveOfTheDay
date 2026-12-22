#!/usr/bin/env python3
"""Bring this copy up to date with GitHub, if the new version works.

Fetches main, tries it in a temporary folder, and switches to it if it passes. Exits 0 when
up to date, 1 when something went wrong (this copy is then left as it was).

Run every night by adjectives-update.timer, which then restarts the website. It runs as the
normal user and never touches systemd or nginx: if install.sh changes, run it yourself.
"""
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# Public, so this needs no SSH key and works unattended
SOURCE = "https://github.com/dfbr/adjectiveOfTheDay.git"
SMOKE_TEST = """
import app, words
site = app.create_app({"DATABASE": "subscribers.db"})
client = site.test_client()
for page in ("/", "/archive/", "/search.json", "/subscribe/"):
    assert client.get(page).status_code == 200, page
assert len(words.BY_DAY) == 366, "a day is missing"
assert {"send-daily", "send-test"} <= set(site.cli.commands), "the email commands are missing"
"""


def git(*args: str, **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(ROOT), *args], check=True, **kwargs)


def revision(name: str) -> str:
    return git("rev-parse", name, capture_output=True, text=True).stdout.strip()


def main() -> int:
    old = revision("HEAD")
    try:
        git("fetch", "--quiet", SOURCE, "main", timeout=600)
        new = revision("FETCH_HEAD")
        base = git("merge-base", "HEAD", new, capture_output=True, text=True).stdout.strip()
    except (subprocess.SubprocessError, OSError) as exc:
        print(f"Couldn't check for a new version: {exc}", file=sys.stderr)
        return 1
    if base == new:
        print("Already up to date.")
        return 0

    with tempfile.TemporaryDirectory() as folder:
        archive = Path(folder) / "new.tar"
        code = Path(folder) / "code"
        code.mkdir()
        git("archive", "--output", str(archive), new)
        subprocess.run(["tar", "-xf", str(archive), "-C", str(code)], check=True)
        if subprocess.run([sys.executable, "-c", SMOKE_TEST], cwd=code).returncode:
            print(f"{new[:7]} doesn't work here, so staying on {old[:7]}.", file=sys.stderr)
            return 1
    try:
        git("merge", "--ff-only", "--quiet", new)
    except subprocess.CalledProcessError:
        print("Local changes are in the way of the update. See: git status", file=sys.stderr)
        return 1
    print(f"Updated from {old[:7]} to {new[:7]}.")
    if git("diff", "--name-only", old, new, "--", "install.sh", capture_output=True, text=True).stdout:
        print("install.sh has changed: run ./install.sh when convenient.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
