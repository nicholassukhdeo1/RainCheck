"""RC-34e2 criteria 24, 25 and the upgrade's documentation: schema version 10, now 11 (RC-35a).

The version 9 database is the frozen version 8 one with version 9's two changes written out here,
never anything from src/.
"""
import re
import shutil
import sqlite3
from pathlib import Path

import pytest

import db
from conftest import assert_db_is_temp
from dbhelpers import rows, user_version
from rc24b_db import ACCOUNT_TABLES, CODE_TABLES, OLD_TABLES, WATCH_TABLES, dump_tables, table_names, table_shape
from rc34_helpers import SELLER_ID
from test_rc24b_upgrade import _run_db_script, _upgrade_section
from test_rc34d1_upgrade import build_v8_database

ROOT = Path(__file__).resolve().parent.parent
KEPT = OLD_TABLES + WATCH_TABLES + ("website_listings", "website_first_added", "website_state", "website_sellers")
ALL = KEPT + ("website_sizes", "website_sold") + ACCOUNT_TABLES + CODE_TABLES
# website_listings gains page_tries in version 11, so it is compared by its version 9 columns
SAME_SHAPE = tuple(table for table in KEPT if table != "website_listings")
V9_LISTING = (
    "SELECT yahoo_brand_id, auction_id, url, title, price_yen, image_url, end_time, seller_id, seller_rating, "
    "read_at, missing, bid_count FROM website_listings ORDER BY auction_id"
)


def kept_values(path):
    return dump_tables(path, SAME_SHAPE), rows(path, V9_LISTING)


@pytest.fixture
def db_path(tmp_path):
    assert_db_is_temp(tmp_path)
    return tmp_path / "test.db"


def build_v9_database(path):
    build_v8_database(path)
    conn = sqlite3.connect(path)
    try:
        with conn:
            conn.execute(
                "ALTER TABLE website_listings ADD COLUMN bid_count INTEGER CHECK (bid_count IS NULL OR bid_count >= 0)"
            )
            conn.execute(
                "CREATE TABLE website_sellers (seller_id TEXT PRIMARY KEY NOT NULL, "
                "name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 100), "
                "review_count INTEGER NOT NULL CHECK (review_count >= 0), read_at TEXT NOT NULL)"
            )
            conn.execute("UPDATE website_listings SET bid_count = 7 WHERE auction_id = 'a1'")
            conn.execute(
                "INSERT INTO website_sellers VALUES (?,'example_user_01',12,'2026-11-28T12:00:00+00:00')", (SELLER_ID,)
            )
            conn.execute("PRAGMA user_version = 9")
    finally:
        conn.close()
    return path


def test_rc34e_c24_the_code_and_the_schema_file_are_at_version_13():
    assert db.SCHEMA_VERSION == 13
    assert sorted(db.MIGRATIONS) == list(range(1, 14))
    first_line = (ROOT / "src" / "schema.sql").read_text(encoding="utf-8").splitlines()[0]
    assert first_line == "-- Schema version 13 (PRAGMA user_version = 13)."


def test_rc34e_c24_a_version_9_database_reaches_13_with_every_value_unchanged(db_path, capsys):
    build_v9_database(db_path)
    before = dump_tables(db_path, KEPT)
    assert all(before[table] for table in ("website_listings", "website_sellers", "watch_emailed_listings"))
    shapes = {table: table_shape(db_path, table) for table in SAME_SHAPE}
    values = kept_values(db_path)
    capsys.readouterr()

    db.init_db()

    assert f"Migrated database at {db_path} from schema version 9 to 13." in capsys.readouterr().out
    assert user_version(db_path) == 13
    assert kept_values(db_path) == values
    assert {table: table_shape(db_path, table) for table in SAME_SHAPE} == shapes
    assert table_names(db_path) == set(ALL)
    assert rows(db_path, "SELECT COUNT(*) FROM website_sizes") == [(0,)]
    assert rows(db_path, "PRAGMA integrity_check") == [("ok",)]
    assert rows(db_path, "PRAGMA foreign_key_check") == []


def test_rc34e_c24_a_migrated_database_has_the_shape_of_a_fresh_one(db_path, tmp_path, monkeypatch):
    build_v9_database(db_path)
    db.init_db()
    fresh = tmp_path / "fresh_reference.db"
    monkeypatch.setenv("RAINCHECK_DB_PATH", str(fresh))
    db.init_db()
    assert user_version(fresh) == user_version(db_path) == 13
    assert table_names(fresh) == table_names(db_path) == set(ALL)
    for table in ALL:
        assert table_shape(db_path, table) == table_shape(fresh, table), table


