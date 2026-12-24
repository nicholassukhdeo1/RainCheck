"""RC-34d2 criteria 19 to 27 and 31 to 33: the command src/seller_lookup.py."""
import json
import logging
import os
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import requests

from rc24b_config import install_test_config, render_toml
from rc34_helpers import DAY1, RICK, break_table, site  # noqa: F401  (site is a fixture)
from rc34b_helpers import AUCTION, FLEA, ROOT, make_db
from rc34c_helpers import held_lock, lock_is_free, ny, write_stamp, write_waiting
from rc34d2_helpers import (
    NAME, Response, auction_page, listing, lookup, seller_id, sellers_stored, state_of,  # noqa: F401
)
from test_rc26_one_email import three_brands

ONE, TWO = seller_id(1), seller_id(2)


def many(count, **changes):
    return [listing(f"a{number}", seller_id(number), hours=500, **changes) for number in range(count)]


def state_dir():
    return Path(os.environ["RAINCHECK_STATE_DIR"])


# ---------------------------------------------------------------- which pages, and how often


def test_rc34d_c19_a_seller_with_three_listings_under_two_brands_costs_one_request(lookup):
    lookup.store(listing("a1", hours=10), listing("a2", hours=30, brand="222"), listing("a3", hours=20))
    lookup.auctions.names[ONE] = NAME
    done = lookup.run()
    assert lookup.auctions.urls == [AUCTION + "a2"]
    assert (done.code, done.read, done.skipped, done.left, done.result) == (0, 1, 0, 0, "ok")
    (stored,) = sellers_stored(lookup.db).values()
    assert (stored["seller_id"], stored["name"], stored["review_count"]) == (ONE, NAME, 1250)
    assert datetime.fromisoformat(stored["read_at"]) == lookup.started[0]
    assert lookup.pauses in ([], [5])  # no pause is needed for one page


def test_rc34d_c20_no_request_for_unusable_listings(lookup):
    lookup.store(
        listing("f1", seller_id(1), url=FLEA + "f1"),
        listing("e1", seller_id(2), hours=-5),
        listing("m1", seller_id(3), missing=1),
        {**listing("n1"), "seller_id": None},
        listing("b1", "bad/id"),
    )
    done = lookup.run()
    assert lookup.auctions.calls == []
    assert (done.code, done.read, done.left, done.result) == (0, 0, 0, "ok")


def test_rc34d_c21_61_new_sellers_take_two_nights_with_5_seconds_between_pages(lookup):
    lookup.store(*many(61))
    first = lookup.run()
    assert (first.code, first.read, first.skipped, first.left, first.result) == (0, 60, 0, 1, "stopped")
    assert len(lookup.auctions.calls) == 60 and len(sellers_stored(lookup.db)) == 60
    places = [i for i, event in enumerate(lookup.events) if event == "request"]
    assert all(lookup.events[a + 1:b] == [("pause", 5)] for a, b in zip(places, places[1:])), lookup.events
    assert all(seconds == 5 for seconds in lookup.pauses)

    night_one = set(lookup.auctions.urls)
    lookup.auctions.calls.clear()
    lookup.clock.forward(days=1)
    second = lookup.run()
    assert (second.code, second.read, second.left, second.result) == (0, 1, 0, "ok")
    assert len(lookup.auctions.urls) == 1 and not night_one & set(lookup.auctions.urls)
    assert len(sellers_stored(lookup.db)) == 61


def test_rc34d_c22_a_seller_read_6_days_ago_is_left_alone_and_new_ones_come_before_a_7_day_old_one(lookup):
    lookup.store(listing("old", ONE, hours=500), listing("recent", TWO, hours=500), listing("new", seller_id(3)))
    lookup.known(ONE, ago=timedelta(days=7))
    lookup.known(TWO, ago=timedelta(days=6))
    lookup.run()
    assert lookup.auctions.urls == [AUCTION + "new", AUCTION + "old"]
    stored = sellers_stored(lookup.db)
    assert stored[ONE]["name"] == NAME and stored[TWO]["name"] == "kept_name"


# ---------------------------------------------------------------- what is stored


def test_rc34d_c23_good_1240_and_bad_10_store_1250(lookup):
    lookup.store(listing("a1"))
    lookup.run()
    assert sellers_stored(lookup.db)[ONE]["review_count"] == 1250


@pytest.mark.parametrize("raw, stored", [
    ("exam\nple\u202e_\u200buser", "exam ple_user"),
    ("x" * 500, "x" * 100),
], ids=["invisible-characters", "500-characters"])
def test_rc34d_c27_the_stored_name_is_clean(lookup, raw, stored):
    lookup.store(listing("a1"))
    lookup.auctions.names[ONE] = raw
    assert lookup.run().result == "ok"
    assert sellers_stored(lookup.db)[ONE]["name"] == stored


