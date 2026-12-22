# RC-24: Watch pipeline (listing finding)

**Status:** RC-24a merged in [PR #43](https://github.com/nicholassukhdeo1/RainCheck/pull/43) on 2026-11-28; RC-24b has its own spec, `docs/specs/RC-24b-shared-gates.md`, and is merged; RC-24c is split into RC-24c1 (`docs/specs/RC-24c1-bids-email.md`, merged) and RC-24c2 (`docs/specs/RC-24c2-types-and-skip-lists.md`, a draft waiting for approval); RC-24d and RC-24e are outlines and each needs its own spec and approval
**Backlog item:** RC-24 in `docs/BACKLOG.md`, split into RC-24a, RC-24b, RC-24c1, RC-24c2, RC-24d, and RC-24e

**Resolved, 2026-11-28:** Nick approved this spec for RC-24a and authorized continuing on `rc-24-watch-pipeline`.
All eight RC-24a design choices remain settled as recorded below.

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
   (Changed by Nick on 2026-12-21, D76: the old deal email stays off, also when AWS returns; see `docs/specs/RC-24c1-bids-email.md`.)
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

The eight RC-24a implementation choices (package layout, the `Listing` model, the parser, the fixture, gate evaluation, which record types are Pydantic models, the skipped-records warning, and where failing field names go when a whole page is invalid) were also settled on 2026-11-28; see "Decisions on the RC-24a open questions" near the end.

### Proposed split and order

| Piece | What | Touches shared files? | Changes production? |
| --- | --- | --- | --- |
| **RC-24a** (this spec, full) | Walking skeleton: most-bid source, `Listing` record, gate interface, bids above zero gate, a command that prints survivors and a funnel line. | No | No |
| **RC-24b** (outline) | Shared gates (not women's, negative keywords, seller blocklist), the watch config file, and gate reason recording in new tables. | Yes (`src/schema.sql`, `src/db.py`) | No |
| **RC-24c1** (own spec) | Bids email: every new survivor of the shared gates, emailed once per brand, with report-once storage and a preview. | Yes (`src/schema.sql`, `src/db.py`) | No (it changes the local Mac runner) |
| **RC-24c2** (own spec, draft) | Skip lists, item types, and watch routing, in four pull requests. | No | No (it changes the local Mac run) |
| **RC-24d** (outline) | Switch the daily Lambda to the watch pipeline, packaged as a container image. | Possibly `src/db.py` | Yes |
| **RC-24e** (outline) | Park the old pricing and deal code in its own folder with its tests still running. | Yes (`src/db.py` imports) | Yes (redeploy) |

RC-24c was split on 2026-12-21 with the email first, because Nick wants every listing with bids that is not women's emailed now, before any type filter exists.

### RC-24a scope

**In scope:**

- A new `src/watch/` package (decision 1) with three library modules: the `Listing` model, the Yahoo most-bid source, and the gate interface with the bids above zero gate.
- Pydantic as a new pinned production dependency in `requirements.txt` (decision 2 and "Dependencies").
- A new command `python3 src/watch_run.py --yahoo-brand-id <digits>` that runs the pipeline for one brand and prints the result.
- Pagination over the most-bid pages, with the stop rules and hard page cap in Design.
- A sort check that fails loudly if Yahoo stops returning the page sorted by bid count.
- The saved fixture `tests/fixtures/rc24/most_bid_rick_owens_2026-11-28.html`, already sanitized and committed on this branch (see "Fixture privacy").
- Tests for all of the above, with no network access.
- A short "Watch pipeline (RC-24a)" section in `README.md`.

**Out of scope:**

- Any change to an existing file in `src/`, including `src/yahoo_scrape.py`, `src/digest.py`, `src/db.py`, `src/schema.sql`, `src/catalog.json`, `src/lambda_handler.py`, `src/ebay_pricing.py`, `src/matching.py`, and `src/http_retry.py`.
- Any change to `template.yaml`, `Makefile`, or `requirements-dev.txt`.
- Any change to `requirements.txt` or `requirements-cli.txt` other than the Pydantic pins described in "Dependencies".
- Copying `src/watch/` into the Lambda package; the `Makefile` copy list is unchanged until RC-24d.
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
| `AGENTS.md` | Planning and handoff updates already committed on this feature branch before implementation. |
| `src/watch/__init__.py` (new) | Package docstring only: what the watch pipeline is and which spec defines it. |
| `src/watch/listing.py` (new) | The `Category` and `Listing` Pydantic models (frozen, strict, extra fields forbidden) and the reusable constrained field types they use. Nothing specific to Yahoo. |
| `src/watch/yahoo_source.py` (new) | Most-bid URL builder, one-page fetch, page parser, the private `_YahooRecord` and `_YahooCategory` Pydantic models that validate one raw record, the record parser, and the paginating `fetch_most_bid_listings`. |
| `src/watch/gates.py` (new) | `GateResult`, the `Gate` protocol, `BidsAboveZeroGate`, `ListingVerdict`, and `run_gates`. |
| `src/watch_run.py` (new) | Command line entry: argument parsing, logging setup, running the stages, printing, exit codes. |
| `tests/rc24_pages.py` (new) | Helpers that build synthetic most-bid pages from a list of record dicts. |
| `tests/test_rc24a_listing_model.py` (new) | The `Listing` and `Category` models on their own: strict types, constraints, frozen instances, forbidden extra fields. |
| `tests/test_rc24a_listing_parse.py` (new) | Record and page parsing, including every malformed case. |
| `tests/test_rc24a_requirements.py` (new) | The Pydantic pins in the requirements files (criteria 48 and 49). |
| `tests/test_rc24a_pagination.py` (new) | URL building, page fetching, stop rules, page cap, sort check, deduplication, network failures. |
| `tests/test_rc24a_gates.py` (new) | Gate interface, `GateResult` validation, bids gate, `run_gates`. |
| `tests/test_rc24a_cli.py` (new) | The command end to end with a fake page fetcher, output format, exit codes, isolation checks. |
| `tests/fixtures/rc24/most_bid_rick_owens_2026-11-28.html` (new, sanitized, already committed on this branch) | The real saved most-bid page. |
| `requirements.txt` | Adds `pydantic`, `pydantic_core`, `annotated-types`, and `typing-inspection`, pinned with `==` (see "Dependencies"). |
| `requirements-cli.txt` | Removes those four lines, because `requirements-cli.txt` already includes `requirements.txt` through `-r requirements.txt`. |
| `README.md` | A "Watch pipeline (RC-24a)" section: what it does, the command, an example of the output, and that it is read-only. |
| `docs/BACKLOG.md` | The RC-24 entry (added with this spec). |

The four untracked `eval/` files and `src/prompts/listing_match_v1.md` currently modified in the working tree are not part of RC-24a.

### Schema changes and migration

None for RC-24a.
RC-24a never opens a database, so an existing `raincheck.db` is untouched and needs no upgrade.
RC-24b introduces schema version 6 with new tables only; see its outline.

### Dependencies

RC-24a adds one direct production dependency, Pydantic (decision 2).
It goes in `requirements.txt`, the file the code in `src/` uses, which pins every package, direct or transitive, with `==` in alphabetical order and no comments.
The pins are:

```
annotated-types==0.8.0
pydantic==2.14.3
pydantic_core==2.50.4
typing-inspection==0.4.5
```

`typing_extensions==4.16.0`, which Pydantic also needs, is already pinned in `requirements.txt`.
These exact versions are already pinned in `requirements-cli.txt` for the RC-23a evaluation, where they were taken from a clean install, so RC-24a moves those four lines into `requirements.txt` instead of choosing new versions.
Moving rather than copying keeps one source of truth: `requirements-cli.txt` starts with `-r requirements.txt`, so the command line install gets the same versions as before.

The implementer must confirm, rather than assume, that the pins install: in a new Python 3.12 virtual environment, `python3.12 -m pip install -r requirements.txt` succeeds and `python3.12 -m pip check` reports no broken requirements, and the same holds for `requirements-dev.txt` on the local Python 3.13.
Python 3.12 matters because it is the Lambda runtime (`template.yaml:159`), and `pydantic_core` is a compiled package that must have a wheel for it.
If a pin does not install, the implementer stops and reports back instead of choosing another version, because the pins are part of this spec.

Pydantic is pinned to an exact version because its validation behavior, including what strict mode accepts, is part of the tested contract of `Listing`.
A consequence to know about: the `Makefile` installs all of `requirements.txt` into the Lambda package, so the next deploy after RC-24a carries Pydantic in the zip even though no Lambda code imports it until RC-24d.
That costs a few megabytes of the 250 MB unzipped limit and changes no behavior.
The build already runs in the Python 3.12 Lambda build container (`sam build --use-container`, `README.md:337`), so the compiled core matches the runtime.

### Fixture privacy

The saved page `tests/fixtures/rc24/most_bid_rick_owens_2026-11-28.html` originally contained 100 real seller `userId` values and Yahoo browser-ID cookies in `setCookies`.
The project rule since RC-01 is that no personal data is committed (`scripts/capture_fixtures.py:45-101` strips seller data before anything touches disk, and `tests/fixtures/yahoo/brand_page_live.html` has no `userId`).

Following decision 4, the page was run through `strip_yahoo_seller_data` from `scripts/capture_fixtures.py`, and the sanitized result is already committed on this branch.
That function removes `seller` and `prefectureCode` from every listing, empties every `setCookies` list, and refuses to write if any removed seller value still appears in the page.
Checked on the committed file: it has no `"userId"`, no `"seller"` key, no `prefectureCode`, and every `setCookies` list is empty; checked during planning on the same output: all 100 records still parse under the RC-24a rules, and the same 14 listings have bids.
The consequence is that `seller_id` and `seller_type` are `None` for every listing in the fixture, so seller parsing is tested with hand-written records.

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
So RC-24a writes its own parser in `src/watch/yahoo_source.py`, deliberately mirroring the page-level checks of `parse_listings` (same messages where the situation is the same) and its record rules (`build_brand_url` digit check, `bool` is not an `int`, lone-surrogate check).
The record rules are expressed as Pydantic field types instead of hand-written checks (decision 2), but the rules themselves are the same.
The duplication is temporary: RC-24e removes the old parser along with the deal path, and RC-24e is weeks away (decision 3).

The watch package must not import `yahoo_scrape`, `db`, `sendemail`, `digest`, `ebay_pricing`, or `lambda_handler`, so it keeps working when RC-24e moves the old code.
It may import `http_retry`, which is shared infrastructure that stays, and `pydantic`.

### Interfaces

The code must run on Python 3.12 (the Lambda runtime in `template.yaml:159`) as well as the local 3.13.

#### `src/watch/listing.py`

`Listing` and `Category` are Pydantic models that share one configuration:

```python
model_config = ConfigDict(frozen=True, strict=True, extra="forbid")
```

- `frozen=True`: assigning to a field of a created instance raises `pydantic.ValidationError`, so no stage can quietly change a listing for the next one; with every field an immutable type (tuples, not lists), the whole record is read-only.
  Frozen instances are also hashable and compare equal when their fields are equal.
- `strict=True`: no type coercion, so the string `"3"` is not accepted as the number 3, `True` is not accepted as an `int`, `2.0` is not accepted as an `int`, `1` is not accepted as a `bool`, and a list is not accepted where a tuple is declared.
  Without strict mode Pydantic would accept data this spec rejects.
- `extra="forbid"`: an unknown keyword such as `display_name` raises instead of being silently dropped, which catches typos in later stages.

The fields, written with the reusable constrained types defined in the same module:

```python
class Category(BaseModel):
    id: int
    name: NonBlankText

class Listing(BaseModel):
    auction_id: AuctionId               # ASCII letters and digits only, at least one
    url: NonBlankText                   # auction or PayPay Flea Market URL built from auction_id
    title: Title                        # stripped, then not empty
    bid_count: NonNegativeInt           # 0 or more
    price_yen: PositiveInt              # current price (current bid for an auction), 1 or more
    buy_now_price_yen: PositiveInt | None
    is_fixed_price: bool | None
    is_fleamarket: bool                 # True only when isFleamarketItem is literally true
    end_time: UtcDatetime | None        # timezone-aware, converted to UTC
    image_url: NonBlankText | None
    category: Category | None           # the leaf category the seller chose
    category_path: tuple[Category, ...] # root first; empty when missing or malformed
    seller_id: NonBlankText | None
    seller_type: NonBlankText | None    # seen values: AUCTION, AUC_STORE, FLEAMARKET
    watch_count: NonNegativeInt | None
```

The constrained types are `typing.Annotated` aliases, so each rule is written once and reused by `_YahooRecord`:

| Type | Rule |
| --- | --- |
| `NonBlankText` | A `str` that contains at least one non-whitespace character and encodes to UTF-8 (a lone surrogate such as `"\ud800"` is rejected by an after validator, so the rule does not depend on Pydantic internals). |
| `Title` | `NonBlankText`, with surrounding whitespace stripped before the check. |
| `AuctionId` | A `str` matching `^[A-Za-z0-9]+$`. |
| `NonNegativeInt` | A strict `int` of at least 0. |
| `PositiveInt` | A strict `int` of at least 1. |
| `UtcDatetime` | A timezone-aware `datetime` (a naive one is rejected), converted to UTC by an after validator. |

Every field is required, including the ones that may be `None`, so whoever builds a `Listing` states every fact explicitly; in Pydantic 2 a field typed `X | None` with no default is required but may be `None`.
Instances are created with keyword arguments only, for example `Category(id=0, name="オークション")`, because Pydantic models do not take positional arguments.
`pydantic.ValidationError` is a subclass of `ValueError`, so code that catches `ValueError` also catches it; tests assert `pydantic.ValidationError` specifically.

A `Listing` holds only facts read from the source.
Anything a stage decides (a gate result, later a type bucket) is a separate record that points at the listing, so stages can be swapped or rerun without rebuilding listings, and a listing can never be half-updated.
Why every field now, when RC-24a only uses the bid count: the source is validated in one place, and RC-24b and RC-24c then add stages without changing the source.
`displayName` is not stored, because Yahoo masks it as `********`.
`seller_type` is kept as a fact from the source even though no seller-type gate is planned (decision 4).

`Listing` is deliberately strict everywhere and knows nothing about Yahoo.
The leniency the source needs (a broken optional field becomes `None` instead of hiding the listing) lives in `_YahooRecord` in `src/watch/yahoo_source.py`, so constructing a `Listing` directly with a bad value always raises, and a later source (or a test) cannot create an invalid listing.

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
- `check_record(record: object) -> RecordCheck`, where `RecordCheck` is a frozen dataclass with `listing: Listing | None` and `failed_fields: tuple[str, ...]` (decision 7).
  It never raises for any input: it validates the record with `_YahooRecord.model_validate(record)`, builds the `Listing` from the result, and catches only `pydantic.ValidationError` from either step, so a programming error still surfaces.
  On success, `listing` is the `Listing` and `failed_fields` is `()`.
  On failure, `listing` is `None` and `failed_fields` holds every failed field name once, sorted by Unicode code point (Python's default `str` order), following "Failed field names" below.
- `parse_record(record: object) -> Listing | None`: returns `check_record(record).listing`, for callers that need only the listing (rules below).
- `failed_field_names(error: pydantic.ValidationError, known_names: frozenset[str], prefix: str = "") -> tuple[str, ...]`: turns one `ValidationError` into field names by the rules in "Failed field names"; `check_record` uses it for both validation steps, and it is public so the fallback rules can be tested directly.
- `parse_page(html: str) -> ParsedPage`, where `ParsedPage` is a frozen dataclass with `listings: tuple[Listing, ...]` (page order, first occurrence of each `auction_id`), `record_count: int`, `invalid_count: int`, `duplicate_count: int`, `invalid_fields: tuple[tuple[str, int], ...]`, and `total_results: int | None`.
  `invalid_fields` pairs each failed field name with the number of invalid records that failed it, in the order of the skipped-records warning, and is `()` when no record is invalid.
- `fetch_most_bid_listings(yahoo_brand_id: str, *, max_pages: int = MAX_PAGES, sleep=time.sleep) -> SourceResult`, where `SourceResult` is a frozen dataclass with `listings: tuple[Listing, ...]`, `pages_fetched: int`, `record_count: int`, `invalid_count: int`, `duplicate_count: int` (within and across pages), and `page_cap_reached: bool`.
  `max_pages` must be an `int` (not `bool`) of at least 1, otherwise `ValueError`.
  It looks up `fetch_page` on the module at call time, so tests can replace it with `monkeypatch.setattr`.

**Record rules (`parse_record`).**
`_YahooRecord` is a private Pydantic model with the same configuration as `Listing` except `extra="ignore"`, because Yahoo records carry many keys RC-24a does not use.
Its fields use Yahoo's camelCase key names as validation aliases and reuse the constrained types from `src/watch/listing.py`.
A record that is not a `dict` fails `model_validate` with a `ValidationError`, so it is skipped like any other invalid record.

Required fields; if any is missing or wrong, validation fails and the record is skipped:

- `auctionId`: `AuctionId` (as `src/yahoo_scrape.py:176`).
- `title`: `Title` (stripped, not blank, encodes to UTF-8, as `src/yahoo_scrape.py:214-221`).
- `price`: `PositiveInt`.
- `bidCount`: `NonNegativeInt`; strict mode rejects `"3"`, `2.0`, and `True`.

Optional fields become `None` (or `()` for the path) when missing or wrong, and never make the record invalid, because in listing finding a broken decorative field must not hide a listing.
Each one is declared with one reusable wrapper, `Lenient[T]`: a `typing.Annotated` type with a default of `None` and a Pydantic wrap validator that runs the normal validation of `T` and returns `None` when it raises a validation error.
So the leniency is written once, and each field below states only its type:

- `buyNowPrice`: `Lenient[PositiveInt]`.
- `isFixedPrice`: `Lenient[bool]`, so only exactly `true` or `false` is kept.
- `isFleamarketItem`: `Lenient[bool]`; `is_fleamarket` is `True` only when the result is `True`, and `False` for anything else, including `None`.
- `endTime`: `Lenient` of a type whose before validator accepts only a `str`, parses it with `datetime.fromisoformat`, requires a UTC offset, converts it to UTC, and rejects a time that overflows when shown in JST (as `src/yahoo_scrape.py:197-208`).
  The before validator is needed because strict mode rejects a string for a `datetime`; using it instead of turning strict mode off for this field keeps Pydantic's own, much looser, date parsing out of the rules.
- `imageUrl`: `Lenient[NonBlankText]`.
- `category`: `Lenient[_YahooCategory]`, where `_YahooCategory` has `id: int` and `name: NonBlankText` and ignores extra keys.
- `categoryPath`: `Lenient[list[_YahooCategory]]`, converted to a `tuple` of `Category`; if any entry fails, the whole list fails, so the path becomes `()`, because a partial path could mislead the women's gate in RC-24b.
  It is declared as a `list` because strict mode rejects a list where a tuple is declared, and the JSON has a list.
- `seller`: `Lenient` of a small model with `userId: Lenient[NonBlankText]` and `type: Lenient[NonBlankText]`, so a `seller` that is not a dict gives `None` for both, and each value is kept or dropped on its own.
- `watchCount`: `Lenient[NonNegativeInt]`.

Whether strict mode accepts a `dict` for a nested model field is version behavior the implementer confirms with the pinned Pydantic; criteria 6, 8, and 11 fail if a nested `category` or `seller` dict is wrongly rejected.

The URL is `https://paypayfleamarket.yahoo.co.jp/item/<auction_id>` when `is_fleamarket` is `True`, otherwise `https://auctions.yahoo.co.jp/jp/auction/<auction_id>` (the same prefixes as `src/yahoo_scrape.py:37-38`).

**Failed field names (decision 7).**
A field name is taken only from the `loc` of each entry in `error.errors()`, never from its `input`, `msg`, or `ctx`, and never from the record, so no listing value (title, price, auction ID, seller) and no unknown key from Yahoo can reach a log.

- For an error from `_YahooRecord`, the name is `loc[0]`, which Pydantic reports as the Yahoo alias, for example `bidCount`.
  This was checked during planning with `pydantic==2.14.3`: a record with `bidCount` of `"3"` and no `title` gives the locations `("bidCount",)` and `("title",)`.
- An error whose `loc` is empty means the record itself has the wrong type (not a `dict`); its name is `(record)`.
  The parentheses cannot collide with a Yahoo key, which is camelCase.
- For an error raised while building the `Listing` from an already validated `_YahooRecord`, `check_record` passes `prefix="Listing."`, so the name is for example `Listing.url`.
  This should never happen, because both steps use the same constrained types; the prefix says the bug is in RainCheck, not in Yahoo's data.
- A `loc[0]` that is not in `known_names` (the `_YahooRecord` aliases for the first step, the `Listing` field names for the second) becomes `(other)`, so even unexpected Pydantic behavior cannot put input text in the log.
- Only `loc[0]` is used; deeper parts such as list indexes are dropped, and a field with several errors in one record is named once.
- The result is sorted by Unicode code point and has no repeated names.

In practice only the four required fields (`auctionId`, `title`, `price`, `bidCount`) and `(record)` can appear, because every optional field is `Lenient` and never fails.
The possible names are therefore a small closed set of RainCheck's own declarations, so the warning needs no cap on how many names it lists.

**Page rules (`parse_page`).**
Each failure raises `YahooSourceError` with a message that names the problem:

1. No `<script id="__NEXT_DATA__">`, or it is empty or whitespace: "Yahoo page has no __NEXT_DATA__ script; the layout may have changed".
2. The script is not valid JSON: "Yahoo __NEXT_DATA__ is not valid JSON", raised from the `json.JSONDecodeError`.
3. A key on `LISTING_PATH` is missing or a step is not a `dict`: the message names the dotted path and the key where it stopped.
4. The value at the path is not a `list`.
5. The list is empty while the parent's `totalResultsAvailable` is a positive `int` or `isFetching` is `true`: "reports results but ... is empty".
   An empty list otherwise returns a `ParsedPage` with no listings and counts of zero.
6. The list is not empty but no record is valid: "Yahoo listing records changed shape: 0 of N records were valid; invalid fields: F", where F is the field list described below, for example `Yahoo listing records changed shape: 0 of 100 records were valid; invalid fields: bidCount=100`.
   This is where a renamed required field shows up, because it makes every record invalid, so this message carries the field list as well (decision 7; where the list goes in this case is open question 1).
   No skipped-records warning is logged in this case, because the exception message already carries the same information.
7. The valid listings' bid counts are not in non-increasing page order: "Yahoo page is not sorted by bid count".
   Reason: the pagination stop rule depends on this order, and a silently ignored `select=3` would make the skeleton miss listings while looking healthy.
   Only order within one page is checked, because bids change between two page requests.

When some records are skipped, one warning is logged on the `watch.yahoo_source` logger: `Skipped I+D of N Yahoo listing records: I invalid, D duplicate`, followed, only when I is above 0, by `; invalid fields: F`.
F is the field list: `name=count` pairs joined by `, `, where count is the number of invalid records whose `failed_fields` contain that name.
A record that fails several fields counts once for each of them, so the counts can add up to more than I.
The pairs are ordered by count, highest first, then by name in Unicode code point order, so the most common cause comes first and `(record)` sorts before any camelCase name.
Duplicates are counted only among valid records, exactly as before, and never contribute field names.
For example, seven records of which four are invalid and one is a duplicate give `Skipped 5 of 7 Yahoo listing records: 4 invalid, 1 duplicate; invalid fields: bidCount=2, (record)=1, price=1, title=1`, and a page whose only skipped record is a duplicate gives `Skipped 1 of 3 Yahoo listing records: 0 invalid, 1 duplicate`.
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
- `run_gates(listings: Sequence[Listing], gates: Sequence[Gate]) -> tuple[ListingVerdict, ...]`: one verdict per listing in input order, each with the result of every gate; a failed gate does not stop the later gates from running on that listing (decision 5).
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
6. The fixture's first listing is `auction_id == "h1253314322"`, `bid_count == 46`, `price_yen == 26000`, `buy_now_price_yen is None`, `is_fixed_price is False`, `is_fleamarket is False`, `end_time == datetime(2026, 11, 28, 13, 22, 47, tzinfo=timezone.utc)`, `category == Category(id=2084199089, name="女性用")`, a `category_path` of six entries starting with `Category(id=0, name="オークション")` and ending with `Category(id=2084199089, name="女性用")`, `watch_count == 35`, and `seller_id is None` and `seller_type is None` (sanitized).
7. Every fixture listing with `isFleamarketItem` true has a URL starting `https://paypayfleamarket.yahoo.co.jp/item/`, and every other listing has a URL starting `https://auctions.yahoo.co.jp/jp/auction/`; all 29 flea market listings have `bid_count == 0`.
8. A hand-written record with `seller: {"userId": "testSeller1", "type": "AUC_STORE", "displayName": "********"}` parses to `seller_id == "testSeller1"` and `seller_type == "AUC_STORE"`, and `Listing.model_fields` has no field holding the display name.
9. `Listing` and `Category` are frozen: on a created `Listing`, `listing.bid_count = 5` raises `pydantic.ValidationError` and `listing.bid_count` keeps its old value; assigning to any other `Listing` field, or to `name` on a `Category` (including one inside `listing.category`), also raises `pydantic.ValidationError`.
10. `parse_record` returns `None`, without raising, for each of: a non-dict; a missing, empty, non-ASCII, or non-alphanumeric `auctionId` (including `"../x"`); a missing, blank, or non-string `title`; a title containing a lone surrogate; a `price` of `0`, `-5`, `"100"`, `1.5`, or `True`; a `bidCount` that is missing, `-1`, `"3"`, `2.0`, `None`, or `True`; and the inputs `None`, `[]`, and `"text"` as the whole record.
11. `parse_record` keeps the record and sets the field to `None` (or `()` for the path, `False` for `is_fleamarket`) for each of: `buyNowPrice` of `0`, `-1`, `True`, or `"5000"`; `isFixedPrice` of `1` or `"false"`; `isFleamarketItem` of `1` or `"true"`; `endTime` without an offset, unparsable, or `"9999-12-31T23:59:59-23:59"` (overflows in JST); an empty or non-string `imageUrl`; a `category` with a `bool` id or blank name; a `categoryPath` that is not a list, or that has one bad entry among good ones; a `seller` that is not a dict (both seller fields `None`), or a blank `userId` (only `seller_id` is `None`, a valid `type` is kept); a `watchCount` of `-1` or `True`.
12. A title with surrounding spaces is stored stripped.

**Page parsing failures**

13. `parse_page` raises `YahooSourceError` for: an empty string; a page without `__NEXT_DATA__`; a blank `__NEXT_DATA__`; truncated JSON (with a `json.JSONDecodeError` as `__cause__`); a missing `items` key (the message names the dotted path and `items`); a top-level JSON list; an object where the listing list should be; an empty list with `totalResultsAvailable` of 5; an empty list with `isFetching` true; and a list of three records that are all invalid (the message contains `0 of 3`).
14. An empty list with `totalResultsAvailable` of 0 returns a `ParsedPage` with no listings, all counts 0, and no warning.
15. A page whose valid listings have bid counts `[5, 3, 3, 0]` parses, and one whose valid listings have bid counts `[3, 5, 0]` raises `YahooSourceError` with "not sorted by bid count"; an invalid record between them does not count toward the order.
16. A page of four records, built with `make_record`, in this order: `a1` with 3 bids, `a2` with `bidCount` of `"3"`, `a3` with 2 bids, and `a1` again with 2 bids, returns the listings `a1` (the first occurrence) and `a3`, with `invalid_count == 1`, `duplicate_count == 1`, and `invalid_fields == (("bidCount", 1),)`, and logs exactly one warning whose message is exactly `Skipped 2 of 4 Yahoo listing records: 1 invalid, 1 duplicate; invalid fields: bidCount=1`.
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

**The `Listing` model on its own**

These build `Listing` and `Category` directly, not through `parse_record`, starting from one valid set of keyword arguments.

45. Strict mode: `Listing(..., bid_count="3")` raises `pydantic.ValidationError`, and the error's `loc` is `("bid_count",)`; so do `bid_count=True`, `bid_count=2.0`, `price_yen="100"`, `is_fleamarket=1`, `end_time="2026-11-28T13:22:47+00:00"` (a string), and `category_path` given as a `list` instead of a `tuple`.
46. Constraints: `Listing` raises `pydantic.ValidationError` for `bid_count=-1`, `price_yen=0`, `buy_now_price_yen=0`, `watch_count=-1`, `auction_id="../x"`, `auction_id=""`, `title="   "`, a title containing `"\ud800"`, `seller_id=" "`, a naive `end_time`, an unknown keyword `display_name="x"`, and a missing field (for example no `seller_id` argument at all); `Category(id=True, name="x")` and `Category(id=1, name="")` raise too.
47. Normalization and equality: `title="  Rick Owens  "` is stored as `"Rick Owens"`; an `end_time` of 22:22:47 at UTC+09:00 is stored as 13:22:47 with `tzinfo` UTC; two `Listing` instances built from the same arguments are equal and have the same `hash`.

**Dependencies**

48. `requirements.txt` contains exactly the lines `annotated-types==0.8.0`, `pydantic==2.14.3`, `pydantic_core==2.50.4`, and `typing-inspection==0.4.5`, still in alphabetical order; `requirements-cli.txt` no longer names any of those four packages; and every requirement line in `requirements.txt`, `requirements-cli.txt`, and `requirements-dev.txt` (ignoring comments, blank lines, and `-r` lines) is pinned with `==`.
49. In the test environment, `pydantic.VERSION == "2.14.3"`.
50. In a new Python 3.12 virtual environment, `python3.12 -m pip install -r requirements.txt` succeeds, `python3.12 -m pip check` reports no broken requirements, and `python3.12 -c "import pydantic_core"` succeeds; the implementer runs this and reports the output, and the verifier repeats it.

**Failed field names in the skipped-records warning**

These build records with `make_record` from `tests/rc24_pages.py`, because the fixture has no invalid record.

51. `check_record(make_record())` returns a `RecordCheck` whose `listing` is a `Listing` and whose `failed_fields == ()`.
    It returns `listing is None` and these `failed_fields` for each record: `bidCount` of `"3"` and `title` of `"   "` gives `("bidCount", "title")`; no `auctionId` and `price` of `0` gives `("auctionId", "price")`; every required field invalid (`auctionId="../x"`, `title=""`, `price=True`, `bidCount=-1`) plus every optional field invalid (as in criterion 11) gives exactly `("auctionId", "bidCount", "price", "title")`; and the inputs `"text"`, `None`, and `[]` each give `("(record)",)`.
    For each of these records, `parse_record` returns the same value as `check_record(...).listing`.
52. A page of seven records in this order: `a1` with 3 bids; `a2` with `bidCount` of `"3"`; `a3` with `bidCount` of `-1` and `title` of `"   "`; `a4` with `price` of `0`; `a1` again with 3 bids; the string `"text"`; and `a5` with 1 bid, returns the listings `a1` and `a5`, with `record_count == 7`, `invalid_count == 4`, `duplicate_count == 1`, and `invalid_fields == (("bidCount", 2), ("(record)", 1), ("price", 1), ("title", 1))`, and logs exactly one warning whose message is exactly `Skipped 5 of 7 Yahoo listing records: 4 invalid, 1 duplicate; invalid fields: bidCount=2, (record)=1, price=1, title=1`.
53. A page of three records, `a1` with 2 bids, `a2` with 1 bid, and `a1` again with 1 bid, has `invalid_fields == ()` and logs exactly one warning whose message is exactly `Skipped 1 of 3 Yahoo listing records: 0 invalid, 1 duplicate`.
54. A page of three records, each built with `make_record` and then given the key `bids` in place of `bidCount` (a simulated Yahoo rename), raises `YahooSourceError` whose message is exactly `Yahoo listing records changed shape: 0 of 3 records were valid; invalid fields: bidCount=3`, and logs no skipped-records warning; through `main`, stderr contains `Error: Yahoo listing records changed shape: 0 of 3 records were valid; invalid fields: bidCount=3`.
55. No value ever appears in the warning or the error.
    A page of four records: `a1` with 1 bid; a record with `auctionId` of `"secretid99"`, `title` of `"SECRET-TITLE-7f3a"`, and `price` of `"123456789"`; the string `"SECRET-STRING-5e1b"`; and a record with `auctionId` of `"secretid98"`, `title` of `"SECRET-TITLE-8b2c"`, no `bidCount`, and an extra key `"SECRET-KEY-9c2d"`, logs exactly one warning whose message is exactly `Skipped 3 of 4 Yahoo listing records: 3 invalid, 0 duplicate; invalid fields: (record)=1, bidCount=1, price=1`.
    None of the strings `secretid99`, `secretid98`, `SECRET-TITLE-7f3a`, `SECRET-TITLE-8b2c`, `123456789`, `SECRET-STRING-5e1b`, or `SECRET-KEY-9c2d` appears anywhere in the captured log text.
    The same page without the valid `a1` raises `YahooSourceError` whose message contains none of those strings.
56. `failed_field_names`, given a `ValidationError` from a small test model whose field `surprise` is not in `known_names`, returns `("(other)",)`; given an error from `Listing` with `known_names` set to the `Listing` field names and `prefix="Listing."`, returns for example `("Listing.bid_count",)` for an invalid `bid_count`; and an error with two entries for one field returns that field's name once.

## Edge cases

- **Empty results:** a brand with no listings returns an empty page when Yahoo reports 0 results (criterion 14), and the command prints only the funnel line with zeros.
  An empty array on a page that reports results is treated as layout drift (criterion 13).
- **Zero listings with bids:** the command prints only the funnel line and exits 0 (criterion 36); this is a normal day, not an error.
- **`None` or missing values:** a missing required field skips the record; a missing optional field becomes `None` (criteria 10 and 11).
  Built directly, a `Listing` has no defaults, so leaving out a field raises (criterion 46).
  The sanitized fixture has no seller data, so `seller_id` and `seller_type` are `None` throughout.
- **Network failure or bad HTTP status:** 429 and 5xx are retried at most twice by `http_retry`; transport errors are not retried.
  Either way the run fails with exit 1 and prints no survivors (criteria 19, 26, 38, 39).
- **Malformed input:** malformed pages raise `YahooSourceError`; a malformed record makes Pydantic raise `ValidationError` inside `check_record`, which returns no listing and the failed field names, so the record is skipped and counted, by field, in one warning and the run continues (criteria 10, 13, 16, and 51 to 53).
- **A renamed Yahoo field:** every record becomes invalid, so the page fails with a message that names the missing field and its count (criterion 54).
- **Listing data in logs:** the warning and the error contain only field names from RainCheck's own declarations and counts, never a value or an unknown key (criteria 55 and 56).
- **Coercible values:** a string such as `"3"` where a number belongs is rejected, never converted, by strict mode (criteria 10 and 45).
- **Wrong sort order:** a page that is not sorted by bids fails the run instead of returning a silently incomplete list (criterion 15).
- **Duplicates:** within a page and across pages, the first occurrence wins and duplicates are counted (criteria 16 and 25).
- **Page cap reached:** the run succeeds with what it has, logs a warning, and says so in the funnel line (criteria 24 and 37).
- **Flea market items:** they carry 0 bids on the live page and fail the bids gate like any other zero-bid listing; no special case.
- **Hostile titles:** control characters and terminal escape sequences cannot break the one-line-per-survivor output (criterion 35).
- **Bids changing between page requests:** handled by cross-page deduplication; the within-page order check deliberately ignores cross-page order.

## Test plan

- **Fixture:** the committed, sanitized `tests/fixtures/rc24/most_bid_rick_owens_2026-11-28.html` (see "Fixture privacy").
  It is already sanitized and committed on this branch, so the test-writer does not change it; criteria 1 and 2 guard that it stays sanitized.
- **Model tests:** `tests/test_rc24a_listing_model.py` builds `Listing` and `Category` directly from a `valid_listing_kwargs()` helper, overriding one argument per case (criteria 9 and 45 to 47).
  It asserts `pydantic.ValidationError`, not just `ValueError`, and checks the error's `loc` where a criterion names the field.
- **Requirements tests:** `tests/test_rc24a_requirements.py` reads the three requirements files as text; it needs no network (criteria 48 and 49).
- **Synthetic pages:** `tests/rc24_pages.py` provides `make_record(**overrides)` (a valid record with sensible defaults, such as `auctionId="a1"`, `title="Rick Owens test"`, `price=1000`, `bidCount=1`) and `make_page(records, *, total=None, sort="-BID_COUNT", is_fetching=False)`, which wraps records in a minimal HTML page with a correct `__NEXT_DATA__` path.
  Pagination tests use a dictionary from URL to page text as the fake `fetch_page`, and record every requested URL.
  `make_page` must accept non-dict entries (such as the string `"text"`) and records with a key removed or renamed, because criteria 51 to 55 need them.
- **Warning text:** criteria 16 and 52 to 55 compare the whole warning message with `==`, using `caplog` on the `watch.yahoo_source` logger, so a format change is a deliberate test change.
- **No network:** `tests/conftest.py` already blocks sockets and DNS; every test replaces `fetch_page` or `http_retry.request_with_retry`, and `sleep` is always injected as a recorder.
- **No database, no email:** criteria 42 and 43; `tests/conftest.py` already points `RAINCHECK_DB_PATH` at a temporary path and sets dry run.
- **Command tests** call `watch_run.main(argv)` in-process and use `capsys` for stdout and stderr; criterion 41 uses `pytest.raises(SystemExit)` and checks the code.
- **Verification (verifier stage):** run `.venv/bin/python src/watch_run.py --yahoo-brand-id 103538` once against the live site (a read-only GET of at most a few pages), check the funnel line is present and survivors have bids, and confirm no database file was created or touched.
  Also repeat the clean Python 3.12 install of criterion 50, and run `sam build --use-container --template-file template.yaml` to confirm the Lambda package still builds with Pydantic in `requirements.txt` (no deploy).

## Shared-file conflicts

RC-24a touches none of `src/schema.sql`, `src/db.py`, or `src/catalog.json`, so it may run in parallel with other features.
It adds lines to `README.md` and `docs/BACKLOG.md`, which other features may also edit, so expect a small merge to resolve if two branches edit the same section.
It also edits `requirements.txt` and `requirements-cli.txt`; any parallel feature that changes dependencies (for example a later RC-23 piece) must be merged one at a time with it, and the pins re-checked after the merge.
RC-24b and RC-24c both change `src/schema.sql` and `src/db.py` and must run one at a time, after RC-24a.

## Later pieces (outlines)

These are outlines only, so the whole direction can be reviewed now.
Each piece gets its own spec, with acceptance criteria and its own open questions, before it is built.

### RC-24b: shared gates, the watch config file, and gate reason recording

- **Goal:** add the remaining shared gates and record every gate result, so the daily funnel shows where listings drop out and whether something broke.
- **Gates:** not women's (by category path names such as 女性用 and レディース, which the fixture already shows, for example `Category(2084199089, "女性用")`); seller blocklist (by `seller_id`); brand negative keywords such as 風.
  Keyword gates reuse the NFKC and word-boundary rules of `src/matching.py` rather than a second matcher.
  Superseded on 2026-11-29 by D45 in `docs/specs/RC-24b-shared-gates.md`: the watch package carries its own small copy of those rules in `src/watch/keywords.py` and never imports `src/matching.py`.
- **Config file:** one file in the repository, for example `config/watches.toml`, listing each brand's Yahoo ID, women's category rules, negative keywords, and blocked sellers.
  It is validated at load with every problem reported at once, like `db.validate_catalog`.
  Questions for that spec: TOML (supports comments, so each keyword can carry its reason; read by the standard library `tomllib`) versus JSON (matches `src/catalog.json`, no comments); and how a blocked seller ID is kept out of the public repository, since seller IDs are personal data (for example a hash, or a private SSM parameter).
- **Storage:** schema version 6 with new tables only, for example `watch_runs` (one row per run with its funnel counts) and `watch_gate_results` (run, auction ID, gate, passed, reason).
  The migration only creates tables, so existing data is untouched; it still follows the backup-first upgrade procedure of earlier specs.
  Decided by Nick on 2026-11-28 (D28): bids above 0 acts as a pre-filter, so 0-bid listings are only counted in `watch_runs` and get no `watch_gate_results` rows; every later gate still runs on every listing that has bids.
  His reason: 0-bid listings were never really in consideration, and some sit unsold for years because they are overpriced, so storing them is noise.
  Questions for that spec: retention of gate rows, and whether a gate error counts as a failure or fails the run.
- **Touches:** `src/schema.sql`, `src/db.py`, `src/watch/`, `src/watch_run.py`, the new config file, tests.

### RC-24c1: bids email (split out of RC-24c on 2026-12-21)

Fully specified in `docs/specs/RC-24c1-bids-email.md`.
It takes the report-once storage, the email with its preview, and the review page nag in the subject (D42) from the old RC-24c outline.
Until RC-24c2 adds watches, "once per watch" means once per brand.

### RC-24c2: type classifier, watch routing, watch gates

The draft spec is `docs/specs/RC-24c2-types-and-skip-lists.md`, and it replaces this outline once approved.
It needs no schema change, although the "Touches" line below expected one.

- **Classifier:** the `auto_type.py` keyword rule first, the TF-IDF plus logistic regression model as fallback, as settled.
  The model is trained offline from the labeled data and saved as a versioned artifact in the repository; it is loaded only from that trusted path, because pickle-based formats run code on load.
  scikit-learn becomes a pinned dependency; the title-plus-description variant is decided by its measurement, and descriptions would add one request per listing.
- **Routing:** a watch is a brand plus a bucket; each listing goes to at most one watch.
- **Watch gates:** for example the Rick Owens sneakers out list (Hexa, adidas, Veja, Converse, in English and katakana such as アディダス, ヴェジャ, コンバース), read from the config file.
- **Email:** the RC-24c1 email then carries only what passed a watch.
  Because each listing goes to at most one watch within its brand, RC-24c1's once-per-brand record still means once per watch.
- **Touches:** `src/schema.sql`, `src/db.py`, `src/watch/`, `src/watch_run.py`, requirements files, tests.

### RC-24d: switch the daily Lambda to watches

- **Goal:** the scheduled run executes the watch pipeline instead of the eBay refresh and deal scrape.
- **Packaging:** a container-image Lambda in the project Region `us-east-2`, with the image in Amazon ECR, as Nick decided (accuracy from scikit-learn and hands-on ECR practice).
  The spec must confirm current limits from AWS documentation, including that a zip package is limited to 250 MB unzipped, which scikit-learn with NumPy and SciPy may not fit, while a container image may be up to 10 GB.
  The 840-second timeout stays.
- **Safety:** the old deal email is already off (D76), and this switch turns the daily schedule on again for the watch pipeline only; eBay tables and data are not touched; rollback is redeploying the previous zip version.
- **Review page and its failure marker (D41, D42, decided 2026-11-29):** on Lambda only `/tmp` is writable, and it does not survive between invocations, so this spec decides where the review page and the review page failure marker live and how an acknowledgment works there.
  The live daily email's subject carries the nag while failures are unacknowledged.
- **No repeated or double email (added 2026-12-21):** the spec must stop the Mac's local watch job when the Lambda takes over, and decide how the listings already recorded in the local `watch_emailed_listings` table (RC-24c1) reach production without uploading the local database, because an empty production table would email every current survivor again.
- **Touches:** `template.yaml`, `Makefile` or a new `Dockerfile`, `src/lambda_handler.py`, the README AWS sections, tests.

### RC-24e: park the old pricing and deal code

- **Goal:** move the deal path (`find_item_deals`, the deal parts of `src/digest.py`, `src/ebay_pricing.py`, and their tests) into its own folder, with its tests still running, so the active code is only the watch pipeline.
- **Rule:** no eBay table, migration, or data is changed or removed.
- **Parity test:** once `src/matching.py` is retired with the deal path, delete `tests/test_rc24b_matching_parity.py` (RC-24b decision D46).
- **Touches:** `src/yahoo_scrape.py`, `src/digest.py`, `src/ebay_pricing.py`, imports in `src/db.py` and `src/lambda_handler.py`, tests, README.

## Decisions on the RC-24a open questions

Nick settled the eight RC-24a questions on 2026-11-28 (questions 1 to 5 first, then questions 6 and 7, which came up while applying decision 2, then question 8, which came up while applying decision 7).
Each choice is recorded with his reason, so a later agent does not reopen it.

1. **Where the code lives: the `src/watch/` package plus `src/watch_run.py`.**
   Reason: a Python package organizes the code in a more understandable, digestible way.
2. **What a `Listing` is: a Pydantic model, frozen and strict, with the Pydantic version pinned.**
   Strict mode means the string `"3"` never becomes the number 3.
   Reason: less repetitive checking code, it scales to the formats coming next (the RC-24b watch config file and the classifier output), and Nick wants to learn the industry-standard tool; he wants the most flexible choice.
   Applied in "Dependencies", the `src/watch/listing.py` interface, the record rules, and criteria 9, 10, 11, and 45 to 50.
3. **Parser: a new parser in the watch package, not a helper shared with `src/yahoo_scrape.py`.**
   Reason: RC-24e is weeks away, not months, so the duplication is short-lived.
4. **Fixture: remove the whole seller section with the existing `strip_yahoo_seller_data`.**
   This is already applied to `tests/fixtures/rc24/most_bid_rick_owens_2026-11-28.html` and committed.
   Reason: whether a seller is a store or an individual does not matter to Nick, so no seller-type gate is planned.
5. **`run_gates` evaluates every gate on every listing.**
   Reason: the scale is tiny, so the extra checks and stored rows do not matter, and per-gate results help tuning.
6. **Record types: only `Listing` and `Category` are Pydantic models; `GateResult`, `ListingVerdict`, `ParsedPage`, `SourceResult`, and `RecordCheck` stay frozen standard-library dataclasses.**
   The other option was making every record type in `src/watch/` a frozen, strict Pydantic model.
   Reason: the data kept is identical either way (malformed Yahoo records are rejected by `Listing` in both options, and every valid listing's gate results are recorded in both), so Pydantic stays the guard for outside data and internal records stay plain.
   Applied in the `src/watch/gates.py` and `src/watch/yahoo_source.py` interfaces and criteria 28 and 29, which were already written this way.
7. **The skipped-records warning names the failing fields with counts, for example `invalid fields: bidCount=2, price=1`, taken from Pydantic's error locations (the Yahoo JSON field names), never including any field value or listing data.**
   The other option was keeping only the count warning `Skipped I+D of N Yahoo listing records: I invalid, D duplicate`.
   Reason: the daily log diagnoses itself; if Yahoo renames a field, the log says which one.
   Nick's example used `endTime`; in this design `endTime` is optional and lenient, so it never makes a record invalid and never appears, but the format is the one decided.
   Applied in `check_record`, `failed_field_names`, `ParsedPage.invalid_fields`, "Failed field names", page rule 6, the skipped-records warning, and criteria 16 and 51 to 56.

8. **When every record on a page is invalid, the failing field names go in the `YahooSourceError` message itself, for example `0 of 100 records were valid; invalid fields: bidCount=100`.**
   The other option was a fixed error message with the skipped-records warning logged just before it.
   Nick's reason: one line carries both the failure and its cause; it is resilient because Pydantic reports every failing field of every record, the run still fails loudly, and any later alert recognizes the failure by its error type, not its wording.
   Where: page rule 6 and criterion 54, which the Design already follows.

## Open questions

None; all eight RC-24a questions are settled above.

## Amendments

- **2026-11-28, review clarification:** The pagination stop rule considers every valid record before deduplication, including a zero-bid duplicate whose first occurrence had bids.
  First-occurrence listing data and the public record interfaces stay as specified; internal parsing must retain the information needed for this stop rule.
- **2026-11-28, safe diagnostic clarification:** The empty-page error names the results-reporting inconsistency without echoing the raw `totalResultsAvailable` value.
  A malformed metadata value must not enter the exception message or CLI stderr.
- **2026-11-28, scope clarification:** The file list includes the `AGENTS.md` planning and handoff updates already committed before implementation.
  Concurrent, uncommitted project-rule edits remain outside this feature's commits.

## Rollback

- **RC-24a:** revert the merge commit.
  It adds new files only, apart from `README.md`, `docs/BACKLOG.md`, and the moved Pydantic pins in `requirements.txt` and `requirements-cli.txt`; no database, Lambda, or template changed, so nothing else needs undoing.
  If a deploy happened between the merge and the revert, the Lambda zip carried an unused Pydantic, which the next deploy after the revert removes.
- **RC-24b and RC-24c:** described in their own specs; their schema changes add tables only, and version 5 code refuses a version 6 database, so a partial rollback fails loudly instead of corrupting data.
- **RC-24d:** redeploy the previous zip-based release; the old deal path is still present until RC-24e.
