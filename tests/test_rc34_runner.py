"""RC-34a criteria 7 and 9, and 31: the runner passes the website day to the daily job and to retries.

The end-to-end tests start the real runner against a temporary database, and the job calls the real
watch_run.main with the runner's own arguments, as in the RC-31 tests.
"""
import datetime as dt
import logging
import sqlite3

import pytest
import requests

from rc24c1_helpers import NOW
from rc25_helpers import FakeExecutor, FakeNotifier, attempt, lr, settings, stamps_dir  # noqa: F401
from rc34_helpers import (
    DEFAULT_IDS, SELLER_ID, TABLES, WEBSITE_ERROR, Yahoo, break_table, default_pages, first_added, item,
    listing_rows, page_of, raise_in_gate, snapshot, state,
)
from test_rc26_one_email import KAPITAL, RICK
from test_rc31_runner import Scripted, cfg, dec22, dec23, world  # noqa: F401  (cfg and world are fixtures)

DAY22, DAY23, DAY24 = "2026-12-22", "2026-12-23", "2026-12-24"


def website_day(job):
    argv = [str(part) for part in job.argv]
    assert argv.count("--website-day") <= 1, argv
    return argv[argv.index("--website-day") + 1] if "--website-day" in argv else None


# ---------------------------------------------------------------- criterion 7: what the runner starts


def test_rc34_c7_the_daily_job_and_the_retry_get_the_day_the_stamps_use(lr, settings, cfg):
    execute = Scripted(lr, settings, retries=[(0, [])])
    attempt(lr, settings, dec22(19), execute)
    attempt(lr, settings, dec22(20), execute)
    assert execute.names == ["watch", "watch-retry"]
    assert [website_day(job) for job in execute.jobs] == [DAY22, DAY22]


def test_rc34_c7_the_next_evening_gets_the_next_day(lr, settings, cfg):
    execute = Scripted(lr, settings, first=(0, []))
    attempt(lr, settings, dec22(19), execute)
    attempt(lr, settings, dec23(19), execute)
    assert [website_day(job) for job in execute.jobs] == [DAY22, DAY23]


def test_rc34_c7_a_late_first_run_without_a_retry_still_gets_the_day(lr, settings, cfg):
    execute = Scripted(lr, settings, first=(0, []))
    attempt(lr, settings, dec22(23, 30), execute)
    assert website_day(execute.jobs[0]) == DAY22


def test_rc34_c7_a_watch_job_that_starts_after_midnight_keeps_the_day_of_its_start(lr, settings, cfg, monkeypatch):
    monkeypatch.setenv("RAINCHECK_LOCAL_JOBS", "ebay,watch")
    elapsed = [0.0]
    monkeypatch.setattr(lr, "_elapsed_seconds", lambda: elapsed[0])
    executor = FakeExecutor(lr)

    def slow_ebay(job):
        if job.name == "ebay":
            elapsed[0] += 3600  # the eBay job ends after midnight
        return executor(job)

    attempt(lr, settings, dec22(23, 30), slow_ebay)
    assert executor.names == ["ebay", "watch"]
    assert website_day(executor.calls[1]) == DAY22
    assert website_day(executor.calls[0]) is None


def test_rc34_c7_no_other_job_gets_the_flag(lr, settings, cfg, monkeypatch):
    monkeypatch.setenv("RAINCHECK_LOCAL_JOBS", "ebay,deals,watch")
    executor = FakeExecutor(lr)
    attempt(lr, settings, dec22(19), executor)
    assert {job.name: website_day(job) for job in executor.calls} == {"ebay": None, "deals": None, "watch": DAY22}


# ---------------------------------------------------------------- end to end


def use_pages(world, monkeypatch):
    """Pages with far end times and ratings, and a clock that can be moved."""
    import watch_run

    clock = [NOW.replace(month=12, day=22, hour=12)]
    monkeypatch.setattr(watch_run, "_utc_now", lambda: clock[0])
    for brand, html in default_pages().items():
        world.yahoo.pages[brand] = html
    return clock


