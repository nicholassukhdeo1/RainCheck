"""RC-24b2 criteria 72-85: schema version 6, migration 6, and the table constraints.

Databases are plain sqlite3 files under tmp_path.  Version 5 databases come from the frozen
schema in tests/fixtures/db/schema_v5.sql (tests/rc24b_db.py), never from src/schema.sql, so
they stay version 5 after the schema moves on.
"""
import hashlib
import sqlite3
from pathlib import Path

import pytest

import db
import rc22_fixtures
from conftest import assert_db_is_temp
from dbhelpers import connect, dump_all, rows, run, set_user_version, user_version
from rc24b_db import (
    ALL_TABLES,
    OLD_TABLES,
    SCHEMA_V5_PATH,
    WATCH_TABLES,
    WEBSITE_TABLES,
    build_v5_database,
    dump_tables,
    table_names,
    table_shape,
)

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_V5_SHA256 = "2dff6a468c2c4a36b5e7256ca10d1855be3fcd0ab06426c3142e9f0e32c964d7"
BACK_UP_MESSAGE = "Back up the database, then run python3 src/db.py"


@pytest.fixture
def db_path(tmp_path):
    assert_db_is_temp(tmp_path)
    path = tmp_path / "test.db"
    assert not path.exists()
    return path


@pytest.fixture
def v6_path(db_path):
    db.init_db()
    return db_path


# ---------------------------------------------------------------- criterion 72


def test_rc24b_c72_schema_version_constant_is_13():
    assert db.SCHEMA_VERSION == 13


def test_rc24b_c72_schema_sql_header_says_version_13():
    first_line = (ROOT / "src" / "schema.sql").read_text(encoding="utf-8").splitlines()[0]
    assert first_line == "-- Schema version 13 (PRAGMA user_version = 13)."


def test_rc24b_c72_migrations_run_from_1_to_13():
    assert sorted(db.MIGRATIONS) == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13]


# ---------------------------------------------------------------- criterion 73


def test_rc24b_c73_migration_6_is_the_three_create_table_statements_in_order():
    statements = db.MIGRATIONS[6]
    assert isinstance(statements, tuple)
    assert len(statements) == 3
    assert statements[0].startswith("CREATE TABLE watch_runs (")
    assert statements[1].startswith("CREATE TABLE watch_run_listings (")
    assert statements[2].startswith("CREATE TABLE watch_gate_results (")


@pytest.mark.parametrize("forbidden", ["IF NOT EXISTS", "ALTER", "DROP", "INDEX"])
def test_rc24b_c73_migration_6_has_no_forbidden_keyword(forbidden):
    for statement in db.MIGRATIONS[6]:
        assert forbidden not in statement.upper()


# ---------------------------------------------------------------- criterion 74 (the part a test can hold)


def test_rc24b_c74_the_frozen_version_5_schema_has_the_recorded_hash():
    # The diff check on MIGRATIONS[1] to [5] is a reviewer check; this pins the frozen fixture.
    assert hashlib.sha256(SCHEMA_V5_PATH.read_bytes()).hexdigest() == SCHEMA_V5_SHA256


def test_rc24b_c74_the_frozen_version_5_schema_has_no_watch_tables_and_header_5():
    text = SCHEMA_V5_PATH.read_text(encoding="utf-8")
    assert text.splitlines()[0] == "-- Schema version 5 (PRAGMA user_version = 5)."
    assert "watch_" not in text


# ---------------------------------------------------------------- criterion 75


def _foreign_keys(path, table):
    # PRAGMA foreign_key_list columns: id, seq, table, from, to, on_update, on_delete, match
    return [(r[2], r[3], r[4], r[6]) for r in rows(path, f"PRAGMA foreign_key_list({table})")]


