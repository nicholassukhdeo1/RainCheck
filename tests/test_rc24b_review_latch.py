"""RC-24b1 review page failure marker (criteria 48-50, D42)."""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

FIRST_FAILURE = {
    "started_at": "2026-11-28T13:00:00+00:00",
    "yahoo_brand_id": "103538",
    "run_id": None,
    "error": "PermissionError",
}
SECOND_FAILURE = {**FIRST_FAILURE, "started_at": "2026-11-29T13:00:00+00:00"}

EXPECTED_ONE_FAILURE = (
    "{\n"
    '  "format": 1,\n'
    '  "failures": [\n'
    "    {\n"
    '      "started_at": "2026-11-28T13:00:00+00:00",\n'
    '      "yahoo_brand_id": "103538",\n'
    '      "run_id": null,\n'
    '      "error": "PermissionError"\n'
    "    }\n"
    "  ]\n"
    "}\n"
)


def latch():
    import watch.review_latch as review_latch

    return review_latch


@pytest.fixture
def marker(tmp_path, monkeypatch):
    """A marker path inside its own folder, so leftovers (temporary files) are visible."""
    folder = tmp_path / "marker_folder"
    folder.mkdir()
    path = folder / "watch_review_missing.json"
    monkeypatch.setattr(latch(), "MARKER_PATH", path)
    return path


def marker_json(*failures, **top):
    data = {"format": 1, "failures": list(failures)}
    data.update(top)
    return json.dumps(data, indent=2, ensure_ascii=True) + "\n"


def folder_listing(path):
    return sorted(os.listdir(path.parent))


def failure(started_at=None, run_id=None, error="PermissionError", brand="103538"):
    if started_at is None:
        started_at = datetime(2026, 11, 28, 22, 0, 0, tzinfo=timezone(timedelta(hours=9)))
    return latch().ReviewFailure(started_at, brand, run_id, error)


# ---------------------------------------------------------------- criterion 48

