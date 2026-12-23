"""RC-24b1 command behavior (criteria 53-68).

Criteria 51, 52, 58 and 59 (which supersede RC-24a criteria 33, 34, 36 and 37) are
checked in tests/test_rc24a_cli.py, as the RC-24b spec's "Files touched" table says.
"""
import contextlib
import io
import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
import requests

from rc24_pages import make_page, make_record
from rc24b_config import install_test_config
from rc24b_html import FIXTURE, KEYWORD_TITLE, card_part, cards_in, parse_review_page

NOW = datetime(2026, 11, 28, 13, 0, 0, tzinfo=timezone.utc)
LATER = datetime(2026, 11, 29, 13, 0, 0, tzinfo=timezone.utc)
ARGV = ["--yahoo-brand-id", "103538"]
NAG_1128 = "REVIEW PAGE MISSING SINCE 2026-11-28, run --ack after checking"
EMPTY_SENTENCE = "Nothing was removed by a negative keyword, and no gate raised an error."
SURVIVORS = [
    "q1253457050", "k1238908792", "w1253638859", "r1253690094", "g1253685291", "g1253587518",
    "h1253639756", "s1254022708", "v1254014004", "o1253345731", "t1253436786", "r1253321861",
]
FUNNEL = (
    "funnel brand=103538 pages=1 records=100 parsed=100 invalid=0 duplicate=0 zero_bids=86 with_bids=14 "
    "gate.not_womens.pass=12 gate.not_womens.fail=2 gate.negative_keywords.pass=14 gate.negative_keywords.fail=0 gate.item_type.pass=14 gate.item_type.fail=0 "
    "errors=0 unacked_review_failures={unacked} survivors=12 page_cap_reached=no run={run}"
)
# From RC-24b2 on, marker entries carry the stored run id (criterion 66: run=1 and run=2).
FIRST_FAILURE = {"started_at": "2026-11-28T13:00:00+00:00", "yahoo_brand_id": "103538", "run_id": 1, "error": "PermissionError"}
SECOND_FAILURE = {**FIRST_FAILURE, "started_at": "2026-11-29T13:00:00+00:00", "run_id": 2}


def cli():
    import watch_run

    return watch_run


def review_page_module():
    import watch.review_page as review_page

    return review_page


def latch():
    import watch.review_latch as review_latch

    return review_latch


def marker_path():
    return Path(latch().MARKER_PATH)


def review_files():
    folder = Path(review_page_module().REVIEW_DIR)
    return sorted(folder.glob("*")) if folder.exists() else []


def marker_text(*failures):
    return json.dumps({"format": 1, "failures": list(failures)}, indent=2, ensure_ascii=True) + "\n"


def put_marker(*failures):
    marker_path().write_text(marker_text(*failures), encoding="utf-8")
    return marker_path().read_bytes()


def set_now(monkeypatch, moment=NOW):
    monkeypatch.setattr(cli(), "_utc_now", lambda: moment)


@pytest.fixture(autouse=True)
def _config_and_clock(monkeypatch, tmp_path):
    install_test_config(monkeypatch, tmp_path)
    set_now(monkeypatch)
    # RC-24b2: every main call checks the database first, so each test gets a fresh version 6 database.
    import db

    with contextlib.redirect_stdout(io.StringIO()):
        db.init_db()


@pytest.fixture
def stderr_log(capsys):
    """Send log records to the captured stderr, interleaved in order with printed lines."""
    class CurrentStderrHandler(logging.Handler):
        # Looks up sys.stderr at emit time, so it always writes to the stream capsys is reading now.
        def emit(self, record):
            sys.stderr.write(self.format(record) + "\n")

    root = logging.getLogger()
    handler = CurrentStderrHandler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    handler.setLevel(logging.INFO)
    previous_level = root.level
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    yield
    root.removeHandler(handler)
    root.setLevel(previous_level)


