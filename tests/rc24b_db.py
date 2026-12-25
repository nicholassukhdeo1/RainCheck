"""Database helpers for the RC-24b2 tests.

`build_v5_database(path)` builds a version 5 database from the frozen copy of the version 5
schema (tests/fixtures/db/schema_v5.sql), inserts literal rows into all six version 5 tables,
and stamps it 5.  It uses plain sqlite3 and never db.init_db, so it does not depend on
db.SCHEMA_VERSION, and it closes its connection on every path.
The other helpers read a database with plain sqlite3 too.
"""
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_V5_PATH = ROOT / "tests" / "fixtures" / "db" / "schema_v5.sql"

OLD_TABLES = ("brands", "items", "item_keywords", "listings", "listing_matches", "ebay_listing_prices")
WATCH_TABLES = ("watch_runs", "watch_run_listings", "watch_gate_results", "watch_emailed_listings")
# versions 8, 9, and 10 (RC-34)
WEBSITE_TABLES = ("website_listings", "website_first_added", "website_state", "website_sellers", "website_sizes", "website_sold")
# version 12 (RC-37a)
ACCOUNT_TABLES = ("website_users", "website_sessions", "website_clicks")
WEBSITE_TABLES += ACCOUNT_TABLES
# version 13 (RC-38a)
CODE_TABLES = ("website_codes", "website_requests")
WEBSITE_TABLES += CODE_TABLES
ALL_TABLES = OLD_TABLES + WATCH_TABLES + WEBSITE_TABLES

AUCTION = "https://auctions.yahoo.co.jp/jp/auction/"


def build_v5_database(path):
    """A version 5 database with at least one row in each of the six version 5 tables."""
    conn = sqlite3.connect(path)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(SCHEMA_V5_PATH.read_text(encoding="utf-8"))
        conn.executemany(
            "INSERT INTO brands (id, name, yahoo_brand_id) VALUES (?,?,?)",
            [(1, "Rick Owens", "103538"), (2, "Undercover", "100")],
        )
        conn.executemany(
            "INSERT INTO items (id, brand_id, name, market_price_usd, search_query, manual_price_usd, active, config_source) "
            "VALUES (?,?,?,?,?,?,?,?)",
            [
                (1, 1, "ramones", 420.0, "rick+owens+ramones", None, 1, "catalog"),
                (2, 1, "pod shorts", None, None, 300.0, 1, "cli"),
                (3, 2, "scab jacket", None, None, None, 0, "unclaimed"),
            ],
        )
        conn.executemany(
            "INSERT INTO item_keywords (item_id, keyword, kind) VALUES (?,?,?)",
            [(1, "ramones", "include"), (1, "fake", "exclude"), (2, "pod short", "include")],
        )
        conn.executemany(
            "INSERT INTO listings (id, brand_id, url, title, price_yen, image_url, first_seen_at, last_seen_at, "
            "ended_at, final_price_yen, is_fixed_price, buy_now_price_yen, scheduled_end_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [
                (1, 1, f"{AUCTION}t1", "Rick Owens Ramones 27", 52000, "https://img.example.test/t1.jpg",
                 "2026-10-01T00:00:00+00:00", "2026-10-02T00:00:00+00:00", None, None, 1, None, None),
                (2, 1, f"{AUCTION}t2", "Rick Owens pod shorts", 18000, None,
                 "2026-10-03T00:00:00+00:00", "2026-10-03T00:00:00+00:00", "2026-10-04T00:00:00+00:00", 21000,
                 0, 30000, "2026-10-04T00:00:00+00:00"),
            ],
        )
        conn.executemany(
            "INSERT INTO listing_matches (listing_id, item_id, matched_at, deal_kind, deal_price_yen, "
            "deal_market_price_usd, deal_yen_to_usd, deal_rate_is_fallback, deal_discount_pct) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            [
                (1, 1, "2026-10-01T00:00:00+00:00", "fixed_price", 52000, 420.0, 0.0065, 0, 20.5),
                (2, 2, "2026-10-03T00:00:00+00:00", None, None, None, None, None, None),
            ],
        )
        conn.executemany(
            "INSERT INTO ebay_listing_prices (item_id, ebay_listing_id, first_price_usd, first_seen_at) "
            "VALUES (?,?,?,?)",
            [(1, "e1", 410.0, "2026-10-01T00:00:00+00:00"), (1, "e2", 430.0, "2026-10-01T00:00:00+00:00")],
        )
        conn.execute("PRAGMA user_version = 5")
        conn.commit()
    finally:
        conn.close()
    return path


def table_names(path):
    conn = sqlite3.connect(path)
    try:
        names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
    finally:
        conn.close()
    return {n for n in names if not n.startswith("sqlite_")}


def dump_tables(path, tables):
    """Every row of each named table, as sorted lists (ordering by all columns, so no primary key is assumed)."""
    conn = sqlite3.connect(path)
    try:
        return {t: sorted(conn.execute(f"SELECT * FROM {t}").fetchall(), key=repr) for t in tables}
    finally:
        conn.close()


def table_shape(path, table):
    """table_info, index list names and foreign keys of one table, for shape comparisons."""
    conn = sqlite3.connect(path)
    try:
        return {
            "table_info": conn.execute(f"PRAGMA table_info({table})").fetchall(),
            "indexes": sorted(r[1] for r in conn.execute(f"PRAGMA index_list({table})")),
            "foreign_keys": sorted(conn.execute(f"PRAGMA foreign_key_list({table})").fetchall()),
        }
    finally:
        conn.close()
