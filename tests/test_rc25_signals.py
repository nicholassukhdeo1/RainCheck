"""RC-25 criteria 62 to 64: stopping the runner stops its job (real runner and real child processes).

Each test starts tests/rc25_signal_driver.py (the real `local_runner.main(["run"])`) as a
subprocess, waits for the fake `deals` child to announce itself with a marker file (bounded
polling, never a fixed sleep), signals the runner, and checks what is left behind.
No network, no email: the notifier is a file writer and RAINCHECK_DRY_RUN is on.
"""
import json
import os
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from rc25_helpers import *  # noqa: F401,F403

DRIVER = Path(__file__).resolve().parent / "rc25_signal_driver.py"
SRC_DIR = Path(__file__).resolve().parents[1] / "src"
SIGNALS = [
    pytest.param("SIGTERM", 143, id="sigterm"),
    pytest.param("SIGINT", 130, id="sigint"),
    pytest.param("SIGHUP", 129, id="sighup"),
]

DEALS_SCRIPT = textwrap.dedent(
    """
    import os, signal, subprocess, sys, time, json
    from pathlib import Path

    base = Path(os.environ["DRIVER_MARKERS"])
    mode = (base / "deals_mode.txt").read_text().strip()
    if mode == "quick":
        (base / "deals_quick.marker").write_text("ran")
        sys.exit(0)
    if mode == "catch":
        def handler(signum, frame):
            (base / "deals_caught.marker").write_text("caught")
            sys.exit(0)
        signal.signal(signal.SIGTERM, handler)
    grandchild = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    ready = {"pid": os.getpid(), "pgid": os.getpgid(0), "grandchild": grandchild.pid}
    tmp = base / "ready.tmp"
    tmp.write_text(json.dumps(ready))
    os.replace(tmp, base / "ready.json")
    time.sleep(20)
    (base / "deals_finished.marker").write_text("finished")
    """
)
WATCH_SCRIPT = (
    "import os\nfrom pathlib import Path\n"
    "Path(os.environ['DRIVER_MARKERS'], 'watch_started.marker').write_text('ran')\n"
)
EBAY_SCRIPT = "pass\n"


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _group_alive(pgid):
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        # macOS: a group holding only an unreaped zombie answers EPERM.  It is not gone yet, so keep polling.
        return True
    return True


def _wait_until(condition, timeout, runner=None, what="condition"):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return
        if runner is not None and runner.poll() is not None and not condition():
            raise AssertionError(f"the runner exited ({runner.returncode}) before {what}")
        time.sleep(0.05)
    raise AssertionError(f"timed out waiting for {what}")