def test_rc24b_c75_fresh_database_is_version_11_with_the_exact_watch_columns(v6_path):
    assert user_version(v6_path) == 13
    cols = lambda table: [r[1] for r in rows(v6_path, f"PRAGMA table_info({table})")]
    assert cols("watch_runs") == [
        "id", "yahoo_brand_id", "config_sha256", "started_at", "finished_at", "pages_fetched",
        "record_count", "parsed_count", "invalid_count", "duplicate_count", "zero_bid_count",
        "with_bids_count", "survivor_count", "page_cap_reached",
    ]
    assert cols("watch_run_listings") == [
        "run_id", "auction_id", "title", "bid_count", "price_yen", "leaf_category_id", "image_url",
    ]
    assert cols("watch_gate_results") == ["run_id", "auction_id", "gate", "passed", "error", "reason"]


def test_rc24b_c75_primary_keys(v6_path):
    def primary_key(table):
        info = rows(v6_path, f"PRAGMA table_info({table})")
        return [r[1] for r in sorted((r for r in info if r[5]), key=lambda r: r[5])]

    assert primary_key("watch_runs") == ["id"]
    assert primary_key("watch_run_listings") == ["run_id", "auction_id"]
    assert primary_key("watch_gate_results") == ["run_id", "auction_id", "gate"]


def test_rc24b_c75_foreign_keys_cascade_and_there_is_no_brand_reference(v6_path):
    assert _foreign_keys(v6_path, "watch_runs") == []
    assert _foreign_keys(v6_path, "watch_run_listings") == [("watch_runs", "run_id", "id", "CASCADE")]
    gate_keys = rows(v6_path, "PRAGMA foreign_key_list(watch_gate_results)")
    assert len({r[0] for r in gate_keys}) == 1, "one composite foreign key, not two"
    assert sorted((r[3], r[4]) for r in gate_keys) == [("auction_id", "auction_id"), ("run_id", "run_id")]
    assert {(r[2], r[6]) for r in gate_keys} == {("watch_run_listings", "CASCADE")}


def test_rc24b_c75_no_watch_column_names_a_seller(v6_path):
    for table in WATCH_TABLES:
        for column in (r[1] for r in rows(v6_path, f"PRAGMA table_info({table})")):
            assert column not in ("seller", "seller_id", "seller_hmac")
            assert "seller" not in column


# ---------------------------------------------------------------- criterion 76


def test_rc24b_c76_a_version_5_database_migrates_keeping_rows_and_matching_a_fresh_one(
    db_path, tmp_path, monkeypatch, capsys
):
    build_v5_database(db_path)
    assert user_version(db_path) == 5
    assert table_names(db_path) == set(OLD_TABLES)
    before = dump_tables(db_path, OLD_TABLES)
    assert all(before[table] for table in OLD_TABLES), "the version 5 fixture needs rows in every old table"
    capsys.readouterr()

    db.init_db()

    out = capsys.readouterr().out
    assert f"Migrated database at {db_path} from schema version 5 to 13." in out
    assert user_version(db_path) == 13
    assert dump_tables(db_path, OLD_TABLES) == before
    assert all(rows(db_path, f"SELECT COUNT(*) FROM {t}") == [(0,)] for t in WATCH_TABLES + WEBSITE_TABLES)
    assert rows(db_path, "PRAGMA integrity_check") == [("ok",)]
    assert rows(db_path, "PRAGMA foreign_key_check") == []

    fresh_path = tmp_path / "fresh_reference.db"
    monkeypatch.setenv("RAINCHECK_DB_PATH", str(fresh_path))
    db.init_db()
    for table in ALL_TABLES:
        assert table_shape(db_path, table) == table_shape(fresh_path, table), table


# ---------------------------------------------------------------- criterion 77


def test_rc24b_c77_a_version_4_database_migrates_through_5_to_6_in_one_call(db_path, capsys):
    rc22_fixtures.build_v4_database(db_path)
    before = dump_all(db_path)
    assert user_version(db_path) == 4
    capsys.readouterr()

    db.init_db()

    assert "from schema version 4 to 13." in capsys.readouterr().out
    assert user_version(db_path) == 13
    after = dump_all(db_path)
    for table in OLD_TABLES:
        if table == "listing_matches":
            # migration 5 appended six deal-time columns; the original three are unchanged
            assert [row[:3] for row in after[table]] == before[table]
        else:
            assert after[table] == before[table], table
    assert all(after[t] == [] for t in WATCH_TABLES + WEBSITE_TABLES)
    assert rows(db_path, "PRAGMA integrity_check") == [("ok",)]
    assert rows(db_path, "PRAGMA foreign_key_check") == []


