"""RC-24c1 criteria 31-34: the local runner passes --email, understands watch exit 4, and reserves a stamp for watch jobs.

The runner is driven with the fakes of tests/rc25_helpers.py (no job ever really runs, no email is sent).
The reserve file of a watch job is assumed to follow the deal job's pattern: STATE_DIR/stamps/<day>.<job>.reserve.
"""
import datetime as dt
import errno
import json
import os
import sys

import pytest

import sendemail
from rc25_helpers import *  # noqa: F401,F403

WATCH = "watch"


def _reserve(settings, job):
    return stamps_dir(settings) / f"{DAY}.{job}.reserve"


def _reserves(settings):
    folder = stamps_dir(settings)
    return sorted(p.name for p in folder.iterdir() if p.name.endswith(".reserve")) if folder.exists() else []


def _notices_for(notifier, job):
    return [notice for notice in notifier.notices if notice.job == job]


class ReserveSpy(FakeExecutor):
    """Records the size of the job's reserve file at the moment the job runs (None if absent)."""

    def __init__(self, lr, settings, script=None):
        super().__init__(lr, script)
        self.settings = settings
        self.reserve_size = {}

    def __call__(self, job):
        path = _reserve(self.settings, job.name)
        self.reserve_size[job.name] = path.stat().st_size if path.exists() else None
        return super().__call__(job)


# ---------------------------------------------------------------- criterion 31


def test_rc26_the_watch_command_checks_all_brands_and_emails(lr, settings, watch_cfg):
    executor = FakeExecutor(lr)
    attempt(lr, settings, dec20(19, 0), executor)
    watch_jobs = [job for job in executor.calls if job.name == WATCH]
    assert len(watch_jobs) == 1
    argv = [str(part) for part in watch_jobs[0].argv]
    assert argv[0] == sys.executable
    assert argv[1].endswith("watch_run.py")
    # RC-31: the first run also gets the file for failed brands, because another hourly start fits today
    assert without_website_day(argv, DAY)[2:] == ["--all-brands", "--email", "--failed-file", str(stamps_dir(settings) / f"{DAY}.watch-failed.json")]


def test_rc26_two_brands_still_make_one_watch_command(lr, settings, monkeypatch, tmp_path):
    from rc24b_config import install_test_config

    install_test_config(monkeypatch, tmp_path, two_brand_text("777777"))
    executor = FakeExecutor(lr)
    attempt(lr, settings, dec20(19, 0), executor)
    watch_argv = [without_website_day(job.argv, DAY)[2:] for job in executor.calls if job.name.startswith("watch")]
    failed_file = str(stamps_dir(settings) / f"{DAY}.watch-failed.json")
    assert watch_argv == [["--all-brands", "--email", "--failed-file", failed_file]]


def test_rc24c1_c31_the_ebay_and_deal_commands_do_not_get_email(lr, settings, watch_cfg):
    executor = FakeExecutor(lr)
    attempt(lr, settings, dec20(19, 0), executor)
    for job in executor.calls:
        if job.name != "watch":
            assert "--email" not in [str(p) for p in job.argv]


# ---------------------------------------------------------------- criterion 32


def test_rc24c1_c32_classify_maps_watch_exit_4_to_sent_then_failed(lr):
    result = lr.JobResult(exit_code=4, timed_out=False, output_tail="")
    assert lr.classify(WATCH, result) == "sent_then_failed"
    assert lr.classify("deals", result) == "sent_then_failed"
    assert lr.classify("ebay", result) == "failed"


@pytest.mark.parametrize("code, outcome", [(0, "ok"), (1, "failed"), (2, "failed"), (3, "finished_with_errors")])
def test_rc24c1_c32_the_other_watch_exit_codes_keep_their_outcome(lr, code, outcome):
    assert lr.classify(WATCH, lr.JobResult(exit_code=code, timed_out=False, output_tail="")) == outcome


def test_rc24c1_c32_watch_exit_4_is_stamped_notified_once_without_retry_and_not_run_again(lr, settings, watch_cfg):
    executor, notifier = FakeExecutor(lr, {WATCH: [4]}), FakeNotifier()
    code = attempt(lr, settings, dec20(19, 0), executor, notifier)
    assert code == 0  # done for the day
    data = json.loads(stamp_path(settings, DAY, WATCH).read_text(encoding="utf-8"))
    assert data["outcome"] == "sent_then_failed"
    assert data["exit_code"] == 4
    notices = _notices_for(notifier, WATCH)
    assert len(notices) == 1
    assert notices[0].outcome == "sent_then_failed"
    assert notices[0].will_retry is False
    executor.clear()
    attempt(lr, settings, dec20(20, 0), executor, notifier)
    attempt(lr, settings, dec20(23, 0), executor, notifier)
    assert WATCH not in executor.names
    assert len(_notices_for(notifier, WATCH)) == 1


