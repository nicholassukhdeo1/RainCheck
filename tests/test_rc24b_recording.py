"""RC-24b2 criteria 86-101 (plus the b2 parts of criteria 56 and 66): record_watch_run and the command.

Every database is a fresh temporary file under tmp_path (the conftest RAINCHECK_DB_PATH), nothing
touches the network (fetch_page is replaced), and no email can be sent.
"""
import contextlib
import gc
import hashlib
import io
import json
import sqlite3
import warnings
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import requests

import db
from conftest import assert_db_is_temp
from dbhelpers import rows, sha256, user_version
from rc24_pages import make_page, make_record
from rc24b_config import install_test_config
from rc24b_db import build_v5_database
from rc24b_html import FIXTURE, KEYWORD_TITLE, fixture_listings

UTC = timezone.utc
T0 = datetime(2026, 11, 28, 13, 0, 0, tzinfo=UTC)
T1 = T0 + timedelta(seconds=5)
LATER = datetime(2026, 11, 29, 13, 0, 0, tzinfo=UTC)
ARGV = ["--yahoo-brand-id", "103538"]
SHA = "a" * 64
WATCH_TABLES = ("watch_runs", "watch_run_listings", "watch_gate_results")


@pytest.fixture
def db_path(tmp_path):
    """A fresh version 6 database at the conftest RAINCHECK_DB_PATH."""
    assert_db_is_temp(tmp_path)
    path = tmp_path / "test.db"
    assert not path.exists()
    with contextlib.redirect_stdout(io.StringIO()):
        db.init_db()
    return path


def counts(path):
    return {t: rows(path, f"SELECT COUNT(*) FROM {t}")[0][0] for t in WATCH_TABLES}


def all_empty(path):
    return counts(path) == {t: 0 for t in WATCH_TABLES}


# ================================================================ record_watch_run (criteria 86-92)


def summary_kwargs(**overrides):
    values = dict(
        yahoo_brand_id="103538",
        config_sha256=SHA,
        started_at=T0,
        finished_at=T1,
        pages_fetched=1,
        record_count=6,
        parsed_count=5,
        invalid_count=1,
        duplicate_count=0,
        zero_bid_count=3,
        with_bids_count=2,
        survivor_count=1,
        page_cap_reached=False,
    )
    values.update(overrides)
    return values


def snapshot_kwargs_list():
    return [
        dict(auction_id="a1", title="Rick Owens \tジオバスケット <raw> & title", bid_count=3, price_yen=12000,
             leaf_category_id=None, image_url=None),
        dict(auction_id="b2", title="Rick Owens tee", bid_count=7, price_yen=3500,
             leaf_category_id=2084199088, image_url="https://img.example.test/b2.jpg"),
    ]


def gate_kwargs_list():
    return [
        dict(auction_id="a1", gate="not_womens", passed=True, error=False, reason="not a women's category"),
        dict(auction_id="a1", gate="negative_keywords", passed=True, error=False, reason="no negative keyword"),
        dict(auction_id="b2", gate="not_womens", passed=False, error=True, reason="error: KeyError"),
        dict(auction_id="b2", gate="negative_keywords", passed=True, error=False, reason="no negative keyword"),
    ]


def build_args(summary=None, snapshots=None, gates=None):
    return (
        db.WatchRunSummary(**(summary if summary is not None else summary_kwargs())),
        [db.WatchListingSnapshot(**s) for s in (snapshots if snapshots is not None else snapshot_kwargs_list())],
        [db.WatchGateRow(**g) for g in (gates if gates is not None else gate_kwargs_list())],
    )


def record(summary=None, snapshots=None, gates=None):
    return db.record_watch_run(*build_args(summary, snapshots, gates))


RUN_COLUMNS = (
    "id, yahoo_brand_id, config_sha256, started_at, finished_at, pages_fetched, record_count, parsed_count, "
    "invalid_count, duplicate_count, zero_bid_count, with_bids_count, survivor_count, page_cap_reached"
)


def test_rc24b_c86_a_valid_run_is_stored_completely_and_its_id_returned(db_path):
    run_id = record()

    assert run_id == 1
    assert rows(db_path, f"SELECT {RUN_COLUMNS} FROM watch_runs") == [
        (1, "103538", SHA, "2026-11-28T13:00:00+00:00", "2026-11-28T13:00:05+00:00", 1, 6, 5, 1, 0, 3, 2, 1, 0)
    ]
    assert rows(
        db_path,
        "SELECT run_id, auction_id, title, bid_count, price_yen, leaf_category_id, image_url "
        "FROM watch_run_listings ORDER BY auction_id",
    ) == [
        (1, "a1", "Rick Owens \tジオバスケット <raw> & title", 3, 12000, None, None),
        (1, "b2", "Rick Owens tee", 7, 3500, 2084199088, "https://img.example.test/b2.jpg"),
    ]
    assert rows(
        db_path,
        "SELECT run_id, auction_id, gate, passed, error, reason FROM watch_gate_results "
        "ORDER BY auction_id, gate",
    ) == [
        (1, "a1", "negative_keywords", 1, 0, "no negative keyword"),
        (1, "a1", "not_womens", 1, 0, "not a women's category"),
        (1, "b2", "negative_keywords", 1, 0, "no negative keyword"),
        (1, "b2", "not_womens", 0, 1, "error: KeyError"),
    ]
    # the stored 0 and 1 are real integers, not booleans stored as text
    assert rows(db_path, "SELECT DISTINCT typeof(passed), typeof(error) FROM watch_gate_results") == [("integer", "integer")]


