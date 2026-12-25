"""RC-24c1 criteria 10-15: schema version 7, migration 7, get_emailed_auction_ids, recording_watch_email.

Databases live under tmp_path (conftest points RAINCHECK_DB_PATH there).  Version 5 and 6 databases come
from frozen schema copies (tests/fixtures/db/schema_v5.sql and schema_v6.sql), never from src/schema.sql.
"""
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import db
from conftest import assert_db_is_temp
from dbhelpers import rows, user_version
from rc24b_db import ALL_TABLES, OLD_TABLES, WEBSITE_TABLES, build_v5_database, dump_tables, table_names, table_shape
from rc24c1_helpers import build_v6_database, db_rows

ROOT = Path(__file__).resolve().parent.parent
T0 = datetime(2026, 12, 21, 1, 0, 0, tzinfo=timezone.utc)
TABLE = "watch_emailed_listings"
V6_TABLES = OLD_TABLES + ("watch_runs", "watch_run_listings", "watch_gate_results")


def recording_watch_email(brand, run_id, auction_ids, emailed_at):
    """One brand's marks, in the shape the RC-24c1 criteria describe; RC-26 made the function take several brands."""
    return db.recording_watch_emails([(brand, run_id, auction_ids)], emailed_at)


@pytest.fixture
def db_path(tmp_path):
    assert_db_is_temp(tmp_path)
    path = tmp_path / "test.db"
    assert not path.exists()
    return path


@pytest.fixture
def v7_path(db_path):
    db.init_db()
    return db_path


def store_run(auction_ids=("a1", "b2", "c3"), brand="103538"):
    """Store one watch run in which every listing passed; returns its run id."""
    count = len(auction_ids)
    summary = db.WatchRunSummary(
        yahoo_brand_id=brand, config_sha256="a" * 64, started_at=T0, finished_at=T0 + timedelta(seconds=5),
        pages_fetched=1, record_count=count + 2, parsed_count=count + 2, invalid_count=0, duplicate_count=0,
        zero_bid_count=2, with_bids_count=count, survivor_count=count, page_cap_reached=False,
    )
    snapshots = [
        db.WatchListingSnapshot(auction_id=a, title=f"Rick Owens {a}", bid_count=2, price_yen=1000, leaf_category_id=None, image_url=None)
        for a in auction_ids
    ]
    gates = [
        db.WatchGateRow(auction_id=a, gate="not_womens", passed=True, error=False, reason="not a women's category")
        for a in auction_ids
    ]
    return db.record_watch_run(summary, snapshots, gates)


def emailed_rows(path):
    return db_rows(path, f"SELECT yahoo_brand_id, auction_id, run_id, emailed_at FROM {TABLE} ORDER BY yahoo_brand_id, auction_id")


def fk_connection(path):
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


# ---------------------------------------------------------------- criterion 10


def test_rc24c1_c10_schema_version_constant_is_13():
    assert db.SCHEMA_VERSION == 13


def test_rc24c1_c10_schema_sql_header_says_version_13():
    first_line = (ROOT / "src" / "schema.sql").read_text(encoding="utf-8").splitlines()[0]
    assert first_line == "-- Schema version 13 (PRAGMA user_version = 13)."


def test_rc24c1_c10_the_frozen_version_6_copy_is_a_version_6_schema_without_the_new_table():
    text = (ROOT / "tests" / "fixtures" / "db" / "schema_v6.sql").read_text(encoding="utf-8")
    assert text.splitlines()[0] == "-- Schema version 6 (PRAGMA user_version = 6)."
    assert TABLE not in text


def test_rc24c1_c10_migration_7_is_the_single_matching_create_table_statement():
    assert sorted(db.MIGRATIONS) == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13]
    statements = db.MIGRATIONS[7]
    assert isinstance(statements, tuple) and len(statements) == 1
    assert statements[0].startswith("CREATE TABLE")
    assert TABLE in statements[0]


def test_rc24c1_c10_a_fresh_database_has_the_exact_columns_and_keys(v7_path):
    info = rows(v7_path, f"PRAGMA table_info({TABLE})")
    assert [r[1] for r in info] == ["yahoo_brand_id", "auction_id", "run_id", "emailed_at"]
    assert all(r[3] == 1 for r in info), "every column is NOT NULL"
    assert [r[1] for r in sorted((r for r in info if r[5]), key=lambda r: r[5])] == ["yahoo_brand_id", "auction_id"]
    keys = rows(v7_path, f"PRAGMA foreign_key_list({TABLE})")
    assert len({r[0] for r in keys}) == 1, "one composite foreign key"
    assert sorted((r[3], r[4]) for r in keys) == [("auction_id", "auction_id"), ("run_id", "run_id")]
    assert {r[2] for r in keys} == {"watch_run_listings"}
    # no ON DELETE CASCADE on purpose: the on_delete action is NO ACTION
    assert {r[6] for r in keys} == {"NO ACTION"}