# ---------------------------------------------------------------- criteria 78 and 79


def test_rc24b_c78_a_failing_last_statement_leaves_version_5_untouched(db_path, monkeypatch):
    build_v5_database(db_path)
    before = dump_tables(db_path, OLD_TABLES)
    monkeypatch.setitem(db.MIGRATIONS, 6, db.MIGRATIONS[6] + ("INSERT INTO no_such_table VALUES (1)",))

    with pytest.raises(sqlite3.OperationalError):
        db.init_db()

    assert user_version(db_path) == 5
    assert table_names(db_path) == set(OLD_TABLES)
    assert dump_tables(db_path, OLD_TABLES) == before
    assert rows(db_path, "PRAGMA integrity_check") == [("ok",)]


def test_rc24b_c79_a_leftover_watch_runs_table_fails_migration_6_and_stays_at_version_5(db_path):
    build_v5_database(db_path)
    run(db_path, "CREATE TABLE watch_runs (id INTEGER PRIMARY KEY)")
    before = dump_tables(db_path, OLD_TABLES)

    with pytest.raises(sqlite3.OperationalError):
        db.init_db()

    assert user_version(db_path) == 5
    assert table_names(db_path) == set(OLD_TABLES) | {"watch_runs"}
    assert dump_tables(db_path, OLD_TABLES) == before


# ---------------------------------------------------------------- criterion 80


def _insert_run(path, run_id=1):
    run(
        path,
        "INSERT INTO watch_runs (id, yahoo_brand_id, config_sha256, started_at, finished_at, pages_fetched, "
        "record_count, parsed_count, invalid_count, duplicate_count, zero_bid_count, with_bids_count, "
        "survivor_count, page_cap_reached) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (run_id, "103538", "a" * 64, "2026-11-28T13:00:00+00:00", "2026-11-28T13:00:05+00:00", 1, 3, 3, 0, 0, 1, 2, 1, 0),
    )


def test_rc24b_c80_init_db_on_a_current_database_is_a_no_op(v6_path):
    _insert_run(v6_path)
    before = dump_all(v6_path)
    assert before["watch_runs"], "the probe run must be stored"

    db.init_db()

    assert user_version(v6_path) == 13
    assert dump_all(v6_path) == before


# ---------------------------------------------------------------- criterion 81


def _read_only():
    return db.get_read_only_connection()


def _refusal_message(open_fn):
    try:
        conn = open_fn()
    except db.SchemaVersionError as exc:
        return str(exc)
    conn.close()
    pytest.fail("the database was not refused")


@pytest.mark.parametrize("opener", [db.get_connection, "read_only"], ids=["get_connection", "get_read_only_connection"])
def test_rc24b_c81_a_version_5_database_is_refused_with_the_back_up_message(db_path, opener):
    build_v5_database(db_path)
    message = _refusal_message(_read_only if opener == "read_only" else opener)
    assert "schema version 5" in message
    assert "expects version 13" in message
    assert BACK_UP_MESSAGE in message
    assert user_version(db_path) == 5


@pytest.mark.parametrize("opener", [db.get_connection, "read_only"], ids=["get_connection", "get_read_only_connection"])
def test_rc24b_c81_a_version_14_database_is_refused_as_from_a_newer_raincheck(db_path, opener):
    build_v5_database(db_path)
    set_user_version(db_path, 14)
    message = _refusal_message(_read_only if opener == "read_only" else opener)
    assert "schema version 14" in message
    assert "newer RainCheck" in message
    assert user_version(db_path) == 14


