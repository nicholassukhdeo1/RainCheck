"""RC-35a criteria 1 and 2: schema version 13, and the copy that goes to AWS.

The version 10 database is the frozen version 9 one with version 10's table written out here,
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
from test_rc24b_upgrade import _run_db_script, _upgrade_section
from test_rc34e2_upgrade import build_v9_database

ROOT = Path(__file__).resolve().parent.parent
# website_listings gains a column, so it is compared by its old columns
UNCHANGED = OLD_TABLES + WATCH_TABLES + ("website_first_added", "website_state", "website_sellers", "website_sizes")
ALL = UNCHANGED + ("website_listings", "website_sold") + ACCOUNT_TABLES + CODE_TABLES
V10_LISTING = (
    "yahoo_brand_id", "auction_id", "url", "title", "price_yen", "image_url", "end_time", "seller_id",
    "seller_rating", "read_at", "missing", "bid_count",
)


@pytest.fixture
def db_path(tmp_path):
    assert_db_is_temp(tmp_path)
    return tmp_path / "test.db"


def build_v10_database(path):
    build_v9_database(path)
    conn = sqlite3.connect(path)
    try:
        with conn:
            conn.execute(
                "CREATE TABLE website_sizes (auction_id TEXT PRIMARY KEY NOT NULL, "
                "size TEXT CHECK (size IS NULL OR length(size) BETWEEN 1 AND 30), read_at TEXT NOT NULL)"
            )
            conn.execute("INSERT INTO website_sizes VALUES ('a1','M','2026-11-28T12:00:00+00:00')")
            conn.execute("PRAGMA user_version = 10")
    finally:
        conn.close()
    return path


def old_values(path):
    listings = rows(path, f"SELECT {', '.join(V10_LISTING)} FROM website_listings ORDER BY auction_id")
    return dump_tables(path, UNCHANGED), listings


def test_rc35a_c01_the_code_and_the_schema_file_are_at_version_13():
    assert db.SCHEMA_VERSION == 13
    assert sorted(db.MIGRATIONS) == list(range(1, 14))
    first_line = (ROOT / "src" / "schema.sql").read_text(encoding="utf-8").splitlines()[0]
    assert first_line == "-- Schema version 13 (PRAGMA user_version = 13)."


@pytest.mark.parametrize("build, version", [(build_v9_database, 9), (build_v10_database, 10)], ids=["v9", "v10"])
def test_rc35a_c01_an_older_database_reaches_13_with_every_value_unchanged(build, version, db_path, capsys):
    build(db_path)
    unchanged = tuple(table for table in UNCHANGED if table in table_names(db_path))
    before = dump_tables(db_path, unchanged)
    listings = rows(db_path, f"SELECT {', '.join(V10_LISTING)} FROM website_listings ORDER BY auction_id")
    assert listings and before["website_sellers"], "the old database holds nothing to keep"
    shapes = {table: table_shape(db_path, table) for table in unchanged}
    capsys.readouterr()

    db.init_db()

    assert f"Migrated database at {db_path} from schema version {version} to 13." in capsys.readouterr().out
    assert user_version(db_path) == 13
    assert dump_tables(db_path, unchanged) == before
    assert rows(db_path, f"SELECT {', '.join(V10_LISTING)} FROM website_listings ORDER BY auction_id") == listings
    assert {table: table_shape(db_path, table) for table in unchanged} == shapes
    assert rows(db_path, "SELECT page_tries FROM website_listings") == [(0,)] * len(listings)
    assert rows(db_path, "SELECT COUNT(*) FROM website_sold") == [(0,)]
    assert table_names(db_path) == set(ALL)
    assert rows(db_path, "PRAGMA integrity_check") == [("ok",)]
    assert rows(db_path, "PRAGMA foreign_key_check") == []


def test_rc35a_c01_a_migrated_database_has_the_shape_of_a_fresh_one(db_path, tmp_path, monkeypatch):
    build_v10_database(db_path)
    db.init_db()
    fresh = tmp_path / "fresh_reference.db"
    monkeypatch.setenv("RAINCHECK_DB_PATH", str(fresh))
    db.init_db()
    assert user_version(fresh) == user_version(db_path) == 13
    assert table_names(fresh) == table_names(db_path) == set(ALL)
    for table in ALL:
        assert table_shape(db_path, table) == table_shape(fresh, table), table


@pytest.mark.parametrize("build", [None, build_v10_database], ids=["fresh", "migrated"])
def test_rc35a_c01_the_new_column_and_table_are_the_specs(build, db_path):
    if build:
        build(db_path)
    db.init_db()
    # (name, type, not null, default, position in the primary key)
    assert [row[1:] for row in rows(db_path, "PRAGMA table_info(website_listings)")][-1] == (
        "page_tries", "INTEGER", 1, "0", 0,
    )
    assert [row[1:] for row in rows(db_path, "PRAGMA table_info(website_sold)")] == [
        ("auction_id", "TEXT", 1, None, 1),
        ("yahoo_brand_id", "TEXT", 1, None, 0),
        ("brand_name", "TEXT", 1, None, 0),
        ("title", "TEXT", 1, None, 0),
        ("image_url", "TEXT", 0, None, 0),
        ("price_yen", "INTEGER", 1, None, 0),
        ("bid_count", "INTEGER", 1, None, 0),
        ("sold_at", "TEXT", 1, None, 0),
        ("planned_end_at", "TEXT", 0, None, 0),
        ("page_size", "TEXT", 0, None, 0),
        ("read_at", "TEXT", 1, None, 0),
    ]
    assert rows(db_path, "PRAGMA foreign_key_list(website_sold)") == []
    insert = "INSERT INTO website_sold VALUES (?,'1','b','t',NULL,?,?,'s',NULL,?,'r')"
    conn = sqlite3.connect(db_path)
    try:
        for number, size in enumerate((None, "M", "x" * 30)):
            conn.execute(insert, (f"a{number}", 1, 1, size))
        for bad in (
            ("x", 0, 1, None), ("x", 1, 0, None), ("x", 1, 1, ""), ("x", 1, 1, "y" * 31), (None, 1, 1, None),
            ("x", None, 1, None), ("x", 1, None, None), ("a1", 1, 1, None),
        ):
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(insert, bad)
        listing = (
            "INSERT INTO website_listings (yahoo_brand_id, auction_id, url, title, price_yen, read_at, page_tries) "
            "VALUES ('1',?,'u','t',1,'r',?)"
        )
        conn.execute(listing, ("made-up-new", 0))
        for bad_tries in (-1, None):
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(listing, ("made-up-bad", bad_tries))
    finally:
        conn.close()


@pytest.mark.parametrize("build", [None, build_v10_database], ids=["fresh", "migrated"])
def test_rc35a_c01_a_second_run_changes_nothing(build, db_path, capsys):
    if build:
        build(db_path)
    db.init_db()
    assert user_version(db_path) == 13
    before = dump_tables(db_path, ALL)
    schema = rows(db_path, "SELECT name, sql FROM sqlite_master ORDER BY name")
    capsys.readouterr()

    db.init_db()

    assert "Migrated database" not in capsys.readouterr().out
    assert user_version(db_path) == 13
    assert dump_tables(db_path, ALL) == before
    assert rows(db_path, "SELECT name, sql FROM sqlite_master ORDER BY name") == schema


def test_rc35a_c01_a_failing_migration_11_leaves_version_10_untouched(db_path, monkeypatch):
    build_v10_database(db_path)
    before = old_values(db_path)
    shape = table_shape(db_path, "website_listings")
    assert 11 in db.MIGRATIONS
    monkeypatch.setitem(db.MIGRATIONS, 11, db.MIGRATIONS[11] + ("INSERT INTO no_such_table VALUES (1)",))

    with pytest.raises(sqlite3.OperationalError):
        db.init_db()

    assert user_version(db_path) == 10
    assert "website_sold" not in table_names(db_path)
    assert table_shape(db_path, "website_listings") == shape
    assert old_values(db_path) == before


def test_rc35a_c01_the_new_code_refuses_a_version_10_database(db_path):
    build_v10_database(db_path)
    with pytest.raises(db.SchemaVersionError, match="expects version 13"):
        db.get_connection().close()
    assert user_version(db_path) == 10


# ---------------------------------------------------------------- the documented upgrade


def test_rc35a_c01_rehearsal_of_the_macs_upgrade_from_version_10(tmp_path):
    original = build_v10_database(tmp_path / "original_v10.db")
    original_bytes = original.read_bytes()
    working = tmp_path / "working_copy.db"
    shutil.copyfile(original, working)

    result = _run_db_script(working)

    assert result.returncode == 0, result.stderr
    assert "from schema version 10 to 13." in result.stdout
    assert old_values(working) == old_values(original)
    assert rows(working, "SELECT COUNT(*) FROM website_sold") == [(0,)]
    assert original.read_bytes() == original_bytes


def test_rc35a_c01_the_upgrade_section_names_the_step_to_11_and_what_to_check():
    section = _upgrade_section()  # the README's section for the current version
    for needle in ("from schema version 12 to 13.", "website_sold", "page_tries"):
        assert needle in section, needle


def test_rc35a_c01_the_database_guide_describes_the_new_table_and_column():
    text = (ROOT / "docs" / "database.md").read_text(encoding="utf-8")
    for needle in ("website_sold", "page_tries"):
        assert needle in text, needle


# ---------------------------------------------------------------- criterion 2


def test_rc35a_c02_the_aws_upload_steps_empty_website_sold_in_the_copy_before_vacuum(db_path):
    text = (ROOT / "docs" / "aws-operations.md").read_text(encoding="utf-8")
    section = text.split("### Production preflight and initial upload", 1)[1].split("\n### ", 1)[0]
    (statement,) = re.findall(r"""sqlite3 "\$UPLOAD_PATH" '([^']*VACUUM;[^']*)'""", section)
    assert statement.index("website_sold") < statement.index("VACUUM")
    db.init_db()
    conn = sqlite3.connect(db_path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO website_sold VALUES "
                "('madeUpSoldAuction9','1','b','made-up sold title',NULL,5,1,'s',NULL,NULL,'r')"
            )
        conn.executescript(statement)
    finally:
        conn.close()
    assert rows(db_path, "SELECT COUNT(*) FROM website_sold") == [(0,)]
    assert b"madeUpSoldAuction9" not in db_path.read_bytes()