@pytest.mark.parametrize("build", [None, build_v9_database], ids=["fresh", "migrated"])
def test_rc34e_c24_the_new_table_has_the_specs_columns_and_checks(build, db_path):
    if build:
        build(db_path)
    db.init_db()
    # (name, type, not null, default, position in the primary key)
    assert [row[1:] for row in rows(db_path, "PRAGMA table_info(website_sizes)")] == [
        ("auction_id", "TEXT", 1, None, 1), ("size", "TEXT", 0, None, 0), ("read_at", "TEXT", 1, None, 0),
    ]
    insert = "INSERT INTO website_sizes VALUES (?,?,?)"
    conn = sqlite3.connect(db_path)
    try:
        for number, size in enumerate((None, "M", "x" * 30)):
            conn.execute(insert, (f"a{number}", size, "r"))
        for bad in (("x", "", "r"), ("x", "y" * 31, "r"), (None, "M", "r"), ("x", "M", None), ("a1", "L", "r")):
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(insert, bad)
    finally:
        conn.close()


@pytest.mark.parametrize("build", [None, build_v9_database], ids=["fresh", "migrated"])
def test_rc34e_c24_a_second_run_changes_nothing(build, db_path, capsys):
    if build:
        build(db_path)
    db.init_db()
    before = dump_tables(db_path, ALL)
    schema = rows(db_path, "SELECT name, sql FROM sqlite_master ORDER BY name")
    capsys.readouterr()

    db.init_db()

    assert "Migrated database" not in capsys.readouterr().out
    assert user_version(db_path) == 13
    assert dump_tables(db_path, ALL) == before
    assert rows(db_path, "SELECT name, sql FROM sqlite_master ORDER BY name") == schema


def test_rc34e_c24_a_failing_migration_10_leaves_version_9_untouched(db_path, monkeypatch):
    build_v9_database(db_path)
    before = dump_tables(db_path, KEPT)
    assert 10 in db.MIGRATIONS
    monkeypatch.setitem(db.MIGRATIONS, 10, db.MIGRATIONS[10] + ("INSERT INTO no_such_table VALUES (1)",))

    with pytest.raises(sqlite3.OperationalError):
        db.init_db()

    assert user_version(db_path) == 9
    assert table_names(db_path) == set(KEPT)
    assert dump_tables(db_path, KEPT) == before


def test_rc34e_c24_the_new_code_refuses_a_version_9_database(db_path):
    build_v9_database(db_path)
    with pytest.raises(db.SchemaVersionError, match="expects version 13"):
        db.get_connection().close()
    assert user_version(db_path) == 9


# ---------------------------------------------------------------- the documented upgrade


def test_rc34e_c24_rehearsal_of_l2_and_l3_on_a_version_9_database(tmp_path):
    original = build_v9_database(tmp_path / "original_v9.db")
    original_bytes = original.read_bytes()
    working = tmp_path / "working_copy.db"
    shutil.copyfile(original, working)

    result = _run_db_script(working)

    assert result.returncode == 0, result.stderr
    assert "from schema version 9 to 13." in result.stdout
    assert kept_values(working) == kept_values(original)
    assert rows(working, "SELECT COUNT(*) FROM website_sizes") == [(0,)]
    assert original.read_bytes() == original_bytes


def test_rc34e_c24_the_upgrade_section_names_the_step_from_9_to_10():
    section = _upgrade_section()
    assert "from schema version 12 to 13." in section
    assert "website_sizes" in section


def upload_section():
    text = (ROOT / "docs" / "aws-operations.md").read_text(encoding="utf-8")
    return text.split("### Production preflight and initial upload", 1)[1].split("\n### ", 1)[0]


def test_rc34e_c24_the_upload_steps_empty_website_sizes_in_the_copy(db_path):
    (statement,) = re.findall(r"""sqlite3 "\$UPLOAD_PATH" '([^']*VACUUM;[^']*)'""", upload_section())
    db.init_db()
    conn = sqlite3.connect(db_path)
    try:
        with conn:
            conn.execute("INSERT INTO website_sizes VALUES ('madeUpAuction9','M','r')")
        conn.executescript(statement)
    finally:
        conn.close()
    assert rows(db_path, "SELECT COUNT(*) FROM website_sizes") == [(0,)]
    assert b"madeUpAuction9" not in db_path.read_bytes()


def test_rc34e_c24_the_database_guide_describes_the_new_table():
    text = (ROOT / "docs" / "database.md").read_text(encoding="utf-8")
    assert "website_sizes" in text
