"""RC-34d2 criteria 28 to 31 and 39: the runner starts the lookup after the daily check.

The runner tests use the real runner with a fake executor, one of them with a real child process that hangs.
The end-to-end tests run the real watch_run.main and seller_lookup.main in this process.
"""
import contextlib
import io
import json
import logging
import os
import signal
import sqlite3
import sys
import time

import pytest
import requests

from rc24b_config import install_test_config, render_toml
from rc25_helpers import (  # noqa: F401
    FakeExecutor, FakeNotifier, attempt, call_main, dec20, lr, no_preflight_problem, read_log, settings, stamp_files,
    timed_out_result, unstartable_result, watch_cfg,
)
from rc34_helpers import break_table, item, page_of, query, repair
from rc34b_helpers import AUCTION, serving
from rc34c_helpers import lock_is_free, ny
from rc34d2_helpers import NAME, Auctions, Clock, seller_id, sellers_stored
from test_rc26_one_email import KAPITAL, RICK, UNDERCOVER
from test_rc31_runner import InProcessWatch, Scripted, cfg, dec22, dec23, world  # noqa: F401  (fixtures)

DAY20 = "2026-12-20"
WATCH_STAMP = f"{DAY20}.watch.json"


@pytest.fixture(autouse=True)
def real_run(monkeypatch):
    """The lookup is not started in a dry run, which the tests otherwise are."""
    monkeypatch.delenv("RAINCHECK_DRY_RUN", raising=False)
    monkeypatch.setenv("TZ", "America/New_York")


@pytest.fixture
def watch_only(monkeypatch, watch_cfg):
    monkeypatch.setenv("RAINCHECK_LOCAL_JOBS", "watch")


class Recording(FakeExecutor):
    """Also records, at the lookup's start, the stamps, the notices sent, and whether yahoo.lock is free."""

    def __init__(self, lr, settings, notifier, script=None):
        super().__init__(lr, script)
        self.settings, self.notifier, self.at_start = settings, notifier, []

    def __call__(self, job):
        if job.name == "sellers":
            self.at_start.append((
                stamp_files(self.settings), [n.outcome for n in self.notifier.notices],
                lock_is_free(self.settings.state_dir),
            ))
        return super().__call__(job)


def lookups(execute):
    jobs = execute.jobs if isinstance(execute, Scripted) else execute.calls
    return [job for job in jobs if job.name == "sellers"]


# ---------------------------------------------------------------- when it starts


def test_rc34d_c29_the_lookup_starts_after_the_watch_stamp_with_yahoo_lock_free(lr, settings, watch_only):
    notifier = FakeNotifier()
    execute = Recording(lr, settings, notifier)
    assert attempt(lr, settings, dec20(19), execute, notifier) == 0
    assert execute.names == ["watch", "sellers"]
    assert execute.at_start == [([WATCH_STAMP], [], True)]
    job = execute.calls[1]
    assert [str(part) for part in job.argv] == [sys.executable, str(settings.repo_root / "src" / "seller_lookup.py")]
    assert job.cwd == settings.repo_root
    assert job.timeout_seconds == 900 == lr.SELLER_LOOKUP_TIMEOUT_SECONDS


def test_rc34d_c29_it_starts_after_every_other_job(lr, settings, watch_cfg, monkeypatch):
    monkeypatch.setenv("RAINCHECK_LOCAL_JOBS", "ebay,deals,watch")
    execute = FakeExecutor(lr)
    attempt(lr, settings, dec20(19), execute)
    assert execute.names == ["ebay", "deals", "watch", "sellers"]


@pytest.mark.parametrize("code, outcome", [(3, "finished_with_errors"), (4, "sent_then_failed")])
def test_rc34d_c29_it_starts_after_exit_codes_3_and_4_and_after_their_notice(lr, settings, watch_only, code, outcome):
    notifier = FakeNotifier()
    execute = Recording(lr, settings, notifier, {"watch": [code]})
    attempt(lr, settings, dec20(19), execute, notifier)
    assert execute.names == ["watch", "sellers"]
    assert execute.at_start == [([WATCH_STAMP], [outcome], True)]


def test_rc34d_c29_it_does_not_start_when_the_stamp_cannot_be_written(lr, settings, watch_only, monkeypatch):
    real = os.replace

    def full_disk(source, target, *args, **kwargs):
        if str(target).endswith(".watch.json"):
            raise OSError("made-up full disk")
        return real(source, target, *args, **kwargs)

    execute = FakeExecutor(lr)
    attempt(lr, settings, dec20(19), execute)  # a normal day first, so the lookup is known to exist
    assert execute.names == ["watch", "sellers"]
    execute.clear()
    monkeypatch.setattr(os, "replace", full_disk)
    attempt(lr, settings, dec20(19).replace(day=21), execute)
    assert execute.names == ["watch"]


