# RC-24: Watch pipeline (listing finding)

**Status:** Draft (RC-24a is fully specified; RC-24b through RC-24e are outlines and each needs its own spec and approval)
**Backlog item:** RC-24 in `docs/BACKLOG.md`, split into RC-24a, RC-24b, RC-24c, RC-24d, and RC-24e

## Summary

RC-24 changes what RainCheck is for: from a deal finder (a Yahoo listing counts only if it is cheaper than an eBay market price) to a listing finder (a Yahoo listing counts if it is the right kind of item from a brand Nick watches, and real buyers are already bidding on it).
It is built as a new pipeline of small, swappable stages that share one `Listing` record, alongside the existing deal path, and the daily Lambda switches over only once the new path works.
This spec fully specifies **RC-24a, the walking skeleton**: one command that fetches a brand's most-bid Yahoo page, parses each listing into a `Listing`, runs the bids above zero gate through the gate interface, and prints the survivors plus one funnel count line.
RC-24a writes nothing to any database, sends no email, and changes no existing file in `src/`.

## Motivation

### The 2026-11-28 pivot

Nick decided to put listing finding first and pricing later.
His manual method, which RC-24 automates, is:

1. Open a brand's Yahoo Auctions listings sorted by number of bids.
2. Consider only listings with more than 0 bids.
3. Drop women's items.
4. Keep only the item type he wants (for example Rick Owens sneakers).
5. Drop lines he dislikes with a negative keyword bank.

### Why the current code cannot simply be extended

Today the deal decision is woven through the scraper.
`find_item_deals` (`src/yahoo_scrape.py:298-375`) mixes keyword matching, the eBay market price, the exchange rate, and auction-kind logic in one function.
`main` (`src/yahoo_scrape.py:510-626`) fetches the newest-first page, prices listings, builds the digest through `src/digest.py`, and records deals.
`src/lambda_handler.py` refreshes eBay prices before every Yahoo run.
About 137 tests cover pricing and deal decisions.
None of those pieces has a seam where a "bids above zero" or "not women's" rule could be added without touching pricing code, and `YahooListing` (`src/yahoo_scrape.py:147-156`) does not even carry the bid count, category, or seller.

### Why bids above zero is the first gate

- Bids are a crowd-sourced authenticity and brand check.
  Nick estimates about 40% of listings for desirable brands are fake, and buyers skip fakes and mislabeled brands, so a listing that has attracted bids has passed many independent human checks.
- It shrinks the scope to a few listings a day (14 of 100 on the saved 2026-11-28 page), so the later filters can be perfected on a small, readable stream before RainCheck expands to all new listings.
- A note from the labeled data: PayPay Flea Market items show 1 "bid" for a single fixed-price purchase, but on the live page they show 0 bids until bought and then the listing ends.
  So the live bids gate excludes flea market items, and RC-24a does not special-case them.
  The saved fixture confirms this: none of its 29 flea market items has a bid.

## Scope

### Settled decisions

These were decided by Nick on 2026-11-28.
Each one is recorded with his reason, so a later agent (Claude or Codex) does not reopen them.

1. **Migration strategy: strangler fig.**
   Build the watch pipeline alongside the old deal path, switch the daily Lambda over once it works, then park the old pricing and deal code in its own folder with its tests still running.
   Reason: alerts never stop and every pull request stays small.
   The deployed Lambda keeps sending today's deal emails until the switch, because the old logic might still catch something.
   The eBay price tables and their data are never touched, because they are slow to collect.
