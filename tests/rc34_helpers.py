"""Shared helpers for the RC-34 (website) tests, docs/specs/RC-34-website.md.

Interface assumptions the spec leaves open, kept in one place:

- `watch_run.main` takes `--website-day YYYY-MM-DD` together with `--all-brands --email` (and with `--retry`).
- `watch_run._utc_now` stays the one clock of a run, the website step included.
- The three website tables are read with plain sqlite3; no new function name is assumed.
- A failure of the website step is made with SQLite triggers on the website tables, so no private name is assumed.
- `seller_rating` is stored as Yahoo's own text, such as `99.8%`.
"""
import contextlib
import io
import json
import re
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from rc24_pages import make_page, make_record
from rc24b_config import install_test_config, render_toml
from rc24c1_helpers import NOW, PhotoFactory, Sender, patch_photos, patch_sender, with_bids_record
from test_rc26_one_email import EMAIL, KAPITAL, RICK, UNDERCOVER, three_brands

DAY1, DAY2, DAY3 = "2026-11-28", "2026-11-29", "2026-11-30"
FAR_END = "2026-12-30T22:00:00+09:00"
TABLES = ("website_listings", "website_first_added", "website_state")
BRANDS = (RICK, KAPITAL, UNDERCOVER)
# made up, like every seller ID in the tests
SELLER_ID = "MadeUpWebsiteSeller7Qx2Lm9Rt4"


def item(auction_id, *, bids=2, price=9000, end=FAR_END, seller=SELLER_ID, rating="99.8%", **overrides):
    """One Yahoo record that passes every gate of the test config. `end`, `seller`, `rating` may be None."""
    record = with_bids_record(auction_id, bids, price, title=f"title {auction_id}", end_time=end)
    if end is None:
        del record["endTime"]
    if seller is not None:
        record["seller"] = {"userId": seller} if rating is None else {"userId": seller, "goodRating": rating}
    record.update(overrides)
    return record


def page_of(*records, zero_bids=3):
    rows = sorted(records, key=lambda record: -record["bidCount"])
    rows += [make_record(auctionId=f"z{n}", title=f"zero {n}", bidCount=0) for n in range(zero_bids)]
    return make_page(rows)


def default_pages():
    """Two passing listings per brand."""
    return {
        RICK: page_of(item("r1", bids=5, price=23000), item("r2", bids=4, price=3000)),
        KAPITAL: page_of(item("k1", bids=3, price=4000), item("k2", bids=2, price=2500)),
        UNDERCOVER: page_of(item("u1", bids=7, price=21000), item("u2", bids=6, price=11000)),
    }


DEFAULT_IDS = {(RICK, "r1"), (RICK, "r2"), (KAPITAL, "k1"), (KAPITAL, "k2"), (UNDERCOVER, "u1"), (UNDERCOVER, "u2")}


class Yahoo:
    """A page per brand; an exception in `pages` is raised instead. `calls` holds every requested address."""

    def __init__(self):
        self.pages = default_pages()
        self.calls = []

    def __call__(self, url):
        self.calls.append(url)
        answer = self.pages[re.search(r"brand_id=(\d+)", url).group(1)]
        if isinstance(answer, BaseException):
            raise answer
        return answer


class Clock:
    def __init__(self, now=NOW):
        self.now = now

    def __call__(self):
        return self.now

    def forward(self, **delta):
        self.now += timedelta(**delta)


