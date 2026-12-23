"""RC-34c: yahoo.lock between the runner and an update (docs/specs/RC-34-website.md, criterion 29).

Real file locks.  The 10-minute limit is shortened, and nothing waits longer than the test makes it.
"""
import contextlib
import io
import os
import shutil
import signal
import subprocess
import threading
import time

import pytest

import db
from rc24c1_helpers import NOW
from rc25_helpers import FakeExecutor, FakeNotifier, attempt, lr, no_preflight_problem, settings, stamps_dir  # noqa: F401
from rc34_helpers import default_pages, item, listing_rows, page_of, state
from rc34c_helpers import *  # noqa: F401,F403
from test_rc26_one_email import KAPITAL, RICK
from test_rc31_runner import cfg, dec22, world  # noqa: F401  (cfg and world are fixtures)

DAY21, DAY22 = "2026-12-21", "2026-12-22"


def shorten_the_wait(lr, monkeypatch, seconds):
    monkeypatch.setattr(lr, "YAHOO_LOCK_WAIT_SECONDS", seconds, raising=False)


def in_thread(work, timeout=15):
    """Run `work` and fail, instead of hanging, when it never returns."""
    result, errors = [], []

    def run():
        try:
            result.append(work())
        except BaseException as error:  # handed to the test below
            errors.append(error)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(timeout)
    assert not thread.is_alive(), "it is still waiting"
    if errors:
        raise errors[0]
    return result[0]


class LockWatching(FakeExecutor):
    """Notes for each job whether yahoo.lock was free while it ran."""

    def __init__(self, lr, settings, script=None):
        super().__init__(lr, script)
        self.settings, self.free = settings, {}

    def __call__(self, job):
        self.free[job.name] = lock_is_free(self.settings.state_dir)
        return super().__call__(job)


def test_rc34_c29_the_runner_waits_at_most_10_minutes(lr):
    assert lr.YAHOO_LOCK_WAIT_SECONDS == 600


def test_rc34_c29_the_runner_holds_the_lock_around_its_yahoo_jobs_and_lets_it_go(lr, settings, cfg, monkeypatch):
    monkeypatch.setenv("RAINCHECK_LOCAL_JOBS", "ebay,deals,watch")
    execute = LockWatching(lr, settings)
    attempt(lr, settings, dec22(19), execute)
    assert execute.free == {"ebay": True, "deals": False, "watch": False}
    assert lock_is_free(settings.state_dir)


def test_rc34_c29_the_runner_holds_the_lock_around_a_retry(lr, settings, cfg, monkeypatch):
    monkeypatch.setenv("RAINCHECK_LOCAL_JOBS", "watch")
    write_stamp(settings.state_dir, DAY22)
    write_waiting(settings.state_dir, DAY22, "103538")
    execute = LockWatching(lr, settings)
    attempt(lr, settings, dec22(20), execute)
    assert execute.free == {"watch-retry": False}
    assert lock_is_free(settings.state_dir)


def test_rc34_c29_the_lock_is_free_again_after_a_job_that_fails(lr, settings, cfg, monkeypatch):
    monkeypatch.setenv("RAINCHECK_LOCAL_JOBS", "watch")
    execute = LockWatching(lr, settings, {"watch": [RuntimeError("made-up")]})
    attempt(lr, settings, dec22(19), execute)
    assert execute.free == {"watch": False}
    assert lock_is_free(settings.state_dir)


def test_rc34_c29_the_runner_waits_for_an_update_and_then_runs_the_job_in_the_same_start(lr, settings, cfg, monkeypatch):
    monkeypatch.setenv("RAINCHECK_LOCAL_JOBS", "watch")
    shorten_the_wait(lr, monkeypatch, 30)
    held_when_started = []

    with held_lock(settings.state_dir) as release:
        def execute(job):
            held_when_started.append(not release.done.is_set())
            return lr.JobResult(0, False, "")

        timer = threading.Timer(0.5, release)
        timer.start()
        try:
            assert in_thread(lambda: attempt(lr, settings, dec22(19), execute)) == 0
        finally:
            timer.cancel()
    assert held_when_started == [False]
    assert (stamps_dir(settings) / f"{DAY22}.watch.json").is_file()


