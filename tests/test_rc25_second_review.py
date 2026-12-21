"""RC-25 criteria 76 to 81 (second review pass).

76 uses a real child that exits 0 or 4 and a deterministic race: the child is waited for with
`os.waitid(WEXITED | WNOWAIT)`, which returns once it has exited but does NOT reap it, and the
first timed `Popen.wait` then reports a timeout.  The runner therefore decides to stop (or time
out) a job that has already exited but has not been waited for.
"""
import contextlib
import errno
import os
import re
import signal
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from rc25_helpers import *  # noqa: F401,F403

README = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")


def _deals_script(settings, exit_code):
    src = Path(settings.repo_root) / "src"
    src.mkdir(parents=True, exist_ok=True)
    (src / "yahoo_scrape.py").write_text(
        textwrap.dedent(f"import sys\nprint('digest sent')\nsys.exit({exit_code})\n"), encoding="utf-8"
    )
    return lr_job(src / "yahoo_scrape.py", settings)


def lr_job(script, settings):
    import local_runner

    return local_runner.Job(name="deals", argv=[sys.executable, str(script)], cwd=settings.repo_root)


@contextlib.contextmanager
def _exited_but_not_reaped(monkeypatch):
    """The first timed Popen.wait waits for the child to exit without reaping it, then says 'timeout'.

    On leaving the block the child is reaped, so a runner that fails here cannot leak a zombie
    (and a ResourceWarning) into other tests.
    """
    real_wait = subprocess.Popen.wait
    state = {"done": False, "proc": None}

    def wait(self, timeout=None):
        if timeout is not None and not state["done"]:
            state["done"] = True
            state["proc"] = self
            os.waitid(os.P_PID, self.pid, os.WEXITED | os.WNOWAIT)
            raise subprocess.TimeoutExpired(self.args, timeout)
        return real_wait(self, timeout)

    try:
        with monkeypatch.context() as patch:
            patch.setattr(subprocess.Popen, "wait", wait)
            yield
    finally:
        if state["proc"] is not None and state["proc"].returncode is None:
            real_wait(state["proc"], 10)


def _executor(lr, settings, reason):
    if reason == "stop":
        stop = lr.StopRequest()
        stop.signum = signal.SIGTERM
        return lr.make_executor(settings, timeout_seconds=60, stop=stop)
    return lr.make_executor(settings, timeout_seconds=0)


# ---- Criterion 76 -------------------------------------------------------------------------------


@pytest.mark.parametrize("reason", ["stop", "timeout"])
@pytest.mark.parametrize("exit_code", [0, 4])
def test_rc25_c76_a_job_that_already_exited_keeps_its_real_exit_code(
    lr, settings, monkeypatch, reason, exit_code
):
    """Criterion 76: exited-but-unreaped child, then stop or timeout: real exit code, timed_out false."""
    job = _deals_script(settings, exit_code)
    execute = _executor(lr, settings, reason)
    with _exited_but_not_reaped(monkeypatch):
        result = execute(job)
    assert result.exit_code == exit_code
    assert result.timed_out is False


@pytest.mark.parametrize("reason", ["stop", "timeout"])
@pytest.mark.parametrize("exit_code", [0, 4])
def test_rc25_c76_the_stamp_is_written_and_the_next_start_does_not_run_deals(
    lr, settings, monkeypatch, reason, exit_code
):
    """Criterion 76: through run_attempt, deals is stamped and the 20:00 start skips it."""
    _deals_script(settings, exit_code)
    monkeypatch.setenv("RAINCHECK_LOCAL_JOBS", "deals")
    execute = _executor(lr, settings, reason)
    with _exited_but_not_reaped(monkeypatch):
        attempt(lr, settings, dec20(19, 0), execute, FakeNotifier())
    assert stamp_path(settings, DAY, "deals").exists()
    later = FakeExecutor(lr)
    attempt(lr, settings, dec20(20, 0), later)
    assert "deals" not in later.names


# ---- Criterion 77 -------------------------------------------------------------------------------


class _StoppingExecutor(FakeExecutor):
    """Behaves like FakeExecutor and requests a stop while its first job 'runs'."""

    def __init__(self, lr, stop, script=None):
        super().__init__(lr, script)
        self.stop = stop

    def __call__(self, job):
        result = super().__call__(job)
        if self.stop.signum is None:
            self.stop.signum = signal.SIGTERM
        return result