def test_rc24b_c86_page_cap_reached_true_is_stored_as_1(db_path):
    record(summary=summary_kwargs(page_cap_reached=True))
    assert rows(db_path, "SELECT page_cap_reached FROM watch_runs") == [(1,)]


def test_rc24b_c86_iterables_are_consumed_once_so_generators_work(db_path):
    summary, snapshots, gates = build_args()
    run_id = db.record_watch_run(summary, (s for s in snapshots), (g for g in gates))
    assert run_id == 1
    assert counts(db_path) == {"watch_runs": 1, "watch_run_listings": 2, "watch_gate_results": 4}


def test_rc24b_c87_a_start_time_at_utc_plus_9_is_stored_converted_to_utc(db_path):
    tokyo = timezone(timedelta(hours=9))
    record(summary=summary_kwargs(
        started_at=datetime(2026, 11, 28, 22, 0, 0, tzinfo=tokyo),
        finished_at=datetime(2026, 11, 28, 22, 0, 5, tzinfo=tokyo),
    ))
    assert rows(db_path, "SELECT started_at, finished_at FROM watch_runs") == [
        ("2026-11-28T13:00:00+00:00", "2026-11-28T13:00:05+00:00")
    ]


# ---------------------------------------------------------------- criterion 88


def _mutate(fn):
    def apply(summary, snapshots, gates):
        fn(summary, snapshots, gates)
    return apply


def _summary(**changes):
    return _mutate(lambda s, snaps, g: s.update(changes))


def _snap(index, **changes):
    return _mutate(lambda s, snaps, g: snaps[index].update(changes))


def _gate(index, **changes):
    return _mutate(lambda s, snaps, g: g[index].update(changes))


def _drop_gate_row(index):
    return _mutate(lambda s, snaps, g: g.pop(index))


def _dup_snapshot(s, snaps, g):
    snaps[1]["auction_id"] = "a1"
    g[2]["auction_id"] = "a1"
    g[3]["auction_id"] = "a1"


def _dup_gate_pair(s, snaps, g):
    g.append(dict(g[0]))


def _extra_gate_row_for_one_snapshot_only(s, snaps, g):
    g.append(dict(auction_id="a1", gate="extra_gate", passed=True, error=False, reason="fine"))


INVALID_CASES = {
    # summary
    "naive-started-at": _summary(started_at=datetime(2026, 11, 28, 13, 0, 0)),
    "naive-finished-at": _summary(finished_at=datetime(2026, 11, 28, 13, 0, 5)),
    "finished-before-started": _summary(finished_at=T0 - timedelta(seconds=1)),
    "bool-count": _summary(duplicate_count=False),
    "bool-pages-fetched": _summary(pages_fetched=True),
    "negative-count": _summary(record_count=5, duplicate_count=-1),
    "pages-fetched-0": _summary(pages_fetched=0),
    "page-cap-as-int-1": _summary(page_cap_reached=1),
    "page-cap-as-int-0": _summary(page_cap_reached=0),
    "record-equation": _summary(record_count=7),
    "parsed-equation": _summary(zero_bid_count=2),
    "survivors-above-with-bids": _summary(survivor_count=3),
    "brand-id-empty": _summary(yahoo_brand_id=""),
    "brand-id-not-digits": _summary(yahoo_brand_id="12a"),
    "sha-63-chars": _summary(config_sha256="a" * 63),
    "sha-uppercase": _summary(config_sha256="A" * 64),
    # snapshots
    "repeated-auction-id": _dup_snapshot,
    "snapshot-count-not-with-bids": _summary(with_bids_count=3, zero_bid_count=2),
    "auction-id-empty": _mutate(lambda s, snaps, g: (snaps[0].update(auction_id=""), g[0].update(auction_id=""), g[1].update(auction_id=""))),
    "auction-id-path": _mutate(lambda s, snaps, g: (snaps[0].update(auction_id="../x"), g[0].update(auction_id="../x"), g[1].update(auction_id="../x"))),
    "blank-title": _snap(0, title="   "),
    "bid-count-0": _snap(0, bid_count=0),
    "bid-count-true": _snap(0, bid_count=True),
    "price-0": _snap(0, price_yen=0),
    "price-true": _snap(0, price_yen=True),
    "leaf-category-bool": _snap(0, leaf_category_id=True),
    "blank-image-url": _snap(1, image_url="  "),
    # gate rows
    "gate-row-for-unknown-auction": _gate(0, auction_id="zz"),
    "gate-name-uppercase": _mutate(lambda s, snaps, g: [row.update(gate="Bad") for row in g if row["gate"] == "not_womens"]),
    "gate-name-empty": _mutate(lambda s, snaps, g: [row.update(gate="") for row in g if row["gate"] == "not_womens"]),
    "reason-blank": _gate(0, reason="  "),
    "reason-81-chars": _gate(0, reason="r" * 81),
    "passed-not-bool": _gate(0, passed=1),
    "error-not-bool": _gate(0, error=0),
    "error-with-passed": _gate(2, passed=True),
    "error-reason-without-prefix": _gate(2, reason="broken"),
    "prefix-without-error": _gate(0, reason="error: KeyError"),
    "repeated-auction-gate-pair": _dup_gate_pair,
    "snapshot-missing-a-gate": _drop_gate_row(1),
    "gate-only-one-snapshot-has": _extra_gate_row_for_one_snapshot_only,
    "survivors-not-equal-to-all-passed-snapshots": _summary(survivor_count=0),
    "survivors-too-many": _summary(survivor_count=2),
}