def test_rc34_c29_after_the_limit_the_runner_goes_ahead_although_the_lock_is_taken(lr, settings, cfg, monkeypatch):
    monkeypatch.setenv("RAINCHECK_LOCAL_JOBS", "watch")
    shorten_the_wait(lr, monkeypatch, 0.6)
    execute = FakeExecutor(lr)
    with held_lock(settings.state_dir):
        started_at = time.monotonic()
        assert in_thread(lambda: attempt(lr, settings, dec22(19), execute)) == 0
        waited = time.monotonic() - started_at
    assert execute.names == ["watch"]
    assert waited >= 0.6, "it did not wait at all"
    assert (stamps_dir(settings) / f"{DAY22}.watch.json").is_file()


@pytest.mark.parametrize("jobs, stamped", [("ebay", ()), ("watch", ("watch",))], ids=["ebay-only", "all-done"])
def test_rc34_c29_without_a_yahoo_job_to_run_the_runner_does_not_wait(lr, settings, cfg, monkeypatch, jobs, stamped):
    monkeypatch.setenv("RAINCHECK_LOCAL_JOBS", jobs)
    shorten_the_wait(lr, monkeypatch, 60)
    for job in stamped:
        write_stamp(settings.state_dir, DAY22, job)
    with held_lock(settings.state_dir):
        assert in_thread(lambda: attempt(lr, settings, dec22(19), FakeExecutor(lr)), timeout=5) == 0


def test_rc34_c29_while_the_daily_check_runs_an_update_reads_nothing(world, monkeypatch):
    import watch_run

    now = [ny(12, 21, 19, 0)]
    monkeypatch.setattr(watch_run, "_utc_now", lambda: now[0])
    monkeypatch.setenv("RAINCHECK_STATE_DIR", str(world.settings.state_dir))
    assert world.start(dec22(19).replace(day=21)) == 0
    now[0] = ny(12, 22, 12, 0)

    real_execute, inside = world.execute, []

    def execute(job):
        mark = len(world.yahoo.calls)
        in_thread(lambda: watch_run.main(UPDATE), timeout=5)  # fails if the update waits for the lock
        inside.append(world.yahoo.calls[mark:])
        return real_execute(job)

    world.execute = execute
    world.start(dec22(19))
    assert inside == [[], []]  # the daily job, then the seller lookup (RC-34d2)
    now[0] = ny(12, 22, 20, 30)
    mark = len(world.yahoo.calls)
    assert watch_run.main(UPDATE) == 0
    assert world.yahoo.calls[mark:], "with the lock free the update runs"


