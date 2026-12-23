"""The local daily runner (RC-25): runs RainCheck's daily jobs on this Mac, started by launchd.

One attempt runs the jobs that have no completion stamp for today, in a fixed order,
as child processes of the existing commands.  launchd starts an attempt at login and at
the top of every hour; the stamps make every start after the first one cheap and safe.
A brand that the watch job could not check is tried again by a later start (RC-31).
A job that reads Yahoo holds yahoo.lock, and waits up to 10 minutes while a price update of the website has it (RC-34c).
After a good day's watch job it starts seller_lookup.py, which takes the lock itself (RC-34d).

Commands:
    python src/local_runner.py run [--now]   one attempt
    python src/local_runner.py status        show today's window and each job's state
    python src/local_runner.py install       install the launchd agent
    python src/local_runner.py uninstall     remove the launchd agent
"""

import argparse
import contextlib
import dataclasses
import datetime as dt
import fcntl
import html
import json
import os
import plistlib
import signal
import sqlite3
import subprocess
import sys
import time as monotonic_time
import unicodedata
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv

import db
import sendemail
import state_files
from watch import config as watch_config

# The window opens at 09:00 Japan time, the old Lambda time (D57).
# Japan has no daylight saving time, so on this Mac that is 19:00 EST or 20:00 EDT.
SCHEDULE_TIME = dt.time(9, 0)
SCHEDULE_ZONE = ZoneInfo("Asia/Tokyo")

# A backstop only: every network call inside the jobs already has its own timeout.
JOB_TIMEOUT_SECONDS = 1800
# The watch job checks every brand, so its backstop grows with them (photos alone may take 300 seconds each).
# A name search reads as many pages as a brand page (RC-27), so each one adds the same time again.
WATCH_TIMEOUT_SECONDS_PER_BRAND = 900
# After SIGTERM, how long a child gets to exit before SIGKILL.
KILL_GRACE_SECONDS = 10
# The seller lookup stops itself after 10 minutes; this ends one that hangs (RC-34d).
SELLER_LOOKUP_TIMEOUT_SECONDS = 900
TAIL_LINES = 20
# One runaway line (for example a dry-run HTML email) must not fill a notice email.
TAIL_LINE_CHARS = 500
TAIL_READ_BYTES = 64 * 1024
# How often the wait for a child looks at the stop flag.
POLL_SECONDS = 0.2
# The stamp reserve (D68): space set aside so a stamp can always be written, for the jobs that send email.
RESERVE_BYTES = 4096
# launchctl bootout (install, uninstall) sends SIGTERM; a closed terminal sends SIGHUP.
STOP_SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)

LABEL = "com.raincheck.local-runner"
REPO_ROOT = Path(__file__).resolve().parent.parent
ALL_KINDS = ("ebay", "deals", "watch")
# The job that checks the failed brands again (RC-31). It is part of "watch", not a kind of its own.
RETRY_JOB = "watch-retry"
MAX_RETRIES = 3
# Jobs that send email: their stamps get reserved space (D68).
EMAIL_JOBS = ("deals", "watch", RETRY_JOB)
# The jobs that read Yahoo, so they never run beside a price update of the website (RC-34c).
YAHOO_JOBS = ("deals", "watch", RETRY_JOB)
# Then the job goes ahead: an update may delay the daily check, but never cancel it.
YAHOO_LOCK_WAIT_SECONDS = 600
# Price updates stop this long before the window opens, until the daily check is done.
UPDATE_STOPS_BEFORE_WINDOW = dt.timedelta(minutes=30)

# These macOS folders are privacy protected: a launchd job cannot read them (D64).
PROTECTED_FOLDERS = (
    ("Desktop",),
    ("Documents",),
    ("Downloads",),
    ("Library", "Mobile Documents"),
)

OUTCOME_NOTES = {
    "failed": "The job failed.",
    "finished_with_errors": "The watch run finished but reported errors. It counts as done for today.",
    "sent_then_failed": (
        "The email was sent, then a later step failed. It will not be sent again today, "
        "but a later email may repeat some of its listings."
    ),
    "stamp_failed": "The job finished but its completion stamp could not be written.",
    "gave_up": "RainCheck stopped trying for today. The brands named below were not checked.",
    "file_not_updated": (
        "The retry email was sent, but the list of failed brands could not be updated. "
        "RainCheck will not try again today."
    ),
}


@dataclasses.dataclass(frozen=True)
class Settings:
    """Every path and zone the runner uses, so tests can point them all at tmp_path."""

    state_dir: Path
    log_dir: Path
    repo_root: Path
    local_zone: dt.tzinfo
    home: Path


@dataclasses.dataclass(frozen=True)
class Window:
    key: dt.date
    opens_at: dt.datetime
    closes_at: dt.datetime


@dataclasses.dataclass(frozen=True)
class Job:
    name: str
    argv: list
    cwd: Path
    timeout_seconds: int = JOB_TIMEOUT_SECONDS


@dataclasses.dataclass(frozen=True)
class JobResult:
    exit_code: int | None
    timed_out: bool
    output_tail: str


@dataclasses.dataclass(frozen=True)
class Notice:
    day: dt.date
    job: str
    outcome: str
    exit_code: int | None
    output_tail: str
    will_retry: bool
    # Only a timeout leaves exit_code empty on purpose, so the email needs this to say so.
    timed_out: bool = False
    timeout_seconds: int = JOB_TIMEOUT_SECONDS


class StopRequest:
    """Remembers the first stop signal.

    The handler only records it, and the main flow looks at the flag at safe points.
    Raising from inside a handler could land between starting a job and waiting for it
    (an orphaned job) or between a job's exit and its stamp (a lost stamp).
    """

    def __init__(self):
        self.signum = None

    @property
    def requested(self):
        return self.signum is not None

    def handler(self, signum, frame):
        # Later signals during cleanup are ignored: the first one decides the exit code.
        if self.signum is None:
            self.signum = signum


class JobSelectionError(ValueError):
    """RAINCHECK_LOCAL_JOBS names a job that does not exist."""


# ---- Settings -------------------------------------------------------------------------------------


def _zone_from_text(text):
    """A ZoneInfo for `Asia/Tokyo` or for a path ending in `zoneinfo/Asia/Tokyo`, otherwise None."""
    name = text.rpartition("zoneinfo/")[2]
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return None