@pytest.mark.parametrize("case", sorted(INVALID_CASES))
def test_rc24b_c88_invalid_input_raises_value_error_before_a_connection_is_opened(db_path, monkeypatch, case):
    opened = []

    def never(*args, **kwargs):
        opened.append(1)
        raise AssertionError("get_connection must not be called for invalid input")

    monkeypatch.setattr(db, "get_connection", never)
    summary, snapshots, gates = summary_kwargs(), snapshot_kwargs_list(), gate_kwargs_list()
    INVALID_CASES[case](summary, snapshots, gates)

    with pytest.raises(ValueError):
        record(summary, snapshots, gates)

    assert opened == []
    assert all_empty(db_path)


def test_rc24b_c88_the_unmodified_arguments_are_valid(db_path):
    # guards the table above: every case differs from this input by exactly one mutation
    assert record() == 1


def test_rc24b_c89_a_run_with_no_listings_with_bids_stores_only_the_run_row(db_path):
    summary = summary_kwargs(
        record_count=3, parsed_count=3, invalid_count=0, duplicate_count=0,
        zero_bid_count=3, with_bids_count=0, survivor_count=0,
    )
    run_id = record(summary, [], [])
    assert run_id == 1
    assert counts(db_path) == {"watch_runs": 1, "watch_run_listings": 0, "watch_gate_results": 0}
    assert rows(db_path, "SELECT zero_bid_count, with_bids_count, survivor_count FROM watch_runs") == [(3, 0, 0)]


# ---------------------------------------------------------------- criterion 90


class FailingFourthStatement:
    """A thin wrapper around a real connection whose fourth statement (execute or executemany) fails.

    The first three statements are BEGIN IMMEDIATE, the run row, and the first snapshot write,
    so the failure comes after the run row and a snapshot were written.
    """

    def __init__(self, real):
        self._real = real
        self.statements = 0

    def _tick(self):
        self.statements += 1
        if self.statements == 4:
            raise sqlite3.OperationalError("simulated failure on the fourth statement")

    def execute(self, *args, **kwargs):
        self._tick()
        return self._real.execute(*args, **kwargs)

    def executemany(self, *args, **kwargs):
        self._tick()
        return self._real.executemany(*args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._real, name)

    def __setattr__(self, name, value):
        if name in ("_real", "statements"):
            object.__setattr__(self, name, value)
        else:
            setattr(self._real, name, value)


def test_rc24b_c90_a_failing_insert_rolls_everything_back_and_closes_the_connection(db_path, monkeypatch):
    wrappers = []
    real_get_connection = db.get_connection

    def wrapped():
        wrapper = FailingFourthStatement(real_get_connection())
        wrappers.append(wrapper)
        return wrapper

    monkeypatch.setattr(db, "get_connection", wrapped)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        with pytest.raises(sqlite3.OperationalError, match="simulated failure"):
            record()
        gc.collect()

    assert [w for w in caught if issubclass(w.category, ResourceWarning)] == []
    assert len(wrappers) == 1
    assert wrappers[0].statements >= 4
    with pytest.raises(sqlite3.ProgrammingError):
        wrappers[0]._real.execute("SELECT 1")  # the real connection was closed
    assert all_empty(db_path)


# ---------------------------------------------------------------- criterion 91


def test_rc24b_c91_a_missing_database_raises_schema_version_error_and_creates_no_file(tmp_path):
    path = tmp_path / "test.db"
    assert_db_is_temp(tmp_path)
    assert not path.exists()
    with pytest.raises(db.SchemaVersionError, match="No database found"):
        record()
    assert not path.exists()