def test_rc24c1_c32_watch_exit_1_is_not_stamped_and_runs_again_at_the_next_start(lr, settings, watch_cfg):
    executor, notifier = FakeExecutor(lr, {WATCH: [1, 0]}), FakeNotifier()
    assert attempt(lr, settings, dec20(19, 0), executor, notifier) == 1
    assert not stamp_path(settings, DAY, WATCH).exists()
    notices = _notices_for(notifier, WATCH)
    assert len(notices) == 1 and notices[0].outcome == "failed" and notices[0].will_retry is True
    executor.clear()
    assert attempt(lr, settings, dec20(20, 0), executor, notifier) == 0
    assert executor.names == [WATCH]
    assert stamp_path(settings, DAY, WATCH).exists()


def test_rc24c1_c32_a_watch_exit_4_does_not_stop_the_other_jobs(lr, settings, watch_cfg):
    executor = FakeExecutor(lr, {WATCH: [4]})
    attempt(lr, settings, dec20(19, 0), executor)
    assert executor.names == ["ebay", "deals", WATCH]


def test_rc24c1_c32_the_exit_4_notice_says_the_next_days_email_can_repeat_the_listings(lr, settings, monkeypatch):
    sent = []
    monkeypatch.setattr(sendemail, "send_email", lambda subject, html, text, **kw: sent.append((subject, html, text)) or True)
    notice = lr.Notice(
        day=dt.date(2026, 12, 20), job=WATCH, outcome="sent_then_failed", exit_code=4,
        output_tail="marking failed", will_retry=False,
    )
    lr.notify_by_email(notice, settings)
    subject, html, text = sent[0]
    assert subject == f"RainCheck problem: {WATCH} sent_then_failed for 2026-12-20"
    lowered = text.lower()
    assert "repeat" in lowered or "next day" in lowered or "tomorrow" in lowered


def test_rc24c1_c32_notices_say_email_not_digest(lr, settings, monkeypatch):
    sent = []
    monkeypatch.setattr(sendemail, "send_email", lambda subject, html, text, **kw: sent.append((subject, html, text)) or True)
    notice = lr.Notice(
        day=dt.date(2026, 12, 20), job="deals", outcome="sent_then_failed", exit_code=4,
        output_tail="x", will_retry=False,
    )
    lr.notify_by_email(notice, settings)
    assert "digest" not in sent[0][2].lower()
    assert "email" in sent[0][2].lower()


# ---------------------------------------------------------------- criterion 33


def test_rc24c1_c33_a_4096_byte_reserve_exists_while_a_watch_job_runs(lr, settings, watch_cfg):
    executor = ReserveSpy(lr, settings)
    attempt(lr, settings, dec20(19, 0), executor)
    assert executor.reserve_size[WATCH] == 4096


def test_rc26_the_one_watch_job_has_a_reserve_with_two_brands(lr, settings, monkeypatch, tmp_path):
    from rc24b_config import install_test_config

    install_test_config(monkeypatch, tmp_path, two_brand_text("777777"))
    executor = ReserveSpy(lr, settings)
    attempt(lr, settings, dec20(19, 0), executor)
    assert executor.reserve_size["watch"] == 4096


@pytest.mark.parametrize("watch_exit", [0, 1, 3, 4])
def test_rc24c1_c33_the_reserve_is_gone_after_the_job(lr, settings, watch_cfg, watch_exit):
    attempt(lr, settings, dec20(19, 0), FakeExecutor(lr, {WATCH: [watch_exit]}))
    assert _reserves(settings) == []


