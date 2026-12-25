-- Schema version 13 (PRAGMA user_version = 13).
-- This file always describes the LATEST version, and it is only used to create
-- a brand new database. An existing database is upgraded by MIGRATIONS in
-- db.py instead, because CREATE TABLE IF NOT EXISTS cannot add a column to a
-- table that already exists. Change both together.

CREATE TABLE IF NOT EXISTS brands (
    id              INTEGER PRIMARY KEY,
    name            TEXT NOT NULL UNIQUE,
    yahoo_brand_id  TEXT NOT NULL UNIQUE
);

-- items: one row per tracked item.
-- Two prices on purpose, each with exactly one writer:
--   manual_price_usd  = the fallback price typed in catalog.json (written only by seeding)
--   market_price_usd  = the eBay-derived price (written by the listing pool or compatibility setter)
-- so re-seeding can never overwrite an eBay price.
-- active = 0 means "removed from catalog.json"; we keep the row (instead of
-- deleting it) because other tables point at items.id.
CREATE TABLE IF NOT EXISTS items (
    id                INTEGER PRIMARY KEY,
    brand_id          INTEGER NOT NULL REFERENCES brands(id),
    name              TEXT NOT NULL,
    market_price_usd  REAL,
    search_query      TEXT,
    manual_price_usd  REAL CHECK (manual_price_usd IS NULL OR manual_price_usd > 0),
    active            INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    config_source     TEXT NOT NULL DEFAULT 'unclaimed' CHECK (config_source IN ('unclaimed', 'catalog', 'cli')),
    UNIQUE (brand_id, name)
);

-- item_keywords: the primary key (item_id, keyword) means a word can be an
-- include or an exclude for an item, never both (that item could never match).
CREATE TABLE IF NOT EXISTS item_keywords (
    item_id  INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    keyword  TEXT NOT NULL,
    kind     TEXT NOT NULL DEFAULT 'include' CHECK (kind IN ('include', 'exclude')),
    PRIMARY KEY (item_id, keyword)
);

CREATE TABLE IF NOT EXISTS listings (
    id               INTEGER PRIMARY KEY,
    brand_id         INTEGER NOT NULL REFERENCES brands(id),
    url              TEXT NOT NULL UNIQUE,
    title            TEXT NOT NULL,
    price_yen        INTEGER NOT NULL,
    image_url        TEXT,
    first_seen_at    TEXT NOT NULL,
    last_seen_at     TEXT NOT NULL,
    ended_at         TEXT,
    final_price_yen  INTEGER,
    is_fixed_price   INTEGER CHECK (is_fixed_price IN (0, 1)),
    buy_now_price_yen INTEGER CHECK (buy_now_price_yen IS NULL OR buy_now_price_yen > 0),
    scheduled_end_at TEXT
);

CREATE TABLE IF NOT EXISTS listing_matches (
    listing_id  INTEGER NOT NULL REFERENCES listings(id) ON DELETE CASCADE,
    item_id     INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    matched_at  TEXT NOT NULL,
    -- deal-time pricing of this pair, written once when the deal is recorded.
    -- all six are NULL (recorded before version 5, or by the single-pair API) or all six are set.
    -- deal_price_yen is the yen amount the discount used: for an auction_buy_now that is the
    -- buy-now price, while listings.price_yen holds the current bid.
    deal_kind              TEXT CHECK (deal_kind IS NULL OR deal_kind IN ('fixed_price', 'auction_buy_now', 'auction_watch')),
    deal_price_yen         INTEGER CHECK (deal_price_yen IS NULL OR deal_price_yen > 0),
    deal_market_price_usd  REAL CHECK (deal_market_price_usd IS NULL OR deal_market_price_usd > 0),
    deal_yen_to_usd        REAL CHECK (deal_yen_to_usd IS NULL OR deal_yen_to_usd > 0),
    deal_rate_is_fallback  INTEGER CHECK (deal_rate_is_fallback IS NULL OR deal_rate_is_fallback IN (0, 1)),
    -- last on purpose: its second CHECK mentions the other five, which must exist already
    -- (the migration adds the columns one by one in this same order)
    deal_discount_pct      REAL
        CHECK (deal_discount_pct IS NULL OR (deal_discount_pct > 0 AND deal_discount_pct < 100))
        CHECK ((deal_kind IS NULL AND deal_price_yen IS NULL AND deal_market_price_usd IS NULL
                AND deal_yen_to_usd IS NULL AND deal_rate_is_fallback IS NULL AND deal_discount_pct IS NULL)
            OR (deal_kind IS NOT NULL AND deal_price_yen IS NOT NULL AND deal_market_price_usd IS NOT NULL
                AND deal_yen_to_usd IS NOT NULL AND deal_rate_is_fallback IS NOT NULL
                AND deal_discount_pct IS NOT NULL)),
    PRIMARY KEY (listing_id, item_id)
);

