"""RC-24c1 criteria 16-30: `src/watch_run.py` with --email, --preview and --send-preview.

Everything outside the process is replaced: Yahoo's page (watch.yahoo_source.fetch_page), send_email,
prepare_listing_image, and the clock.  The database is a fresh temporary version 7 file; the review page
folder and the failure marker live under tmp_path (tests/conftest.py).  Nothing touches the network.

"The page" is the synthetic page of tests/rc24c1_helpers.py: six survivors, two women's listings, 92 listings
without bids (100 records, one request).
"""
import contextlib
import io
import itertools
import json
import logging
import os
import re
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from rc24b_config import install_test_config
from rc24c1_helpers import (
    ARGV, AUCTION, BRAND, EMAIL_ARGV, END_TIME, NOW, RUN_DATES, SURVIVOR_IDS, SURVIVORS, WOMENS,
    PhotoFactory, Sender, db_rows, emailed, html_facts, page_html, patch_photos, patch_sender, run_count,
)

ROOT = Path(__file__).resolve().parent.parent
FIRST_FAILURE = {"started_at": "2026-11-28T13:00:00+00:00", "yahoo_brand_id": "103538", "run_id": 1, "error": "PermissionError"}
SUBJECT_SIX = re.compile(r"^RainCheck: 6 listings with bids - Rick Owens - (\d{4}-\d{2}-\d{2})$")


def email_line(new=6, already=0, no_photo=0, result="sent"):
    return f"email brand=103538 new={new} already_emailed={already} no_photo={no_photo} result={result}"


def cli():
    import watch_run

    return watch_run


def db_file():
    import db

    return Path(db.get_db_path())


def review_files():
    import watch.review_page as review_page

    folder = Path(review_page.REVIEW_DIR)
    return sorted(folder.glob("*")) if folder.exists() else []


def marker_path():
    import watch.review_latch as latch

    return Path(latch.MARKER_PATH)


def put_marker(*failures):
    text = json.dumps({"format": 1, "failures": list(failures)}, indent=2, ensure_ascii=True) + "\n"
    marker_path().write_text(text, encoding="utf-8")
    return marker_path().read_bytes()


def stdout_lines(capsys):
    return capsys.readouterr().out.splitlines()


class Fetch:
    """Replaces watch.yahoo_source.fetch_page; `page` can be swapped between runs."""

    def __init__(self, page):
        self.page = page
        self.calls = []

    def __call__(self, url):
        self.calls.append(url)
        if isinstance(self.page, BaseException):
            raise self.page
        return self.page


@pytest.fixture(autouse=True)
def _config_and_clock(monkeypatch, tmp_path):
    install_test_config(monkeypatch, tmp_path)
    # one second later on every reading: review pages are named after the start time and never
    # overwritten, so two runs at the same frozen instant would fail in a way real runs cannot
    ticks = itertools.count()
    monkeypatch.setattr(cli(), "_utc_now", lambda: NOW + timedelta(seconds=next(ticks)))


@pytest.fixture
def fetch(monkeypatch):
    import watch.yahoo_source as source

    fake = Fetch(page_html())
    monkeypatch.setattr(source, "fetch_page", fake)
    return fake


@pytest.fixture
def fresh_db():
    import db

    with contextlib.redirect_stdout(io.StringIO()):
        db.init_db()
    return db_file()


@pytest.fixture
def live(monkeypatch):
    """Dry run off, so --email really goes through the (faked) send_email and records."""
    monkeypatch.delenv("RAINCHECK_DRY_RUN", raising=False)


@pytest.fixture
def sender(monkeypatch):
    return patch_sender(monkeypatch, Sender())


@pytest.fixture
def photos(monkeypatch):
    return patch_photos(monkeypatch, PhotoFactory())


@pytest.fixture
def env(fetch, fresh_db, live, sender, photos):
    """A ready live setup: page, fresh database, dry run off, fake sender, fake photos."""
    return type("Env", (), {"fetch": fetch, "db": fresh_db, "sender": sender, "photos": photos})


def explode_not_womens_on(monkeypatch, auction_id):
    from watch.gates import NotWomensGate

    original = NotWomensGate.check

    def check(self, listing):
        if listing.auction_id == auction_id:
            raise KeyError("boom")
        return original(self, listing)

    monkeypatch.setattr(NotWomensGate, "check", check)