# ---------------------------------------------------------------- pages to skip


SKIPPED = {
    "404": 404,
    "410": 410,
    "no-seller-data": "<html></html>",
    "negative-point": lambda seller: auction_page(seller, good=-1),
    "missing-point": lambda seller: auction_page(seller, rating={"ult": {"goodPoint": 3}}),
    "empty-name": lambda seller: auction_page(seller, name="  "),
    "other-seller": auction_page(seller_id(99)),
}


@pytest.mark.parametrize("answer", SKIPPED.values(), ids=SKIPPED.keys())
def test_rc34d_c24_a_skipped_seller_keeps_the_older_row_and_the_next_one_is_read(lookup, answer):
    lookup.store(listing("new", ONE, hours=500), listing("old", TWO, hours=500))
    lookup.known(TWO, ago=timedelta(days=10))
    lookup.known(seller_id(3), ago=timedelta(days=10))  # no listing, so no request
    before = sellers_stored(lookup.db)
    lookup.auctions.by_url[AUCTION + "old"] = answer
    done = lookup.run()
    assert lookup.auctions.urls == [AUCTION + "new", AUCTION + "old"]
    assert (done.code, done.read, done.skipped, done.left, done.result) == (0, 1, 1, 0, "ok")
    assert sellers_stored(lookup.db)[TWO] == before[TWO]

    # and when the skipped one comes first
    lookup.auctions.calls.clear()
    lookup.auctions.by_url.clear()
    lookup.clock.forward(days=8)
    lookup.auctions.script = [answer]
    done = lookup.run()
    assert len(lookup.auctions.urls) == 2
    assert (done.read, done.skipped, done.result) == (1, 1, "ok")


def test_rc34d_c24_three_unusable_pages_in_a_row_end_the_lookup(lookup):
    lookup.store(*many(6))
    lookup.auctions.script = [404, "<html></html>", 410]
    done = lookup.run()
    assert len(lookup.auctions.calls) == 3
    assert (done.code, done.read, done.skipped, done.result) == (1, 0, 3, "yahoo_error")
    assert sellers_stored(lookup.db) == {}


def test_rc34d_c24_a_good_page_starts_the_count_of_unusable_pages_again(lookup):
    lookup.store(*many(7))
    good = auction_page
    lookup.auctions.script = [404, 404, good, 404, 404, good, 404]
    done = lookup.run()
    assert len(lookup.auctions.calls) == 7
    assert (done.code, done.read, done.skipped, done.result) == (0, 2, 5, "ok")


# ---------------------------------------------------------------- answers that end the lookup


ENDING = {
    "500": 500, "429": 429, "403": 403,
    "302": Response(302, headers={"Location": "https://auctions.yahoo.co.jp/"}),
    "timeout": requests.Timeout(f"secret {ONE} {NAME}"),
    "connection": requests.ConnectionError(f"secret {ONE} {NAME}"),
}


@pytest.mark.parametrize("answer", ENDING.values(), ids=ENDING.keys())
def test_rc34d_c25_such_an_answer_ends_the_lookup_after_one_request_and_keeps_earlier_sellers(lookup, answer):
    lookup.store(*many(5))
    lookup.auctions.script = [auction_page, auction_page, answer]
    done = lookup.run()
    assert len(lookup.auctions.calls) == 3
    assert (done.code, done.read, done.result) == (1, 2, "yahoo_error")
    assert len(sellers_stored(lookup.db)) == 2
    assert "secret" not in done.output and "MadeUpSeller" not in done.output
    assert AUCTION not in done.output
    if isinstance(answer, Exception):
        assert type(answer).__name__ in done.output


def test_rc34d_c25_each_seller_is_saved_as_soon_as_their_page_is_read(lookup):
    lookup.store(*many(3))
    seen = []
    record = lookup.auctions.on_request

    def look(url):
        record(url)
        seen.append(len(sellers_stored(lookup.db)))

    lookup.auctions.on_request = look
    lookup.run()
    assert seen == [0, 1, 2]


# ---------------------------------------------------------------- the 10 minutes


def test_rc34d_c26_no_request_starts_after_10_minutes_also_when_the_clock_jumps_in_a_pause(lookup):
    lookup.store(*many(10))
    start = lookup.clock.now

    def sleep_of_the_mac(count):
        if count == 3:
            lookup.clock.forward(minutes=11)

    lookup.on_pause = sleep_of_the_mac
    done = lookup.run()
    assert len(lookup.auctions.calls) == 3
    assert all(at - start <= timedelta(minutes=10) for at in lookup.started)
    assert (done.code, done.read, done.left, done.result) == (0, 3, 7, "stopped")