CREATE INDEX IF NOT EXISTS idx_listings_brand_seen ON listings (brand_id, first_seen_at);
CREATE INDEX IF NOT EXISTS idx_matches_item        ON listing_matches (item_id);

-- One immutable first-seen asking price per eBay listing and tracked item.
CREATE TABLE IF NOT EXISTS ebay_listing_prices (
    item_id         INTEGER NOT NULL REFERENCES items(id),
    ebay_listing_id TEXT NOT NULL CHECK (length(ebay_listing_id) > 0),
    first_price_usd REAL NOT NULL CHECK (first_price_usd > 0),
    first_seen_at   TEXT NOT NULL,
    PRIMARY KEY (item_id, ebay_listing_id)
);

CREATE INDEX IF NOT EXISTS idx_ebay_listing_prices_item_seen
    ON ebay_listing_prices (item_id, first_seen_at);

-- watch_runs: one row per successful watch run (RC-24b2).
-- zero-bid listings are only counted here (D28); listings with bids get snapshot and gate rows.
-- no foreign key to brands: the watch config file, not the brands table, is the source of brands.
CREATE TABLE IF NOT EXISTS watch_runs (
    id                INTEGER PRIMARY KEY,
    yahoo_brand_id    TEXT NOT NULL CHECK (length(yahoo_brand_id) > 0 AND yahoo_brand_id NOT GLOB '*[^0-9]*'),
    config_sha256     TEXT NOT NULL CHECK (length(config_sha256) = 64 AND config_sha256 NOT GLOB '*[^0-9a-f]*'),
    started_at        TEXT NOT NULL,
    finished_at       TEXT NOT NULL CHECK (finished_at >= started_at),
    pages_fetched     INTEGER NOT NULL CHECK (pages_fetched >= 1),
    record_count      INTEGER NOT NULL CHECK (record_count >= 0),
    parsed_count      INTEGER NOT NULL CHECK (parsed_count >= 0),
    invalid_count     INTEGER NOT NULL CHECK (invalid_count >= 0),
    duplicate_count   INTEGER NOT NULL CHECK (duplicate_count >= 0),
    zero_bid_count    INTEGER NOT NULL CHECK (zero_bid_count >= 0),
    with_bids_count   INTEGER NOT NULL CHECK (with_bids_count >= 0),
    survivor_count    INTEGER NOT NULL CHECK (survivor_count >= 0),
    page_cap_reached  INTEGER NOT NULL CHECK (page_cap_reached IN (0, 1)),
    CHECK (record_count = parsed_count + invalid_count + duplicate_count),
    CHECK (parsed_count = zero_bid_count + with_bids_count),
    CHECK (survivor_count <= with_bids_count)
);

-- watch_run_listings: a snapshot of each listing with bids, per run (D39).
-- Training data for later text and image models, from passed and removed listings alike.
CREATE TABLE IF NOT EXISTS watch_run_listings (
    run_id            INTEGER NOT NULL REFERENCES watch_runs(id) ON DELETE CASCADE,
    auction_id        TEXT NOT NULL CHECK (length(auction_id) > 0 AND auction_id NOT GLOB '*[^A-Za-z0-9]*'),
    title             TEXT NOT NULL CHECK (length(trim(title)) > 0),
    bid_count         INTEGER NOT NULL CHECK (bid_count >= 1),
    price_yen         INTEGER NOT NULL CHECK (price_yen >= 1),
    leaf_category_id  INTEGER CHECK (leaf_category_id IS NULL OR typeof(leaf_category_id) = 'integer'),
    image_url         TEXT CHECK (image_url IS NULL OR length(trim(image_url)) > 0),
    PRIMARY KEY (run_id, auction_id)
);

