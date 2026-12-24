"""RC-31: try a failed brand again an hour later (docs/specs/RC-31-retry-failed-brand.md), the runner's side.

The first test is the end-to-end reproduction of 2026-12-22: the real runner is started twice against a
temporary database, and Rick Owens loses its connection the first time only. The job runs in this process
through an injected execute that calls the real watch_run.main with the job's own arguments. Yahoo's pages,
the photos, and Gmail are fakes, the runner's clock is injected, and nothing sleeps or touches the network.

The other tests drive the runner with a scripted executor that writes the failed-brands file the way
watch_run.py would.
"""
import contextlib
import io
import itertools
import json
import logging
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import requests

import sendemail
from rc24b_config import install_test_config, render_toml
from rc24c1_helpers import PhotoFactory, Sender, html_facts, patch_photos, patch_sender
from rc25_helpers import *  # noqa: F401,F403
from test_rc26_one_email import KAPITAL, PAGES, RICK, UNDERCOVER, Yahoo, ids_in, page, three_brands

DAY = "2026-12-22"
# noon UTC, so the date in the subject is 2026-12-22 whatever the time zone of the machine that runs the tests
WATCH_NOW = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
NAMES = {RICK: "Rick Owens", KAPITAL: "Kapital", UNDERCOVER: "Undercover"}
RICK_ROWS = [("r1", 5, 23000), ("r2", 4, 3000), ("r3", 3, 2000), ("r4", 2, 1000)]
PROBLEM = "RainCheck problem: "


def by_bids(rows):
    """Yahoo's page is sorted by bids, and a page in another order is refused."""
    return sorted(rows, key=lambda row: -row[1])


def dec22(hour, minute=0):
    return at(2026, 12, 22, hour, minute)


def dec23(hour, minute=0):
    return at(2026, 12, 23, hour, minute)


def failed_path(settings, day=DAY):
    return stamps_dir(settings) / f"{day}.watch-failed.json"


def count_path(settings, day=DAY):
    return stamps_dir(settings) / f"{day}.watch-retry-count.json"


def retry_stamp(settings, day=DAY):
    return stamp_path(settings, day, "watch-retry")


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_failed(settings, ids, day=DAY, raw=None):
    stamps_dir(settings).mkdir(parents=True, exist_ok=True)
    text = raw if raw is not None else json.dumps({"yahoo_brand_ids": ids})
    failed_path(settings, day).write_text(text, encoding="utf-8")


def failed_file_of(job):
    argv = [str(part) for part in job.argv]
    return Path(argv[argv.index("--failed-file") + 1]) if "--failed-file" in argv else None


# ---------------------------------------------------------------- the end-to-end setup


class InProcessWatch:
    """execute(job) that calls the real watch_run.main with the job's arguments and keeps the last lines."""

    def __init__(self, lr):
        self.lr = lr
        self.jobs = []
        self.lookups = []  # the seller lookup's starts (RC-34d2), kept apart from the watch jobs
        self.outputs = []

    def __call__(self, job):
        import watch_run

        if str(job.argv[1]).endswith("seller_lookup.py"):
            # test_rc34d2_runner.py runs the real lookup; here it only has to be the last thing of a good day
            self.lookups.append(job)
            return self.lr.JobResult(exit_code=0, timed_out=False, output_tail="")
        self.jobs.append(job)
        argv = [str(part) for part in job.argv]
        assert argv[0] == sys.executable and argv[1].endswith("watch_run.py"), argv
        output = io.StringIO()
        handler = logging.StreamHandler(output)
        logging.getLogger().addHandler(handler)
        try:
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                try:
                    code = watch_run.main(argv[2:])
                except SystemExit as error:
                    code = error.code
        finally:
            logging.getLogger().removeHandler(handler)
        self.outputs.append(output.getvalue())
        tail = "\n".join(output.getvalue().splitlines()[-20:])
        return self.lr.JobResult(exit_code=code, timed_out=False, output_tail=tail)


class World:
    def __init__(self, lr, settings, yahoo, sender):
        self.lr, self.settings, self.yahoo, self.sender = lr, settings, yahoo, sender
        self.execute = InProcessWatch(lr)

    def start(self, now):
        """One hourly start of the real runner, with its real notifier and database preflight."""
        return call_main(
            self.lr, ["run"], settings=self.settings, clock=lambda: now, execute=self.execute,
            preflight=self.lr.database_preflight,
        )

    def lose(self, *brands):
        for brand in brands:
            self.yahoo.pages[brand] = requests.ConnectionError("offline")

    def recover(self, *brands):
        for brand in brands:
            self.yahoo.pages[brand] = page(RICK_ROWS if brand == RICK else PAGES[brand])

    def requests_since(self, mark):
        return self.yahoo.calls[mark:]

    @property
    def listing_emails(self):
        return [sent for sent in self.sender.calls if not sent.subject.startswith(PROBLEM)]

    @property
    def problem_emails(self):
        return [sent for sent in self.sender.calls if sent.subject.startswith(PROBLEM)]


