"""Shared helpers and fixtures for the RC-25 local runner tests.

The spec (docs/specs/RC-25-local-runner.md) names the runner's entry points but not every
signature.  The interface these tests assume is written down in one place, here, so the
implementer can read it all at once:

- `local_runner.Settings(state_dir, log_dir, repo_root, local_zone, home)`: keyword arguments,
  all paths are `pathlib.Path`, `local_zone` is a `zoneinfo.ZoneInfo`.
- `local_runner.schedule_window(now, settings)` returns an object with `key`, `opens_at`, `closes_at`.
- `local_runner.run_attempt(*, now, settings, execute, notify, preflight, force=False) -> int`;
  `preflight()` takes no arguments and returns None when fine, or a message string when it failed.
- `local_runner.Job` has `name`, `argv` (list of str) and `cwd`; `local_runner.JobResult` has
  `exit_code`, `timed_out`, `output_tail`; `local_runner.Notice` has `day`, `job`, `outcome`,
  `exit_code`, `output_tail`, `will_retry`.  A preflight or watch-config notice carries its
  message in `output_tail`.
- `local_runner.make_executor(settings, timeout_seconds=...)` returns the real `execute(job)`.
- `local_runner.notify_by_email(notice, settings)` is the real notifier.
- `local_runner.database_preflight()` is the real database preflight.
- `local_runner.render_plist(*, python, repo_root, log_dir) -> bytes`.
- `local_runner.main(argv, *, settings=None, clock=None, execute=None, notify=None,
  preflight=None, run_command=None)` returns the exit code (or raises SystemExit).
  `run_command(argv_list)` returns a `subprocess.CompletedProcess`.
- `local_runner.load_settings(environ, home)` builds Settings from an environment mapping.

Names the spec's review amendment (criteria 62 to 75) does not give, chosen here:

- `local_runner.system_zone(environ=None, localtime_path="/etc/localtime")`: the second keyword
  parameter is the injectable `localtime` symlink path of criterion 71.
- The reserve file is `STATE_DIR/stamps/<day>.deals.reserve` (named in the spec); a stamp
  failure notice carries its text in `Notice.output_tail`, like preflight notices do.
- The runner's signal line in `runner.log` contains the signal name (`SIGTERM`, `SIGINT`,
  `SIGHUP`) on exactly one line.
- Signal tests run `tests/rc25_signal_driver.py` as a real subprocess; it calls the real
  `local_runner.main(["run"], settings=..., clock=..., notify=..., preflight=...)` so the real
  handler installation is exercised, with the real `make_executor` and fake job scripts.
"""
import datetime as dt
import json
import subprocess
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from rc24b_config import config_data, install_test_config, render_toml

NY = ZoneInfo("America/New_York")
DAY = "2026-12-20"
LABEL = "com.raincheck.local-runner"


def at(year, month, day, hour, minute=0):
    """An aware America/New_York instant."""
    return dt.datetime(year, month, day, hour, minute, tzinfo=NY)


def dec20(hour, minute=0):
    return at(2026, 12, 20, hour, minute)


def dec21(hour, minute=0):
    return at(2026, 12, 21, hour, minute)


@pytest.fixture
def lr():
    import local_runner

    return local_runner


