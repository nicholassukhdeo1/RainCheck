"""RC-34c: when an update may start (docs/specs/RC-34-website.md, criteria 25 and 28).

Every "may not" is followed or preceded by a "may", so that a refusal is never just a missing feature.
"""
import logging
import os
import signal
import subprocess
from datetime import timedelta

import pytest
import requests
from urllib3.exceptions import MaxRetryError, ProtocolError

from rc34_helpers import DAY1, DAY2, break_table, repair
from rc34c_helpers import *  # noqa: F401,F403

SECOND = timedelta(seconds=1)
YESTERDAY = "2026-11-27"


def refused_until(four, allowed_at):
    """No request one second before `allowed_at`, and requests right at it."""
    four.clock.now = allowed_at - SECOND
    assert not runs(four), f"it started before {allowed_at}"
    four.clock.now = allowed_at
    assert runs(four), f"it did not start at {allowed_at}"


def checked_yesterday(four):
    """The first check, the evening before, so that today's clock can be anywhere."""
    four.clock.now = ny(11, 27, 19, 30)
    assert four.check(YESTERDAY) == 0
    write_stamp(four.state_dir, YESTERDAY)
    four.yahoo.calls.clear()


# ---------------------------------------------------------------- criterion 25


def test_rc34_c25_no_update_within_30_minutes_of_the_daily_check(four):
    assert four.check(DAY1) == 0
    refused_until(four, four.clock.now + timedelta(minutes=30))


def test_rc34_c25_no_update_within_30_minutes_of_a_finished_update_counted_from_its_end(four, monkeypatch):
    import watch.yahoo_source as source

    first_check(four)

    def slow(url):
        four.clock.forward(minutes=1)
        return four.yahoo(url)

    monkeypatch.setattr(source, "fetch_page", slow)
    assert update(four) == 0
    refused_until(four, four.clock.now + timedelta(minutes=30))


@pytest.mark.parametrize(
    "failure, wait",
    [
        (requests.HTTPError("made-up 503"), timedelta(hours=1)),
        (requests.ReadTimeout("made-up"), timedelta(hours=1)),
        ("<html>a page nobody can read</html>", timedelta(hours=1)),
        (requests.ConnectionError("offline"), timedelta(minutes=1)),
    ],
    ids=["http-error", "timeout", "unreadable-page", "connection"],
)
def test_rc34_c25_the_wait_after_a_failed_update(four, failure, wait):
    first_check(four)
    four.yahoo.pages[RICK] = failure
    update(four)
    assert requested(four) == [RICK]
    four.yahoo.pages = pages_of_four()
    refused_until(four, four.clock.now + wait)


@pytest.mark.parametrize("failure", [requests.HTTPError("made-up"), requests.ConnectionError("offline")], ids=["http", "offline"])
def test_rc34_c25_a_daily_check_with_a_failed_brand_waits_one_hour(four, failure):
    four.yahoo.pages[KAPITAL] = failure
    assert four.check(DAY1) == 3
    write_stamp(four.state_dir, DAY1, "watch-retry")
    four.yahoo.pages = pages_of_four()
    refused_until(four, four.clock.now + timedelta(hours=1))


def test_rc34_c25_the_next_allowed_time_is_stored_before_the_first_request(four, monkeypatch):
    import watch.yahoo_source as source

    first_check(four)
    stored = []

    def watching(url):
        stored.append(datetime.fromisoformat(state(four.db)["next_update_at"]))
        return four.yahoo(url)

    monkeypatch.setattr(source, "fetch_page", watching)
    update(four)
    assert stored[0] == four.clock.now + timedelta(hours=1)


@pytest.mark.parametrize(
    "ahead, allowed",
    [
        (timedelta(minutes=59), False),
        (timedelta(hours=1), False),
        (timedelta(hours=1, seconds=1), True),
        (timedelta(days=400), True),
    ],
    ids=["59m", "exactly-1h", "1h1s", "400d"],
)
def test_rc34_c25_a_next_allowed_time_more_than_an_hour_ahead_is_a_wrong_clock(four, ahead, allowed):
    first_check(four)
    set_state(four, next_update_at=(four.clock.now + ahead).isoformat())
    assert runs(four) is allowed


