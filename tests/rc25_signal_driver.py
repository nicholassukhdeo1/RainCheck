"""A tiny program that runs the real `local_runner.main(["run"])` for the RC-25 signal tests.

It is started as a real subprocess by tests/test_rc25_signals.py.  It is not a test (the name
does not start with test_), and it is the only way the signal tests can reach the real signal
handlers that `main` installs.  Everything is configured through environment variables:

- DRIVER_SRC: the real `src/` folder (put on sys.path).
- DRIVER_REPO, DRIVER_STATE, DRIVER_LOGS: the fake repository root and the runner folders.
- DRIVER_WATCH_CONFIG: a watch config TOML file (so `watch-103538` can be a job).
- DRIVER_NOTICES: a file; every notice the runner sends is appended to it as one JSON line.
- DRIVER_SIGNAL_IN_REPLACE: optional signal name (for example SIGTERM).  When set, the first
  `os.replace` onto a `*.deals.json` path first sends that signal to this process, which
  simulates a signal arriving between the child's exit and the stamp write.
"""
import datetime as dt
import json
import os
import signal
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import dotenv

# Same reason as tests/conftest.py: never read the developer's real .env.
dotenv.load_dotenv = lambda *args, **kwargs: False

sys.path.insert(0, os.environ["DRIVER_SRC"])

import local_runner  # noqa: E402
import watch.config  # noqa: E402

watch.config.CONFIG_PATH = Path(os.environ["DRIVER_WATCH_CONFIG"])

zone = ZoneInfo("America/New_York")
settings = local_runner.Settings(
    state_dir=Path(os.environ["DRIVER_STATE"]),
    log_dir=Path(os.environ["DRIVER_LOGS"]),
    repo_root=Path(os.environ["DRIVER_REPO"]),
    local_zone=zone,
    home=Path(os.environ["DRIVER_STATE"]).parent / "home",
)


def notify(notice):
    with open(os.environ["DRIVER_NOTICES"], "a", encoding="utf-8") as handle:
        handle.write(json.dumps({"job": notice.job, "outcome": notice.outcome}) + "\n")


signal_name = os.environ.get("DRIVER_SIGNAL_IN_REPLACE")
if signal_name:
    real_replace = os.replace
    fired = []

    def replace(src, dst, *args, **kwargs):
        if str(dst).endswith(".deals.json") and not fired:
            fired.append(True)
            os.kill(os.getpid(), getattr(signal, signal_name))
        return real_replace(src, dst, *args, **kwargs)

    os.replace = replace

sys.exit(
    local_runner.main(
        ["run"],
        settings=settings,
        clock=lambda: dt.datetime(2026, 12, 20, 19, 30, tzinfo=zone),
        notify=notify,
        preflight=lambda: None,
    )
)
