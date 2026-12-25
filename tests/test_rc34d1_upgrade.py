"""RC-34d1 criteria 1, 2, 4, and 39: schema version 9, the stored bid counts, and where seller data is.

The version 8 database comes from the frozen copy tests/fixtures/db/schema_v8.sql, never from src/schema.sql.
"""
import hashlib
import re
import sqlite3
from pathlib import Path

import pytest

import db
from conftest import assert_db_is_temp
from dbhelpers import rows, user_version
from rc24b_db import ACCOUNT_TABLES, CODE_TABLES, OLD_TABLES, WATCH_TABLES, dump_tables, table_names, table_shape
from rc34_helpers import (  # noqa: F401
    DAY1, DAY2, KAPITAL, RICK, SELLER_ID, UNDERCOVER, break_table, default_pages, item, listing_rows, page_of, query,
    repair, site,
)
from rc34c_helpers import UPDATE, first_check, four  # noqa: F401
from test_rc34_schema import build_v7_database

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_V8_PATH = ROOT / "tests" / "fixtures" / "db" / "schema_v8.sql"
SCHEMA_V8_SHA256 = "0ca70fe250cbf3a73b4c6ece8353924f3028e4f1c067203bd38769280cb32445"
OLD_LISTING = (
    "yahoo_brand_id", "auction_id", "url", "title", "price_yen", "image_url", "end_time",
    "seller_id", "seller_rating", "read_at", "missing",
)
KEPT = OLD_TABLES + WATCH_TABLES + ("website_first_added", "website_state")
ALL = KEPT + ("website_listings", "website_sellers", "website_sizes", "website_sold") + ACCOUNT_TABLES + CODE_TABLES


@pytest.fixture
def db_path(tmp_path):
    assert_db_is_temp(tmp_path)
    return tmp_path / "test.db"


def build_v8_database(path):
    """A version 8 database with rows in the old tables, the watch tables, and the website's tables."""
    build_v7_database(path)
    conn = sqlite3.connect(path)
    try:
        # every statement is IF NOT EXISTS, so this adds only what version 7 lacks
        conn.executescript(SCHEMA_V8_PATH.read_text(encoding="utf-8"))
        conn.executemany(
            f"INSERT INTO website_listings ({', '.join(OLD_LISTING)}) VALUES ({', '.join('?' * len(OLD_LISTING))})",
            [
                (RICK, "a1", "https://example.test/a1", "one", 9000, "https://img.example.test/a1.jpg",
                 "2026-12-30T22:00:00+09:00", SELLER_ID, "99.8%", "2026-11-28T12:00:00+00:00", 0),
                (RICK, "a2", "https://example.test/a2", "two", 1, None, None, None, None,
                 "2026-11-28T12:00:00+00:00", 1),
            ],
        )
        conn.execute("INSERT INTO website_first_added VALUES ('a1', '2026-11-28')")
        conn.execute("INSERT INTO website_state VALUES (1,'2026-11-28','2026-11-28','2026-11-28T13:30:00+00:00','some')")
        conn.execute("PRAGMA user_version = 8")
        conn.commit()
    finally:
        conn.close()
    return path


def old_values(path):
    listings = rows(path, f"SELECT {', '.join(OLD_LISTING)} FROM website_listings ORDER BY auction_id")
    return dump_tables(path, KEPT), listings


def bids(path):
    return {key: row["bid_count"] for key, row in listing_rows(path).items()}


# ---------------------------------------------------------------- criterion 1


def test_rc34d_c1_the_frozen_version_8_schema_is_unchanged():
    assert hashlib.sha256(SCHEMA_V8_PATH.read_bytes()).hexdigest() == SCHEMA_V8_SHA256


def test_rc34d_c1_the_code_and_the_schema_file_are_at_version_13():
    assert db.SCHEMA_VERSION == 13
    assert sorted(db.MIGRATIONS) == list(range(1, 14))
    first_line = (ROOT / "src" / "schema.sql").read_text(encoding="utf-8").splitlines()[0]
    assert first_line == "-- Schema version 13 (PRAGMA user_version = 13)."


def test_rc34d_c1_a_version_8_database_reaches_13_with_every_value_unchanged(db_path, capsys):
    build_v8_database(db_path)
    before = old_values(db_path)
    assert len(before[1]) == 2 and before[0]["watch_emailed_listings"]
    capsys.readouterr()

    db.init_db()

    assert f"Migrated database at {db_path} from schema version 8 to 13." in capsys.readouterr().out
    assert user_version(db_path) == 13
    assert old_values(db_path) == before
    assert rows(db_path, "SELECT bid_count FROM website_listings") == [(None,), (None,)]
    assert rows(db_path, "SELECT COUNT(*) FROM website_sellers") == [(0,)]
    assert table_names(db_path) == set(ALL)
    assert rows(db_path, "PRAGMA integrity_check") == [("ok",)]
    assert rows(db_path, "PRAGMA foreign_key_check") == []