@pytest.mark.parametrize("failure", [1, "timeout", "unstartable"])
def test_rc34d_c30_a_failed_email_starts_no_lookup_until_the_later_start_that_sends_it(
    lr, settings, watch_only, failure
):
    result = {"timeout": timed_out_result(lr), "unstartable": unstartable_result(lr)}.get(failure, failure)
    execute = FakeExecutor(lr, {"watch": [result, 0]})
    attempt(lr, settings, dec20(19), execute)
    assert execute.names == ["watch"]
    execute.clear()
    attempt(lr, settings, dec20(20), execute)
    assert execute.names == ["watch", "sellers"]


def test_rc34d_c30_it_waits_for_a_retry_and_starts_after_the_one_that_reads_the_last_brand(lr, settings, cfg):
    execute = Scripted(lr, settings, retries=[(1, [RICK]), (0, [])])
    attempt(lr, settings, dec22(19), execute)
    attempt(lr, settings, dec22(20), execute)
    assert execute.names == ["watch", "watch-retry"]
    attempt(lr, settings, dec22(21), execute)
    assert execute.names == ["watch", "watch-retry", "watch-retry", "sellers"]


@pytest.mark.parametrize("value", ["1", "true"])
def test_rc34d_c30_a_dry_run_starts_no_lookup(lr, settings, watch_only, monkeypatch, value):
    execute = FakeExecutor(lr)
    attempt(lr, settings, dec20(19), execute)
    assert execute.names == ["watch", "sellers"]
    execute.clear()
    monkeypatch.setenv("RAINCHECK_DRY_RUN", value)
    attempt(lr, settings, dec20(19).replace(day=21), execute)
    assert execute.names == ["watch"]


def test_rc34d_c30_it_does_not_start_after_a_stop(lr, settings, watch_only):
    stop = lr.StopRequest()
    execute = FakeExecutor(lr)

    def stopped_while_the_watch_job_ran(job):
        stop.handler(signal.SIGTERM, None)
        return execute(job)

    lr.run_attempt(
        now=dec20(19), settings=settings, execute=stopped_while_the_watch_job_ran, notify=FakeNotifier(),
        preflight=no_preflight_problem, stop=stop,
    )
    assert stamp_files(settings) == [WATCH_STAMP]
    assert execute.names == ["watch"]
    # the same day without a stop does start it
    execute.clear()
    attempt(lr, settings, dec20(19).replace(day=21), execute)
    assert execute.names == ["watch", "sellers"]


def test_rc34d_c30_an_attempt_that_did_not_run_the_watch_job_starts_no_lookup(lr, settings, watch_cfg, monkeypatch):
    monkeypatch.setenv("RAINCHECK_LOCAL_JOBS", "ebay,watch")
    execute = FakeExecutor(lr, {"ebay": [1, 0]})
    attempt(lr, settings, dec20(19), execute)
    assert execute.names == ["ebay", "watch", "sellers"]
    execute.clear()
    attempt(lr, settings, dec20(20), execute)  # only the eBay job is left
    assert execute.names == ["ebay"]
    execute.clear()
    attempt(lr, settings, dec20(21), execute)  # nothing is left
    assert execute.names == []


# ---------------------------------------------------------------- its result changes nothing (28)


RESULTS = ["works", "fails", "raises", "times-out", "cannot-start"]


def lookup_result(lr, which):
    return {
        "works": 0, "fails": 1, "raises": RuntimeError("made-up"), "times-out": timed_out_result(lr),
        "cannot-start": unstartable_result(lr),
    }[which]


@pytest.mark.parametrize("watch_code, notices", [(0, []), (3, ["finished_with_errors"])])
@pytest.mark.parametrize("which", RESULTS)
def test_rc34d_c28_the_lookups_result_changes_no_return_value_stamp_or_notice(
    lr, settings, watch_only, which, watch_code, notices
):
    notifier = FakeNotifier()
    execute = FakeExecutor(lr, {"watch": [watch_code], "sellers": [lookup_result(lr, which)]})
    assert attempt(lr, settings, dec20(19), execute, notifier) == 0
    assert execute.names == ["watch", "sellers"]
    assert [notice.outcome for notice in notifier.notices] == notices
    assert stamp_files(settings) == [WATCH_STAMP]
    stamp = json.loads((settings.state_dir / "stamps" / WATCH_STAMP).read_text(encoding="utf-8"))
    assert stamp["exit_code"] == watch_code
    execute.clear()
    assert attempt(lr, settings, dec20(20), execute, notifier) == 0
    assert execute.names == [], "it is never tried again that day"