def test_rc24c1_c10_a_migrated_version_6_database_matches_a_fresh_one_in_shape(db_path, tmp_path, monkeypatch):
    build_v6_database(db_path)
    db.init_db()
    fresh_path = tmp_path / "fresh_reference.db"
    monkeypatch.setenv("RAINCHECK_DB_PATH", str(fresh_path))
    db.init_db()
    assert table_shape(db_path, TABLE)["table_info"], "the migrated database has no watch_emailed_listings table"
    for table in ALL_TABLES:
        assert table_shape(db_path, table) == table_shape(fresh_path, table), table


BAD_ROWS = [
    ("", "a1", 1, "2026-12-21T01:00:00+00:00"),           # empty brand
    ("12a", "a1", 1, "2026-12-21T01:00:00+00:00"),        # non-digit brand
    (None, "a1", 1, "2026-12-21T01:00:00+00:00"),
    ("103538", None, 1, "2026-12-21T01:00:00+00:00"),
    ("103538", "a1", None, "2026-12-21T01:00:00+00:00"),
    ("103538", "a1", 1, None),
    ("103538", "zz9", 1, "2026-12-21T01:00:00+00:00"),    # no such listing in that run (foreign key)
    ("103538", "a1", 99, "2026-12-21T01:00:00+00:00"),    # no such run (foreign key)
]


@pytest.mark.parametrize("how", ["fresh", "migrated"])
def test_rc24c1_c10_constraints_behave_the_same_on_a_fresh_and_a_migrated_database(db_path, how):
    if how == "fresh":
        db.init_db()
        store_run()
    else:
        build_v6_database(db_path)
        db.init_db()
    conn = fk_connection(db_path)
    try:
        run_id = 1
        conn.execute(
            f"INSERT INTO {TABLE} (yahoo_brand_id, auction_id, run_id, emailed_at) VALUES (?,?,?,?)",
            ("103538", "a1", run_id, "2026-12-21T01:00:00+00:00"),
        )
        for bad in BAD_ROWS:
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(f"INSERT INTO {TABLE} (yahoo_brand_id, auction_id, run_id, emailed_at) VALUES (?,?,?,?)", bad)
        with pytest.raises(sqlite3.IntegrityError):  # the primary key
            conn.execute(
                f"INSERT INTO {TABLE} (yahoo_brand_id, auction_id, run_id, emailed_at) VALUES (?,?,?,?)",
                ("103538", "a1", run_id, "2026-12-22T01:00:00+00:00"),
            )
    finally:
        conn.close()


# ---------------------------------------------------------------- criterion 11


def test_rc24c1_c11_a_version_6_database_with_runs_keeps_every_row_and_gets_an_empty_table(db_path, capsys):
    build_v6_database(db_path)
    assert user_version(db_path) == 6
    before = dump_tables(db_path, V6_TABLES)
    assert before["watch_runs"] and before["watch_run_listings"] and before["watch_gate_results"]
    assert all(before[t] for t in OLD_TABLES if t in ("brands", "items"))
    capsys.readouterr()

    db.init_db()

    assert f"Migrated database at {db_path} from schema version 6 to 13." in capsys.readouterr().out
    assert user_version(db_path) == 13
    assert dump_tables(db_path, V6_TABLES) == before
    assert table_names(db_path) == set(V6_TABLES) | {TABLE} | set(WEBSITE_TABLES)
    assert rows(db_path, f"SELECT COUNT(*) FROM {TABLE}") == [(0,)]
    assert rows(db_path, "PRAGMA integrity_check") == [("ok",)]
    assert rows(db_path, "PRAGMA foreign_key_check") == []


def test_rc24c1_c11_a_version_5_database_reaches_13_in_one_run(db_path, capsys):
    build_v5_database(db_path)
    before = dump_tables(db_path, OLD_TABLES)
    capsys.readouterr()

    db.init_db()

    assert "from schema version 5 to 13." in capsys.readouterr().out
    assert user_version(db_path) == 13
    assert dump_tables(db_path, OLD_TABLES) == before
    assert table_names(db_path) == set(V6_TABLES) | {TABLE} | set(WEBSITE_TABLES)
    assert rows(db_path, f"SELECT COUNT(*) FROM {TABLE}") == [(0,)]