def system_zone(environ=None, localtime_path="/etc/localtime"):
    """The Mac's own time zone, with daylight saving rules.

    A zone name is needed (not just today's UTC offset), because the opening time and the
    midnight cutoff must follow the clock changes.
    """
    environ = os.environ if environ is None else environ
    name = environ.get("TZ", "").strip().lstrip(":")
    zone = _zone_from_text(name) if name else None
    if zone is None:
        # macOS keeps the chosen zone as a symlink: /etc/localtime -> .../zoneinfo/America/New_York
        zone = _zone_from_text(os.path.realpath(localtime_path))
    if zone is not None:
        return zone
    # Last resort: today's fixed offset, which is right except across a clock change.
    return dt.datetime.now().astimezone().tzinfo


def load_settings(environ, home):
    home = Path(home)
    state = (environ.get("RAINCHECK_STATE_DIR") or "").strip()
    logs = (environ.get("RAINCHECK_LOG_DIR") or "").strip()
    return Settings(
        state_dir=Path(state) if state else home / "Library" / "Application Support" / "RainCheck",
        log_dir=Path(logs) if logs else home / "Library" / "Logs" / "RainCheck",
        repo_root=REPO_ROOT,
        local_zone=system_zone(environ),
        home=home,
    )


def utc_now():
    """The real clock; a module-level function so tests can replace it."""
    return dt.datetime.now(dt.timezone.utc)


# ---- Schedule window (D57, D58) --------------------------------------------------------------------


def schedule_window(now, settings):
    """The local day `now` belongs to, when its run opens, and when it closes."""
    zone = settings.local_zone
    key = now.astimezone(zone).date()
    # 09:00 in Tokyo falls on a different local date than the Tokyo date, so try the neighbours
    # and keep the instant whose local date is `key`.
    candidates = []
    for offset in (-1, 0, 1):
        tokyo_day = key + dt.timedelta(days=offset)
        opening = dt.datetime.combine(tokyo_day, SCHEDULE_TIME, tzinfo=SCHEDULE_ZONE).astimezone(zone)
        if opening.date() == key:
            candidates.append(opening)
    opens_at = min(candidates) if candidates else dt.datetime.combine(key, dt.time(0), tzinfo=zone)
    closes_at = dt.datetime.combine(key + dt.timedelta(days=1), dt.time(0), tzinfo=zone)
    return Window(key=key, opens_at=opens_at, closes_at=closes_at)


def _next_hour(instant, zone):
    """The next on-the-hour instant after `instant`, which is when launchd starts the runner again."""
    top_of_hour = instant.astimezone(zone).replace(minute=0, second=0, microsecond=0)
    return top_of_hour.astimezone(dt.timezone.utc) + dt.timedelta(hours=1)


def _elapsed_seconds():
    """A clock that never jumps and, on macOS, keeps counting while the Mac sleeps.

    time.monotonic() stops during sleep there, so a job that slept past midnight would seem to end before it.
    """
    return monotonic_time.clock_gettime(monotonic_time.CLOCK_MONOTONIC)


def _will_retry(instant, window, settings):
    return _next_hour(instant, settings.local_zone) < window.closes_at


# ---- Logs ------------------------------------------------------------------------------------------


def _runner_log_path(settings):
    return Path(settings.log_dir) / "runner.log"


def _log(settings, message):
    """Append one line to runner.log."""
    append_log_line(_runner_log_path(settings), message)


def append_log_line(path, message):
    """Append one line to a log; also print it when run from a terminal (never from launchd).

    The website server uses it for its own log (RC-34b).
    Best effort: a log that cannot be written must never stop a run or hide a real exit code,
    so the line goes to stderr instead (launchd keeps that in launchd.log).
    """
    line = f"{dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')} {message}"
    written = False
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        # Append only: RainCheck never truncates or deletes a log (D61).
        with open(path, "a", encoding="utf-8") as log_file:
            log_file.write(line + "\n")
        written = True
    except OSError:
        pass
    try:
        if not written or sys.stderr.isatty():
            print(line, file=sys.stderr)
    except OSError:
        pass


# ---- Completion stamps (D52) -----------------------------------------------------------------------


def _stamp_path(settings, day, job_name):
    return Path(settings.state_dir) / "stamps" / f"{day.isoformat()}.{job_name}.json"


def _stamp_exists(settings, day, job_name):
    # Existence alone means "complete", so a damaged stamp can never cause a rerun (and a resend).
    return _stamp_path(settings, day, job_name).exists()


def _write_stamp(settings, day, job_name, outcome, exit_code, started_at, finished_at):
    data = {
        "job": job_name,
        "day": day.isoformat(),
        "outcome": outcome,
        "exit_code": exit_code,
        "started_at": started_at.isoformat(timespec="seconds"),
        "finished_at": finished_at.isoformat(timespec="seconds"),
    }
    state_files.write_json_atomically(_stamp_path(settings, day, job_name), data)


def _ensure_state_dir(settings):
    state_dir = Path(settings.state_dir)
    if not state_dir.exists():
        state_dir.mkdir(parents=True)
        # chmod after mkdir, because mkdir's mode argument is reduced by the umask.
        os.chmod(state_dir, 0o700)


# ---- The locks (D56, RC-34c) --------------------------------------------------------------------------------


def _try_lock(path):
    """An open descriptor that holds the lock on this file, or None while something else holds it."""
    fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        # The operating system drops a flock when the process dies, so the lock cannot go stale.
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        return None
    except BaseException:
        os.close(fd)
        raise
    return fd


def _take_lock(settings):
    """Return an open lock file descriptor, or None when another runner holds the lock."""
    _ensure_state_dir(settings)
    return _try_lock(Path(settings.state_dir) / "runner.lock")


def try_yahoo_lock(settings):
    """Like _take_lock, for yahoo.lock: one reader of Yahoo at a time, the runner or a price update."""
    _ensure_state_dir(settings)
    return _try_lock(Path(settings.state_dir) / "yahoo.lock")