@pytest.fixture
def world(lr, settings, monkeypatch, tmp_path):
    import db
    import watch.yahoo_source as source
    import watch_run

    install_test_config(monkeypatch, tmp_path, render_toml(three_brands()))
    monkeypatch.setenv("RAINCHECK_LOCAL_JOBS", "watch")
    monkeypatch.delenv("RAINCHECK_DRY_RUN", raising=False)
    ticks = itertools.count()
    monkeypatch.setattr(watch_run, "_utc_now", lambda: WATCH_NOW + timedelta(seconds=next(ticks)))
    yahoo = Yahoo()
    yahoo.pages[RICK] = page(RICK_ROWS)
    monkeypatch.setattr(source, "fetch_page", yahoo)
    sender = patch_sender(monkeypatch, Sender())
    patch_photos(monkeypatch, PhotoFactory())
    with contextlib.redirect_stdout(io.StringIO()):
        db.init_db()
    return World(lr, settings, yahoo, sender)


# ---------------------------------------------------------------- the reproduction of 2026-12-22 (written first)


def test_rc31_c3_c4_c6_the_next_start_recovers_the_lost_brand_and_emails_it_as_a_retry(world, settings):
    world.lose(RICK)
    assert world.start(dec22(19, 50)) == 1  # a retry is waiting
    (first,) = world.listing_emails
    assert first.subject == f"RainCheck: 4 listings with bids - {DAY}"
    assert first.text.splitlines()[0] == (
        "Rick Owens could not be checked today. RainCheck will try again within the next hours."
    )
    assert read_json(failed_path(settings)) == {"yahoo_brand_ids": [RICK]}
    assert not retry_stamp(settings).exists()
    assert len(world.execute.jobs) == 1  # the retry never starts in the same attempt
    assert world.execute.lookups == []  # no seller lookup while a brand waits (RC-34d2)

    world.recover(RICK)
    mark = len(world.yahoo.calls)
    assert world.start(dec22(20, 0)) == 0
    assert world.requests_since(mark) == [RICK]
    retry = world.listing_emails[1]
    assert retry.subject == f"RainCheck RETRY: 4 listings with bids - Rick Owens - {DAY}"
    sentence = "These brands could not be checked in today's first run: Rick Owens."
    assert retry.text.splitlines()[0] == sentence
    assert sentence in html_facts(retry.html).text
    assert ids_in(retry.text) == ["r1", "r2", "r3", "r4"]
    assert retry_stamp(settings).exists() and not failed_path(settings).exists()
    assert len(world.execute.lookups) == 1  # after the retry that read the last brand (RC-34d2)

    mark = len(world.yahoo.calls)
    assert world.start(dec22(21, 0)) == 0
    assert world.requests_since(mark) == []
    assert len(world.listing_emails) == 2
    assert len(world.execute.lookups) == 1


def test_rc31_c5_a_listing_emailed_in_the_first_run_is_not_in_the_retry_even_when_both_brands_find_it(world):
    world.yahoo.pages[KAPITAL] = page(by_bids(PAGES[KAPITAL] + [("shared", 7, 5000)]))
    world.lose(RICK)
    world.start(dec22(19, 0))
    assert "shared" in ids_in(world.listing_emails[0].text)
    world.yahoo.pages[RICK] = page(by_bids(RICK_ROWS + [("shared", 7, 5000)]))
    world.start(dec22(20, 0))
    retry = world.listing_emails[1]
    assert ids_in(retry.text) == ["r1", "r2", "r3", "r4"]
    assert retry.subject == f"RainCheck RETRY: 4 listings with bids - Rick Owens - {DAY}"


def test_rc31_c7_the_brand_that_works_is_emailed_and_only_the_other_is_tried_again(world, settings):
    world.lose(RICK, KAPITAL)
    world.start(dec22(19, 0))
    assert read_json(failed_path(settings)) == {"yahoo_brand_ids": [RICK, KAPITAL]}
    world.recover(RICK)
    mark = len(world.yahoo.calls)
    assert world.start(dec22(20, 0)) == 1
    assert world.requests_since(mark) == [RICK, KAPITAL]
    retry = world.listing_emails[1]
    assert retry.subject == f"RainCheck RETRY: 4 listings with bids - Rick Owens - {DAY}"
    assert retry.text.splitlines()[0] == "These brands could not be checked in today's first run: Rick Owens."
    assert "Kapital still could not be checked." in retry.text
    assert "Kapital still could not be checked." in html_facts(retry.html).text
    assert "will try again" not in retry.text
    assert read_json(failed_path(settings)) == {"yahoo_brand_ids": [KAPITAL]}
    assert not retry_stamp(settings).exists()
    assert len(world.problem_emails) == 1  # only the first run's notice

    world.recover(KAPITAL)
    mark = len(world.yahoo.calls)
    assert world.start(dec22(21, 0)) == 0
    assert world.requests_since(mark) == [KAPITAL]
    assert world.listing_emails[2].subject == f"RainCheck RETRY: 2 listings with bids - Kapital - {DAY}"
    assert retry_stamp(settings).exists()


def test_rc31_c4_two_brands_that_work_in_one_retry_are_both_named_in_config_order(world):
    world.lose(RICK, KAPITAL)
    world.start(dec22(19, 0))
    world.recover(RICK, KAPITAL)
    world.start(dec22(20, 0))
    retry = world.listing_emails[1]
    assert retry.subject == f"RainCheck RETRY: 6 listings with bids - Rick Owens, Kapital - {DAY}"
    first_line = retry.text.splitlines()[0]
    assert first_line.startswith("These brands could not be checked in today's first run: ")
    assert first_line.index("Rick Owens") < first_line.index("Kapital")