2. **Design: swappable stages sharing one `Listing` record.**
   The stages are a source (fetches listings), gates (each returns pass or fail plus a short reason), a type classifier, a notifier, and storage behind one module.
   Seams go only where change is likely (YAGNI: you aren't gonna need it).
3. **Pipeline order for every run:**
   1. Fetch the brand's most-bid page.
   2. Parse each listing into a `Listing`.
   3. Shared gates: bids above 0, not women's, seller blocklist, brand negative keywords such as 風 ("-style", meaning a lookalike).
   4. Classify into one broad type bucket (shoes, bottoms, tops, bags, accessories, other) and route the listing to that brand's watch for the bucket.
   5. The watch's own gates (for example the Rick Owens sneakers out list: Hexa, adidas, Veja, Converse, in English and katakana).
   6. Report each survivor once per watch.
4. **Bids above 0 gate**, for the reasons in Motivation.
5. **Watch membership: option A, classify once into a broad bucket; a watch is a brand plus a bucket.**
   Reason: basic functionality first.
   Per-watch membership tests may come later.
6. **Build order: walking skeleton first.**
   Reason: see real output early and watch how it changes over time.
7. **Watch settings live in a config file in the repository, not in the database.**
   Reason: Nick wants to approve every list change, and proposals can arrive as pull requests.
   He is not yet confident in automatic changes.
8. **New tables for the watch path, not the old `listings` table.**
   Reason: the new path cannot affect the old deal path during the switch.
9. **Gate output is pass or fail plus a reason, recorded per listing per gate per run** (from RC-24b on), and used for a daily funnel for breakage detection and keyword tuning.
   Changes to lists are only ever proposed, never applied automatically.
10. **Type classifier: the keyword rule first, a text model as fallback** when the rule has no confident answer.
    The rule is the logic in `eval/sneaker_labeling/auto_type.py`; the model is the character n-gram TF-IDF plus logistic regression in `eval/text_models/type_eval.py`.
    Measured estimated real-world accuracy is 95.8% for rule plus fallback against 91.2% for the rule alone (`eval/text_models/type_results.md`).
    A title-plus-description variant is still being measured.
    Production packaging is a container-image Lambda with scikit-learn, because Nick wants maximum accuracy and hands-on AWS practice with ECR.
    The Lambda timeout is 840 seconds (`template.yaml:163`).
11. **Trusted-seller rule** (always report listings from the seller リアクロ): deferred until per-watch membership exists.

### Proposed split and order

| Piece | What | Touches shared files? | Changes production? |
| --- | --- | --- | --- |
| **RC-24a** (this spec, full) | Walking skeleton: most-bid source, `Listing` record, gate interface, bids above zero gate, a command that prints survivors and a funnel line. | No | No |
| **RC-24b** (outline) | Shared gates (not women's, negative keywords, seller blocklist), the watch config file, and gate reason recording in new tables. | Yes (`src/schema.sql`, `src/db.py`) | No |
| **RC-24c** (outline) | Type classifier and watch routing, watch gates, report-once storage, preview email. | Yes (`src/schema.sql`, `src/db.py`) | No |
| **RC-24d** (outline) | Switch the daily Lambda to the watch pipeline, packaged as a container image. | Possibly `src/db.py` | Yes |
| **RC-24e** (outline) | Park the old pricing and deal code in its own folder with its tests still running. | Yes (`src/db.py` imports) | Yes (redeploy) |

RC-24c may itself need splitting (classifier and routing, then storage and email); its planner decides when writing that spec.

### RC-24a scope

**In scope:**

- A new `src/watch/` package (see Open question 1) with three library modules: the `Listing` record, the Yahoo most-bid source, and the gate interface with the bids above zero gate.
- A new command `python3 src/watch_run.py --yahoo-brand-id <digits>` that runs the pipeline for one brand and prints the result.
- Pagination over the most-bid pages, with the stop rules and hard page cap in Design.
- A sort check that fails loudly if Yahoo stops returning the page sorted by bid count.
- Committing the saved fixture `tests/fixtures/rc24/most_bid_rick_owens_2026-11-28.html`, sanitized first (see "Fixture privacy").
- Tests for all of the above, with no network access.
- A short "Watch pipeline (RC-24a)" section in `README.md`.

**Out of scope:**

- Any change to an existing file in `src/`, including `src/yahoo_scrape.py`, `src/digest.py`, `src/db.py`, `src/schema.sql`, `src/catalog.json`, `src/lambda_handler.py`, `src/ebay_pricing.py`, `src/matching.py`, and `src/http_retry.py`.
- Any change to `template.yaml`, `Makefile`, `requirements.txt`, `requirements-dev.txt`, or `requirements-cli.txt`.
  RC-24a needs no new dependency: it uses `requests` and `beautifulsoup4`, which are already pinned.
- Reading or writing any database, including the brands table.
- Sending email or building any email content.
- Any gate other than bids above zero (RC-24b).
- The watch config file (RC-24b).
- Type classification, routing, watches, and report-once storage (RC-24c).
- Any Lambda, S3, SSM, ECR, or EventBridge change (RC-24d).
- Moving, renaming, or deleting old code or tests (RC-24e).
- Multiple brands in one run, an offline `--html` input mode, JSON output, and fetching listing descriptions.
- Changing `scripts/capture_fixtures.py`; it is imported read-only to sanitize the fixture.

## Design

### Files touched

| File | Change |
| --- | --- |
| `src/watch/__init__.py` (new) | Package docstring only: what the watch pipeline is and which spec defines it. |
| `src/watch/listing.py` (new) | The `Category` and `Listing` frozen dataclasses. No parsing logic. |
| `src/watch/yahoo_source.py` (new) | Most-bid URL builder, one-page fetch, page parser, record parser, and the paginating `fetch_most_bid_listings`. |
| `src/watch/gates.py` (new) | `GateResult`, the `Gate` protocol, `BidsAboveZeroGate`, `ListingVerdict`, and `run_gates`. |
| `src/watch_run.py` (new) | Command line entry: argument parsing, logging setup, running the stages, printing, exit codes. |
| `tests/rc24_pages.py` (new) | Helpers that build synthetic most-bid pages from a list of record dicts. |
| `tests/test_rc24a_listing_parse.py` (new) | Record and page parsing, including every malformed case. |
| `tests/test_rc24a_pagination.py` (new) | URL building, page fetching, stop rules, page cap, sort check, deduplication, network failures. |
| `tests/test_rc24a_gates.py` (new) | Gate interface, `GateResult` validation, bids gate, `run_gates`. |
| `tests/test_rc24a_cli.py` (new) | The command end to end with a fake page fetcher, output format, exit codes, isolation checks. |
| `tests/fixtures/rc24/most_bid_rick_owens_2026-11-28.html` (new, sanitized) | The real saved most-bid page. |
| `README.md` | A "Watch pipeline (RC-24a)" section: what it does, the command, an example of the output, and that it is read-only. |
| `docs/BACKLOG.md` | The RC-24 entry (added with this spec). |

The four untracked `eval/` files and `src/prompts/listing_match_v1.md` currently modified in the working tree are not part of RC-24a.

### Schema changes and migration

None for RC-24a.
RC-24a never opens a database, so an existing `raincheck.db` is untouched and needs no upgrade.
RC-24b introduces schema version 6 with new tables only; see its outline.

### Fixture privacy

The saved page `tests/fixtures/rc24/most_bid_rick_owens_2026-11-28.html` is currently untracked and **not sanitized**.
Checked during planning: it contains 100 real seller `userId` values and Yahoo browser-ID cookies in `setCookies`.
The project rule since RC-01 is that no personal data is committed (`scripts/capture_fixtures.py:45-101` strips seller data before anything touches disk, and `tests/fixtures/yahoo/brand_page_live.html` has no `userId`).

Before the fixture is committed, the test-writer runs it through `strip_yahoo_seller_data` from `scripts/capture_fixtures.py` and overwrites the file with the result.
That function removes `seller` and `prefectureCode` from every listing, empties every `setCookies` list, and refuses to write if any removed seller value still appears in the page.
Checked during planning on a scratch copy: after sanitizing, the page has no `"userId"`, no cookie values, all 100 records still parse under the RC-24a rules, and the same 14 listings have bids.
The consequence is that `seller_id` and `seller_type` are `None` for every listing in the committed fixture, so seller parsing is tested with hand-written records.
Open question 4 asks whether to keep `seller.type` (not personal data) instead.

### The most-bid URL

Nick supplied and verified this URL for Rick Owens (Yahoo brand ID `103538`):

```
https://auctions.yahoo.co.jp/category/list/23000?fixed=0&auccat=23000&b=1&is_postage_mode=1&n=100&select=3&mode=3&nockie=1&brand_id=103538
```

- `select=3` sorts by bid count, descending.
- `b` is the 1-based start offset, so page 2 is `b=101`.
- `n=100` is the page size.
- The other parameters are kept exactly as supplied, because this exact URL is the one known to work; nobody has documented them, and Yahoo publishes no official documentation for this page.

Checked live during planning (2026-11-28, one request each): `b=1` and `b=101` both returned HTTP 200 with 100 records each, different listings, the same `totalResultsAvailable`, and `metadata.sort` equal to `"-BID_COUNT"`.
Page 1 bid counts were non-increasing, and page 2 had only zero-bid listings.
The URL has no trailing slash after `23000`, for the same reason as `BRAND_URL` (`src/yahoo_scrape.py:30-33`: a trailing slash costs a 308 redirect).

### Why the parser is new code instead of reusing `parse_listings`

`parse_listings` (`src/yahoo_scrape.py:232-295`) already extracts the `__NEXT_DATA__` JSON carefully, but it returns `YahooListing`, which lacks the bid count, category, and seller, and its record rules are tuned for deals (an invalid buy-now price drops the listing so it cannot become a false deal).
Changing it would touch the old deal path, which the strangler-fig decision keeps untouched until RC-24e.
So RC-24a writes its own parser in `src/watch/yahoo_source.py`, deliberately mirroring the page-level checks of `parse_listings` (same messages where the situation is the same) and its validation style (`build_brand_url` digit check, `bool` is not an `int`, lone-surrogate check).
The duplication is temporary: RC-24e removes the old parser along with the deal path.
Open question 3 records the alternative of extracting a shared helper.

The watch package must not import `yahoo_scrape`, `db`, `sendemail`, `digest`, `ebay_pricing`, or `lambda_handler`, so it keeps working when RC-24e moves the old code.
It may import `http_retry`, which is shared infrastructure that stays.

### Interfaces

The code must run on Python 3.12 (the Lambda runtime in `template.yaml:159`) as well as the local 3.13.

#### `src/watch/listing.py`

```python
@dataclass(frozen=True)
class Category:
    id: int
    name: str

@dataclass(frozen=True)
class Listing:
    auction_id: str                     # Yahoo auctionId, ASCII letters and digits only
    url: str                            # auction or PayPay Flea Market URL built from auction_id
    title: str                          # stripped
    bid_count: int                      # 0 or more
    price_yen: int                      # current price (current bid for an auction), 1 or more
    buy_now_price_yen: int | None
    is_fixed_price: bool | None
    is_fleamarket: bool                 # True only when isFleamarketItem is literally true
    end_time: datetime | None           # timezone-aware, normalized to UTC
    image_url: str | None
    category: Category | None           # the leaf category the seller chose
    category_path: tuple[Category, ...] # root first; empty when missing or malformed
    seller_id: str | None
    seller_type: str | None             # seen values: AUCTION, AUC_STORE, FLEAMARKET
    watch_count: int | None
```

A `Listing` holds only facts read from the source.
Anything a stage decides (a gate result, later a type bucket) is a separate record that points at the listing, so stages can be swapped or rerun without rebuilding listings, and a listing can never be half-updated.
Why every field now, when RC-24a only uses the bid count: the source is validated in one place, and RC-24b and RC-24c then add stages without changing the source.
`displayName` is not stored, because Yahoo masks it as `********`.

#### `src/watch/yahoo_source.py`

Constants:

| Name | Value | Why |
| --- | --- | --- |
| `MOST_BID_URL` | The URL above with `b={start}` and `brand_id={brand_id}` placeholders | One template, so the tested string is the one sent. |
| `PAGE_SIZE` | `100` | Matches `n=100`. |
| `MAX_PAGES` | `5` | Hard cap: at most 500 listings and 5 requests per run. Today one page is enough (14 listings with bids); reaching the cap means the brand has outgrown the skeleton and is logged. |
| `YAHOO_TIMEOUT_SECONDS` | `30` | Same as the old path; every network call has a timeout. |
| `PAGE_PAUSE_SECONDS` | `1.0` | A polite pause between page requests to the same site. |
| `LISTING_PATH` | Same seven keys as `src/yahoo_scrape.py:36` | The listings array inside `__NEXT_DATA__`. |

Exceptions:

- `YahooSourceError(Exception)`: the page is not a most-bid results page this code understands (layout drift, wrong sort), as opposed to "no results".

Functions:

- `build_most_bid_url(yahoo_brand_id: str, start: int = 1) -> str`.
  Raises `ValueError("Yahoo brand ID must contain only ASCII digits")` unless `yahoo_brand_id` is a non-empty `str` of ASCII digits (the `build_brand_url` rule, so the ID cannot add URL syntax).
  Raises `ValueError` unless `start` is an `int` (not `bool`) of at least 1.
- `fetch_page(url: str) -> str`.
  Calls `http_retry.request_with_retry("GET", url, timeout=YAHOO_TIMEOUT_SECONDS)`, calls `raise_for_status()`, and returns `response.content.decode("utf-8", errors="replace")`.
  Network exceptions and `requests.HTTPError` propagate unchanged.
  Tests replace this function; nothing else in the package performs network access.
- `parse_record(record: object) -> Listing | None`: one listing record, or `None` when it is invalid (rules below).
- `parse_page(html: str) -> ParsedPage`, where `ParsedPage` is a frozen dataclass with `listings: tuple[Listing, ...]` (page order, first occurrence of each `auction_id`), `record_count: int`, `invalid_count: int`, `duplicate_count: int`, and `total_results: int | None`.
- `fetch_most_bid_listings(yahoo_brand_id: str, *, max_pages: int = MAX_PAGES, sleep=time.sleep) -> SourceResult`, where `SourceResult` is a frozen dataclass with `listings: tuple[Listing, ...]`, `pages_fetched: int`, `record_count: int`, `invalid_count: int`, `duplicate_count: int` (within and across pages), and `page_cap_reached: bool`.
  `max_pages` must be an `int` (not `bool`) of at least 1, otherwise `ValueError`.
  It looks up `fetch_page` on the module at call time, so tests can replace it with `monkeypatch.setattr`.

**Record rules (`parse_record`).**
Required fields; if any is wrong the record is invalid and is skipped:

- The record is a `dict`.
- `auctionId` is a `str` that is ASCII and alphanumeric (as `src/yahoo_scrape.py:176`).
- `title` is a `str` that is not blank after stripping.
- `price` is an `int`, not a `bool`, and at least 1.
- `bidCount` is an `int`, not a `bool`, and at least 0.
- `title` encodes to UTF-8 (a lone surrogate such as `"\ud800"` makes the record invalid, as `src/yahoo_scrape.py:214-221`).

Optional fields become `None` (or `()` for the path) when missing or wrong, and never make the record invalid, because in listing finding a broken decorative field must not hide a listing:

- `buyNowPrice`: kept only when an `int`, not `bool`, and above 0.
- `isFixedPrice`: kept only when exactly `True` or `False`.
- `isFleamarketItem`: `is_fleamarket` is `True` only for a literal `true`; anything else is `False`.
- `endTime`: an ISO 8601 string with a UTC offset, parsed and converted to UTC; a missing offset, an unparsable string, or a time that overflows when shown in JST becomes `None` (as `src/yahoo_scrape.py:197-208`).
- `imageUrl`: kept only when a non-empty `str` that encodes to UTF-8.
- `category`: kept only when a `dict` whose `id` is an `int` (not `bool`) and whose `name` is a non-blank `str` that encodes to UTF-8.
- `categoryPath`: kept only when a `list` in which every entry passes the `category` rule; if any entry fails, the whole path becomes `()`, because a partial path could mislead the women's gate in RC-24b.
- `seller.userId`: kept only when `seller` is a `dict` and `userId` is a non-blank `str` that encodes to UTF-8; `seller.type` follows the same rule.
- `watchCount`: kept only when an `int`, not `bool`, and at least 0.

The URL is `https://paypayfleamarket.yahoo.co.jp/item/<auction_id>` when `is_fleamarket` is `True`, otherwise `https://auctions.yahoo.co.jp/jp/auction/<auction_id>` (the same prefixes as `src/yahoo_scrape.py:37-38`).

**Page rules (`parse_page`).**
Each failure raises `YahooSourceError` with a message that names the problem:

1. No `<script id="__NEXT_DATA__">`, or it is empty or whitespace: "Yahoo page has no __NEXT_DATA__ script; the layout may have changed".
2. The script is not valid JSON: "Yahoo __NEXT_DATA__ is not valid JSON", raised from the `json.JSONDecodeError`.
3. A key on `LISTING_PATH` is missing or a step is not a `dict`: the message names the dotted path and the key where it stopped.
4. The value at the path is not a `list`.
5. The list is empty while the parent's `totalResultsAvailable` is a positive `int` or `isFetching` is `true`: "reports results but ... is empty".
   An empty list otherwise returns a `ParsedPage` with no listings and counts of zero.
6. The list is not empty but no record is valid: "Yahoo listing records changed shape: 0 of N records were valid".
7. The valid listings' bid counts are not in non-increasing page order: "Yahoo page is not sorted by bid count".
   Reason: the pagination stop rule depends on this order, and a silently ignored `select=3` would make the skeleton miss listings while looking healthy.
   Only order within one page is checked, because bids change between two page requests.

When some records are skipped, one warning is logged on the `watch.yahoo_source` logger: "Skipped I+D of N Yahoo listing records: I invalid, D duplicate".
When the parent's `metadata.sort` is present and is not `"-BID_COUNT"`, one warning is logged, but the page is still used; the order check in rule 7 is the hard guard, because metadata names drift more often than data order.
`total_results` is the parent's `totalResultsAvailable` when it is an `int` (not `bool`) of at least 0, otherwise `None`.

**Pagination rules (`fetch_most_bid_listings`).**
Page `k` (1-based) is fetched from `build_most_bid_url(yahoo_brand_id, 1 + (k - 1) * PAGE_SIZE)`.
After a page is parsed, the next page is wanted only when all of these hold:

- the page had exactly `PAGE_SIZE` records (fewer means it was the last page);
- every valid listing on the page has a bid count above 0 (because the page is sorted by bids, one zero-bid listing means no later page has listings with bids);
- `total_results` is `None` or greater than the number of records requested so far (`k * PAGE_SIZE`).

If the next page is wanted and `k < max_pages`, the function calls `sleep(PAGE_PAUSE_SECONDS)` and fetches page `k + 1`.
If the next page is wanted and `k == max_pages`, it stops, sets `page_cap_reached=True`, and logs one warning: "Page cap of N reached; more listings with bids may exist".
A listing whose `auction_id` already appeared on an earlier page is dropped and counted as a duplicate (first occurrence wins), because bids changing between requests can move a listing across a page boundary.
Any exception on any page propagates, and no partial result is returned, so a run is all or nothing (the same choice as `src/yahoo_scrape.py:531`).

#### `src/watch/gates.py`

```python
@dataclass(frozen=True)
class GateResult:
    gate: str       # the gate's name
    passed: bool
    reason: str     # short, human-readable, for the funnel and later for storage

class Gate(Protocol):
    name: str
    def check(self, listing: Listing) -> GateResult: ...

@dataclass(frozen=True)
class ListingVerdict:
    listing: Listing
    results: tuple[GateResult, ...]   # one per gate, in gate order
    @property
    def passed(self) -> bool: ...     # True when every result passed (True for zero gates)
```

- `GateResult.__post_init__` raises `ValueError` unless `gate` matches `^[a-z][a-z0-9_]{0,39}$`, `passed` is exactly a `bool`, and `reason` is a `str` that is not blank and at most 80 characters.
  Reason: RC-24b stores these values, so bad ones are rejected where they are made, not when a database write fails.
- `BidsAboveZeroGate`: `name == "bids_above_zero"`.
  `check` returns `passed=True` with reason `"1 bid"` or `"N bids"` when the bid count is above 0, and `passed=False` with reason `"0 bids"` otherwise.
- `run_gates(listings: Sequence[Listing], gates: Sequence[Gate]) -> tuple[ListingVerdict, ...]`: one verdict per listing in input order, each with the result of every gate (see Open question 5 on evaluating every gate versus stopping at the first failure).
  It raises `ValueError` if two gates share a name, or if a gate returns a result whose `gate` differs from its own `name`.
  An exception raised inside a gate propagates; RC-24b decides whether a gate error should instead count as a failure.
- `funnel_counts(verdicts, gates) -> tuple[tuple[str, int, int], ...]`: `(gate name, pass count, fail count)` per gate, in gate order.

#### `src/watch_run.py`

Invocation, from the repository root:

```
.venv/bin/python src/watch_run.py --yahoo-brand-id 103538
```

- `--yahoo-brand-id` is required and must be a non-empty string of ASCII digits; anything else is an argparse usage error (exit 2) before any network call.
  The ID is passed directly, not looked up in the brands table, so RC-24a needs no database; RC-24b's config file becomes the source of brands for the watch path.
- `main(argv=None) -> int` runs: fetch with `fetch_most_bid_listings`, gate with `run_gates(listings, (BidsAboveZeroGate(),))`, then print.
- Logging is set up only when the root logger has no handlers, at INFO, with the message-only format, to stderr (the same approach as `src/yahoo_scrape.py:515-520`).

Output on success goes to stdout, in this order:

1. One line per survivor, in page order (bid count descending, Yahoo's order for ties):
   `bids=<bid_count> | ¥<price_yen with comma thousands separators> | <title> | <url>`, for example `bids=14 | ¥23,500 | 1円〜!! RICK OWENS ... | https://auctions.yahoo.co.jp/jp/auction/q1253457050`.
   For display only, every character in Unicode category `Cc` (control characters, including newline, tab, and the escape character used by terminal escape sequences) is replaced by a space, and runs of whitespace are collapsed to one space; the `Listing` title is not changed.
2. Exactly one funnel line, always last, in a fixed `key=value` format that is easy to read and to parse later:
   `funnel brand=<id> pages=<pages_fetched> records=<record_count> parsed=<len(listings)> invalid=<invalid_count> duplicate=<duplicate_count> gate.<name>.pass=<n> gate.<name>.fail=<n> survivors=<n> page_cap_reached=<yes|no>`, with one `gate.` pair per gate in gate order.

Exit codes:

- `0` on success, including zero survivors and a reached page cap.
- `1` when `requests.RequestException` (including `HTTPError` after retries) or `YahooSourceError` is raised.
  Nothing is written to stdout; one line goes to stderr: `Error: Yahoo request failed (<ExceptionClassName>)`, `Error: Yahoo returned HTTP <status>`, or `Error: <YahooSourceError message>`.
- `2` for usage errors, from argparse.

## Acceptance criteria

These cover RC-24a only.
"The fixture" means the committed, sanitized `tests/fixtures/rc24/most_bid_rick_owens_2026-11-28.html`.

**Fixture**

1. The fixture contains no `"userId"` key, every `setCookies` list in its `__NEXT_DATA__` is empty, and no listing record has a `seller` or `prefectureCode` key.
2. The fixture's listing array has 100 records, and `totalResultsAvailable` is 2524.

**URL building**

3. `build_most_bid_url("103538")` returns exactly `https://auctions.yahoo.co.jp/category/list/23000?fixed=0&auccat=23000&b=1&is_postage_mode=1&n=100&select=3&mode=3&nockie=1&brand_id=103538`, and `build_most_bid_url("103538", 101)` differs only in `b=101`.
4. `build_most_bid_url` raises `ValueError` for `""`, `"12a"`, `"1&x=2"`, `"１２"` (full-width digits), `None`, and the integer `103538`, and for `start` values `0`, `-1`, `True`, and `1.0`.

**Record parsing**

5. `parse_page` on the fixture returns 100 listings, `record_count == 100`, `invalid_count == 0`, `duplicate_count == 0`, `total_results == 2524`, and logs no warning.
6. The fixture's first listing is `auction_id == "h1253314322"`, `bid_count == 46`, `price_yen == 26000`, `buy_now_price_yen is None`, `is_fixed_price is False`, `is_fleamarket is False`, `end_time == datetime(2026, 11, 28, 13, 22, 47, tzinfo=timezone.utc)`, `category == Category(2084199089, "女性用")`, a `category_path` of six entries starting with `Category(0, "オークション")` and ending with `Category(2084199089, "女性用")`, `watch_count == 35`, and `seller_id is None` and `seller_type is None` (sanitized).
7. Every fixture listing with `isFleamarketItem` true has a URL starting `https://paypayfleamarket.yahoo.co.jp/item/`, and every other listing has a URL starting `https://auctions.yahoo.co.jp/jp/auction/`; all 29 flea market listings have `bid_count == 0`.
8. A hand-written record with `seller: {"userId": "testSeller1", "type": "AUC_STORE", "displayName": "********"}` parses to `seller_id == "testSeller1"` and `seller_type == "AUC_STORE"`, and `Listing` has no field holding the display name.
9. `Listing` and `Category` are frozen: assigning to any field raises `dataclasses.FrozenInstanceError`.
10. `parse_record` returns `None` for each of: a non-dict; a missing, empty, non-ASCII, or non-alphanumeric `auctionId` (including `"../x"`); a missing, blank, or non-string `title`; a title containing a lone surrogate; a `price` of `0`, `-5`, `"100"`, `1.5`, or `True`; a `bidCount` that is missing, `-1`, `"3"`, `2.0`, `None`, or `True`.
11. `parse_record` keeps the record and sets the field to `None` (or `()` for the path, `False` for `is_fleamarket`) for each of: `buyNowPrice` of `0`, `-1`, `True`, or `"5000"`; `isFixedPrice` of `1` or `"false"`; `isFleamarketItem` of `1` or `"true"`; `endTime` without an offset, unparsable, or `"9999-12-31T23:59:59-23:59"` (overflows in JST); an empty or non-string `imageUrl`; a `category` with a `bool` id or blank name; a `categoryPath` that is not a list, or that has one bad entry among good ones; a `seller` that is not a dict, or a blank `userId`; a `watchCount` of `-1` or `True`.
12. A title with surrounding spaces is stored stripped.

**Page parsing failures**

13. `parse_page` raises `YahooSourceError` for: an empty string; a page without `__NEXT_DATA__`; a blank `__NEXT_DATA__`; truncated JSON (with a `json.JSONDecodeError` as `__cause__`); a missing `items` key (the message names the dotted path and `items`); a top-level JSON list; an object where the listing list should be; an empty list with `totalResultsAvailable` of 5; an empty list with `isFetching` true; and a list of three records that are all invalid (the message contains `0 of 3`).
14. An empty list with `totalResultsAvailable` of 0 returns a `ParsedPage` with no listings, all counts 0, and no warning.
15. A page whose valid listings have bid counts `[5, 3, 3, 0]` parses, and one whose valid listings have bid counts `[3, 5, 0]` raises `YahooSourceError` with "not sorted by bid count"; an invalid record between them does not count toward the order.
16. A page of four records with one invalid record and one duplicate `auctionId` returns two listings (the first occurrence of the duplicate), with `invalid_count == 1` and `duplicate_count == 1`, and logs exactly one warning containing "Skipped 2 of 4".
17. A page with `metadata.sort` equal to `"-END_TIME"` and correctly ordered bids parses and logs exactly one warning about the sort; a page with no `metadata` logs no sort warning.

**Fetching and pagination**

18. `fetch_page`, with `http_retry.request_with_retry` replaced by a recorder, passes method `"GET"`, the URL, and `timeout=30`, and decodes the response body as UTF-8 with replacement (a body containing the bytes `b"\xff"` does not raise).
19. `fetch_page` raises `requests.HTTPError` when the response status is 503 after the retry helper returns it, and lets `requests.ConnectionError` and `requests.Timeout` from the retry helper propagate unchanged.
20. With `fetch_page` replaced to return the fixture, `fetch_most_bid_listings("103538")` fetches exactly one page (the fixture's 15th listing has 0 bids), returns 100 listings, `pages_fetched == 1`, `page_cap_reached is False`, and never calls `sleep`.
21. With three synthetic pages, where pages 1 and 2 have 100 records all with bids and page 3 has a zero-bid listing, the function requests `b=1`, `b=101`, and `b=201` in that order, calls `sleep(1.0)` exactly twice, and returns `pages_fetched == 3`.
22. A first page of 40 records, all with bids, stops after one page.
23. A first page of 100 records, all with bids, and `totalResultsAvailable` of 100 stops after one page.
24. With `max_pages=2` and pages that are always 100 records all with bids, exactly two pages are fetched, `page_cap_reached is True`, and one warning containing "Page cap of 2 reached" is logged.
25. A listing that appears on page 1 and again on page 2 is returned once, from page 1, and `duplicate_count == 1`.
26. When page 1 succeeds and the fetch for page 2 raises `requests.ConnectionError`, or page 2 is malformed, the exception propagates and no result is returned.
27. `max_pages` of `0`, `-1`, or `True` raises `ValueError` before any fetch.

**Gates**

28. `BidsAboveZeroGate().check` returns `GateResult("bids_above_zero", True, "1 bid")` for 1 bid, `GateResult("bids_above_zero", True, "46 bids")` for 46, and `GateResult("bids_above_zero", False, "0 bids")` for 0.
29. `GateResult` raises `ValueError` for a gate name of `""`, `"Bids"`, `"1gate"`, `"has space"`, or 41 characters; for `passed` of `1` or `None`; and for a reason that is blank or 81 characters; 80 characters is accepted.
30. `run_gates` with two simple test gates returns one verdict per listing in input order, each with both results in gate order, and `passed` is `True` only when both passed.
31. `run_gates` raises `ValueError` for two gates with the same name, and for a gate whose result names a different gate.
32. `run_gates` with no listings returns `()`, and `funnel_counts` on the fixture's verdicts with the bids gate returns `(("bids_above_zero", 14, 86),)`.

**Command**

33. With `fetch_page` replaced to return the fixture, `main(["--yahoo-brand-id", "103538"])` returns 0 and prints 15 lines to stdout: 14 survivor lines whose auction IDs are, in order, `h1253314322`, `q1253457050`, `k1238908792`, `w1253638859`, `r1253690094`, `g1253685291`, `g1253587518`, `h1253639756`, `s1254022708`, `v1254014004`, `n1253958788`, `o1253345731`, `t1253436786`, `r1253321861`, then the funnel line.
34. On that run, the second survivor line is exactly `bids=14 | ¥23,500 | <its title> | https://auctions.yahoo.co.jp/jp/auction/q1253457050`, and the funnel line is exactly `funnel brand=103538 pages=1 records=100 parsed=100 invalid=0 duplicate=0 gate.bids_above_zero.pass=14 gate.bids_above_zero.fail=86 survivors=14 page_cap_reached=no`.
35. A survivor whose title contains `"a\nb\tc\x1b[31m  d"` is printed with the title `a b c [31m d` on one line.
36. When every listing has 0 bids, stdout is exactly one funnel line with `survivors=0`, and the exit code is 0.
37. When the page cap is reached, the exit code is 0 and the funnel line ends with `page_cap_reached=yes`.
38. When `fetch_page` raises `requests.ConnectionError`, `main` returns 1, stdout is empty, and stderr contains `Error: Yahoo request failed (ConnectionError)`.
39. When `fetch_page` raises `requests.HTTPError` carrying a response with status 503, `main` returns 1, stdout is empty, and stderr contains `Error: Yahoo returned HTTP 503`.
40. When `fetch_page` returns a page without `__NEXT_DATA__`, `main` returns 1, stdout is empty, and stderr contains `Error: Yahoo page has no __NEXT_DATA__ script`.
41. `--yahoo-brand-id` values `abc`, `""`, and `1/2`, and a missing argument, exit with code 2 and `fetch_page` is never called.

**Isolation from the old path**

42. A static check of every file in `src/watch/` and `src/watch_run.py` (parsing imports with `ast`) finds no import of `db`, `sendemail`, `digest`, `yahoo_scrape`, `ebay_pricing`, `lambda_handler`, `listing_images`, `sqlite3`, `smtplib`, or `boto3`.
43. With `RAINCHECK_DB_PATH` set to a path in `tmp_path` that does not exist, a successful `main` run leaves that path nonexistent.
44. The full existing test suite still passes with no warnings, and the branch's diff against `main` touches only the files listed in "Files touched".

## Edge cases

- **Empty results:** a brand with no listings returns an empty page when Yahoo reports 0 results (criterion 14), and the command prints only the funnel line with zeros.
  An empty array on a page that reports results is treated as layout drift (criterion 13).
- **Zero listings with bids:** the command prints only the funnel line and exits 0 (criterion 36); this is a normal day, not an error.
- **`None` or missing values:** a missing required field skips the record; a missing optional field becomes `None` (criteria 10 and 11).
  The sanitized fixture has no seller data, so `seller_id` and `seller_type` are `None` throughout.
- **Network failure or bad HTTP status:** 429 and 5xx are retried at most twice by `http_retry`; transport errors are not retried.
  Either way the run fails with exit 1 and prints no survivors (criteria 19, 26, 38, 39).
- **Malformed input:** malformed pages raise `YahooSourceError`; malformed records are skipped and counted in one warning (criteria 13 and 16).
- **Wrong sort order:** a page that is not sorted by bids fails the run instead of returning a silently incomplete list (criterion 15).
- **Duplicates:** within a page and across pages, the first occurrence wins and duplicates are counted (criteria 16 and 25).
- **Page cap reached:** the run succeeds with what it has, logs a warning, and says so in the funnel line (criteria 24 and 37).
- **Flea market items:** they carry 0 bids on the live page and fail the bids gate like any other zero-bid listing; no special case.
- **Hostile titles:** control characters and terminal escape sequences cannot break the one-line-per-survivor output (criterion 35).
- **Bids changing between page requests:** handled by cross-page deduplication; the within-page order check deliberately ignores cross-page order.

## Test plan

- **Fixture:** the committed, sanitized `tests/fixtures/rc24/most_bid_rick_owens_2026-11-28.html` (see "Fixture privacy").
  The test-writer sanitizes it with `strip_yahoo_seller_data` before committing; criteria 1 and 2 guard that it stays sanitized.
- **Synthetic pages:** `tests/rc24_pages.py` provides `make_record(**overrides)` (a valid record with sensible defaults, such as `auctionId="a1"`, `title="Rick Owens test"`, `price=1000`, `bidCount=1`) and `make_page(records, *, total=None, sort="-BID_COUNT", is_fetching=False)`, which wraps records in a minimal HTML page with a correct `__NEXT_DATA__` path.
  Pagination tests use a dictionary from URL to page text as the fake `fetch_page`, and record every requested URL.
- **No network:** `tests/conftest.py` already blocks sockets and DNS; every test replaces `fetch_page` or `http_retry.request_with_retry`, and `sleep` is always injected as a recorder.
- **No database, no email:** criteria 42 and 43; `tests/conftest.py` already points `RAINCHECK_DB_PATH` at a temporary path and sets dry run.
- **Command tests** call `watch_run.main(argv)` in-process and use `capsys` for stdout and stderr; criterion 41 uses `pytest.raises(SystemExit)` and checks the code.
- **Verification (verifier stage):** run `.venv/bin/python src/watch_run.py --yahoo-brand-id 103538` once against the live site (a read-only GET of at most a few pages), check the funnel line is present and survivors have bids, and confirm no database file was created or touched.

## Shared-file conflicts

RC-24a touches none of `src/schema.sql`, `src/db.py`, or `src/catalog.json`, so it may run in parallel with other features.
It adds lines to `README.md` and `docs/BACKLOG.md`, which other features may also edit, so expect a small merge to resolve if two branches edit the same section.
RC-24b and RC-24c both change `src/schema.sql` and `src/db.py` and must run one at a time, after RC-24a.

## Later pieces (outlines)

These are outlines only, so the whole direction can be reviewed now.
Each piece gets its own spec, with acceptance criteria and its own open questions, before it is built.

### RC-24b: shared gates, the watch config file, and gate reason recording

- **Goal:** add the remaining shared gates and record every gate result, so the daily funnel shows where listings drop out and whether something broke.
- **Gates:** not women's (by category path names such as 女性用 and レディース, which the fixture already shows, for example `Category(2084199089, "女性用")`); seller blocklist (by `seller_id`); brand negative keywords such as 風.
  Keyword gates reuse the NFKC and word-boundary rules of `src/matching.py` rather than a second matcher.
- **Config file:** one file in the repository, for example `config/watches.toml`, listing each brand's Yahoo ID, women's category rules, negative keywords, and blocked sellers.
  It is validated at load with every problem reported at once, like `db.validate_catalog`.
  Questions for that spec: TOML (supports comments, so each keyword can carry its reason; read by the standard library `tomllib`) versus JSON (matches `src/catalog.json`, no comments); and how a blocked seller ID is kept out of the public repository, since seller IDs are personal data (for example a hash, or a private SSM parameter).
- **Storage:** schema version 6 with new tables only, for example `watch_runs` (one row per run with its funnel counts) and `watch_gate_results` (run, auction ID, gate, passed, reason).
  The migration only creates tables, so existing data is untouched; it still follows the backup-first upgrade procedure of earlier specs.
  Questions for that spec: retention of gate rows, and whether a gate error counts as a failure or fails the run.
- **Touches:** `src/schema.sql`, `src/db.py`, `src/watch/`, `src/watch_run.py`, the new config file, tests.

### RC-24c: type classifier, watch routing, watch gates, report-once storage, preview email

- **Classifier:** the `auto_type.py` keyword rule first, the TF-IDF plus logistic regression model as fallback, as settled.
  The model is trained offline from the labeled data and saved as a versioned artifact in the repository; it is loaded only from that trusted path, because pickle-based formats run code on load.
  scikit-learn becomes a pinned dependency; the title-plus-description variant is decided by its measurement, and descriptions would add one request per listing.
- **Routing:** a watch is a brand plus a bucket; each listing goes to at most one watch.
- **Watch gates:** for example the Rick Owens sneakers out list (Hexa, adidas, Veja, Converse, in English and katakana such as アディダス, ヴェジャ, コンバース), read from the config file.
- **Report once:** a new table keyed by watch and auction ID, so a listing is reported at most once per watch, written only after a successful send (the RC-10 rule).
- **Preview email:** a watch digest built by a new pure builder, viewable with the existing preview safety rules, before any scheduled send.
- **Touches:** `src/schema.sql`, `src/db.py`, `src/watch/`, a new email builder, requirements files, tests.
  The planner should consider splitting it into classifier and routing first, then storage and email.

### RC-24d: switch the daily Lambda to watches

- **Goal:** the scheduled run executes the watch pipeline instead of the eBay refresh and deal scrape.
- **Packaging:** a container-image Lambda in the project Region `us-east-2`, with the image in Amazon ECR, as Nick decided (accuracy from scikit-learn and hands-on ECR practice).
  The spec must confirm current limits from AWS documentation, including that a zip package is limited to 250 MB unzipped, which scikit-learn with NumPy and SciPy may not fit, while a container image may be up to 10 GB.
  The 840-second timeout stays.
- **Safety:** the old deal email stops only at this switch; eBay tables and data are not touched; rollback is redeploying the previous zip version.
- **Touches:** `template.yaml`, `Makefile` or a new `Dockerfile`, `src/lambda_handler.py`, the README AWS sections, tests.

### RC-24e: park the old pricing and deal code

- **Goal:** move the deal path (`find_item_deals`, the deal parts of `src/digest.py`, `src/ebay_pricing.py`, and their tests) into its own folder, with its tests still running, so the active code is only the watch pipeline.
- **Rule:** no eBay table, migration, or data is changed or removed.
- **Touches:** `src/yahoo_scrape.py`, `src/digest.py`, `src/ebay_pricing.py`, imports in `src/db.py` and `src/lambda_handler.py`, tests, README.

## Open questions

These are the RC-24a choices that belong to Nick.
The Design section above is written with each recommendation, so if every recommendation is accepted, the spec is ready as is.

1. **Where the new code lives.**
   - **Option A (recommended): a package `src/watch/` plus a thin `src/watch_run.py` command.**
     Strengths: all pipeline stages sit in one folder, which matches the stage design and makes RC-24e's "park the old code" a clean folder-level split; the command is still run as `python3 src/watch_run.py`, like `src/reports.py`, because Python puts `src/` on the import path when it runs a script there.
     Costs: it is the first package in a flat `src/`, so imports read `from watch.gates import ...`, and the future Lambda packaging must copy a folder, not just files.
   - **Option B: flat modules `src/watch_listing.py`, `src/watch_source.py`, `src/watch_gates.py`, and `src/watch_run.py`.**
     Strengths: identical to today's layout, no package concepts, and the current `Makefile` copy style works unchanged.
     Costs: by RC-24c there will be eight or more `watch_*` files mixed with the old ones in one folder, and the name prefix is the only grouping.
   - What would change the recommendation: if Nick prefers one consistent flat style over grouping, or finds package imports confusing while learning, choose B.
     (A single `src/watch.py` module was considered and rejected, because it would need splitting in RC-24b anyway.)
2. **What the `Listing` record is.**
   - **Option A (recommended): a frozen standard-library dataclass with hand-written validation in the parser.**
     Strengths: the same pattern as `YahooListing` and `TrackedItem`; no new dependency in the Lambda package; read-only after creation, so no stage can quietly change a listing for the next one.
     Costs: validation is about 60 lines of explicit checks, and a stage that wants to add information must return a separate record (which the design wants anyway).
   - **Option B: a Pydantic model.**
     Strengths: the expected types are declared once on the fields, validation errors are detailed, and it is a widely used industry tool worth knowing.
     Costs: a new production dependency (with a compiled core) in every package from RC-24d on, a second validation style in the codebase, and its default type coercion (for example the string `"3"` becoming the number 3) would have to be switched to strict mode, or it would accept data this spec rejects.
   - What would change the recommendation: if the later stages end up validating many more external formats (config files, model output), a single validation library might pay for itself; that can be revisited in RC-24b.
3. **New parser versus a helper shared with the old scraper.**
   - **Option A (recommended): a new parser in `src/watch/yahoo_source.py`, mirroring `parse_listings`.**
     Strengths: the old deal path stays byte-for-byte untouched, as the strangler-fig decision requires, so its 137 pricing and deal tests cannot be affected; the watch package has no dependency on code RC-24e will move.
     Costs: about 40 lines of `__NEXT_DATA__` extraction exist twice until RC-24e, and a Yahoo layout fix during that window must be made in both places.
   - **Option B: extract a shared `extract_listing_records(html)` helper into a new module, used by both parsers.**
     Strengths: one place to fix layout drift.
     Costs: changes `src/yahoo_scrape.py` and its tested messages while the old path is still in production, which breaks the "old path untouched" promise and makes this pull request larger.
   - What would change the recommendation: if RC-24d and RC-24e are expected to be months away rather than weeks, the duplication lasts longer and Option B becomes more attractive.
4. **How the fixture is sanitized.**
   - **Option A (recommended): run the existing `strip_yahoo_seller_data`, which removes the whole `seller` object.**
     Strengths: no new code, the same proven rule and leak check as the RC-07 live fixture.
     Costs: the real fixture cannot show seller types, so seller parsing and the RC-24b seller gate are tested only with hand-written records.
   - **Option B: remove only `seller.userId` and `seller.displayName`, keep `seller.type`.**
     Strengths: the real page keeps the non-personal seller type (AUCTION, AUC_STORE, FLEAMARKET), so tests can count real store and flea market sellers.
     Costs: a second sanitizer variant must be written, reviewed, and given its own leak check, which grows RC-24a.
   - What would change the recommendation: if a planned gate uses the seller type (for example "skip stores"), real data for it becomes valuable and Option B wins.
5. **Does `run_gates` evaluate every gate, or stop at a listing's first failure?**
   - **Option A (recommended): evaluate every gate for every listing.**
     Strengths: the funnel can show, for each gate, how many listings it alone would remove, which is exactly the information needed for keyword tuning in RC-24b ("does this negative keyword catch anything the women's gate does not?"); a sequential funnel can still be computed from the same data.
     Costs: RC-24b stores one row per listing per gate, about 100 listings times 4 gates per brand per day, which is small but grows; gates must be cheap, so a slow gate (such as a model) runs after the shared gates, which the pipeline order already does.
   - **Option B: stop at the first failure.**
     Strengths: less work and fewer stored rows; matches how Nick filters by hand.
     Costs: a later gate's effect is hidden whenever an earlier gate already failed, so the effect of reordering or removing a gate cannot be measured.
   - What would change the recommendation: if RC-24b adds a gate that is slow or costs money per call, that gate should run only on survivors, which can be done for that gate alone.

## Rollback

- **RC-24a:** revert the merge commit.
  It adds new files only, apart from `README.md` and `docs/BACKLOG.md`; no database, Lambda, template, or dependency changed, so nothing else needs undoing.
- **RC-24b and RC-24c:** described in their own specs; their schema changes add tables only, and version 5 code refuses a version 6 database, so a partial rollback fails loudly instead of corrupting data.
- **RC-24d:** redeploy the previous zip-based release; the old deal path is still present until RC-24e.