def test_rc25_c77_a_suppressed_failed_notice_is_logged_with_job_and_outcome(lr, settings, watch_cfg):
    """Criterion 77: a stop suppresses the notice, but runner.log names its job and outcome."""
    stop = lr.StopRequest()
    notifier = FakeNotifier()
    executor = _StoppingExecutor(lr, stop, {"ebay": [1]})
    lr.run_attempt(
        now=dec20(19, 0),
        settings=settings,
        execute=executor,
        notify=notifier,
        preflight=no_preflight_problem,
        stop=stop,
    )
    assert notifier.notices == []
    lines = [line for line in read_log(settings).splitlines() if "ebay" in line and "failed" in line]
    assert lines, read_log(settings)


def test_rc25_c77_a_suppressed_stamp_failed_notice_is_logged_in_full(lr, settings, watch_cfg, monkeypatch):
    """Criterion 77: for stamp_failed the log line has the full text, including how to prevent a resend."""
    stop = lr.StopRequest()
    notifier = FakeNotifier()
    # Deals is the first job here; the stop is requested while it runs, and every way onto its stamp fails.
    monkeypatch.setenv("RAINCHECK_LOCAL_JOBS", "deals")
    real_replace, real_rename = os.replace, os.rename

    def failing(real):
        def inner(src, dst, *args, **kwargs):
            if str(dst).endswith(".deals.json"):
                raise OSError(errno.ENOSPC, "simulated disk full")
            return real(src, dst, *args, **kwargs)

        return inner

    executor = _StoppingExecutor(lr, stop)
    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", failing(real_replace))
        patch.setattr(os, "rename", failing(real_rename))
        lr.run_attempt(
            now=dec20(19, 0),
            settings=settings,
            execute=executor,
            notify=notifier,
            preflight=no_preflight_problem,
            stop=stop,
        )
    assert notifier.notices == []
    log = read_log(settings)
    lines = [line for line in log.splitlines() if "stamp_failed" in line]
    assert lines, log
    assert any("RAINCHECK_LOCAL_JOBS=watch" in line and "deals" in line for line in lines), log


# ---- Criterion 78 -------------------------------------------------------------------------------


def _install_settings(lr, settings, tmp_path):
    checkout = tmp_path / "checkouts" / "RainCheck"
    checkout.mkdir(parents=True)
    return lr.Settings(
        state_dir=settings.state_dir,
        log_dir=settings.log_dir,
        repo_root=checkout,
        local_zone=settings.local_zone,
        home=settings.home,
    )


def _break_install(settings, how):
    home = Path(settings.home)
    if how == "launchagents-parent-is-a-file":
        home.mkdir(parents=True, exist_ok=True)
        (home / "Library").write_text("a file", encoding="utf-8")
    elif how == "log-folder-is-a-file":
        settings.log_dir.parent.mkdir(parents=True, exist_ok=True)
        settings.log_dir.write_text("a file", encoding="utf-8")
    else:
        agents = home / "Library" / "LaunchAgents"
        agents.mkdir(parents=True)
        (agents / f"{LABEL}.plist").mkdir()  # a folder where the plist file should go


@pytest.mark.parametrize(
    "how", ["launchagents-parent-is-a-file", "log-folder-is-a-file", "plist-path-is-a-folder"]
)
def test_rc25_c78_install_that_cannot_write_says_not_installed_and_skips_bootstrap(
    lr, settings, tmp_path, capsys, how
):
    """Criterion 78: OSError while preparing: exit 1, one line (not installed, run install again), no bootstrap."""
    settings = _install_settings(lr, settings, tmp_path)
    _break_install(settings, how)
    commands = ScriptedCommands()
    assert call_main(lr, ["install"], settings=settings, run_command=commands) == 1
    assert "bootstrap" not in [command[1] for command in commands.commands]
    captured = capsys.readouterr()
    assert "Traceback" not in captured.out + captured.err
    lines = [line for line in captured.err.splitlines() if line.strip()]
    assert len(lines) == 1
    text = lines[0].lower()
    assert "not installed" in text and "install" in text and "again" in text