def emailed_marks():
    import db

    return query(db.get_db_path(), "SELECT * FROM watch_emailed_listings ORDER BY 1, 2")


@pytest.mark.parametrize("which", RESULTS)
def test_rc34d_c28_the_email_and_its_marks_are_the_same_whatever_the_lookup_does(world, lr, settings, which):
    ran = []

    def execute(job):
        if not str(job.argv[1]).endswith("seller_lookup.py"):
            return world.execute(job)
        ran.append(job)
        answer = lookup_result(lr, which)
        if isinstance(answer, Exception):
            raise answer
        return lr.JobResult(answer, False, "") if isinstance(answer, int) else answer

    code = call_main(
        lr, ["run"], settings=settings, clock=lambda: dec22(19), execute=execute, preflight=lr.database_preflight,
    )
    assert code == 0 and len(ran) == 1
    (only,) = world.sender.calls
    assert only.subject.startswith("RainCheck:")
    assert len(emailed_marks()) == 8  # every listing of the three made-up pages
    assert stamp_files(settings) == ["2026-12-22.watch.json"]


def fake_repo(settings, lookup_code):
    source = settings.repo_root / "src"
    source.mkdir()
    (source / "watch_run.py").write_text("print('made-up watch job')\n", encoding="utf-8")
    if lookup_code is not None:
        (source / "seller_lookup.py").write_text(lookup_code, encoding="utf-8")


def test_rc34d_c28_a_lookup_that_hangs_is_stopped_at_its_own_limit_and_changes_nothing(
    lr, settings, watch_only, monkeypatch
):
    started, ended = settings.repo_root / "started", settings.repo_root / "ended"
    fake_repo(settings, f"""
import pathlib, time
pathlib.Path({str(started)!r}).write_text("x")
time.sleep(30)
pathlib.Path({str(ended)!r}).write_text("x")
""")
    monkeypatch.setattr(lr, "SELLER_LOOKUP_TIMEOUT_SECONDS", 1)
    notifier = FakeNotifier()
    before = time.monotonic()
    code = call_main(
        lr, ["run"], settings=settings, clock=lambda: dec20(19), notify=notifier, preflight=no_preflight_problem,
    )
    assert time.monotonic() - before < 20
    assert code == 0 and notifier.notices == []
    assert started.exists() and not ended.exists()
    assert stamp_files(settings) == [WATCH_STAMP]
    assert "end sellers exit=timeout" in read_log(settings)


def test_rc34d_c28_a_missing_lookup_command_changes_nothing(lr, settings, watch_only):
    fake_repo(settings, None)
    notifier = FakeNotifier()
    code = call_main(
        lr, ["run"], settings=settings, clock=lambda: dec20(19), notify=notifier, preflight=no_preflight_problem,
    )
    assert code == 0 and notifier.notices == []
    assert stamp_files(settings) == [WATCH_STAMP]
    assert "start sellers" in read_log(settings)


# ---------------------------------------------------------------- end to end


SELLERS = {RICK: seller_id(1), KAPITAL: seller_id(2), UNDERCOVER: seller_id(3)}


class WithLookup(InProcessWatch):
    """The watch job and the seller lookup, both real, in this process."""

    def __init__(self, lr):
        super().__init__(lr)
        self.lookup_output = []

    def __call__(self, job):
        if not str(job.argv[1]).endswith("seller_lookup.py"):
            return super().__call__(job)
        import seller_lookup

        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            try:
                code = seller_lookup.main()
            except SystemExit as error:
                code = error.code
        self.lookup_output.append(output.getvalue())
        return self.lr.JobResult(exit_code=code or 0, timed_out=False, output_tail=output.getvalue()[-2000:])


class Days:
    def __init__(self, world, settings, monkeypatch):
        import db
        import seller_lookup
        import watch_run

        self.world, self.db = world, db.get_db_path()
        self.clock = Clock(ny(12, 22, 19))
        monkeypatch.setenv("RAINCHECK_STATE_DIR", str(settings.state_dir))
        monkeypatch.setattr(watch_run, "_utc_now", self.clock)
        monkeypatch.setattr(seller_lookup, "_utc_now", self.clock)
        monkeypatch.setattr(seller_lookup.time, "sleep", lambda seconds: self.clock.forward(seconds=seconds))
        monkeypatch.setattr("sys.argv", ["seller_lookup.py"])
        self.auctions = Auctions(self.db)
        self.auctions.names = {found: NAME for found in SELLERS.values()}
        monkeypatch.setattr(requests, "get", self.auctions)
        self.pages = {
            brand: page_of(*(
                # a title that gives its size, so no page is opened for a size (RC-34e2)
                item(f"{letter}{number}", seller=SELLERS[brand], title=f"title {letter}{number} サイズ2")
                for number in (1, 2)
            ))
            for letter, brand in (("r", RICK), ("k", KAPITAL), ("u", UNDERCOVER))
        }
        world.yahoo.pages = dict(self.pages)
        world.execute = WithLookup(world.lr)

    def start(self, day, hour):
        self.clock.now = ny(12, day, hour)
        return self.world.start(dec22(hour).replace(day=day))