-- watch_gate_results: one row per listing with bids, per shared gate, per run (D16, D24).
-- A gate that raised is stored as a failed row with error = 1 (D37).
CREATE TABLE IF NOT EXISTS watch_gate_results (
    run_id      INTEGER NOT NULL,
    auction_id  TEXT NOT NULL,
    gate        TEXT NOT NULL CHECK (length(gate) BETWEEN 1 AND 40 AND gate GLOB '[a-z]*' AND gate NOT GLOB '*[^a-z0-9_]*'),
    passed      INTEGER NOT NULL CHECK (passed IN (0, 1)),
    error       INTEGER NOT NULL CHECK (error IN (0, 1)),
    reason      TEXT NOT NULL CHECK (length(trim(reason)) > 0 AND length(reason) <= 80),
    PRIMARY KEY (run_id, auction_id, gate),
    FOREIGN KEY (run_id, auction_id) REFERENCES watch_run_listings(run_id, auction_id) ON DELETE CASCADE,
    CHECK (error = 0 OR passed = 0),
    CHECK ((error = 1) = (reason GLOB 'error: *'))
);

-- watch_emailed_listings: which listings the bids email already sent (RC-24c1).
-- One row per brand that had the listing in the email. The check before a send looks at every brand's rows,
-- so a listing is emailed once, whichever brand finds it (RC-28).
-- run_id names the run whose email carried the listing, so its bids and price then can be looked up.
-- No ON DELETE CASCADE on purpose: deleting an old run must fail loudly instead of erasing this memory.
CREATE TABLE IF NOT EXISTS watch_emailed_listings (
    yahoo_brand_id  TEXT NOT NULL CHECK (length(yahoo_brand_id) > 0 AND yahoo_brand_id NOT GLOB '*[^0-9]*'),
    auction_id      TEXT NOT NULL,
    run_id          INTEGER NOT NULL,
    emailed_at      TEXT NOT NULL,
    PRIMARY KEY (yahoo_brand_id, auction_id),
    FOREIGN KEY (run_id, auction_id) REFERENCES watch_run_listings(run_id, auction_id)
);

-- website_listings: what the local website shows (RC-34), one row per brand and listing.
-- A seller ID here is deleted with its row and never printed; website_sellers holds seller IDs too.
-- missing = 1 means the brand's latest good read did not find the listing.
CREATE TABLE IF NOT EXISTS website_listings (
    yahoo_brand_id  TEXT NOT NULL,
    auction_id      TEXT NOT NULL,
    url             TEXT NOT NULL,
    title           TEXT NOT NULL,
    price_yen       INTEGER NOT NULL CHECK (price_yen >= 1),
    image_url       TEXT,
    end_time        TEXT,
    seller_id       TEXT,
    seller_rating   TEXT,
    read_at         TEXT NOT NULL,
    missing         INTEGER NOT NULL DEFAULT 0 CHECK (missing IN (0, 1)),
    -- last, where the upgrade adds it; NULL until a read after the upgrade to version 9
    bid_count       INTEGER CHECK (bid_count IS NULL OR bid_count >= 0),
    -- last, where the upgrade to version 11 adds it: nights on which the auction's page could not be used.
    -- a read that finds the listing replaces the row, so it starts at 0 again (RC-35)
    page_tries      INTEGER NOT NULL DEFAULT 0 CHECK (page_tries >= 0),
    PRIMARY KEY (yahoo_brand_id, auction_id)
);

-- website_first_added: the daily check a listing first belonged to. Kept after the listing is gone.
CREATE TABLE IF NOT EXISTS website_first_added (
    auction_id  TEXT PRIMARY KEY NOT NULL,
    check_day   TEXT NOT NULL
);

-- website_state: one row, written by the first daily check. No update starts before that.
CREATE TABLE IF NOT EXISTS website_state (
    id               INTEGER PRIMARY KEY CHECK (id = 1),
    first_check_day  TEXT NOT NULL,
    check_day        TEXT NOT NULL,
    next_update_at   TEXT NOT NULL,
    problem          TEXT CHECK (problem IS NULL OR problem IN ('all', 'some', 'connection'))
);

-- website_sellers: names and review counts for the website (RC-34d). Seller IDs; never printed.
-- Filled by src/seller_lookup.py. A row is deleted with the seller's last row in website_listings.
CREATE TABLE IF NOT EXISTS website_sellers (
    seller_id     TEXT PRIMARY KEY NOT NULL,
    name          TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 100),
    review_count  INTEGER NOT NULL CHECK (review_count >= 0),
    read_at       TEXT NOT NULL
);