def install_fetch(monkeypatch, page):
    import watch.yahoo_source as source

    calls = []

    def fetch(url):
        calls.append(url)
        if isinstance(page, Exception):
            raise page
        return page

    monkeypatch.setattr(source, "fetch_page", fetch)
    return calls


def fixture_page():
    return FIXTURE.read_text(encoding="utf-8")


def keyword_page():
    return make_page([
        make_record(auctionId="a1", title=KEYWORD_TITLE, bidCount=3, imageUrl="https://img.example.test/a1.jpg"),
        make_record(auctionId="a2", title="Rick Owens tee", bidCount=2, imageUrl="https://img.example.test/a2.jpg"),
    ])


def patch_both(monkeypatch, module, name, replacement):
    monkeypatch.setattr(module, name, replacement)
    if hasattr(cli(), name):
        monkeypatch.setattr(cli(), name, replacement)


def fail_page_write(monkeypatch, error=PermissionError):
    def boom(*args, **kwargs):
        raise error("denied")

    patch_both(monkeypatch, review_page_module(), "write_review_page", boom)


def fail_marker_write(monkeypatch, error=PermissionError):
    def boom(*args, **kwargs):
        raise error("denied")

    patch_both(monkeypatch, latch(), "add_review_failure", boom)


def explode_not_womens_on_a1(monkeypatch):
    from watch.gates import NotWomensGate

    original = NotWomensGate.check

    def check(self, listing):
        if listing.auction_id == "a1":
            raise KeyError("boom")
        return original(self, listing)

    monkeypatch.setattr(NotWomensGate, "check", check)


def split(out):
    return out.splitlines()


# ---------------------------------------------------------------- criterion 53

def test_rc24b_c53_clean_run_writes_one_empty_state_page_and_reports_it_on_stderr(monkeypatch, capsys, stderr_log):
    install_fetch(monkeypatch, fixture_page())
    assert cli().main(ARGV) == 0
    result = capsys.readouterr()
    files = review_files()
    assert len(files) == 1
    assert EMPTY_SENTENCE in files[0].read_text(encoding="utf-8")
    assert f"Review page: {files[0]}" in result.err
    assert "REVIEW PAGE" not in result.err
    assert str(files[0]) not in result.out
    assert not marker_path().exists()


# ---------------------------------------------------------------- criteria 54 and 55

def test_rc24b_c54_keyword_removal_is_counted_and_shown_on_the_page(monkeypatch, capsys):
    install_fetch(monkeypatch, keyword_page())
    assert cli().main(ARGV) == 0
    lines = split(capsys.readouterr().out)
    assert len(lines) == 2
    assert lines[0].startswith("bids=2 | ") and lines[0].endswith("/auction/a2")
    assert "gate.negative_keywords.pass=1 gate.negative_keywords.fail=1 gate.item_type.pass=2 gate.item_type.fail=0 errors=0" in lines[1]
    (page_file,) = review_files()
    parsed = parse_review_page(page_file.read_text(encoding="utf-8"))
    assert [c["auction_id"] for c in parsed.cards] == ["a1"]
    assert parsed.cards[0]["section"].startswith("Removed by a negative keyword")


def test_rc24b_c55_a_gate_error_finishes_the_run_and_exits_3(monkeypatch, capsys, stderr_log):
    explode_not_womens_on_a1(monkeypatch)
    install_fetch(monkeypatch, keyword_page())
    assert cli().main(ARGV) == 3
    result = capsys.readouterr()
    lines = split(result.out)
    assert len(lines) == 2 and lines[0].endswith("/auction/a2")
    assert "gate.not_womens.pass=1 gate.not_womens.fail=1" in lines[1]
    assert "errors=1" in lines[1]
    assert "Gate not_womens raised KeyError on listing a1" in result.err
    (page_file,) = review_files()
    parsed = parse_review_page(page_file.read_text(encoding="utf-8"))
    assert sorted((c["section"].split(" (")[0], c["auction_id"]) for c in parsed.cards) == [
        ("Gate errors", "a1"), ("Removed by a negative keyword", "a1"),
    ]
    assert card_part(cards_in(parsed, "Gate errors")[0], "p.reason")["text"] == "error: KeyError"