def test_rc24b_c48_default_marker_path_is_next_to_the_review_folder():
    spec = importlib.util.spec_from_file_location("rc24b_fresh_latch", ROOT / "src/watch/review_latch.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["rc24b_fresh_latch"] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop("rc24b_fresh_latch", None)
    assert module.MARKER_PATH == ROOT / "watch_review_missing.json"


@pytest.mark.parametrize("path", ["watch_review_missing.json", "watch_review_missing.json.abc123.tmp"])
def test_rc24b_c48_marker_and_its_temporary_files_are_git_ignored(path):
    if shutil.which("git") is None:
        pytest.skip("git is not on PATH")
    result = subprocess.run(["git", "check-ignore", "--no-index", "-q", path], cwd=ROOT, capture_output=True, timeout=10)
    assert result.returncode == 0


def test_rc24b_c48_conftest_redirects_the_marker_into_tmp_path(tmp_path):
    assert Path(latch().MARKER_PATH).resolve().is_relative_to(tmp_path.resolve())
    assert Path(latch().MARKER_PATH) != ROOT / "watch_review_missing.json"


# ---------------------------------------------------------------- criterion 49

def test_rc24b_c49_first_failure_writes_the_exact_format(marker):
    latch().add_review_failure(failure())
    assert marker.read_bytes() == EXPECTED_ONE_FAILURE.encode("utf-8")
    assert folder_listing(marker) == [marker.name]


def test_rc24b_c49_second_failure_is_appended_after_the_first(marker):
    latch().add_review_failure(failure())
    latch().add_review_failure(failure(started_at=datetime(2026, 11, 29, 13, 0, 0, tzinfo=timezone.utc), run_id=2))
    expected = marker_json(FIRST_FAILURE, {**SECOND_FAILURE, "run_id": 2})
    assert marker.read_bytes() == expected.encode("utf-8")
    assert folder_listing(marker) == [marker.name]


@pytest.mark.parametrize("target", ["fsync", "replace"])
def test_rc24b_c49_a_failed_write_keeps_the_old_marker_and_leaves_no_temporary_file(marker, monkeypatch, target):
    latch().add_review_failure(failure())
    before = marker.read_bytes()

    def boom(*args, **kwargs):
        raise OSError("simulated write failure")

    with monkeypatch.context() as patched:
        patched.setattr(latch().os, target, boom)
        with pytest.raises(OSError):
            latch().add_review_failure(failure(started_at=datetime(2026, 11, 29, 13, 0, 0, tzinfo=timezone.utc)))
    assert marker.read_bytes() == before
    assert folder_listing(marker) == [marker.name]


def test_rc24b_c49_a_failed_first_write_leaves_no_marker_and_no_temporary_file(marker, monkeypatch):
    def boom(*args, **kwargs):
        raise OSError("simulated write failure")

    with monkeypatch.context() as patched:
        patched.setattr(latch().os, "fsync", boom)
        with pytest.raises(OSError):
            latch().add_review_failure(failure())
    assert folder_listing(marker) == []


def test_rc24b_c49_adding_does_not_create_folders(tmp_path, monkeypatch):
    monkeypatch.setattr(latch(), "MARKER_PATH", tmp_path / "no_such_folder" / "m.json")
    with pytest.raises(OSError):
        latch().add_review_failure(failure())
    assert not (tmp_path / "no_such_folder").exists()


# ---------------------------------------------------------------- criterion 50

def test_rc24b_c50_no_marker_is_an_empty_readable_state(marker):
    state = latch().read_review_marker()
    assert (state.unacked_count, state.since, state.unreadable) == (0, None, False)
    assert state.failures == ()
    assert latch().nag_line(state) is None


def test_rc24b_c50_two_failure_marker_even_when_the_earlier_one_is_second(marker):
    marker.write_text(marker_json(SECOND_FAILURE, FIRST_FAILURE), encoding="utf-8")
    state = latch().read_review_marker()
    assert state.unacked_count == 2
    assert state.since == date(2026, 11, 28)
    assert state.unreadable is False
    assert len(state.failures) == 2
    assert latch().nag_line(state) == "REVIEW PAGE MISSING SINCE 2026-11-28, run --ack after checking"


def test_rc24b_c50_failures_read_back_as_review_failure_values(marker):
    latch().add_review_failure(failure(run_id=7))
    (read,) = latch().read_review_marker().failures
    assert read.yahoo_brand_id == "103538" and read.run_id == 7 and read.error == "PermissionError"
    assert read.started_at == datetime(2026, 11, 28, 13, 0, 0, tzinfo=timezone.utc)


def _bad_markers():
    def top(**changes):
        data = {"format": 1, "failures": [dict(FIRST_FAILURE)]}
        data.update(changes)
        return json.dumps(data).encode("utf-8")

    def entry(**changes):
        return top(failures=[{**FIRST_FAILURE, **changes}])

    def without(key):
        data = {"format": 1, "failures": [dict(FIRST_FAILURE)]}
        del data[key]
        return json.dumps(data).encode("utf-8")

    def entry_without(key):
        item = dict(FIRST_FAILURE)
        del item[key]
        return top(failures=[item])

    return {
        "not utf-8": b"\xff\xfe\x00",
        "not json": b"not json",
        "json list": b"[]",
        "format 2": top(format=2),
        "empty failures": top(failures=[]),
        "missing top key": without("failures"),
        "extra top key": top(extra=1),
        "missing entry key": entry_without("error"),
        "extra entry key": entry(extra=1),
        "naive started_at": entry(started_at="2026-11-28T13:00:00"),
        "started_at at +09:00": entry(started_at="2026-11-28T22:00:00+09:00"),
        "bad brand": entry(yahoo_brand_id="12a"),
        "run_id zero": entry(run_id=0),
        "run_id true": entry(run_id=True),
        "run_id string": entry(run_id="1"),
        "blank error": entry(error=""),
        "81 character error": entry(error="E" * 81),
        "error with a space": entry(error="Permission Error"),
    }


BAD_MARKERS = _bad_markers()


@pytest.mark.parametrize("name", sorted(BAD_MARKERS))
def test_rc24b_c50_unreadable_markers_never_raise_and_count_as_one_failure(marker, name):
    marker.write_bytes(BAD_MARKERS[name])
    state = latch().read_review_marker()
    assert state.unreadable is True
    assert state.unacked_count == 1
    assert state.since is None
    assert latch().nag_line(state) == (
        f"REVIEW PAGE MISSING SINCE AN UNKNOWN DATE (unreadable marker at {marker}), run --ack after checking"
    )


@pytest.mark.parametrize("name", sorted(BAD_MARKERS))
def test_rc24b_c50_adding_to_an_unreadable_marker_raises_and_changes_nothing(marker, name):
    marker.write_bytes(BAD_MARKERS[name])
    with pytest.raises(latch().ReviewMarkerError):
        latch().add_review_failure(failure())
    assert marker.read_bytes() == BAD_MARKERS[name]
    assert folder_listing(marker) == [marker.name]


def test_rc24b_c50_a_marker_that_cannot_be_read_as_a_file_is_unreadable(marker):
    marker.mkdir()  # reading a directory raises OSError
    state = latch().read_review_marker()
    assert state.unreadable is True and state.unacked_count == 1


def test_rc24b_c50_review_marker_error_is_an_exception_class():
    assert issubclass(latch().ReviewMarkerError, Exception)


# ---------------------------------------------------------------- clearing (used by --ack, criteria 66 and 67)

def test_rc24b_c66_clear_returns_the_state_it_read_and_deletes_the_marker(marker):
    marker.write_text(marker_json(FIRST_FAILURE, SECOND_FAILURE), encoding="utf-8")
    state = latch().clear_review_marker()
    assert state.unacked_count == 2 and state.since == date(2026, 11, 28)
    assert not marker.exists()


def test_rc24b_c67_clear_without_a_marker_returns_an_empty_state(marker):
    state = latch().clear_review_marker()
    assert state.unacked_count == 0 and state.unreadable is False


def test_rc24b_c67_clear_deletes_an_unreadable_marker(marker):
    marker.write_bytes(b"not json")
    state = latch().clear_review_marker()
    assert state.unreadable is True
    assert not marker.exists()


def test_rc24b_c67_clear_propagates_a_delete_failure_and_keeps_the_marker(marker, monkeypatch):
    marker.write_text(marker_json(FIRST_FAILURE), encoding="utf-8")

    def boom(self, *args, **kwargs):
        raise PermissionError("simulated")

    with monkeypatch.context() as patched:
        patched.setattr(Path, "unlink", boom)
        with pytest.raises(PermissionError):
            latch().clear_review_marker()
    assert marker.exists()