def test_rc34_c25_after_a_crashed_update_one_hour_passes_and_no_lock_is_left(four):
    """A real process, killed in the middle of its first request."""
    first_check(four)
    child = Child(four.tmp_path / "crash", four.config_path, pages=pages_of_four(), now=four.clock.now, gated=True)
    process = subprocess.Popen(child.command + UPDATE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        wait_for(lambda: child.lines("at-1") or process.poll() is not None, "the child's first request")
        assert child.lines("at-1"), process.stderr.read().decode()
        assert not lock_is_free(four.state_dir), "a running update must hold yahoo.lock"
        process.send_signal(signal.SIGKILL)
        process.wait(timeout=5)
    finally:
        process.kill()
        process.communicate(timeout=5)
    assert lock_is_free(four.state_dir)
    refused_until(four, four.clock.now + timedelta(hours=1))


def test_rc34_c25_an_update_that_raises_leaves_no_lock_behind(four, monkeypatch):
    import watch.yahoo_source as source

    class Boom(BaseException):
        pass

    def boom(url):
        raise Boom

    first_check(four)
    monkeypatch.setattr(source, "fetch_page", boom)
    with pytest.raises(Boom):
        update(four)
    assert lock_is_free(four.state_dir)


def test_rc34_c24_while_something_else_holds_the_lock_an_update_reads_nothing_and_does_not_wait(four):
    import threading

    first_check(four)
    before = state(four.db)
    with held_lock(four.state_dir) as release:
        done = []
        thread = threading.Thread(target=lambda: done.append(runs(four)), daemon=True)
        thread.start()
        thread.join(timeout=4)
        waited = thread.is_alive()
        release()
        thread.join(timeout=4)
    assert not waited, "the update waited for the lock"
    assert done == [False]
    assert state(four.db) == before
    assert runs(four)


# ---------------------------------------------------------------- criterion 28: from 18:30


@pytest.mark.parametrize(
    "moment, allowed",
    [
        (ny(11, 28, 18, 29, 59), True),
        (ny(11, 28, 18, 30), False),
        (ny(11, 28, 19, 0), False),
        (ny(11, 28, 21, 0), False),  # the Mac woke late, with the check still to do
        (ny(11, 28, 23, 59, 59), False),
        (ny(11, 29, 0, 0), True),  # a new day
    ],
    ids=["18:29:59", "18:30", "19:00", "late-wake", "23:59:59", "midnight"],
)
def test_rc34_c28_without_todays_stamp_no_update_starts_from_1830(four, moment, allowed):
    checked_yesterday(four)
    four.clock.now = moment
    assert runs(four) is allowed


@pytest.mark.parametrize(
    "moment, allowed",
    [(ny(7, 10, 18, 30), True), (ny(7, 10, 19, 29, 59), True), (ny(7, 10, 19, 30), False)],
    ids=["18:30", "19:29:59", "19:30"],
)
def test_rc34_c28_with_daylight_saving_time_the_wait_starts_at_1930(four, moment, allowed):
    four.clock.now = ny(7, 9, 20, 30)
    assert four.check("2026-07-09") == 0
    four.yahoo.calls.clear()
    four.clock.now = moment
    assert runs(four) is allowed


def test_rc34_c28_once_the_check_is_stamped_an_update_starts_again(four):
    checked_yesterday(four)
    four.clock.now = ny(11, 28, 21, 0)
    assert not runs(four)
    write_stamp(four.state_dir, DAY1)
    assert runs(four)


def test_rc34_c28_a_waiting_retry_holds_updates_back_until_it_is_stamped(four):
    checked_yesterday(four)
    write_stamp(four.state_dir, DAY1)
    write_waiting(four.state_dir, DAY1, KAPITAL)
    four.clock.now = ny(11, 28, 21, 0)
    assert not runs(four)
    write_stamp(four.state_dir, DAY1, "watch-retry")  # also when it gave up
    assert runs(four)


def test_rc34_c28_a_brand_that_left_the_config_does_not_hold_updates_back(four):
    checked_yesterday(four)
    write_stamp(four.state_dir, DAY1)
    write_waiting(four.state_dir, DAY1, "555555")
    four.clock.now = ny(11, 28, 21, 0)
    assert runs(four)


def test_rc34_c28_a_retry_waiting_before_1830_holds_nothing_back(four):
    checked_yesterday(four)
    write_stamp(four.state_dir, DAY1)
    write_waiting(four.state_dir, DAY1, KAPITAL)
    four.clock.now = ny(11, 28, 12, 0)
    assert runs(four)


def test_rc34_c28_a_running_update_stops_before_its_next_brand_at_1830(four, monkeypatch):
    import watch.yahoo_source as source

    checked_yesterday(four)

    def late(url):
        four.clock.now = ny(11, 28, 18, 30)  # it slept, and 18:30 has come
        return four.yahoo(url)

    four.clock.now = ny(11, 28, 18, 29)
    four.yahoo.pages[RICK] = page_of(item("r1", price=31000))
    monkeypatch.setattr(source, "fetch_page", late)
    update(four)
    assert requested(four) == [RICK]
    assert price(four, RICK, "r1") == 31000
    assert listing_rows(four.db)[(KAPITAL, "k1")]["missing"] == 0


@pytest.mark.parametrize(
    "per_brand, brands_read",
    [
        (timedelta(minutes=9, seconds=59), 3),  # 19:58 before the third, 29:57 before the fourth
        (timedelta(minutes=10, seconds=1), 2),  # 20:02 before the third
    ],
    ids=["just-under", "just-over"],
)
def test_rc34_c28_an_update_reads_no_further_brand_after_20_minutes(four, monkeypatch, per_brand, brands_read):
    import watch.yahoo_source as source

    first_check(four)

    def slow(url):
        answer = four.yahoo(url)
        four.clock.now += per_brand
        return answer

    monkeypatch.setattr(source, "fetch_page", slow)
    update(four)
    assert requested(four) == list(FOUR[:brands_read])
    assert lock_is_free(four.state_dir)


# ---------------------------------------------------------------- settled after the first tests were written


def test_rc34_a_connection_lost_after_some_brands_waits_30_minutes(four):
    first_check(four)
    four.yahoo.pages[UNDERCOVER] = requests.ConnectionError("offline")
    update(four)
    four.yahoo.pages = pages_of_four()
    refused_until(four, four.clock.now + timedelta(minutes=30))


@pytest.mark.parametrize(
    "failure",
    [
        requests.ConnectTimeout("made-up"),
        requests.ConnectionError(ProtocolError("Connection aborted.", ConnectionResetError(54, "reset by peer"))),
        requests.exceptions.SSLError(MaxRetryError(None, "/", "made-up")),
    ],
    ids=["connect-timeout", "cut-off", "tls"],
)
def test_rc34_a_connection_that_yahoo_may_have_refused_waits_one_hour(four, failure):
    first_check(four)
    four.yahoo.pages[RICK] = failure
    update(four)
    assert state(four.db)["problem"] == "all"
    four.yahoo.pages = pages_of_four()
    refused_until(four, four.clock.now + timedelta(hours=1))


def test_rc34_an_update_stopped_by_the_20_minute_limit_updated_some_and_waits_30_minutes(four, monkeypatch):
    import watch.yahoo_source as source

    first_check(four)

    def slow(url):
        four.clock.forward(minutes=21)
        return four.yahoo(url)

    monkeypatch.setattr(source, "fetch_page", slow)
    update(four)
    assert requested(four) == [RICK]
    assert state(four.db)["problem"] == "some"
    monkeypatch.setattr(source, "fetch_page", four.yahoo)
    refused_until(four, four.clock.now + timedelta(minutes=30))


@pytest.mark.parametrize("before", ["some", "all", "connection"])
def test_rc34_an_update_that_read_nothing_sets_its_own_line(four, before):
    first_check(four)
    set_state(four, problem=before)
    four.yahoo.pages[RICK] = requests.HTTPError("made-up")
    update(four)
    assert state(four.db)["problem"] == "all"


def test_rc34_a_retry_that_read_nothing_leaves_the_line(four):
    four.yahoo.pages[KAPITAL] = requests.HTTPError("made-up")
    four.check(DAY1)
    assert state(four.db)["problem"] == "some"
    four.clock.forward(hours=1)
    four.retry(DAY1)
    assert state(four.db)["problem"] == "some"


# ---------------------------------------------------------------- after the review: failed saves and a dry run


def test_rc34_a_failed_save_stops_the_update_and_waits_one_hour(four, monkeypatch):
    import db

    first_check(four)
    real, saves = db.save_website_brand, []

    def second_fails(plan):
        saves.append(plan)
        if len(saves) == 2:
            raise OSError("made-up full disk")
        return real(plan)

    monkeypatch.setattr(db, "save_website_brand", second_fails)
    assert update(four) != 0
    assert requested(four) == [RICK, KAPITAL]
    assert state(four.db)["problem"] == "some"
    monkeypatch.setattr(db, "save_website_brand", real)
    refused_until(four, four.clock.now + timedelta(hours=1))


def test_rc34_a_brand_whose_save_fails_halfway_changes_nothing(four):
    first_check(four)
    before = listing_rows(four.db)
    four.yahoo.pages[RICK] = page_of(item("r1", price=31000), item("r9"))
    break_table(four.db, "website_first_added")  # written after the listings, in the same transaction
    update(four)
    repair(four.db)
    assert requested(four) == [RICK]
    assert listing_rows(four.db) == before


def test_rc34_an_update_refuses_a_dry_run_and_asks_yahoo_for_nothing(four, monkeypatch):
    first_check(four)
    monkeypatch.setenv("RAINCHECK_DRY_RUN", "true")
    with pytest.raises(SystemExit) as refused:
        update(four)
    assert refused.value.code == 2
    assert requested(four) == []