def test_rc34d_c1_a_migrated_database_has_the_shape_of_a_fresh_one(db_path, tmp_path, monkeypatch):
    build_v8_database(db_path)
    db.init_db()
    fresh = tmp_path / "fresh_reference.db"
    monkeypatch.setenv("RAINCHECK_DB_PATH", str(fresh))
    db.init_db()
    assert user_version(fresh) == user_version(db_path) == 13
    assert table_names(fresh) == table_names(db_path) == set(ALL)
    for table in ALL:
        assert table_shape(db_path, table) == table_shape(fresh, table), table


@pytest.mark.parametrize("build", [None, build_v8_database], ids=["fresh", "migrated"])
def test_rc34d_c1_the_new_column_and_table_are_the_specs(build, db_path):
    if build:
        build(db_path)
    db.init_db()
    # (name, type, not null, default, position in the primary key)
    # version 11 adds page_tries after it
    assert [row[1:] for row in rows(db_path, "PRAGMA table_info(website_listings)")][-2] == (
        "bid_count", "INTEGER", 0, None, 0,
    )
    assert [row[1:] for row in rows(db_path, "PRAGMA table_info(website_sellers)")] == [
        ("seller_id", "TEXT", 1, None, 1),
        ("name", "TEXT", 1, None, 0),
        ("review_count", "INTEGER", 1, None, 0),
        ("read_at", "TEXT", 1, None, 0),
    ]


def test_rc34d_c1_the_checks_of_the_new_column_and_table(db_path):
    db.init_db()
    insert = (
        "INSERT INTO website_listings (yahoo_brand_id, auction_id, url, title, price_yen, read_at, bid_count) "
        "VALUES ('1',?,'u','t',1,'r',?)"
    )
    seller = "INSERT INTO website_sellers VALUES (?,?,?,'r')"
    conn = sqlite3.connect(db_path)
    try:
        for number, count in enumerate((None, 0, 1204)):
            conn.execute(insert, (f"a{number}", count))
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(insert, ("bad", -1))
        conn.execute(seller, ("made-up-1", "n", 0))
        conn.execute(seller, ("made-up-2", "n" * 100, 5))
        for bad in (("x", "", 1), ("x", "n" * 101, 1), ("x", "n", -1), (None, "n", 1), ("x", None, 1), ("made-up-1", "n", 1)):
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(seller, bad)
    finally:
        conn.close()


@pytest.mark.parametrize("build", [None, build_v8_database], ids=["fresh", "migrated"])
def test_rc34d_c1_a_second_run_changes_nothing(build, db_path, capsys):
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


def test_rc34d_c1_a_failing_migration_9_leaves_version_8_untouched(db_path, monkeypatch):
    build_v8_database(db_path)
    before = old_values(db_path)
    shape = table_shape(db_path, "website_listings")
    assert 9 in db.MIGRATIONS
    monkeypatch.setitem(db.MIGRATIONS, 9, db.MIGRATIONS[9] + ("INSERT INTO no_such_table VALUES (1)",))

    with pytest.raises(sqlite3.OperationalError):
        db.init_db()

    assert user_version(db_path) == 8
    assert old_values(db_path) == before
    assert table_shape(db_path, "website_listings") == shape
    assert "website_sellers" not in table_names(db_path)


def test_rc34d_c1_the_new_code_refuses_a_version_8_database(db_path):
    build_v8_database(db_path)
    with pytest.raises(db.SchemaVersionError, match="expects version 13"):
        db.get_connection().close()
    assert user_version(db_path) == 8


# ---------------------------------------------------------------- criterion 2


def test_rc34d_c2_a_daily_check_stores_the_counts_also_over_older_ones_and_keeps_unfound_ones(site):
    assert site.check(DAY1) == 0
    assert bids(site.db) == {
        (RICK, "r1"): 5, (RICK, "r2"): 4, (KAPITAL, "k1"): 3, (KAPITAL, "k2"): 2,
        (UNDERCOVER, "u1"): 7, (UNDERCOVER, "u2"): 6,
    }
    site.clock.forward(days=1)
    site.yahoo.pages[RICK] = page_of(item("r1", bids=41, price=23000))  # r2 is not found
    site.yahoo.pages[KAPITAL] = page_of(item("k1", bids=1, price=4000), item("k2", bids=1204, price=2500))
    assert site.check(DAY2) == 0
    counts = bids(site.db)
    assert (counts[(RICK, "r1")], counts[(KAPITAL, "k1")], counts[(KAPITAL, "k2")]) == (41, 1, 1204)
    assert counts[(RICK, "r2")] == 4
    assert listing_rows(site.db)[(RICK, "r2")]["missing"] == 1