def test_rc34d_c26_slow_pages_count_towards_the_10_minutes(lookup):
    lookup.store(*many(10))
    start = lookup.clock.now
    record = lookup.auctions.on_request

    def slow(url):
        record(url)
        lookup.clock.forward(seconds=100)

    lookup.auctions.on_request = slow
    done = lookup.run()
    assert len(lookup.auctions.calls) == 6  # they start at 0, 105, ... 525 seconds
    assert all(at - start <= timedelta(minutes=10) for at in lookup.started)
    assert (done.read, done.left, done.result) == (6, 4, "stopped")


# ---------------------------------------------------------------- when it asks Yahoo for nothing


def asks_nothing(lookup, result, code=0):
    before = state_of(lookup.db) if result != "no-state" else None
    done = lookup.run()
    assert lookup.auctions.calls == []
    assert (done.code, done.read, done.skipped, done.result) == (code, 0, 0, result)
    assert state_of(lookup.db) == before
    return done


@pytest.mark.parametrize("problem", ["some", "all", "connection"])
def test_rc34d_c31_after_a_day_on_which_a_brand_was_not_read_it_asks_nothing(lookup, problem):
    lookup.store(listing("a1"))
    with sqlite3.connect(lookup.db) as conn:
        conn.execute("UPDATE website_state SET problem = ? WHERE id = 1", (problem,))
    conn.close()
    asks_nothing(lookup, "not_ready")


def test_rc34d_c31_before_the_first_daily_check_it_asks_nothing(lookup):
    lookup.store(listing("a1"))
    with sqlite3.connect(lookup.db) as conn:
        conn.execute("DELETE FROM website_state WHERE id = 1")
    conn.close()
    done = lookup.run()
    assert lookup.auctions.calls == []
    assert (done.code, done.result) == (0, "not_ready")


def test_rc34d_c31_while_something_else_holds_yahoo_lock_it_asks_nothing_and_does_not_wait(lookup):
    lookup.store(listing("a1"))
    with held_lock(state_dir()):
        asks_nothing(lookup, "busy")
    assert lookup.pauses == []


@pytest.mark.parametrize("when", [ny(11, 28, 18, 30), ny(11, 28, 21)], ids=["18:30", "evening"])
def test_rc34d_c31_when_the_daily_check_is_due_it_asks_nothing(lookup, when):
    lookup.store(listing("a1"))
    lookup.clock.now = when
    asks_nothing(lookup, "not_ready")


def test_rc34d_c31_while_a_retry_waits_it_asks_nothing(lookup, monkeypatch, tmp_path):
    install_test_config(monkeypatch, tmp_path, render_toml(three_brands()))
    lookup.store(listing("a1"))
    lookup.clock.now = ny(11, 28, 21)
    write_stamp(state_dir(), "2026-11-28")
    write_waiting(state_dir(), "2026-11-28", RICK)
    asks_nothing(lookup, "not_ready")


def test_rc34d_c31_after_the_days_check_is_stamped_it_reads(lookup):
    lookup.store(listing("a1"))
    lookup.clock.now = ny(11, 28, 21)
    write_stamp(state_dir(), "2026-11-28")
    assert lookup.run().read == 1


@pytest.mark.parametrize("value", ["1", "true"])
def test_rc34d_c31_a_dry_run_asks_nothing(lookup, monkeypatch, value):
    lookup.store(listing("a1"))
    monkeypatch.setenv("RAINCHECK_DRY_RUN", value)
    asks_nothing(lookup, "not_ready")


# ---------------------------------------------------------------- the database and the lock


def test_rc34d_c25_a_database_that_refuses_the_save_ends_with_failed_and_prints_the_class_only(lookup):
    lookup.store(*many(3))
    break_table(lookup.db, "website_sellers", operations=("INSERT",), message=f"secret {ONE}")
    done = lookup.run()
    assert (done.code, done.read, done.result) == (1, 0, "failed")
    assert len(lookup.auctions.calls) == 1
    assert "IntegrityError" in done.output
    assert "secret" not in done.output and "MadeUpSeller" not in done.output


def test_rc34d_c25_a_database_that_cannot_be_read_ends_with_failed_before_any_request(lookup, monkeypatch, tmp_path):
    broken = tmp_path / "broken.db"
    broken.write_bytes(b"this is not a database " * 100)
    monkeypatch.setenv("RAINCHECK_DB_PATH", str(broken))
    done = lookup.run()
    assert lookup.auctions.calls == []
    assert (done.code, done.result) == (1, "failed")