class FailingCommitConnection:
    """Wraps a real connection; once `state['armed']`, COMMIT fails like a full disk would."""

    def __init__(self, conn, state):
        self._conn = conn
        self._state = state

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def _check(self):
        if self._state["armed"]:
            raise sqlite3.OperationalError("disk I/O error")

    def commit(self):
        self._check()
        return self._conn.commit()

    def execute(self, sql, *args):
        if sql.lstrip().upper().startswith(("COMMIT", "END")):
            self._check()
        return self._conn.execute(sql, *args)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            self._check()
        return False


# ---------------------------------------------------------------- criterion 16


def test_rc24c1_c16_email_sends_once_marks_six_rows_with_this_runs_id_and_exits_0(env, capsys):
    assert cli().main(EMAIL_ARGV) == 0
    lines = stdout_lines(capsys)
    assert len(env.sender.calls) == 1
    assert emailed(env.db) == sorted((auction_id, 1) for auction_id in SURVIVOR_IDS)
    assert lines[-1] == email_line()
    assert lines[-2].startswith("funnel brand=103538 ") and lines[-2].endswith(" survivors=6 page_cap_reached=no run=1")


def test_rc24c1_c16_the_email_has_the_subject_the_six_rows_in_page_order_and_six_photos(env):
    assert cli().main(EMAIL_ARGV) == 0
    (sent,) = env.sender.calls
    match = SUBJECT_SIX.match(sent.subject)
    assert match and match.group(1) in RUN_DATES
    positions = [sent.text.index(AUCTION + auction_id) for auction_id in SURVIVOR_IDS]
    assert positions == sorted(positions)
    assert len(sent.inline_images) == 6
    for women in WOMENS:
        assert women[0] not in sent.text and women[0] not in sent.html


@pytest.fixture
def new_york(monkeypatch):
    """The process runs in New York time, like Nick's Mac."""
    with monkeypatch.context() as patch:
        patch.setenv("TZ", "America/New_York")
        time.tzset()
        yield
    time.tzset()


def test_rc24c1_c16_the_subject_has_the_macs_local_date_not_the_utc_date(env, new_york, monkeypatch):
    # the daily run opens at 19:00 in New York in winter, which is already the next day in UTC
    monkeypatch.setattr(cli(), "_utc_now", lambda: datetime(2026, 12, 22, 0, 5, tzinfo=timezone.utc))
    assert cli().main(EMAIL_ARGV) == 0
    assert env.sender.calls[0].subject == "RainCheck: 6 listings with bids - Rick Owens - 2026-12-21"


def test_rc24c1_c16_a_photo_is_prepared_for_each_listing_from_its_url_and_image_url(env):
    assert cli().main(EMAIL_ARGV) == 0
    assert env.photos.calls == [(AUCTION + i, f"https://img.example.test/{i}.jpg") for i in SURVIVOR_IDS]


def test_rc24c1_c16_the_run_is_stored_before_the_email_and_prints_the_survivor_lines(env, capsys):
    assert cli().main(EMAIL_ARGV) == 0
    lines = stdout_lines(capsys)
    assert run_count(env.db) == 1
    assert lines[0] == f"bids=16 | ¥30,500 | Rick Owens test t1255454907 | {AUCTION}t1255454907"
    assert len([line for line in lines if line.startswith("bids=")]) == 6


# ---------------------------------------------------------------- criterion 17


def test_rc24c1_c17_a_second_run_on_the_same_page_sends_the_nothing_new_email(env, capsys):
    assert cli().main(EMAIL_ARGV) == 0
    capsys.readouterr()
    env.photos.calls.clear()

    assert cli().main(EMAIL_ARGV) == 0

    lines = stdout_lines(capsys)
    assert len(env.sender.calls) == 2
    sent = env.sender.calls[1]
    assert sent.subject.startswith("RainCheck: nothing new with bids - Rick Owens - ")
    for auction_id in SURVIVOR_IDS:
        assert auction_id not in sent.text and auction_id not in sent.html
    assert sent.inline_images == ()
    assert "Passed: 6, of which 6 were emailed before." in sent.text.splitlines()
    assert lines[-1] == email_line(new=0, already=6, result="nothing_new")
    assert env.photos.calls == []  # no photo is fetched for a listing that is not emailed
    assert len(emailed(env.db)) == 6  # nothing new was marked, nothing was removed