@contextlib.contextmanager
def _yahoo_turn(settings, job_name, stop):
    """Hold yahoo.lock around a job that reads Yahoo, after waiting for a running price update."""
    fd = None
    if job_name in YAHOO_JOBS:
        deadline = _elapsed_seconds() + YAHOO_LOCK_WAIT_SECONDS
        try:
            fd = try_yahoo_lock(settings)
            if fd is None:
                _log(settings, f"yahoo.lock is taken, so {job_name} waits")
            while fd is None and not stop.requested and _elapsed_seconds() < deadline:
                monotonic_time.sleep(POLL_SECONDS)
                fd = try_yahoo_lock(settings)
            if fd is None and not stop.requested:
                _log(settings, f"yahoo.lock is still taken, so {job_name} goes ahead")
        except Exception as error:
            # The lock only protects Yahoo from two readers; a broken one must never cost the daily email.
            _log(settings, f"could not use yahoo.lock ({type(error).__name__}), so {job_name} goes ahead")
    try:
        yield
    finally:
        if fd is not None:
            os.close(fd)


# ---- Job selection and the job list (D51, D66, D67) ------------------------------------------------


def select_kinds(value):
    """Turn RAINCHECK_LOCAL_JOBS into a set of job kinds; unset or blank means all of them."""
    if value is None or not value.strip():
        return set(ALL_KINDS)
    names = {name.strip() for name in value.split(",") if name.strip()}
    unknown = sorted(names - set(ALL_KINDS))
    if not names or unknown:
        raise JobSelectionError(
            f"RAINCHECK_LOCAL_JOBS has no valid job names: {value!r}. "
            f"Use a comma-separated list of: {', '.join(ALL_KINDS)}."
        )
    return names


def _watch_timeout_seconds(brands):
    sources = len(brands) + sum(len(brand.name_searches) for brand in brands)
    return max(JOB_TIMEOUT_SECONDS, WATCH_TIMEOUT_SECONDS_PER_BRAND * sources)


def build_jobs(settings, kinds, day=None):
    """The selected jobs in the fixed order, and a message if the watch config could not be read.

    day is the day this attempt's stamps use. The watch job gets it, so its check is saved for the website.
    """
    src = Path(settings.repo_root) / "src"
    cwd = Path(settings.repo_root)
    jobs = []
    watch_problem = None
    if "ebay" in kinds:
        jobs.append(Job("ebay", [sys.executable, str(src / "ebay_pricing.py")], cwd))
    if "deals" in kinds:
        jobs.append(Job("deals", [sys.executable, str(src / "yahoo_scrape.py")], cwd))
    if "watch" in kinds:
        try:
            loaded = watch_config.load_watch_config()
        except watch_config.WatchConfigError as error:
            # The class name goes in the notice; the message (a path and field names) only in the log.
            watch_problem = (type(error).__name__, str(error))
        else:
            # One job for every brand, because they share one email (RC-26). Only the runner passes --email:
            # typing the plain command by hand never uses up a listing.
            website = [] if day is None else ["--website-day", day.isoformat()]
            jobs.append(
                Job(
                    "watch",
                    [sys.executable, str(src / "watch_run.py"), "--all-brands", "--email", *website],
                    cwd,
                    _watch_timeout_seconds(loaded.config.brands.values()),
                )
            )
    return jobs, watch_problem


# ---- Failed brands and their retries (RC-31) --------------------------------------------------------


def _failed_path(settings, day):
    return Path(settings.state_dir) / "stamps" / f"{day.isoformat()}.watch-failed.json"


def _retry_count_path(settings, day):
    return Path(settings.state_dir) / "stamps" / f"{day.isoformat()}.watch-retry-count.json"


def _listed_brand_ids(settings, day):
    """The brand IDs in the day's failed-brands file.  A file that cannot be trusted means no retry."""
    try:
        return state_files.read_failed_brand_ids(_failed_path(settings, day))
    except (OSError, ValueError) as error:
        _log(settings, f"watch-failed file could not be read ({type(error).__name__}), so there is no retry")
        return []


def _waiting_brands(settings, day):
    """The configured brands that wait for a retry, in config order."""
    ids = _listed_brand_ids(settings, day)
    if not ids:
        return []
    try:
        loaded = watch_config.load_watch_config()
    except watch_config.WatchConfigError:
        return []  # the watch-config notice already reports it
    return [brand for brand in loaded.config.brands.values() if brand.yahoo_brand_id in ids]


def _retry_is_waiting(settings, day):
    # Only after the first run is stamped: until then, the whole watch job is what runs again.
    if not _stamp_exists(settings, day, "watch") or _stamp_exists(settings, day, RETRY_JOB):
        return []
    return _waiting_brands(settings, day)


def _retry_job(settings, day, watch_job, brands):
    return Job(
        RETRY_JOB,
        watch_job.argv + ["--retry", "--failed-file", str(_failed_path(settings, day))],
        watch_job.cwd,
        _watch_timeout_seconds(brands),
    )


def _retries_used(settings, day):
    path = _retry_count_path(settings, day)
    try:
        count = state_files.read_json(path)["count"]
        if type(count) is int and count >= 0:
            return count
    except FileNotFoundError:
        return 0
    except (OSError, ValueError, KeyError, TypeError):
        pass
    # A counter that cannot be read counts as used up, so it can never cause endless tries.
    _log(settings, f"the {RETRY_JOB} count file is damaged, so no retry is left")
    return MAX_RETRIES


def daily_check_is_due(now, settings):
    """True from 18:30 until the day's check is stamped and no retry waits: then no price update reads Yahoo (RC-34c)."""
    window = schedule_window(now, settings)
    if now < window.opens_at - UPDATE_STOPS_BEFORE_WINDOW:
        return False
    return not _stamp_exists(settings, window.key, "watch") or bool(_retry_is_waiting(settings, window.key))


# ---- Database preflight (D49) ----------------------------------------------------------------------


def database_preflight():
    """None when the local database opens at the right schema version, otherwise a message."""
    try:
        db.get_connection().close()
    except db.SchemaVersionError as error:
        return str(error)
    except sqlite3.Error as error:
        # Class name only: the message of a SQLite error can carry file paths or SQL text.
        return f"could not open the database ({type(error).__name__})"
    return None


# ---- Execution (D66) -------------------------------------------------------------------------------