def test_rc31_c8_c9_after_three_failed_retries_one_notice_names_the_brand_and_nothing_more_is_tried(world, settings):
    world.lose(RICK)
    world.start(dec22(19, 0))
    for retry_number, hour in enumerate((20, 21), 1):
        mark = len(world.yahoo.calls)
        assert world.start(dec22(hour)) == 1
        assert world.requests_since(mark) == [RICK]
        assert len(world.listing_emails) == 1
        assert not retry_stamp(settings).exists()
        assert len(world.problem_emails) == 1, "a failed retry sends no notice of its own"
        assert read_json(count_path(settings)) == {"count": retry_number}
        assert read_json(failed_path(settings)) == {"yahoo_brand_ids": [RICK]}
    mark = len(world.yahoo.calls)
    world.start(dec22(22))
    assert world.requests_since(mark) == [RICK]
    assert read_json(retry_stamp(settings))["outcome"] == "gave_up"
    assert len(world.problem_emails) == 2
    gave_up = world.problem_emails[1]
    assert gave_up.subject == f"RainCheck problem: watch-retry gave_up for {DAY}"
    assert "Rick Owens" in gave_up.text and "Will retry today: no" in gave_up.text

    mark = len(world.yahoo.calls)
    assert world.start(dec22(23)) == 0
    assert world.requests_since(mark) == []
    assert len(world.sender.calls) == 3


def test_rc31_c10_a_retry_that_finds_nothing_new_sends_the_short_email(world, settings):
    world.lose(RICK)
    world.start(dec22(19, 0))
    world.yahoo.pages[RICK] = page([])
    assert world.start(dec22(20, 0)) == 0
    assert world.listing_emails[1].subject == f"RainCheck RETRY: nothing new with bids - Rick Owens - {DAY}"
    assert len(world.listing_emails) == 2
    assert retry_stamp(settings).exists()


def test_rc31_c14_the_first_runs_problem_notice_says_it_will_retry(world):
    world.lose(RICK)
    world.start(dec22(19, 0))
    (notice,) = world.problem_emails
    assert notice.subject == f"RainCheck problem: watch finished_with_errors for {DAY}"
    assert "Will retry today: yes, at the next hourly start" in notice.text


def test_rc31_c13_when_the_file_cannot_be_written_the_watch_stamp_is_written_and_the_notice_says_so(
    world, settings, monkeypatch
):
    def refuse(real):
        def inner(src, dst, *args, **kwargs):
            if str(dst).endswith(".watch-failed.json"):
                raise OSError(28, "simulated disk full")
            return real(src, dst, *args, **kwargs)

        return inner

    monkeypatch.setattr(os, "replace", refuse(os.replace))
    monkeypatch.setattr(os, "rename", refuse(os.rename))
    world.lose(RICK)
    assert world.start(dec22(19, 0)) == 0  # nothing is left waiting
    assert not failed_path(settings).exists()
    assert read_json(stamp_path(settings, DAY, "watch"))["exit_code"] == 3
    (notice,) = world.problem_emails
    assert re.search(r"not be retried|not be tried again", notice.text), notice.text
    assert "Will retry today: no" in notice.text
    assert re.search(r"not be retried|not be tried again", read_log(settings) + world.execute.outputs[0])

    mark = len(world.yahoo.calls)
    world.start(dec22(20, 0))
    assert world.requests_since(mark) == []
    assert len(world.listing_emails) == 1


def test_rc31_c11_a_retry_sent_but_not_recorded_is_not_repeated_for_the_brand_that_worked(
    world, settings, monkeypatch
):
    import db

    world.lose(RICK)
    world.start(dec22(19, 0))
    world.recover(RICK)

    real = db.recording_watch_emails

    @contextlib.contextmanager
    def commit_fails(marks, when):
        with real(marks, when):
            yield
            raise RuntimeError("commit failed")

    monkeypatch.setattr(db, "recording_watch_emails", commit_fails)
    world.start(dec22(20, 0))
    assert world.listing_emails[1].subject.startswith("RainCheck RETRY: 4 listings with bids - Rick Owens")
    assert retry_stamp(settings).exists()
    assert world.problem_emails[-1].subject == f"RainCheck problem: watch-retry sent_then_failed for {DAY}"
    mark = len(world.yahoo.calls)
    world.start(dec22(21, 0))
    assert world.requests_since(mark) == []
    assert len(world.listing_emails) == 2


def test_rc31_c8_when_every_brand_fails_in_the_first_run_the_whole_run_is_repeated_with_a_normal_subject(
    world, settings
):
    world.lose(RICK, KAPITAL, UNDERCOVER)
    assert world.start(dec22(19, 0)) == 1
    assert world.listing_emails == [] and not failed_path(settings).exists()
    world.recover(RICK, KAPITAL, UNDERCOVER)
    mark = len(world.yahoo.calls)
    assert world.start(dec22(20, 0)) == 0
    assert world.requests_since(mark) == [RICK, KAPITAL, UNDERCOVER]
    (sent,) = world.listing_emails
    assert sent.subject == f"RainCheck: 8 listings with bids - {DAY}"
    assert not retry_stamp(settings).exists() and not count_path(settings).exists()


def test_rc31_c17_a_day_without_failures_is_as_before(world, settings):
    assert world.start(dec22(19, 0)) == 0
    assert world.yahoo.calls == [RICK, KAPITAL, UNDERCOVER]
    (sent,) = world.sender.calls
    assert sent.subject == f"RainCheck: 8 listings with bids - {DAY}"
    assert "could not be checked" not in sent.text and "try again" not in sent.text
    assert stamp_files(settings) == [f"{DAY}.watch.json"]
    assert world.start(dec22(20, 0)) == 0
    assert len(world.yahoo.calls) == 3 and len(world.sender.calls) == 1


