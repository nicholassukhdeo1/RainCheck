"""RC-34c: the update itself (docs/specs/RC-34-website.md, criteria 21 to 23, 26, and 31).

`watch_run.main` runs in this process against a temporary database, with a fake Yahoo and a fake clock.
"""
import logging
import re
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest
import requests

from rc34_helpers import DAY1, DAY2, DAY3, break_table, default_pages, first_added, raise_in_gate, snapshot
from rc34_helpers import TABLES, make_page, make_record
from rc34c_helpers import *  # noqa: F401,F403


def all_rows(path, *, but=TABLES):
    names = [row["name"] for row in query(path, "SELECT name FROM sqlite_master WHERE type = 'table'")]
    return {name: repr(query(path, f'SELECT * FROM "{name}"')) for name in names if name not in but}


def all_files(env):
    """Every file the test run has written, with its bytes, except the database and the new lock file."""
    return {
        str(path.relative_to(env.tmp_path)): path.read_bytes()
        for path in env.tmp_path.rglob("*")
        if path.is_file() and not path.name.startswith("test.db") and path.name != "yahoo.lock"
    }


# ---------------------------------------------------------------- criterion 21


def test_rc34_c21_an_update_reads_the_daily_checks_32_lists_once_each(monkeypatch, site):
    import watch.config

    # the committed config: 8 brand pages and 24 name searches
    committed = Path(__file__).resolve().parent.parent / "config" / "watches.toml"
    monkeypatch.setattr(watch.config, "CONFIG_PATH", committed)
    nothing_with_bids = make_page([make_record(auctionId="z1", title="zero", bidCount=0)])
    asked = []
    import watch.yahoo_source as source

    monkeypatch.setattr(source, "fetch_page", lambda url: asked.append(url) or nothing_with_bids)
    monkeypatch.setattr(source, "PAGE_PAUSE_SECONDS", 0)  # the pause between two searches
    assert site.check(DAY1) == 0
    daily = list(asked)
    assert len(daily) == len(set(daily)) == 32
    asked.clear()
    site.clock.forward(hours=1)
    assert update(site) == 0
    assert sorted(asked) == sorted(daily)


def test_rc34_c21_an_update_saves_new_prices_and_handles_rows_like_a_daily_check(four):
    first_check(four)
    four.yahoo.pages[RICK] = page_of(item("r1", bids=5, price=31000, end="2026-12-29T22:00:00+09:00"))
    four.yahoo.pages[KAPITAL] = page_of(item("k1", bids=0, price=4000))
    four.clock.forward(minutes=5)
    read_at = four.clock.now
    assert update(four) == 0
    rows = listing_rows(four.db)
    assert requested(four) == list(FOUR)
    assert (rows[(RICK, "r1")]["price_yen"], rows[(RICK, "r1")]["end_time"][:10]) == (31000, "2026-12-29")
    assert datetime.fromisoformat(rows[(RICK, "r1")]["read_at"]) == read_at
    assert rows[(RICK, "r2")]["missing"] == 1  # not found
    assert (KAPITAL, "k1") not in rows  # read, and it no longer passes
    four.clock.forward(hours=1)
    four.yahoo.pages = pages_of_four()
    assert update(four) == 0
    assert listing_rows(four.db)[(RICK, "r2")]["missing"] == 0


def test_rc34_c21_a_gate_that_raises_keeps_the_old_row_and_expired_and_removed_brand_rows_go(four, monkeypatch):
    four.yahoo.pages[RICK] = page_of(item("r1", price=23000), item("old", end="2026-11-28T23:00:00+09:00"))
    first_check(four)  # "old" ends at 14:00 UTC, one hour after the check
    data = four_brand_data()
    del data["brands"]["fourth"]
    install_test_config(monkeypatch, four.tmp_path, render_toml(data))
    four.clock.forward(minutes=16)
    four.yahoo.pages[RICK] = page_of(item("r1", price=99000))
    raise_in_gate(monkeypatch, "r1")
    update(four)
    rows = listing_rows(four.db)
    assert rows[(RICK, "r1")]["price_yen"] == 23000 and rows[(RICK, "r1")]["missing"] == 0
    assert (RICK, "old") not in rows and (FOURTH, "f1") not in rows


def test_rc34_c21_each_brand_is_saved_as_soon_as_it_is_read(four, monkeypatch):
    import watch.yahoo_source as source

    first_check(four)
    four.yahoo.pages[RICK] = page_of(item("r1", price=31000))
    four.yahoo.pages[KAPITAL] = page_of(item("k1", price=4100))
    seen = []

    def watching(url):
        seen.append((price(four, RICK, "r1"), price(four, KAPITAL, "k1")))
        return four.yahoo(url)

    monkeypatch.setattr(source, "fetch_page", watching)
    update(four)
    assert seen == [(23000, 4000), (31000, 4000), (31000, 4100), (31000, 4100)]