def test_rc24b_c91_a_version_5_database_raises_schema_version_error_and_is_unchanged(tmp_path):
    assert_db_is_temp(tmp_path)
    path = build_v5_database(tmp_path / "test.db")
    before = sha256(path)
    with pytest.raises(db.SchemaVersionError, match="expects version 12"):
        record()
    assert sha256(path) == before
    assert user_version(path) == 5


# ---------------------------------------------------------------- criterion 92


def test_rc24b_c92_two_identical_calls_store_two_runs_and_leave_the_first_unchanged(db_path):
    assert record() == 1
    first = (
        rows(db_path, "SELECT * FROM watch_runs WHERE id = ?", (1,)),
        rows(db_path, "SELECT * FROM watch_run_listings WHERE run_id = ? ORDER BY auction_id", (1,)),
        rows(db_path, "SELECT * FROM watch_gate_results WHERE run_id = ? ORDER BY auction_id, gate", (1,)),
    )

    assert record() == 2

    assert (
        rows(db_path, "SELECT * FROM watch_runs WHERE id = ?", (1,)),
        rows(db_path, "SELECT * FROM watch_run_listings WHERE run_id = ? ORDER BY auction_id", (1,)),
        rows(db_path, "SELECT * FROM watch_gate_results WHERE run_id = ? ORDER BY auction_id, gate", (1,)),
    ) == first
    assert counts(db_path) == {"watch_runs": 2, "watch_run_listings": 4, "watch_gate_results": 8}


# ================================================================ the command (criteria 93-101)


def cli():
    import watch_run

    return watch_run


def review_page_module():
    import watch.review_page as review_page

    return review_page


def latch():
    import watch.review_latch as review_latch

    return review_latch


def review_files():
    folder = Path(review_page_module().REVIEW_DIR)
    return sorted(folder.glob("*")) if folder.exists() else []


def set_now(monkeypatch, *moments):
    """Replace watch_run._utc_now; with several moments it returns them in turn, then the last one."""
    queue = list(moments)

    def now():
        return queue.pop(0) if len(queue) > 1 else queue[0]

    monkeypatch.setattr(cli(), "_utc_now", now)


@pytest.fixture
def config_path(monkeypatch, tmp_path):
    return install_test_config(monkeypatch, tmp_path)


@pytest.fixture
def fetch_calls(monkeypatch):
    """Replace the Yahoo page fetch; a test sets .page and reads .urls."""
    import watch.yahoo_source as source

    class Fetch:
        page = FIXTURE.read_text(encoding="utf-8")
        urls = []

        def __call__(self, url):
            self.urls.append(url)
            if isinstance(self.page, Exception):
                raise self.page
            return self.page

    fetch = Fetch()
    fetch.urls = []
    monkeypatch.setattr(source, "fetch_page", fetch)
    return fetch


@pytest.fixture(autouse=True)
def _fixed_clock(monkeypatch):
    set_now(monkeypatch, T0)


def keyword_page():
    return make_page([
        make_record(auctionId="a1", title=KEYWORD_TITLE, bidCount=3, imageUrl="https://img.example.test/a1.jpg"),
        make_record(auctionId="a2", title="Rick Owens tee", bidCount=2, imageUrl="https://img.example.test/a2.jpg"),
    ])


def explode_not_womens_on_a1(monkeypatch):
    from watch.gates import NotWomensGate

    original = NotWomensGate.check

    def check(self, listing):
        if listing.auction_id == "a1":
            raise KeyError("boom")
        return original(self, listing)

    monkeypatch.setattr(NotWomensGate, "check", check)


def fail_page_write(monkeypatch):
    def boom(*args, **kwargs):
        raise PermissionError("denied")

    monkeypatch.setattr(review_page_module(), "write_review_page", boom)
    if hasattr(cli(), "write_review_page"):
        monkeypatch.setattr(cli(), "write_review_page", boom)


def run_main(argv=ARGV):
    return cli().main(list(argv))


# ---------------------------------------------------------------- criterion 93


def test_rc24b_c93_the_fixture_run_stores_one_run_with_the_exact_funnel_counts(db_path, config_path, fetch_calls, capsys):
    assert run_main() == 0
    capsys.readouterr()

    assert rows(db_path, f"SELECT {RUN_COLUMNS} FROM watch_runs") == [
        (1, "103538", hashlib.sha256(config_path.read_bytes()).hexdigest(), "2026-11-28T13:00:00+00:00",
         "2026-11-28T13:00:00+00:00", 1, 100, 100, 0, 0, 86, 14, 12, 0)
    ]


def test_rc24b_c93_started_at_is_not_after_finished_at_and_both_are_utc(db_path, config_path, fetch_calls, monkeypatch):
    set_now(monkeypatch, T0, T1)
    assert run_main() == 0
    ((started, finished),) = rows(db_path, "SELECT started_at, finished_at FROM watch_runs")
    assert started <= finished
    assert started.endswith("+00:00") and finished.endswith("+00:00")


