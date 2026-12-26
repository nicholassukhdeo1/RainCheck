# RainCheck Backlog

Prioritized list of features and fixes.
Each item goes through the feature workflow in `CLAUDE.md`: planner spec, user approval, tests, implementation, review, verification, user merge.

Items are ordered by dependency, not just value.
"Touches" lists shared files, because items touching the same shared files must run one at a time.

**Sizes:** S is under a day, M is one to three days, L is a multi-part feature that the planner should consider splitting.

---

## Phase 0: Foundation

These run first and one at a time, because everything else depends on them.

### RC-01: Test and configuration foundation

- **Size:** M
- **Depends on:** nothing
- **Touches:** `src/db.py`, `src/ebay_pricing.py`, `src/yahoo_scrape.py`, `src/sendemail.py`, new `tests/`
- **Why:** RainCheck has zero tests, and both data sources are live websites.
  Every later item needs a way to prove it works without hitting the internet, sending email, or touching the real database.
- **Scope:**
  - Add `pytest` and a `tests/` directory with a temporary-database fixture built from `src/schema.sql`.
  - Capture fixtures: a saved Yahoo results page and a recorded eBay search response.
  - Make the database path configurable through an environment variable, defaulting to the current location.
  - Resolve `catalog.json` relative to the source file instead of the current working directory.
  - Add a dry-run mode that prints the email instead of sending it.
  - Cover today's behavior with tests: seeding, `insert_listing` deduplication, `get_item_id`, `update_market_price`, and the eBay median with include and exclude keywords.
- **Resume angle:** Built a fixture-based test suite for a web-scraping and API pipeline, with isolated test databases and no network dependence.

### RC-02: Stop committing the database file

- **Size:** S
- **Depends on:** RC-01
- **Touches:** `.gitignore`, `README.md`
- **Why:** `src/raincheck.db` is tracked in git.
  A binary database that changes on every run bloats history and can leak scraped data into the public repo.
- **Scope:** Untrack the file without deleting the local copy, ignore `*.db`, and document how to rebuild it with `python3 db.py` and the seed step.
- **Resume angle:** Repository hygiene; small, but expected.

---

## Phase 1: Data model correctness

These change the schema, so they run one at a time.

### RC-03a: Item configuration in the database: schema, migration, upsert seeding

- **Size:** M
- **Depends on:** RC-01, RC-02
- **Touches:** `src/schema.sql`, `src/db.py`, `src/catalog.json`, `README.md`, tests
- **Why:** The database cannot store exclude keywords, seeding never propagates catalog edits, and the catalog price and eBay price overwrite each other in one column.
- **Scope:** Schema version 1 with a tested migration, validated upsert seeding, a read API for item configuration, the `pod shorts` data fix, and a backup-first upgrade of the user's database.
- **Resume angle:** Designed a versioned SQLite migration and an idempotent, validated configuration sync with clear data ownership.

### RC-03b: Both jobs read item configuration from the database

- **Size:** M
- **Depends on:** RC-03a
- **Touches:** `src/yahoo_scrape.py`, `src/ebay_pricing.py`, new `src/matching.py`, `README.md`, tests
- **Why:** After RC-03a the database holds the full configuration, but both jobs still read `catalog.json`, the Yahoo job ignores exclude keywords, and eBay is queried with the item name.
- **Scope:**
  - `yahoo_scrape.main()` and `ebay_pricing.refresh_market_prices()` iterate `db.get_tracked_items()` (active items only) and never call `load_catalog()`.
  - One shared `title_matches(title, keywords, exclude_keywords)` function used by both jobs: lowercase the title, any include keyword matches, no exclude keyword matches.
  - The Yahoo job applies exclude keywords and judges deals against `effective_price_usd`, skipping items without a usable price.
  - eBay queries use `search_query`, falling back to the item name when it is `NULL`.
  - `refresh_market_prices` skips an item whose eBay median is not a usable price (0 or below), because `update_market_price` now rejects it, so one item cannot stop the whole run.
  - Both jobs check the database schema before any network call (today `ebay_pricing.py` searches eBay before it first opens the database), and print a `SchemaVersionError` as a one-line `Error:` message with exit code 1 instead of a traceback (found in RC-03a verification).
  - `report_item_deals` takes a `TrackedItem`, so the brand lookup crash and the `KeyError` on missing `exclude_keywords` disappear.
  - Update the README "Usage" section: edit `catalog.json`, run `python3 src/db.py --seed`, then run the jobs.
- **Resume angle:** Refactored to a single source of truth, eliminating configuration drift between two data pipelines.

### RC-04: Record which item each listing matched

