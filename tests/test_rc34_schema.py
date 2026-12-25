"""RC-34a criterion 2: the migration that added the website tables (version 8), now up to version 11 (RC-35a).

Old databases come from the frozen schema copies in tests/fixtures/db/, never from src/schema.sql.
"""
import hashlib
import sqlite3
from pathlib import Path

import pytest

import db
from conftest import assert_db_is_temp
from dbhelpers import rows, user_version
from rc24b_db import ACCOUNT_TABLES, CODE_TABLES, OLD_TABLES, WATCH_TABLES, build_v5_database, dump_tables, table_names, table_shape
from rc24c1_helpers import build_v6_database

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_V7_PATH = ROOT / "tests" / "fixtures" / "db" / "schema_v7.sql"
SCHEMA_V7_SHA256 = "9862757f9411e02fd89f5fd0fa72e912701232ef7ce384a72cac0ac43650b0fc"
WEBSITE_TABLES = ("website_listings", "website_first_added", "website_state", "website_sellers", "website_sizes", "website_sold")
ALL = OLD_TABLES + WATCH_TABLES + WEBSITE_TABLES + ACCOUNT_TABLES + CODE_TABLES


@pytest.fixture
def db_path(tmp_path):
    assert_db_is_temp(tmp_path)
    return tmp_path / "test.db"


def build_v7_database(path):
    """A version 7 database with stored runs, one emailed listing, and rows in the old tables."""
    build_v6_database(path)
    conn = sqlite3.connect(path)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        # every statement is IF NOT EXISTS, so this adds only what version 6 lacks
        conn.executescript(SCHEMA_V7_PATH.read_text(encoding="utf-8"))
        conn.execute(
            "INSERT INTO watch_emailed_listings (yahoo_brand_id, auction_id, run_id, emailed_at) "
            "VALUES ('103538','a1',1,'2026-11-28T13:00:10+00:00')"
        )
        conn.execute("PRAGMA user_version = 7")
        conn.commit()
    finally:
        conn.close()
    return path


def test_rc34_c2_the_frozen_version_7_schema_is_unchanged_and_has_no_website_table():
    assert hashlib.sha256(SCHEMA_V7_PATH.read_bytes()).hexdigest() == SCHEMA_V7_SHA256
    assert "website_" not in SCHEMA_V7_PATH.read_text(encoding="utf-8")


def test_rc34_c2_the_code_and_the_schema_file_are_at_version_13():
    assert db.SCHEMA_VERSION == 13
    assert sorted(db.MIGRATIONS) == list(range(1, 14))
    first_line = (ROOT / "src" / "schema.sql").read_text(encoding="utf-8").splitlines()[0]
    assert first_line == "-- Schema version 13 (PRAGMA user_version = 13)."


def test_rc34_c2_a_version_7_database_reaches_13_with_every_row_unchanged_and_empty_new_tables(db_path, capsys):
    build_v7_database(db_path)
    before = dump_tables(db_path, OLD_TABLES + WATCH_TABLES)
    assert before["watch_emailed_listings"] and before["watch_runs"]
    capsys.readouterr()

    db.init_db()

    assert f"Migrated database at {db_path} from schema version 7 to 13." in capsys.readouterr().out
    assert user_version(db_path) == 13
    assert dump_tables(db_path, OLD_TABLES + WATCH_TABLES) == before
    assert table_names(db_path) == set(ALL)
    assert all(rows(db_path, f"SELECT COUNT(*) FROM {table}") == [(0,)] for table in WEBSITE_TABLES)
    assert rows(db_path, "PRAGMA integrity_check") == [("ok",)]
    assert rows(db_path, "PRAGMA foreign_key_check") == []


def test_rc34_c2_a_version_5_database_reaches_13_in_one_run_with_every_row_unchanged(db_path, capsys):
    build_v5_database(db_path)
    before = dump_tables(db_path, OLD_TABLES)
    capsys.readouterr()

    db.init_db()

    assert f"Migrated database at {db_path} from schema version 5 to 13." in capsys.readouterr().out
    assert user_version(db_path) == 13
    assert dump_tables(db_path, OLD_TABLES) == before
    assert table_names(db_path) == set(ALL)


@pytest.mark.parametrize("build", [build_v5_database, build_v7_database], ids=["from-5", "from-7"])
def test_rc34_c2_a_migrated_database_has_the_shape_of_a_fresh_one(build, db_path, tmp_path, monkeypatch):
    build(db_path)
    db.init_db()
    fresh = tmp_path / "fresh_reference.db"
    monkeypatch.setenv("RAINCHECK_DB_PATH", str(fresh))
    db.init_db()
    assert user_version(fresh) == 13
    assert table_names(fresh) == table_names(db_path) == set(ALL)
    for table in ALL:
        assert table_shape(db_path, table) == table_shape(fresh, table), table