def test_rc34_c7_three_days_with_a_brand_that_fails_and_is_retried(world, monkeypatch):
    import db

    path = db.get_db_path()
    clock = use_pages(world, monkeypatch)
    world.lose(RICK)
    world.start(dec22(19))
    assert set(listing_rows(path)) == {key for key in DEFAULT_IDS if key[0] != RICK}
    world.yahoo.pages[RICK] = default_pages()[RICK]
    clock[0] += dt.timedelta(hours=1)
    assert world.start(dec22(20)) == 0
    assert set(listing_rows(path)) == DEFAULT_IDS
    assert set(first_added(path).values()) == {DAY22}

    clock[0] += dt.timedelta(hours=23)
    world.yahoo.pages[RICK] = page_of(item("r1", price=25000), item("r9"))
    assert world.start(dec23(19)) == 0
    assert listing_rows(path)[(RICK, "r2")]["missing"] == 1
    assert first_added(path)["r9"] == DAY23 and first_added(path)["r1"] == DAY22
    assert (state(path)["first_check_day"], state(path)["check_day"]) == (DAY22, DAY23)

    clock[0] += dt.timedelta(days=1)
    for brand in list(world.yahoo.pages):
        world.yahoo.pages[brand] = requests.ConnectionError("offline")
    before = listing_rows(path)
    assert world.start(dt.datetime(2026, 12, 24, 19, tzinfo=dec22(19).tzinfo)) == 1
    assert listing_rows(path) == before and state(path)["check_day"] == DAY23


def test_rc34_c9_after_a_sent_email_the_next_hourly_start_sends_nothing(world, monkeypatch):
    import db

    path = db.get_db_path()
    use_pages(world, monkeypatch)
    break_table(path, "website_listings")
    world.start(dec22(19))
    assert len(world.listing_emails) == 1
    (notice,) = world.problem_emails
    assert notice.subject == f"RainCheck problem: watch finished_with_errors for {DAY22}"
    assert WEBSITE_ERROR in notice.text
    assert "secret detail" not in notice.text
    assert (stamps_dir(world.settings) / f"{DAY22}.watch.json").is_file()
    sent, fetched = len(world.sender.calls), len(world.yahoo.calls)
    assert world.start(dec22(20)) == 0
    assert (len(world.sender.calls), len(world.yahoo.calls)) == (sent, fetched)


# ---------------------------------------------------------------- criterion 31


def everything_outside_the_listings(path):
    conn = sqlite3.connect(path)
    try:
        names = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        return {
            name: repr(conn.execute(f'SELECT * FROM "{name}"').fetchall())
            for name in names if name != "website_listings"
        }
    finally:
        conn.close()


def test_rc34_c31_a_seller_id_is_only_in_website_listings_after_runs_that_include_failures(
    world, settings, monkeypatch, capsys, caplog
):
    import db

    caplog.set_level(logging.DEBUG)
    path = db.get_db_path()
    clock = use_pages(world, monkeypatch)
    # a title that a keyword removes, so that a review page is written for this seller's listing
    world.yahoo.pages[RICK] = page_of(item("r1"), item("r2"), item("r5", title="title r5 風"))
    raise_in_gate(monkeypatch, "r2", message=SELLER_ID)
    world.lose(KAPITAL)
    world.start(dec22(19))
    world.yahoo.pages[KAPITAL] = default_pages()[KAPITAL]
    clock[0] += dt.timedelta(hours=1)
    break_table(path, "website_listings", message=SELLER_ID)  # the error's own text names the seller
    world.start(dec22(20))
    clock[0] += dt.timedelta(hours=23)
    world.sender.result = False
    world.start(dec23(19))

    assert any(row["seller_id"] == SELLER_ID for row in listing_rows(path).values()), "the test stored no seller"
    import watch.review_page as review_page

    pages = [page.read_text(encoding="utf-8") for page in review_page.REVIEW_DIR.glob("*.html")]
    assert pages, "the test wrote no review page"
    captured = capsys.readouterr()
    places = {
        "stdout": captured.out,
        "stderr": captured.err,
        "job output": "".join(world.execute.outputs),
        "log records": "".join(record.getMessage() + str(record.exc_info or "") for record in caplog.records),
        "emails": "".join(sent.subject + sent.html + sent.text for sent in world.sender.calls),
        "review pages": "".join(pages),
        "other tables": repr(everything_outside_the_listings(path)),
        "state and log files": "".join(
            file.read_text(encoding="utf-8", errors="replace")
            for folder in (settings.state_dir, settings.log_dir) if folder.exists()
            for file in folder.rglob("*") if file.is_file()
        ),
    }
    assert WEBSITE_ERROR in places["job output"]
    assert [name for name, text in places.items() if SELLER_ID in text] == []