def test_rc34d_c25_a_lock_that_cannot_be_opened_ends_with_failed_before_any_request(lookup):
    lookup.store(listing("a1"))
    (state_dir() / "yahoo.lock").mkdir(parents=True)
    done = lookup.run()
    assert lookup.auctions.calls == []
    assert (done.code, done.result) == (1, "failed")


# ---------------------------------------------------------------- the effect on price updates (33)


def may_start(lookup, when):
    import db
    from watch import website

    return website.update_may_start(db.get_website_state(), when, daily_check_due=False)


def test_rc34d_c33_yahoo_lock_is_held_at_every_request_and_free_afterwards(lookup):
    lookup.store(*many(3))
    free = []
    record = lookup.auctions.on_request

    def look(url):
        record(url)
        free.append(lock_is_free(state_dir()))

    lookup.auctions.on_request = look
    lookup.run()
    assert free == [False, False, False]
    assert lock_is_free(state_dir())


@pytest.mark.parametrize("count, result", [(3, "ok"), (65, "stopped")])
def test_rc34d_c33_after_a_lookup_the_next_update_waits_30_minutes_and_no_line_appears(lookup, count, result):
    from watch import website

    lookup.store(*many(count))
    assert lookup.run().result == result
    end = lookup.clock.now
    state = state_of(lookup.db)
    assert datetime.fromisoformat(state["next_update_at"]) == end + timedelta(minutes=30)
    assert state["problem"] is None and website.page_line(state, daily_check_due=False) == ""
    assert not may_start(lookup, end + timedelta(minutes=29))
    assert may_start(lookup, end + timedelta(minutes=30))


@pytest.mark.parametrize("script", [[500], [requests.Timeout("made-up")], [404, 404, 404]],
                         ids=["500", "timeout", "three-unusable"])
def test_rc34d_c33_when_yahoos_answers_ended_it_the_next_update_waits_an_hour(lookup, script):
    lookup.store(*many(5))
    lookup.auctions.script = list(script)
    assert lookup.run().result == "yahoo_error"
    state = state_of(lookup.db)
    assert datetime.fromisoformat(state["next_update_at"]) == lookup.clock.now + timedelta(hours=1)
    assert state["problem"] is None


def test_rc34d_c33_with_no_seller_to_read_the_next_updates_time_stays(lookup):
    lookup.store(listing("a1"))
    lookup.known(ONE, ago=timedelta(days=1))
    before = state_of(lookup.db)
    done = lookup.run()
    assert (done.read, done.result, lookup.auctions.calls) == (0, "ok", [])
    assert state_of(lookup.db) == before


# ---------------------------------------------------------------- only the lookup asks for auction pages (32)


def test_rc34d_c32_a_price_update_and_a_run_by_hand_never_request_an_auctions_page(site, monkeypatch):
    asked = []

    def refuse(url, *args, **kwargs):
        asked.append(url)
        raise requests.ConnectionError("made-up")

    monkeypatch.setattr(requests, "get", refuse)
    monkeypatch.setenv("TZ", "America/New_York")
    assert site.check(DAY1) == 0
    site.clock.forward(hours=1)
    mark = len(site.yahoo.calls)
    assert site.run(["--all-brands", "--update-website"]) == 0
    assert len(site.yahoo.calls) > mark
    site.clock.forward(minutes=1)  # review pages are named by their run's start
    assert site.run(["--all-brands", "--email"]) == 0
    site.clock.forward(minutes=1)
    assert site.run(["--all-brands"]) == 0
    assert asked == []
    assert not [url for url in site.yahoo.calls if url.startswith(AUCTION)]


def test_rc34d_c39_a_warning_of_urllib3_that_names_the_address_is_not_printed(lookup):
    urllib3 = logging.getLogger("urllib3")
    before = urllib3.level
    try:
        lookup.store(listing("a1"))
        lookup.auctions.on_request = lambda url: logging.getLogger("urllib3.connection").warning("made-up: %s", url)
        ended = lookup.run()
    finally:
        urllib3.setLevel(before)
    assert ended.result == "ok" and len(lookup.auctions.calls) == 1
    assert AUCTION not in ended.output


# ---------------------------------------------------------------- the real command


def test_rc34d_c31_the_command_runs_on_its_own_and_asks_nothing_before_the_first_check(tmp_path):
    make_db()
    environment = {**os.environ, "RAINCHECK_DRY_RUN": "0", "TZ": "America/New_York"}
    # a child has no blocked sockets, so a wrong one must at least find no way out
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        environment[name] = "http://127.0.0.1:9"
    result = subprocess.run(
        [sys.executable, str(ROOT / "src" / "seller_lookup.py")],
        cwd=str(ROOT), env=environment, capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().splitlines()[-1] == "sellers read=0 skipped=0 left=0 sizes=0 sold=0 result=not_ready"