def test_rc24b_c93_every_listing_with_bids_gets_a_snapshot_and_h1253314322_has_the_documented_row(
    db_path, config_path, fetch_calls
):
    assert run_main() == 0
    listings = {listing.auction_id: listing for listing in fixture_listings()}
    with_bids = [a for a, listing in listings.items() if listing.bid_count > 0]
    assert len(with_bids) == 14

    stored = rows(db_path, "SELECT auction_id FROM watch_run_listings ORDER BY auction_id")
    assert [r[0] for r in stored] == sorted(with_bids)
    expected = listings["h1253314322"]
    assert rows(
        db_path,
        "SELECT run_id, bid_count, price_yen, leaf_category_id, title, image_url "
        "FROM watch_run_listings WHERE auction_id = ?",
        ("h1253314322",),
    ) == [(1, 46, 26000, 2084199089, expected.title, expected.image_url)]
    assert expected.image_url is not None


def test_rc24b_c93_there_are_42_gate_rows_and_the_documented_three_for_h1253314322(db_path, config_path, fetch_calls):
    assert run_main() == 0
    assert rows(db_path, "SELECT COUNT(*) FROM watch_gate_results") == [(42,)]
    assert rows(
        db_path,
        "SELECT gate, passed, error, reason FROM watch_gate_results WHERE auction_id = ? ORDER BY gate",
        ("h1253314322",),
    ) == [
        ("item_type", 1, 0, "tops (title word)"),
        ("negative_keywords", 1, 0, "no negative keyword"),
        ("not_womens", 0, 0, "women's category 2084199089"),
    ]
    assert rows(db_path, "SELECT DISTINCT gate FROM watch_gate_results ORDER BY gate") == [
        ("item_type",), ("negative_keywords",), ("not_womens",),
    ]
    assert rows(db_path, "SELECT COUNT(*) FROM watch_gate_results WHERE gate = 'bids_above_zero'") == [(0,)]


def test_rc24b_c93_zero_bid_listings_have_no_snapshot_and_no_gate_rows(db_path, config_path, fetch_calls):
    assert run_main() == 0
    zero_bid = [listing.auction_id for listing in fixture_listings() if listing.bid_count == 0]
    assert len(zero_bid) == 86
    assert any(auction.startswith("z") for auction in zero_bid), "the fixture has flea market (z) listings with 0 bids"
    snapshot_ids = {r[0] for r in rows(db_path, "SELECT auction_id FROM watch_run_listings")}
    gate_ids = {r[0] for r in rows(db_path, "SELECT auction_id FROM watch_gate_results")}
    assert snapshot_ids.isdisjoint(zero_bid)
    assert gate_ids.isdisjoint(zero_bid)


def test_rc24b_c52_b2_the_run_line_names_the_stored_run_id(db_path, config_path, fetch_calls, capsys):
    assert run_main() == 0
    last_line = capsys.readouterr().out.splitlines()[-1]
    assert last_line.endswith(" survivors=12 page_cap_reached=no run=1")
    assert rows(db_path, "SELECT id FROM watch_runs") == [(1,)]


def test_rc24b_step2_a_normal_run_loads_the_dotenv_file(db_path, config_path, fetch_calls, monkeypatch):
    # Run order step 2: a normal run calls load_dotenv() so RAINCHECK_DB_PATH in .env is honored.
    import dotenv

    calls = []
    monkeypatch.setattr(dotenv, "load_dotenv", lambda *a, **k: calls.append(1) or False)
    if hasattr(cli(), "load_dotenv"):
        monkeypatch.setattr(cli(), "load_dotenv", lambda *a, **k: calls.append(1) or False)
    assert run_main() == 0
    assert calls, "watch_run.main did not call load_dotenv()"


# ---------------------------------------------------------------- criteria 94 and 95


def test_rc24b_c94_a_missing_database_fails_before_any_fetch_and_creates_nothing(
    tmp_path, config_path, fetch_calls, monkeypatch, capsys
):
    missing = tmp_path / "no" / "such.db"
    monkeypatch.setenv("RAINCHECK_DB_PATH", str(missing))
    missing.parent.mkdir()

    code = run_main()

    result = capsys.readouterr()
    assert code == 1
    assert result.out == ""
    assert f"Error: No database found at {missing}" in result.err
    assert fetch_calls.urls == []
    assert review_files() == []
    assert not missing.exists()


def test_rc24b_c95_a_version_5_database_fails_before_any_fetch_and_is_unchanged(
    tmp_path, config_path, fetch_calls, capsys
):
    path = build_v5_database(tmp_path / "test.db")
    before = sha256(path)

    code = run_main()

    result = capsys.readouterr()
    assert code == 1
    assert result.out == ""
    assert "expects version 12" in result.err
    assert fetch_calls.urls == []
    assert review_files() == []
    assert sha256(path) == before


