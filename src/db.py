from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
import statistics
from typing import Iterable

import argparse
import math
import re
import sqlite3
import hmac
import json
import os
import sys

from dotenv import load_dotenv

SRC_DIR = Path(__file__).resolve().parent
DEFAULT_DB_PATH = SRC_DIR / "raincheck.db"
SCHEMA_PATH = SRC_DIR / "schema.sql"
CATALOG_PATH = SRC_DIR / "catalog.json"

# the schema version this code expects. it lives inside the database file
# itself (PRAGMA user_version), so every database knows which shape it has.
# schema.sql always describes this version.
SCHEMA_VERSION = 13

# how to upgrade an existing database, one step at a time.
# the key is the version you END UP at, the value is the statements to get there.
# each one is a tuple (not a list) so a test can extend it with `+ (...)`.
# never edit a migration after it has shipped, add a new number instead.
MIGRATIONS = {
    1: (
        # the catalog's price, kept apart from the eBay price so seeding can't overwrite eBay
        "ALTER TABLE items ADD COLUMN manual_price_usd REAL CHECK (manual_price_usd IS NULL OR manual_price_usd > 0)",
        # 1 = tracked, 0 = removed from catalog.json (every existing row stays tracked)
        "ALTER TABLE items ADD COLUMN active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1))",
        # existing keywords were all includes, so the default 'include' is correct for them
        "ALTER TABLE item_keywords ADD COLUMN kind TEXT NOT NULL DEFAULT 'include' CHECK (kind IN ('include', 'exclude'))",
        # it said 'manual' on every row, so it never carried any information
        "ALTER TABLE items DROP COLUMN market_price_source",
    ),
    2: (
        "CREATE TABLE ebay_listing_prices ("
        "item_id INTEGER NOT NULL REFERENCES items(id), "
        "ebay_listing_id TEXT NOT NULL CHECK (length(ebay_listing_id) > 0), "
        "first_price_usd REAL NOT NULL CHECK (first_price_usd > 0), "
        "first_seen_at TEXT NOT NULL, "
        "PRIMARY KEY (item_id, ebay_listing_id))",
        "CREATE INDEX idx_ebay_listing_prices_item_seen "
        "ON ebay_listing_prices (item_id, first_seen_at)",
    ),
    3: (
        "ALTER TABLE listings ADD COLUMN is_fixed_price INTEGER "
        "CHECK (is_fixed_price IN (0, 1))",
        "ALTER TABLE listings ADD COLUMN buy_now_price_yen INTEGER "
        "CHECK (buy_now_price_yen IS NULL OR buy_now_price_yen > 0)",
        "ALTER TABLE listings ADD COLUMN scheduled_end_at TEXT",
    ),
    4: (
        # Older databases did not record provenance, so keep every row protected.
        "ALTER TABLE items ADD COLUMN config_source TEXT NOT NULL DEFAULT 'unclaimed' "
        "CHECK (config_source IN ('unclaimed', 'catalog', 'cli'))",
    ),
    5: (
        # deal-time pricing of one recorded listing-item pair, so reports can show real discounts.
        # every existing row gets NULL in all six, and the last column's CHECK keeps them
        # all-or-nothing. it goes last because every column it mentions must already exist.
        "ALTER TABLE listing_matches ADD COLUMN deal_kind TEXT "
        "CHECK (deal_kind IS NULL OR deal_kind IN ('fixed_price', 'auction_buy_now', 'auction_watch'))",
        "ALTER TABLE listing_matches ADD COLUMN deal_price_yen INTEGER "
        "CHECK (deal_price_yen IS NULL OR deal_price_yen > 0)",
        "ALTER TABLE listing_matches ADD COLUMN deal_market_price_usd REAL "
        "CHECK (deal_market_price_usd IS NULL OR deal_market_price_usd > 0)",
        "ALTER TABLE listing_matches ADD COLUMN deal_yen_to_usd REAL "
        "CHECK (deal_yen_to_usd IS NULL OR deal_yen_to_usd > 0)",
        "ALTER TABLE listing_matches ADD COLUMN deal_rate_is_fallback INTEGER "
        "CHECK (deal_rate_is_fallback IS NULL OR deal_rate_is_fallback IN (0, 1))",
        "ALTER TABLE listing_matches ADD COLUMN deal_discount_pct REAL "
        "CHECK (deal_discount_pct IS NULL OR (deal_discount_pct > 0 AND deal_discount_pct < 100)) "
        "CHECK ((deal_kind IS NULL AND deal_price_yen IS NULL AND deal_market_price_usd IS NULL "
        "AND deal_yen_to_usd IS NULL AND deal_rate_is_fallback IS NULL AND deal_discount_pct IS NULL) "
        "OR (deal_kind IS NOT NULL AND deal_price_yen IS NOT NULL AND deal_market_price_usd IS NOT NULL "
        "AND deal_yen_to_usd IS NOT NULL AND deal_rate_is_fallback IS NOT NULL "
        "AND deal_discount_pct IS NOT NULL))",
        # no index yet: RC-22 decides it later from EXPLAIN QUERY PLAN evidence
    ),
    6: (
        # the watch path's storage (RC-24b2). only creates tables, so no existing row or column changes.
        # no IF NOT EXISTS, like migration 2: a leftover table makes the step fail instead of being reused.
        # the order matters: each table can only reference one that already exists.
        "CREATE TABLE watch_runs ("
        "id INTEGER PRIMARY KEY, "
        "yahoo_brand_id TEXT NOT NULL CHECK (length(yahoo_brand_id) > 0 AND yahoo_brand_id NOT GLOB '*[^0-9]*'), "
        "config_sha256 TEXT NOT NULL CHECK (length(config_sha256) = 64 AND config_sha256 NOT GLOB '*[^0-9a-f]*'), "
        "started_at TEXT NOT NULL, "
        "finished_at TEXT NOT NULL CHECK (finished_at >= started_at), "
        "pages_fetched INTEGER NOT NULL CHECK (pages_fetched >= 1), "
        "record_count INTEGER NOT NULL CHECK (record_count >= 0), "
        "parsed_count INTEGER NOT NULL CHECK (parsed_count >= 0), "
        "invalid_count INTEGER NOT NULL CHECK (invalid_count >= 0), "
        "duplicate_count INTEGER NOT NULL CHECK (duplicate_count >= 0), "
        "zero_bid_count INTEGER NOT NULL CHECK (zero_bid_count >= 0), "
        "with_bids_count INTEGER NOT NULL CHECK (with_bids_count >= 0), "
        "survivor_count INTEGER NOT NULL CHECK (survivor_count >= 0), "
        "page_cap_reached INTEGER NOT NULL CHECK (page_cap_reached IN (0, 1)), "
        "CHECK (record_count = parsed_count + invalid_count + duplicate_count), "
        "CHECK (parsed_count = zero_bid_count + with_bids_count), "
        "CHECK (survivor_count <= with_bids_count))",
        "CREATE TABLE watch_run_listings ("
        "run_id INTEGER NOT NULL REFERENCES watch_runs(id) ON DELETE CASCADE, "
        "auction_id TEXT NOT NULL CHECK (length(auction_id) > 0 AND auction_id NOT GLOB '*[^A-Za-z0-9]*'), "
        "title TEXT NOT NULL CHECK (length(trim(title)) > 0), "
        "bid_count INTEGER NOT NULL CHECK (bid_count >= 1), "
        "price_yen INTEGER NOT NULL CHECK (price_yen >= 1), "
        "leaf_category_id INTEGER CHECK (leaf_category_id IS NULL OR typeof(leaf_category_id) = 'integer'), "
        "image_url TEXT CHECK (image_url IS NULL OR length(trim(image_url)) > 0), "
        "PRIMARY KEY (run_id, auction_id))",
        "CREATE TABLE watch_gate_results ("
        "run_id INTEGER NOT NULL, "
        "auction_id TEXT NOT NULL, "
        "gate TEXT NOT NULL CHECK (length(gate) BETWEEN 1 AND 40 AND gate GLOB '[a-z]*' AND gate NOT GLOB '*[^a-z0-9_]*'), "
        "passed INTEGER NOT NULL CHECK (passed IN (0, 1)), "
        "error INTEGER NOT NULL CHECK (error IN (0, 1)), "
        "reason TEXT NOT NULL CHECK (length(trim(reason)) > 0 AND length(reason) <= 80), "
        "PRIMARY KEY (run_id, auction_id, gate), "
        "FOREIGN KEY (run_id, auction_id) REFERENCES watch_run_listings(run_id, auction_id) ON DELETE CASCADE, "
        "CHECK (error = 0 OR passed = 0), "
        "CHECK ((error = 1) = (reason GLOB 'error: *')))",
    ),
    7: (
        # which listings the bids email already sent (RC-24c1). only creates a table, so no existing row changes.
        # no IF NOT EXISTS, like migrations 2 and 6: a leftover table makes the step fail instead of being reused.
        "CREATE TABLE watch_emailed_listings ("
        "yahoo_brand_id TEXT NOT NULL CHECK (length(yahoo_brand_id) > 0 AND yahoo_brand_id NOT GLOB '*[^0-9]*'), "
        "auction_id TEXT NOT NULL, "
        "run_id INTEGER NOT NULL, "
        "emailed_at TEXT NOT NULL, "
        "PRIMARY KEY (yahoo_brand_id, auction_id), "
        "FOREIGN KEY (run_id, auction_id) REFERENCES watch_run_listings(run_id, auction_id))",
    ),
    8: (
        # what the website shows (RC-34a). only creates tables, so no existing row changes.
        "CREATE TABLE website_listings ("
        "yahoo_brand_id TEXT NOT NULL, "
        "auction_id TEXT NOT NULL, "
        "url TEXT NOT NULL, "
        "title TEXT NOT NULL, "
        "price_yen INTEGER NOT NULL CHECK (price_yen >= 1), "
        "image_url TEXT, "
        "end_time TEXT, "
        "seller_id TEXT, "
        "seller_rating TEXT, "
        "read_at TEXT NOT NULL, "
        "missing INTEGER NOT NULL DEFAULT 0 CHECK (missing IN (0, 1)), "
        "PRIMARY KEY (yahoo_brand_id, auction_id))",
        "CREATE TABLE website_first_added ("
        "auction_id TEXT PRIMARY KEY NOT NULL, "
        "check_day TEXT NOT NULL)",
        "CREATE TABLE website_state ("
        "id INTEGER PRIMARY KEY CHECK (id = 1), "
        "first_check_day TEXT NOT NULL, "
        "check_day TEXT NOT NULL, "
        "next_update_at TEXT NOT NULL, "
        "problem TEXT CHECK (problem IS NULL OR problem IN ('all', 'some', 'connection')))",
    ),
    9: (
        # bid counts for the website, and the table for seller names (RC-34d). every existing row gets NULL.
        "ALTER TABLE website_listings ADD COLUMN bid_count INTEGER CHECK (bid_count IS NULL OR bid_count >= 0)",
        "CREATE TABLE website_sellers ("
        "seller_id TEXT PRIMARY KEY NOT NULL, "
        "name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 100), "
        "review_count INTEGER NOT NULL CHECK (review_count >= 0), "
        "read_at TEXT NOT NULL)",
    ),
    10: (
        # sizes from auction pages (RC-34e). only creates a table, so no existing row changes.
        "CREATE TABLE website_sizes ("
        "auction_id TEXT PRIMARY KEY NOT NULL, "
        "size TEXT CHECK (size IS NULL OR length(size) BETWEEN 1 AND 30), "
        "read_at TEXT NOT NULL)",
    ),
    11: (
        # sold listings (RC-35). a column with a default and a new table, so no existing value changes.
        "ALTER TABLE website_listings ADD COLUMN page_tries INTEGER NOT NULL DEFAULT 0 CHECK (page_tries >= 0)",
        "CREATE TABLE website_sold ("
        "auction_id TEXT PRIMARY KEY NOT NULL, "
        "yahoo_brand_id TEXT NOT NULL, "
        "brand_name TEXT NOT NULL, "
        "title TEXT NOT NULL, "
        "image_url TEXT, "
        "price_yen INTEGER NOT NULL CHECK (price_yen >= 1), "
        "bid_count INTEGER NOT NULL CHECK (bid_count >= 1), "
        "sold_at TEXT NOT NULL, "
        "planned_end_at TEXT, "
        "page_size TEXT CHECK (page_size IS NULL OR length(page_size) BETWEEN 1 AND 30), "
        "read_at TEXT NOT NULL)",
    ),
    12: (
        # the website's accounts (RC-37a). only creates tables, so no existing value changes.
        "CREATE TABLE website_users ("
        "id INTEGER PRIMARY KEY, "
        "email TEXT NOT NULL UNIQUE CHECK (length(email) BETWEEN 3 AND 254 AND email = lower(email)), "
        "password_hash TEXT NOT NULL, "
        "is_admin INTEGER NOT NULL DEFAULT 0 CHECK (is_admin IN (0, 1)), "
        "link_key BLOB NOT NULL CHECK (typeof(link_key) = 'blob' AND length(link_key) = 32), "
        "created_at TEXT NOT NULL)",
        "CREATE TABLE website_sessions ("
        "token_hash TEXT PRIMARY KEY NOT NULL CHECK (length(token_hash) = 64), "
        "user_id INTEGER NOT NULL REFERENCES website_users(id) ON DELETE CASCADE, "
        "expires_at TEXT NOT NULL)",
        "CREATE TABLE website_clicks ("
        "user_id INTEGER NOT NULL REFERENCES website_users(id) ON DELETE CASCADE, "
        "auction_id TEXT NOT NULL, "
        "opened_at TEXT NOT NULL, "
        "returns_at TEXT NOT NULL, "
        "PRIMARY KEY (user_id, auction_id))",
    ),
    13: (
        # codes by email and requests for an account (RC-38). only creates tables, so no existing value changes.
        "CREATE TABLE website_codes ("
        "token_hash TEXT PRIMARY KEY NOT NULL CHECK (length(token_hash) = 64), "
        "purpose TEXT NOT NULL CHECK (purpose IN ('create', 'forgot')), "
        "email TEXT NOT NULL CHECK (length(email) BETWEEN 3 AND 254 AND email = lower(email)), "
        "code_hash TEXT CHECK (code_hash IS NULL OR length(code_hash) = 64), "
        "tries INTEGER NOT NULL DEFAULT 0 CHECK (tries >= 0), "
        "asked_at TEXT NOT NULL)",
        "CREATE TABLE website_requests ("
        "request_key TEXT PRIMARY KEY NOT NULL CHECK (length(request_key) = 32), "
        "email TEXT NOT NULL UNIQUE CHECK (length(email) BETWEEN 3 AND 254 AND email = lower(email)), "
        "password_hash TEXT, "
        "asked_at TEXT NOT NULL, "
        "declined_at TEXT, "
        "CHECK ((password_hash IS NULL) = (declined_at IS NOT NULL)))",
    ),
}