def _clean(text):
    """Replace control characters other than newline, so a job cannot garble a terminal or an email."""
    return "".join(
        " " if unicodedata.category(char) == "Cc" and char != "\n" else char for char in text
    )


def _framing_line(kind, name, detail=""):
    stamp = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    return f"--- {stamp} {kind} {name}{detail} ---\n"


def _ensure_newline(fd):
    """A child's last line may have no newline; add one so the framing lines stay on their own line."""
    size = os.fstat(fd).st_size
    if size and os.pread(fd, 1, size - 1) != b"\n":
        os.write(fd, b"\n")


def _write_framing(fd, kind, name, detail=""):
    """Write a start or end line.  Best effort: a full or broken log must not change a job's result."""
    try:
        _ensure_newline(fd)
        os.write(fd, _framing_line(kind, name, detail).encode("utf-8"))
    except OSError:
        pass


def _open_log(settings):
    """The descriptor the child writes to; /dev/null when runner.log cannot be opened."""
    try:
        Path(settings.log_dir).mkdir(parents=True, exist_ok=True)
        # O_APPEND: the child inherits this descriptor, and every write lands at the end of the file.
        return os.open(_runner_log_path(settings), os.O_RDWR | os.O_APPEND | os.O_CREAT, 0o600)
    except OSError:
        return os.open(os.devnull, os.O_RDWR)


def _stop_process_group(proc):
    """SIGTERM the whole group, wait, then SIGKILL whatever is left (the job may have started children).

    Returns False when the first signal could not be delivered, which means the job had already exited.
    """
    delivered = True
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        # macOS raises PermissionError, not ProcessLookupError, for a group whose only process
        # has exited but has not been waited for yet.  Either way there is nothing left to stop.
        delivered = False
    try:
        proc.wait(timeout=KILL_GRACE_SECONDS)
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    proc.wait()
    return delivered


def _wait_for_child(proc, timeout_seconds, stop):
    """Wait for the child in short steps so a stop signal is noticed promptly.  Returns True on timeout."""
    deadline = monotonic_time.monotonic() + timeout_seconds
    while True:
        try:
            # Waiting first means a child that already exited keeps its real exit code.
            proc.wait(timeout=POLL_SECONDS)
            return False
        except subprocess.TimeoutExpired:
            pass
        if stop.requested:
            _stop_process_group(proc)
            return False
        if monotonic_time.monotonic() >= deadline:
            # If nothing was left to signal, the job finished just before the deadline: keep its real exit code.
            return _stop_process_group(proc)


def _tail_since(fd, offset):
    size = os.fstat(fd).st_size
    start = max(offset, size - TAIL_READ_BYTES)
    data = os.pread(fd, max(size - start, 0), start)
    lines = data.decode("utf-8", errors="replace").splitlines()[-TAIL_LINES:]
    return _clean("\n".join(line[:TAIL_LINE_CHARS] for line in lines))


def make_executor(settings, timeout_seconds=None, stop=None):
    """Build `execute(job)`: runs the job as a child process and appends its output to runner.log.

    timeout_seconds replaces every job's own limit; tests use it.
    """
    stop = stop or StopRequest()

    def execute(job):
        fd = _open_log(settings)
        try:
            _write_framing(fd, "start", job.name)
            offset = os.fstat(fd).st_size
            # Unbuffered output, so a job killed by the timeout still leaves its lines in the log.
            environment = {**os.environ, "PYTHONUNBUFFERED": "1"}
            try:
                proc = subprocess.Popen(
                    [str(part) for part in job.argv],
                    cwd=str(job.cwd),
                    env=environment,
                    stdin=subprocess.DEVNULL,
                    stdout=fd,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,  # its own process group, so a timeout can stop every child
                )
            except OSError as error:
                _write_framing(fd, "end", job.name, " exit=not-started")
                return JobResult(exit_code=None, timed_out=False, output_tail=type(error).__name__)
            try:
                limit = job.timeout_seconds if timeout_seconds is None else timeout_seconds
                timed_out = _wait_for_child(proc, limit, stop)
            except BaseException:
                # Whatever interrupts the wait, never leave a running job behind.
                _stop_process_group(proc)
                raise
            # From here the child has exited, so nothing below may lose its real exit code.
            try:
                tail = _tail_since(fd, offset)
            except OSError:
                tail = ""
            shown = "timeout" if timed_out else str(proc.returncode)
            _write_framing(fd, "end", job.name, f" exit={shown}")
            return JobResult(
                exit_code=None if timed_out else proc.returncode,
                timed_out=timed_out,
                output_tail=tail,
            )
        finally:
            try:
                os.close(fd)
            except OSError:
                pass

    return execute


# ---- Outcomes and notifications (D55, D59, D60, D62, D63) ------------------------------------------


def classify(job_name, result):
    """One of ok, finished_with_errors, sent_then_failed, or failed (the table in the spec)."""
    if result.timed_out or result.exit_code is None:
        return "failed"
    if result.exit_code == 0:
        return "ok"
    if result.exit_code == 3 and job_name in ("watch", RETRY_JOB):
        return "finished_with_errors"
    # exit 4 means "the email was sent, but marking it as sent failed", so a retry would send it twice
    if result.exit_code == 4 and job_name in EMAIL_JOBS:
        return "sent_then_failed"
    return "failed"


def _notice_text(notice, settings):
    if notice.timed_out:
        exit_text = f"timed out after {notice.timeout_seconds} seconds"
    elif notice.exit_code is None:
        exit_text = "none"
    else:
        exit_text = str(notice.exit_code)
    retry_text = "yes, at the next hourly start" if notice.will_retry else "no"
    return [
        ("Job", notice.job),
        ("Outcome", notice.outcome),
        ("Day", notice.day.isoformat()),
        ("Exit code", exit_text),
        ("Will retry today", retry_text),
        ("Log", str(_runner_log_path(settings))),
    ]