class Env:
    def __init__(self, monkeypatch, tmp_path, *, yahoo, sender, photos, clock):
        import db

        self.monkeypatch, self.tmp_path = monkeypatch, tmp_path
        self.yahoo, self.sender, self.photos, self.clock = yahoo, sender, photos, clock
        self.db = Path(db.get_db_path())
        self.failed_file = tmp_path / "state" / "stamps" / "failed.json"

    def run(self, argv):
        import watch_run

        return watch_run.main(argv)

    def check(self, day=DAY1, *extra):
        """The daily job as the runner starts it."""
        return self.run(EMAIL + ["--website-day", day, "--failed-file", str(self.failed_file), *extra])

    def retry(self, day=DAY1):
        return self.check(day, "--retry")

    def config(self, brands):
        """Watch only these brands of the three."""
        data = three_brands()
        data["brands"] = {key: brand for key, brand in data["brands"].items() if brand["yahoo_brand_id"] in brands}
        install_test_config(self.monkeypatch, self.tmp_path, render_toml(data))


@pytest.fixture
def site(monkeypatch, tmp_path):
    import db
    import watch.yahoo_source as source
    import watch_run

    install_test_config(monkeypatch, tmp_path, render_toml(three_brands()))
    clock = Clock()
    monkeypatch.setattr(watch_run, "_utc_now", clock)
    monkeypatch.delenv("RAINCHECK_DRY_RUN", raising=False)
    yahoo = Yahoo()
    monkeypatch.setattr(source, "fetch_page", yahoo)
    monkeypatch.setattr(source.time, "sleep", lambda _seconds: None)
    with contextlib.redirect_stdout(io.StringIO()):
        db.init_db()
    return Env(
        monkeypatch, tmp_path, yahoo=yahoo, clock=clock,
        sender=patch_sender(monkeypatch, Sender()), photos=patch_photos(monkeypatch, PhotoFactory()),
    )


# ---------------------------------------------------------------- reading the website tables


def query(path, sql, params=()):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in conn.execute(sql, params)]
    finally:
        conn.close()


def listing_rows(path):
    """(brand ID, auction ID) -> that row of website_listings."""
    return {(row["yahoo_brand_id"], row["auction_id"]): row for row in query(path, "SELECT * FROM website_listings")}


def first_added(path):
    return {row["auction_id"]: row["check_day"] for row in query(path, "SELECT * FROM website_first_added")}


def state(path):
    """The one row of website_state, or None."""
    rows = query(path, "SELECT * FROM website_state")
    assert len(rows) <= 1
    return rows[0] if rows else None


def snapshot(path):
    return {table: sorted((tuple(row.values()) for row in query(path, f"SELECT * FROM {table}")), key=repr) for table in TABLES}


EMPTY = {table: [] for table in TABLES}


def instant(text):
    parsed = datetime.fromisoformat(text)
    assert parsed.utcoffset() is not None, f"{text!r} has no UTC offset"
    return parsed


# ---------------------------------------------------------------- making the website step fail


def break_table(path, table, *, operations=("INSERT", "UPDATE", "DELETE"), when=None, message="secret detail"):
    """From now on the database refuses these writes, which raises sqlite3.IntegrityError inside the step."""
    conn = sqlite3.connect(path)
    try:
        for operation in operations:
            condition = f" WHEN {when}" if when else ""
            conn.execute(
                f"CREATE TRIGGER rc34_{table}_{operation} BEFORE {operation} ON {table}{condition} "
                f"BEGIN SELECT RAISE(ABORT, '{message}'); END"
            )
        conn.commit()
    finally:
        conn.close()


def repair(path):
    conn = sqlite3.connect(path)
    try:
        for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'rc34_%'").fetchall():
            conn.execute(f"DROP TRIGGER {name}")
        conn.commit()
    finally:
        conn.close()


WEBSITE_ERROR = "Error: could not update the website (IntegrityError)"


def raise_in_gate(monkeypatch, *auction_ids, message="secret detail"):
    """The first gate raises for these listings."""
    from watch.gates import NotWomensGate

    real = NotWomensGate.check

    def check(self, listing):
        if listing.auction_id in auction_ids:
            raise KeyError(message)
        return real(self, listing)

    monkeypatch.setattr(NotWomensGate, "check", check)


def failed_ids(path):
    return json.loads(path.read_text(encoding="utf-8"))["yahoo_brand_ids"]