def test_rc34_c21_before_the_first_daily_check_an_update_reads_nothing(four):
    four.clock.forward(hours=2)
    assert not runs(four)
    assert snapshot(four.db) == {table: [] for table in TABLES}
    first_check(four)
    assert runs(four)


# ---------------------------------------------------------------- criterion 22


def test_rc34_c22_an_update_writes_nothing_but_the_website_tables_also_when_things_fail(four, monkeypatch):
    import watch.review_page as review_page

    # a daily check with a failed brand leaves a retry file, and a removed title leaves a review page
    four.yahoo.pages[RICK] = page_of(item("r1"), item("r5", title="title r5 風"))
    four.yahoo.pages[KAPITAL] = requests.ConnectionError("offline")
    assert four.check(DAY1) == 3
    assert list(review_page.REVIEW_DIR.glob("*.html")) and four.failed_file.is_file()
    write_stamp(four.state_dir, DAY1)
    four.clock.forward(hours=1, minutes=1)

    before_tables, before_files = all_rows(four.db), all_files(four)
    before_site = snapshot(four.db)
    sent, photographed = len(four.sender.calls), len(four.photos.calls)
    raise_in_gate(monkeypatch, "r1")
    four.yahoo.pages = pages_of_four()
    four.yahoo.pages[RICK] = page_of(item("r1"), item("r5", title="title r5 風"), item("r9"))
    four.yahoo.pages[UNDERCOVER] = requests.HTTPError("made-up")
    four.yahoo.calls.clear()
    update(four)

    assert requested(four) == [RICK, KAPITAL, UNDERCOVER], "the update did not run"
    assert snapshot(four.db) != before_site, "the update saved nothing"
    assert all_rows(four.db) == before_tables
    assert all_files(four) == before_files
    assert (len(four.sender.calls), len(four.photos.calls)) == (sent, photographed)


# ---------------------------------------------------------------- criterion 23


def test_rc34_c23_a_listing_an_update_finds_first_is_new_is_emailed_next_and_then_loses_the_label(four, monkeypatch):
    from rc34b_helpers import boxes, by_id, serving

    def labels(name):
        with serving(monkeypatch, four.db, four.clock) as server:
            return boxes(by_id(server.page().document, name))

    assert four.check(DAY1) == 0
    four.clock.forward(days=1)
    assert four.check(DAY2) == 0
    four.clock.forward(hours=19)  # 03:00 the next night, New York
    four.yahoo.pages[RICK] = page_of(item("r1"), item("r2"), item("r9"))
    sent = len(four.sender.calls)
    assert update(four) == 0
    assert len(four.sender.calls) == sent
    assert first_added(four.db)["r9"] == DAY2 == state(four.db)["check_day"]
    assert labels("r9") == ["new"] and labels("r1") == []

    four.clock.forward(hours=5)
    assert four.check(DAY3) == 0
    assert "/r9" in four.sender.calls[-1].text and "/r1" not in four.sender.calls[-1].text
    assert labels("r9") == []


def test_rc34_c23_an_update_after_the_first_check_gives_no_labels(four):
    first_check(four)
    four.yahoo.pages[RICK] = page_of(item("r1"), item("r9"))
    update(four)
    assert first_added(four.db)["r9"] == state(four.db)["first_check_day"] == state(four.db)["check_day"] == DAY1


# ---------------------------------------------------------------- criterion 26


@pytest.mark.parametrize(
    "failure",
    [requests.HTTPError("made-up 503"), requests.ReadTimeout("made-up"), "<html>a page nobody can read</html>"],
    ids=["http-error", "timeout", "unreadable-page"],
)
def test_rc34_c26_a_yahoo_error_on_the_third_brand_stops_the_update_and_keeps_the_first_two(four, failure):
    first_check(four)
    before = listing_rows(four.db)
    four.yahoo.pages = {
        RICK: page_of(item("r1", price=31000)),  # r2 is gone
        KAPITAL: page_of(item("k1", price=4100)),
        UNDERCOVER: failure,
        FOURTH: page_of(),
    }
    assert update(four) != 0
    assert requested(four) == [RICK, KAPITAL, UNDERCOVER]
    after = listing_rows(four.db)
    assert after[(RICK, "r1")]["price_yen"] == 31000 and after[(KAPITAL, "k1")]["price_yen"] == 4100
    assert after[(RICK, "r2")]["missing"] == 1
    for key in ((UNDERCOVER, "u1"), (FOURTH, "f1")):
        assert after[key] == before[key]
    assert state(four.db)["problem"] == "some"