def test_rc31_c14_a_first_run_with_no_later_start_before_midnight_makes_no_promise(world, settings):
    world.lose(RICK)
    assert world.start(dec22(23, 0)) == 0
    assert "--failed-file" not in [str(part) for part in world.execute.jobs[0].argv]
    assert world.listing_emails[0].text.splitlines()[0] == "Rick Owens could not be checked today."
    assert not failed_path(settings).exists()
    assert "Will retry today: no" in world.problem_emails[0].text


# ---------------------------------------------------------------- the runner alone, with a scripted job


KEEP = object()  # the job leaves the file as it is


class Scripted:
    """execute(job) that treats the failed-brands file as watch_run.py would.

    `first` and each entry of `retries` is (exit code, the brand IDs left, or [] for none, or KEEP).
    """

    def __init__(self, lr, settings, first=(3, [RICK]), retries=((1, KEEP),)):
        self.lr, self.settings = lr, settings
        self.first, self.retries = first, list(retries)
        self.jobs = []
        self.seen = []  # per call: (file contents before the job, count file contents before the job)

    def __call__(self, job):
        self.jobs.append(job)
        before = lambda path: path.read_text(encoding="utf-8") if path.is_file() else None
        self.seen.append((before(failed_path(self.settings)), before(count_path(self.settings))))
        if job.name == "watch":
            step = self.first
        elif job.name == "watch-retry":
            step = self.retries.pop(0) if len(self.retries) > 1 else self.retries[0]
        else:
            return self.lr.JobResult(exit_code=0, timed_out=False, output_tail="")
        if isinstance(step, self.lr.JobResult):
            return step
        code, left = step
        path = failed_file_of(job)
        if path is not None and left is not KEEP:
            if left:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({"yahoo_brand_ids": left}), encoding="utf-8")
            else:
                path.unlink(missing_ok=True)
        return self.lr.JobResult(exit_code=code, timed_out=False, output_tail="")

    @property
    def names(self):
        return [job.name for job in self.jobs]


@pytest.fixture
def cfg(monkeypatch, tmp_path):
    install_test_config(monkeypatch, tmp_path, render_toml(three_brands()))
    monkeypatch.setenv("RAINCHECK_LOCAL_JOBS", "watch")


def notices_of(notifier, job):
    return [notice for notice in notifier.notices if notice.job == job]


def test_rc31_c3_the_retry_job_has_the_pinned_command_and_does_not_start_with_the_first_run(lr, settings, cfg):
    execute = Scripted(lr, settings, retries=[(0, [])])
    assert attempt(lr, settings, dec22(19), execute) == 1
    assert execute.names == ["watch"]
    watch_argv = [str(part) for part in execute.jobs[0].argv]
    assert without_website_day(watch_argv, DAY)[2:] == ["--all-brands", "--email", "--failed-file", str(failed_path(settings))]

    assert attempt(lr, settings, dec22(20), execute) == 0
    assert execute.names == ["watch", "watch-retry"]
    job = execute.jobs[1]
    assert without_website_day(job.argv, DAY) == [
        sys.executable, str(settings.repo_root / "src" / "watch_run.py"), "--all-brands", "--email",
        "--retry", "--failed-file", str(failed_path(settings)),
    ]
    assert str(job.cwd) == str(settings.repo_root)


def test_rc31_c6_a_retry_that_worked_is_stamped_and_the_next_start_runs_nothing(lr, settings, cfg):
    execute, notifier = Scripted(lr, settings, retries=[(0, [])]), FakeNotifier()
    attempt(lr, settings, dec22(19), execute, notifier)
    attempt(lr, settings, dec22(20), execute, notifier)
    assert read_json(retry_stamp(settings))["outcome"] == "ok"
    assert attempt(lr, settings, dec22(21), execute, notifier) == 0
    assert execute.names == ["watch", "watch-retry"]
    assert notices_of(notifier, "watch-retry") == []


def test_rc31_c9_the_retry_is_counted_before_it_starts(lr, settings, cfg):
    execute = Scripted(lr, settings)
    for hour in (19, 20, 21, 22):
        attempt(lr, settings, dec22(hour), execute)
    assert [json.loads(count) for _, count in execute.seen[1:]] == [{"count": 1}, {"count": 2}, {"count": 3}]


@pytest.mark.parametrize("failure", ["raises", "timeout"])
def test_rc31_c9_a_retry_that_crashes_or_times_out_still_counts(lr, settings, cfg, failure):
    execute, notifier = Scripted(lr, settings), FakeNotifier()
    if failure == "timeout":
        execute.retries = [timed_out_result(lr)]

    def run(job):
        result = execute(job)
        if failure == "raises" and job.name == "watch-retry":
            raise RuntimeError("crash")
        return result

    for hour in (19, 20, 21):
        attempt(lr, settings, dec22(hour), run, notifier)
        assert notices_of(notifier, "watch-retry") == []
    for hour in (22, 23):
        attempt(lr, settings, dec22(hour), run, notifier)
    assert execute.names == ["watch"] + ["watch-retry"] * 3
    (notice,) = notices_of(notifier, "watch-retry")
    assert notice.outcome == "gave_up" and notice.will_retry is False
    assert "Rick Owens" in notice.output_tail


