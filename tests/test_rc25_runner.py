"""RC-25 criteria 7 to 40: stamps, job order, selection, retries, outcomes, lock, preflight, notices."""
import datetime as dt
import fcntl
import json
import os
import signal
import smtplib
import sqlite3
import subprocess
import sys
import textwrap

import pytest

import db
import sendemail
from rc24b_config import install_test_config
from rc25_helpers import *  # noqa: F401,F403

ALL = ["ebay", "deals", "watch"]


# ---- Stamps (criteria 7 to 10) -------------------------------------------------------------------


def test_rc25_c7_ok_job_writes_a_stamp_with_every_field(lr, settings, watch_cfg):
    attempt(lr, settings, dec20(19, 0), FakeExecutor(lr))
    for job in ALL:
        data = json.loads(stamp_path(settings, DAY, job).read_text(encoding="utf-8"))
        assert set(data) >= {"job", "day", "outcome", "exit_code", "started_at", "finished_at"}
        assert data["job"] == job
        assert data["day"] == DAY
        assert data["outcome"] == "ok"
        assert data["exit_code"] == 0
        for field in ("started_at", "finished_at"):
            assert dt.datetime.fromisoformat(data[field]).utcoffset() is not None


def test_rc25_c8_stamp_write_failure_leaves_no_stamp_logs_class_and_notifies(
    lr, settings, watch_cfg, monkeypatch
):
    def broken_replace(*args, **kwargs):
        raise OSError("disk full")

    notifier = FakeNotifier()
    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", broken_replace)
        # D68: the deals reserve may be renamed onto its stamp; a disk that refuses os.replace refuses os.rename too.
        patch.setattr(os, "rename", broken_replace)
        attempt(lr, settings, dec20(19, 0), FakeExecutor(lr), notifier)
    assert [name for name in stamp_files(settings) if name.startswith(DAY)] == []
    assert "OSError" in read_log(settings)
    assert len(notifier.notices) >= 1


def test_rc25_c9_unparseable_stamp_still_counts_as_complete(lr, settings, watch_cfg):
    write_stamp(settings, DAY, "ebay", raw="not json at all")
    executor = FakeExecutor(lr)
    attempt(lr, settings, dec20(19, 0), executor)
    assert "ebay" not in executor.names


def test_rc25_c9_status_shows_an_unreadable_stamp(lr, settings, watch_cfg, capsys):
    write_stamp(settings, DAY, "ebay", raw="{{{")
    code = call_main(lr, ["status"], settings=settings, clock=lambda: dec20(19, 30))
    assert code == 0
    assert "done (unreadable stamp)" in capsys.readouterr().out


def test_rc25_c10_missing_state_dir_is_created_with_mode_0700(lr, settings, watch_cfg):
    assert not settings.state_dir.exists()
    attempt(lr, settings, dec20(19, 0), FakeExecutor(lr))
    assert (settings.state_dir.stat().st_mode & 0o777) == 0o700


def test_rc25_c10_existing_state_dir_mode_is_not_changed(lr, settings, watch_cfg):
    settings.state_dir.mkdir(parents=True)
    os.chmod(settings.state_dir, 0o755)
    attempt(lr, settings, dec20(19, 0), FakeExecutor(lr))
    assert (settings.state_dir.stat().st_mode & 0o777) == 0o755


# ---- Jobs and order (criteria 11 to 14) ----------------------------------------------------------


def test_rc25_c11_jobs_run_in_fixed_order_with_the_right_commands(lr, settings, watch_cfg):
    executor = FakeExecutor(lr)
    attempt(lr, settings, dec20(19, 0), executor)
    src = settings.repo_root / "src"
    assert executor.names == ALL
    watch = executor.calls[2]
    assert [list(job.argv) for job in executor.calls[:2]] + [without_website_day(watch.argv, DAY)] == [
        [sys.executable, str(src / "ebay_pricing.py")],
        [sys.executable, str(src / "yahoo_scrape.py")],
        [sys.executable, str(src / "watch_run.py"), "--all-brands", "--email",
         "--failed-file", str(stamps_dir(settings) / f"{DAY}.watch-failed.json")],  # RC-31
    ]
    assert all(str(job.cwd) == str(settings.repo_root) for job in executor.calls)


def test_rc26_two_brands_share_one_watch_job(lr, settings, monkeypatch, tmp_path):
    install_test_config(monkeypatch, tmp_path, two_brand_text("777777"))
    executor = FakeExecutor(lr)
    attempt(lr, settings, dec20(19, 0), executor)
    assert executor.names == ["ebay", "deals", "watch"]