- **Size:** M
- **Depends on:** RC-03b
- **Touches:** `src/db.py`, `src/yahoo_scrape.py`
- **Why:** The `listing_matches` table has existed since the schema was written and has never been used.
- **Scope:** Write a `listing_matches` row whenever a listing matches an item.
  The planner must address an existing design decision: listings are currently stored only when they are deals, so that a listing whose price later drops still triggers an alert.
- **Resume angle:** Modeled a many-to-many relationship between scraped listings and tracked items.

### RC-05: Listing lifecycle tracking

- **Size:** M
- **Depends on:** RC-03b
- **Touches:** `src/db.py`, `src/yahoo_scrape.py`
- **Why:** `last_seen_at` is set once and never updated, and `ended_at` and `final_price_yen` are never written.
- **Scope:** Update `last_seen_at` when a listing is seen again.
  The planner should investigate whether ended auctions and final prices can be detected reliably, and propose that as a separate item if not.
- **Resume angle:** Tracked listing lifecycle over time with upserts.

### RC-06: Distinct listing price pool

- **Size:** M
- **Depends on:** RC-03b
- **Touches:** `src/schema.sql`, `src/db.py`, `src/ebay_pricing.py`
- **Why:** Each pricing run previously overwrote the last estimate and repeatedly counted listings that remained active across days.
- **Scope:** Store one immutable first-observed asking price per distinct eBay listing and item, then calculate the all-time MAD-filtered arithmetic mean from retained listing prices.
- **Resume angle:** Persistent listing-level evidence for a stable, all-time market price estimate.

---

## Phase 2: Pricing and scraping quality

These mostly touch different files, so some can run in parallel.
RC-07 and RC-08 both touch `src/yahoo_scrape.py` and must run one after the other.

### RC-07: Robust Yahoo parsing

- **Size:** M
- **Depends on:** RC-01
- **Touches:** `src/yahoo_scrape.py`, `tests/test_yahoo_scrape.py`, `tests/test_live_fixtures.py`, Yahoo test fixtures
- **Why:** Yahoo Auctions now serves a Next.js page, so the `Product__*` classes the scraper looks for no longer exist.
  The live job finds zero listings and still sends one empty email per item every run, so the breakage looks like "no deals".
  The old design also zipped four independent lists, so any mismatch paired a price with the wrong listing.
  The Yahoo request has no timeout or status check, and the same page is downloaded once per item.
- **Scope:** Parse the embedded `__NEXT_DATA__` JSON into one validated record per listing, skip and count malformed records, and build listing URLs from `auctionId` (including PayPay Flea Market items).
  Raise a clear error when the page layout drifts instead of silently finding nothing.
  Add a timeout and status check to the Yahoo request, fetch the page once per run, and use the canonical URL without the trailing slash.
  Test against a hand-written page, a malformed page, and the sanitized live page, and replace the RC-01 strict-xfail selector test.
- **Resume angle:** Rebuilt a scraper around a site's embedded JSON data after a front-end redesign, with schema validation and loud failure on layout drift.

### RC-08: Live exchange rate

- **Size:** S
- **Depends on:** RC-07
- **Touches:** `src/yahoo_scrape.py`
- **Why:** Yen to dollar conversion is hardcoded as `0.0062`, so every deal calculation drifts as the exchange rate moves.
- **Scope:** Fetch the current rate from a free source once per run, with a timeout and a documented fallback.
- **Resume angle:** Integrated a live currency feed with graceful fallback.

### RC-09: Statistically robust pricing

- **Size:** M
- **Depends on:** RC-01
- **Touches:** `src/ebay_pricing.py`
- **Why:** The market price is a raw median of whatever survives keyword filtering.
  A price can be set from only two or three listings, and outliers are filtered only by keywords.
- **Scope:** Require a minimum sample size before updating a price, trim outliers, and report the sample size used.
- **Resume angle:** Applied outlier filtering and minimum-sample thresholds to market price estimation.

### RC-10: Reliability and logging

- **Size:** M
- **Depends on:** RC-01, and best done after Phase 1
- **Touches:** `src/http_retry.py`, `src/ebay_pricing.py`, `src/yahoo_scrape.py`, `src/sendemail.py`, `src/db.py`, `README.md`, `AGENTS.md`, and `CLAUDE.md`
- **Why:** Production HTTP and SMTP calls already have explicit timeouts, but transient HTTP 429 and 5xx responses are not retried.
  Operational status still uses `print`, and one failing item can stop independent work.
- **Scope:** Add bounded status-only HTTP retries, use Python logging for operational status, isolate per-item failures, and record one emailed digest in a single transaction.
- **Resume angle:** Added fault tolerance and structured logging to an unattended data pipeline.