def test_rc24c1_c17_a_run_with_one_added_survivor_emails_only_that_one(env, capsys):
    assert cli().main(EMAIL_ARGV) == 0
    capsys.readouterr()
    env.photos.calls.clear()
    env.fetch.page = page_html(survivors=SURVIVORS + (("n1300000001", 1, 5000),), total=100)

    assert cli().main(EMAIL_ARGV) == 0

    lines = stdout_lines(capsys)
    sent = env.sender.calls[-1]
    assert sent.subject.startswith("RainCheck: 1 listing with bids - Rick Owens - ")
    assert AUCTION + "n1300000001" in sent.text
    for auction_id in SURVIVOR_IDS:
        assert auction_id not in sent.text and auction_id not in sent.html
    assert "Passed: 7, of which 6 were emailed before." in sent.text.splitlines()
    assert lines[-1] == email_line(new=1, already=6)
    assert [call[0] for call in env.photos.calls] == [AUCTION + "n1300000001"]
    assert [row[0] for row in emailed(env.db)] == sorted(SURVIVOR_IDS + ["n1300000001"])
    assert dict(emailed(env.db))["n1300000001"] == 2


# ---------------------------------------------------------------- criterion 18


def test_rc24c1_c18_a_listing_whose_bids_rise_from_1_to_16_is_not_emailed_again(env, capsys):
    env.fetch.page = page_html(survivors=(("t1255454907", 1, 30500),), womens=())
    assert cli().main(EMAIL_ARGV) == 0
    assert len(env.sender.calls) == 1 and "1 bid" in env.sender.calls[0].text
    capsys.readouterr()

    env.fetch.page = page_html(survivors=(("t1255454907", 16, 30500),), womens=())
    assert cli().main(EMAIL_ARGV) == 0

    sent = env.sender.calls[-1]
    assert sent.subject.startswith("RainCheck: nothing new with bids")
    assert "t1255454907" not in sent.text
    assert stdout_lines(capsys)[-1] == email_line(new=0, already=1, result="nothing_new")
    assert emailed(env.db) == [("t1255454907", 1)]


# ---------------------------------------------------------------- criterion 19


@pytest.mark.parametrize("failure", [False, RuntimeError("secret-gmail-detail")], ids=["returns-false", "raises"])
def test_rc24c1_c19_a_failed_send_exits_1_keeps_the_run_marks_nothing_and_leaks_no_text(env, capsys, caplog, failure):
    env.sender.result = failure
    with caplog.at_level(logging.INFO):
        assert cli().main(EMAIL_ARGV) == 1
    result = capsys.readouterr()
    assert len(env.sender.calls) == 1
    assert run_count(env.db) == 1
    assert emailed(env.db) == []
    lines = result.out.splitlines()
    assert len([line for line in lines if line.startswith("bids=")]) == 6
    assert lines[-2].startswith("funnel brand=103538 ")
    assert lines[-1] == email_line(result="failed")
    for stream in (result.out, result.err, caplog.text):
        assert "secret-gmail-detail" not in stream
    assert "Traceback" not in result.err


def test_rc24c1_c19_the_next_run_with_a_working_sender_emails_all_six(env, capsys):
    env.sender.result = False
    assert cli().main(EMAIL_ARGV) == 1
    capsys.readouterr()
    env.sender.result = True

    assert cli().main(EMAIL_ARGV) == 0

    sent = env.sender.calls[-1]
    assert SUBJECT_SIX.match(sent.subject)
    assert run_count(env.db) == 2  # a new run is fetched and stored
    assert emailed(env.db) == sorted((auction_id, 2) for auction_id in SURVIVOR_IDS)
    assert stdout_lines(capsys)[-1] == email_line()


# ---------------------------------------------------------------- criterion 20


def test_rc24c1_c20_a_locked_database_stops_the_run_before_anything_is_sent(env, monkeypatch, capsys):
    import db

    held = []
    real_record = db.record_watch_run
    real_connection = db.get_connection

    def record_then_lock(*args, **kwargs):
        run_id = real_record(*args, **kwargs)
        other = sqlite3.connect(db.get_db_path(), isolation_level=None)
        other.execute("BEGIN IMMEDIATE")  # another process now holds the write lock
        held.append(other)
        return run_id

    def quick_connection():
        conn = real_connection()
        conn.execute("PRAGMA busy_timeout = 50")  # do not wait the full default for a lock the test holds
        return conn

    monkeypatch.setattr(db, "record_watch_run", record_then_lock)
    monkeypatch.setattr(db, "get_connection", quick_connection)
    try:
        code = cli().main(EMAIL_ARGV)
    finally:
        for other in held:
            other.execute("ROLLBACK")
            other.close()

    result = capsys.readouterr()
    assert code == 1
    assert env.sender.calls == []
    assert run_count(env.db) == 1
    assert emailed(env.db) == []
    assert "Traceback" not in result.err
    assert result.out.splitlines()[-1].endswith("result=failed")


# ---------------------------------------------------------------- criterion 21