def test_rc24b_c55_a_gate_error_and_an_unacknowledged_marker_still_exit_3(monkeypatch, capsys):
    explode_not_womens_on_a1(monkeypatch)
    install_fetch(monkeypatch, keyword_page())
    put_marker(FIRST_FAILURE)
    assert cli().main(ARGV) == 3
    lines = split(capsys.readouterr().out)
    assert "errors=1 unacked_review_failures=1" in lines[-1]


# ---------------------------------------------------------------- criteria 56 and 57

def _assert_failed_before_any_work(code, result, calls):
    assert code == 1
    assert result.out == ""
    assert calls == []
    assert review_files() == []
    assert not marker_path().exists()


def test_rc24b_c56_missing_config_fails_before_any_fetch(monkeypatch, tmp_path, capsys):
    import watch.config

    monkeypatch.setattr(watch.config, "CONFIG_PATH", tmp_path / "absent.toml")
    calls = install_fetch(monkeypatch, fixture_page())
    code = cli().main(ARGV)
    result = capsys.readouterr()
    _assert_failed_before_any_work(code, result, calls)
    assert any(line.startswith("Error: Watch config") for line in result.err.splitlines())


def test_rc24b_c56_invalid_config_fails_before_any_fetch(monkeypatch, tmp_path, capsys):
    from rc24b_config import config_data, render_toml

    data = config_data()
    data["brands"]["rick_owens"]["yahoo_brand_id"] = "12a"
    install_test_config(monkeypatch, tmp_path, render_toml(data))
    calls = install_fetch(monkeypatch, fixture_page())
    code = cli().main(ARGV)
    result = capsys.readouterr()
    _assert_failed_before_any_work(code, result, calls)
    assert any(line.startswith("Error: Watch config") for line in result.err.splitlines())
    assert "- brands.rick_owens.yahoo_brand_id:" in result.err


def test_rc24b_c57_brand_not_in_the_config_fails_before_any_fetch(monkeypatch, capsys):
    calls = install_fetch(monkeypatch, fixture_page())
    code = cli().main(["--yahoo-brand-id", "999"])
    result = capsys.readouterr()
    _assert_failed_before_any_work(code, result, calls)
    assert "Error: Yahoo brand 999 is not in the watch config" in result.err


# ---------------------------------------------------------------- criterion 60 to 65 (page failures and the marker)

def test_rc24b_c60_page_write_failure_finishes_the_run_records_the_marker_and_exits_3(monkeypatch, capsys, stderr_log):
    install_fetch(monkeypatch, fixture_page())
    fail_page_write(monkeypatch)
    assert cli().main(ARGV) == 3
    result = capsys.readouterr()
    lines = split(result.out)
    assert [line.rsplit("/", 1)[-1] for line in lines[:-1]] == SURVIVORS
    assert lines[-1] == FUNNEL.format(unacked=1, run=1)
    recorded = f"ERROR: REVIEW PAGE NOT WRITTEN (PermissionError), recorded in {marker_path()}"
    assert recorded in result.err
    assert NAG_1128 in result.err
    assert result.err.index(recorded) < result.err.index(NAG_1128)
    assert "Review page:" not in result.err
    assert review_files() == []
    data = json.loads(marker_path().read_text(encoding="utf-8"))
    assert data["format"] == 1 and len(data["failures"]) == 1
    entry = data["failures"][0]
    assert (entry["yahoo_brand_id"], entry["error"], entry["run_id"]) == ("103538", "PermissionError", 1)
    assert entry["started_at"] == "2026-11-28T13:00:00+00:00"