# ---------------------------------------------------------------- criterion 82 (watch_runs constraints)

RUN = dict(
    id=1,
    yahoo_brand_id="103538",
    config_sha256="a" * 64,
    started_at="2026-11-28T13:00:00+00:00",
    finished_at="2026-11-28T13:00:05+00:00",
    pages_fetched=1,
    record_count=3,
    parsed_count=3,
    invalid_count=0,
    duplicate_count=0,
    zero_bid_count=1,
    with_bids_count=2,
    survivor_count=1,
    page_cap_reached=0,
)


def _insert_run_row(path, **overrides):
    values = {**RUN, **overrides}
    conn = connect(path)
    try:
        conn.execute(
            f"INSERT INTO watch_runs ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})",
            tuple(values.values()),
        )
        conn.commit()
    finally:
        conn.close()


def test_rc24b_c82_a_valid_run_row_is_accepted(v6_path):
    _insert_run_row(v6_path)
    assert rows(v6_path, "SELECT id, yahoo_brand_id, page_cap_reached FROM watch_runs") == [(1, "103538", 0)]


def test_rc24b_c82_boundary_values_are_accepted(v6_path):
    # equal timestamps, all-zero counts apart from pages_fetched, a cap flag of 1, a 0-9a-f hash
    _insert_run_row(
        v6_path,
        finished_at=RUN["started_at"], config_sha256="0123456789abcdef" * 4, page_cap_reached=1,
        record_count=0, parsed_count=0, zero_bid_count=0, with_bids_count=0, survivor_count=0,
    )
    assert rows(v6_path, "SELECT COUNT(*) FROM watch_runs") == [(1,)]


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param(dict(yahoo_brand_id=""), id="brand-empty"),
        pytest.param(dict(yahoo_brand_id="12a"), id="brand-not-digits"),
        pytest.param(dict(config_sha256="a" * 63), id="sha-63-chars"),
        pytest.param(dict(config_sha256="a" * 65), id="sha-65-chars"),
        pytest.param(dict(config_sha256="A" * 64), id="sha-uppercase"),
        pytest.param(dict(config_sha256="g" * 64), id="sha-not-hex"),
        pytest.param(dict(started_at="2026-11-28T13:00:05+00:00", finished_at="2026-11-28T13:00:00+00:00"), id="finished-before-started"),
        pytest.param(dict(pages_fetched=0), id="pages-fetched-0"),
        pytest.param(dict(record_count=-1, parsed_count=-1, zero_bid_count=-3), id="negative-record-count"),
        pytest.param(dict(record_count=2, parsed_count=3, invalid_count=0, duplicate_count=-1), id="negative-duplicate-count"),
        pytest.param(dict(record_count=2, invalid_count=-1), id="negative-invalid-count"),
        pytest.param(dict(zero_bid_count=-1, with_bids_count=4), id="negative-zero-bid-count"),
        pytest.param(dict(survivor_count=-1), id="negative-survivor-count"),
        pytest.param(dict(page_cap_reached=2), id="page-cap-2"),
        pytest.param(dict(record_count=4), id="record-equation-broken"),
        pytest.param(dict(zero_bid_count=0), id="parsed-equation-broken"),
        pytest.param(dict(survivor_count=3), id="survivors-above-with-bids"),
    ],
)
def test_rc24b_c82_invalid_run_rows_raise_integrity_error(v6_path, overrides):
    with pytest.raises(sqlite3.IntegrityError):
        _insert_run_row(v6_path, **overrides)
    assert rows(v6_path, "SELECT COUNT(*) FROM watch_runs") == [(0,)]


# ---------------------------------------------------------------- criterion 83 (watch_run_listings)

SNAPSHOT = dict(
    run_id=1, auction_id="a1", title="Rick Owens tee", bid_count=3, price_yen=12000,
    leaf_category_id=2084199088, image_url="https://img.example.test/a1.jpg",
)


@pytest.fixture
def run_db(v6_path):
    _insert_run(v6_path)
    return v6_path