def notify_by_email(notice, settings):
    """Email one notice; a Gmail failure goes to runner.log only (D59), never an exception."""
    subject = f"RainCheck problem: {notice.job} {notice.outcome} for {notice.day.isoformat()}"
    fields = _notice_text(notice, settings)
    note = OUTCOME_NOTES.get(notice.outcome, "")
    text_lines = ([note, ""] if note else []) + [f"{label}: {value}" for label, value in fields]
    text_lines += ["", "Last output:", notice.output_tail]
    text = "\n".join(text_lines)
    # Every value is escaped: the output tail comes from a job and may contain markup.
    items = "".join(
        f"<li>{html.escape(label, quote=True)}: {html.escape(value, quote=True)}</li>"
        for label, value in fields
    )
    body = (
        f"<html><body><h2>{html.escape(subject, quote=True)}</h2>"
        f"<p>{html.escape(note, quote=True)}</p><ul>{items}</ul>"
        f"<p>Last output:</p><pre>{html.escape(notice.output_tail, quote=True)}</pre></body></html>"
    )
    try:
        sent = sendemail.send_email(subject, body, text)
    except Exception as error:
        _log(settings, f"notice for {notice.job} could not be emailed ({type(error).__name__})")
        return
    if not sent:
        _log(settings, f"notice for {notice.job} could not be emailed (send_email returned False)")


# ---- Run attempt -----------------------------------------------------------------------------------


def run_attempt(*, now, settings, execute, notify, preflight, force=False, stop=None):
    """One attempt: run every selected job that has no stamp for today.  Returns 0 if none is pending after."""
    stop = stop or StopRequest()
    window = schedule_window(now, settings)
    # Checked before the lock, so a broken state folder cannot email you every hour before the window opens.
    if now < window.opens_at and not force:
        _log(settings, f"the window for {window.key} has not opened yet; nothing to do")
        return 0
    try:
        lock_fd = _take_lock(settings)
    except OSError as error:
        problem = f"could not open the state folder or lock file ({type(error).__name__})"
        _log(settings, f"preflight failed: {problem}")
        _send(
            notify,
            settings,
            Notice(window.key, "preflight", "failed", None, problem, _will_retry(now, window, settings)),
        )
        return 1
    if lock_fd is None:
        _log(settings, "another RainCheck run is in progress; exiting")
        return 0
    try:
        return _locked_attempt(now, window, settings, execute, notify, preflight, stop)
    finally:
        os.close(lock_fd)


def _send(notify, settings, notice):
    # A broken notifier must not stop the remaining jobs or change a stamp.
    try:
        notify(notice)
    except Exception as error:
        _log(settings, f"notice for {notice.job} could not be emailed ({type(error).__name__})")


def _reserve_path(settings, day, job_name):
    return Path(settings.state_dir) / "stamps" / f"{day.isoformat()}.{job_name}.reserve"


def _write_reserve(settings, day, job_name):
    """Set aside disk space before the email can be sent, so that its stamp can always be written (D68)."""
    path = _reserve_path(settings, day, job_name)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as reserve_file:
        reserve_file.write(bytes(RESERVE_BYTES))
        reserve_file.flush()
        os.fsync(reserve_file.fileno())


def _remove_reserve(settings, day, job_name):
    # Never fatal: a leftover reserve is not a stamp, and the next start overwrites it.
    try:
        _reserve_path(settings, day, job_name).unlink(missing_ok=True)
    except OSError:
        pass


def _stamp_or_notice(settings, window, job, outcome, result, started_at, finished_at, reserved):
    """Write the stamp.  Returns None when it exists afterwards, otherwise the notice to send."""
    try:
        _write_stamp(settings, window.key, job.name, outcome, result.exit_code, started_at, finished_at)
        return None
    except OSError as error:
        stamp_error = type(error).__name__
    _log(settings, f"could not write the stamp for {job.name} ({stamp_error})")
    will_retry = _will_retry(finished_at, window, settings)
    text = f"could not write the completion stamp ({stamp_error})"
    if reserved:
        try:
            # A rename needs no new disk space, and any file at the stamp path counts as complete.
            os.replace(_reserve_path(settings, window.key, job.name), _stamp_path(settings, window.key, job.name))
            text += "; the reserved file was renamed into its place, so the email will not be sent again"
            # The watch job is done now, but the brands it could not check are still tried again (RC-31).
            missed = _retry_is_waiting(settings, window.key) if job.name == "watch" else []
            will_retry = will_retry and bool(missed)
            if missed:
                text += f". Not checked yet: {', '.join(brand.name for brand in missed)}"
        except OSError as rename_error:
            text += f" and the reserved file could not be renamed either ({type(rename_error).__name__}). "
            if outcome == "gave_up":
                text += "Free disk space, or this notice may come again at the next hourly start."
                return Notice(window.key, job.name, "stamp_failed", result.exit_code, text, will_retry)
            # Name the exact value: an empty RAINCHECK_LOCAL_JOBS means all three jobs, so "remove watch"
            # could turn the old deal email back on.
            keep = "watch" if job.name == "deals" else "ebay"
            text += (
                "The email was sent and may be sent again at the next hourly start. "
                f"To prevent that, free disk space, or set RAINCHECK_LOCAL_JOBS={keep} in .env"
            )
    return Notice(window.key, job.name, "stamp_failed", result.exit_code, text, will_retry)


def _execute(settings, execute, job):
    try:
        return execute(job)
    except Exception as error:
        # A bug in the executor is treated like any other failed job, so later jobs still run.
        _log(settings, f"executing {job.name} raised {type(error).__name__}")
        return JobResult(exit_code=None, timed_out=False, output_tail=type(error).__name__)


def _report(notify, settings, stop, notice):
    if stop.requested:
        # A deliberate stop sends no email, but the problem must still be findable in the log.
        # The job's output tail is already in the log, so only a stamp_failed notice repeats its text.
        detail = f": {notice.output_tail}" if notice.outcome == "stamp_failed" else ""
        _log(settings, f"notice suppressed by the stop: {notice.job} {notice.outcome}{detail}")
    else:
        _send(notify, settings, notice)


def _prepare_first_watch_run(settings, window, job, started_at):
    """Drop the day's older retry files, and ask for a new list only if a retry could still run."""
    path = _failed_path(settings, window.key)
    cleared = True
    # They are left over when the watch stamp was deleted by hand; an old stamp or count would block a new retry.
    for old in (path, _retry_count_path(settings, window.key), _stamp_path(settings, window.key, RETRY_JOB)):
        try:
            old.unlink(missing_ok=True)
        except OSError as error:
            cleared = False
            _log(settings, f"could not remove the old {old.name} ({type(error).__name__})")
    # Without the file the email makes no promise of a retry.
    if not cleared or not _will_retry(started_at, window, settings):
        return job
    return dataclasses.replace(job, argv=job.argv + ["--failed-file", str(path)])