---

## Phase 3: AWS deployment

The resume centerpiece.
The project is locked to Region `us-east-2`.

### RC-11: Daily run on AWS Lambda

- **Size:** L (planner should split)
- **Depends on:** RC-01, RC-10
- **Touches:** new `infra/` or `template.yaml`, new handler module
- **Go/no-go first:** fetch the Yahoo results page from AWS CloudShell.
  If Yahoo blocks AWS addresses, stop and rethink before building anything.
- **Why:** Today nothing runs unless the user types a command on their Mac.
- **Scope:**
  - Add a Lambda handler that runs eBay pricing, then the Yahoo scrape.
  - Store the SQLite database in S3: download it to `/tmp`, run, and upload it back.
  - Move secrets to SSM Parameter Store.
  - Trigger the function daily with EventBridge Scheduler.
  - Define everything in an AWS SAM template.
- **Resume angle:** Deployed a serverless, scheduled data pipeline on AWS Lambda with EventBridge, S3, and SSM, defined as infrastructure as code.

### RC-12: Cost and failure alerts

- **Size:** S
- **Depends on:** RC-11
- **Touches:** SAM template
- **Why:** An unattended job that fails silently is worse than no job.
- **Scope:** Add a budget alert, plus a CloudWatch alarm that notifies the user when the Lambda function errors.
- **Resume angle:** Production monitoring and cost guardrails.

---

## Phase 4: Product

### RC-13: Multi-brand support

- **Size:** M
- **Depends on:** RC-03b
- **Touches:** `src/schema.sql`, `src/db.py`, `src/yahoo_scrape.py`
- **Why:** The Yahoo brand ID `103538` and the Rick Owens page URL are hardcoded, so RainCheck can only ever watch one brand.
- **Scope:** Store each brand's Yahoo ID in the database and build the search URL per brand.
- **Resume angle:** Generalized a single-brand scraper into a configurable multi-brand system.

### RC-14: Item management command line tool