def test_rc31_c9_the_giving_up_notice_names_only_the_brands_still_missed(lr, settings, cfg):
    execute = Scripted(lr, settings, first=(3, [RICK, KAPITAL]), retries=[(3, [KAPITAL]), (1, KEEP)])
    notifier = FakeNotifier()
    for hour in (19, 20, 21, 22, 23):
        attempt(lr, settings, dec22(hour), execute, notifier)
    assert execute.names == ["watch"] + ["watch-retry"] * 3
    (notice,) = notices_of(notifier, "watch-retry")
    assert notice.outcome == "gave_up"
    assert "Kapital" in notice.output_tail and "Rick Owens" not in notice.output_tail
    assert read_json(retry_stamp(settings))["outcome"] == "gave_up"


def test_rc31_c9_it_gives_up_early_when_no_other_start_fits_before_midnight(lr, settings, cfg):
    execute, notifier = Scripted(lr, settings), FakeNotifier()
    attempt(lr, settings, dec22(22), execute, notifier)
    assert failed_file_of(execute.jobs[0]) == failed_path(settings)
    attempt(lr, settings, dec22(23), execute, notifier)
    assert execute.names == ["watch", "watch-retry"]
    (notice,) = notices_of(notifier, "watch-retry")
    assert notice.outcome == "gave_up"
    assert read_json(retry_stamp(settings))["outcome"] == "gave_up"


@pytest.mark.parametrize("code", [0, 3])
def test_rc31_c11_a_sent_retry_whose_file_did_not_change_is_stamped_and_reported(lr, settings, cfg, code):
    execute, notifier = Scripted(lr, settings, retries=[(code, KEEP)]), FakeNotifier()
    attempt(lr, settings, dec22(19), execute, notifier)
    attempt(lr, settings, dec22(20), execute, notifier)
    assert retry_stamp(settings).exists()
    assert len(notices_of(notifier, "watch-retry")) == 1
    attempt(lr, settings, dec22(21), execute, notifier)
    assert execute.names == ["watch", "watch-retry"]


def test_rc31_c11_an_exit_4_retry_is_stamped_and_not_run_again(lr, settings, cfg):
    execute, notifier = Scripted(lr, settings, retries=[(4, [])]), FakeNotifier()
    for hour in (19, 20, 21):
        attempt(lr, settings, dec22(hour), execute, notifier)
    assert execute.names == ["watch", "watch-retry"]
    assert read_json(retry_stamp(settings))["outcome"] == "sent_then_failed"
    (notice,) = notices_of(notifier, "watch-retry")
    assert notice.outcome == "sent_then_failed" and notice.will_retry is False


def test_rc31_c11_an_exit_4_retry_with_a_brand_left_tries_only_that_brand_again(lr, settings, cfg):
    execute, notifier = Scripted(lr, settings, first=(3, [RICK, KAPITAL]), retries=[(4, [KAPITAL]), (0, [])]), FakeNotifier()
    assert attempt(lr, settings, dec22(19), execute, notifier) == 1
    assert attempt(lr, settings, dec22(20), execute, notifier) == 1
    assert not retry_stamp(settings).exists()
    (notice,) = notices_of(notifier, "watch-retry")
    assert (notice.outcome, notice.will_retry) == ("sent_then_failed", True)
    assert attempt(lr, settings, dec22(21), execute, notifier) == 0
    assert execute.names == ["watch", "watch-retry", "watch-retry"]
    assert retry_stamp(settings).exists()
    assert len(notices_of(notifier, "watch-retry")) == 1


def test_rc31_c13_the_retry_has_its_stamp_space_reserved(lr, settings, cfg):
    scripted, seen = Scripted(lr, settings), {}

    def execute(job):
        seen[job.name] = (stamps_dir(settings) / f"{DAY}.{job.name}.reserve").exists()
        return scripted(job)

    attempt(lr, settings, dec22(19), execute)
    attempt(lr, settings, dec22(20), execute)
    assert seen == {"watch": True, "watch-retry": True}
    assert not list(stamps_dir(settings).glob("*.reserve"))


def test_rc31_c12_no_retry_when_the_watch_job_is_no_longer_selected(lr, settings, cfg, monkeypatch):
    execute, notifier = Scripted(lr, settings), FakeNotifier()
    attempt(lr, settings, dec22(19), execute, notifier)
    monkeypatch.setenv("RAINCHECK_LOCAL_JOBS", "ebay")
    write_stamp(settings, DAY, "ebay")
    assert attempt(lr, settings, dec22(20), execute, notifier) == 0
    assert execute.names == ["watch"]


def test_rc31_c9_a_retry_that_leaves_no_brand_but_had_another_problem_sends_the_usual_notice(lr, settings, cfg):
    execute, notifier = Scripted(lr, settings, retries=[(3, [])]), FakeNotifier()
    attempt(lr, settings, dec22(19), execute, notifier)
    attempt(lr, settings, dec22(20), execute, notifier)
    (notice,) = notices_of(notifier, "watch-retry")
    assert notice.outcome == "finished_with_errors" and notice.will_retry is False
    assert retry_stamp(settings).exists()


@pytest.mark.parametrize("left", [[], None], ids=["empty-list", "zero-bytes"])
def test_rc31_c12_an_empty_file_is_ignored(lr, settings, cfg, left):
    write_stamp(settings, DAY, "watch")
    write_failed(settings, left, raw="" if left is None else None)
    execute, notifier = Scripted(lr, settings), FakeNotifier()
    assert attempt(lr, settings, dec22(20), execute, notifier) == 0
    assert execute.names == [] and notifier.notices == []