def test_rc24b_c60_a_real_unwritable_review_folder_is_handled_the_same_way(monkeypatch, capsys, tmp_path):
    # An OSError from the real write (a plain file where the folder should be), not a patched function.
    blocker = tmp_path / "blocker"
    blocker.write_text("not a folder", encoding="utf-8")
    monkeypatch.setattr(review_page_module(), "REVIEW_DIR", blocker / "watch_review")
    install_fetch(monkeypatch, fixture_page())
    assert cli().main(ARGV) == 3
    result = capsys.readouterr()
    assert split(result.out)[-1] == FUNNEL.format(unacked=1, run=1)
    assert json.loads(marker_path().read_text(encoding="utf-8"))["failures"][0]["error"] in (
        "NotADirectoryError", "FileNotFoundError", "PermissionError",
    )


def test_rc24b_c61_a_clean_later_run_still_nags_and_exits_3(monkeypatch, capsys, stderr_log):
    before = put_marker(FIRST_FAILURE)
    install_fetch(monkeypatch, fixture_page())
    assert cli().main(ARGV) == 3
    result = capsys.readouterr()
    assert split(result.out)[-1] == FUNNEL.format(unacked=1, run=1)
    files = review_files()
    assert len(files) == 1
    assert NAG_1128 in result.err and f"Review page: {files[0]}" in result.err
    assert result.err.index(NAG_1128) < result.err.index("Review page:")
    assert marker_path().read_bytes() == before


def test_rc24b_c62_a_second_page_failure_appends_a_second_entry(monkeypatch, capsys, stderr_log):
    put_marker(FIRST_FAILURE)
    set_now(monkeypatch, LATER)
    install_fetch(monkeypatch, fixture_page())
    fail_page_write(monkeypatch)
    assert cli().main(ARGV) == 3
    result = capsys.readouterr()
    assert split(result.out)[-1] == FUNNEL.format(unacked=2, run=1)
    assert NAG_1128 in result.err
    failures = json.loads(marker_path().read_text(encoding="utf-8"))["failures"]
    assert [f["started_at"] for f in failures] == ["2026-11-28T13:00:00+00:00", "2026-11-29T13:00:00+00:00"]


def test_rc24b_c63_when_the_marker_cannot_be_written_the_run_says_so_and_still_exits_3(monkeypatch, capsys, stderr_log, tmp_path):
    install_fetch(monkeypatch, fixture_page())
    fail_page_write(monkeypatch)
    fail_marker_write(monkeypatch)
    files_before = set(os.listdir(tmp_path))
    assert cli().main(ARGV) == 3
    result = capsys.readouterr()
    lines = split(result.out)
    assert [line.rsplit("/", 1)[-1] for line in lines[:-1]] == SURVIVORS
    assert lines[-1] == FUNNEL.format(unacked=1, run=1)
    first = "ERROR: REVIEW PAGE NOT WRITTEN (PermissionError)"
    second = (
        f"ERROR: could not write the review page failure marker at {marker_path()} (PermissionError); "
        "later runs will not warn about this failure"
    )
    assert first in result.err and second in result.err and NAG_1128 in result.err
    assert "recorded in" not in result.err
    assert result.err.index(first) < result.err.index(second) < result.err.index(NAG_1128)
    assert not marker_path().exists()
    assert set(os.listdir(tmp_path)) == files_before


def test_rc24b_c63_with_no_further_latch_the_next_clean_run_exits_0(monkeypatch, capsys, stderr_log):
    install_fetch(monkeypatch, fixture_page())
    with monkeypatch.context() as patched:
        fail_page_write(patched)
        fail_marker_write(patched)
        assert cli().main(ARGV) == 3
    capsys.readouterr()
    set_now(monkeypatch, LATER)
    assert cli().main(ARGV) == 0
    result = capsys.readouterr()
    assert split(result.out)[-1] == FUNNEL.format(unacked=0, run=2)
    assert "REVIEW PAGE" not in result.err