def _run_retry(settings, window, job, brands, execute, current, notify, stop):
    """One retry of the failed brands (RC-31), including the decision to give up for the day."""
    listed_before = _listed_brand_ids(settings, window.key)
    used = _retries_used(settings, window.key)
    started_at = current()
    names = ", ".join(brand.name for brand in brands)

    def problem(outcome, will_retry, result):
        return Notice(
            window.key, job.name, outcome, result.exit_code, result.output_tail, will_retry,
            timed_out=result.timed_out, timeout_seconds=job.timeout_seconds,
        )

    def stamp(outcome, result, finished_at):
        notice = _stamp_or_notice(settings, window, job, outcome, result, started_at, finished_at, True)
        if notice is not None:
            _report(notify, settings, stop, notice)

    def give_up(missed, result, finished_at):
        missed_names = ", ".join(brand.name for brand in missed)
        _log(settings, f"{job.name}: giving up for {window.key}; not checked: {missed_names}")
        stamp("gave_up", result, finished_at)
        tail = f"Not checked today: {missed_names}.\n\n{result.output_tail}".strip()
        _report(notify, settings, stop, problem("gave_up", False, dataclasses.replace(result, output_tail=tail)))

    if used >= MAX_RETRIES:
        give_up(brands, JobResult(None, False, ""), started_at)
        return
    try:
        # Counted before the job starts, so a crash still uses up a retry.
        state_files.write_json_atomically(_retry_count_path(settings, window.key), {"count": used + 1})
    except OSError as error:
        _log(settings, f"could not save the {job.name} count ({type(error).__name__})")
        text = f"The retry of {names} did not run because its count could not be saved ({type(error).__name__})."
        will_retry = _will_retry(started_at, window, settings)
        _report(notify, settings, stop, problem("failed", will_retry, JobResult(None, False, text)))
        return

    result = _execute(settings, execute, job)
    finished_at = current()
    outcome = classify(job.name, result)
    listed_after = _listed_brand_ids(settings, window.key)
    # Compared with the brands loaded before the job: a config broken meanwhile must not look like "none left".
    left = [brand for brand in brands if brand.yahoo_brand_id in listed_after]
    last_try = used + 1 >= MAX_RETRIES or not _will_retry(finished_at, window, settings)

    if outcome != "failed" and left and listed_after == listed_before:
        # A sent retry always shortens the list, so an unchanged one was not saved: stop here.
        stamp(outcome, result, finished_at)
        told = outcome if outcome == "sent_then_failed" else "file_not_updated"
        _report(notify, settings, stop, problem(told, False, result))
    elif left:
        # A stop is not a reason to give up: the next start decides.
        giving_up = last_try and not (stop.requested and outcome == "failed")
        # While a brand waits, the only problem worth a notice of its own is an unrecorded email.
        if outcome == "sent_then_failed":
            _report(notify, settings, stop, problem(outcome, not giving_up, result))
        if giving_up:
            give_up(left, result, finished_at)
    else:
        if outcome != "failed":
            stamp(outcome, result, finished_at)
        if outcome != "ok":
            _report(notify, settings, stop, problem(outcome, False, result))


def _start_seller_lookup(settings, window, execute, stop):
    """Start the website's seller lookup after the day's check (RC-34d).

    Its result changes nothing: no stamp, no notice, no second try, and not the attempt's return value.
    A step of its own, so that one which hangs cannot turn a sent email into a failed job.
    """
    if stop.requested or sendemail.is_dry_run():
        return
    # only when the email left, and no brand waits for a retry
    if not _stamp_exists(settings, window.key, "watch") or _retry_is_waiting(settings, window.key):
        return
    root = Path(settings.repo_root)
    argv = [sys.executable, str(root / "src" / "seller_lookup.py")]
    _execute(settings, execute, Job("sellers", argv, root, SELLER_LOOKUP_TIMEOUT_SECONDS))