def test_rc24b_c94_an_empty_database_file_fails_with_the_schema_error_before_any_fetch(
    tmp_path, config_path, fetch_calls, capsys
):
    (tmp_path / "test.db").write_bytes(b"")
    code = run_main()
    result = capsys.readouterr()
    assert code == 1 and result.out == ""
    assert result.err.count("Error: ") >= 1 and "is empty" in result.err
    assert fetch_calls.urls == []
    assert review_files() == []


# ---------------------------------------------------------------- criterion 96


def test_rc24b_c96_a_recording_failure_exits_1_with_clean_output_and_deletes_the_new_page(
    db_path, config_path, fetch_calls, monkeypatch, capsys
):
    def boom(*args, **kwargs):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(db, "record_watch_run", boom)

    code = run_main()

    result = capsys.readouterr()
    assert code == 1
    assert result.out == ""
    assert "Error: could not record the watch run (OperationalError)" in result.err
    assert "disk I/O error" not in result.err
    assert review_files() == []
    assert all_empty(db_path)
    assert not Path(latch().MARKER_PATH).exists()


def test_rc24b_c96_a_recording_failure_adds_no_marker_entry_even_when_the_page_write_failed(
    db_path, config_path, fetch_calls, monkeypatch, capsys
):
    def boom(*args, **kwargs):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(db, "record_watch_run", boom)
    fail_page_write(monkeypatch)

    code = run_main()

    result = capsys.readouterr()
    assert code == 1
    assert result.out == ""
    assert "Error: could not record the watch run (OperationalError)" in result.err
    assert "ERROR: REVIEW PAGE NOT WRITTEN" not in result.err
    assert not Path(latch().MARKER_PATH).exists()
    assert review_files() == []


# ---------------------------------------------------------------- criterion 97


@pytest.mark.parametrize("failure", [
    requests.ConnectionError("offline"),
    requests.HTTPError("unavailable", response=type("Response", (), {"status_code": 503})()),
    "<html></html>",
], ids=["connection-error", "http-503", "no-next-data"])
def test_rc24b_c97_a_fetch_failure_stores_nothing(db_path, config_path, fetch_calls, failure, capsys):
    fetch_calls.page = failure
    assert run_main() == 1
    assert capsys.readouterr().out == ""
    assert all_empty(db_path)
    assert review_files() == []
    assert not Path(latch().MARKER_PATH).exists()


# ---------------------------------------------------------------- criterion 98


def test_rc24b_c98_two_runs_store_two_runs_two_pages_and_leave_the_first_unchanged(
    db_path, config_path, fetch_calls, monkeypatch, capsys
):
    assert run_main() == 0
    first_line = capsys.readouterr().out.splitlines()[-1]
    first_rows = (
        rows(db_path, "SELECT * FROM watch_runs WHERE id = 1"),
        rows(db_path, "SELECT * FROM watch_run_listings WHERE run_id = 1 ORDER BY auction_id"),
        rows(db_path, "SELECT * FROM watch_gate_results WHERE run_id = 1 ORDER BY auction_id, gate"),
    )

    set_now(monkeypatch, LATER)  # a distinct start time gives the second page its own file name
    assert run_main() == 0
    second_line = capsys.readouterr().out.splitlines()[-1]

    assert first_line.endswith(" run=1") and second_line.endswith(" run=2")
    assert counts(db_path) == {"watch_runs": 2, "watch_run_listings": 28, "watch_gate_results": 84}
    assert len(review_files()) == 2
    assert (
        rows(db_path, "SELECT * FROM watch_runs WHERE id = 1"),
        rows(db_path, "SELECT * FROM watch_run_listings WHERE run_id = 1 ORDER BY auction_id"),
        rows(db_path, "SELECT * FROM watch_gate_results WHERE run_id = 1 ORDER BY auction_id, gate"),
    ) == first_rows


# ---------------------------------------------------------------- criterion 99


def test_rc24b_c99_a_run_with_no_listings_with_bids_stores_only_the_run_row(
    db_path, config_path, fetch_calls, capsys
):
    fetch_calls.page = make_page([make_record(auctionId=f"a{i}", bidCount=0) for i in range(3)], total=3)

    assert run_main() == 0
    capsys.readouterr()

    assert rows(db_path, "SELECT parsed_count, zero_bid_count, with_bids_count, survivor_count FROM watch_runs") == [
        (3, 3, 0, 0)
    ]
    assert counts(db_path) == {"watch_runs": 1, "watch_run_listings": 0, "watch_gate_results": 0}


# ---------------------------------------------------------------- criterion 100


def test_rc24b_c100_a_gate_error_run_exits_3_and_stores_the_error_row(db_path, config_path, fetch_calls, monkeypatch, capsys):
    explode_not_womens_on_a1(monkeypatch)
    fetch_calls.page = keyword_page()

    assert run_main() == 3
    capsys.readouterr()

    assert rows(
        db_path,
        "SELECT gate, passed, error, reason FROM watch_gate_results WHERE run_id = 1 AND auction_id = ? ORDER BY gate",
        ("a1",),
    ) == [
        ("item_type", 1, 0, "shoes (title word)"),
        ("negative_keywords", 0, 0, "negative keyword 風"),
        ("not_womens", 0, 1, "error: KeyError"),
    ]
    assert rows(db_path, "SELECT SUM(error) FROM watch_gate_results WHERE run_id = 1") == [(1,)]
    assert rows(db_path, "SELECT survivor_count, with_bids_count FROM watch_runs") == [(1, 2)]