@pytest.fixture
def settings(lr, tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    return lr.Settings(
        state_dir=tmp_path / "state",
        log_dir=tmp_path / "logs",
        repo_root=repo,
        local_zone=NY,
        home=tmp_path / "home",
    )


@pytest.fixture
def watch_cfg(monkeypatch, tmp_path):
    """The one-brand test watch config (brand 103538) installed as the default config."""
    return install_test_config(monkeypatch, tmp_path)


def two_brand_text(second_id="777777"):
    data = config_data()
    first = data["brands"]["rick_owens"]
    second = json.loads(json.dumps(first, default=str))
    second["name"] = "Second Brand"
    second["yahoo_brand_id"] = second_id
    second["negative_keywords"] = []
    data["brands"]["second_brand"] = second
    return render_toml(data)


def without_website_day(argv, day):
    """The arguments without `--website-day <day>` (RC-34a), which must be there exactly once."""
    argv = [str(part) for part in argv]
    assert argv.count("--website-day") == 1, argv
    index = argv.index("--website-day")
    assert argv[index + 1] == day, argv
    return argv[:index] + argv[index + 2:]


class FakeExecutor:
    """Scripted executor.  `script` maps a job name to a list of results used one per call.

    A result is an int exit code, a JobResult, or an Exception instance to raise.  When the
    list for a job runs out the last entry repeats; a job with no entry exits 0.
    """

    def __init__(self, lr, script=None):
        self.lr = lr
        self.script = {name: list(results) for name, results in (script or {}).items()}
        self.calls = []
        self.environments = []

    def __call__(self, job):
        import os

        self.calls.append(job)
        self.environments.append(dict(os.environ))
        results = self.script.get(job.name)
        if not results:
            return self.lr.JobResult(exit_code=0, timed_out=False, output_tail="")
        item = results.pop(0) if len(results) > 1 else results[0]
        if isinstance(item, Exception):
            raise item
        if isinstance(item, int):
            return self.lr.JobResult(exit_code=item, timed_out=False, output_tail="")
        return item

    @property
    def names(self):
        return [job.name for job in self.calls]

    def clear(self):
        self.calls.clear()


class FakeNotifier:
    def __init__(self):
        self.notices = []

    def __call__(self, notice):
        self.notices.append(notice)


def timed_out_result(lr):
    return lr.JobResult(exit_code=None, timed_out=True, output_tail="")


def unstartable_result(lr):
    return lr.JobResult(exit_code=None, timed_out=False, output_tail="FileNotFoundError")


def no_preflight_problem():
    return None


def attempt(lr, settings, now, executor, notifier=None, preflight=no_preflight_problem, force=False):
    return lr.run_attempt(
        now=now,
        settings=settings,
        execute=executor,
        notify=notifier if notifier is not None else FakeNotifier(),
        preflight=preflight,
        force=force,
    )


def stamps_dir(settings):
    return Path(settings.state_dir) / "stamps"


def stamp_path(settings, day, job):
    return stamps_dir(settings) / f"{day}.{job}.json"


def stamp_files(settings):
    folder = stamps_dir(settings)
    return sorted(path.name for path in folder.iterdir()) if folder.exists() else []


def write_stamp(settings, day, job, outcome="ok", exit_code=0, raw=None):
    folder = stamps_dir(settings)
    folder.mkdir(parents=True, exist_ok=True)
    path = stamp_path(settings, day, job)
    if raw is not None:
        path.write_text(raw, encoding="utf-8")
    else:
        path.write_text(
            json.dumps(
                {
                    "job": job,
                    "day": day,
                    "outcome": outcome,
                    "exit_code": exit_code,
                    "started_at": "2026-12-20T19:00:00-05:00",
                    "finished_at": "2026-12-20T19:01:00-05:00",
                }
            ),
            encoding="utf-8",
        )
    return path


def read_log(settings):
    path = Path(settings.log_dir) / "runner.log"
    return path.read_text(encoding="utf-8") if path.exists() else ""


def call_main(lr, argv, **kwargs):
    """Run lr.main and return its exit code whether it returns it or raises SystemExit."""
    try:
        code = lr.main(argv, **kwargs)
    except SystemExit as error:
        code = error.code
    return 0 if code is None else code


class RecordingCommands:
    """A stand-in for running launchctl: records every command, never runs anything."""

    def __init__(self, returncode=0):
        self.commands = []
        self.returncode = returncode

    def __call__(self, argv):
        self.commands.append(list(argv))
        return subprocess.CompletedProcess(argv, self.returncode, stdout="", stderr="")


class ScriptedCommands:
    """Like RecordingCommands, but with a return code per launchctl verb and optional raising.

    `returncodes` maps "bootout" or "bootstrap" to an exit code (default 0); `raises` maps a verb
    to an exception instance to raise instead of returning.  `on_call(verb)` runs before each call.
    """

    def __init__(self, returncodes=None, raises=None, on_call=None):
        self.commands = []
        self.returncodes = returncodes or {}
        self.raises = raises or {}
        self.on_call = on_call

    def __call__(self, argv):
        verb = argv[1]
        self.commands.append(list(argv))
        if self.on_call:
            self.on_call(verb)
        if verb in self.raises:
            raise self.raises[verb]
        return subprocess.CompletedProcess(argv, self.returncodes.get(verb, 0), stdout="", stderr="")