def test_rc34_c26_a_lost_connection_stops_the_update_and_keeps_what_was_read(four):
    first_check(four)
    before = listing_rows(four.db)
    four.yahoo.pages[RICK] = page_of(item("r1", price=31000))
    four.yahoo.pages[UNDERCOVER] = requests.ConnectionError("offline")
    update(four)
    assert requested(four) == [RICK, KAPITAL, UNDERCOVER]
    after = listing_rows(four.db)
    assert after[(RICK, "r1")]["price_yen"] == 31000
    assert after[(UNDERCOVER, "u1")] == before[(UNDERCOVER, "u1")]
    assert after[(FOURTH, "f1")] == before[(FOURTH, "f1")]
    # the spec's table has two rows that fit; the report asks which one is meant
    assert state(four.db)["problem"] in ("some", "connection")


@pytest.mark.parametrize(
    "failure, problem",
    [(requests.HTTPError("made-up 503"), "all"), (requests.ConnectionError("offline"), "connection")],
    ids=["yahoo", "connection"],
)
def test_rc34_c26_an_error_before_any_brand_is_done_changes_no_listing(four, failure, problem):
    first_check(four)
    before = snapshot(four.db)["website_listings"]
    four.yahoo.pages[RICK] = failure
    update(four)
    assert requested(four) == [RICK]
    assert snapshot(four.db)["website_listings"] == before
    assert state(four.db)["problem"] == problem


# ---------------------------------------------------------------- the settled rule for a daily check


@pytest.mark.parametrize(
    "failed, failure, problem",
    [
        ((KAPITAL,), requests.ConnectionError("offline"), "some"),
        ((KAPITAL,), requests.HTTPError("made-up"), "some"),
        (FOUR, requests.HTTPError("made-up"), "all"),
        # "prices not updated when no brand could be read", also when the connection was the reason
        (FOUR, requests.ConnectionError("offline"), "all"),
    ],
    ids=["one-connection", "one-http", "all-http", "all-connection"],
)
def test_rc34_c27_a_daily_check_with_a_failed_brand_sets_the_failure_line(four, failed, failure, problem):
    assert four.check(DAY1) == 0
    assert state(four.db)["problem"] is None
    four.clock.forward(days=1)
    for brand in failed:
        four.yahoo.pages[brand] = failure
    four.check(DAY2)
    assert state(four.db)["problem"] == problem


def test_rc34_c27_a_first_check_with_a_failed_brand_sets_the_line_too(four):
    four.yahoo.pages[KAPITAL] = requests.ConnectionError("offline")
    assert four.check(DAY1) == 3
    assert state(four.db)["problem"] == "some"


@pytest.mark.parametrize("before", ["all", "connection"])
def test_rc34_c27_a_later_read_of_some_brands_turns_none_updated_into_some(four, before):
    first_check(four)
    set_state(four, problem=before)
    four.yahoo.pages[KAPITAL] = requests.HTTPError("made-up")
    update(four)
    assert state(four.db)["problem"] == "some"


def test_rc34_c27_a_line_stays_until_an_update_in_which_every_brand_worked(four):
    first_check(four)
    set_state(four, problem="some")
    four.yahoo.pages[RICK] = requests.HTTPError("made-up")
    update(four)
    assert state(four.db)["problem"] is not None
    four.clock.forward(hours=1)
    four.yahoo.pages = pages_of_four()
    assert update(four) == 0
    assert state(four.db)["problem"] is None


# ---------------------------------------------------------------- criterion 31


def test_rc34_c31_updates_that_fail_never_print_or_log_the_seller_id(four, monkeypatch, capsys, caplog):
    caplog.set_level(logging.DEBUG)
    first_check(four)
    capsys.readouterr()
    caplog.clear()

    def everything_printed():
        captured = capsys.readouterr()
        records = "".join(record.getMessage() + str(record.exc_info or "") for record in caplog.records)
        caplog.clear()
        return captured.out + captured.err + records

    raise_in_gate(monkeypatch, "r2", message=SELLER_ID)
    four.yahoo.pages[UNDERCOVER] = requests.HTTPError(f"made-up failure about {SELLER_ID}")
    update(four)
    gate_and_yahoo = everything_printed()
    assert gate_and_yahoo.strip() and len(four.yahoo.calls) == 3, "nothing was checked"
    assert SELLER_ID not in gate_and_yahoo

    four.clock.forward(hours=1)
    four.yahoo.pages = pages_of_four()
    break_table(four.db, "website_listings", message=SELLER_ID)
    before = listing_rows(four.db)
    assert update(four) != 0
    save = everything_printed()
    assert "IntegrityError" in save and SELLER_ID not in save
    assert listing_rows(four.db) == before
    assert SELLER_ID in repr(before), "no seller was stored"
    assert SELLER_ID not in repr(all_rows(four.db, but=("website_listings",)))
    for name, content in all_files(four).items():
        assert SELLER_ID.encode() not in content, name