# ---------------------------------------------------------------- criterion 101


def test_rc24b_c101_a_page_write_failure_still_stores_the_whole_run_and_names_it_in_the_marker(
    db_path, config_path, fetch_calls, monkeypatch, capsys
):
    fail_page_write(monkeypatch)

    assert run_main() == 3
    capsys.readouterr()

    assert counts(db_path) == {"watch_runs": 1, "watch_run_listings": 14, "watch_gate_results": 42}
    assert rows(db_path, "SELECT id, survivor_count, with_bids_count FROM watch_runs") == [(1, 12, 14)]
    marker = json.loads(Path(latch().MARKER_PATH).read_text(encoding="utf-8"))
    assert [entry["run_id"] for entry in marker["failures"]] == [1]
    assert marker["failures"][0]["yahoo_brand_id"] == "103538"
    assert review_files() == []


# ---------------------------------------------------------------- the b2 parts of criteria 56 and 66


def _forbid_connections(monkeypatch):
    opened = []

    def spy(*args, **kwargs):
        opened.append(1)
        raise AssertionError("db.get_connection must not be called")

    monkeypatch.setattr(db, "get_connection", spy)
    monkeypatch.setattr(db, "get_read_only_connection", spy)
    return opened


def test_rc24b_c56_b2_a_missing_config_never_reaches_the_database(db_path, fetch_calls, monkeypatch, tmp_path, capsys):
    import watch.config

    monkeypatch.setattr(watch.config, "CONFIG_PATH", tmp_path / "absent.toml")
    opened = _forbid_connections(monkeypatch)
    assert run_main() == 1
    assert capsys.readouterr().out == ""
    assert opened == [] and fetch_calls.urls == []
    assert all_empty(db_path)


def test_rc24b_c56_b2_an_invalid_config_never_reaches_the_database(db_path, fetch_calls, monkeypatch, tmp_path, capsys):
    from rc24b_config import config_data, render_toml

    data = config_data()
    data["brands"]["rick_owens"]["yahoo_brand_id"] = "12a"
    install_test_config(monkeypatch, tmp_path, render_toml(data))
    opened = _forbid_connections(monkeypatch)
    assert run_main() == 1
    assert capsys.readouterr().out == ""
    assert opened == [] and fetch_calls.urls == []


def test_rc24b_c56_b2_a_brand_not_in_the_config_never_reaches_the_database(db_path, config_path, fetch_calls, monkeypatch, capsys):
    opened = _forbid_connections(monkeypatch)
    assert run_main(["--yahoo-brand-id", "999"]) == 1
    assert "Error: Yahoo brand 999 is not in the watch config" in capsys.readouterr().err
    assert opened == [] and fetch_calls.urls == []


def test_rc24b_c66_b2_ack_succeeds_with_no_database_and_never_opens_one(tmp_path, fetch_calls, monkeypatch, capsys):
    marker = Path(latch().MARKER_PATH)
    marker.write_text(
        json.dumps({"format": 1, "failures": [{
            "started_at": "2026-11-28T13:00:00+00:00", "yahoo_brand_id": "103538", "run_id": 1, "error": "PermissionError",
        }]}, indent=2) + "\n",
        encoding="utf-8",
    )
    assert not (tmp_path / "test.db").exists()
    opened = _forbid_connections(monkeypatch)

    assert run_main(["--ack"]) == 0

    out = capsys.readouterr().out
    assert out.splitlines()[0] == "Acknowledged 1 review page failure since 2026-11-28:"
    assert "- 2026-11-28T13:00:00+00:00 brand=103538 run=1 error=PermissionError" in out
    assert opened == [] and fetch_calls.urls == []
    assert not marker.exists()
    assert not (tmp_path / "test.db").exists()
    assert review_files() == []


# ================================================================ amendment 2026-11-30 (criteria 96a-96c, 102a)