# an item needs at least this many stored eBay prices before a market price can be set
MIN_POOL_PRICES = 5

# the Deal.kind values that can be stored on a recorded pair
DEAL_KINDS = ("fixed_price", "auction_buy_now", "auction_watch")

# The existing Rick Owens ID is retained for tests and compatibility callers.
DEFAULT_YAHOO_BRAND_ID = "103538"

# the catalog keys we understand. anything else is probably a typo
# (like "exclude_keyword"), and a typo must not quietly mean "no excludes".
ALLOWED_CATALOG_KEYS = {
    "brand", "item name", "size", "search_query",
    "market_price", "keywords", "exclude_keywords", "yahoo_brand_id",
}


class SchemaVersionError(RuntimeError):
    """The database file is not at the schema version this code expects."""


class CatalogError(ValueError):
    """catalog.json is invalid, or cannot be seeded as written."""


@dataclass(frozen=True)
class CatalogEntry:
    """One validated, normalized catalog.json entry."""
    brand: str
    yahoo_brand_id: str
    name: str
    search_query: str | None
    manual_price_usd: float | None
    keywords: tuple[str, ...]          # normalized, de-duplicated, catalog order
    exclude_keywords: tuple[str, ...]  # normalized, de-duplicated, catalog order


def _usable_price(value):
    """True for a real number greater than 0 (not NULL, 0, negative, NaN, or inf)."""
    if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(value) and value > 0


def _effective_price(market_price_usd, manual_price_usd):
    """
    The price deal math should use.
    The eBay price wins when it is usable, then the catalog's manual price,
    and None when neither is, which the Yahoo job treats as "skip this item".
    """
    if _usable_price(market_price_usd):
        return market_price_usd
    if _usable_price(manual_price_usd):
        return manual_price_usd
    return None


@dataclass(frozen=True)
class TrackedItem:
    """One active item with everything the jobs need to know about it."""
    id: int
    brand_id: int
    brand: str
    name: str
    search_query: str | None
    keywords: tuple[str, ...]          # sorted
    exclude_keywords: tuple[str, ...]  # sorted
    manual_price_usd: float | None     # from catalog.json, written only by seeding
    market_price_usd: float | None     # from eBay, written only by update_market_price

    @property
    def effective_price_usd(self):
        return _effective_price(self.market_price_usd, self.manual_price_usd)


@dataclass(frozen=True)
class TrackedBrand:
    """One active brand and the Yahoo category ID used for its search."""
    id: int
    name: str
    yahoo_brand_id: str


@dataclass(frozen=True)
class SeedResult:
    """What a seed run did. Each entry is (brand, item name)."""
    added: tuple[tuple[str, str], ...]        # catalog order
    updated: tuple[tuple[str, str], ...]      # already in the db and still in the catalog
    deactivated: tuple[tuple[str, str], ...]  # no longer in the catalog, in id order
    skipped: tuple[tuple[str, str], ...] = ()  # protected by CLI or legacy ownership


@dataclass(frozen=True)
class EbayListingPrice:
    """One validated, canonical eBay listing ask in USD."""
    ebay_listing_id: str
    price_usd: float


@dataclass(frozen=True)
class PoolResult:
    """Counts and price produced from one item's cumulative listing pool."""
    item_found: bool
    new_count: int
    duplicate_count: int
    candidate_count: int
    outlier_count: int
    retained_count: int
    mean_usd: float | None
    price_updated: bool


def get_db_path():
    """
    Returns the database file to use.
    RAINCHECK_DB_PATH wins when it is set to something non-empty,
    otherwise we fall back to src/raincheck.db.
    This runs on every call (not once at import) so tests can point
    the code at a throwaway database while the process is running.
    """
    return os.environ.get("RAINCHECK_DB_PATH") or str(DEFAULT_DB_PATH)