def test_rc31_c12_a_brand_that_left_the_config_is_ignored(lr, settings, cfg):
    write_stamp(settings, DAY, "watch")
    write_failed(settings, ["999999"])
    execute = Scripted(lr, settings)
    assert attempt(lr, settings, dec22(20), execute) == 0
    assert execute.names == []


def test_rc31_c12_an_unknown_brand_beside_a_known_one_does_not_block_the_retry(lr, settings, cfg):
    write_stamp(settings, DAY, "watch")
    write_failed(settings, ["999999", RICK])
    execute = Scripted(lr, settings, retries=[(0, [])])
    attempt(lr, settings, dec22(20), execute)
    assert execute.names == ["watch-retry"]


def test_rc31_c12_yesterdays_file_is_ignored(lr, settings, cfg):
    write_failed(settings, [RICK], day="2026-12-21")
    execute = Scripted(lr, settings, first=(0, []))
    attempt(lr, settings, dec22(19), execute)
    attempt(lr, settings, dec22(20), execute)
    assert execute.names == ["watch"]
    assert failed_file_of(execute.jobs[0]) == failed_path(settings)


def test_rc31_c12_the_next_day_runs_every_brand_and_drops_the_old_retry(lr, settings, cfg):
    execute = Scripted(lr, settings)
    attempt(lr, settings, dec22(19), execute)
    attempt(lr, settings, dec23(19), execute)
    assert execute.names == ["watch", "watch"]


@pytest.mark.parametrize("raw", ["not json {", "[]", '{"yahoo_brand_ids": "103538"}', '{"yahoo_brand_ids": [103538]}'])
def test_rc31_c12_a_damaged_file_is_logged_and_not_retried(lr, settings, cfg, raw):
    write_stamp(settings, DAY, "watch")
    write_failed(settings, None, raw=raw)
    execute = Scripted(lr, settings)
    attempt(lr, settings, dec22(20), execute)
    assert execute.names == []
    assert re.search(r"watch-failed|retr", read_log(settings)), read_log(settings)


def test_rc31_c9_an_old_file_of_the_same_day_is_removed_before_the_first_run(lr, settings, cfg):
    write_failed(settings, [KAPITAL])  # an earlier attempt left it, and the watch job has no stamp
    execute = Scripted(lr, settings, first=(0, []))
    attempt(lr, settings, dec22(19), execute)
    assert execute.names == ["watch"]
    assert execute.seen[0][0] is None


@pytest.mark.parametrize("raw", ["not json", "[]", '{"count": "one"}'])
def test_rc31_c9_a_damaged_counter_counts_as_used_up(lr, settings, cfg, raw):
    execute, notifier = Scripted(lr, settings), FakeNotifier()
    attempt(lr, settings, dec22(19), execute, notifier)
    count_path(settings).write_text(raw, encoding="utf-8")
    attempt(lr, settings, dec22(20), execute, notifier)
    attempt(lr, settings, dec22(21), execute, notifier)
    assert execute.names == ["watch"]
    (notice,) = notices_of(notifier, "watch-retry")
    assert (notice.outcome, notice.will_retry) == ("gave_up", False) and "Rick Owens" in notice.output_tail
    assert read_json(retry_stamp(settings))["outcome"] == "gave_up"
    assert re.search(r"watch-retry", read_log(settings))


def test_rc31_c9_when_the_counter_cannot_be_saved_the_retry_does_not_run_and_a_notice_says_so(
    lr, settings, cfg, monkeypatch, tmp_path
):
    execute, notifier = Scripted(lr, settings), FakeNotifier()
    attempt(lr, settings, dec22(19), execute, notifier)
    # a link into a folder that does not exist: reading finds nothing, and a direct write fails
    count_path(settings).symlink_to(tmp_path / "no-such-folder" / "count.json")

    def refuse(real):
        def inner(src, dst, *args, **kwargs):
            if str(dst).endswith(".watch-retry-count.json"):
                raise OSError(28, "simulated disk full")
            return real(src, dst, *args, **kwargs)

        return inner

    monkeypatch.setattr(os, "replace", refuse(os.replace))
    monkeypatch.setattr(os, "rename", refuse(os.rename))
    assert attempt(lr, settings, dec22(20), execute, notifier) == 1
    assert execute.names == ["watch"]
    assert len(notices_of(notifier, "watch-retry")) == 1


def test_rc31_c3_the_retrys_time_limit_is_computed_from_the_brands_it_checks(lr, settings, monkeypatch, tmp_path):
    data = three_brands()
    data["brands"]["kapital"]["name_searches"] = ["kapital", "kapital two", "kapital three"]
    install_test_config(monkeypatch, tmp_path, render_toml(data))
    monkeypatch.setenv("RAINCHECK_LOCAL_JOBS", "watch")
    for brand, seconds in ((KAPITAL, 3600), (RICK, 1800)):
        day = {KAPITAL: 22, RICK: 23}[brand]
        execute = Scripted(lr, settings, first=(3, [brand]), retries=[(0, [])])
        attempt(lr, settings, at(2026, 12, day, 19), execute)
        attempt(lr, settings, at(2026, 12, day, 20), execute)
        assert execute.names == ["watch", "watch-retry"]
        assert execute.jobs[1].timeout_seconds == seconds


@pytest.mark.parametrize("first", [(3, []), (0, [])], ids=["gate-error-only", "clean"])
def test_rc31_c14_without_a_failed_brand_the_notice_promises_no_retry_and_no_retry_runs(lr, settings, cfg, first):
    execute, notifier = Scripted(lr, settings, first=first), FakeNotifier()
    assert attempt(lr, settings, dec22(19), execute, notifier) == 0
    assert attempt(lr, settings, dec22(20), execute, notifier) == 0
    assert execute.names == ["watch"]
    assert all(notice.will_retry is False for notice in notifier.notices)