def test_rc24b_c96a_an_unopenable_database_at_the_early_check_exits_1_with_the_class_name_only(
    db_path, config_path, fetch_calls, monkeypatch, capsys
):
    def locked(*args, **kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(db, "get_connection", locked)

    code = run_main()

    result = capsys.readouterr()
    assert code == 1
    assert "Error: could not open the database (OperationalError)" in result.err.splitlines()
    assert "database is locked" not in result.err
    assert "database is locked" not in result.out
    assert result.out == ""
    assert fetch_calls.urls == []
    assert review_files() == []


def test_rc24b_c96b_a_schema_version_error_while_recording_exits_1_with_its_message_and_no_page(
    db_path, config_path, fetch_calls, monkeypatch, capsys
):
    def refuse(*args, **kwargs):
        raise db.SchemaVersionError("x")

    monkeypatch.setattr(db, "record_watch_run", refuse)

    code = run_main()

    result = capsys.readouterr()
    assert code == 1
    assert "Error: x" in result.err.splitlines()
    assert result.out == ""
    assert review_files() == []
    assert not Path(latch().MARKER_PATH).exists()


def test_rc24b_c96c_a_value_error_while_recording_exits_1_with_the_class_name_only_and_no_page_or_marker(
    db_path, config_path, fetch_calls, monkeypatch, capsys
):
    def clock_stepped_back(*args, **kwargs):
        raise ValueError("boom")

    monkeypatch.setattr(db, "record_watch_run", clock_stepped_back)

    code = run_main()

    result = capsys.readouterr()
    assert code == 1
    assert "Error: could not record the watch run (ValueError)" in result.err.splitlines()
    assert "boom" not in result.err
    assert "boom" not in result.out
    assert result.out == ""
    assert review_files() == []
    assert not Path(latch().MARKER_PATH).exists()


def test_rc24b_c96c_a_value_error_adds_no_marker_entry_even_when_the_page_write_failed(
    db_path, config_path, fetch_calls, monkeypatch, capsys
):
    def clock_stepped_back(*args, **kwargs):
        raise ValueError("boom")

    monkeypatch.setattr(db, "record_watch_run", clock_stepped_back)
    fail_page_write(monkeypatch)

    code = run_main()

    result = capsys.readouterr()
    assert code == 1
    assert "Error: could not record the watch run (ValueError)" in result.err.splitlines()
    assert "ERROR: REVIEW PAGE NOT WRITTEN" not in result.err
    assert result.out == ""
    assert not Path(latch().MARKER_PATH).exists()
    assert all_empty(db_path)


# ---------------------------------------------------------------- criterion 102a (documentation)

DOC_ROOT = Path(__file__).resolve().parent.parent
README_HEADING = "## Upgrading a database to schema version 12"


def _upgrade_section():
    text = (DOC_ROOT / "README.md").read_text(encoding="utf-8")
    assert README_HEADING in text, "README upgrade section is missing"
    section = text.split(README_HEADING, 1)[1]
    return section.split("\n## ", 1)[0]


def _step(label):
    """The text of one step such as P1 or L4: from its bullet to the next bullet or heading."""
    section = _upgrade_section()
    marker = f"- **{label}.**"
    assert marker in section, f"step {label} is missing from the README upgrade section"
    rest = section.split(marker, 1)[1]
    # continuation lines are indented, so only the next bullet or the next heading ends a step
    end = len(rest)
    for stop in ("\n- **", "\n### "):
        index = rest.find(stop)
        if index != -1:
            end = min(end, index)
    return rest[:end]


@pytest.mark.parametrize("label", ["P1", "L1"])
def test_rc24b_c102a_the_readme_backup_steps_make_the_backup_read_only(label):
    assert "chmod 0400" in _step(label)


def test_rc24b_c102a_the_readme_p3_gives_the_full_doctor_command():
    assert "RAINCHECK_DB_PATH=<working file> .venv/bin/python src/reports.py doctor" in _step("P3")


def test_rc24b_c102a_the_readme_l4_checks_for_a_journal_and_wal_file():
    step = _step("L4")
    assert "-journal" in step
    assert "-wal" in step


def test_rc24b_c102a_the_readme_p2_warns_that_only_initialized_means_the_wrong_path():
    step = _step("P2")
    assert "Database initialized at" in step
    assert "Migrated database" in step


# ---------------------------------------------------------------- criterion 102b (documentation)

@pytest.mark.parametrize("label", ["P2", "L2"])
def test_rc24b_c102b_the_readme_working_copy_is_made_writable(label):
    step = _step(label)
    assert "chmod 0600" in step
    if label == "P2":
        # the working copy must be writable before the migration command runs
        assert step.index("chmod 0600") < step.index("src/db.py")


@pytest.mark.parametrize("name", ["reports.md", "database.md"])
def test_rc24b_c102a_the_guides_mention_schema_version_12(name):
    text = (DOC_ROOT / "docs" / name).read_text(encoding="utf-8")
    assert "schema version 12" in text.lower()


# ---------------------------------------------------------------- criteria 102c and 102d (documentation)

def test_rc24b_c102c_the_readme_p2_shows_both_success_lines_in_order():
    step = _step("P2")
    assert "followed by `Database initialized at <path>.`" in step
    assert step.index("Migrated database at <working file>") < step.index("followed by `Database initialized")


def test_rc24b_c102d_the_readme_p3_explains_the_doctor_exit_codes():
    step = _step("P3")
    assert "exits 0" in step
    assert "exits 3" in step
    assert "not the migration" in step
    assert "exit 1" in step