def test_rc25_c13_a_failed_ebay_job_does_not_stop_later_jobs(lr, settings, watch_cfg):
    executor = FakeExecutor(lr, {"ebay": [1]})
    attempt(lr, settings, dec20(19, 0), executor)
    assert executor.names == ALL


def test_rc25_c14_dotenv_is_loaded_from_the_repo_root_without_overriding(
    lr, settings, watch_cfg, monkeypatch
):
    import dotenv

    # conftest replaces load_dotenv with a no-op; put the real one back for this test only.
    monkeypatch.setattr(dotenv, "load_dotenv", dotenv.main.load_dotenv)
    monkeypatch.setattr(lr, "load_dotenv", dotenv.main.load_dotenv, raising=False)
    (settings.repo_root / ".env").write_text(
        "RC25_ONLY_IN_DOTENV=from-dotenv\nRC25_ALREADY_SET=from-dotenv\n", encoding="utf-8"
    )
    monkeypatch.delenv("RC25_ONLY_IN_DOTENV", raising=False)
    monkeypatch.setenv("RC25_ALREADY_SET", "from-env")
    executor = FakeExecutor(lr)
    attempt(lr, settings, dec20(19, 0), executor)
    assert executor.environments, "no job ran"
    seen = executor.environments[0]
    assert seen.get("RC25_ONLY_IN_DOTENV") == "from-dotenv"
    assert seen.get("RC25_ALREADY_SET") == "from-env"


# ---- Job selection (criteria 15 to 18) -----------------------------------------------------------


@pytest.mark.parametrize("value", [None, "", "   "])
def test_rc25_c15_unset_or_empty_job_list_selects_everything(lr, settings, watch_cfg, monkeypatch, value):
    if value is None:
        monkeypatch.delenv("RAINCHECK_LOCAL_JOBS", raising=False)
    else:
        monkeypatch.setenv("RAINCHECK_LOCAL_JOBS", value)
    executor = FakeExecutor(lr)
    attempt(lr, settings, dec20(19, 0), executor)
    assert executor.names == ALL


def test_rc25_c16_job_list_is_trimmed_deduplicated_and_runs_in_fixed_order(
    lr, settings, watch_cfg, monkeypatch
):
    monkeypatch.setenv("RAINCHECK_LOCAL_JOBS", " watch , ebay ,watch")
    executor = FakeExecutor(lr)
    attempt(lr, settings, dec20(19, 0), executor)
    assert executor.names == ["ebay", "watch"]


@pytest.mark.parametrize("bad", ["waatch", ","])
def test_rc25_c17_bad_job_list_is_a_preflight_failure_then_recovers(
    lr, settings, watch_cfg, monkeypatch, bad
):
    monkeypatch.setenv("RAINCHECK_LOCAL_JOBS", bad)
    executor, notifier = FakeExecutor(lr), FakeNotifier()
    code = attempt(lr, settings, dec20(19, 0), executor, notifier)
    assert code == 1
    assert executor.names == []
    assert stamp_files(settings) == []
    assert [notice.job for notice in notifier.notices] == ["preflight"]
    assert bad in notifier.notices[0].output_tail

    monkeypatch.setenv("RAINCHECK_LOCAL_JOBS", "watch,ebay,deals")
    attempt(lr, settings, dec20(20, 0), executor, notifier)
    assert executor.names == ALL


def test_rc25_c18_only_selected_jobs_count_as_pending(lr, settings, watch_cfg, monkeypatch, capsys):
    monkeypatch.setenv("RAINCHECK_LOCAL_JOBS", "watch")
    write_stamp(settings, DAY, "watch")
    executor = FakeExecutor(lr)
    assert attempt(lr, settings, dec20(19, 0), executor) == 0
    assert executor.names == []
    call_main(lr, ["status"], settings=settings, clock=lambda: dec20(19, 30))
    out = capsys.readouterr().out
    assert "ebay: not selected" in out
    assert "deals: not selected" in out


# ---- Retries (criteria 19 to 22) -----------------------------------------------------------------


def test_rc25_c19_retry_runs_only_the_job_that_failed(lr, settings, watch_cfg):
    executor = FakeExecutor(lr, {"ebay": [1, 0]})
    attempt(lr, settings, dec20(19, 0), executor)
    executor.clear()
    attempt(lr, settings, dec20(20, 0), executor)
    assert executor.names == ["ebay"]