def test_rc34_c29_the_daily_email_waits_for_a_real_update_and_is_the_same(world, monkeypatch, tmp_path):
    """A real update process holds the lock as the daily check starts."""
    import watch.config
    import watch_run

    state_dir = world.settings.state_dir
    monkeypatch.setenv("RAINCHECK_STATE_DIR", str(state_dir))
    shorten_the_wait(world.lr, monkeypatch, 30)
    first_day = dec22(19).replace(day=21)
    pages = dict(world.yahoo.pages)
    world.yahoo.pages = {brand: html for brand, html in pages.items()}

    def two_days(before_second):
        # start from nothing, review pages included: with the same clock their names would collide
        for folder in (state_dir, tmp_path / "watch_review"):
            shutil.rmtree(folder, ignore_errors=True)
        (tmp_path / "test.db").unlink(missing_ok=True)
        with contextlib.redirect_stdout(io.StringIO()):
            db.init_db()
        world.sender.calls.clear()
        monkeypatch.setattr(watch_run, "_utc_now", lambda: ny(12, 21, 19, 0))
        assert world.start(first_day) == 0
        assert len(world.sender.calls) == 1
        world.yahoo.pages = {**pages, RICK: page_of(item("r1", bids=5), item("new9", bids=3))}
        monkeypatch.setattr(watch_run, "_utc_now", lambda: ny(12, 22, 19, 0))
        code = before_second()
        world.yahoo.pages = dict(pages)
        (email,) = world.sender.calls[1:]
        return code, (email.subject, email.html, email.text)

    without = two_days(lambda: world.start(dec22(19)))

    child = Child(tmp_path / "holder", watch.config.CONFIG_PATH, pages=dict(pages), now=ny(12, 22, 8, 0), gated=True)

    def against_an_update():
        process = subprocess.Popen(child.command + UPDATE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        try:
            wait_for(lambda: child.lines("at-1") or process.poll() is not None, "the update's first request")
            assert child.lines("at-1"), process.stderr.read().decode()
            seen_while_updating = []

            def let_the_update_end():
                seen_while_updating.append(len(world.sender.calls))
                child.release()

            # the runner takes the main thread, because it installs signal handlers
            timer = threading.Timer(0.8, let_the_update_end)
            timer.start()
            try:
                code = world.start(dec22(19))
                waited = child.lines("exited") != [] or process.poll() is not None
            finally:
                timer.cancel()
            assert seen_while_updating == [1] and waited, "the daily check did not wait for the update"
            assert process.wait(timeout=10) == 0
            return code
        finally:
            child.release()
            process.kill()
            process.communicate(timeout=5)

    assert two_days(against_an_update) == without
    assert (stamps_dir(world.settings) / f"{DAY22}.watch.json").is_file()


# ---------------------------------------------------------------- after the review: the lock must never cost the email


@pytest.mark.parametrize("kind", ["directory", "no-permission", "dangling-link"])
def test_rc34_a_yahoo_lock_that_cannot_be_used_never_stops_the_daily_check(lr, settings, cfg, monkeypatch, kind):
    monkeypatch.setenv("RAINCHECK_LOCAL_JOBS", "watch")
    settings.state_dir.mkdir(parents=True, exist_ok=True)
    lock = settings.state_dir / "yahoo.lock"
    if kind == "directory":
        lock.mkdir()
    elif kind == "no-permission":
        lock.touch(mode=0o000)
    else:
        lock.symlink_to(settings.state_dir / "no-such-folder" / "file")
    execute = FakeExecutor(lr)
    assert in_thread(lambda: attempt(lr, settings, dec22(19), execute)) == 0
    assert execute.names == ["watch"]
    assert (stamps_dir(settings) / f"{DAY22}.watch.json").is_file()
    assert "yahoo.lock" in (settings.log_dir / "runner.log").read_text(encoding="utf-8")


def test_rc34_a_runner_that_is_stopped_while_it_waits_leaves_at_once_and_starts_nothing(lr, settings, cfg, monkeypatch):
    monkeypatch.setenv("RAINCHECK_LOCAL_JOBS", "watch")
    shorten_the_wait(lr, monkeypatch, 20)
    execute = FakeExecutor(lr)
    real = lr.try_yahoo_lock
    tries = []

    def stopped_at_the_second_try(settings):
        tries.append(1)
        if len(tries) == 2:
            os.kill(os.getpid(), signal.SIGTERM)
        return real(settings)

    monkeypatch.setattr(lr, "try_yahoo_lock", stopped_at_the_second_try)
    before = signal.getsignal(signal.SIGTERM)
    with held_lock(settings.state_dir):
        started_at = time.monotonic()
        # the `run` command, because it is what catches the signal
        code = lr.main(
            ["run"], settings=settings, clock=lambda: dec22(19), execute=execute,
            notify=FakeNotifier(), preflight=no_preflight_problem,
        )
        assert time.monotonic() - started_at < 10
    assert signal.getsignal(signal.SIGTERM) == before
    assert code == 128 + signal.SIGTERM
    assert execute.names == []
    assert not stamps_dir(settings).exists() or not list(stamps_dir(settings).glob("*.watch*"))