def _arm_commit_failure(env, monkeypatch):
    import db

    state = {"armed": False}
    real_connection = db.get_connection
    monkeypatch.setattr(db, "get_connection", lambda: FailingCommitConnection(real_connection(), state))
    # the commit fails only after the email was accepted
    env.sender.on_send = lambda: state.__setitem__("armed", True)
    return state


def test_rc24c1_c21_a_commit_failure_after_a_successful_send_exits_4(env, monkeypatch, capsys, caplog):
    _arm_commit_failure(env, monkeypatch)
    with caplog.at_level(logging.INFO):
        assert cli().main(EMAIL_ARGV) == 4
    result = capsys.readouterr()
    assert len(env.sender.calls) == 1
    assert run_count(env.db) == 1
    assert emailed(env.db) == []
    assert result.out.splitlines()[-1] == email_line(result="sent_not_recorded")
    assert "Traceback" not in result.err
    assert "disk I/O error" not in result.err  # the class name is enough


def test_rc24c1_c21_exit_4_wins_over_a_gate_error_in_the_same_run(env, monkeypatch, capsys):
    explode_not_womens_on(monkeypatch, "g1257010302")
    _arm_commit_failure(env, monkeypatch)
    assert cli().main(EMAIL_ARGV) == 4
    assert len(env.sender.calls) == 1
    assert "g1257010302" not in env.sender.calls[0].text
    assert emailed(env.db) == []


def test_rc24c1_c21_after_exit_4_the_next_run_emails_the_unmarked_listings_again(env, monkeypatch, capsys):
    state = _arm_commit_failure(env, monkeypatch)
    assert cli().main(EMAIL_ARGV) == 4
    state["armed"] = False
    env.sender.on_send = None

    assert cli().main(EMAIL_ARGV) == 0

    assert len(env.sender.calls) == 2 and SUBJECT_SIX.match(env.sender.calls[1].subject)
    assert [row[0] for row in emailed(env.db)] == sorted(SURVIVOR_IDS)


# ---------------------------------------------------------------- criterion 22


def test_rc24c1_c22_a_gate_error_with_a_successful_send_exits_3_and_leaves_that_listing_out(env, monkeypatch, capsys):
    explode_not_womens_on(monkeypatch, "g1257010302")
    assert cli().main(EMAIL_ARGV) == 3
    lines = stdout_lines(capsys)
    (sent,) = env.sender.calls
    assert sent.subject.startswith("RainCheck: 5 listings with bids - Rick Owens - ")
    assert "g1257010302" not in sent.text and "g1257010302" not in sent.html
    # the gate that raised is counted as an error only, never also as "women's"
    assert "Removed: 2 women's, 0 negative keyword, 1 gate errors." in sent.text
    assert [row[0] for row in emailed(env.db)] == sorted(set(SURVIVOR_IDS) - {"g1257010302"})
    assert lines[-1] == email_line(new=5)


def test_rc24c1_c22_an_unacknowledged_marker_with_a_successful_send_exits_3_and_nags_in_the_subject(env, capsys):
    put_marker(FIRST_FAILURE)
    assert cli().main(EMAIL_ARGV) == 3
    (sent,) = env.sender.calls
    assert sent.subject.startswith("RainCheck: REVIEW PAGE MISSING SINCE 2026-11-28 - 6 listings with bids - Rick Owens - ")
    assert "REVIEW PAGE MISSING SINCE 2026-11-28, run --ack after checking" in sent.text
    assert len(emailed(env.db)) == 6
    assert stdout_lines(capsys)[-1] == email_line()


def test_rc24c1_c22_a_review_page_that_cannot_be_written_still_sends_and_exits_3(env, monkeypatch, capsys):
    import watch.review_page as review_page

    def boom(*args, **kwargs):
        raise PermissionError("denied")

    monkeypatch.setattr(review_page, "write_review_page", boom)
    assert cli().main(EMAIL_ARGV) == 3
    assert len(env.sender.calls) == 1
    assert len(emailed(env.db)) == 6


def test_rc24c1_c22_without_a_marker_there_is_no_nag_and_the_exit_is_0(env, capsys):
    assert cli().main(EMAIL_ARGV) == 0
    (sent,) = env.sender.calls
    assert "REVIEW PAGE" not in sent.subject + sent.text + sent.html


# ---------------------------------------------------------------- criterion 23