# ---- Criterion 79 (the behavior may already exist) -------------------------------------------------

STOP_NUMBERS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)


def _run_main(lr, settings, **kwargs):
    return call_main(lr, ["run"], settings=settings, clock=lambda: dec20(19, 0), **kwargs)


def test_rc25_c79_handlers_are_restored_when_main_returns(lr, settings, watch_cfg):
    """Criterion 79: the signal handlers in place before main(["run"]) are back afterwards."""
    before = {number: signal.getsignal(number) for number in STOP_NUMBERS}
    assert _run_main(
        lr, settings, execute=FakeExecutor(lr), notify=FakeNotifier(), preflight=no_preflight_problem
    ) == 0
    assert {number: signal.getsignal(number) for number in STOP_NUMBERS} == before


def test_rc25_c79_handlers_are_restored_when_the_preflight_raises(lr, settings, watch_cfg):
    """Criterion 79: a raising preflight still restores the handlers."""
    before = {number: signal.getsignal(number) for number in STOP_NUMBERS}

    def broken():
        raise RuntimeError("preflight blew up")

    with pytest.raises(RuntimeError):
        lr.main(
            ["run"],
            settings=settings,
            clock=lambda: dec20(19, 0),
            execute=FakeExecutor(lr),
            notify=FakeNotifier(),
            preflight=broken,
        )
    assert {number: signal.getsignal(number) for number in STOP_NUMBERS} == before


@pytest.mark.parametrize("number", STOP_NUMBERS, ids=["sigterm", "sigint", "sighup"])
def test_rc25_c79_a_signal_during_the_preflight_runs_nothing_and_exits_128_plus_n(
    lr, settings, watch_cfg, number
):
    """Criterion 79: no job, no notice, exit 128+N."""
    executor, notifier = FakeExecutor(lr), FakeNotifier()

    def preflight_that_gets_signalled():
        os.kill(os.getpid(), number)
        return None

    code = _run_main(lr, settings, execute=executor, notify=notifier, preflight=preflight_that_gets_signalled)
    assert code == 128 + int(number)
    assert executor.names == []
    assert notifier.notices == []


# ---- Criterion 80 (the behavior may already exist) -------------------------------------------------


@pytest.mark.parametrize("how", ["state-folder-is-a-file", "lock-file-is-a-folder"])
def test_rc25_c80_an_unusable_state_folder_before_opening_sends_no_notice(lr, settings, watch_cfg, how):
    """Criterion 80: before opens_at the window check wins: no notice, exit 0, no job."""
    if how == "state-folder-is-a-file":
        settings.state_dir.parent.mkdir(parents=True, exist_ok=True)
        settings.state_dir.write_text("a file", encoding="utf-8")
    else:
        settings.state_dir.mkdir(parents=True)
        (settings.state_dir / "runner.lock").mkdir()
    executor, notifier = FakeExecutor(lr), FakeNotifier()
    assert attempt(lr, settings, dec20(18, 0), executor, notifier) == 0
    assert executor.names == []
    assert notifier.notices == []


# ---- Criterion 81 -------------------------------------------------------------------------------


def _section():
    match = re.search(r"^##+ Running daily on your Mac \(RC-25\)\s*$", README, re.M)
    assert match
    rest = README[match.end():]
    following = re.search(r"^## ", rest, re.M)
    return rest[: following.start()] if following else rest


def test_rc25_c81_readme_says_stopping_the_runner_stops_its_job():
    """Criterion 81: stopping the runner stops its job."""
    assert re.search(r"stopping the runner[^.]{0,200}stops? (the|its) job", _section(), re.I | re.S)


def test_rc25_c81_readme_names_the_one_exception_after_gmail_accepts_the_digest():
    """Criterion 81: a stop between Gmail accepting the digest and the job finishing can mean a second digest."""
    section = _section()
    assert re.search(
        r"gmail[^.]{0,200}(second|another|again|twice|duplicate)[^.]{0,80}digest"
        r"|(second|another|again|twice|duplicate)[^.]{0,80}digest[^.]{0,200}gmail"
        r"|gmail[^.]{0,200}digest[^.]{0,200}(sent again|resent|sent twice)",
        section,
        re.I | re.S,
    ), "the README must name the exception (stop after Gmail accepted the digest, before the job finished)"