class Harness:
    def __init__(self, tmp_path, watch_config_path):
        self.root = tmp_path / "drv"
        self.repo = self.root / "repo"
        (self.repo / "src").mkdir(parents=True)
        for name, body in (
            ("ebay_pricing.py", EBAY_SCRIPT),
            ("yahoo_scrape.py", DEALS_SCRIPT),
            ("watch_run.py", WATCH_SCRIPT),
        ):
            (self.repo / "src" / name).write_text(body, encoding="utf-8")
        self.markers = self.root / "markers"
        self.markers.mkdir()
        self.state = self.root / "state"
        self.logs = self.root / "logs"
        self.notices = self.root / "notices.jsonl"
        self.watch_config_path = watch_config_path
        self.runners = []
        self.set_mode("hang")

    def set_mode(self, mode):
        (self.markers / "deals_mode.txt").write_text(mode, encoding="utf-8")

    def settings(self):
        import local_runner

        return local_runner.Settings(
            state_dir=self.state, log_dir=self.logs, repo_root=self.repo, local_zone=NY, home=self.root / "home"
        )

    def start(self, jobs="deals", signal_in_replace=None):
        for leftover in ("ready.json",):
            (self.markers / leftover).unlink(missing_ok=True)
        environment = {
            **os.environ,
            "DRIVER_SRC": str(SRC_DIR),
            "DRIVER_REPO": str(self.repo),
            "DRIVER_STATE": str(self.state),
            "DRIVER_LOGS": str(self.logs),
            "DRIVER_MARKERS": str(self.markers),
            "DRIVER_NOTICES": str(self.notices),
            "DRIVER_WATCH_CONFIG": str(self.watch_config_path),
            "RAINCHECK_DRY_RUN": "1",
            "RAINCHECK_LOCAL_JOBS": jobs,
            "RAINCHECK_STATE_DIR": str(self.state),
            "RAINCHECK_LOG_DIR": str(self.logs),
        }
        if signal_in_replace:
            environment["DRIVER_SIGNAL_IN_REPLACE"] = signal_in_replace
        out = open(self.root / "driver.out", "ab")
        runner = subprocess.Popen(
            [sys.executable, str(DRIVER)],
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        out.close()
        self.runners.append(runner)
        return runner

    def ready(self, runner):
        path = self.markers / "ready.json"
        _wait_until(path.exists, 30, runner, "the deals child to be ready")
        return json.loads(path.read_text())

    def finish(self, runner, timeout=30):
        try:
            return runner.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            pytest.fail("the runner did not exit after the signal (it must stop its job and exit)")

    def driver_output(self):
        path = self.root / "driver.out"
        return path.read_text(errors="replace") if path.exists() else ""

    def notice_lines(self):
        return self.notices.read_text().splitlines() if self.notices.exists() else []

    def cleanup(self):
        ready = self.markers / "ready.json"
        if ready.exists():
            try:
                info = json.loads(ready.read_text())
            except ValueError:
                info = {}
            for key in ("pgid",):
                if key in info:
                    try:
                        os.killpg(info[key], signal.SIGKILL)
                    except (ProcessLookupError, PermissionError):
                        pass
            if "grandchild" in info:
                try:
                    os.kill(info["grandchild"], signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
        for runner in self.runners:
            if runner.poll() is None:
                try:
                    os.killpg(runner.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                runner.wait(timeout=10)


@pytest.fixture
def harness(tmp_path, watch_cfg):
    instance = Harness(tmp_path, watch_cfg)
    yield instance
    instance.cleanup()


def _stamps(harness):
    folder = harness.state / "stamps"
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def _next_start_runs_deals(lr, harness, monkeypatch):
    """A following start (in this process) runs deals, which also proves the lock was released."""
    monkeypatch.delenv("RAINCHECK_LOCAL_JOBS", raising=False)
    executor = FakeExecutor(lr)
    code = attempt(lr, harness.settings(), dec20(20, 0), executor)
    assert "deals" in executor.names
    return code


@pytest.mark.parametrize("name, expected", SIGNALS)
def test_rc25_c62_a_signal_stops_the_runner_and_its_job(lr, harness, monkeypatch, name, expected):
    """Criterion 62: exit 128+N, process group gone, marker never written, nothing left, deals runs next."""
    runner = harness.start()
    info = harness.ready(runner)
    assert _group_alive(info["pgid"])
    runner.send_signal(getattr(signal, name))
    code = harness.finish(runner)
    assert code == expected, harness.driver_output()
    _wait_until(lambda: not _group_alive(info["pgid"]), 10, what="the job's process group to be gone")
    assert not _alive(info["grandchild"])
    assert not (harness.markers / "deals_finished.marker").exists()
    assert _stamps(harness) == []
    _next_start_runs_deals(lr, harness, monkeypatch)


def test_rc25_c63_a_job_that_catches_sigterm_and_exits_0_is_stamped(lr, harness, monkeypatch):
    """Criterion 63: the ok stamp exists after the runner exits, and the next start skips deals."""
    harness.set_mode("catch")
    runner = harness.start()
    harness.ready(runner)
    runner.send_signal(signal.SIGTERM)
    assert harness.finish(runner) == 143, harness.driver_output()
    assert (harness.markers / "deals_caught.marker").exists()
    stamp = harness.state / "stamps" / f"{DAY}.deals.json"
    assert stamp.exists()
    assert json.loads(stamp.read_text())["outcome"] == "ok"
    assert not [name for name in _stamps(harness) if name.endswith(".reserve")]
    monkeypatch.delenv("RAINCHECK_LOCAL_JOBS", raising=False)
    executor = FakeExecutor(lr)
    attempt(lr, harness.settings(), dec20(20, 0), executor)
    assert "deals" not in executor.names


@pytest.mark.parametrize("name, expected", SIGNALS)
def test_rc25_c64_after_a_signal_no_later_job_starts_no_notice_one_log_line(
    lr, harness, monkeypatch, name, expected
):
    """Criterion 64: no later job, no notice, one runner.log line naming the signal, lock free."""
    runner = harness.start(jobs="deals,watch")
    harness.ready(runner)
    runner.send_signal(getattr(signal, name))
    assert harness.finish(runner) == expected, harness.driver_output()
    assert not (harness.markers / "watch_started.marker").exists()
    assert harness.notice_lines() == []
    named = [line for line in read_log(harness.settings()).splitlines() if name in line]
    assert len(named) == 1, read_log(harness.settings())
    # The lock is free: a normal start in this process takes it and runs deals.
    _next_start_runs_deals(lr, harness, monkeypatch)


def test_rc25_c63_c64_a_signal_between_the_childs_exit_and_the_stamp_write_still_stamps(
    lr, harness, monkeypatch
):
    """Criteria 63 and 64: SIGTERM sent from inside the stamp's os.replace; the stamp is still written."""
    harness.set_mode("quick")
    runner = harness.start(jobs="deals,watch", signal_in_replace="SIGTERM")
    assert harness.finish(runner) == 143, harness.driver_output()
    assert (harness.markers / "deals_quick.marker").exists()
    stamp = harness.state / "stamps" / f"{DAY}.deals.json"
    assert stamp.exists()
    assert not [name for name in _stamps(harness) if name.endswith(".reserve")]
    assert not (harness.markers / "watch_started.marker").exists()
    assert harness.notice_lines() == []
    monkeypatch.delenv("RAINCHECK_LOCAL_JOBS", raising=False)
    executor = FakeExecutor(lr)
    attempt(lr, harness.settings(), dec20(20, 0), executor)
    assert "deals" not in executor.names