def test_rc24c1_c33_when_the_reserve_cannot_be_written_the_watch_job_does_not_start_and_nick_is_notified(
    lr, settings, watch_cfg
):
    stamps_dir(settings).mkdir(parents=True)
    _reserve(settings, WATCH).mkdir()  # a directory squatting on the reserve path
    executor, notifier = FakeExecutor(lr), FakeNotifier()
    code = attempt(lr, settings, dec20(19, 0), executor, notifier)
    assert WATCH not in executor.names
    assert executor.names == ["ebay", "deals"]
    assert code == 1
    assert not stamp_path(settings, DAY, WATCH).exists()
    notices = _notices_for(notifier, WATCH)
    assert len(notices) == 1
    assert notices[0].outcome == "failed"
    assert "digest" not in notices[0].output_tail.lower()
    # the folder becomes writable: the next hourly start runs the watch job once
    _reserve(settings, WATCH).rmdir()
    executor.clear()
    attempt(lr, settings, dec20(20, 0), executor, FakeNotifier())
    assert executor.names == [WATCH]


def _fail_stamp_replace(monkeypatch, suffix, *, fail_reserve_rename):
    """ENOSPC for os.replace onto a stamp ending with `suffix` (and, when asked, also from the reserve)."""
    real_replace, real_rename = os.replace, os.rename

    def guarded(real):
        def inner(src, dst, *args, **kwargs):
            if str(dst).endswith(suffix):
                from_reserve = str(src).endswith(".reserve")
                if fail_reserve_rename or not from_reserve:
                    raise OSError(errno.ENOSPC, "simulated disk full")
            return real(src, dst, *args, **kwargs)

        return inner

    monkeypatch.setattr(os, "replace", guarded(real_replace))
    monkeypatch.setattr(os, "rename", guarded(real_rename))


@pytest.mark.parametrize("watch_exit", [0, 4])
def test_rc24c1_c33_when_the_stamp_cannot_be_written_the_reserve_takes_its_place(
    lr, settings, watch_cfg, monkeypatch, watch_exit
):
    executor, notifier = FakeExecutor(lr, {WATCH: [watch_exit]}), FakeNotifier()
    with monkeypatch.context() as patch:
        _fail_stamp_replace(patch, f".{WATCH}.json", fail_reserve_rename=False)
        attempt(lr, settings, dec20(19, 0), executor, notifier)
    assert stamp_path(settings, DAY, WATCH).exists()
    assert _reserves(settings) == []
    stamp_failed = [n for n in _notices_for(notifier, WATCH) if n.outcome == "stamp_failed"]
    assert len(stamp_failed) == 1
    assert stamp_failed[0].will_retry is False
    executor.clear()
    attempt(lr, settings, dec20(20, 0), executor)
    assert WATCH not in executor.names


def test_rc24c1_c33_when_the_stamp_and_the_reserve_both_fail_the_notice_names_the_value_to_set(
    lr, settings, watch_cfg, monkeypatch
):
    executor, notifier = FakeExecutor(lr), FakeNotifier()
    with monkeypatch.context() as patch:
        _fail_stamp_replace(patch, f".{WATCH}.json", fail_reserve_rename=True)
        attempt(lr, settings, dec20(19, 0), executor, notifier)
    assert not stamp_path(settings, DAY, WATCH).exists()
    notices = [n for n in _notices_for(notifier, WATCH) if n.outcome == "stamp_failed"]
    assert len(notices) == 1
    text = notices[0].output_tail
    lowered = text.lower()
    # the exact value: an empty list means all three jobs, which would turn the old deal email back on
    assert "RAINCHECK_LOCAL_JOBS=ebay in .env" in text
    assert "RAINCHECK_LOCAL_JOBS=watch" not in text  # that advice is for the deal job only
    assert "digest" not in lowered
    assert "email" in lowered and "again" in lowered


def test_rc24c1_c33_the_stamp_failure_reserve_logic_is_per_job(lr, settings, watch_cfg, monkeypatch):
    # a failing watch stamp must not change what happens to the deal job's stamp
    executor, notifier = FakeExecutor(lr), FakeNotifier()
    with monkeypatch.context() as patch:
        _fail_stamp_replace(patch, f".{WATCH}.json", fail_reserve_rename=True)
        attempt(lr, settings, dec20(19, 0), executor, notifier)
    assert stamp_path(settings, DAY, "deals").exists()
    assert stamp_path(settings, DAY, "ebay").exists()


# ---------------------------------------------------------------- criterion 34


def test_rc24c1_c34_the_ebay_job_still_has_no_reserve(lr, settings, watch_cfg):
    executor = ReserveSpy(lr, settings)
    attempt(lr, settings, dec20(19, 0), executor)
    assert executor.reserve_size["ebay"] is None
    assert executor.reserve_size["deals"] == 4096