def test_rc24c1_c11_a_failing_migration_7_leaves_version_6_untouched(db_path, monkeypatch):
    build_v6_database(db_path)
    before = dump_tables(db_path, V6_TABLES)
    monkeypatch.setitem(db.MIGRATIONS, 7, db.MIGRATIONS[7] + ("INSERT INTO no_such_table VALUES (1)",))

    with pytest.raises(sqlite3.OperationalError):
        db.init_db()

    assert user_version(db_path) == 6
    assert table_names(db_path) == set(V6_TABLES)
    assert dump_tables(db_path, V6_TABLES) == before
    assert rows(db_path, "PRAGMA integrity_check") == [("ok",)]


def test_rc24c1_c11_the_new_code_refuses_a_version_6_database_until_it_is_migrated(db_path):
    build_v6_database(db_path)
    with pytest.raises(db.SchemaVersionError, match="expects version 13"):
        # close() only matters when the refusal is missing: the test must fail without leaking a connection
        db.get_connection().close()
    assert user_version(db_path) == 6


# ---------------------------------------------------------------- get_emailed_auction_ids (support for 12 and 13)


def test_rc24c1_c12_get_emailed_auction_ids_is_an_empty_set_before_the_first_email(v7_path):
    assert db.get_emailed_auction_ids() == set()


def test_rc24c1_c12_get_emailed_auction_ids_returns_every_brands_ids_as_a_set_of_str(v7_path):
    run_id = store_run()
    with recording_watch_email("103538", run_id, ["a1", "b2"], T0):
        pass
    with recording_watch_email("777777", run_id, ["c3"], T0):
        pass
    # RC-28: a listing emailed for one brand is not emailed again for another
    result = db.get_emailed_auction_ids()
    assert isinstance(result, set)
    assert result == {"a1", "b2", "c3"}


# ---------------------------------------------------------------- criterion 12


def test_rc24c1_c12_the_rows_are_committed_when_the_block_ends_normally(v7_path):
    run_id = store_run()
    with recording_watch_email("103538", run_id, ["a1", "c3"], T0):
        pass
    stored = emailed_rows(v7_path)
    assert [(r[0], r[1], r[2]) for r in stored] == [("103538", "a1", run_id), ("103538", "c3", run_id)]
    # emailed_at is the given instant (stored in UTC)
    assert all(datetime.fromisoformat(r[3]) == T0 for r in stored)


def test_rc24c1_c12_emailed_at_is_converted_from_another_timezone(v7_path):
    run_id = store_run()
    jst = timezone(timedelta(hours=9))
    with recording_watch_email("103538", run_id, ["a1"], T0.astimezone(jst)):
        pass
    assert datetime.fromisoformat(emailed_rows(v7_path)[0][3]) == T0


def test_rc24c1_c12_no_row_is_stored_when_the_block_raises_and_the_error_propagates(v7_path):
    run_id = store_run()
    with pytest.raises(RuntimeError, match="gmail down"):
        with recording_watch_email("103538", run_id, ["a1", "b2"], T0):
            raise RuntimeError("gmail down")
    assert emailed_rows(v7_path) == []
    assert db.get_emailed_auction_ids() == set()


def test_rc24c1_c12_the_rows_are_held_under_a_write_lock_during_the_block_and_invisible_to_others(v7_path):
    run_id = store_run()
    with recording_watch_email("103538", run_id, ["a1"], T0):
        # inserted but not committed: another connection sees nothing and cannot take the write lock
        other = sqlite3.connect(v7_path, timeout=0.1)
        try:
            assert other.execute(f"SELECT COUNT(*) FROM {TABLE}").fetchone() == (0,)
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                other.execute("BEGIN IMMEDIATE")
        finally:
            other.close()
    assert len(emailed_rows(v7_path)) == 1


def test_rc24c1_c12_the_rows_are_inserted_before_the_block_body_runs(v7_path):
    run_id = store_run()
    with pytest.raises(sqlite3.IntegrityError):
        with recording_watch_email("103538", run_id, ["a1", "not-in-the-run"], T0):
            pytest.fail("the body must not run when a row cannot be inserted")
    assert emailed_rows(v7_path) == []


# ---------------------------------------------------------------- criterion 13


def test_rc24c1_c13_recording_the_same_brand_and_auction_twice_raises_before_the_block_runs(v7_path):
    run_id = store_run()
    with recording_watch_email("103538", run_id, ["a1"], T0):
        pass
    ran = []
    with pytest.raises(sqlite3.IntegrityError):
        with recording_watch_email("103538", run_id, ["b2", "a1"], T0):
            ran.append("body")
    assert ran == []
    # the failed call left nothing behind, not even the row that was fine ("b2")
    assert [r[1] for r in emailed_rows(v7_path)] == ["a1"]