def test_rc31_c14_the_first_runs_notice_has_will_retry_set(lr, settings, cfg):
    notifier = FakeNotifier()
    attempt(lr, settings, dec22(19), Scripted(lr, settings), notifier)
    (notice,) = notices_of(notifier, "watch")
    assert notice.outcome == "finished_with_errors" and notice.will_retry is True


# ---------------------------------------------------------------- status


def status(lr, settings, capsys, hour):
    assert call_main(lr, ["status"], settings=settings, clock=lambda: dec22(hour, 30)) == 0
    return capsys.readouterr().out.splitlines()


def test_rc31_c15_status_shows_a_waiting_retry_with_the_brands_by_name(lr, settings, cfg, capsys):
    write_stamp(settings, DAY, "watch", outcome="finished_with_errors", exit_code=3)
    write_failed(settings, [RICK])
    assert "watch-retry: pending (Rick Owens)" in status(lr, settings, capsys, 19)
    write_failed(settings, [RICK, KAPITAL])
    assert "watch-retry: pending (Rick Owens, Kapital)" in status(lr, settings, capsys, 19)


@pytest.mark.parametrize("retries, outcome", [([(0, [])], "ok"), ([(1, KEEP)], "gave_up")])
def test_rc31_c15_status_shows_a_finished_retry_as_done(lr, settings, cfg, capsys, retries, outcome):
    execute = Scripted(lr, settings, retries=retries)
    for hour in (19, 20, 21, 22):
        attempt(lr, settings, dec22(hour), execute)
    capsys.readouterr()
    (line,) = [line for line in status(lr, settings, capsys, 22) if line.startswith("watch-retry")]
    assert line.startswith(f"watch-retry: done {outcome} at ")


def test_rc31_c15_status_has_no_retry_line_on_a_day_without_failures(lr, settings, cfg, capsys):
    write_stamp(settings, DAY, "watch")
    write_failed(settings, [RICK], day="2026-12-21")
    assert not [line for line in status(lr, settings, capsys, 19) if "watch-retry" in line]


# ---------------------------------------------------------------- added after the review