@pytest.mark.parametrize("deals_exit", [0, 1, 3, 4])
def test_rc24c1_c34_the_deal_jobs_outcomes_are_unchanged(lr, settings, watch_cfg, deals_exit):
    executor, notifier = FakeExecutor(lr, {"deals": [deals_exit]}), FakeNotifier()
    attempt(lr, settings, dec20(19, 0), executor, notifier)
    deals_notices = _notices_for(notifier, "deals")
    if deals_exit == 0:
        assert json.loads(stamp_path(settings, DAY, "deals").read_text(encoding="utf-8"))["outcome"] == "ok"
        assert deals_notices == []
    elif deals_exit == 4:
        assert json.loads(stamp_path(settings, DAY, "deals").read_text(encoding="utf-8"))["outcome"] == "sent_then_failed"
        assert deals_notices[0].will_retry is False
    else:
        assert not stamp_path(settings, DAY, "deals").exists()
        assert deals_notices[0].outcome == "failed"


def test_rc24c1_c34_the_deal_job_both_failed_notice_still_names_local_jobs_watch(lr, settings, watch_cfg, monkeypatch):
    executor, notifier = FakeExecutor(lr), FakeNotifier()
    with monkeypatch.context() as patch:
        _fail_stamp_replace(patch, ".deals.json", fail_reserve_rename=True)
        attempt(lr, settings, dec20(19, 0), executor, notifier)
    notices = [n for n in _notices_for(notifier, "deals") if n.outcome == "stamp_failed"]
    assert len(notices) == 1
    assert "RAINCHECK_LOCAL_JOBS=watch" in notices[0].output_tail


def test_rc24c1_c34_the_deal_job_without_a_reserve_is_still_not_started(lr, settings, watch_cfg):
    stamps_dir(settings).mkdir(parents=True)
    _reserve(settings, "deals").mkdir()
    executor, notifier = FakeExecutor(lr), FakeNotifier()
    attempt(lr, settings, dec20(19, 0), executor, notifier)
    assert "deals" not in executor.names
    assert WATCH in executor.names


# ---------------------------------------------------------------- RC-26: the time limit covers every brand


def _watch_job(lr, settings, monkeypatch, tmp_path, brands):
    from rc24b_config import config_data, install_test_config, render_toml

    data = config_data()
    for number in range(1, brands):
        data["brands"][f"brand_{number}"] = {"name": f"Brand {number}", "yahoo_brand_id": str(900000 + number)}
    install_test_config(monkeypatch, tmp_path, render_toml(data))
    jobs, problem = lr.build_jobs(settings, {"watch"})
    assert problem is None
    (job,) = jobs
    return job


@pytest.mark.parametrize("brands, seconds", [(1, 1800), (2, 1800), (4, 3600), (30, 27000)])
def test_rc26_the_watch_job_gets_15_minutes_per_brand_and_never_less_than_the_usual_limit(
    lr, settings, monkeypatch, tmp_path, brands, seconds
):
    assert _watch_job(lr, settings, monkeypatch, tmp_path, brands).timeout_seconds == seconds


def test_rc26_the_executor_uses_the_jobs_own_limit(lr, settings, monkeypatch, tmp_path):
    used = []
    monkeypatch.setattr(lr, "_wait_for_child", lambda proc, seconds, stop: (used.append(seconds), proc.wait())[0] and False)
    job = lr.Job("watch", [sys.executable, "-c", "pass"], tmp_path, timeout_seconds=3600)
    lr.make_executor(settings)(job)
    assert used == [3600]


def test_rc26_a_timeout_notice_names_the_limit_that_was_used(lr, settings, monkeypatch, tmp_path):
    from rc24b_config import config_data, install_test_config, render_toml

    data = config_data()
    for number in range(1, 4):
        data["brands"][f"brand_{number}"] = {"name": f"Brand {number}", "yahoo_brand_id": str(900000 + number)}
    install_test_config(monkeypatch, tmp_path, render_toml(data))
    timed_out = lr.JobResult(exit_code=None, timed_out=True, output_tail="")
    notifier = FakeNotifier()
    attempt(lr, settings, dec20(19, 0), FakeExecutor(lr, {"watch": [timed_out]}), notifier)
    (notice,) = _notices_for(notifier, "watch")
    assert dict(lr._notice_text(notice, settings))["Exit code"] == "timed out after 3600 seconds"