def _insert_snapshot(path, **overrides):
    values = {**SNAPSHOT, **overrides}
    conn = connect(path)  # foreign keys ON
    try:
        conn.execute(
            f"INSERT INTO watch_run_listings ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})",
            tuple(values.values()),
        )
        conn.commit()
    finally:
        conn.close()


def test_rc24b_c83_a_valid_snapshot_is_accepted_and_nulls_are_allowed(run_db):
    _insert_snapshot(run_db)
    _insert_snapshot(run_db, auction_id="a2", leaf_category_id=None, image_url=None)
    assert rows(run_db, "SELECT auction_id, leaf_category_id, image_url FROM watch_run_listings ORDER BY auction_id") == [
        ("a1", 2084199088, "https://img.example.test/a1.jpg"),
        ("a2", None, None),
    ]


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param(dict(run_id=99), id="run-does-not-exist"),
        pytest.param(dict(auction_id=""), id="auction-id-empty"),
        pytest.param(dict(auction_id="../x"), id="auction-id-path"),
        pytest.param(dict(title=""), id="title-empty"),
        pytest.param(dict(title="   "), id="title-blank"),
        pytest.param(dict(bid_count=0), id="bid-count-0"),
        pytest.param(dict(price_yen=0), id="price-0"),
        pytest.param(dict(leaf_category_id="5x"), id="leaf-text"),
        pytest.param(dict(leaf_category_id=1.5), id="leaf-real"),
        pytest.param(dict(image_url=""), id="image-empty"),
        pytest.param(dict(image_url="  "), id="image-blank"),
    ],
)
def test_rc24b_c83_invalid_snapshot_rows_raise_integrity_error(run_db, overrides):
    with pytest.raises(sqlite3.IntegrityError):
        _insert_snapshot(run_db, **overrides)
    assert rows(run_db, "SELECT COUNT(*) FROM watch_run_listings") == [(0,)]


def test_rc24b_c83_a_repeated_run_and_auction_pair_raises_integrity_error(run_db):
    _insert_snapshot(run_db)
    with pytest.raises(sqlite3.IntegrityError):
        _insert_snapshot(run_db, title="another title")
    assert rows(run_db, "SELECT COUNT(*) FROM watch_run_listings") == [(1,)]


def test_rc24b_c83_the_same_auction_in_two_runs_is_allowed(run_db):
    _insert_run(run_db, run_id=2)
    _insert_snapshot(run_db, run_id=1)
    _insert_snapshot(run_db, run_id=2)
    assert rows(run_db, "SELECT run_id FROM watch_run_listings ORDER BY run_id") == [(1,), (2,)]


# ---------------------------------------------------------------- criterion 84 (watch_gate_results)

GATE = dict(run_id=1, auction_id="a1", gate="not_womens", passed=1, error=0, reason="not a women's category")


@pytest.fixture
def snapshot_db(run_db):
    _insert_snapshot(run_db)
    return run_db


def _insert_gate(path, **overrides):
    values = {**GATE, **overrides}
    conn = connect(path)  # foreign keys ON
    try:
        conn.execute(
            f"INSERT INTO watch_gate_results ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})",
            tuple(values.values()),
        )
        conn.commit()
    finally:
        conn.close()