def test_rc24c1_c23_dry_run_passes_the_email_to_send_email_marks_nothing_and_exits_0(fetch, fresh_db, monkeypatch, capsys):
    # dry run stays on (tests/conftest.py sets RAINCHECK_DRY_RUN=1)
    sender = patch_sender(monkeypatch, Sender())
    patch_photos(monkeypatch, PhotoFactory())
    assert cli().main(EMAIL_ARGV) == 0
    assert len(sender.calls) == 1
    assert emailed(fresh_db) == []
    assert run_count(fresh_db) == 1
    assert capsys.readouterr().out.splitlines()[-1] == email_line(result="dry_run")


def test_rc24c1_c23_with_the_real_send_email_dry_run_prints_the_email_and_marks_nothing(fetch, fresh_db, monkeypatch, capsys):
    patch_photos(monkeypatch, PhotoFactory())
    assert cli().main(EMAIL_ARGV) == 0
    lines = stdout_lines(capsys)
    assert "[DRY RUN] Email not sent (RAINCHECK_DRY_RUN is set)." in lines
    assert any(line.startswith("Subject: RainCheck: 6 listings with bids - Rick Owens - ") for line in lines)
    assert lines[-1] == email_line(result="dry_run")
    assert emailed(fresh_db) == []


def test_rc24c1_c23_a_dry_run_leaves_the_listings_to_be_emailed_by_the_next_real_run(fetch, fresh_db, monkeypatch, capsys):
    patch_photos(monkeypatch, PhotoFactory())
    sender = patch_sender(monkeypatch, Sender())
    assert cli().main(EMAIL_ARGV) == 0
    monkeypatch.delenv("RAINCHECK_DRY_RUN")
    assert cli().main(EMAIL_ARGV) == 0
    assert SUBJECT_SIX.match(sender.calls[-1].subject)
    assert len(emailed(fresh_db)) == 6


# ---------------------------------------------------------------- criterion 24


def test_rc24c1_c24_without_email_nothing_is_fetched_sent_or_marked_and_stdout_is_as_before(
    fetch, fresh_db, live, sender, photos, capsys
):
    assert cli().main(ARGV) == 0
    lines = stdout_lines(capsys)
    assert photos.calls == []
    assert sender.calls == []
    assert emailed(fresh_db) == []
    assert run_count(fresh_db) == 1
    expected = [
        f"bids={bids} | ¥{price:,} | Rick Owens test {auction_id} | {AUCTION}{auction_id}"
        for auction_id, bids, price in SURVIVORS
    ]
    expected.append(
        "funnel brand=103538 pages=1 records=100 parsed=100 invalid=0 duplicate=0 zero_bids=92 with_bids=8 "
        "gate.not_womens.pass=6 gate.not_womens.fail=2 gate.negative_keywords.pass=8 gate.negative_keywords.fail=0 gate.item_type.pass=8 gate.item_type.fail=0 "
        "errors=0 unacked_review_failures=0 survivors=6 page_cap_reached=no run=1"
    )
    assert lines == expected


# ---------------------------------------------------------------- criterion 25


@pytest.fixture
def no_database(monkeypatch):
    """No database file exists, and opening any database fails the test."""
    import db

    def must_not_open(*args, **kwargs):
        pytest.fail("the preview opened a database")

    monkeypatch.setattr(db, "get_connection", must_not_open)
    monkeypatch.setattr(db, "get_read_only_connection", must_not_open)
    assert not db_file().exists()


def _files_under(root):
    return sorted(str(p) for p in Path(root).rglob("*") if p.is_file())


def test_rc24c1_c25_preview_works_without_a_database_prints_the_email_and_sends_nothing(
    fetch, no_database, live, sender, photos, capsys, tmp_path
):
    before = _files_under(tmp_path)
    assert cli().main(ARGV + ["--preview"]) == 0
    out = capsys.readouterr().out
    assert sender.calls == []
    assert "RainCheck PREVIEW:" in out
    for auction_id in SURVIVOR_IDS:
        assert auction_id in out
    assert not db_file().exists()
    assert _files_under(tmp_path) == before  # no database, review page, or marker was created
    assert review_files() == [] and not marker_path().exists()


def test_rc24c1_c25_send_preview_works_without_a_database_and_sends_once_labeled_preview(
    fetch, no_database, live, sender, photos, capsys, tmp_path
):
    before = _files_under(tmp_path)
    assert cli().main(ARGV + ["--send-preview"]) == 0
    (sent,) = sender.calls
    assert sent.subject.startswith("RainCheck PREVIEW:")
    for auction_id in SURVIVOR_IDS:
        assert AUCTION + auction_id in sent.text
    assert not db_file().exists()
    assert _files_under(tmp_path) == before
    assert review_files() == [] and not marker_path().exists()


