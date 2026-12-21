"""The review page failure marker: a nagging latch that stays until Nick acknowledges it (D42).

When a run cannot write its review page it records the failure here. Every later run reads
the marker and nags, and `src/watch_run.py --ack` clears it.
"""

from dataclasses import dataclass
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
import re
import tempfile

# Next to the review folder rather than inside it, so a broken review folder cannot also block the marker.
# Looked up at call time, so tests can replace it.
MARKER_PATH = Path(__file__).resolve().parents[2] / "watch_review_missing.json"

_FORMAT = 1
_ENTRY_KEYS = {"started_at", "yahoo_brand_id", "run_id", "error"}


@dataclass(frozen=True)
class ReviewFailure:
    started_at: datetime  # timezone-aware; written converted to UTC
    yahoo_brand_id: str
    run_id: int | None  # None in RC-24b1
    error: str  # exception class name only, never a message


@dataclass(frozen=True)
class ReviewMarkerState:
    failures: tuple[ReviewFailure, ...]  # empty when there is no marker or it is unreadable
    unreadable: bool  # a marker file exists but is not a valid marker

    @property
    def unacked_count(self) -> int:
        # An unreadable marker still means a page went missing, so it counts as one failure.
        return 1 if self.unreadable else len(self.failures)

    @property
    def since(self) -> date | None:
        if self.unreadable or not self.failures:
            return None
        return min(failure.started_at.astimezone(timezone.utc).date() for failure in self.failures)


class ReviewMarkerError(Exception):
    """Adding to a marker that exists but cannot be read."""


def _parse_failure(entry) -> ReviewFailure:
    """One marker entry, or ValueError for anything outside the documented format."""
    if not isinstance(entry, dict) or set(entry) != _ENTRY_KEYS:
        raise ValueError("bad entry")
    started_at = entry["started_at"]
    brand = entry["yahoo_brand_id"]
    run_id = entry["run_id"]
    error = entry["error"]
    if not isinstance(started_at, str):
        raise ValueError("bad started_at")
    moment = datetime.fromisoformat(started_at)
    if moment.utcoffset() != timezone.utc.utcoffset(None):
        # Naive, or at another offset: the marker always stores UTC.
        raise ValueError("started_at must be UTC")
    if not isinstance(brand, str) or not brand or not brand.isascii() or not brand.isdigit():
        raise ValueError("bad brand")
    if run_id is not None and (type(run_id) is not int or run_id < 1):
        raise ValueError("bad run_id")
    if not isinstance(error, str) or re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,79}", error) is None:
        raise ValueError("bad error")
    return ReviewFailure(moment, brand, run_id, error)


def read_review_marker() -> ReviewMarkerState:
    """Never raises: a marker that cannot be understood is reported as unreadable."""
    path = Path(MARKER_PATH)
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return ReviewMarkerState((), False)
    except OSError:
        return ReviewMarkerState((), True)

    try:
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict) or set(data) != {"format", "failures"}:
            raise ValueError("bad marker")
        if type(data["format"]) is not int or data["format"] != _FORMAT:
            raise ValueError("bad format")
        if not isinstance(data["failures"], list) or not data["failures"]:
            raise ValueError("bad failures")
        failures = tuple(_parse_failure(entry) for entry in data["failures"])
    except (ValueError, RecursionError):
        # UnicodeDecodeError and json.JSONDecodeError are both ValueErrors.
        return ReviewMarkerState((), True)
    return ReviewMarkerState(failures, False)


def _entry_dict(failure: ReviewFailure) -> dict:
    return {
        "started_at": failure.started_at.astimezone(timezone.utc).isoformat(),
        "yahoo_brand_id": failure.yahoo_brand_id,
        "run_id": failure.run_id,
        "error": failure.error,
    }


def add_review_failure(failure: ReviewFailure) -> None:
    """Append one failure, writing the whole marker atomically so a crash never leaves half a file."""
    path = Path(MARKER_PATH)
    # Single-writer assumption: there is no lock between this read and the write below,
    # which is fine at one manual run a day (two runs at once could lose an entry).
    state = read_review_marker()
    if state.unreadable:
        # Never overwrite an unreadable marker: it is evidence of an earlier failure.
        raise ReviewMarkerError("the existing review page failure marker is unreadable")

    entries = [_entry_dict(old) for old in state.failures] + [_entry_dict(failure)]
    text = json.dumps({"format": _FORMAT, "failures": entries}, indent=2, ensure_ascii=True) + "\n"

    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def clear_review_marker() -> ReviewMarkerState:
    """Delete the marker and return what it held; a delete failure propagates and leaves it in place."""
    state = read_review_marker()
    path = Path(MARKER_PATH)
    try:
        path.unlink()
    except FileNotFoundError:
        pass
    return state


def nag_line(state: ReviewMarkerState) -> str | None:
    if state.unacked_count == 0:
        return None
    if state.unreadable:
        return (
            "REVIEW PAGE MISSING SINCE AN UNKNOWN DATE "
            f"(unreadable marker at {Path(MARKER_PATH)}), run --ack after checking"
        )
    return f"REVIEW PAGE MISSING SINCE {state.since.isoformat()}, run --ack after checking"


def nag_subject(state: ReviewMarkerState) -> str | None:
    """The short nag for an email subject: no marker path or advice, so a phone does not cut it off."""
    if state.unacked_count == 0:
        return None
    if state.unreadable:
        return "REVIEW PAGE MISSING SINCE AN UNKNOWN DATE"
    return f"REVIEW PAGE MISSING SINCE {state.since.isoformat()}"