def load_catalog(path=None):
    """
    Reads the catalog JSON and returns it as a list of dicts.
    The default path is built from this file's location, not the
    current directory, so every script works no matter where you run it.
    CATALOG_PATH is looked up at call time so tests can swap it out.
    """
    # utf-8 on purpose: keywords can be Japanese, and the default
    # encoding depends on the machine
    with open(path or CATALOG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def _user_tables(conn):
    """Names of the tables a person made (SQLite keeps its own sqlite_* ones too)."""
    names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
    return {n for n in names if not n.startswith("sqlite_")}


def _read_user_version(conn, path):
    """
    Reads PRAGMA user_version, the first statement that actually reads the file.
    A path that exists but is not a SQLite database (a text file, say) fails
    here with DatabaseError, so turn that into a clear SchemaVersionError.
    OperationalError (locked, can't open) is a DatabaseError subclass too, but
    that is not "not a database", so it is let through unchanged.
    """
    try:
        return conn.execute("PRAGMA user_version").fetchone()[0]
    except sqlite3.OperationalError:
        conn.close()
        raise
    except sqlite3.DatabaseError:
        conn.close()
        raise SchemaVersionError(
            f"The file at {path} is not a SQLite database, so it was not touched. "
            "Check RAINCHECK_DB_PATH."
        ) from None


def _require_database_file(path):
    """sqlite3.connect quietly creates a missing file, so look first."""
    if not os.path.exists(path):
        raise SchemaVersionError(
            f"No database found at {path}. Run python3 src/db.py --seed to create it."
        )


def _check_schema_version(conn, path):
    """
    Refuses a database that is not at SCHEMA_VERSION (not a database, empty, older, newer).
    One helper for both connection openers, so the messages cannot drift apart.
    The caller closes the connection if this raises.
    """
    version = _read_user_version(conn, path)
    if version != SCHEMA_VERSION:
        has_tables = bool(_user_tables(conn))
        if not has_tables:
            raise SchemaVersionError(
                f"The database at {path} is empty. Run python3 src/db.py --seed to create it."
            )
        newer = " It was created by a newer RainCheck." if version > SCHEMA_VERSION else ""
        raise SchemaVersionError(
            f"The database at {path} is at schema version {version} "
            f"but this code expects version {SCHEMA_VERSION}.{newer} "
            "Back up the database, then run python3 src/db.py"
        )


def get_connection():
    """
    Opens a connection to the SQLite database.
    row_factory lets you access columns by name (row['title'])
    instead of by index (row[1]), which is far more readable.

    It refuses a database that is not at SCHEMA_VERSION. The jobs never
    migrate on their own, so a job can't run against a schema it doesn't
    understand, and nothing changes your data without you running db.py.
    """
    path = get_db_path()
    _require_database_file(path)

    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row

    # why close on every error path: a connection that is never closed is only freed at
    # garbage collection, which shows up as a ResourceWarning in some random later place.
    # (`with sqlite3.connect(...)` would not help, it commits but does not close.)
    try:
        _check_schema_version(conn, path)

        # SQLite ignores FOREIGN KEY constraints unless you turn them on,
        # and it's per-connection, so this has to run every single time.

        # basically a key refers to one of these tables that you make.
        # and there's restrictions that you'll set on these tables for
        # various reasons. a run is a row in a table. like row 3
        # could contain the row with all of the data about the
        # marathon you ran in shoe #7.
        conn.execute("PRAGMA foreign_keys = ON")
    except BaseException:
        conn.close()
        raise
    return conn


def get_read_only_connection():
    """
    Opens the database for reading only, for reports.py.
    Same path and schema checks as get_connection(), but it cannot write:
    mode=ro makes SQLite refuse writes at the file level, and query_only is a second guard.
    """
    path = get_db_path()
    _require_database_file(path)

    # as_uri() percent-encodes spaces and '#', which a plain "file:" + path would not
    conn = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    # same reason as get_connection: close on every error path
    try:
        _check_schema_version(conn, path)
        conn.execute("PRAGMA query_only = ON")
    except BaseException:
        conn.close()
        raise
    return conn


def _is_legacy_v0_shape(conn, tables):
    """
    True for a database made before schema versioning existed:
    all five tables, items still has market_price_source and no manual_price_usd.
    We only migrate shapes we recognize, never a random file.
    """
    needed = {"brands", "items", "item_keywords", "listings", "listing_matches"}
    if not needed <= tables:
        return False
    item_columns = {r[1] for r in conn.execute("PRAGMA table_info(items)")}
    return "market_price_source" in item_columns and "manual_price_usd" not in item_columns


def _create_fresh(conn):
    """Builds every table from schema.sql and stamps the version, all or nothing."""
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        schema = f.read()
    # executescript is fine here because the file is brand new and we open the
    # transaction ourselves inside the script. PRAGMA can't take a ? placeholder,
    # so the version is formatted in, and it is an int constant from this file.
    script = f"BEGIN IMMEDIATE;\n{schema}\nPRAGMA user_version = {int(SCHEMA_VERSION)};\nCOMMIT;"
    try:
        conn.executescript(script)
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def _migrate(conn, from_version):
    """
    Applies migrations from_version+1 .. SCHEMA_VERSION, each in its own transaction.
    We don't use executescript here because it commits any open transaction first.
    """
    # DROP COLUMN needs SQLite 3.35. check before touching anything
    if sqlite3.sqlite_version_info < (3, 35, 0):
        raise SchemaVersionError(
            f"SQLite {sqlite3.sqlite_version} is too old to migrate the database "
            "(3.35 or newer is needed for DROP COLUMN). Nothing was changed."
        )

    for target in range(from_version + 1, SCHEMA_VERSION + 1):
        # BEGIN IMMEDIATE grabs the write lock now, so a job running at the same
        # time makes this fail with "database is locked" instead of interleaving
        conn.execute("BEGIN IMMEDIATE")
        try:
            # we chose this step from a version read BEFORE the lock. another
            # process may have migrated while we waited, so look again now that
            # nobody else can write. stopping here gives a clear message instead
            # of a confusing "duplicate column name" halfway through.
            if conn.execute("PRAGMA user_version").fetchone()[0] != target - 1:
                raise SchemaVersionError(
                    f"The database at {get_db_path()} was upgraded concurrently by "
                    "another process, so this migration was stopped. "
                    "Run python3 src/db.py again to check its state."
                )
            for statement in MIGRATIONS[target]:
                conn.execute(statement)
            # the version bump is inside the transaction, so it rolls back with it.
            # (PRAGMA can't take a ? placeholder, and target is an int from range().)
            conn.execute(f"PRAGMA user_version = {int(target)}")
            conn.execute("COMMIT")
        except BaseException:
            # any failure puts the file back exactly as it was before this step.
            # only roll back if a transaction is still open: SQLite sometimes
            # rolls back by itself (disk full), and a second ROLLBACK would hide
            # the real error behind "no transaction is active"
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
    if from_version < SCHEMA_VERSION:
        print(
            f"Migrated database at {get_db_path()} from schema version "
            f"{from_version} to {SCHEMA_VERSION}."
        )


def init_db():
    """
    Creates the database, or upgrades an old one in place. Safe to re-run.
    Missing or empty file: build it from schema.sql.
    Older recognized schema: run the pending migrations.
    Newer or unrecognized: refuse and change nothing.
    """
    # isolation_level=None = autocommit, so we decide exactly when transactions begin
    conn = sqlite3.connect(get_db_path(), isolation_level=None)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        version = _read_user_version(conn, get_db_path())
        tables = _user_tables(conn)

        if version > SCHEMA_VERSION:
            raise SchemaVersionError(
                f"The database at {get_db_path()} is at schema version {version}, "
                f"newer than this code's version {SCHEMA_VERSION}. "
                "It was created by a newer RainCheck, so it was not changed."
            )
        if version == 0 and not tables:
            _create_fresh(conn)
        elif version == SCHEMA_VERSION:
            pass
        elif version > 0 or _is_legacy_v0_shape(conn, tables):
            _migrate(conn, version)
        else:
            raise SchemaVersionError(
                f"The database at {get_db_path()} has an unrecognized shape "
                "(schema version 0 but not a RainCheck database), so it was not migrated."
            )
    finally:
        conn.close()
    # show which file we touched so it is obvious when RAINCHECK_DB_PATH is in play
    print(f"Database initialized at {get_db_path()}.")


def _check_keywords(label, key, value, problems):
    """
    Validates one keyword list and returns it normalized (stripped, lowercased,
    de-duplicated, first occurrence wins). The jobs lowercase titles, so a keyword
    stored with capitals could never match.
    """
    if not isinstance(value, list):
        problems.append(f"{label}: {key} must be a list")
        return ()
    out = []
    for kw in value:
        if not isinstance(kw, str) or not kw.strip():
            problems.append(f"{label}: every item in {key} must be a non-blank string")
            continue
        normalized = kw.strip().lower()
        if normalized not in out:
            out.append(normalized)
    return tuple(out)


def _validate_search_query(value):
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError("search_query must be a non-blank string")
    value = value.strip()
    if len(value) > 100:
        raise ValueError("search_query must be at most 100 characters")
    if "+" in value or "*" in value:
        raise ValueError("search_query must be plain text with spaces, without + or *")
    return value


def _validate_manual_price(value):
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError("manual price must be a number greater than 0")
    try:
        price = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("manual price must be a number greater than 0") from exc
    if not math.isfinite(price) or price <= 0:
        raise ValueError("manual price must be a number greater than 0")
    return price


def _validate_keyword_sets(keywords, exclude_keywords):
    problems = []
    includes = _check_keywords("item", "keywords", list(keywords), problems)
    excludes = _check_keywords("item", "exclude_keywords", list(exclude_keywords), problems)
    if not includes:
        problems.append("at least one keyword is required")
    if set(includes) & set(excludes):
        problems.append("a keyword cannot be in both include and exclude sets")
    if problems:
        raise ValueError("; ".join(problems))
    return includes, excludes


def validate_catalog(entries):
    """
    Checks a parsed catalog.json and returns a list of CatalogEntry.
    Pure function: no database access. It collects EVERY problem and raises one
    CatalogError, so you can fix the whole file in one pass.
    """
    problems = []

    if not isinstance(entries, list) or not entries:
        # an empty list would deactivate every item when seeded, almost always a mistake
        raise CatalogError("Catalog is invalid:\n- the catalog must be a non-empty list of entries")

    result = []
    first_seen = {}  # (brand, name) -> entry number, to catch duplicates
    brand_ids = {}  # name -> Yahoo ID, requiring one stable mapping per brand
    yahoo_ids = {}  # Yahoo ID -> name, since the database column is unique
    for number, entry in enumerate(entries, start=1):
        label = f"entry {number}"
        if not isinstance(entry, dict):
            problems.append(f"- {label}: must be an object")
            continue

        entry_problems = []
        brand = entry.get("brand")
        name = entry.get("item name")
        brand_ok = isinstance(brand, str) and bool(brand.strip())
        name_ok = isinstance(name, str) and bool(name.strip())
        # the quoted name is left out when the name itself is invalid
        if name_ok:
            label = f'{label} ("{name.strip()}")'

        for key in entry:
            if key not in ALLOWED_CATALOG_KEYS:
                entry_problems.append(f"{label}: unknown key {key!r}")
        if not brand_ok:
            entry_problems.append(f"{label}: brand must be a non-blank string")
        if not name_ok:
            entry_problems.append(f"{label}: item name must be a non-blank string")

        yahoo_brand_id = entry.get("yahoo_brand_id")
        if not isinstance(yahoo_brand_id, str) or not yahoo_brand_id.strip():
            entry_problems.append(f"{label}: yahoo_brand_id must be a non-blank string of ASCII digits")
            yahoo_brand_id = None
        else:
            yahoo_brand_id = yahoo_brand_id.strip()
            if any(character not in "0123456789" for character in yahoo_brand_id):
                entry_problems.append(f"{label}: yahoo_brand_id must contain only ASCII digits")
                yahoo_brand_id = None

        # keywords are required and need at least one, excludes are optional
        keywords = ()
        if "keywords" not in entry:
            entry_problems.append(f"{label}: keywords is required")
        else:
            keywords = _check_keywords(label, "keywords", entry["keywords"], entry_problems)
            if entry["keywords"] == []:
                entry_problems.append(f"{label}: keywords needs at least one keyword")
        excludes = ()
        if "exclude_keywords" in entry:
            excludes = _check_keywords(label, "exclude_keywords", entry["exclude_keywords"], entry_problems)
        # a word that is both include and exclude means the item can never match
        both = [k for k in keywords if k in excludes]
        if both:
            entry_problems.append(f"{label}: {both} is in both keywords and exclude_keywords")

        # market_price: missing or null means no manual price
        manual_price = None
        price = entry.get("market_price")
        if price is not None:
            try:
                if not isinstance(price, (int, float)):
                    raise ValueError("invalid catalog price type")
                manual_price = _validate_manual_price(price)
            except ValueError:
                entry_problems.append(f"{label}: market_price must be a number greater than 0")

        # search_query is plain text for eBay: spaces mean AND, so + and * are rejected
        search_query = entry.get("search_query")
        try:
            search_query = _validate_search_query(search_query)
        except ValueError as exc:
            entry_problems.append(f"{label}: {exc}")
            search_query = None

        if brand_ok and name_ok:
            key = (brand.strip(), name.strip())
            if key in first_seen:
                entry_problems.append(f"{label}: duplicates entry {first_seen[key]}")
            else:
                first_seen[key] = number

        if brand_ok and yahoo_brand_id is not None:
            normalized_brand = brand.strip()
            previous_id = brand_ids.get(normalized_brand)
            if previous_id is not None and previous_id != yahoo_brand_id:
                entry_problems.append(
                    f"{label}: brand {normalized_brand!r} has conflicting yahoo_brand_id values"
                )
            else:
                brand_ids[normalized_brand] = yahoo_brand_id
            previous_brand = yahoo_ids.get(yahoo_brand_id)
            if previous_brand is not None and previous_brand != normalized_brand:
                entry_problems.append(
                    f"{label}: yahoo_brand_id {yahoo_brand_id!r} is already assigned to brand {previous_brand!r}"
                )
            else:
                yahoo_ids[yahoo_brand_id] = normalized_brand

        problems.extend(f"- {p}" for p in entry_problems)
        if not entry_problems:
            result.append(CatalogEntry(
                brand=brand.strip(),
                yahoo_brand_id=yahoo_brand_id,
                name=name.strip(),
                search_query=search_query,
                manual_price_usd=manual_price,
                keywords=keywords,
                exclude_keywords=excludes,
            ))

    if problems:
        raise CatalogError("Catalog is invalid:\n" + "\n".join(problems))
    return result


#helps us read the brands and items in catalog and store it into our db
def seed_from_catalog(catalog_path=None):
    """
    Syncs catalog.json into the database (an upsert) and returns a SeedResult.
    Edits to existing items propagate, keyword sets are replaced, and items
    removed from the catalog are deactivated, never deleted.
    It never writes market_price_usd, that column belongs to the eBay job.
    """
    # validate before opening the database, so a bad file changes nothing
    entries = validate_catalog(load_catalog(catalog_path))

    conn = get_connection()
    try:
        # one transaction for the whole seed: any error rolls everything back.
        # IMMEDIATE takes the write lock up front.
        conn.execute("BEGIN IMMEDIATE")
        added, updated, skipped, seen_ids = [], [], [], []

        for entry in entries:
            # the question marks are placeholder values for those columns.
            brand_row = conn.execute(
                "SELECT id, yahoo_brand_id FROM brands WHERE name = ?",
                (entry.brand,),
            ).fetchone()
            if brand_row is None:
                try:
                    cursor = conn.execute(
                        "INSERT INTO brands (name, yahoo_brand_id) VALUES (?,?)",
                        (entry.brand, entry.yahoo_brand_id),
                    )
                except sqlite3.IntegrityError:
                    raise CatalogError(
                        f"Cannot add brand {entry.brand!r}: yahoo_brand_id "
                        f"{entry.yahoo_brand_id!r} is already assigned to another brand."
                    ) from None
                brand_id = cursor.lastrowid
            else:
                if brand_row["yahoo_brand_id"] != entry.yahoo_brand_id:
                    raise CatalogError(
                        f"Cannot change yahoo_brand_id for existing brand {entry.brand!r} "
                        f"from {brand_row['yahoo_brand_id']!r} to {entry.yahoo_brand_id!r}."
                    )
                brand_id = brand_row["id"]

            existing = conn.execute(
                "SELECT id, config_source FROM items WHERE brand_id = ? AND name = ?",
                (brand_id, entry.name),
            ).fetchone()
            if existing is not None and existing["config_source"] != "catalog":
                skipped.append((entry.brand, entry.name))
                continue
            if existing is None:
                cursor = conn.execute(
                    "INSERT INTO items (brand_id, name, manual_price_usd, search_query, active, config_source) "
                    "VALUES (?,?,?,?,1,'catalog')",
                    (brand_id, entry.name, entry.manual_price_usd, entry.search_query),
                )
                item_id = cursor.lastrowid
                added.append((entry.brand, entry.name))
            else:
                item_id = existing["id"]
                # The eBay-derived price belongs to the pricing job.
                conn.execute(
                    "UPDATE items SET manual_price_usd = ?, search_query = ?, active = 1 "
                    "WHERE id = ?",
                    (entry.manual_price_usd, entry.search_query, item_id),
                )
                updated.append((entry.brand, entry.name))
            seen_ids.append(item_id)

            # replace the keyword set so removed keywords really disappear
            conn.execute("DELETE FROM item_keywords WHERE item_id = ?", (item_id,))
            for keyword in entry.keywords:
                conn.execute(
                    "INSERT INTO item_keywords (item_id,keyword,kind) VALUES (?,?,'include')",
                    (item_id, keyword),
                )
            for keyword in entry.exclude_keywords:
                conn.execute(
                    "INSERT INTO item_keywords (item_id,keyword,kind) VALUES (?,?,'exclude')",
                    (item_id, keyword),
                )

        # anything still active that this run did not touch is gone from the catalog.
        # deactivate (not delete) so listing matches and price history stay valid.
        # Only catalog-owned rows can disappear on a catalog seed.
        # Membership is checked in Python so SQL stays fixed and parameterized.
        seen_set = set(seen_ids)
        gone = conn.execute(
            "SELECT items.id, brands.name AS brand, items.name AS name "
            "FROM items JOIN brands ON brands.id = items.brand_id "
            "WHERE items.active = 1 AND items.config_source = 'catalog' "
            "ORDER BY items.id",
        ).fetchall()
        gone = [row for row in gone if row["id"] not in seen_set]
        for row in gone:
            conn.execute("UPDATE items SET active = 0 WHERE id = ?", (row["id"],))

        conn.commit()
    except BaseException:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()

    print("Catalog seeded.")
    deactivated = tuple((row["brand"], row["name"]) for row in gone)
    for brand, name in deactivated:
        print(f"Deactivated item no longer in catalog.json: {brand} / {name}")
    return SeedResult(
        added=tuple(added), updated=tuple(updated), deactivated=deactivated,
        skipped=tuple(skipped),
    )


_OMITTED = object()


@contextmanager
def _item_transaction():
    """Keep a complete item edit under one write lock and close on every path."""
    with closing(get_connection()) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
            conn.commit()
        except BaseException:
            if conn.in_transaction:
                conn.rollback()
            raise


def _replace_keywords(conn, item_id, keywords, exclude_keywords):
    conn.execute("DELETE FROM item_keywords WHERE item_id = ?", (item_id,))
    for keyword in keywords:
        conn.execute(
            "INSERT INTO item_keywords (item_id, keyword, kind) VALUES (?, ?, 'include')",
            (item_id, keyword),
        )
    for keyword in exclude_keywords:
        conn.execute(
            "INSERT INTO item_keywords (item_id, keyword, kind) VALUES (?, ?, 'exclude')",
            (item_id, keyword),
        )


def _item_keywords(conn, item_id):
    rows = conn.execute(
        "SELECT keyword, kind FROM item_keywords WHERE item_id = ? ORDER BY keyword",
        (item_id,),
    ).fetchall()
    return (
        tuple(row["keyword"] for row in rows if row["kind"] == "include"),
        tuple(row["keyword"] for row in rows if row["kind"] == "exclude"),
    )


def list_items(include_inactive=False):
    """Return item configurations in stable ID order for the management CLI."""
    with closing(get_connection()) as conn:
        rows = conn.execute(
            "SELECT items.id, brands.name AS brand, items.name, items.active, "
            "items.config_source, items.search_query, items.manual_price_usd "
            "FROM items JOIN brands ON brands.id = items.brand_id "
            "WHERE items.active = 1 OR ? = 1 ORDER BY items.id",
            (int(include_inactive),),
        ).fetchall()
        return tuple({**dict(row), "keywords": _item_keywords(conn, row["id"])[0],
                      "exclude_keywords": _item_keywords(conn, row["id"])[1]} for row in rows)


def add_item(name, keywords, *, brand="Rick Owens", exclude_keywords=(),
             search_query=None, manual_price_usd=None):
    if not isinstance(name, str) or not name.strip():
        raise ValueError("item name must be a non-blank string")
    if not isinstance(brand, str) or not brand.strip():
        raise ValueError("brand must be a non-blank string")
    name, brand = name.strip(), brand.strip()
    includes, excludes = _validate_keyword_sets(keywords, exclude_keywords)
    query = _validate_search_query(search_query)
    price = _validate_manual_price(manual_price_usd)
    with _item_transaction() as conn:
        brand_row = conn.execute("SELECT id FROM brands WHERE name = ?", (brand,)).fetchone()
        if brand_row is None:
            raise ValueError(f"Unknown brand: {brand}")
        brand_id = brand_row["id"]
        existing = conn.execute(
            "SELECT id, active FROM items WHERE brand_id = ? AND name = ?",
            (brand_id, name),
        ).fetchone()
        if existing is None:
            cursor = conn.execute(
                "INSERT INTO items (brand_id, name, search_query, manual_price_usd, config_source) "
                "VALUES (?, ?, ?, ?, 'cli')",
                (brand_id, name, query, price),
            )
            item_id = cursor.lastrowid
        else:
            if existing["active"]:
                raise ValueError(f"Item already active: {brand} / {name}")
            item_id = existing["id"]
            # Reactivation keeps the ID that history tables already reference.
            conn.execute(
                "UPDATE items SET active = 1, search_query = ?, manual_price_usd = ?, "
                "config_source = 'cli' WHERE id = ?",
                (query, price, item_id),
            )
        _replace_keywords(conn, item_id, includes, excludes)
        return item_id


def update_item(item_id, *, keywords=_OMITTED, exclude_keywords=_OMITTED,
                search_query=_OMITTED, manual_price_usd=_OMITTED):
    if all(value is _OMITTED for value in
           (keywords, exclude_keywords, search_query, manual_price_usd)):
        raise ValueError("At least one change is required")
    # Validate named scalar fields before taking the write lock.
    query = (_validate_search_query(search_query) if search_query is not _OMITTED else _OMITTED)
    price = (_validate_manual_price(manual_price_usd) if manual_price_usd is not _OMITTED else _OMITTED)
    with _item_transaction() as conn:
        row = conn.execute("SELECT id FROM items WHERE id = ?", (item_id,)).fetchone()
        if row is None:
            raise ValueError(f"Unknown item ID: {item_id}")
        # A legacy item may have no keyword rows; price or query edits keep that state.
        if keywords is not _OMITTED or exclude_keywords is not _OMITTED:
            old_includes, old_excludes = _item_keywords(conn, item_id)
            includes, excludes = _validate_keyword_sets(
                old_includes if keywords is _OMITTED else keywords,
                old_excludes if exclude_keywords is _OMITTED else exclude_keywords,
            )
        if query is not _OMITTED:
            conn.execute("UPDATE items SET search_query = ? WHERE id = ?", (query, item_id))
        if price is not _OMITTED:
            conn.execute("UPDATE items SET manual_price_usd = ? WHERE id = ?", (price, item_id))
        if keywords is not _OMITTED or exclude_keywords is not _OMITTED:
            _replace_keywords(conn, item_id, includes, excludes)
        conn.execute("UPDATE items SET config_source = 'cli' WHERE id = ?", (item_id,))
    return item_id


def change_keyword(item_id: int, action: str, kind: str, keyword: str) -> bool:
    """Change one term and claim the item only when its keyword set changes."""
    if action not in ("add", "remove") or kind not in ("include", "exclude"):
        raise ValueError("Invalid keyword action or kind")
    if type(item_id) is not int or item_id <= 0:
        raise ValueError("Item ID must be a positive integer")
    if not isinstance(keyword, str) or not keyword.strip():
        raise ValueError("Keyword must be a non-blank string")
    term = keyword.strip().lower()
    with _item_transaction() as conn:
        if conn.execute("SELECT id FROM items WHERE id = ?", (item_id,)).fetchone() is None:
            raise ValueError(f"Unknown item ID: {item_id}")
        includes, excludes = _item_keywords(conn, item_id)
        words = {"include": set(includes), "exclude": set(excludes)}
        present = term in words[kind]
        if (action == "add" and present) or (action == "remove" and not present):
            return False
        if action == "add":
            if term in words["exclude" if kind == "include" else "include"]:
                raise ValueError("A keyword cannot be in both include and exclude sets")
            conn.execute(
                "INSERT INTO item_keywords (item_id, keyword, kind) VALUES (?, ?, ?)",
                (item_id, term, kind),
            )
        else:
            if kind == "include" and len(includes) <= 1:
                raise ValueError("At least one include keyword is required")
            conn.execute(
                "DELETE FROM item_keywords WHERE item_id = ? AND keyword = ? AND kind = ?",
                (item_id, term, kind),
            )
        if not includes and not (action == "add" and kind == "include"):
            raise ValueError("At least one include keyword is required")
        conn.execute("UPDATE items SET config_source = 'cli' WHERE id = ?", (item_id,))
    return True


def deactivate_item(item_id):
    with _item_transaction() as conn:
        row = conn.execute("SELECT active FROM items WHERE id = ?", (item_id,)).fetchone()
        if row is None:
            raise ValueError(f"Unknown item ID: {item_id}")
        if not row["active"]:
            return False
        conn.execute(
            "UPDATE items SET active = 0, config_source = 'cli' WHERE id = ?",
            (item_id,),
        )
    return True


def adopt_catalog_item(item_id, catalog_path=None):
    entries = validate_catalog(load_catalog(catalog_path))
    with _item_transaction() as conn:
        row = conn.execute(
            "SELECT items.id, items.name, brands.name AS brand "
            "FROM items JOIN brands ON brands.id = items.brand_id WHERE items.id = ?",
            (item_id,),
        ).fetchone()
        if row is None:
            raise ValueError(f"Unknown item ID: {item_id}")
        entry = next((entry for entry in entries
                      if (entry.brand, entry.name) == (row["brand"], row["name"])), None)
        if entry is None:
            raise ValueError("Item identity does not exist in catalog.json")
        conn.execute(
            "UPDATE items SET search_query = ?, manual_price_usd = ?, config_source = 'catalog' "
            "WHERE id = ?",
            (entry.search_query, entry.manual_price_usd, item_id),
        )
        _replace_keywords(conn, item_id, entry.keywords, entry.exclude_keywords)
    return item_id


def get_active_brands() -> list[TrackedBrand]:
    """Return brands with active items in the order their first item is tracked."""
    with closing(get_connection()) as conn:
        rows = conn.execute(
            "SELECT brands.id, brands.name, brands.yahoo_brand_id "
            "FROM brands JOIN items ON items.brand_id = brands.id "
            "WHERE items.active = 1 "
            "GROUP BY brands.id, brands.name, brands.yahoo_brand_id "
            "ORDER BY MIN(items.id)"
        ).fetchall()
    return [TrackedBrand(row["id"], row["name"], row["yahoo_brand_id"]) for row in rows]


def get_tracked_items():
    """
    Every active item with its keywords and prices, in id order.
    """
    # closing() closes the connection even if a query raises
    with closing(get_connection()) as conn:
        item_rows = conn.execute(
            "SELECT items.id, items.brand_id, brands.name AS brand, items.name, "
            "items.search_query, items.manual_price_usd, items.market_price_usd "
            "FROM items JOIN brands ON brands.id = items.brand_id "
            "WHERE items.active = 1 ORDER BY items.id"
        ).fetchall()
        keyword_rows = conn.execute(
            "SELECT item_id, keyword, kind FROM item_keywords "
            "WHERE item_id IN (SELECT id FROM items WHERE active = 1) "
            "ORDER BY keyword"
        ).fetchall()

    include, exclude = {}, {}
    for row in keyword_rows:
        target = include if row["kind"] == "include" else exclude
        target.setdefault(row["item_id"], []).append(row["keyword"])

    return [
        TrackedItem(
            id=row["id"],
            brand_id=row["brand_id"],
            brand=row["brand"],
            name=row["name"],
            search_query=row["search_query"],
            keywords=tuple(include.get(row["id"], ())),
            exclude_keywords=tuple(exclude.get(row["id"], ())),
            manual_price_usd=row["manual_price_usd"],
            market_price_usd=row["market_price_usd"],
        )
        for row in item_rows
    ]


def insert_listing(brand_id,url,title,price_yen,image_url):
    now = datetime.now(timezone.utc).isoformat()
    # closing() closes the connection even when the insert raises (an unknown brand_id
    # gives IntegrityError), so a failed insert can't leak an open connection
    with closing(get_connection()) as conn:
        # the execute func returns if smth was inserted or not.
        ifInserted = conn.execute(
            "INSERT OR IGNORE INTO listings (brand_id, url, title, price_yen, image_url, first_seen_at, last_seen_at) VALUES (?,?,?,?,?,?,?)",
            (brand_id,url,title,price_yen,image_url,now,now)
        )
        conn.commit()
        # how u will check if smth was inserted or not (if it was a new listing)
        is_new = (ifInserted.rowcount == 1)
    return is_new


def record_listing_match(brand_id, url, title, price_yen, image_url, item_id) -> bool:
    """Store a listing and its tracked-item association in one transaction.

    Returns True only when this call created the listing row. Existing listing
    metadata is left alone, while a new item association can still be recorded.
    """
    now = datetime.now(timezone.utc).isoformat()
    with closing(get_connection()) as conn:
        # Keep the listing and its association together if either foreign key fails.
        conn.execute("BEGIN IMMEDIATE")
        try:
            inserted = conn.execute(
                "INSERT INTO listings "
                "(brand_id, url, title, price_yen, image_url, first_seen_at, last_seen_at) "
                "VALUES (?,?,?,?,?,?,?) "
                "ON CONFLICT(url) DO NOTHING",
                (brand_id, url, title, price_yen, image_url, now, now),
            )
            listing = conn.execute(
                "SELECT id FROM listings WHERE url = ?",
                (url,),
            ).fetchone()
            conn.execute(
                "INSERT INTO listing_matches (listing_id, item_id, matched_at) "
                "VALUES (?,?,?) "
                "ON CONFLICT(listing_id, item_id) DO NOTHING",
                (listing["id"], item_id, now),
            )
            conn.commit()
            return inserted.rowcount == 1
        except BaseException:
            if conn.in_transaction:
                conn.rollback()
            raise


def _is_real_number(value):
    """True for an int or float that is not a bool (bool is a number in Python, but never a price)."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _validate_deal_pricing(deals, yen_to_usd_rate, rate_is_fallback):
    """
    Checks the deal-time values before any connection is opened, so a bad value
    writes nothing. The ranges match the CHECKs on listing_matches, so a bad value
    fails here with a clear message instead of as a database constraint error.
    """
    if not _is_real_number(yen_to_usd_rate) or not math.isfinite(yen_to_usd_rate) or yen_to_usd_rate <= 0:
        raise ValueError("yen_to_usd_rate must be a finite number greater than 0")
    # exactly a bool: 0 and 1 would also work in SQL, but a loose flag hides caller mistakes
    if type(rate_is_fallback) is not bool:
        raise ValueError("rate_is_fallback must be True or False")
    for deal in deals:
        if deal.kind not in DEAL_KINDS:
            raise ValueError(f"deal kind must be one of {', '.join(DEAL_KINDS)}")
        if isinstance(deal.price_yen, bool) or not isinstance(deal.price_yen, int) or deal.price_yen <= 0:
            raise ValueError("deal price_yen must be a positive integer")
        if (
            not _is_real_number(deal.market_price_usd)
            or not math.isfinite(deal.market_price_usd)
            or deal.market_price_usd <= 0
        ):
            raise ValueError("deal market_price_usd must be a finite number greater than 0")
        if (
            not _is_real_number(deal.discount_pct)
            or not math.isfinite(deal.discount_pct)
            or not 0 < deal.discount_pct < 100
        ):
            raise ValueError("deal discount_pct must be a finite number between 0 and 100")


def record_listing_matches(
    deals, *, sources_by_url=None, yen_to_usd_rate, rate_is_fallback
) -> int:
    """
    Record a displayed digest's listings and matches in one transaction.
    Each new pair also stores its deal-time pricing; the rate arguments are required
    so a caller that forgets them fails with TypeError instead of silently storing NULL.
    """
    deals = tuple(deals)
    _validate_deal_pricing(deals, yen_to_usd_rate, rate_is_fallback)
    sources = {}
    if sources_by_url is not None:
        # Check the entire batch before opening a connection or writing any row.
        for deal in deals:
            try:
                source = sources_by_url[deal.url]
                source_url = source.url
                current_price = source.price_yen
                fixed = source.is_fixed_price
                buy_now = source.buy_now_price_yen
                end = source.scheduled_end_at
            except (KeyError, TypeError, AttributeError) as exc:
                raise ValueError("every displayed deal needs its parsed Yahoo source") from exc
            if source_url != deal.url:
                raise ValueError("Yahoo source URL does not match displayed deal")
            if isinstance(current_price, bool) or not isinstance(current_price, int) or current_price <= 0:
                raise ValueError("Yahoo current price must be a positive integer")
            if fixed is not None and type(fixed) is not bool:
                raise ValueError("Yahoo sale format must be a boolean or None")
            if buy_now is not None and (
                isinstance(buy_now, bool) or not isinstance(buy_now, int) or buy_now <= 0
            ):
                raise ValueError("Yahoo buy-now price must be a positive integer or None")
            if end is not None and (
                not isinstance(end, datetime) or end.utcoffset() != timedelta(0)
            ):
                raise ValueError("Yahoo scheduled end must be a UTC datetime or None")
            sources[deal.url] = (current_price, fixed, buy_now, end.isoformat() if end else None)

    timestamp = datetime.now(timezone.utc).isoformat()
    with closing(get_connection()) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            inserted_count = 0
            for deal in deals:
                current_price, fixed, buy_now, end = sources.get(
                    deal.url, (deal.price_yen, None, None, None)
                )
                inserted = conn.execute(
                    "INSERT INTO listings "
                    "(brand_id, url, title, price_yen, image_url, first_seen_at, last_seen_at, "
                    "is_fixed_price, buy_now_price_yen, scheduled_end_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(url) DO NOTHING",
                    (
                        deal.brand_id, deal.url, deal.title, current_price,
                        deal.image_url, timestamp, timestamp,
                        fixed, buy_now, end,
                    ),
                )
                inserted_count += inserted.rowcount
                listing = conn.execute(
                    "SELECT id FROM listings WHERE url = ?", (deal.url,)
                ).fetchone()
                # DO NOTHING keeps the first recording's values: the first digest to show
                # a pair wins, like ebay_listing_prices
                conn.execute(
                    "INSERT INTO listing_matches "
                    "(listing_id, item_id, matched_at, deal_kind, deal_price_yen, "
                    "deal_market_price_usd, deal_yen_to_usd, deal_rate_is_fallback, deal_discount_pct) "
                    "VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(listing_id, item_id) DO NOTHING",
                    (
                        listing["id"], deal.item_id, timestamp,
                        deal.kind, deal.price_yen, deal.market_price_usd,
                        yen_to_usd_rate, int(rate_is_fallback), deal.discount_pct,
                    ),
                )
            conn.commit()
            return inserted_count
        except BaseException:
            if conn.in_transaction:
                conn.rollback()
            raise


@dataclass(frozen=True)
class WatchRunSummary:
    """The funnel counts of one watch run. Plain values, so db.py never imports the watch package."""
    yahoo_brand_id: str
    config_sha256: str
    started_at: datetime        # timezone-aware; stored converted to UTC
    finished_at: datetime       # timezone-aware, not before started_at
    pages_fetched: int
    record_count: int
    parsed_count: int
    invalid_count: int
    duplicate_count: int
    zero_bid_count: int
    with_bids_count: int
    survivor_count: int
    page_cap_reached: bool


@dataclass(frozen=True)
class WatchListingSnapshot:
    """One listing with bids, as it looked in the run (the raw title is kept on purpose)."""
    auction_id: str
    title: str
    bid_count: int              # at least 1
    price_yen: int              # at least 1
    leaf_category_id: int | None
    image_url: str | None


@dataclass(frozen=True)
class WatchGateRow:
    """One shared gate's verdict on one snapshot."""
    auction_id: str
    gate: str
    passed: bool
    error: bool
    reason: str


def _is_plain_int(value, minimum):
    # bool is a subclass of int, so True would otherwise pass as 1
    return isinstance(value, int) and not isinstance(value, bool) and value >= minimum


def _aware_utc(value, label):
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError(f"{label} must be a timezone-aware datetime")
    return value.astimezone(timezone.utc)


def _validate_watch_run(summary, listings, gate_results):
    """
    Checks a whole watch run before any connection is opened, so bad input raises ValueError
    instead of an IntegrityError halfway through a write. Returns the values to insert.
    The CHECK constraints in the schema are the second line of defense, not the first.
    """
    for name in (
        "record_count", "parsed_count", "invalid_count", "duplicate_count",
        "zero_bid_count", "with_bids_count", "survivor_count",
    ):
        if not _is_plain_int(getattr(summary, name), 0):
            raise ValueError(f"{name} must be an integer of at least 0")
    if not _is_plain_int(summary.pages_fetched, 1):
        raise ValueError("pages_fetched must be an integer of at least 1")
    if type(summary.page_cap_reached) is not bool:
        raise ValueError("page_cap_reached must be a bool")
    if summary.record_count != summary.parsed_count + summary.invalid_count + summary.duplicate_count:
        raise ValueError("record_count must equal parsed_count + invalid_count + duplicate_count")
    if summary.parsed_count != summary.zero_bid_count + summary.with_bids_count:
        raise ValueError("parsed_count must equal zero_bid_count + with_bids_count")
    if summary.survivor_count > summary.with_bids_count:
        raise ValueError("survivor_count must not exceed with_bids_count")

    # fullmatch with explicit ASCII classes: str.isdigit() would accept other scripts' digits
    if not isinstance(summary.yahoo_brand_id, str) or re.fullmatch(r"[0-9]+", summary.yahoo_brand_id) is None:
        raise ValueError("yahoo_brand_id must contain only ASCII digits")
    if not isinstance(summary.config_sha256, str) or re.fullmatch(r"[0-9a-f]{64}", summary.config_sha256) is None:
        raise ValueError("config_sha256 must be 64 lowercase hex characters")
    started = _aware_utc(summary.started_at, "started_at")
    finished = _aware_utc(summary.finished_at, "finished_at")
    if finished < started:
        raise ValueError("finished_at must not be before started_at")

    snapshots = []
    for item in listings:
        if not isinstance(item.auction_id, str) or re.fullmatch(r"[A-Za-z0-9]+", item.auction_id) is None:
            raise ValueError("auction_id must contain ASCII letters and digits only")
        if not isinstance(item.title, str) or not item.title.strip():
            raise ValueError("title must be a non-blank string")
        if not _is_plain_int(item.bid_count, 1):
            raise ValueError("bid_count must be an integer of at least 1")
        if not _is_plain_int(item.price_yen, 1):
            raise ValueError("price_yen must be an integer of at least 1")
        if item.leaf_category_id is not None and (
            not isinstance(item.leaf_category_id, int) or isinstance(item.leaf_category_id, bool)
        ):
            raise ValueError("leaf_category_id must be an integer or None")
        if item.image_url is not None and (not isinstance(item.image_url, str) or not item.image_url.strip()):
            raise ValueError("image_url must be a non-blank string or None")
        snapshots.append(item)
    auction_ids = [item.auction_id for item in snapshots]
    if len(set(auction_ids)) != len(auction_ids):
        raise ValueError("snapshot auction IDs must be unique")
    if len(snapshots) != summary.with_bids_count:
        raise ValueError("the number of snapshots must equal with_bids_count")

    # gate name -> passed, kept per snapshot so the same-gates and survivor checks below are one pass
    gates_by_listing = {auction_id: {} for auction_id in auction_ids}
    gate_rows = []
    for row in gate_results:
        if row.auction_id not in gates_by_listing:
            raise ValueError("every gate row must belong to one of the snapshots")
        if not isinstance(row.gate, str) or re.fullmatch(r"[a-z][a-z0-9_]{0,39}", row.gate) is None:
            raise ValueError("gate must be a lowercase identifier of at most 40 characters")
        if not isinstance(row.reason, str) or not row.reason.strip() or len(row.reason) > 80:
            raise ValueError("reason must be non-blank and at most 80 characters")
        if type(row.passed) is not bool or type(row.error) is not bool:
            raise ValueError("passed and error must be bools")
        # the same rules GateResult enforces, repeated here because db.py cannot import the watch package
        if row.error and (row.passed or not row.reason.startswith("error: ")):
            raise ValueError("an error row must fail and its reason must start with 'error: '")
        if not row.error and row.reason.startswith("error: "):
            raise ValueError("only an error row may have a reason starting with 'error: '")
        if row.gate in gates_by_listing[row.auction_id]:
            raise ValueError("each (auction_id, gate) pair may appear only once")
        gates_by_listing[row.auction_id][row.gate] = row.passed
        gate_rows.append(row)

    # every snapshot must have been run through the same gates (D24 at the storage boundary)
    if len({frozenset(gates) for gates in gates_by_listing.values()}) > 1:
        raise ValueError("every snapshot must have a gate row for the same set of gates")
    survivors = sum(1 for gates in gates_by_listing.values() if all(gates.values()))
    if survivors != summary.survivor_count:
        raise ValueError("survivor_count must equal the number of snapshots that passed every gate")

    return started, finished, snapshots, gate_rows


def record_watch_run(
    summary: WatchRunSummary,
    listings: Iterable[WatchListingSnapshot],
    gate_results: Iterable[WatchGateRow],
) -> int:
    """
    Store one watch run, its snapshots, and its gate rows in a single transaction.
    Returns the new run's id. Everything is validated first (ValueError, no connection opened),
    and a failure while writing rolls back, so a run is stored completely or not at all.
    """
    # tuple() consumes each iterable exactly once, so generators work
    started, finished, snapshots, gate_rows = _validate_watch_run(
        summary, tuple(listings), tuple(gate_results)
    )

    with closing(get_connection()) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            run_id = conn.execute(
                "INSERT INTO watch_runs "
                "(yahoo_brand_id, config_sha256, started_at, finished_at, pages_fetched, record_count, "
                "parsed_count, invalid_count, duplicate_count, zero_bid_count, with_bids_count, "
                "survivor_count, page_cap_reached) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    summary.yahoo_brand_id, summary.config_sha256,
                    started.isoformat(), finished.isoformat(),
                    summary.pages_fetched, summary.record_count, summary.parsed_count,
                    summary.invalid_count, summary.duplicate_count, summary.zero_bid_count,
                    summary.with_bids_count, summary.survivor_count, int(summary.page_cap_reached),
                ),
            ).lastrowid
            conn.executemany(
                "INSERT INTO watch_run_listings "
                "(run_id, auction_id, title, bid_count, price_yen, leaf_category_id, image_url) "
                "VALUES (?,?,?,?,?,?,?)",
                [
                    (run_id, item.auction_id, item.title, item.bid_count, item.price_yen,
                     item.leaf_category_id, item.image_url)
                    for item in snapshots
                ],
            )
            conn.executemany(
                "INSERT INTO watch_gate_results (run_id, auction_id, gate, passed, error, reason) "
                "VALUES (?,?,?,?,?,?)",
                [
                    (run_id, row.auction_id, row.gate, int(row.passed), int(row.error), row.reason)
                    for row in gate_rows
                ],
            )
            conn.commit()
            return run_id
        except BaseException:
            if conn.in_transaction:
                conn.rollback()
            raise