def test_rc24b_c64_an_unreadable_marker_nags_with_an_unknown_date_and_exits_3(monkeypatch, capsys, stderr_log):
    marker_path().write_bytes(b"not json")
    install_fetch(monkeypatch, fixture_page())
    assert cli().main(ARGV) == 3
    result = capsys.readouterr()
    assert (
        f"REVIEW PAGE MISSING SINCE AN UNKNOWN DATE (unreadable marker at {marker_path()}), run --ack after checking"
        in result.err
    )
    assert split(result.out)[-1] == FUNNEL.format(unacked=1, run=1)
    assert marker_path().read_bytes() == b"not json"
    assert len(review_files()) == 1


def test_rc24b_c64_a_page_failure_on_top_of_an_unreadable_marker_counts_two_and_leaves_the_marker(monkeypatch, capsys, stderr_log):
    marker_path().write_bytes(b"not json")
    install_fetch(monkeypatch, fixture_page())
    fail_page_write(monkeypatch)
    assert cli().main(ARGV) == 3
    result = capsys.readouterr()
    assert (
        f"ERROR: could not write the review page failure marker at {marker_path()} (ReviewMarkerError); "
        "later runs will not warn about this failure"
    ) in result.err
    assert split(result.out)[-1] == FUNNEL.format(unacked=2, run=1)
    assert marker_path().read_bytes() == b"not json"


def test_rc24b_c65_a_fetch_failure_exits_1_not_3_and_still_prints_the_nag(monkeypatch, capsys, stderr_log):
    before = put_marker(FIRST_FAILURE)
    install_fetch(monkeypatch, requests.ConnectionError("offline"))
    assert cli().main(ARGV) == 1
    result = capsys.readouterr()
    assert result.out == ""
    assert NAG_1128 in result.err and "Error: Yahoo request failed (ConnectionError)" in result.err
    assert marker_path().read_bytes() == before
    assert review_files() == []


def test_rc24b_c65_a_missing_config_exits_1_not_3_and_still_prints_the_nag(monkeypatch, capsys, stderr_log, tmp_path):
    import watch.config

    before = put_marker(FIRST_FAILURE)
    monkeypatch.setattr(watch.config, "CONFIG_PATH", tmp_path / "absent.toml")
    calls = install_fetch(monkeypatch, fixture_page())
    assert cli().main(ARGV) == 1
    result = capsys.readouterr()
    assert result.out == "" and calls == []
    assert NAG_1128 in result.err
    assert any(line.startswith("Error: Watch config") for line in result.err.splitlines())
    assert marker_path().read_bytes() == before


# ---------------------------------------------------------------- criteria 66 and 67 (--ack)

ACK_TWO = (
    "Acknowledged 2 review page failures since 2026-11-28:\n"
    "- 2026-11-28T13:00:00+00:00 brand=103538 run=1 error=PermissionError\n"
    "- 2026-11-29T13:00:00+00:00 brand=103538 run=2 error=PermissionError\n"
    "Cleared {path}.\n"
)


def test_rc24b_c66_ack_prints_every_entry_clears_the_marker_and_touches_nothing_else(monkeypatch, capsys, tmp_path):
    import watch.config

    put_marker(FIRST_FAILURE, SECOND_FAILURE)
    monkeypatch.setattr(watch.config, "CONFIG_PATH", tmp_path / "absent.toml")  # --ack must not load the config
    calls = install_fetch(monkeypatch, fixture_page())
    assert cli().main(["--ack"]) == 0
    result = capsys.readouterr()
    assert result.out == ACK_TWO.format(path=marker_path())
    assert not marker_path().exists()
    assert calls == []
    assert review_files() == []