def _locked_attempt(now, window, settings, execute, notify, preflight, stop):
    # The jobs read the same .env; loading it here also lets it set RAINCHECK_LOCAL_JOBS and the DB path.
    load_dotenv(dotenv_path=Path(settings.repo_root) / ".env", override=False)
    problem = None
    jobs, watch_problem, pending, watch_job, waiting = [], None, [], None, []
    try:
        kinds = select_kinds(os.environ.get("RAINCHECK_LOCAL_JOBS"))
    except JobSelectionError as error:
        problem = str(error)
    else:
        jobs, watch_problem = build_jobs(settings, kinds, window.key)
        pending = [job for job in jobs if not _stamp_exists(settings, window.key, job.name)]
        # Decided before any job runs, so a retry never starts in the attempt of the first run.
        watch_job = next((job for job in jobs if job.name == "watch"), None)
        if watch_job is not None:
            waiting = _retry_is_waiting(settings, window.key)
            if waiting:
                pending.append(_retry_job(settings, window.key, watch_job, waiting))
        if not pending and not watch_problem:
            _log(settings, f"every selected job is done for {window.key}; nothing to do")
            return 0

    started = _elapsed_seconds()

    def current():
        # `now` is when the attempt began; a long job moves "now" forward.
        return now + dt.timedelta(seconds=_elapsed_seconds() - started)

    if sendemail.is_dry_run():
        _log(settings, "DRY RUN is on: no email is sent")

    # A stop is looked for before each slow step.  A deliberate stop sends no notice.
    if stop.requested:
        return 1
    if problem is None:
        problem = preflight()
    if stop.requested:
        return 1
    if problem:
        _log(settings, f"preflight failed: {problem}")
        _send(
            notify,
            settings,
            Notice(window.key, "preflight", "failed", None, problem, _will_retry(current(), window, settings)),
        )
        return 1

    if watch_problem:
        class_name, message = watch_problem
        _log(settings, f"watch config problem: {message}")
        _send(
            notify,
            settings,
            Notice(
                window.key,
                "watch-config",
                "failed",
                None,
                f"{class_name}: the watch config could not be loaded",
                _will_retry(current(), window, settings),
            ),
        )

    _log(settings, f"attempt for {window.key}: pending {', '.join(job.name for job in pending) or 'none'}")
    for job in pending:
        if stop.requested:
            break
        # Before the start time is taken, so the retry and stamp decisions see the time after the wait.
        with _yahoo_turn(settings, job.name, stop):
            if stop.requested:
                break
            # Only the jobs that send email need a reserve: the eBay job is safe to rerun if its stamp is lost.
            reserved = job.name in EMAIL_JOBS
            if reserved:
                try:
                    _write_reserve(settings, window.key, job.name)
                except OSError as error:
                    _log(settings, f"could not reserve the stamp for {job.name} ({type(error).__name__})")
                    _send(
                        notify,
                        settings,
                        Notice(
                            window.key,
                            job.name,
                            "failed",
                            None,
                            "The email was not sent because its completion stamp could not be saved "
                            f"({type(error).__name__}).",
                            _will_retry(current(), window, settings),
                        ),
                    )
                    continue
            if job.name == RETRY_JOB:
                _run_retry(settings, window, job, waiting, execute, current, notify, stop)
                _remove_reserve(settings, window.key, job.name)
                continue
            started_at = current()
            if job.name == "watch":
                job = _prepare_first_watch_run(settings, window, job, started_at)
            result = _execute(settings, execute, job)
            finished_at = current()
            outcome = classify(job.name, result)
            notice = None
            if outcome != "failed":
                # Even when a signal arrived while the job ran, a complete outcome is stamped.
                notice = _stamp_or_notice(
                    settings, window, job, outcome, result, started_at, finished_at, reserved
                )
            if reserved:
                _remove_reserve(settings, window.key, job.name)
            if notice is None:
                if outcome == "ok":
                    continue
                # Exit 3 and exit 4 from the watch job, and exit 4 from deals, are done for the day, so they are not retried.
                # A watch run that left a failed brand behind is retried too, for that brand only.
                brands_wait = job.name == "watch" and bool(_retry_is_waiting(settings, window.key))
                start_fits = _will_retry(finished_at, window, settings)
                retry = (outcome == "failed" or brands_wait) and start_fits
                if brands_wait and not start_fits:
                    # The run outlasted the last hourly start. This notice names the brands, so only the stamp is missing.
                    try:
                        _write_stamp(settings, window.key, RETRY_JOB, "gave_up", None, finished_at, finished_at)
                    except OSError as error:
                        _log(settings, f"could not write the stamp for {RETRY_JOB} ({type(error).__name__})")
                notice = Notice(
                    window.key,
                    job.name,
                    outcome,
                    result.exit_code,
                    result.output_tail,
                    retry,
                    timed_out=result.timed_out,
                    timeout_seconds=job.timeout_seconds,
                )
            _report(notify, settings, stop, notice)

    # after all stamps and notices, and only in an attempt that ran the watch job or its retry
    if any(job.name in ("watch", RETRY_JOB) for job in pending):
        _start_seller_lookup(settings, window, execute, stop)

    still_pending = any(not _stamp_exists(settings, window.key, job.name) for job in jobs)
    retry_waiting = watch_job is not None and bool(_retry_is_waiting(settings, window.key))
    return 1 if (still_pending or watch_problem or retry_waiting) else 0


# ---- The launchd agent (D50, D61, D64, D65) --------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class Agent:
    """What differs between the runner's launchd agent and the website's (RC-34b)."""

    label: str
    script: str  # the file in src/ that launchd starts with `run`
    output_log: str  # where launchd puts what the script prints
    when: dict  # the launchd keys, besides RunAtLoad, that say when it runs
    installed_note: str
    uninstalled_note: str


RUNNER_AGENT = Agent(
    label=LABEL,
    script="local_runner.py",
    output_log="launchd.log",
    # Every hour on the hour; launchd also runs it once on wake if a start was missed in sleep.
    when={"StartCalendarInterval": [{"Minute": 0}]},
    installed_note="The first run starts now if today's window is open, then every hour on the hour.",
    uninstalled_note="Uninstalled. Stamps and logs were left in place.",
)


def render_plist(*, python, repo_root, log_dir, agent=RUNNER_AGENT):
    """The LaunchAgent property list, as XML bytes."""
    repo_root, log_dir = Path(repo_root), Path(log_dir)
    plist = {
        "Label": agent.label,
        # `python` is used exactly as given: resolving a venv's symlink would lose its packages.
        "ProgramArguments": [str(python), str(repo_root / "src" / agent.script), "run"],
        "WorkingDirectory": str(repo_root),
        # A start at login covers a Mac that was shut down at the scheduled time.
        "RunAtLoad": True,
        **agent.when,
        "StandardOutPath": str(log_dir / agent.output_log),
        "StandardErrorPath": str(log_dir / agent.output_log),
    }
    return plistlib.dumps(plist)


def _plist_path(settings, agent):
    return Path(settings.home) / "Library" / "LaunchAgents" / f"{agent.label}.plist"


def default_run_command(argv):
    return subprocess.run(argv, capture_output=True, text=True, timeout=30)


def _protected_folder(settings):
    repo = Path(settings.repo_root).resolve()
    home = Path(settings.home).resolve()
    for parts in PROTECTED_FOLDERS:
        # Resolved too: ~/Desktop can be a symlink, and the checkout's real path is inside its target.
        folder = home.joinpath(*parts).resolve()
        if repo == folder or repo.is_relative_to(folder):
            return folder
    return None


def _launchctl(run_command, verb, argv_tail):
    """Run one launchctl command.  Returns (result, None), or (None, a one-line error) if it could not run."""
    try:
        return run_command(["launchctl", verb, *argv_tail]), None
    except (subprocess.TimeoutExpired, OSError) as error:
        return None, f"Error: launchctl {verb} could not run ({type(error).__name__})."