def get_emailed_auction_ids() -> set[str]:
    """The auction IDs the bids email already sent, for any brand (D94). Read-only: never writes or commits."""
    with closing(get_connection()) as conn:
        return {row[0] for row in conn.execute("SELECT DISTINCT auction_id FROM watch_emailed_listings")}


@contextmanager
def recording_watch_emails(marks: Iterable[tuple[str, int, Iterable[str]]], emailed_at: datetime):
    """
    Mark listings of one or more brands as emailed around one send (RC-26).
    Each mark is (yahoo_brand_id, run_id, auction_ids). Rows go in first, and commit only if the block ends normally.

    Why insert before the send: nearly everything that can go wrong with the database (locked, read-only,
    wrong run, already emailed) then happens before the email leaves, so nothing was sent and a retry is safe.
    Only the final commit can still fail after the send. The cost is a write lock held during the send,
    which is fine because the runner runs one job at a time.
    One transaction for all brands: one email holds them all, so either every listing in it is marked or none is.
    Input is validated first (ValueError, no connection opened).
    """
    checked = []
    for yahoo_brand_id, run_id, auction_ids in marks:
        ids = tuple(auction_ids)
        if not isinstance(yahoo_brand_id, str) or re.fullmatch(r"[0-9]+", yahoo_brand_id) is None:
            raise ValueError("yahoo_brand_id must contain only ASCII digits")
        if not ids:
            raise ValueError("auction_ids must not be empty")
        if any(not isinstance(auction_id, str) or not auction_id for auction_id in ids):
            raise ValueError("every auction ID must be a non-empty string")
        checked.append((yahoo_brand_id, run_id, ids))
    if not checked:
        raise ValueError("marks must not be empty")
    stamp = _aware_utc(emailed_at, "emailed_at").isoformat()

    with closing(get_connection()) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.executemany(
                "INSERT INTO watch_emailed_listings (yahoo_brand_id, auction_id, run_id, emailed_at) "
                "VALUES (?,?,?,?)",
                [
                    (yahoo_brand_id, auction_id, run_id, stamp)
                    for yahoo_brand_id, run_id, ids in checked
                    for auction_id in ids
                ],
            )
            yield
            conn.commit()
        except BaseException:
            if conn.in_transaction:
                conn.rollback()
            raise