@pytest.fixture
def days(world, settings, monkeypatch):
    return Days(world, settings, monkeypatch)


def test_rc34d_c31_after_a_day_on_which_a_brand_was_given_up_no_auction_page_is_asked_for(days):
    days.world.lose(RICK)
    for hour in (19, 20, 21, 22, 23):
        days.start(22, hour)
    assert days.world.execute.jobs and days.auctions.calls == []
    assert sellers_stored(days.db) == {}
    # the next day everything works again
    days.world.yahoo.pages[RICK] = days.pages[RICK]
    days.start(23, 19)
    assert len(days.auctions.calls) == 3


def everything(path):
    conn = sqlite3.connect(path)
    try:
        names = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        return {name: repr(conn.execute(f'SELECT * FROM "{name}"').fetchall()) for name in names}
    finally:
        conn.close()


def test_rc34d_c39_the_seller_id_and_username_are_only_in_the_two_website_tables_and_the_page(
    days, settings, monkeypatch, capfd, caplog
):
    import watch.review_page as review_page

    caplog.set_level(logging.DEBUG)
    world, secret = days.world, seller_id(1)
    # a title that a keyword removes, so that a review page is written for this seller's listing
    world.yahoo.pages[RICK] = page_of(item("r1", seller=secret), item("r5", seller=secret, title="title r5 風"))
    # day 22: a brand fails, and the retry reads it; the lookup follows the retry
    world.lose(KAPITAL)
    days.start(22, 19)
    assert days.auctions.calls == []
    world.yahoo.pages[KAPITAL] = days.pages[KAPITAL]
    days.start(22, 20)
    assert len(days.auctions.calls) == 3

    # day 30, when the sellers are due again: the connection fails with an error that names the seller
    days.auctions.script = [requests.ConnectionError(f"{secret} {NAME}")]
    far = "2027-01-30T22:00:00+09:00"
    world.yahoo.pages = {
        brand: page_of(item(f"{letter}1", seller=SELLERS[brand], end=far))
        for letter, brand in (("r", RICK), ("k", KAPITAL), ("u", UNDERCOVER))
    }
    days.start(30, 19)
    assert len(days.auctions.calls) == 4
    # day 31: the database refuses the save with an error that names them
    break_table(days.db, "website_sellers", operations=("INSERT", "UPDATE"), message=f"{secret} {NAME}")
    days.start(31, 19)
    assert len(days.auctions.calls) == 5
    repair(days.db)

    import db

    assert sellers_stored(db.get_db_path())[secret]["name"] == NAME, "the test stored no seller"
    with serving(monkeypatch, days.db, days.clock) as server:
        for path in ("/", "/listings"):
            text = server.get(path).text
            assert NAME in text and secret in text
        served_log = "".join(server.logged)

    pages = [page.read_text(encoding="utf-8") for page in review_page.REVIEW_DIR.glob("*.html")]
    assert pages, "the test wrote no review page"
    captured = capfd.readouterr()
    places = {
        "stdout": captured.out,
        "stderr": captured.err,
        "job output": "".join(world.execute.outputs),
        "lookup output": "".join(world.execute.lookup_output),
        "log records": "".join(record.getMessage() + str(record.exc_info or "") for record in caplog.records),
        "website log": served_log,
        "emails and notices": "".join(sent.subject + sent.html + sent.text for sent in world.sender.calls),
        "review pages": "".join(pages),
        "other tables": "".join(
            text for name, text in everything(days.db).items()
            if name not in ("website_listings", "website_sellers")
        ),
        "state and log files": "".join(
            file.read_text(encoding="utf-8", errors="replace")
            for folder in (settings.state_dir, settings.log_dir) if folder.exists()
            for file in folder.rglob("*") if file.is_file()
        ),
    }
    assert "result=yahoo_error" in places["lookup output"] and "result=failed" in places["lookup output"]
    for forbidden in (secret, NAME, AUCTION + "r1"):
        where = [name for name, text in places.items() if forbidden in text]
        if forbidden.startswith(AUCTION):
            where = [name for name in where if name in ("lookup output",)]  # the email links its listings
        assert where == [], forbidden