@pytest.mark.parametrize("build", [None, build_v7_database], ids=["fresh", "migrated"])
def test_rc34_c2_a_second_run_changes_nothing(build, db_path, capsys):
    if build:
        build(db_path)
    db.init_db()
    tables = OLD_TABLES + WATCH_TABLES + WEBSITE_TABLES
    before = dump_tables(db_path, tables)
    schema = rows(db_path, "SELECT name, sql FROM sqlite_master ORDER BY name")
    capsys.readouterr()

    db.init_db()

    assert "Migrated database" not in capsys.readouterr().out
    assert user_version(db_path) == 13
    assert dump_tables(db_path, tables) == before
    assert rows(db_path, "SELECT name, sql FROM sqlite_master ORDER BY name") == schema


def test_rc34_c2_a_failing_migration_8_leaves_version_7_untouched(db_path, monkeypatch):
    build_v7_database(db_path)
    before = dump_tables(db_path, OLD_TABLES + WATCH_TABLES)
    assert 8 in db.MIGRATIONS
    monkeypatch.setitem(db.MIGRATIONS, 8, db.MIGRATIONS[8] + ("INSERT INTO no_such_table VALUES (1)",))

    with pytest.raises(sqlite3.OperationalError):
        db.init_db()

    assert user_version(db_path) == 7
    assert table_names(db_path) == set(OLD_TABLES + WATCH_TABLES)
    assert dump_tables(db_path, OLD_TABLES + WATCH_TABLES) == before


def test_rc34_c2_the_new_code_refuses_a_version_7_database(db_path):
    build_v7_database(db_path)
    with pytest.raises(db.SchemaVersionError, match="expects version 13"):
        db.get_connection().close()
    assert user_version(db_path) == 7


# (name, type, not null, default, position in the primary key), as in the spec
COLUMNS = {
    "website_listings": [
        ("yahoo_brand_id", "TEXT", 1, None, 1),
        ("auction_id", "TEXT", 1, None, 2),
        ("url", "TEXT", 1, None, 0),
        ("title", "TEXT", 1, None, 0),
        ("price_yen", "INTEGER", 1, None, 0),
        ("image_url", "TEXT", 0, None, 0),
        ("end_time", "TEXT", 0, None, 0),
        ("seller_id", "TEXT", 0, None, 0),
        ("seller_rating", "TEXT", 0, None, 0),
        ("read_at", "TEXT", 1, None, 0),
        ("missing", "INTEGER", 1, "0", 0),
        ("bid_count", "INTEGER", 0, None, 0),
        ("page_tries", "INTEGER", 1, "0", 0),
    ],
    "website_sellers": [
        ("seller_id", "TEXT", 1, None, 1),
        ("name", "TEXT", 1, None, 0),
        ("review_count", "INTEGER", 1, None, 0),
        ("read_at", "TEXT", 1, None, 0),
    ],
    "website_sizes": [
        ("auction_id", "TEXT", 1, None, 1),
        ("size", "TEXT", 0, None, 0),
        ("read_at", "TEXT", 1, None, 0),
    ],
    "website_sold": [
        ("auction_id", "TEXT", 1, None, 1), ("yahoo_brand_id", "TEXT", 1, None, 0), ("brand_name", "TEXT", 1, None, 0),
        ("title", "TEXT", 1, None, 0), ("image_url", "TEXT", 0, None, 0), ("price_yen", "INTEGER", 1, None, 0),
        ("bid_count", "INTEGER", 1, None, 0), ("sold_at", "TEXT", 1, None, 0), ("planned_end_at", "TEXT", 0, None, 0),
        ("page_size", "TEXT", 0, None, 0), ("read_at", "TEXT", 1, None, 0),
    ],
    "website_first_added": [("auction_id", "TEXT", 1, None, 1), ("check_day", "TEXT", 1, None, 0)],
    "website_state": [
        ("id", "INTEGER", 0, None, 1),
        ("first_check_day", "TEXT", 1, None, 0),
        ("check_day", "TEXT", 1, None, 0),
        ("next_update_at", "TEXT", 1, None, 0),
        ("problem", "TEXT", 0, None, 0),
    ],
}


@pytest.mark.parametrize("table", WEBSITE_TABLES)
def test_rc34_c2_each_website_table_has_the_spec_columns(db_path, table):
    db.init_db()
    assert [row[1:] for row in rows(db_path, f"PRAGMA table_info({table})")] == COLUMNS[table]


LISTING = "INSERT INTO website_listings (yahoo_brand_id, auction_id, url, title, price_yen, read_at, missing) VALUES ('1',?,'u','t',?,'r',?)"
STATE = "INSERT INTO website_state VALUES (?,'2026-11-28','2026-11-28','2026-11-28T13:30:00+00:00',?)"


@pytest.mark.parametrize("build", [None, build_v7_database], ids=["fresh", "migrated"])
def test_rc34_c2_the_checks_of_the_website_tables(build, db_path):
    if build:
        build(db_path)
    db.init_db()
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(LISTING, ("a1", 1, 0))
        conn.execute(LISTING, ("a2", 5, 1))
        for bad in (("a3", 0, 0), ("a4", -1, 0), ("a5", 5, 2), ("a1", 9, 0)):
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(LISTING, bad)
        for problem in (None, "all", "some", "connection"):
            conn.execute(STATE, (1, problem))
            conn.execute("DELETE FROM website_state WHERE id = 1")
        for bad in ((2, None), (1, "other"), (1, "")):
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(STATE, bad)
    finally:
        conn.close()