def _apply_website_changes(conn, plan, check_day: str) -> None:
    """Run watch.website.plan_changes on the stored rows and write the result. The caller holds the write lock."""
    stored = [
        tuple(row) for row in conn.execute(
            "SELECT yahoo_brand_id, auction_id, end_time, url, page_tries FROM website_listings"
        )
    ]
    changes = plan(stored)
    # REPLACE writes a whole new row, so missing goes back to its default of 0
    conn.executemany(
        "INSERT OR REPLACE INTO website_listings "
        "(yahoo_brand_id, auction_id, url, title, price_yen, image_url, end_time, "
        "seller_id, seller_rating, read_at, bid_count) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        [
            (row.yahoo_brand_id, row.auction_id, row.url, row.title, row.price_yen,
             row.image_url, row.end_time, row.seller_id, row.seller_rating, row.read_at, row.bid_count)
            for row in changes.save
        ],
    )
    conn.executemany(
        "UPDATE website_listings SET missing = 1 WHERE yahoo_brand_id = ? AND auction_id = ?",
        changes.missing,
    )
    conn.executemany(
        "DELETE FROM website_listings WHERE yahoo_brand_id = ? AND auction_id = ?",
        changes.delete,
    )
    # a read can move an auction's end, and the clicks on it move with it, in the same transaction (RC-37c).
    # one that came back up to a day before the read is held again, because the auction is known to be open
    conn.executemany(
        "UPDATE website_clicks SET returns_at = ? WHERE auction_id = ? AND returns_at >= ?",
        [
            (
                _seconds_stamp(row.click_returns_at(), "returns_at"),
                row.auction_id,
                _seconds_stamp(datetime.fromisoformat(row.read_at) - timedelta(days=1), "read_at"),
            )
            for row in changes.save
        ],
    )
    # a listing keeps its first day for good, so one that returns later is not new again
    conn.executemany(
        "INSERT INTO website_first_added (auction_id, check_day) VALUES (?,?) "
        "ON CONFLICT (auction_id) DO NOTHING",
        [(row.auction_id, check_day) for row in changes.save],
    )
    _forget_unneeded(conn)