@pytest.mark.parametrize("flag", ["--preview", "--send-preview"])
def test_rc24c1_c25_a_preview_leaves_the_marker_unchanged_and_shows_its_nag(
    fetch, no_database, live, sender, photos, capsys, flag
):
    before = put_marker(FIRST_FAILURE)
    code = cli().main(ARGV + [flag])
    out = capsys.readouterr().out
    assert code == 3  # the same exit rules as a normal run: an unacknowledged failure
    assert marker_path().read_bytes() == before
    subject = sender.calls[0].subject if flag == "--send-preview" else out
    assert "RainCheck PREVIEW: REVIEW PAGE MISSING SINCE 2026-11-28 - 6 listings with bids" in subject
    assert review_files() == []


@pytest.mark.parametrize("flag", ["--preview", "--send-preview"])
def test_rc24c1_c25_a_preview_against_an_existing_database_stores_and_marks_nothing(
    fetch, fresh_db, live, sender, photos, capsys, flag
):
    assert cli().main(ARGV + [flag]) == 0
    assert run_count(fresh_db) == 0
    assert emailed(fresh_db) == []


def test_rc24c1_c25_a_preview_shows_every_current_survivor_even_after_they_were_emailed(
    env, capsys
):
    assert cli().main(EMAIL_ARGV) == 0
    capsys.readouterr()
    assert cli().main(ARGV + ["--preview"]) == 0
    out = capsys.readouterr().out
    for auction_id in SURVIVOR_IDS:
        assert auction_id in out
    assert emailed(env.db) == sorted((i, 1) for i in SURVIVOR_IDS)  # unchanged
    assert len(env.sender.calls) == 1  # only the real email was sent


@pytest.mark.parametrize("flag", ["--preview", "--send-preview"])
def test_rc24c1_c25_with_no_survivors_a_preview_says_so_and_sends_nothing(
    fetch, no_database, live, sender, photos, capsys, flag
):
    fetch.page = page_html(survivors=(), womens=WOMENS)
    assert cli().main(ARGV + [flag]) == 0
    assert "No listings to preview" in capsys.readouterr().out
    assert sender.calls == []


@pytest.mark.parametrize("flag", ["--preview", "--send-preview"])
def test_rc24c1_c25_a_yahoo_failure_in_a_preview_exits_1(fetch, no_database, live, sender, capsys, flag):
    import requests

    fetch.page = requests.ConnectionError("down")
    assert cli().main(ARGV + [flag]) == 1
    assert sender.calls == []


# ---------------------------------------------------------------- criterion 26


def test_rc24c1_c26_send_preview_with_dry_run_on_exits_1_before_any_fetch(fetch, fresh_db, monkeypatch, capsys):
    sender = patch_sender(monkeypatch, Sender())
    photos = patch_photos(monkeypatch, PhotoFactory())
    # dry run is on (tests/conftest.py)
    assert cli().main(ARGV + ["--send-preview"]) == 1
    assert fetch.calls == []
    assert sender.calls == [] and photos.calls == []
    assert run_count(fresh_db) == 0


# ---------------------------------------------------------------- criterion 27


@pytest.mark.parametrize(
    "argv",
    [
        ARGV + ["--email", "--preview"],
        ARGV + ["--email", "--send-preview"],
        ARGV + ["--preview", "--send-preview"],
        ["--ack", "--email"],
        ["--ack", "--preview"],
        ["--ack", "--send-preview"],
        ["--email"],
        ["--preview"],
        ["--send-preview"],
    ],
    ids=lambda argv: " ".join(argv),
)
def test_rc24c1_c27_a_bad_flag_combination_is_a_usage_error_before_any_fetch(fetch, fresh_db, live, sender, argv, capsys):
    with pytest.raises(SystemExit) as error:
        cli().main(argv)
    assert error.value.code == 2
    # the flags exist: they are listed in the usage text, so this is a rejected combination, not an unknown option
    usage = capsys.readouterr().err.split("error:")[0]
    for flag in ("--email", "--preview", "--send-preview"):
        if flag in argv:
            assert flag in usage, f"{flag} is not an option of watch_run.py"
    assert fetch.calls == []
    assert sender.calls == []
    assert run_count(fresh_db) == 0


def test_rc24c1_c27_a_failed_usage_check_does_not_clear_the_marker(fetch, fresh_db, live, sender):
    before = put_marker(FIRST_FAILURE)
    with pytest.raises(SystemExit):
        cli().main(["--ack", "--email"])
    assert marker_path().read_bytes() == before