def test_rc25_c20_a_watch_retry_never_resends_the_digest(lr, settings, watch_cfg):
    executor = FakeExecutor(lr, {"watch": [1, 0]})
    attempt(lr, settings, dec20(19, 0), executor)
    executor.clear()
    attempt(lr, settings, dec20(20, 0), executor)
    assert executor.names == ["watch"]


def test_rc25_c21_a_failing_job_is_tried_at_every_start_until_the_window_closes(lr, settings, watch_cfg):
    executor = FakeExecutor(lr, {"ebay": [1]})
    for hour in (19, 20, 21, 22, 23):
        attempt(lr, settings, dec20(hour, 0), executor)
    assert executor.names.count("ebay") == 5
    before = len(executor.calls)
    attempt(lr, settings, dec21(0, 0), executor)
    assert len(executor.calls) == before


def test_rc25_c22_return_code_is_1_while_a_job_is_pending_and_0_when_done(lr, settings, watch_cfg):
    executor = FakeExecutor(lr, {"ebay": [1, 0]})
    assert attempt(lr, settings, dec20(19, 0), executor) == 1
    assert attempt(lr, settings, dec20(20, 0), executor) == 0


# ---- Outcomes (criteria 23 to 28) ----------------------------------------------------------------


def test_rc25_c23_watch_exit_3_is_done_for_the_day_and_notified_once(lr, settings, watch_cfg):
    executor, notifier = FakeExecutor(lr, {"watch": [3]}), FakeNotifier()
    code = attempt(lr, settings, dec20(19, 0), executor, notifier)
    assert code == 0
    data = json.loads(stamp_path(settings, DAY, "watch").read_text(encoding="utf-8"))
    assert data["outcome"] == "finished_with_errors"
    assert len(notifier.notices) == 1
    notice = notifier.notices[0]
    assert notice.job == "watch"
    assert notice.outcome == "finished_with_errors"
    assert notice.will_retry is False
    executor.clear()
    attempt(lr, settings, dec20(20, 0), executor, notifier)
    assert executor.names == []


def test_rc25_c24_exit_0_is_ok_and_sends_no_notice(lr, settings, watch_cfg):
    notifier = FakeNotifier()
    attempt(lr, settings, dec20(19, 0), FakeExecutor(lr), notifier)
    assert notifier.notices == []
    for job in ALL:
        data = json.loads(stamp_path(settings, DAY, job).read_text(encoding="utf-8"))
        assert data["outcome"] == "ok"


def _failure_cases(lr):
    return {
        "exit1": ("ebay", 1),
        "exit2": ("deals", 2),
        "signal": ("watch", -15),
        "ebay_exit3": ("ebay", 3),
        "timeout": ("deals", timed_out_result(lr)),
        "cannot_start": ("watch", unstartable_result(lr)),
    }


@pytest.mark.parametrize(
    "case", ["exit1", "exit2", "signal", "ebay_exit3", "timeout", "cannot_start"]
)
@pytest.mark.parametrize("hour, will_retry", [(20, True), (23, False)])
def test_rc25_c25_every_failure_kind_is_failed_unstamped_and_notified(
    lr, settings, watch_cfg, case, hour, will_retry
):
    job, result = _failure_cases(lr)[case]
    executor, notifier = FakeExecutor(lr, {job: [result]}), FakeNotifier()
    code = attempt(lr, settings, dec20(hour, 0), executor, notifier)
    assert code == 1
    assert not stamp_path(settings, DAY, job).exists()
    assert len(notifier.notices) == 1
    notice = notifier.notices[0]
    assert notice.job == job
    assert notice.outcome == "failed"
    assert notice.will_retry is will_retry


def test_rc25_c26_deals_exit_4_is_done_after_sending_and_never_rerun(lr, settings, watch_cfg):
    executor, notifier = FakeExecutor(lr, {"deals": [4]}), FakeNotifier()
    attempt(lr, settings, dec20(19, 0), executor, notifier)
    data = json.loads(stamp_path(settings, DAY, "deals").read_text(encoding="utf-8"))
    assert data["outcome"] == "sent_then_failed"
    assert len(notifier.notices) == 1
    assert notifier.notices[0].job == "deals"
    assert notifier.notices[0].outcome == "sent_then_failed"
    assert notifier.notices[0].will_retry is False
    executor.clear()
    attempt(lr, settings, dec20(20, 0), executor, notifier)
    assert "deals" not in executor.names