def test_rc34d_c2_a_retry_stores_the_count_it_read_also_over_an_older_one(site):
    assert site.check(DAY1) == 0
    site.clock.forward(days=1)
    site.yahoo.pages[KAPITAL] = OSError("made-up")
    assert site.check(DAY2) != 0
    assert bids(site.db)[(KAPITAL, "k1")] == 3
    site.clock.forward(hours=1)
    site.yahoo.pages[KAPITAL] = page_of(item("k1", bids=19, price=4000), item("k3", bids=8, price=2000))
    assert site.retry(DAY2) == 0
    counts = bids(site.db)
    assert (counts[(KAPITAL, "k1")], counts[(KAPITAL, "k3")], counts[(KAPITAL, "k2")]) == (19, 8, 2)


def test_rc34d_c2_a_price_update_stores_the_count_it_read_and_keeps_an_unfound_listings(four):
    first_check(four)
    four.yahoo.pages[RICK] = page_of(item("r1", bids=88, price=23000))
    four.yahoo.pages[KAPITAL] = page_of(item("k1", bids=1, price=4000), item("k9", bids=12, price=900))
    assert four.run(UPDATE) == 0
    counts = bids(four.db)
    assert (counts[(RICK, "r1")], counts[(KAPITAL, "k1")], counts[(KAPITAL, "k9")]) == (88, 1, 12)
    assert counts[(RICK, "r2")] == 4


def test_rc34d_c2_a_row_from_before_the_upgrade_gets_its_count_at_the_next_read(site):
    from watch import website

    assert site.check(DAY1) == 0
    conn = sqlite3.connect(site.db)
    with conn:
        conn.execute("UPDATE website_listings SET bid_count = NULL WHERE 1")
    conn.close()
    assert {row["bid_count"] for row in db.get_website_rows()} == {None}
    site.clock.forward(days=1)
    assert site.check(DAY2) == 0
    assert sorted(row["bid_count"] for row in db.get_website_rows()) == [2, 3, 4, 5, 6, 7]
    assert "bid_count" in website.WebsiteRow.__dataclass_fields__


# ---------------------------------------------------------------- criterion 4


def upload_section():
    text = (ROOT / "docs" / "aws-operations.md").read_text(encoding="utf-8")
    return text.split("### Production preflight and initial upload", 1)[1].split("\n### ", 1)[0]


def test_rc34d_c4_the_upload_steps_empty_website_sellers_in_the_copy_before_vacuum():
    section = upload_section()
    emptying = section.find("DELETE FROM website_sellers WHERE")
    assert emptying != -1, "the upload steps do not empty website_sellers"
    assert emptying < section.find("VACUUM;") < section.find("s3api put-object")


def test_rc34d_c4_the_upload_steps_own_statement_leaves_no_seller_data_in_the_copy(db_path):
    """Runs the statement of the documented sqlite3 line on a copy that holds a made-up seller."""
    (statement,) = re.findall(r"""sqlite3 "\$UPLOAD_PATH" '([^']*VACUUM;[^']*)'""", upload_section())
    name = "MadeUpSellerName4Zr"
    db.init_db()
    conn = sqlite3.connect(db_path)
    try:
        with conn:
            conn.execute("INSERT INTO website_sellers VALUES (?,?,1250,'r')", (SELLER_ID, name))
            conn.execute(
                "INSERT INTO website_listings (yahoo_brand_id, auction_id, url, title, price_yen, seller_id, read_at) "
                "VALUES ('1','a1','u','t',1,?,'r')", (SELLER_ID,),
            )
        conn.executescript(statement)
    finally:
        conn.close()
    left = db_path.read_bytes()
    assert SELLER_ID.encode() not in left and name.encode() not in left
    assert rows(db_path, "SELECT COUNT(*) FROM website_sellers") == [(0,)]


# ---------------------------------------------------------------- criterion 39, the part of piece 1


def test_rc34d_c39_after_runs_with_failures_no_seller_data_is_outside_website_listings(site, capsys, caplog):
    assert site.check(DAY1) == 0
    site.clock.forward(days=1)
    break_table(site.db, "website_listings", message=SELLER_ID)
    site.check(DAY2)
    repair(site.db)
    site.clock.forward(hours=1)
    site.yahoo.pages[KAPITAL] = OSError(SELLER_ID)
    site.check(DAY2)

    assert query(site.db, "SELECT * FROM website_sellers") == []
    names = [row["name"] for row in query(site.db, "SELECT name FROM sqlite_master WHERE type = 'table'")]
    holding = [name for name in names if SELLER_ID in repr(query(site.db, f"SELECT * FROM {name}"))]
    assert holding == ["website_listings"]
    printed = capsys.readouterr()
    emails = "".join(sent.subject + sent.html + sent.text for sent in site.sender.calls)
    assert SELLER_ID not in printed.out + printed.err + caplog.text + emails
