"""RC-34c end to end: three days of the real runner, a brand that fails and is retried, and updates between
(docs/specs/RC-34-website.md, "Test plan", and criteria 23, 25 to 29, and 31).

The runner starts the real watch job in this process, and the updates are the real command.  Yahoo, Gmail,
the photos, and the clock are fakes; the database and the lock are real.
"""
import logging
import sqlite3

import pytest
import requests

from rc24c1_helpers import emailed
from rc25_helpers import lr, settings  # noqa: F401
from rc34_helpers import default_pages, first_added, item, listing_rows, page_of, state
from rc34c_helpers import *  # noqa: F401,F403
from test_rc26_one_email import KAPITAL, RICK, UNDERCOVER
from test_rc31_runner import cfg, dec22, world  # noqa: F401  (cfg and world are fixtures)


def test_rc34_three_days_of_checks_retries_and_updates(world, settings, monkeypatch, capsys, caplog):
    import db
    import watch_run

    caplog.set_level(logging.DEBUG)
    path = db.get_db_path()
    monkeypatch.setenv("RAINCHECK_STATE_DIR", str(settings.state_dir))
    now = [None]
    monkeypatch.setattr(watch_run, "_utc_now", lambda: now[0])
    normal = default_pages()
    world.yahoo.pages = dict(normal)
    printed = []

    def start(day, hour, minute=0):
        now[0] = ny(12, day, hour, minute)
        return world.start(dec22(hour, minute).replace(day=day))

    def run_update(day, hour, minute=0):
        """The brands asked for."""
        now[0] = ny(12, day, hour, minute)
        mark, sent = len(world.yahoo.calls), len(world.sender.calls)
        capsys.readouterr()
        watch_run.main(UPDATE)
        captured = capsys.readouterr()
        printed.append(captured.out + captured.err)
        assert len(world.sender.calls) == sent, "an update sent an email"
        return world.yahoo.calls[mark:]

    # day 1: one brand fails, and the retry an hour later finds it
    world.lose(KAPITAL)
    start(21, 19)
    assert state(path)["problem"] == "some"
    assert run_update(21, 19, 10) == []
    world.yahoo.pages[KAPITAL] = normal[KAPITAL]
    assert start(21, 20) == 0
    assert state(path)["problem"] is None
    assert len(world.listing_emails) == 2

    # that night, an update finds a new listing
    world.yahoo.pages[RICK] = page_of(item("r1", bids=5, price=25000), item("r2", bids=4, price=3000), item("r9", bids=2))
    assert run_update(21, 20, 29) == []
    assert run_update(21, 20, 30) == [RICK, KAPITAL, UNDERCOVER]
    assert listing_rows(path)[(RICK, "r1")]["price_yen"] == 25000
    assert first_added(path)["r9"] == "2026-12-21"
    assert "r9" not in [auction_id for auction_id, _ in emailed(path, RICK)]

    # day 2: an update fails on the third brand, and none starts while the daily check is due
    world.yahoo.pages[UNDERCOVER] = requests.HTTPError("made-up 503")
    before = listing_rows(path)
    assert run_update(22, 10) == [RICK, KAPITAL, UNDERCOVER]
    assert state(path)["problem"] == "some"
    assert {key: row for key, row in listing_rows(path).items() if key[0] == UNDERCOVER} == {
        key: row for key, row in before.items() if key[0] == UNDERCOVER
    }
    world.yahoo.pages[UNDERCOVER] = normal[UNDERCOVER]
    assert run_update(22, 18, 45) == []
    assert start(22, 19) == 0
    assert "/r9" in world.listing_emails[-1].text
    assert state(path)["problem"] is None and state(path)["check_day"] == "2026-12-22"

    # day 3: the connection is not there yet, and a minute later it is
    world.yahoo.pages[RICK] = requests.ConnectionError("offline")
    assert run_update(23, 11) == [RICK]
    assert state(path)["problem"] == "connection"
    world.yahoo.pages[RICK] = normal[RICK]
    assert run_update(23, 11, 1) == [RICK, KAPITAL, UNDERCOVER]
    assert state(path)["problem"] is None
    assert listing_rows(path)[(RICK, "r9")]["missing"] == 1
    assert start(23, 19) == 0
    assert state(path)["check_day"] == "2026-12-23"
    assert lock_is_free(settings.state_dir)

    # the made-up seller is stored with the listings and nowhere else
    assert any(row["seller_id"] == SELLER_ID for row in listing_rows(path).values())
    conn = sqlite3.connect(path)
    names = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
    others = {
        name: repr(conn.execute(f'SELECT * FROM "{name}"').fetchall()) for name in names if name != "website_listings"
    }
    conn.close()
    capsys.readouterr()
    places = {
        "updates": "".join(printed),
        "job output": "".join(world.execute.outputs),
        "log records": "".join(record.getMessage() + str(record.exc_info or "") for record in caplog.records),
        "emails": "".join(sent.subject + sent.html + sent.text for sent in world.sender.calls),
        "other tables": repr(others),
        "state and log files": "".join(
            file.read_text(encoding="utf-8", errors="replace")
            for folder in (settings.state_dir, settings.log_dir) for file in folder.rglob("*") if file.is_file()
        ),
    }
    assert all(places.values()), {name: len(text) for name, text in places.items()}
    assert [name for name, text in places.items() if SELLER_ID in text] == []