def _forget_unneeded(conn) -> None:
    """Delete what only belonged to listings that are gone. website_sold is never cleaned up."""
    # a seller is forgotten with their last listing, in the same transaction, so no name is left behind (RC-34d)
    conn.execute(
        "DELETE FROM website_sellers WHERE seller_id NOT IN "
        "(SELECT seller_id FROM website_listings WHERE seller_id IS NOT NULL)"
    )
    # so is a size, with the listing's last row; a second brand's row keeps it (RC-34e)
    conn.execute("DELETE FROM website_sizes WHERE auction_id NOT IN (SELECT auction_id FROM website_listings)")


def save_website_check(check_day: str, next_update_at: datetime, problem: str | None, plan) -> None:
    """
    Store what one daily check found for the website (RC-34a), in one transaction.
    plan gets (brand ID, auction ID, end time, address, page_tries) for every stored row and returns the rows to save,
    mark missing, and delete (watch.website.plan_changes). It runs under the write lock,
    so the rows cannot change between reading them and changing them.
    problem is None when every brand worked, which takes an earlier failure line away.
    """
    allowed_at = _aware_utc(next_update_at, "next_update_at").isoformat()

    with closing(get_connection()) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            _apply_website_changes(conn, plan, check_day)
            # first_check_day is written once
            updated = conn.execute(
                "UPDATE website_state SET check_day = ?, next_update_at = ?, problem = ? WHERE id = 1",
                (check_day, allowed_at, problem),
            ).rowcount
            if not updated:
                conn.execute(
                    "INSERT INTO website_state (id, first_check_day, check_day, next_update_at, problem) "
                    "VALUES (1,?,?,?,?)",
                    (check_day, check_day, allowed_at, problem),
                )
            conn.commit()
        except BaseException:
            if conn.in_transaction:
                conn.rollback()
            raise


def delay_website_update(next_update_at: datetime, problem: str | None = None) -> None:
    """
    No brand could be read by a daily check: move the next allowed update and set the failure line.
    Without a problem the line stays. Does nothing before the first check.
    """
    allowed_at = _aware_utc(next_update_at, "next_update_at").isoformat()
    with closing(get_connection()) as conn:
        conn.execute(
            "UPDATE website_state SET next_update_at = ?, problem = COALESCE(?, problem) WHERE id = 1",
            (allowed_at, problem),
        )
        conn.commit()


def get_website_state() -> dict | None:
    """The one row that says when an update may start and what failed (RC-34c), or None before the first check."""
    with closing(get_read_only_connection()) as conn:
        row = conn.execute("SELECT next_update_at, problem FROM website_state WHERE id = 1").fetchone()
    return None if row is None else dict(row)


def set_website_update(next_update_at: datetime, problem: str | None) -> None:
    """A price update has ended (RC-34c): store when the next may start and the failure line."""
    allowed_at = _aware_utc(next_update_at, "next_update_at").isoformat()
    with closing(get_connection()) as conn:
        conn.execute(
            "UPDATE website_state SET next_update_at = ?, problem = ? WHERE id = 1", (allowed_at, problem)
        )
        conn.commit()


def start_website_update(next_update_at: datetime) -> None:
    """
    Store the next allowed time before an update asks Yahoo for anything (RC-34c).
    The failure line stays as it is until the update ends.
    """
    allowed_at = _aware_utc(next_update_at, "next_update_at").isoformat()
    with closing(get_connection()) as conn:
        conn.execute("UPDATE website_state SET next_update_at = ? WHERE id = 1", (allowed_at,))
        conn.commit()


def save_website_brand(plan) -> None:
    """One brand of a price update (RC-34c). A new listing belongs to the latest daily check."""
    with closing(get_connection()) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            (check_day,) = conn.execute("SELECT check_day FROM website_state WHERE id = 1").fetchone()
            _apply_website_changes(conn, plan, check_day)
            conn.commit()
        except BaseException:
            if conn.in_transaction:
                conn.rollback()
            raise


def get_website_rows() -> list[dict]:
    """
    Every stored website row, with the day it was first added and the latest check's days (RC-34b).
    One statement, so the daily job's save cannot land between the rows and their labels.
    The connection is closed before this returns, because an open read can block that save.
    """
    with closing(get_read_only_connection()) as conn:
        rows = conn.execute(
            "SELECT l.yahoo_brand_id, l.auction_id, l.url, l.title, l.price_yen, l.image_url, l.end_time, l.seller_id, "
            "l.seller_rating, l.read_at, l.missing, l.bid_count, f.check_day AS added_day, s.first_check_day, s.check_day, "
            "w.name AS seller_name, w.review_count, z.size AS page_size, z.read_at AS size_read_at, l.page_tries "
            "FROM website_listings l "
            "LEFT JOIN website_sellers w ON w.seller_id = l.seller_id "
            "LEFT JOIN website_first_added f ON f.auction_id = l.auction_id "
            "LEFT JOIN website_sizes z ON z.auction_id = l.auction_id "
            "LEFT JOIN website_state s ON s.id = 1"
        ).fetchall()
    return [dict(row) for row in rows]


# what the sold page shows of a sale; fixed text, never from outside
_SOLD_PAGE_COLUMNS = (
    "auction_id, yahoo_brand_id, brand_name, title, image_url, price_yen, bid_count, sold_at, page_size"
)


def get_sold_page(
    brand_id: str | None, order: str, offset: int, limit: int, *, most_wanted
) -> tuple[list[dict], dict]:
    """
    One page of sales in the chosen order, and brand ID -> (name, number of sales) of every brand (RC-35b).

    brand_id None is every brand. order is a choice of the sold page's menu; most_wanted is the rule for "wanted"
    (watch.website.most_wanted). Every order sorts all of the brand's sales before the page is cut.
    It all comes from one read, so a sale stored meanwhile cannot make the parts disagree.
    The connection is closed before this returns, because an open read can block a save.
    """
    with closing(get_read_only_connection()) as conn:
        conn.execute("BEGIN")  # without it, each SELECT would see the database of its own moment
        if order == "wanted":
            # the rule ranks every sale against the others, so it gets them all, but only the columns it needs.
            # they come latest first, which is how it leaves equal ones
            every = conn.execute(
                "SELECT auction_id, price_yen, bid_count FROM website_sold WHERE ? IS NULL OR yahoo_brand_id = ? "
                "ORDER BY sold_at DESC, auction_id",
                (brand_id, brand_id),
            ).fetchall()
            rows = [
                conn.execute(
                    f"SELECT {_SOLD_PAGE_COLUMNS} FROM website_sold WHERE auction_id = ?",
                    (row["auction_id"],),
                ).fetchone()
                for row in most_wanted(every)[offset:offset + limit]
            ]
        else:
            # the orders are fixed here and the value only picks one. "recent" picks none, so the time decides
            rows = conn.execute(
                f"SELECT {_SOLD_PAGE_COLUMNS} FROM website_sold WHERE ? IS NULL OR yahoo_brand_id = ? "
                "ORDER BY CASE ? WHEN 'highest' THEN -price_yen WHEN 'lowest' THEN price_yen "
                "WHEN 'most' THEN -bid_count WHEN 'fewest' THEN bid_count END, sold_at DESC, auction_id "
                "LIMIT ? OFFSET ?",
                (brand_id, brand_id, order, limit, offset),
            ).fetchall()
        # with one MAX, SQLite takes brand_name from that row, so a renamed brand shows its latest name
        counts = conn.execute(
            "SELECT yahoo_brand_id, brand_name, COUNT(*) AS sales, MAX(sold_at) FROM website_sold GROUP BY yahoo_brand_id"
        ).fetchall()
    return (
        [dict(row) for row in rows],
        {row["yahoo_brand_id"]: (row["brand_name"], row["sales"]) for row in counts},
    )


def get_website_seller_rows() -> list[dict]:
    """Every listing with a seller ID, and when that seller was last looked up, or None (RC-34d)."""
    with closing(get_read_only_connection()) as conn:
        rows = conn.execute(
            "SELECT l.seller_id, l.url, l.end_time, l.missing, w.read_at "
            "FROM website_listings l "
            "LEFT JOIN website_sellers w ON w.seller_id = l.seller_id "
            "WHERE l.seller_id IS NOT NULL"
        ).fetchall()
    return [dict(row) for row in rows]


def save_website_seller(seller_id: str, name: str, review_count: int, read_at: datetime) -> None:
    """Add or replace one seller's username and number of reviews (RC-34d)."""
    stamp = _aware_utc(read_at, "read_at").isoformat()
    with closing(get_connection()) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO website_sellers (seller_id, name, review_count, read_at) VALUES (?,?,?,?)",
            (seller_id, name, review_count, stamp),
        )
        conn.commit()


def save_website_size(auction_id: str, size: str | None, read_at: datetime) -> None:
    """
    Store what one auction's page said about its size (RC-34e). None: read, but no size found.

    None never replaces a stored size: a later read that finds nothing says less than the one that found it.
    The rule is in the statement, so no caller can get it wrong.
    """
    stamp = _aware_utc(read_at, "read_at").isoformat()
    with closing(get_connection()) as conn:
        conn.execute(
            "INSERT INTO website_sizes (auction_id, size, read_at) VALUES (?,?,?) "
            "ON CONFLICT (auction_id) DO UPDATE SET size = excluded.size, read_at = excluded.read_at "
            "WHERE excluded.size IS NOT NULL",
            (auction_id, size, stamp),
        )
        conn.commit()


def _delete_auction(conn, auction_id: str) -> None:
    """
    Every brand's row of one auction, with its size and an unneeded seller. The caller holds the write lock.

    The auction is over, so every click on it comes back now (RC-37c).
    """
    conn.execute("DELETE FROM website_listings WHERE auction_id = ?", (auction_id,))
    conn.execute("DELETE FROM website_clicks WHERE auction_id = ?", (auction_id,))
    _forget_unneeded(conn)


def save_website_sold(
    *, auction_id: str, yahoo_brand_id: str, brand_name: str, title: str, image_url: str | None,
    price_yen: int, bid_count: int, sold_at: datetime, planned_end_at: str | None, read_at: datetime,
) -> None:
    """
    Store one sale and delete the auction's rows, in one transaction (RC-35).

    A second reading of the same auction replaces the sale. The size is the one that an auction page gave,
    tonight or earlier; it is copied before its row is deleted.
    """
    sold_stamp = _aware_utc(sold_at, "sold_at").replace(microsecond=0).isoformat()
    read_stamp = _aware_utc(read_at, "read_at").isoformat()
    with closing(get_connection()) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            # like website_sizes, a reading without a size does not take a stored one away
            conn.execute(
                "INSERT OR REPLACE INTO website_sold "
                "(auction_id, yahoo_brand_id, brand_name, title, image_url, price_yen, bid_count, sold_at, "
                "planned_end_at, page_size, read_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,COALESCE("
                "(SELECT size FROM website_sizes WHERE auction_id = ?), "
                "(SELECT page_size FROM website_sold WHERE auction_id = ?)),?)",
                (auction_id, yahoo_brand_id, brand_name, title, image_url, price_yen, bid_count, sold_stamp,
                 planned_end_at, auction_id, auction_id, read_stamp),
            )
            _delete_auction(conn, auction_id)
            conn.commit()
        except BaseException:
            if conn.in_transaction:
                conn.rollback()
            raise


def delete_website_listing(auction_id: str) -> None:
    """An auction that ended without a sale leaves the website (RC-35), in one transaction."""
    with closing(get_connection()) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            _delete_auction(conn, auction_id)
            conn.commit()
        except BaseException:
            if conn.in_transaction:
                conn.rollback()
            raise


def add_page_try(auction_id: str) -> None:
    """One more night on which this auction's page could not be used (RC-35)."""
    with closing(get_connection()) as conn:
        conn.execute("UPDATE website_listings SET page_tries = page_tries + 1 WHERE auction_id = ?", (auction_id,))
        conn.commit()