- **Size:** M
- **Depends on:** RC-03a
- **Touches:** `src/setup.py` (replaced), `src/db.py`, `src/schema.sql`
- **Why:** `setup.py` hardcodes the brand, size, and Ramones keywords for every item you add, which is the root cause of the `pod shorts` bug.
  It also writes to `catalog.json` instead of the database.
  It hardcodes Ramones keywords for every item and writes `+` search queries, which seeding now rejects, so every item added through it needs hand edits before `python3 src/db.py --seed` (the jobs' `KeyError` on missing `exclude_keywords` is gone since RC-03b).
- **Scope:** Replace it with commands to add, list, update, and remove items, with real per-item keywords, writing to the database.
- **Resume angle:** Built a command line interface for managing tracked items.

### RC-15: Better deal emails

- **Size:** S
- **Depends on:** RC-01
- **Touches:** `src/sendemail.py`, `src/yahoo_scrape.py`, new `src/digest.py`, `src/db.py` (one read-only function), `tests/conftest.py`, `README.md`
- **Why:** Today every item sends its own email, even when there are no deals, which produces the empty emails seen during testing.
- **Scope:** Send one digest per run, skip sending when there are no new deals, and lay deals out as an HTML table with image, price, market price, and discount.
- **Resume angle:** Designed a daily digest notification.

### RC-16: Auction-aware deals

- **Size:** M
- **Depends on:** RC-07, and best paired with RC-05
- **Touches:** `src/schema.sql`, `src/db.py`, `src/yahoo_scrape.py`
- **Why:** RC-07 compares Yahoo's current price against the market price.
  For an auction that is the current bid, so a listing that starts at 1 yen looks like a huge deal even though it will end far higher.
- **Scope:** Store whether a listing is fixed price, its buy-now price, and its end time.
  Treat fixed-price and buy-now listings as real deals, and decide how to judge running auctions (for example, only near their end time).
- **Resume angle:** Modeled auction versus fixed-price listings to cut false-positive deal alerts.

### RC-17: Word-aware keyword matching

- **Size:** S
- **Depends on:** RC-03b
- **Touches:** `src/matching.py`, tests
- **Why:** Matching is plain substring matching, so the exclude keyword `low` also removes `yellow` and `follow`, and full-width Latin letters in Japanese titles (for example `ＲＡＭＯＮＥＳ`) never match ASCII keywords.
- **Scope:** Normalize titles and keywords with Unicode NFKC before lowercasing, and match Latin keywords on word boundaries while keeping substring matching for Japanese text, which has no spaces.
  Test against the live Yahoo and eBay fixtures to measure how many matches change.
- **Resume angle:** Improved precision of text matching across English and Japanese listing titles.

### RC-18: Auction completion and final-price capture

- **Size:** M, subject to source discovery
- **Depends on:** RC-05, RC-16
- **Touches:** `src/db.py`, `src/yahoo_scrape.py`; any schema change depends on the approved spec
- **Why:** RC-05 refreshes `last_seen_at` but deliberately leaves `ended_at` and `final_price_yen` empty.
  A listing missing from the newest active results may still be live, so absence cannot establish completion or its final price.
- **Scope:** First establish a reliable way to identify a stored auction in Yahoo's completed results, including auctions that end without a sale.
  If that is possible, record verified completion times and final prices.
  If it is not, document the limitation and do not infer completion from disappearance.
- **Resume angle:** Reconciled active and completed auction records without treating missing search results as evidence of a sale.

### RC-20: Auction time remaining in emails

- **Size:** S
- **Depends on:** RC-16, RC-19
- **Touches:** `src/digest.py`, `src/yahoo_scrape.py`, digest and Yahoo tests
- **Why:** Auction listings in the daily digest and one-time preview show a scheduled end time, but the recipient must calculate how long is left before bidding closes.
- **Scope:** Show the time remaining in days, hours, and minutes for every emailed auction, alongside its scheduled end time.
  Keep the countdown accurate as of email creation and handle missing or elapsed end times clearly.
- **Resume angle:** Added a readable auction countdown to deal emails.

### RC-21: Simple live keyword management

- **Size:** M, subject to planning the production concurrency and recovery procedure
- **Depends on:** RC-11, RC-14
- **Touches:** New `src/live_keywords.py`, `src/db.py`, `src/lambda_handler.py`, `template.yaml`, `README.md`, tests
- **Why:** Updating production keywords currently requires manual database downloads, backups, whole-list replacement, upload verification, and schedule handling.
  A routine change should not require reconstructing that procedure or retyping every existing keyword.
- **Scope:** List keywords and add or remove individual include or exclude terms through a reusable command.
  Use the named RainCheck AWS profile, validate account `510258803420` and region `us-east-2`, preserve other configuration and history, and automate fresh backups, safe production updates, upload verification, and restoration of the prior schedule state.
  Specify safe behavior for active jobs, concurrent edits, expired credentials, interrupted updates, and recovery without silently overwriting newer data.
  Preserve the existing matcher and storage architecture; the planner must identify any narrowly necessary runtime coordination changes and surface user decisions before implementation.
- **Resume angle:** Built a safe operator workflow for small production configuration changes with backups, concurrency protection, and verified recovery.

### RC-22: SQL reporting and data-quality commands

- **Size:** L (one spec, phased on one branch; see the spec's open question 5)
- **Depends on:** RC-16, RC-21 merged
- **Touches:** `src/schema.sql`, `src/db.py`, `src/yahoo_scrape.py`, new `src/reports.py`, new `src/sql/`, `README.md`, tests
- **Why:** Discounts and deal kinds are computed only in memory, so nothing can report deal quality, and auction watches are stored indistinguishably from deals.
  The user also wants to practice SQL on real RainCheck questions.
- **Scope:** Schema version 5 records each deal's kind, compared price, market price, exchange rate, fallback flag, and discount on `listing_matches`, with a backup-first production upgrade.
  A read-only `python3 src/reports.py` provides `report` (deals per brand), `trends` (recent eBay asking prices with change and rolling average), and `doctor` (data-quality checks), with text and JSON output.
  The agents write every query and the user reviews them (RC-22 spec, Amendment 1, which replaced the original plan for the user to write them by hand); at most one index is added, justified by EXPLAIN QUERY PLAN evidence.
- **Resume angle:** Designed an auditable deal-history schema and a read-only SQL reporting tool with window functions, data-quality checks, and evidence-based indexing.

### RC-23: LLM-assisted listing recognition

- **Size:** L (split into RC-23a, RC-23b, RC-23c; see the spec's proposed split)
- **Depends on:** RC-17, RC-21, RC-22 merged
- **Touches (RC-23a):** new `src/llm_client.py`, `src/listing_classifier.py`, `src/eval_matching.py`, `src/prompts/`, `eval/listing_match/`, `requirements-cli.txt`, `README.md`, tests
- **Why:** Keyword matching misses katakana spellings, misspellings, and model codes, and its false matches (laces, empty boxes, lookalikes) are only fixed after a bad deal is emailed.
- **Scope:** RC-23a adds an offline Claude classifier, constrained to choose one tracked item ID or none, plus an evaluation command that scores keyword-only and keyword-plus-LLM recognition against hand-labeled titles.
  RC-23b suggests keyword variants for the user to review, and RC-23c runs the classifier in production shadow mode with stored decisions (schema version 6).
  Letting LLM decisions affect the digest is a later item that requires the evaluation results.
  The user labels the eval set and writes the prompt; the agents write the plumbing.
- **Resume angle:** Built and evaluated a schema-constrained LLM classifier against a keyword baseline on hand-labeled data, measuring precision, recall, and F1 before any production use.

### RC-24: Watch pipeline (listing finding)

- **Size:** L (split into RC-24a, RC-24b, RC-24c1, RC-24c2, RC-24d, and RC-24e; see the spec's proposed split)
- **Depends on:** RC-23a merged
- **Touches (RC-24a):** new `src/watch/` package, new `src/watch_run.py`, `tests/fixtures/rc24/`, `requirements.txt` and `requirements-cli.txt` (Pydantic pins), `README.md`, tests
- **Touches (RC-24b):** two pull requests; see `docs/specs/RC-24b-shared-gates.md`
  - RC-24b1: new `config/watches.toml`, `src/watch/` (new `config.py`, `pipeline.py`, `review_page.py`, `keywords.py`, `review_latch.py`; `gates.py`), `src/watch_run.py`, `.gitignore` (the review folder and the failure marker), `README.md`, tests including `tests/conftest.py` and the RC-24a tests; `src/matching.py` stays untouched (D45)
  - RC-24b2: `src/schema.sql` and `src/db.py` (schema version 6), `src/watch_run.py`, `README.md`, tests including the RC-22 and RC-24a tests that hard-code schema version 5 or the read-only command
- **Touches (RC-24c1):** see docs/specs/RC-24c1-bids-email.md; src/schema.sql and src/db.py (schema version 7), new src/watch/bids_email.py, src/watch/review_latch.py, src/watch_run.py, src/local_runner.py, src/sendemail.py
- **Touches (RC-24c2):** four pull requests, no schema change (RC-24c2c adds one query to `src/db.py`); see `docs/specs/RC-24c2-types-and-skip-lists.md`; `config/watches.toml`, `src/watch/` (new `item_type.py`), `src/watch_run.py`, and later `eval/text_models/` and a new `requirements-watch.txt`
- **Touches (later pieces):** `src/lambda_handler.py`, `template.yaml`, and packaging (RC-24d), and the old deal modules (RC-24e)
- **Why:** On 2026-11-28 the user pivoted from deal finding to listing finding: find the right listings first, price them later.
  The deal decision is woven through `src/yahoo_scrape.py`, `src/digest.py`, and `src/lambda_handler.py`, so a rule like "more than 0 bids" or "not women's" has nowhere to go without touching pricing code.
- **Scope:** A new pipeline of swappable stages sharing one `Listing` record, built alongside the old deal path (strangler fig) so alerts never stop.
  Every run fetches a brand's most-bid Yahoo page, applies shared gates (bids above 0, not women's, negative keywords; a site-wide seller blocklist is deferred, D30), classifies each listing into a broad type bucket routed to a brand-plus-bucket watch, applies that watch's gates, and reports each survivor once per watch.
  RC-24a is a read-only walking skeleton that prints survivors and a funnel line; RC-24b adds shared gates, a watch config file, and gate reason recording; RC-24c1 emails each new survivor once, with report-once storage and a preview; RC-24c2 adds the type classifier, routing, and per-watch gates; RC-24d switches the daily Lambda to a container image running the watch pipeline; RC-24e parks the old pricing and deal code with its tests still running.
  eBay price tables and data are never touched.
- **Resume angle:** Refactored a monolithic scraper into a staged, testable pipeline with an incremental strangler-fig migration, per-gate funnel metrics, and a rule-plus-model classifier deployed as a container-image Lambda.

### RC-25: Local daily runner on macOS

- **Size:** M
- **Depends on:** RC-24b merged
- **Touches:** new `src/local_runner.py`, `src/yahoo_scrape.py` (exit code 4 after a sent digest only), `.env.example`, `README.md`, `docs/usage.md`, `AGENTS.md`, `CLAUDE.md`, tests; `src/schema.sql`, `src/db.py`, and `src/catalog.json` are untouched
- **Why:** The AWS account is suspended, so the daily Lambda does not run, and the watch pipeline has never had a scheduler.
  The jobs need a daily run on the Mac that survives sleep and shutdown, retries failures, never resends the deal digest, and tells the user about every problem.
- **Scope:** A runner started by macOS launchd at login and at the top of every hour.
  A day's window opens at 09:00 JST (19:00 EST, 20:00 EDT) and closes at the Mac's local midnight, with no catch-up of a missed evening.
  It runs the eBay refresh, the deal digest, and one watch run per configured brand as child processes, records a completion stamp per job per day, retries failed jobs hourly, and emails every failure.
  A file lock prevents overlapping runs, and `RAINCHECK_LOCAL_JOBS` switches the deal jobs off when AWS returns.
  The deal job exits 4 when it fails after sending its digest, which the runner treats as done for the day.
  Stopping the runner stops its job, and a reserved file next to the deal stamp keeps a full disk from causing a resend.
  Install refuses to run from a privacy-protected folder such as `~/Desktop`; the README documents moving the checkout.
- **Resume angle:** Built a sleep-tolerant local job scheduler on macOS launchd with per-job idempotent completion stamps, a crash-safe file lock, and failure notification, without any new dependencies.

### RC-26: One daily email for every brand

- **Size:** S
- **Depends on:** RC-24c1 and RC-25 merged
- **Touches:** see docs/specs/RC-26-one-daily-email.md; `src/watch_run.py`, `src/watch/bids_email.py`, `src/db.py` (no schema change), `src/local_runner.py`, `README.md`, `docs/usage.md`, tests
- **Why:** The runner sent one email per brand, so four brands meant four emails a day, and about 30 are planned.
- **Scope:** `watch_run.py --all-brands` checks every brand and sends one email, most bids first, with the brand on each row.
  A brand that cannot be checked is named in the email and does not hold up the others.

### RC-27: Search a brand's name across all of Yahoo

- **Size:** S
- **Depends on:** RC-26 merged
- **Touches:** see docs/specs/RC-27-name-search.md; `src/watch/yahoo_source.py`, `src/watch/config.py`, `src/watch_run.py`, `src/watch/bids_email.py`, `src/local_runner.py`, `config/watches.toml`, `README.md`, tests (no schema change)
- **Why:** Many sellers do not tag a listing with its brand, and the brand page covers only the Fashion section.
- **Scope:** An optional `name_search` per brand adds a whole-site search to the brand page's listings; Visvim is the first.
  Still open: how to skip whole sections of unrelated items, which is needed before a brand such as Undercover gets one.

### RC-28: Several name searches per brand, and each listing once

- **Size:** S
- **Depends on:** RC-27 merged
- **Touches:** see docs/specs/RC-28-several-searches.md; `src/watch/yahoo_source.py`, `src/watch/config.py`, `src/watch/bids_email.py`, `src/watch_run.py`, `src/db.py` (no schema change), `src/local_runner.py`, `config/watches.toml`, `README.md`, tests
- **Why:** Sellers write Rick Owens in English, in Japanese, or only as DRKSHDW, and one listing can match several brands.
- **Scope:** `name_searches` is a list per brand, and a listing that several brands find has one row in the email and is emailed once.

### RC-29: A loose filter for name searches

- **Size:** S
- **Depends on:** RC-28 merged
- **Touches:** see docs/specs/RC-29-name-filter.md; `src/watch/`, `src/watch_run.py`, `config/watches.toml`, `README.md`, tests (no schema change)
- **Why:** The searches find many real listings without the brand's tag, but also car parts and vouchers that share a word with the brand.
- **Scope:** A listing without the brand's Yahoo tag must be in a clothing section and name the brand in its title; name searches are on for every brand.

### RC-30: Watch Chrome Hearts under Nick's own rule

- **Size:** M, in three pull requests (RC-30a, RC-30b, RC-30c)
- **Depends on:** RC-29 merged
- **Touches:** see docs/specs/RC-30-chrome-hearts.md; `src/watch/`, `src/watch_run.py`, new `src/seller_hash.py`, `src/brand_check.py`, `config/watches.toml`, `README.md`, tests (no schema change)
- **Why:** Chrome Hearts has many fakes with bids, so bids above 0 is not enough for it (D84).
- **Scope:** Only men's clothing, only above two price and bid limits, without five banned sellers, and with one trusted store that only needs a bid (D97, D98, D99).
  Seller lists are stored as hashes, because the repository is public.

### RC-31: Try a failed brand again an hour later

- **Size:** S
- **Depends on:** RC-26 merged; built after RC-30, which changes the same files
- **Touches:** see docs/specs/RC-31-retry-failed-brand.md; `src/watch_run.py`, `src/watch/bids_email.py`, `src/local_runner.py`, new `src/state_files.py`, `README.md`, tests (no schema change)
- **Why:** On 2026-12-22 one lost connection meant no Rick Owens for the day.
- **Scope:** The next hourly start checks only the failed brands, and the subject of its email says RETRY (D100).

### RC-32: Watch Supreme under Nick's two buckets

- **Size:** S
- **Depends on:** RC-30 merged, whose price and bid rules it uses
- **Touches:** `config/watches.toml`, `README.md`, tests (no code and no schema change); no spec, because it is configuration only and decided in D105 and D106
- **Why:** Supreme had 124 listings with bids on 2026-12-23, twice as many as the other seven brands send together, and most are cheap.
- **Scope:** Keep a Supreme listing at ¥25,250 or more with at least 1 bid, or over ¥20,000 with more than 20 bids (D105).
  Any seller who is not banned counts (D106).

### RC-33: Check prices again in an auction's last minutes

- **Size:** L, needs a spec and a price sample first
- **Depends on:** RC-32 and RC-34
- **Why:** Many auctions stay cheap until the last 10 minutes and then jump, for example from ¥10,000 to ¥40,000, so the daily check at 19:00 misses them.
- **Scope:** For brands like Supreme, keep watching a listing that fails only the price and bid rules, check its price again near its end, and alert when it passes.
  A bid near the end can extend the auction, so each check reads the end time again.
- **Decided:** a listing is watched once it has at least 1 bid, with its end time stored; under 10 minutes left, its price is checked every 5 minutes until it fits the rules or ends (D107).
  It is built after the website (D108).
- **Open questions:** whether the alert is for buying or for learning what is wanted, and how to find listings that get their first bid after the daily check (Notion, Design Decisions, Pending).

### RC-34: A bare website of everything still open

- **Size:** L, in three pull requests (RC-34a, RC-34b, RC-34c)
- **Depends on:** RC-32 merged; RC-33 waits for it (D108)
- **Touches:** see docs/specs/RC-34-website.md; `src/schema.sql`, `src/db.py`, `src/watch_run.py`, `src/local_runner.py`, new `src/watch/website.py` and `src/website_server.py`, tests
- **Why:** The email shows each listing once, and nothing shows what is still open now.
- **Scope:** A page on the user's Mac with each open listing's photo, price, countdown, and seller rating, whose prices update when it is opened (D109 to D116).
- **RC-34d:** bid counts, an order menu, and each seller's username and number of reviews, in two pull requests (`docs/specs/RC-34d-bids-order-sellers.md`).
  RC-34d1 is schema version 9, the bid count, and the menu; RC-34d2 is the seller lookup.
  RC-34d2 is merged in PR #75 and live on the Mac since 2026-12-23.
- **RC-34e:** a short English title and the size under each photo, in two pull requests (`docs/specs/RC-34e-short-titles-and-size.md`).
  RC-34e1, the short title and the size that the title gives, is merged in [PR #76](https://github.com/nicholassukhdeo1/RainCheck/pull/76).
  RC-34e2, sizes from auction pages inside the nightly lookup, is merged in PR #78 and live on the Mac since 2026-12-24, with schema version 10.

### RC-35: Sold listings with their final price

- **Size:** M, in two pull requests (RC-35a, RC-35b)
- **Depends on:** RC-34e2 merged
- **Touches:** see docs/specs/RC-35-sold-listings.md; `src/schema.sql`, `src/db.py`, `src/watch/website.py`, `src/watch/yahoo_source.py`, `src/seller_lookup.py`, `src/website_server.py`, tests
- **Why:** A sold listing disappears from Yahoo's lists, and RainCheck deleted its row without ever reading the final price.
- **Scope:** Every listing of the website that ends with a sale is kept forever with its final price, and shown on a page of its own (D123).
- **RC-35a:** ended listings wait for their page, the nightly lookup stores each sale, and it may open 60 pages a night instead of 40 (schema version 11).
  It is merged in PR #79 and live on the Mac since 2026-12-24.
- **RC-35b:** the sold page, its brand filter and order menu, and the link to it; both pages in lowercase (D124); no database upgrade.
  It is merged in PR #80 and live on the Mac since 2026-12-24.

### RC-36: Sizes from photos, with a model that we fine-tune

- **Size:** L, to be split by the planner
- **Status:** on hold, chosen on 2026-12-24 (D125, D126, D127); there is no spec yet
- **Waits for:** the end of CARC's maintenance, permission to use CARC for a personal project, and the AWS account.
  Steps 1 to 3 need none of them, but the user wants to start when everything is available.
- **Touches:** decided in the spec; probably `src/schema.sql`, `src/db.py`, `src/seller_lookup.py`, `src/watch/website.py`, `template.yaml`, and new code for the photos, the training, and the Lambda function
- **Why:** Some listings give no size in the title or on the page, but show it on a tag in a photo.
- **Measured on 2026-12-24:** 12 of the 92 open listings that should have a size had none, and the size was readable in the photos of 6 of them.
  Of the other 6, 3 were a charm, a snood, and a balaclava, and 3 showed no size.
  The Mac's built-in text reader found 3 of the 6 at the first try, and 4 after the photos were turned and enlarged.
  That is the score to beat.
- **The model:** one small open vision-language model that looks at a whole photo and answers with a size or "none".
  It was chosen over two tiny models (one finds the tag, one reads it) because RainCheck will support many brands and so many kinds of tags.
- **Where it runs:** CARC, the university's GPU cluster, trains it; the finished file goes to S3; AWS Lambda reads the new photos each night, without a GPU.
  CARC is not part of the nightly run.
  An EC2 machine with a GPU that shuts itself down is the fallback, only if tests show that Lambda is too slow or that a smaller file costs accuracy.

**Steps**

1. Build a test set of about 100 listings, with every answer checked by the user, and many photos without a size.
   Never train on them, and keep all photos of one listing on the same side.
2. Collect photos of a few hundred listings of all brands, including listings without bids, slowly over several days.
3. Let a bigger AI model label them, compare with the sizes that titles give, and let the user check the disagreements and a random sample.
4. Score two or three small models on the test set before any training, and start from the best one.
5. Fine-tune it on CARC with LoRA, which trains a small add-on instead of the whole model.
6. Score it on two numbers: how many sizes it finds, and how often it is wrong.
   Also leave one brand out of the training and test on it, to see how it does on a new brand.
7. Compare the full and the compressed model on the same test set, and compress only if the score holds.
8. Let it write its guesses to a log for a week or two before the website shows any.
   A size is shown only if it is a real size and the photos of the listing agree.

**Rules**

- A wrong size is worse than "size unknown".
- Photos, labels that name a listing, and seller data stay out of this repository, because it is public.
- Read Yahoo gently: one page at a time, 5 seconds apart, and never close to the daily check.
- For each new brand, test a small set of its photos first, and train again only if the score drops.

**Estimates, not measured:** a normal night has about 20 photos, which takes 3 to 22 minutes on Lambda, after the daily email is sent.
Lambda stops after 15 minutes, so a long night needs batches.
A training run takes 1 to 3 hours on one A100, plus the wait in CARC's queue.

**Still to decide or check in the spec:** the source of the photos (step 2) and the labeling (step 3), which the user has not confirmed one by one; which model; its license; current AWS prices and limits; and when the AWS credits expire.

### RC-37: A login page, and 3 clicks per user

- **Size:** L, in four pull requests (RC-37a, RC-37b, RC-37c1, RC-37c2)
- **Depends on:** RC-35b merged
- **Touches:** see docs/specs/RC-37-login-and-clicks.md; `src/schema.sql`, `src/db.py`, `src/website_server.py`, `src/watch/website.py`, new `src/website_accounts.py`, tests
- **Why:** The listings are great deals, and nobody should hog them to resell.
- **Scope:** A login, and at most 3 listings open at a time for each normal user; a click comes back when the auction ends (D128 to D138).
- **RC-37a:** accounts, the login page, and sessions of 30 days (schema version 12).
- **RC-37b:** the fades after a login.
- **RC-37c1:** normal accounts, the limit of 3, the references, and the hidden seller names and titles (merged).
- **RC-37c2:** the bouncing hand (merged).

### RC-38: Create an account, and forgot password

- **Size:** L, in four pull requests (RC-38a, RC-38b, RC-38c, RC-38d)
- **Depends on:** RC-37 merged
- **Touches:** see docs/specs/RC-38-create-account-and-forgot-password.md; `src/schema.sql`, `src/db.py`, `src/sendemail.py`, new `src/website_mail.py`, `src/website_accounts.py`, `src/website_server.py`, `src/watch/website.py`, tests
- **Why:** Before this, only a command on the Mac made accounts and changed passwords.
- **Scope:** Anybody can ask for an account, which the admin approves or declines on the website, and a user can set a new password with a 6-digit code that comes by email (D141 to D145).
- **RC-38a:** schema version 13, the address check, sending to a chosen address, the background sender, and storing and checking codes; the website looks the same (merged and live since 2026-12-25).
- **RC-38b:** `forgot password` (merged and live since 2026-12-25).
- **RC-38c:** the admin's page `/requests`, `approve` and `decline`, and the line for a person who is waiting (merged and live since 2026-12-25).
- **RC-38d:** `create account` (in its pull request).