def test_rc31_c9_a_retry_that_sleeps_past_midnight_gives_up_with_a_notice(lr, settings, cfg, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(lr, "_elapsed_seconds", lambda: clock[0])
    scripted, notifier = Scripted(lr, settings), FakeNotifier()

    def execute(job):
        if job.name == "watch-retry":
            clock[0] += 2.5 * 3600
        return scripted(job)

    attempt(lr, settings, dec22(19), execute, notifier)
    attempt(lr, settings, dec22(22), execute, notifier)
    (notice,) = notices_of(notifier, "watch-retry")
    assert notice.outcome == "gave_up" and "Rick Owens" in notice.output_tail
    assert read_json(retry_stamp(settings))["outcome"] == "gave_up"


@pytest.mark.skipif(sys.platform != "darwin", reason="only macOS has this clock difference")
def test_rc31_the_elapsed_clock_counts_sleep(lr):
    import time

    assert lr._elapsed_seconds() >= time.monotonic() - 1
    assert abs(lr._elapsed_seconds() - time.clock_gettime(time.CLOCK_MONOTONIC)) < 1


def test_rc31_c14_a_first_run_that_outlasts_the_last_start_gives_up_with_one_notice(
    lr, settings, cfg, monkeypatch, capsys
):
    clock = [0.0]
    monkeypatch.setattr(lr, "_elapsed_seconds", lambda: clock[0])
    scripted, notifier = Scripted(lr, settings), FakeNotifier()

    def execute(job):
        clock[0] += 15 * 60
        return scripted(job)

    assert attempt(lr, settings, dec22(22, 50), execute, notifier) == 0
    (notice,) = notifier.notices
    assert (notice.job, notice.will_retry) == ("watch", False)
    assert read_json(retry_stamp(settings))["outcome"] == "gave_up"
    assert not any("pending" in line for line in status(lr, settings, capsys, 23) if "retry" in line)


def test_rc31_c9_a_watch_run_repeated_by_hand_gets_fresh_retries(lr, settings, cfg):
    execute, notifier = Scripted(lr, settings, retries=[(0, [])]), FakeNotifier()
    attempt(lr, settings, dec22(19), execute, notifier)
    attempt(lr, settings, dec22(20), execute, notifier)
    stamp_path(settings, DAY, "watch").unlink()
    assert attempt(lr, settings, dec22(21), execute, notifier) == 1
    assert not retry_stamp(settings).exists() and not count_path(settings).exists()
    assert notifier.notices[-1].will_retry is True
    attempt(lr, settings, dec22(22), execute, notifier)
    assert execute.names == ["watch", "watch-retry"] * 2


def test_rc31_c12_a_config_broken_during_a_retry_does_not_end_the_retries(lr, settings, cfg, monkeypatch):
    from watch import config as watch_config

    scripted = Scripted(lr, settings, first=(3, [RICK, KAPITAL]), retries=[(3, [KAPITAL]), (0, [])])
    real, broken = watch_config.load_watch_config, [False]

    def load(*args, **kwargs):
        if broken[0]:
            raise watch_config.WatchConfigError("broken")
        return real(*args, **kwargs)

    monkeypatch.setattr(watch_config, "load_watch_config", load)

    def execute(job):
        broken[0] = len(scripted.jobs) == 1  # the first retry
        return scripted(job)

    attempt(lr, settings, dec22(19), execute)
    attempt(lr, settings, dec22(20), execute)
    assert not retry_stamp(settings).exists()
    broken[0] = False
    attempt(lr, settings, dec22(21), execute)
    assert scripted.names == ["watch", "watch-retry", "watch-retry"]


def test_rc31_c9_a_stop_during_the_last_retry_does_not_give_up(lr, settings, cfg):
    import signal

    scripted, notifier = Scripted(lr, settings), FakeNotifier()
    for hour in (19, 20, 21):
        attempt(lr, settings, dec22(hour), scripted, notifier)
    stop = lr.StopRequest()

    def execute(job):
        stop.handler(signal.SIGTERM, None)
        return scripted(job)

    lr.run_attempt(
        now=dec22(22), settings=settings, execute=execute, notify=notifier, preflight=no_preflight_problem, stop=stop
    )
    assert not retry_stamp(settings).exists()
    assert notices_of(notifier, "watch-retry") == []
    attempt(lr, settings, dec22(23), scripted, notifier)
    assert scripted.names == ["watch"] + ["watch-retry"] * 3  # no fourth try
    assert [notice.outcome for notice in notices_of(notifier, "watch-retry")] == ["gave_up"]


def test_rc31_c11_exit_4_on_the_last_retry_with_a_brand_left_sends_both_notices(lr, settings, cfg):
    execute = Scripted(lr, settings, first=(3, [RICK, KAPITAL]), retries=[(4, [KAPITAL])])
    notifier = FakeNotifier()
    attempt(lr, settings, dec22(22), execute, notifier)
    attempt(lr, settings, dec22(23), execute, notifier)
    found = [(notice.outcome, notice.will_retry) for notice in notices_of(notifier, "watch-retry")]
    assert found == [("sent_then_failed", False), ("gave_up", False)]


def test_rc31_c11_exit_4_with_an_unchanged_file_is_reported_as_unrecorded(lr, settings, cfg):
    execute, notifier = Scripted(lr, settings, retries=[(4, KEEP)]), FakeNotifier()
    attempt(lr, settings, dec22(19), execute, notifier)
    attempt(lr, settings, dec22(20), execute, notifier)
    assert [notice.outcome for notice in notices_of(notifier, "watch-retry")] == ["sent_then_failed"]
    assert retry_stamp(settings).exists()


def test_rc31_c6_a_failed_retry_with_no_brand_left_is_not_stamped(lr, settings, cfg):
    execute, notifier = Scripted(lr, settings, retries=[(1, [])]), FakeNotifier()
    attempt(lr, settings, dec22(19), execute, notifier)
    attempt(lr, settings, dec22(20), execute, notifier)
    assert not retry_stamp(settings).exists()
    assert [notice.outcome for notice in notices_of(notifier, "watch-retry")] == ["failed"]


def test_rc31_c14_another_jobs_notice_does_not_promise_a_brand_retry(lr, settings, cfg, monkeypatch):
    monkeypatch.setenv("RAINCHECK_LOCAL_JOBS", "deals,watch")
    write_stamp(settings, DAY, "watch")
    write_failed(settings, [RICK])
    scripted, notifier = Scripted(lr, settings), FakeNotifier()

    def execute(job):
        if job.name == "deals":
            return lr.JobResult(exit_code=4, timed_out=False, output_tail="")
        return scripted(job)

    attempt(lr, settings, dec22(20), execute, notifier)
    (notice,) = notices_of(notifier, "deals")
    assert notice.will_retry is False


def test_rc31_c13_a_give_up_whose_stamp_cannot_be_saved_does_not_claim_an_email_was_sent(
    lr, settings, cfg, monkeypatch
):
    execute, notifier = Scripted(lr, settings), FakeNotifier()
    attempt(lr, settings, dec22(22), execute, notifier)
    real = os.replace

    def refuse(src, dst, *args, **kwargs):
        if str(dst).endswith(".watch-retry.json"):
            raise OSError(28, "simulated disk full")
        return real(src, dst, *args, **kwargs)

    monkeypatch.setattr(os, "replace", refuse)
    attempt(lr, settings, dec22(23), execute, notifier)
    outcomes = {notice.outcome: notice.output_tail for notice in notices_of(notifier, "watch-retry")}
    assert set(outcomes) == {"stamp_failed", "gave_up"}
    assert "email was sent" not in outcomes["stamp_failed"]


@pytest.mark.parametrize("left,will_retry", [([RICK], True), ([], False)])
def test_rc31_c14_a_renamed_watch_stamp_still_announces_the_brand_retry(
    lr, settings, cfg, monkeypatch, left, will_retry
):
    execute, notifier = Scripted(lr, settings, first=(3, left)), FakeNotifier()

    def refuse(*args, **kwargs):
        raise OSError(28, "simulated disk full")

    monkeypatch.setattr(lr, "_write_stamp", refuse)  # the reserve can still be renamed into place
    attempt(lr, settings, dec22(19), execute, notifier)
    (notice,) = notifier.notices
    assert (notice.job, notice.outcome, notice.will_retry) == ("watch", "stamp_failed", will_retry)
    assert ("Rick Owens" in notice.output_tail) is will_retry
    attempt(lr, settings, dec22(20), execute, notifier)
    assert ("watch-retry" in execute.names) is will_retry