-- website_sizes: what an auction's page said about its size (RC-34e). NULL means read, but no size found.
-- A row is deleted with the listing's last row in website_listings.
CREATE TABLE IF NOT EXISTS website_sizes (
    auction_id  TEXT PRIMARY KEY NOT NULL,
    size        TEXT CHECK (size IS NULL OR length(size) BETWEEN 1 AND 30),
    read_at     TEXT NOT NULL
);

-- website_sold: every listing of the website that was sold (RC-35). Kept forever, and holds no seller.
-- It refers to no other table, because those are cleaned up and nothing may ever clean up this one.
-- sold_at is UTC with whole seconds, so that ordering the text orders the times.
CREATE TABLE IF NOT EXISTS website_sold (
    auction_id      TEXT PRIMARY KEY NOT NULL,
    yahoo_brand_id  TEXT NOT NULL,
    brand_name      TEXT NOT NULL,
    title           TEXT NOT NULL,
    image_url       TEXT,
    price_yen       INTEGER NOT NULL CHECK (price_yen >= 1),
    bid_count       INTEGER NOT NULL CHECK (bid_count >= 1),
    sold_at         TEXT NOT NULL,
    planned_end_at  TEXT,
    page_size       TEXT CHECK (page_size IS NULL OR length(page_size) BETWEEN 1 AND 30),
    read_at         TEXT NOT NULL
);

-- website_users: who may log in (RC-37). Emails and password hashes; never logged or printed.
-- link_key is secret: it makes the references that stand for auction IDs on a normal user's page.
CREATE TABLE IF NOT EXISTS website_users (
    id             INTEGER PRIMARY KEY,
    email          TEXT NOT NULL UNIQUE CHECK (length(email) BETWEEN 3 AND 254 AND email = lower(email)),
    password_hash  TEXT NOT NULL,
    is_admin       INTEGER NOT NULL DEFAULT 0 CHECK (is_admin IN (0, 1)),
    link_key       BLOB NOT NULL CHECK (typeof(link_key) = 'blob' AND length(link_key) = 32),
    created_at     TEXT NOT NULL
);

-- website_sessions: one row per logged-in browser. Only the SHA-256 of its token is stored.
CREATE TABLE IF NOT EXISTS website_sessions (
    token_hash  TEXT PRIMARY KEY NOT NULL CHECK (length(token_hash) = 64),
    user_id     INTEGER NOT NULL REFERENCES website_users(id) ON DELETE CASCADE,
    expires_at  TEXT NOT NULL
);

-- website_clicks: the listings a user has opened (RC-37c). A click is held until returns_at.
-- It does not refer to website_listings, because those rows can leave before the auction ends.
CREATE TABLE IF NOT EXISTS website_clicks (
    user_id     INTEGER NOT NULL REFERENCES website_users(id) ON DELETE CASCADE,
    auction_id  TEXT NOT NULL,
    opened_at   TEXT NOT NULL,
    returns_at  TEXT NOT NULL,
    PRIMARY KEY (user_id, auction_id)
);

-- website_codes: one row per ask for a 6-digit code (RC-38), kept 24 hours to count the asks.
-- code_hash is an HMAC with the browser's token as its key, and NULL once the code is used or replaced.
CREATE TABLE IF NOT EXISTS website_codes (
    token_hash  TEXT PRIMARY KEY NOT NULL CHECK (length(token_hash) = 64),
    purpose     TEXT NOT NULL CHECK (purpose IN ('create', 'forgot')),
    email       TEXT NOT NULL CHECK (length(email) BETWEEN 3 AND 254 AND email = lower(email)),
    code_hash   TEXT CHECK (code_hash IS NULL OR length(code_hash) = 64),
    tries       INTEGER NOT NULL DEFAULT 0 CHECK (tries >= 0),
    asked_at    TEXT NOT NULL
);

-- website_requests: proven addresses that wait for the admin, and declined ones for 30 days (RC-38).
CREATE TABLE IF NOT EXISTS website_requests (
    request_key    TEXT PRIMARY KEY NOT NULL CHECK (length(request_key) = 32),
    email          TEXT NOT NULL UNIQUE CHECK (length(email) BETWEEN 3 AND 254 AND email = lower(email)),
    password_hash  TEXT,
    asked_at       TEXT NOT NULL,
    declined_at    TEXT,
    CHECK ((password_hash IS NULL) = (declined_at IS NOT NULL))
);