def test_rc24b_c66_the_run_after_ack_is_clean(monkeypatch, capsys, stderr_log):
    put_marker(FIRST_FAILURE, SECOND_FAILURE)
    assert cli().main(["--ack"]) == 0
    capsys.readouterr()
    install_fetch(monkeypatch, fixture_page())
    assert cli().main(ARGV) == 0
    result = capsys.readouterr()
    assert split(result.out)[-1] == FUNNEL.format(unacked=0, run=1)
    assert "REVIEW PAGE" not in result.err


def test_rc24b_c66_one_failure_uses_the_singular(capsys):
    put_marker(FIRST_FAILURE)
    assert cli().main(["--ack"]) == 0
    first_line = capsys.readouterr().out.splitlines()[0]
    assert first_line == "Acknowledged 1 review page failure since 2026-11-28:"


def test_rc24b_c67_ack_with_no_marker(capsys):
    assert cli().main(["--ack"]) == 0
    assert capsys.readouterr().out == "No unacknowledged review page failures.\n"


def test_rc24b_c67_ack_clears_an_unreadable_marker(capsys):
    marker_path().write_bytes(b"not json")
    assert cli().main(["--ack"]) == 0
    assert capsys.readouterr().out == f"Cleared an unreadable review page failure marker at {marker_path()}.\n"
    assert not marker_path().exists()


def test_rc24b_c67_ack_that_cannot_delete_exits_1_with_empty_stdout(monkeypatch, capsys):
    before = put_marker(FIRST_FAILURE)

    def boom(self, *args, **kwargs):
        raise PermissionError("denied")

    with monkeypatch.context() as patched:
        patched.setattr(Path, "unlink", boom)
        assert cli().main(["--ack"]) == 1
    result = capsys.readouterr()
    assert result.out == ""
    assert "Error: could not remove the review page failure marker (PermissionError)" in result.err
    assert marker_path().read_bytes() == before


@pytest.mark.parametrize("argv", [["--ack", "--yahoo-brand-id", "103538"], []])
def test_rc24b_c67_bad_option_combinations_are_usage_errors_before_the_marker_is_read(monkeypatch, argv):
    reads = []
    patch_both(monkeypatch, latch(), "read_review_marker", lambda: reads.append(1))
    calls = install_fetch(monkeypatch, fixture_page())
    with pytest.raises(SystemExit) as error:
        cli().main(argv)
    assert error.value.code == 2
    assert reads == [] and calls == []


# ---------------------------------------------------------------- criterion 68

@pytest.mark.parametrize("failure,expected", [
    (requests.ConnectionError("offline"), "Error: Yahoo request failed (ConnectionError)"),
    (requests.HTTPError("unavailable", response=type("Response", (), {"status_code": 503})()), "Error: Yahoo returned HTTP 503"),
    ("<html></html>", "Error: Yahoo page has no __NEXT_DATA__ script"),
])
def test_rc24b_c68_fetch_failures_keep_the_rc24a_output_and_write_no_page_or_marker(monkeypatch, capsys, failure, expected):
    install_fetch(monkeypatch, failure)
    assert cli().main(ARGV) == 1
    result = capsys.readouterr()
    assert result.out == ""
    assert expected in result.err
    assert review_files() == []
    assert not marker_path().exists()


# ---------------------------------------------------------------- criterion 7d (2026-11-29 amendment)


def test_rc24b_c7d_a_config_path_that_is_a_directory_exits_1_with_one_error_line_and_no_traceback(monkeypatch, tmp_path, capsys):
    import watch.config

    folder = tmp_path / "a_directory"
    folder.mkdir()
    monkeypatch.setattr(watch.config, "CONFIG_PATH", folder)
    calls = install_fetch(monkeypatch, fixture_page())
    code = cli().main(ARGV)
    result = capsys.readouterr()
    _assert_failed_before_any_work(code, result, calls)
    error_lines = [line for line in result.err.splitlines() if line.startswith("Error:")]
    assert error_lines == [f"Error: Watch config at {folder} could not be read (IsADirectoryError)"]
    assert "Traceback" not in result.err