def test_rc25_c27_deals_exit_1_is_not_stamped_and_runs_again(lr, settings, watch_cfg):
    executor = FakeExecutor(lr, {"deals": [1, 0]})
    attempt(lr, settings, dec20(19, 0), executor)
    assert not stamp_path(settings, DAY, "deals").exists()
    executor.clear()
    attempt(lr, settings, dec20(20, 0), executor)
    assert executor.names == ["deals"]


@pytest.mark.parametrize("deals_exit", [0, 4])
@pytest.mark.parametrize("ebay_exit", [0, 1])
@pytest.mark.parametrize("watch_exit", [0, 1])
def test_rc25_c28_deals_runs_once_whatever_the_other_jobs_do(
    lr, settings, watch_cfg, deals_exit, ebay_exit, watch_exit
):
    executor = FakeExecutor(lr, {"deals": [deals_exit], "ebay": [ebay_exit], "watch": [watch_exit]})
    for hour in (19, 20, 21, 22, 23):
        attempt(lr, settings, dec20(hour, 0), executor)
    assert executor.names.count("deals") == 1


# ---- The lock (criteria 29 to 31) ----------------------------------------------------------------


def _hold_lock(settings):
    settings.state_dir.mkdir(parents=True, exist_ok=True)
    fd = os.open(settings.state_dir / "runner.lock", os.O_CREAT | os.O_RDWR, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return fd


def test_rc25_c29_a_held_lock_stops_the_run_quietly(lr, settings, watch_cfg):
    fd = _hold_lock(settings)
    try:
        executor, notifier = FakeExecutor(lr), FakeNotifier()
        code = attempt(lr, settings, dec20(19, 0), executor, notifier)
    finally:
        os.close(fd)
    assert code == 0
    assert executor.names == []
    assert notifier.notices == []
    assert "another RainCheck run is in progress; exiting" in read_log(settings)


def test_rc25_c30_a_killed_lock_holder_leaves_no_stale_lock(lr, settings, watch_cfg):
    settings.state_dir.mkdir(parents=True, exist_ok=True)
    script = textwrap.dedent(
        """
        import fcntl, os, sys, time
        fd = os.open(sys.argv[1], os.O_CREAT | os.O_RDWR, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        print("locked", flush=True)
        time.sleep(60)
        """
    )
    child = subprocess.Popen(
        [sys.executable, "-c", script, str(settings.state_dir / "runner.lock")],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert child.stdout.readline().strip() == "locked"
        held = attempt(lr, settings, dec20(19, 0), FakeExecutor(lr))
        assert held == 0
        child.send_signal(signal.SIGKILL)
        child.wait(timeout=10)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=10)
        child.stdout.close()
    executor = FakeExecutor(lr)
    attempt(lr, settings, dec20(20, 0), executor)
    assert executor.names == ALL


def test_rc25_c31_the_lock_is_released_after_a_normal_attempt(lr, settings, watch_cfg):
    attempt(lr, settings, dec20(19, 0), FakeExecutor(lr))
    fd = os.open(settings.state_dir / "runner.lock", os.O_CREAT | os.O_RDWR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    finally:
        os.close(fd)


def test_rc25_c31_the_lock_is_released_when_a_job_raises(lr, settings, watch_cfg):
    executor = FakeExecutor(lr, {"deals": [RuntimeError("executor blew up")]})
    try:
        attempt(lr, settings, dec20(19, 0), executor)
    except RuntimeError:
        pass
    fd = os.open(settings.state_dir / "runner.lock", os.O_CREAT | os.O_RDWR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    finally:
        os.close(fd)


# ---- Database preflight (criteria 32 and 33) -----------------------------------------------------


@pytest.mark.parametrize(
    "message",
    [
        "No database found at x. Run python3 src/db.py --seed to create it.",
        "The database at x is at schema version 5 but this code expects version 6.",
        "could not open the database (OperationalError)",
    ],
)
def test_rc25_c32_failed_preflight_runs_nothing_and_notifies_once(lr, settings, watch_cfg, message):
    executor, notifier = FakeExecutor(lr), FakeNotifier()
    code = attempt(lr, settings, dec20(19, 0), executor, notifier, preflight=lambda: message)
    assert code == 1
    assert executor.names == []
    assert stamp_files(settings) == []
    assert [notice.job for notice in notifier.notices] == ["preflight"]


def test_rc25_c32_the_real_preflight_stops_a_run_against_a_missing_database(
    lr, settings, watch_cfg, monkeypatch, tmp_path
):
    monkeypatch.setenv("RAINCHECK_DB_PATH", str(tmp_path / "missing.db"))
    executor, notifier = FakeExecutor(lr), FakeNotifier()
    code = attempt(lr, settings, dec20(19, 0), executor, notifier, preflight=lr.database_preflight)
    assert code == 1
    assert executor.names == []
    assert [notice.job for notice in notifier.notices] == ["preflight"]


def test_rc25_c32_preflight_reports_schema_version_and_sqlite_errors(lr, monkeypatch):
    def schema_error():
        raise db.SchemaVersionError("The database is at schema version 5")

    monkeypatch.setattr(db, "get_connection", schema_error)
    assert "schema version 5" in lr.database_preflight()

    def locked():
        raise sqlite3.OperationalError("database is locked: secret-detail")

    monkeypatch.setattr(db, "get_connection", locked)
    message = lr.database_preflight()
    assert "OperationalError" in message
    assert "secret-detail" not in message


def test_rc25_c33_real_preflight_passes_on_a_seeded_database(lr, seeded_db):
    assert lr.database_preflight() is None


def test_rc25_c33_real_preflight_fails_on_a_missing_database_with_the_seed_hint(
    lr, monkeypatch, tmp_path
):
    monkeypatch.setenv("RAINCHECK_DB_PATH", str(tmp_path / "nowhere.db"))
    message = lr.database_preflight()
    assert message
    assert "python3 src/db.py --seed" in message


# ---- Watch config (criteria 34 and 35) -----------------------------------------------------------


def test_rc25_c34_a_broken_watch_config_still_runs_the_other_jobs(
    lr, settings, monkeypatch, tmp_path
):
    install_test_config(monkeypatch, tmp_path, "this is [[[ not valid toml")
    executor, notifier = FakeExecutor(lr), FakeNotifier()
    code = attempt(lr, settings, dec20(19, 0), executor, notifier)
    assert code == 1
    assert executor.names == ["ebay", "deals"]
    assert [name for name in stamp_files(settings) if "watch" in name] == []
    assert [notice.job for notice in notifier.notices] == ["watch-config"]
    assert "WatchConfigError" in notifier.notices[0].output_tail


def test_rc26_a_brand_added_after_todays_email_waits_for_tomorrow(
    lr, settings, watch_cfg, monkeypatch, tmp_path
):
    executor = FakeExecutor(lr)
    attempt(lr, settings, dec20(19, 0), executor)
    assert executor.names == ALL
    install_test_config(monkeypatch, tmp_path, two_brand_text("777777"))
    executor.clear()
    code = attempt(lr, settings, dec20(20, 0), executor)
    assert executor.names == []
    assert code == 0
    attempt(lr, settings, dec21(19, 0), executor)
    assert "watch" in executor.names


# ---- Notifications (criteria 36 to 40) -----------------------------------------------------------


def test_rc25_c36_notice_carries_every_field(lr, settings, watch_cfg):
    result = lr.JobResult(exit_code=1, timed_out=False, output_tail="line one\nline two")
    notifier = FakeNotifier()
    attempt(lr, settings, dec20(19, 0), FakeExecutor(lr, {"ebay": [result]}), notifier)
    notice = notifier.notices[0]
    assert str(notice.day) == DAY
    assert notice.job == "ebay"
    assert notice.outcome == "failed"
    assert notice.exit_code == 1
    assert notice.output_tail == "line one\nline two"
    assert notice.will_retry is True


def test_rc25_c36_a_timeout_notice_says_timed_out_after_1800_seconds(
    lr, settings, watch_cfg, monkeypatch
):
    sent = []
    monkeypatch.setattr(sendemail, "send_email", lambda subject, html, text, **kw: sent.append((subject, html, text)) or True)
    executor = FakeExecutor(lr, {"deals": [timed_out_result(lr)]})
    lr.run_attempt(
        now=dec20(19, 0),
        settings=settings,
        execute=executor,
        notify=lambda notice: lr.notify_by_email(notice, settings),
        preflight=no_preflight_problem,
    )
    assert len(sent) == 1
    subject, html, text = sent[0]
    assert "failed" in subject
    assert "timed out after 1800 seconds" in text


def test_rc25_c37_every_failed_attempt_sends_its_own_notice(lr, settings, watch_cfg):
    executor, notifier = FakeExecutor(lr, {"ebay": [1, 1, 1, 0]}), FakeNotifier()
    for hour in (19, 20, 21):
        attempt(lr, settings, dec20(hour, 0), executor, notifier)
    assert len(notifier.notices) == 3
    attempt(lr, settings, dec20(22, 0), executor, notifier)
    assert len(notifier.notices) == 3


def _notice(lr, **overrides):
    values = dict(
        day=dt.date(2026, 12, 20),
        job="ebay",
        outcome="failed",
        exit_code=1,
        output_tail="Traceback: boom",
        will_retry=True,
    )
    values.update(overrides)
    return lr.Notice(**values)


def test_rc25_c38_real_notifier_sends_one_email_with_the_spec_subject(lr, settings, monkeypatch):
    sent = []
    monkeypatch.setattr(sendemail, "send_email", lambda subject, html, text, **kw: sent.append((subject, html, text)) or True)
    lr.notify_by_email(_notice(lr), settings)
    assert len(sent) == 1
    subject, html, text = sent[0]
    assert subject == "RainCheck problem: ebay failed for 2026-12-20"
    assert str(settings.log_dir / "runner.log") in text


def test_rc25_c38_dry_run_prints_the_notice_and_opens_no_smtp_connection(
    lr, settings, monkeypatch, capsys
):
    def no_smtp(*args, **kwargs):
        raise AssertionError("an SMTP connection was attempted")

    monkeypatch.setattr(smtplib, "SMTP", no_smtp)
    monkeypatch.setattr(smtplib, "SMTP_SSL", no_smtp)
    assert os.environ["RAINCHECK_DRY_RUN"] == "1"
    lr.notify_by_email(_notice(lr), settings)
    out = capsys.readouterr().out
    assert "RainCheck problem: ebay failed for 2026-12-20" in out


def test_rc25_c38_html_body_escapes_the_output_tail(lr, settings, monkeypatch):
    sent = []
    monkeypatch.setattr(sendemail, "send_email", lambda subject, html, text, **kw: sent.append((subject, html, text)) or True)
    lr.notify_by_email(_notice(lr, output_tail="<script>alert(1)</script>"), settings)
    html = sent[0][1]
    assert "&lt;script&gt;" in html
    assert "<script>" not in html


@pytest.mark.parametrize(
    "send",
    [
        lambda *a, **k: False,
        pytest.param("raise", id="raises"),
    ],
)
def test_rc25_c39_an_email_failure_changes_nothing_else(lr, settings, watch_cfg, monkeypatch, send):
    def failing(subject, html, text, **kw):
        raise smtplib.SMTPAuthenticationError(535, b"bad credentials")

    monkeypatch.setattr(sendemail, "send_email", failing if send == "raise" else send)
    executor = FakeExecutor(lr, {"ebay": [1]})
    code = lr.run_attempt(
        now=dec20(19, 0),
        settings=settings,
        execute=executor,
        notify=lambda notice: lr.notify_by_email(notice, settings),
        preflight=no_preflight_problem,
    )
    assert code == 1
    assert executor.names == ALL
    assert stamp_files(settings) == ["2026-12-20.deals.json", "2026-12-20.watch.json"]
    lines = [line for line in read_log(settings).splitlines() if "could not be emailed" in line.lower()]
    assert len(lines) == 1
    if send == "raise":
        assert "SMTPAuthenticationError" in lines[0]


def test_rc25_c40_no_notice_contains_the_gmail_password(lr, settings, watch_cfg, monkeypatch):
    monkeypatch.setenv("SENDER_PASSWORD", "sekrit-value")
    sent = []
    monkeypatch.setattr(sendemail, "send_email", lambda subject, html, text, **kw: sent.append((subject, html, text)) or True)
    executor = FakeExecutor(lr, {"ebay": [1], "deals": [4], "watch": [3]})
    lr.run_attempt(
        now=dec20(19, 0),
        settings=settings,
        execute=executor,
        notify=lambda notice: lr.notify_by_email(notice, settings),
        preflight=no_preflight_problem,
    )
    assert len(sent) == 3
    assert all("sekrit-value" not in part for message in sent for part in message)


def test_rc25_dry_run_attempts_log_that_no_email_is_sent(lr, settings, watch_cfg):
    attempt(lr, settings, dec20(19, 0), FakeExecutor(lr))
    assert "DRY RUN is on: no email is sent" in read_log(settings)