def test_rc24b_c84_valid_gate_rows_are_accepted_including_an_error_row_and_boundary_lengths(snapshot_db):
    _insert_gate(snapshot_db)
    _insert_gate(snapshot_db, gate="negative_keywords", passed=0, error=1, reason="error: KeyError")
    _insert_gate(snapshot_db, gate="g" * 40, reason="r" * 80)
    _insert_gate(snapshot_db, gate="gate_2", passed=0, reason="negative keyword 風")
    assert rows(snapshot_db, "SELECT gate, passed, error FROM watch_gate_results ORDER BY gate") == [
        ("gate_2", 0, 0), ("g" * 40, 1, 0), ("negative_keywords", 0, 1), ("not_womens", 1, 0),
    ]


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param(dict(auction_id="zz"), id="no-snapshot-though-run-exists"),
        pytest.param(dict(run_id=2), id="no-such-run"),
        pytest.param(dict(passed=2), id="passed-2"),
        pytest.param(dict(error=2), id="error-2"),
        pytest.param(dict(passed=1, error=1, reason="error: KeyError"), id="error-with-passed"),
        pytest.param(dict(passed=0, error=1, reason="broken"), id="error-reason-without-prefix"),
        pytest.param(dict(passed=0, error=0, reason="error: KeyError"), id="prefix-without-error"),
        pytest.param(dict(reason=""), id="reason-empty"),
        pytest.param(dict(reason="   "), id="reason-blank"),
        pytest.param(dict(reason="r" * 81), id="reason-81"),
        pytest.param(dict(gate="Bad"), id="gate-uppercase"),
        pytest.param(dict(gate="1gate"), id="gate-starts-with-digit"),
        pytest.param(dict(gate="g" * 41), id="gate-41"),
        pytest.param(dict(gate=""), id="gate-empty"),
        pytest.param(dict(gate="bad-name"), id="gate-hyphen"),
    ],
)
def test_rc24b_c84_invalid_gate_rows_raise_integrity_error(snapshot_db, overrides):
    with pytest.raises(sqlite3.IntegrityError):
        _insert_gate(snapshot_db, **overrides)
    assert rows(snapshot_db, "SELECT COUNT(*) FROM watch_gate_results") == [(0,)]


def test_rc24b_c84_a_repeated_run_auction_gate_triple_raises_integrity_error(snapshot_db):
    _insert_gate(snapshot_db)
    with pytest.raises(sqlite3.IntegrityError):
        _insert_gate(snapshot_db, passed=0, reason="negative keyword 風")
    assert rows(snapshot_db, "SELECT COUNT(*) FROM watch_gate_results") == [(1,)]


# ---------------------------------------------------------------- criterion 85 (cascades)


@pytest.fixture
def two_runs_db(v6_path):
    for run_id in (1, 2):
        _insert_run(v6_path, run_id=run_id)
        for auction in ("a1", "a2"):
            _insert_snapshot(v6_path, run_id=run_id, auction_id=auction)
            for gate in ("not_womens", "negative_keywords"):
                _insert_gate(v6_path, run_id=run_id, auction_id=auction, gate=gate)
    return v6_path


def test_rc24b_c85_deleting_a_run_deletes_only_its_snapshots_and_gate_rows(two_runs_db):
    run(two_runs_db, "DELETE FROM watch_runs WHERE id = ?", (1,))
    assert rows(two_runs_db, "SELECT id FROM watch_runs") == [(2,)]
    assert rows(two_runs_db, "SELECT DISTINCT run_id FROM watch_run_listings") == [(2,)]
    assert rows(two_runs_db, "SELECT COUNT(*) FROM watch_run_listings") == [(2,)]
    assert rows(two_runs_db, "SELECT DISTINCT run_id FROM watch_gate_results") == [(2,)]
    assert rows(two_runs_db, "SELECT COUNT(*) FROM watch_gate_results") == [(4,)]


def test_rc24b_c85_deleting_one_snapshot_deletes_only_its_own_gate_rows(two_runs_db):
    run(two_runs_db, "DELETE FROM watch_run_listings WHERE run_id = ? AND auction_id = ?", (1, "a1"))
    assert rows(two_runs_db, "SELECT run_id, auction_id FROM watch_run_listings ORDER BY run_id, auction_id") == [
        (1, "a2"), (2, "a1"), (2, "a2"),
    ]
    assert rows(
        two_runs_db,
        "SELECT run_id, auction_id, COUNT(*) FROM watch_gate_results GROUP BY run_id, auction_id "
        "ORDER BY run_id, auction_id",
    ) == [(1, "a2", 2), (2, "a1", 2), (2, "a2", 2)]
    assert rows(two_runs_db, "SELECT COUNT(*) FROM watch_runs") == [(2,)]