# ---------------------------------------------------------------- criterion 28


def test_rc24c1_c28_with_nothing_new_one_email_is_sent_nothing_is_marked_and_the_exit_is_0(env, capsys):
    env.fetch.page = page_html(survivors=(), womens=WOMENS)
    assert cli().main(EMAIL_ARGV) == 0
    (sent,) = env.sender.calls
    match = re.match(r"^RainCheck: nothing new with bids - Rick Owens - (\d{4}-\d{2}-\d{2})$", sent.subject)
    assert match and match.group(1) in RUN_DATES
    assert "Yahoo page: 100 listings read, 98 with no bids, 2 with bids." in sent.text.splitlines()
    assert "Removed: 2 women's, 0 negative keyword, 0 gate errors." in sent.text.splitlines()
    assert "Passed: 0, of which 0 were emailed before." in sent.text.splitlines()
    assert emailed(env.db) == []
    assert env.photos.calls == []
    assert capsys.readouterr().out.splitlines()[-1] == email_line(new=0, result="nothing_new")


def test_rc24c1_c28_a_failed_nothing_new_send_exits_1_and_is_tried_again_by_the_next_run(env, capsys):
    env.fetch.page = page_html(survivors=(), womens=WOMENS)
    env.sender.result = False
    assert cli().main(EMAIL_ARGV) == 1
    assert capsys.readouterr().out.splitlines()[-1].endswith("result=failed")
    env.sender.result = True
    assert cli().main(EMAIL_ARGV) == 0
    assert len(env.sender.calls) == 2


def test_rc24c1_c28_a_gate_error_that_removes_the_only_survivor_still_sends_nothing_new_and_exits_3(env, monkeypatch, capsys):
    env.fetch.page = page_html(survivors=SURVIVORS[:1], womens=())
    explode_not_womens_on(monkeypatch, SURVIVORS[0][0])
    assert cli().main(EMAIL_ARGV) == 3
    (sent,) = env.sender.calls
    assert sent.subject.startswith("RainCheck: nothing new with bids")
    assert emailed(env.db) == []


# ---------------------------------------------------------------- criterion 29


def test_rc24c1_c29_a_survivor_without_a_photo_is_emailed_marked_and_counted(env, capsys):
    env.photos.missing = ("g1257010302",)
    assert cli().main(EMAIL_ARGV) == 0
    (sent,) = env.sender.calls
    assert sent.text.count("Photo unavailable") == 1
    assert AUCTION + "g1257010302" in sent.text
    assert len(sent.inline_images) == 5
    assert [row[0] for row in emailed(env.db)] == sorted(SURVIVOR_IDS)
    assert capsys.readouterr().out.splitlines()[-1] == email_line(no_photo=1)


def test_rc24c1_c29_a_photo_that_raises_counts_as_no_photo_and_leaks_only_the_class_name(env, capsys, caplog):
    env.photos.broken = ("k1256981338",)
    with caplog.at_level(logging.DEBUG):
        assert cli().main(EMAIL_ARGV) == 0
    result = capsys.readouterr()
    (sent,) = env.sender.calls
    assert sent.text.count("Photo unavailable") == 1
    assert len(emailed(env.db)) == 6
    assert result.out.splitlines()[-1] == email_line(no_photo=1)
    for stream in (result.out, result.err, caplog.text):
        assert "secret-photo-detail" not in stream


def test_rc24c1_c29_photos_past_8_mib_in_total_count_as_no_photo_and_the_listings_are_still_emailed(env, capsys):
    env.photos.size = 3 * 1024 * 1024  # three would be 9 MiB: only the first two fit
    assert cli().main(EMAIL_ARGV) == 0
    (sent,) = env.sender.calls
    assert len(sent.inline_images) == 2
    assert sent.text.count("Photo unavailable") == 4
    assert len(emailed(env.db)) == 6
    assert capsys.readouterr().out.splitlines()[-1] == email_line(no_photo=4)


def test_rc24c1_c29_every_photo_missing_still_sends_all_six_rows(env, capsys):
    env.photos.missing = tuple(SURVIVOR_IDS)
    assert cli().main(EMAIL_ARGV) == 0
    (sent,) = env.sender.calls
    assert sent.inline_images == ()
    assert sent.text.count("Photo unavailable") == 6
    assert capsys.readouterr().out.splitlines()[-1] == email_line(no_photo=6)


# ---------------------------------------------------------------- criterion 30