# ---- The website's accounts and sessions (RC-37a). Times are stored as UTC texts with whole seconds,
# so that comparing the texts compares the times.


def _seconds_stamp(value: datetime, label: str) -> str:
    return _aware_utc(value, label).isoformat(timespec="seconds")


@contextmanager
def _account_transaction():
    """One write transaction for the account tables: all of it is saved, or none of it."""
    with closing(get_connection()) as conn:
        # a DELETE only marks the space as free; this overwrites an address or a password hash in the file too
        conn.execute("PRAGMA secure_delete = ON")
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
            conn.commit()
        except BaseException:
            if conn.in_transaction:
                conn.rollback()
            raise


def get_website_user(email: str) -> dict | None:
    """The account's id and password hash, read-only; the database is closed before the slow check starts."""
    with closing(get_read_only_connection()) as conn:
        row = conn.execute("SELECT id, password_hash FROM website_users WHERE email = ?", (email,)).fetchone()
    return None if row is None else dict(row)


def get_website_admin_flag(email: str) -> bool | None:
    """Whether the account with this email is an admin's, or None without an account (RC-38). It only reads."""
    with closing(get_read_only_connection()) as conn:
        row = conn.execute("SELECT is_admin FROM website_users WHERE email = ?", (email,)).fetchone()
    return None if row is None else bool(row["is_admin"])


def add_website_user(email: str, password_hash: str, *, is_admin: bool, link_key: bytes, created_at: datetime) -> None:
    """
    Make one account. An email that is already used raises sqlite3.IntegrityError.
    A request of the address, waiting or declined, is over then, and so are its open codes (RC-38).
    """
    stamp = _seconds_stamp(created_at, "created_at")
    with _account_transaction() as conn:
        conn.execute(
            "INSERT INTO website_users (email, password_hash, is_admin, link_key, created_at) VALUES (?,?,?,?,?)",
            (email, password_hash, int(is_admin), link_key, stamp),
        )
        # one address never has a request and an account together
        conn.execute("DELETE FROM website_requests WHERE email = ?", (email,))
        _end_website_codes(conn, email)


def set_website_password(email: str, password_hash: str) -> bool:
    """
    A new password ends every session of the account and every open code of its address (RC-38), in the same
    transaction. False without such an account.
    """
    with _account_transaction() as conn:
        changed = conn.execute(
            "UPDATE website_users SET password_hash = ? WHERE email = ?", (password_hash, email)
        ).rowcount
        conn.execute(
            "DELETE FROM website_sessions WHERE user_id IN (SELECT id FROM website_users WHERE email = ?)", (email,)
        )
        _end_website_codes(conn, email)
    return bool(changed)


def remove_website_user(email: str) -> bool:
    """
    Delete an account; its sessions and clicks go with it (ON DELETE CASCADE), and its address's open codes
    end (RC-38). False without such an account.
    """
    with _account_transaction() as conn:
        removed = conn.execute("DELETE FROM website_users WHERE email = ?", (email,)).rowcount
        _end_website_codes(conn, email)
    return bool(removed)


def add_website_session(
    token_hash: str, user_id: int, now: datetime, expires_at: datetime, *,
    password_hash: str, replaces: str | None = None,
) -> bool:
    """
    Store a new login, if password_hash, which the password was checked against, is still the account's.
    False when the password changed or the account was removed meanwhile; then nothing changes.
    In the same transaction, sessions that are over are deleted, and so is the one that the browser had
    before (replaces), which its new cookie overwrites.
    """
    now_stamp, expires_stamp = _seconds_stamp(now, "now"), _seconds_stamp(expires_at, "expires_at")
    with _account_transaction() as conn:
        stored = conn.execute(
            "INSERT INTO website_sessions (token_hash, user_id, expires_at) "
            "SELECT ?, id, ? FROM website_users WHERE id = ? AND password_hash = ?",
            (token_hash, expires_stamp, user_id, password_hash),
        ).rowcount
        if stored:
            # "token_hash = NULL" matches nothing, so a browser without an earlier session needs no other statement
            conn.execute("DELETE FROM website_sessions WHERE expires_at <= ? OR token_hash = ?", (now_stamp, replaces))
    return bool(stored)


def delete_website_session(token_hash: str) -> None:
    """Log one browser out."""
    with _account_transaction() as conn:
        conn.execute("DELETE FROM website_sessions WHERE token_hash = ?", (token_hash,))


def get_session_user(token_hash: str, now: datetime) -> dict | None:
    """
    Who holds this session: id, is_admin, and link_key, or None. It only reads, so visiting a page never
    writes, and the database is closed before this returns.
    """
    now_stamp = _seconds_stamp(now, "now")
    with closing(get_read_only_connection()) as conn:
        row = conn.execute(
            "SELECT u.id, u.is_admin, u.link_key FROM website_sessions s "
            "JOIN website_users u ON u.id = s.user_id WHERE s.token_hash = ? AND s.expires_at > ?",
            (token_hash, now_stamp),
        ).fetchone()
    return None if row is None else dict(row)


# ---- The clicks of normal users (RC-37c). A click is held while the current time is before returns_at.


def spend_click(user_id: int, auction_id: str, now: datetime, limit: int, *, returns_at) -> str:
    """
    Open one listing for a user: "opened", "none_left", or "gone" when it has left the page.

    returns_at(end_time, read_at, now) is the rule for when the click comes back, and gives None for a listing
    that has left the page. It is asked here, under the lock, so that a save cannot move the end in between.

    Counting and writing happen under one write lock (BEGIN IMMEDIATE), so two requests at the same moment
    cannot both take the last click. A listing that is already held costs nothing.
    """
    now_stamp = _seconds_stamp(now, "now")
    with _account_transaction() as conn:
        # rows that came back more than a day ago can never be held again, so they are of no more use
        conn.execute(
            "DELETE FROM website_clicks WHERE user_id = ? AND returns_at < ?",
            (user_id, _seconds_stamp(now - timedelta(days=1), "now")),
        )
        held = {
            row["auction_id"] for row in conn.execute(
                "SELECT auction_id FROM website_clicks WHERE user_id = ? AND returns_at > ?", (user_id, now_stamp)
            )
        }
        if auction_id in held:
            return "opened"
        rows = conn.execute(
            "SELECT end_time, read_at, missing FROM website_listings WHERE auction_id = ? ORDER BY rowid",
            (auction_id,),
        ).fetchall()
        if not rows:
            return "gone"
        # the row that the page shows: a brand that found it beats one that did not, then the later read
        row = sorted(rows, key=lambda row: (not row["missing"], datetime.fromisoformat(row["read_at"])))[-1]
        end = None if row["end_time"] is None else datetime.fromisoformat(row["end_time"])
        returns = returns_at(end, datetime.fromisoformat(row["read_at"]), now)
        if returns is None:
            return "gone"
        # times are stored in whole seconds, and a click must be held for at least the rest of this one
        returns_stamp = max(
            _seconds_stamp(returns, "returns_at"), _seconds_stamp(now + timedelta(seconds=1), "now")
        )
        if len(held) >= limit:
            return "none_left"
        # REPLACE, because a row of this listing whose click has come back may still be there
        conn.execute(
            "INSERT OR REPLACE INTO website_clicks (user_id, auction_id, opened_at, returns_at) VALUES (?,?,?,?)",
            (user_id, auction_id, now_stamp, returns_stamp),
        )
    return "opened"


def get_clicks(user_id: int, now: datetime) -> list[str]:
    """The auction IDs of the clicks that the user holds now. It only reads."""
    now_stamp = _seconds_stamp(now, "now")
    with closing(get_read_only_connection()) as conn:
        rows = conn.execute(
            "SELECT auction_id FROM website_clicks WHERE user_id = ? AND returns_at > ?", (user_id, now_stamp)
        ).fetchall()
    return [row["auction_id"] for row in rows]


# ---- Codes by email and requests for an account (RC-38). The caller gives the time, and every read checks
# the age itself, so that a late cleanup never keeps a code or request alive.

CODE_LIFETIME = timedelta(minutes=15)
CODE_WRONG_TRIES = 5
# how many codes can be asked for within ASK_WINDOW, for one address and for everybody
ASK_WINDOW = timedelta(hours=24)
ASKS_PER_ADDRESS = 5
ASKS_IN_ALL = 40
# a request, and the memory of a declined one, is deleted after this
REQUEST_LIFETIME = timedelta(days=30)


def add_website_code(
    token_hash: str, purpose: str, email: str, code_hash: str, now: datetime, *, replaces: str | None = None,
) -> bool:
    """
    Store one ask for a code, and end the code that the browser had before (replaces, a token_hash).
    False, with nothing changed, when the address or everybody has asked too often.
    """
    now_stamp, since = _seconds_stamp(now, "now"), _seconds_stamp(now - ASK_WINDOW, "now")
    # counting and writing under one write lock, so that asks at the same moment cannot pass the limit together
    with _account_transaction() as conn:
        for_address, in_all = conn.execute(
            "SELECT COUNT(CASE WHEN email = ? THEN 1 END), COUNT(*) FROM website_codes WHERE asked_at > ?",
            (email, since),
        ).fetchone()
        if for_address >= ASKS_PER_ADDRESS or in_all >= ASKS_IN_ALL:
            return False
        # the row stays, so that a replaced code still counts as an ask. "token_hash = NULL" matches nothing
        conn.execute("UPDATE website_codes SET code_hash = NULL WHERE token_hash = ?", (replaces,))
        conn.execute(
            "INSERT INTO website_codes (token_hash, purpose, email, code_hash, asked_at) VALUES (?,?,?,?,?)",
            (token_hash, purpose, email, code_hash, now_stamp),
        )
    return True


def try_website_code(token_hash: str, purpose: str, code_hash: str, now: datetime) -> str:
    """
    One try of the browser's code: "right", "wrong", or "over" (none, used, replaced, too old, too often tried).
    It does not use the code up.
    """
    since = _seconds_stamp(now - CODE_LIFETIME, "now")
    with _account_transaction() as conn:
        row = conn.execute(
            "SELECT code_hash FROM website_codes WHERE token_hash = ? AND purpose = ? "
            "AND code_hash IS NOT NULL AND asked_at > ? AND tries < ?",
            (token_hash, purpose, since, CODE_WRONG_TRIES),
        ).fetchone()
        if row is None:
            return "over"
        # counted before the comparison, under the write lock, so that many tries at once cannot make more
        conn.execute("UPDATE website_codes SET tries = tries + 1 WHERE token_hash = ?", (token_hash,))
        # takes the same time wherever the first difference is
        right = hmac.compare_digest(row["code_hash"], code_hash)
    return "right" if right else "wrong"


def website_code_is_open(token_hash: str) -> bool:
    """Whether this ask still has its code: not used, replaced, or ended (RC-38). Its age is not looked at."""
    with closing(get_read_only_connection()) as conn:
        row = conn.execute(
            "SELECT 1 FROM website_codes WHERE token_hash = ? AND code_hash IS NOT NULL", (token_hash,)
        ).fetchone()
    return row is not None


def _end_website_codes(conn, email: str) -> None:
    """No code of this address works any more. The rows stay, so that they still count as asks."""
    conn.execute("UPDATE website_codes SET code_hash = NULL WHERE email = ?", (email,))


def finish_forgot(token_hash: str, code_hash: str, password_hash: str, now: datetime) -> str | None:
    """
    Set the new password of the browser's code, log the account out everywhere, and end every code of its
    address: all in one transaction. Returns the address, or None with nothing changed when the code is over
    or the address has no normal account. An admin's password is never changed by email.
    """
    since = _seconds_stamp(now - CODE_LIFETIME, "now")
    with _account_transaction() as conn:
        # looked at again, because the code may have been used or replaced while scrypt ran.
        # "<=", because the try that found the code right may have been the 5th one
        row = conn.execute(
            "SELECT email, code_hash FROM website_codes WHERE token_hash = ? AND purpose = 'forgot' "
            "AND code_hash IS NOT NULL AND asked_at > ? AND tries <= ?",
            (token_hash, since, CODE_WRONG_TRIES),
        ).fetchone()
        if row is None or not hmac.compare_digest(row["code_hash"], code_hash):
            return None
        changed = conn.execute(
            "UPDATE website_users SET password_hash = ? WHERE email = ? AND is_admin = 0",
            (password_hash, row["email"]),
        ).rowcount
        if not changed:
            return None
        conn.execute(
            "DELETE FROM website_sessions WHERE user_id IN (SELECT id FROM website_users WHERE email = ?)",
            (row["email"],),
        )
        _end_website_codes(conn, row["email"])
    return row["email"]


def _waiting_since(now: datetime) -> str:
    """A request asked, or declined, at or before this is over, whether the cleanup has deleted it or not."""
    return _seconds_stamp(now - REQUEST_LIFETIME, "now")