def test_rc24c1_c13_the_same_auction_id_for_another_brand_is_accepted(v7_path):
    run_id = store_run()
    with recording_watch_email("103538", run_id, ["a1"], T0):
        pass
    with recording_watch_email("777777", run_id, ["a1"], T0):
        pass
    assert [(r[0], r[1]) for r in emailed_rows(v7_path)] == [("103538", "a1"), ("777777", "a1")]


def test_rc24c1_c13_a_wrong_run_id_fails_before_the_block_runs(v7_path):
    run_id = store_run()
    with pytest.raises(sqlite3.IntegrityError):
        with recording_watch_email("103538", run_id + 5, ["a1"], T0):
            pytest.fail("the body must not run")
    assert emailed_rows(v7_path) == []


# ---------------------------------------------------------------- criterion 14


@pytest.mark.parametrize(
    "brand, ids, when",
    [
        ("12a", ["a1"], T0),
        ("", ["a1"], T0),
        ("10 3", ["a1"], T0),
        (103538, ["a1"], T0),
        ("103538", [], T0),
        ("103538", ["a1"], datetime(2026, 12, 21, 1, 0, 0)),
    ],
    ids=["non-digit-brand", "empty-brand", "space-in-brand", "int-brand", "empty-id-list", "naive-datetime"],
)
def test_rc24c1_c14_invalid_input_raises_value_error_without_opening_the_database(monkeypatch, tmp_path, brand, ids, when):
    assert_db_is_temp(tmp_path)

    def must_not_open(*args, **kwargs):
        pytest.fail("the database was opened for invalid input")

    monkeypatch.setattr(db, "get_connection", must_not_open)
    real_connect = sqlite3.connect
    monkeypatch.setattr(sqlite3, "connect", must_not_open)
    with pytest.raises(ValueError):
        with recording_watch_email(brand, 1, ids, when):
            pytest.fail("the body must not run")
    monkeypatch.setattr(sqlite3, "connect", real_connect)
    assert not (tmp_path / "test.db").exists()


# ---------------------------------------------------------------- criterion 15


def test_rc24c1_c15_deleting_a_run_that_has_an_emailed_listing_raises_integrity_error(v7_path):
    run_id = store_run()
    with recording_watch_email("103538", run_id, ["a1"], T0):
        pass
    conn = fk_connection(v7_path)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM watch_runs WHERE id = ?", (run_id,))
    finally:
        conn.close()
    # nothing was deleted
    assert rows(v7_path, "SELECT COUNT(*) FROM watch_runs") == [(1,)]
    assert rows(v7_path, "SELECT COUNT(*) FROM watch_run_listings") == [(3,)]
    assert len(emailed_rows(v7_path)) == 1


def test_rc24c1_c15_a_run_without_emailed_listings_still_deletes_with_its_snapshots(v7_path):
    run_id = store_run()
    conn = fk_connection(v7_path)
    try:
        conn.execute("DELETE FROM watch_runs WHERE id = ?", (run_id,))
        conn.commit()
    finally:
        conn.close()
    assert rows(v7_path, "SELECT COUNT(*) FROM watch_run_listings") == [(0,)]


# ---------------------------------------------------------------- RC-26: several brands in one transaction


def test_rc26_the_marks_of_every_brand_are_stored_together(v7_path):
    run_id = store_run()
    with db.recording_watch_emails([("103538", run_id, ["a1"]), ("777777", run_id, ["b2", "c3"])], T0):
        assert emailed_rows(v7_path) == []
    assert [(brand, auction_id) for brand, auction_id, *_ in emailed_rows(v7_path)] == [
        ("103538", "a1"), ("777777", "b2"), ("777777", "c3")
    ]


def test_rc26_a_problem_with_one_brands_marks_stores_none_and_never_reaches_the_send(v7_path):
    run_id = store_run()
    with pytest.raises(sqlite3.IntegrityError):
        with db.recording_watch_emails([("103538", run_id, ["a1"]), ("777777", run_id + 5, ["b2"])], T0):
            pytest.fail("the block, which sends the email, must not run")
    assert emailed_rows(v7_path) == []


@pytest.mark.parametrize("marks", [[], [("103538", 1, ["a1"]), ("777777", 1, [])], [("103538", 1, ["a1"]), ("x", 1, ["b2"])]])
def test_rc26_bad_marks_are_refused_before_a_connection_is_opened(v7_path, monkeypatch, marks):
    monkeypatch.setattr(db, "get_connection", lambda: pytest.fail("no connection may be opened"))
    with pytest.raises(ValueError):
        with db.recording_watch_emails(marks, T0):
            pytest.fail("the block must not run")