def test_rc24c1_c30_the_sent_email_shows_photos_at_100_by_100_pixels(env):
    assert cli().main(EMAIL_ARGV) == 0
    (sent,) = env.sender.calls
    images = html_facts(sent.html).imgs
    assert len(images) == 6
    assert all(img.get("width") == "100" and img.get("height") == "100" for img in images)


def test_rc24c1_c30_listing_images_still_makes_100_by_100_thumbnails():
    source = (ROOT / "src" / "listing_images.py").read_text(encoding="utf-8")
    assert "thumbnail((100, 100)" in source
    assert 'Image.new("RGBA", (100, 100)' in source



# ---------------------------------------------------------------- gaps found in review


def test_rc24c1_c29_all_photos_of_a_run_share_one_budget(env, monkeypatch):
    import listing_images

    budgets = []

    def photo(listing_url, image_url):
        budgets.append(listing_images._current_budget.get())
        return None

    patch_photos(monkeypatch, photo)
    assert cli().main(EMAIL_ARGV) == 0
    # one shared budget caps the whole run at 300 seconds; one per photo could outlast the runner's timeout
    assert len(budgets) == 6 and budgets[0] is not None
    assert all(budget is budgets[0] for budget in budgets)


def test_rc24c1_c22_the_nag_is_in_the_email_even_when_the_marker_cannot_be_written(env, monkeypatch):
    import watch.review_latch as latch
    import watch.review_page as review_page

    def denied(*args, **kwargs):
        raise PermissionError("denied")

    monkeypatch.setattr(review_page, "write_review_page", denied)
    monkeypatch.setattr(latch, "add_review_failure", denied)
    assert cli().main(EMAIL_ARGV) == 3
    (sent,) = env.sender.calls
    assert sent.subject.startswith("RainCheck: REVIEW PAGE MISSING SINCE 2026-11-28 - ")


# ---------------------------------------------------------------- review findings: the exit code survives a log that cannot be written

# Runs src/watch_run.py as a real process, the way the runner does, with fakes only at the edges.
# The commit fails after the send (as on a full disk), so the only right answer is exit code 4.
FULL_LOG_DRIVER = """
import resource, runpy, sys
from pathlib import Path
sys.path[:0] = [{src!r}, {tests!r}]
import db, listing_images, sendemail
import watch.review_latch as latch
import watch.review_page as review_page
import watch.yahoo_source as source
from rc24c1_helpers import page_html

work = Path({work!r})
db.init_db()
review_page.REVIEW_DIR = work / "review"
latch.MARKER_PATH = work / "marker.json"
source.fetch_page = lambda url: page_html()
listing_images.prepare_listing_image = lambda url, image_url: None
state = {{"sent": False}}

def send_email(*args, **kwargs):
    state["sent"] = True
    (work / "sent").write_text("sent")
    # no file may grow past 1 MiB from here on, and the log is already that big: every write to it fails
    resource.setrlimit(resource.RLIMIT_FSIZE, (1 << 20, 1 << 20))
    return True

class Connection:
    def __init__(self, conn):
        self._conn = conn
    def __getattr__(self, name):
        return getattr(self._conn, name)
    def commit(self):
        if state["sent"]:
            raise db.sqlite3.OperationalError("database or disk is full")
        self._conn.commit()

sendemail.send_email = send_email
real_connection = db.get_connection
db.get_connection = lambda: Connection(real_connection())
sys.argv = ["watch_run.py", "--yahoo-brand-id", "103538", "--email"]
runpy.run_path({script!r}, run_name="__main__")
"""


@pytest.mark.parametrize("unbuffered", ["1", ""], ids=["as-the-runner-does", "buffered"])
def test_rc24c1_c21_exit_4_survives_a_log_file_that_cannot_grow(tmp_path, unbuffered):
    # the runner sets PYTHONUNBUFFERED=1, so a failed write shows up at the print; without it, only at the exit
    log_path = tmp_path / "runner.log"
    log_path.write_bytes(b"x" * (1 << 20))
    code = FULL_LOG_DRIVER.format(
        src=str(ROOT / "src"), tests=str(ROOT / "tests"), work=str(tmp_path), script=str(ROOT / "src" / "watch_run.py")
    )
    env = {**os.environ, "RAINCHECK_DB_PATH": str(tmp_path / "test.db"), "RAINCHECK_DRY_RUN": "0", "PYTHONUNBUFFERED": unbuffered}
    with open(log_path, "ab") as log:
        result = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, env=env, stdout=log, stderr=log, timeout=60)
    assert (tmp_path / "sent").exists(), "the email must have been sent before the commit failed"
    # anything but 4 makes the runner retry, which would email the same listings again
    assert result.returncode == 4