def command_install(settings, run_command, agent=RUNNER_AGENT):
    protected = _protected_folder(settings)
    if protected is not None:
        print(
            f"Error: this checkout is inside {protected}, which macOS keeps private from background jobs. "
            'Move the checkout first: see the README section "Running daily on your Mac (RC-25)".',
            file=sys.stderr,
        )
        return 1
    path = _plist_path(settings, agent)
    domain = f"gui/{os.getuid()}"
    # Boot out any installed copy first (D69), which also stops a run in progress.
    # A non-zero exit is normal here: it means nothing was installed.
    _, problem = _launchctl(run_command, "bootout", [f"{domain}/{agent.label}"])
    if problem:
        print(problem, file=sys.stderr)
        return 1
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        Path(settings.log_dir).mkdir(parents=True, exist_ok=True)
        path.write_bytes(
            render_plist(
                python=Path(sys.executable), repo_root=settings.repo_root, log_dir=settings.log_dir, agent=agent
            )
        )
    except OSError as error:
        # bootout already ran, so say plainly that nothing is installed now.
        print(
            f"Error: could not write the launch agent ({type(error).__name__}), so it is not installed. "
            "Fix the folder and run install again.",
            file=sys.stderr,
        )
        return 1
    result, problem = _launchctl(run_command, "bootstrap", [domain, str(path)])
    if problem:
        print(problem, file=sys.stderr)
        return 1
    if result.returncode != 0:
        # bootout can return before launchd has fully finished, so a second try usually works.
        print(
            f"Error: launchctl bootstrap failed (exit {result.returncode}). "
            "Wait a few seconds and run install again.",
            file=sys.stderr,
        )
        return 1
    print(f"Installed {path}")
    print(agent.installed_note)
    return 0


def command_uninstall(settings, run_command, agent=RUNNER_AGENT):
    result, problem = _launchctl(run_command, "bootout", [f"gui/{os.getuid()}/{agent.label}"])
    if problem:
        # Keep the plist: removing it while the agent may still be loaded would leave it half uninstalled.
        print(problem, file=sys.stderr)
        return 1
    if result.returncode != 0:
        # Most often "not loaded", which is fine: the goal is that it is not loaded.
        print(f"launchctl bootout returned {result.returncode} (the agent was probably not loaded)")
    _plist_path(settings, agent).unlink(missing_ok=True)
    print(agent.uninstalled_note)
    return 0


# ---- Status ----------------------------------------------------------------------------------------


def _format_time(instant, settings):
    return instant.astimezone(settings.local_zone).strftime("%Y-%m-%d %H:%M %Z")


def _job_status_line(settings, day, name):
    path = _stamp_path(settings, day, name)
    if not path.exists():
        return f"{name}: pending"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        finished = dt.datetime.fromisoformat(data["finished_at"])
        return (
            f"{name}: done {data['outcome']} at {_format_time(finished, settings)} "
            f"(exit {data['exit_code']})"
        )
    except (OSError, ValueError, KeyError, TypeError):
        return f"{name}: done (unreadable stamp)"


def command_status(settings, now):
    load_dotenv(dotenv_path=Path(settings.repo_root) / ".env", override=False)
    window = schedule_window(now, settings)
    print(
        f"Day {window.key}: opens {_format_time(window.opens_at, settings)}, "
        f"closes {_format_time(window.closes_at, settings)}"
    )
    try:
        kinds = select_kinds(os.environ.get("RAINCHECK_LOCAL_JOBS"))
    except JobSelectionError as error:
        print(f"Problem: {error}")
        kinds = set(ALL_KINDS)
    _, watch_problem = build_jobs(settings, kinds)
    for kind in ("ebay", "deals"):
        if kind in kinds:
            print(_job_status_line(settings, window.key, kind))
        else:
            print(f"{kind}: not selected")
    if "watch" not in kinds:
        print("watch: not selected")
    elif watch_problem:
        print(f"watch: pending ({watch_problem[0]}: the watch config could not be loaded)")
    else:
        print(_job_status_line(settings, window.key, "watch"))
        # shown only on a day with a retry
        if _stamp_exists(settings, window.key, RETRY_JOB):
            print(_job_status_line(settings, window.key, RETRY_JOB))
        else:
            waiting = _retry_is_waiting(settings, window.key)
            if waiting:
                print(f"{RETRY_JOB}: pending ({', '.join(brand.name for brand in waiting)})")
    return 0


# ---- Command line ----------------------------------------------------------------------------------


def _build_parser():
    parser = argparse.ArgumentParser(description="Run RainCheck's daily jobs on this Mac.")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="run one attempt")
    run.add_argument("--now", action="store_true", help="run pending jobs even before the window opens")
    commands.add_parser("status", help="show today's window and each job's state")
    commands.add_parser("install", help="install the launchd agent")
    commands.add_parser("uninstall", help="remove the launchd agent")
    return parser


def main(
    argv=None,
    *,
    settings=None,
    clock=None,
    execute=None,
    notify=None,
    preflight=None,
    run_command=None,
):
    """Every collaborator can be injected, so tests never touch the real clock, jobs, email, or launchctl."""
    args = _build_parser().parse_args(argv)
    if settings is None:
        # Read .env first so it can also set RAINCHECK_STATE_DIR and RAINCHECK_LOG_DIR.
        load_dotenv(dotenv_path=REPO_ROOT / ".env", override=False)
        settings = load_settings(os.environ, Path.home())
    clock = clock or utc_now

    if args.command == "status":
        return command_status(settings, clock())
    if args.command == "install":
        return command_install(settings, run_command or default_run_command)
    if args.command == "uninstall":
        return command_uninstall(settings, run_command or default_run_command)
    return _run_command(args, settings, clock, execute, notify, preflight)


def _run_command(args, settings, clock, execute, notify, preflight):
    """The `run` command: install the stop handlers, run one attempt, and restore the old handlers."""
    stop = StopRequest()
    previous = {number: signal.signal(number, stop.handler) for number in STOP_SIGNALS}
    try:
        code = run_attempt(
            now=clock(),
            settings=settings,
            execute=execute or make_executor(settings, stop=stop),
            notify=notify or (lambda notice: notify_by_email(notice, settings)),
            preflight=preflight or database_preflight,
            force=args.now,
            stop=stop,
        )
        if stop.requested:
            name = signal.Signals(stop.signum).name
            _log(settings, f"stopped by {name}")
            return 128 + stop.signum
        return code
    finally:
        for number, handler in previous.items():
            # signal.signal returns None for a handler that was not set from Python.
            signal.signal(number, handler if handler is not None else signal.SIG_DFL)


if __name__ == "__main__":
    raise SystemExit(main())