def finish_create(
    token_hash: str, code_hash: str, password_hash: str, request_key: str, now: datetime,
) -> tuple[str, bool] | None:
    """
    End the browser's code and store the request for an account, in one transaction (RC-38d). Returns the
    address and whether the request is new, or None with nothing changed when the code is over, or the address
    has an account or was declined less than 30 days ago.
    A waiting request gets the new password and time, and keeps its reference, so the admin's open page still
    works for it. A new one gets request_key.
    """
    now_stamp = _seconds_stamp(now, "now")
    since = _seconds_stamp(now - CODE_LIFETIME, "now")
    with _account_transaction() as conn:
        # as in finish_forgot(): looked at again, and "<=" because of the 5th try
        row = conn.execute(
            "SELECT email, code_hash FROM website_codes WHERE token_hash = ? AND purpose = 'create' "
            "AND code_hash IS NOT NULL AND asked_at > ? AND tries <= ?",
            (token_hash, since, CODE_WRONG_TRIES),
        ).fetchone()
        if row is None or not hmac.compare_digest(row["code_hash"], code_hash):
            return None
        address = row["email"]
        # both may have happened since the code was sent, so the address is looked at again as well
        if conn.execute("SELECT 1 FROM website_users WHERE email = ?", (address,)).fetchone() is not None:
            return None
        request = conn.execute(
            "SELECT asked_at, declined_at FROM website_requests WHERE email = ?", (address,)
        ).fetchone()
        waiting = False
        if request is not None:
            cutoff = _waiting_since(now)
            if request["declined_at"] is None:
                waiting = request["asked_at"] > cutoff
            elif request["declined_at"] > cutoff:
                return None
        if waiting:
            conn.execute(
                "UPDATE website_requests SET password_hash = ?, asked_at = ? WHERE email = ?",
                (password_hash, now_stamp, address),
            )
        else:
            # a row that the cleanup has not deleted yet counts as none
            conn.execute("DELETE FROM website_requests WHERE email = ?", (address,))
            conn.execute(
                "INSERT INTO website_requests (request_key, email, password_hash, asked_at) VALUES (?,?,?,?)",
                (request_key, address, password_hash, now_stamp),
            )
        # only the browser's own code: ending the others too would let one show that a request was made
        conn.execute("UPDATE website_codes SET code_hash = NULL WHERE token_hash = ?", (token_hash,))
    return address, not waiting


def website_request_is_declined(email: str, now: datetime) -> bool:
    """Whether the admin declined this address less than 30 days ago (RC-38d). It only reads."""
    with closing(get_read_only_connection()) as conn:
        row = conn.execute(
            "SELECT 1 FROM website_requests WHERE email = ? AND declined_at > ?", (email, _waiting_since(now))
        ).fetchone()
    return row is not None


def get_website_requests(now: datetime) -> list[dict]:
    """The requests that wait for the admin, the oldest first, without their password hashes. It only reads."""
    with closing(get_read_only_connection()) as conn:
        rows = conn.execute(
            "SELECT request_key, email, asked_at FROM website_requests "
            "WHERE declined_at IS NULL AND asked_at > ? ORDER BY asked_at, email",
            (_waiting_since(now),),
        ).fetchall()
    return [dict(row) for row in rows]


def get_website_request_password(email: str, now: datetime) -> str | None:
    """The password hash of the address's waiting request, or None. For the login; it only reads."""
    with closing(get_read_only_connection()) as conn:
        row = conn.execute(
            "SELECT password_hash FROM website_requests WHERE email = ? AND declined_at IS NULL AND asked_at > ?",
            (email, _waiting_since(now)),
        ).fetchone()
    return None if row is None else row["password_hash"]


def _waiting_request(conn, request_key: str, now: datetime):
    """The request that can still be decided, or None. Read under the write lock, so it is decided only once."""
    return conn.execute(
        "SELECT email, password_hash FROM website_requests "
        "WHERE request_key = ? AND declined_at IS NULL AND asked_at > ?",
        (request_key, _waiting_since(now)),
    ).fetchone()


def approve_website_request(request_key: str, link_key: bytes, now: datetime) -> str | None:
    """
    Make the normal account of a waiting request and delete the request, in one transaction. Returns the
    address, or None with nothing changed when the request is no longer there.
    An address that already has an account raises sqlite3.IntegrityError, so no password is ever replaced.
    """
    created = _seconds_stamp(now, "now")
    with _account_transaction() as conn:
        row = _waiting_request(conn, request_key, now)
        if row is None:
            return None
        conn.execute(
            "INSERT INTO website_users (email, password_hash, is_admin, link_key, created_at) VALUES (?,?,0,?,?)",
            (row["email"], row["password_hash"], link_key, created),
        )
        conn.execute("DELETE FROM website_requests WHERE request_key = ?", (request_key,))
    # open codes of the address stay as they are: ending them would tell whoever asked for one that the admin has
    # just decided. so finish_create() looks at the address again
    return row["email"]


def decline_website_request(request_key: str, now: datetime) -> str | None:
    """
    Delete the password hash of a waiting request and keep its address, in one transaction. Returns the
    address, or None with nothing changed when the request is no longer there.
    """
    declined = _seconds_stamp(now, "now")
    with _account_transaction() as conn:
        row = _waiting_request(conn, request_key, now)
        if row is None:
            return None
        conn.execute(
            "UPDATE website_requests SET password_hash = NULL, declined_at = ? WHERE request_key = ?",
            (declined, request_key),
        )
    # its open codes stay, for the reason given in approve_website_request()
    return row["email"]


def clean_website_accounts(now: datetime) -> None:
    """Delete codes that no longer count as asks, and requests that are too old."""
    with _account_transaction() as conn:
        conn.execute("DELETE FROM website_codes WHERE asked_at <= ?", (_seconds_stamp(now - ASK_WINDOW, "now"),))
        # a declined address is kept 30 days from the decline, not from when it asked
        conn.execute(
            "DELETE FROM website_requests WHERE COALESCE(declined_at, asked_at) <= ?",
            (_seconds_stamp(now - REQUEST_LIFETIME, "now"),),
        )


def get_known_listing_urls(urls: Iterable[str]) -> set[str]:
    """Returns the subset of urls already stored in listings. Read-only: never writes or commits."""
    # consume the iterable once and de-duplicate it
    wanted = set(urls)
    if not wanted:
        # nothing to look up, so don't even open the database
        return set()
    with closing(get_connection()) as conn:
        # one indexed lookup per url (listings.url is UNIQUE); at most ~100 urls per run
        return {
            url for url in wanted
            if conn.execute("SELECT 1 FROM listings WHERE url = ?", (url,)).fetchone() is not None
        }


def update_last_seen_at(urls: Iterable[str], observed_at: datetime) -> int:
    """Refresh previously stored listings observed at a later UTC time."""
    if not isinstance(observed_at, datetime) or observed_at.utcoffset() != timedelta(0):
        raise ValueError("observed_at must be a UTC datetime")

    # Preserve page order while consuming a one-shot iterable and ignoring repeated URLs.
    unique_urls = dict.fromkeys(urls)
    if not unique_urls:
        return 0

    timestamp = observed_at.isoformat()
    with closing(get_connection()) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            changed = 0
            for url in unique_urls:
                cursor = conn.execute(
                    "UPDATE listings SET last_seen_at = ? "
                    "WHERE url = ? AND last_seen_at < ?",
                    (timestamp, url, timestamp),
                )
                changed += cursor.rowcount
            conn.commit()
            return changed
        except BaseException:
            if conn.in_transaction:
                conn.rollback()
            raise


def record_ebay_listing_prices(item_id, listings, observed_at=None) -> PoolResult:
    """Keep first asks permanently and update the current price from the full pool."""
    if isinstance(item_id, bool) or not isinstance(item_id, int) or item_id <= 0:
        raise ValueError("item_id must be a positive integer")

    if observed_at is None:
        timestamp = datetime.now(timezone.utc).isoformat()
    elif isinstance(observed_at, str):
        try:
            parsed = datetime.fromisoformat(observed_at)
        except ValueError as exc:
            raise ValueError("observed_at must be an ISO timestamp in UTC") from exc
        if parsed.utcoffset() != timedelta(0):
            raise ValueError("observed_at must include a UTC offset")
        timestamp = parsed.isoformat()
    else:
        raise ValueError("observed_at must be an ISO timestamp in UTC")

    validated = []
    try:
        for listing in listings:
            listing_id = listing.ebay_listing_id
            price = listing.price_usd
            if (
                not isinstance(listing_id, str)
                or not listing_id.strip()
                or listing_id != listing_id.strip()
                or not (
                    listing_id.startswith("legacy:") and bool(listing_id[7:])
                    or listing_id.startswith("rest:") and bool(listing_id[5:])
                )
            ):
                raise ValueError("listing ID must be a canonical eBay listing ID")
            if isinstance(price, bool) or not isinstance(price, (int, float)):
                raise ValueError("listing price must be a finite positive number")
            price = float(price)
            if not math.isfinite(price) or price <= 0:
                raise ValueError("listing price must be a finite positive number")
            validated.append((listing_id, price))
    except (AttributeError, TypeError, OverflowError) as exc:
        raise ValueError("listings must contain valid listing IDs and prices") from exc

    with closing(get_connection()) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            if conn.execute("SELECT 1 FROM items WHERE id = ?", (item_id,)).fetchone() is None:
                conn.commit()
                return PoolResult(False, 0, 0, 0, 0, 0, None, False)

            new_count = 0
            for listing_id, price in validated:
                cursor = conn.execute(
                    "INSERT INTO ebay_listing_prices "
                    "(item_id, ebay_listing_id, first_price_usd, first_seen_at) "
                    "VALUES (?, ?, ?, ?) ON CONFLICT(item_id, ebay_listing_id) DO NOTHING",
                    (item_id, listing_id, price, timestamp),
                )
                new_count += cursor.rowcount

            prices = [row[0] for row in conn.execute(
                "SELECT first_price_usd FROM ebay_listing_prices WHERE item_id = ? "
                "ORDER BY first_seen_at, ebay_listing_id",
                (item_id,),
            )]
            candidate_count = len(prices)
            if prices:
                median = statistics.median(prices)
                mad = statistics.median(abs(price - median) for price in prices)
                if mad == 0:
                    retained = [price for price in prices if price == median]
                else:
                    cutoff = 3.5 * 1.4826 * mad
                    retained = [
                        price for price in prices if abs(price - median) <= cutoff
                    ]
            else:
                retained = []

            retained_count = len(retained)
            outlier_count = candidate_count - retained_count
            mean_usd = statistics.mean(retained) if retained_count >= MIN_POOL_PRICES else None
            price_updated = False
            # A repeated or empty search is read-only for the current price.
            if new_count and mean_usd is not None:
                cursor = conn.execute(
                    "UPDATE items SET market_price_usd = ? WHERE id = ?",
                    (mean_usd, item_id),
                )
                price_updated = cursor.rowcount == 1

            conn.commit()
            return PoolResult(
                True, new_count, len(validated) - new_count, candidate_count,
                outlier_count, retained_count, mean_usd, price_updated,
            )
        except BaseException:
            if conn.in_transaction:
                conn.rollback()
            raise


def update_market_price(item_id, price):
    """
    Compatibility setter for direct callers; the eBay job uses the listing pool writer.
    Returns True if a row changed, False if no item has that id.
    """
    # checked before opening the database so a bad price never gets near it.
    # bool is a subclass of int in Python, so True would sneak through without the check.
    if (
        isinstance(price, bool)
        or not isinstance(price, (int, float))
        or not math.isfinite(price)
        or price <= 0
    ):
        raise ValueError(f"price must be a number greater than 0, got {price!r}")

    with closing(get_connection()) as conn:
        cursor = conn.execute(
            "UPDATE items SET market_price_usd = ? WHERE id = ?",
            (price,item_id)
        )
        conn.commit()
        changed = (cursor.rowcount == 1)
    return changed

def get_item_id(brand_name,item_name):
    """Returns the item's id (active or not), or None if the brand or item doesn't exist."""
    with closing(get_connection()) as conn:
        row = conn.execute(
            "SELECT items.id FROM items JOIN brands ON brands.id = items.brand_id "
            "WHERE brands.name = ? AND items.name = ?",
            (brand_name,item_name)
        ).fetchone()
    # no conn commit bc we are accessing only, not changing.
    return None if row is None else row["id"]

def get_market_price(brand_name,item_name):
    """
    Returns the effective price: the eBay price if it is usable, else the
    catalog's manual price, else None (also None for an unknown item).
    Never 0 or negative, so the deal math can't divide by zero.
    """
    item_id = get_item_id(brand_name,item_name)
    if item_id is None:
        return None
    with closing(get_connection()) as conn:
        row = conn.execute(
            "SELECT market_price_usd, manual_price_usd FROM items WHERE id = ?",
            (item_id,)
        ).fetchone()
    return _effective_price(row["market_price_usd"], row["manual_price_usd"])


def main(argv=None):
    # parse first so --help and bad arguments exit before any database file is created
    parser = argparse.ArgumentParser(
        description="Create the RainCheck database, or upgrade an existing one to the current schema."
    )
    parser.add_argument(
        "--seed",
        action="store_true",
        help="after creating the tables, seed brands, items, and keywords from catalog.json",
    )
    args = parser.parse_args(argv)

    # load .env here so RAINCHECK_DB_PATH set there is honored, like the other scripts
    load_dotenv()
    try:
        init_db()
        if args.seed:
            seed_from_catalog()
    except (CatalogError, SchemaVersionError) as e:
        # these are problems you can fix, so print a clean message instead of a traceback
        print(f"Error: {e}", file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
