# RC-24b: Shared gates, the watch config file, the photo review page, and gate result recording

**Status:** Approved by Nick on 2026-11-29 (decisions D28 to D47 applied); RC-24b1 (criteria 1 to 71) is built first, then RC-24b2 (criteria 72 to 105)

**Resolved, 2026-11-29:** Nick approved this spec for RC-24b1 and RC-24b2, built as two pull requests on branch `rc-24b-shared-gates` (D40).
**Backlog item:** RC-24 in `docs/BACKLOG.md`, pieces RC-24b1 and RC-24b2 (outlined in `docs/specs/RC-24-watch-pipeline.md`, "Later pieces")

## Summary

RC-24b turns the RC-24a walking skeleton into the first real filter stage of the watch pipeline.
It ships as two pull requests (D40).
RC-24b1 adds a watch config file at `config/watches.toml`, applies bids above 0 as a pre-filter, runs two shared gates (not women's, brand negative keywords with exceptions) on every listing that has bids, records a gate that raises as a failed result, and writes an HTML photo review page of every listing a negative keyword removed into a git-ignored folder.
The negative keywords gate uses a small matcher of its own inside `src/watch/`, so the watch package imports nothing from the old code (D45), and a parity test proves the copy behaves exactly like `src/matching.py` (D46).
A run with a gate error still finishes, then exits 3 (D43).
When the review page cannot be written, the run still finishes, and a marker file makes every later run nag until Nick runs `src/watch_run.py --ack` (D41, D42).
Every run exits 3 while that marker holds an unacknowledged failure, including the run whose page failed (D47).
RC-24b2 records each run, a snapshot of each listing with bids, and every gate result in three new tables at schema version 6, and moves the production database to version 6 right after its merge (D38).
The seller blocklist is deferred (D30).
The old deal path, the Lambda logic, and email are untouched.

## Motivation

RC-24a (merged in PR #43) prints every listing with at least one bid, so the 2026-11-28 saved page shows 14 survivors, including two women's items.
Nick's manual method (RC-24 spec, "The 2026-11-28 pivot") drops women's items and lines he dislikes before he looks at item types, and the pipeline cannot do that yet:

- `src/watch_run.py:40` hard-codes one gate, `BidsAboveZeroGate`, and there is nowhere to put brand settings such as negative keywords.
- `src/watch_run.py` takes the brand ID from the command line only; RC-24a's spec says RC-24b's config file becomes the source of brands for the watch path.
- Gate results exist only in memory (`src/watch/gates.py:31-38`), so there is no daily funnel to show where listings drop out or whether something broke (D16).
- `run_gates` lets an exception from a gate propagate (`src/watch/gates.py:58`), and RC-24a deferred to RC-24b what a gate error should do.
- Nick cannot read Japanese, so a keyword that wrongly removes a good listing would go unnoticed unless he can see what was removed, with a photo.

### Facts found while planning

These were measured on 2026-11-28 from committed data unless stated otherwise.

- **Fixture:** of the 100 listings in `tests/fixtures/rc24/most_bid_rick_owens_2026-11-28.html`, 14 have bids.
  Two of those 14 are in the category `女性用` (ID 2084199089): `h1253314322` (46 bids, a cardigan) and `n1253958788` (1 bid, a blouse sized IT40/DE36).
  No listing with bids contains `風`; the two fixture titles that contain it (`...ジオバスケット風 スニーカー...` and `Rick Owens DRKSHDW風 mega lace hexa`) both have 0 bids.
  Every listing in the fixture has an `image_url` on `https://auc-pctr.c.yimg.jp/`, so the review page can show a photo without any extra request by RainCheck.
- **Women's category IDs (D32):** four general women's categories are the same for every brand; Nick verified them on Yahoo on 2026-11-28: 23288 `レディースファッション`, 23312 `レディースシューズ`, 2084005069 `レディースバッグ`, and 2084005204 `女性和服、着物`.
  Brand branches under `ブランド別` (23172) may also have their own `女性用` node: Rick Owens has 2084199089 (under `リックオウエンス` 2084199087, next to `男性用` 2084199088 and `その他` 2084199090), Dior has 2084027663, and Chrome Hearts has no `女性用` branch.
  Only Rick Owens is in the RC-24b config; the Dior ID is recorded here for when Dior is added.
- **Known gap in the women's rule:** some brand branches are not split by gender, for example Dior's `かばん、バッグ`, `靴`, and `服飾小物`.
  A women's item in such a branch has no women's category anywhere in its path, so it passes any category rule; only RC-24c's classifier or a later image model can catch it.
- **The D20 seller candidates only sell PayPay Flea Market items:** every listing in the labeled Rick Owens sold data from the three candidate sellers has an auction ID starting with `z` and exactly 1 "bid", which is how flea market purchases appear in sold data.
  On the live most-bid page, flea market items show 0 bids (RC-24a Motivation; all 29 in the fixture do), so the D28 pre-filter already removes every listing these sellers have posted.
  Among real auctions in the labels, no seller has more than one replica label.
  So a seller blocklist built from today's labels would remove 0 listings from today's stream, which is why it is deferred (D30).
- **Seller IDs in the labeled data:** they are removed from `eval/sneaker_labeling` in the separate branch `remove-seller-ids` (D29), not in RC-24b.
  This spec stores no seller value anywhere, so the blocklist's privacy design waits for the blocklist itself.
- **`風` on the labels:** 9 of the 873 labeled titles contain `風`; 8 are labeled replica and 1 undesirable, and none contains `風合い`.
  The broader risk is real for other short keywords: 41 labeled titles contain `ドローストリング` (drawstring), which contains `リング` (ring), and 30 of those are labeled yes.
  `ストール` (stole) does not occur inside `ドローストリング`; only `リング` does, and the 2 labeled titles containing `ストール` are real stoles.
- **A version 6 database is refused by the deployed release:** the Lambda rejects any downloaded database whose `user_version` differs from its own `SCHEMA_VERSION` (`src/lambda_handler.py:96`), and so does the live keyword command (`src/live_keywords.py:100`).
  The Lambda zip copies `src/db.py` and `src/schema.sql` (`Makefile:9`), so a deploy from `main` after RC-24b2 ships version 6 code even though no Lambda logic changes; D38 handles this.

## Scope

### Settled decisions

These were decided by Nick before this spec and are not reopened here.

- **D10, strangler fig:** the watch pipeline is built alongside the old deal path, and the daily Lambda switches only once it works.
  Reason: alerts never stop and every pull request stays small.
- **D11, swappable stages behind small interfaces:** source, gates, classifier, notifier, and storage are separate stages sharing one `Listing`; seams go only where change is likely.
  Reason: stages can be swapped or rerun without rebuilding listings, and YAGNI keeps the seams few.
- **D14, watch settings live in a config file in the repository:** list changes arrive as proposals Nick approves, never automatically.
  Reason: Nick wants to approve every list change, proposals can arrive as pull requests, and he is not yet confident in automatic changes.
- **D15, new tables for the watch path:** the old `listings` table and the deal path are untouched.
  Reason: the new path cannot affect the old deal path during the switch.
- **D16, gate output is pass or fail plus a short reason:** results are recorded per listing per gate per run and counted into a daily funnel.
  Reason: the funnel detects breakage and guides keyword tuning.
- **D20, seller blocklist rule:** a seller qualifies for blocking with at least 3 replica labels that are at least 80% of that seller's labeled listings; a block is a list entry with its evidence and a date, proposed for Nick's approval.
  The rule stands, but the blocklist itself is deferred (D30).
  Reason: 2 replica labels risks false positives while the replica logic isn't perfect yet, and the 80% condition protects big sellers who slipped once (3 replicas out of 30 listings is 10%, not blocked).
- **D24, every gate checks every listing (from the pre-filter on, every listing with bids):** so per-gate results show what each gate alone removes.
  Reason: the scale is tiny, so the extra checks and stored rows do not matter, and per-gate results help tuning.
- **D28, bids above 0 is a pre-filter:** zero-bid listings are only counted, in the per-run record, and get no stored rows of any kind; every later gate runs on every listing that has bids.
  Reason: zero-bid listings were never really in consideration, and some sit unsold for years because they are overpriced, so storing them is noise.
- **The RC-24a decisions (D19 and D21 to D27) stand:** the `src/watch/` package plus `src/watch_run.py`; `Listing` and `Category` as frozen, strict Pydantic models with Pydantic pinned; the new parser; the sanitized fixture; every gate on every listing; internal records as frozen standard-library dataclasses; failing field names in the skipped-records warning; and field names inside the all-invalid page error.
  They are recorded with reasons in `docs/specs/RC-24-watch-pipeline.md`, "Decisions on the RC-24a open questions".
  Pydantic validating the config file follows decision 2's reason (it scales to the RC-24b config file).

### Decisions on the RC-24b open questions

Nick answered the eleven open questions of the first draft, and on 2026-11-29 the questions of the second draft (D41 to D45) and of the third draft (D46 and D47); the IDs are the ones on the Notion "Design Decisions" page.

- **D29 (labeled data privacy):** seller IDs are removed from `eval/sneaker_labeling` in the separate branch `remove-seller-ids`, not in RC-24b.
  Reason: the project rule that no personal data is committed (RC-24a "Fixture privacy"), handled in its own small pull request.
- **D30 (question 7, seller blocklist now or later):** deferred.
  Reason: it removes nothing today (all three candidates sell only flea market items, which the bids pre-filter drops; no real-auction seller has more than 1 replica label), and catching replicas in real auctions needs the image model first.
  Questions 2 (how blocked seller IDs stay out of the public repository) and 8 (whether RC-24b computes block proposals) are deferred with it.
  Note for later: when the blocklist returns it should be global across the site, not per brand, and it should not live in the per-brand watch config.
- **D31 (question 1, config format):** TOML, at `config/watches.toml`, read with the standard library `tomllib`.
  Reason: readability (comments beside IDs, real dates); no tool needs to write the file.
- **D32 (question 3, how not women's decides):** IDs decide, names warn.
  The config lists the four general women's category IDs once for every brand, plus each brand's own `女性用` ID if it has one.
  A listing whose category path has a women's-sounding name (`女性用`, or a name starting with `レディース` or `女性`) that is not configured logs one warning naming that category ID.
  The known gap (brand branches not split by gender) is recorded in "Facts found while planning".
  Reason: Nick picked it without stating a reason; recorded as the option's stated strength: exact decisions that survive a Yahoo rename, plus an automatic heads-up when a new brand's `女性用` ID is missing (adding Dior would surface 2084027663).
- **D33 (question 4, negative keyword matching):** plain matching with `src/matching.py` plus an exception list per keyword, for example `風` with `unless = ["風合い", "防風"]`; a match that falls fully inside an exception does not count.
  Reason: exact, readable fixes for known false matches, reviewed like any other list change, with no heavy new dependency such as a Japanese word splitter.
  D45 later settled where the matching code lives: a copy inside `src/watch/`, not an import of `src/matching.py`.
- **D34 and D35 (new, a review step in RC-24b):** each run writes an HTML photo review page into a git-ignored folder, listing every listing removed by a negative keyword with its cover photo, the keyword that matched, a link to the listing, and the title.
  Every scraped value is escaped with `html.escape(..., quote=True)`, and only `http` and `https` URLs are used for links and images.
  The page uses only data the run already has in memory.
  Reason: Nick cannot read Japanese, so he needs the photo to judge a removal, and Chrome can translate the titles on the page.
- **D36 (question 5, gate row retention):** keep gate rows (and snapshots) forever, with no deletion code.
  Reason: at today's volume the size is negligible; revisit when the source scales up.
- **D37 (question 6, a gate that raises):** the error is recorded as a failed result with a reason like `error: KeyError`, the run continues, the funnel line gets an `errors=` count, and the errored listing also appears on the photo review page on its own "gate error" card.
  Reason: one bad listing should not stop the day; more logged failures are louder and more useful.
- **D38 (question 9, when production moves to version 6):** at the RC-24b2 merge, through the backup-first procedure, redeploying the unchanged Lambda from `main`.
  Reason: it isolates the database change from RC-24d's bigger switch and keeps `main` deployable.
- **D39 (question 10, what the stored rows show):** also store a per-run snapshot of each listing with bids (title, bid count, price, leaf category ID, photo URL), and gate rows reference the snapshot rather than repeating it (normalized).
  Zero-bid listings still get no rows (D28).
  Reason: training data for text and image models, from both passed and removed listings.
- **D40 (question 11, how many pull requests):** two.
  RC-24b1 is the config, the gates, and the photo review page, with no shared database files.
  RC-24b2 is schema version 6 with three tables (runs, listing snapshots, gate results), the migration, recording, and the production procedure.
- **D41 (second draft question 1, the review page cannot be written):** the run finishes: the survivors and the funnel line are printed and (from b2) the run is stored, and the warning is severe (D42).
  Reason: a file problem should not throw away the day's survivors and data, and the stored snapshots can rebuild the page later.
  Context: on Lambda only `/tmp` is writable, so the page's home changes in RC-24d.
  Applied in "When the review page cannot be written", "Run order", and criteria 60 to 65 and 101.
- **D42 (how severe):** a nagging latch.
  When the page cannot be written, the run writes a small marker file, git-ignored and next to the review folder, recording the run and its date.
  Every later run still runs, but prints `REVIEW PAGE MISSING SINCE <date>, run --ack after checking` on stderr and adds `unacked_review_failures=<n>` to the funnel line, until Nick runs the new `src/watch_run.py --ack`, which clears the marker and fetches nothing.
  If the marker itself cannot be written, the run says so in one explicit stderr line; there is no further latch.
  Once a daily email exists (the RC-24c preview, the RC-24d live email), the nag also goes in the email subject; that is recorded in the RC-24c and RC-24d outlines in `docs/specs/RC-24-watch-pipeline.md` and is not RC-24b work.
  Reason: no lost listings, and the nag cannot be missed.
  Applied in "When the review page cannot be written", "Run order", and criteria 48 to 50 and 60 to 67.
- **D43 (second draft question 2, exit code with gate errors):** a run that recorded any gate error exits 3 ("finished with errors") after everything is stored, written, and printed; 1 stays a real failure, and 0 is a clean run.
  Reason: louder, so anything watching exit codes can tell "completed with errors" apart from a failure and from a clean run.
  Applied in "Exit codes" and criteria 55 and 100.
  D47 later added a second reason to exit 3: an unacknowledged review page failure.
- **D44 (allow lists for hype brands):** positive keywords (allow lists) for brands such as Supreme are deferred.
  The config shape stays extensible: each brand is its own TOML table whose optional keys default to empty, so a later optional key such as an allow list can be added to one brand without changing any existing entry.
  Until that key is designed, `extra="forbid"` rejects it like any unknown key.
  Reason: perfect Rick Owens first.
- **D45 (where the keyword matching code lives):** `src/matching.py` is not modified.
  A small self-contained matcher in `src/watch/keywords.py` copies the needed behavior (NFKC normalization, lowercase, the ASCII word-boundary rule of `src/matching.py`, plain substrings for Japanese, plus match spans for the exception lists) instead of importing `src/matching.py`.
  Reason: lowest coupling (the watch package depends on nothing in the old code), the live jobs stay untouched as in D22, and the watch matching has its own reasons to change (Single Responsibility Principle); about 20 duplicated lines remain until RC-24e.
  Applied in "The watch keyword matcher", "Files touched", "Shared-file conflicts", and criteria 21 to 25, 69, and 70.
  D46 adds a parity test, so a reason to change becomes a deliberate, reviewed change rather than drift.
- **D46 (2026-11-29, a parity test against `src/matching.py`):** a test runs the same titles and keywords through `src/watch/keywords.py` and through the public `title_matches` of `src/matching.py` and fails if any result differs.
  Exception lists are watch-only, so they are not part of parity; they are checked after it by the gate's own criteria.
  Tests may import `src/matching.py`; `src/watch/` and `src/watch_run.py` still may not (criterion 69).
  An intended difference later is made by changing the copy and the parity test in the same pull request, so it is visible in review.
  The parity test is deleted when RC-24e retires `src/matching.py`.
  Reason: Nick wants a guarantee that the copy behaves exactly like `src/matching.py`, so any intended difference becomes a deliberate, reviewed change.
  Applied in "The watch keyword matcher", "Files touched", "Test plan", and criteria 26 and 27.
- **D47 (2026-11-29, exit codes after a review page failure):** every run exits 3 while the failure marker holds any unacknowledged failure, until `--ack` clears it; the run whose page could not be written also exits 3.
  An unreadable marker counts as an unacknowledged failure, and so does this run's failure when it could not be added to the marker.
  Gate errors still exit 3 (D43); 1 stays a real failure and wins over 3, so a run that fails for another reason while the marker is unacknowledged exits 1; `--ack` exits 0 on success.
  Options considered: exit 3 only for the failing run (later runs exit by their own result); exit 0 for the failing run, keeping 3 for gate errors only; exit 3 on every run until `--ack`.
  Reason: loudness; Nick wants to be pressured to fix it.
  Applied in "Exit codes", "Run order", "Edge cases", the verification plan, and criteria 55 and 60 to 66.

### Pull requests

| Part | What | Shared files? | Criteria |
| --- | --- | --- | --- |
| **RC-24b1** | Config file and loader, bids pre-filter, not women's gate with the unconfigured-name warning, the watch keyword matcher with its parity test against `src/matching.py` and the negative keywords gate with exceptions, gate errors as failed results with exit 3, the photo review page and its failure marker with `--ack` and exit 3 until acknowledged, new command output. Writes no database. | No | 1 to 71 |
| **RC-24b2** | Schema version 6 (three tables), `record_watch_run`, the command checks the database and records each run, test updates for the version bump, the upgrade procedure, and the production upgrade right after merge. | Yes (`src/schema.sql`, `src/db.py`) | 72 to 105 |

RC-24b1 prints the funnel line without `run=`; RC-24b2 adds `run=`.
RC-24b2 starts from `main` after RC-24b1 merges.

### In scope

- RC-24b1:
  - The watch config file `config/watches.toml`, with the four general women's category IDs and Rick Owens as its one brand.
  - `src/watch/config.py`: Pydantic models for the config, `load_watch_config`, and `WatchConfigError`, reporting every field problem at once.
  - In `src/watch/gates.py`: `apply_bids_prefilter`, `NotWomensGate` with its warning, `KeywordRule`, `NegativeKeywordsGate`, an `error` flag on `GateResult`, and the D37 error rule in `run_gates`.
  - `src/watch/keywords.py`: `normalize_text` and `keyword_spans`, a self-contained copy of the `src/matching.py` matching rule with match spans (D45).
  - `tests/test_rc24b_matching_parity.py`: the parity test against `src/matching.py` (D46).
  - `src/watch/pipeline.py`: building the shared gates for one brand in a fixed order and running the shared stage.
  - `src/watch/review_page.py`: rendering and writing the photo review page.
  - `src/watch/review_latch.py`: the review page failure marker: reading, adding a failure, clearing, and the nag line (D42).
  - `src/watch_run.py`: reads the brand from the config, runs the pre-filter and shared gates, writes the review page, records a page failure in the marker, nags while the marker has unacknowledged failures, prints survivors and an extended funnel line, exits 3 after a gate error or while the marker has unacknowledged failures, and gains `--ack`.
  - `.gitignore`: the review page folder `watch_review/` and the marker `watch_review_missing.json` with its temporary files.
  - README: the watch section explains the config file, the review page, gate errors, the exit codes, the marker, and `--ack`.
- RC-24b2:
  - Schema version 6 with three new tables, `watch_runs`, `watch_run_listings`, and `watch_gate_results`, created by migration 6 and by `src/schema.sql`; `db.WatchRunSummary`, `db.WatchListingSnapshot`, `db.WatchGateRow`, and `db.record_watch_run`.
  - `src/watch_run.py` checks the database before fetching and records each run.
  - Updates to existing tests that hard-code schema version 5 or RC-24a's read-only behavior (listed in "Files touched").
  - The backup-first upgrade procedure in the README, and the production upgrade run with Nick right after merge (D38).

### Out of scope

- The seller blocklist, its config entries, its privacy handling, and block proposals (D30; questions 2 and 8 deferred).
  When it returns it is global across the site, not per brand, and not in the per-brand watch config.
- Type classification, broad type buckets, routing to watches, and per-watch gates such as the Rick Owens sneakers out list (RC-24c).
- Report-once storage, any email, digest, or preview content (RC-24c).
- Any change to `src/lambda_handler.py`, `template.yaml`, `Makefile`, EventBridge, S3 layout, SSM, or ECR, and any new Lambda behavior (RC-24d).
  The D38 production upgrade redeploys the existing Lambda logic with version 6 `src/db.py`; that is a redeploy, not a Lambda change.
  Where the Lambda puts the review page and the review page failure marker is RC-24d's question: on Lambda only `/tmp` is writable, and it does not survive between invocations, so a marker there could not nag (D41, D42).
- Putting the review page nag in an email subject: RC-24c (preview email) and RC-24d (live email), as recorded in their outlines (D42).
- A tool that rebuilds a missing review page from the stored snapshots (D41 notes it is possible; nothing in RC-24b builds it).
- Positive keywords (allow lists) for any brand, for example Supreme (D44).
- Any change to the deal path: `src/yahoo_scrape.py`, `src/digest.py`, `src/ebay_pricing.py`, `src/sendemail.py`, `src/listing_images.py`, `src/live_keywords.py`, `src/reports.py`, `src/catalog.json`, the `listings`, `listing_matches`, `items`, `item_keywords`, `brands`, and `ebay_listing_prices` tables, and migrations 1 to 5.
- Any change to `src/matching.py` or `tests/test_matching.py` (D45); the watch package carries its own copy of the rule in `src/watch/keywords.py`, checked against `src/matching.py` by a parity test (D46).
- Comparing exception lists (`unless`) with `src/matching.py`: they are watch-only, and `src/matching.py` has no equivalent (D46).
- Any change to `src/http_retry.py`, `src/watch/listing.py`, or `src/watch/yahoo_source.py`.
- Automatic changes to any list: RC-24b never edits the config file.
- Review cards for listings removed by the not women's gate; the page shows negative keyword removals and gate errors only (D34).
- Downloading or storing photos: the page links to Yahoo's image URLs, which the browser loads when Nick opens the page, and which may stop working after a listing ends.
- Deleting old review pages or old database rows (D36).
- A funnel report query or `reports.py` command over the new tables.
- Recording failed runs: a run that fails writes nothing to the database (see "Run order").
- Removing seller IDs from `eval/sneaker_labeling` (D29, branch `remove-seller-ids`).
- Multiple brands in one invocation, and a trusted-seller rule.
- New dependencies: `tomllib`, `html`, `json`, `tempfile`, and `urllib.parse` are standard library, and Pydantic is already pinned.

## Design

### Files touched

| File | Part | Change |
| --- | --- | --- |
| `config/watches.toml` (new) | b1 | The watch config: the four general women's category IDs, and Rick Owens with its `女性用` ID and the `風` negative keyword with its exceptions, reason, and date. |
| `src/watch/config.py` (new) | b1 | `CONFIG_PATH`, the Pydantic config models, `LoadedWatchConfig`, `WatchConfigError`, `load_watch_config`. |
| `src/watch/gates.py` | b1 | Adds `PrefilterResult`, `apply_bids_prefilter`, `NotWomensGate`, `KeywordRule`, `NegativeKeywordsGate`; `GateResult` gains `error: bool = False`; `run_gates` turns a gate exception into an error result. Existing names and behavior are otherwise unchanged. |
| `src/watch/keywords.py` (new) | b1 | `normalize_text` and `keyword_spans`: a self-contained copy of the `src/matching.py` rule with match spans; imports only the standard library (D45). |
| `src/watch/pipeline.py` (new) | b1 | `build_shared_gates`, `SharedStage`, `run_shared_stage`. |
| `src/watch/review_page.py` (new) | b1 | `REVIEW_DIR`, `render_review_page`, `write_review_page`. |
| `src/watch/review_latch.py` (new) | b1 | `MARKER_PATH`, `ReviewFailure`, `ReviewMarkerState`, `ReviewMarkerError`, `read_review_marker`, `add_review_failure`, `clear_review_marker`, `nag_line` (D42). |
| `src/watch_run.py` | b1, b2 | b1: config, pre-filter, shared gates, review page, the marker and nag line, `--ack`, exit 3 for gate errors and unacknowledged page failures, new funnel line, new error lines. b2: database check, `load_dotenv()`, recording, `run=`, the run ID in a marker entry. |
| `.gitignore` | b1 | Adds `watch_review/` and `watch_review_missing.json*` with a comment. |
| `src/schema.sql` | b2 | Header says version 6; adds `watch_runs`, `watch_run_listings`, and `watch_gate_results`. |
| `src/db.py` | b2 | `SCHEMA_VERSION = 6`, `MIGRATIONS[6]`, `WatchRunSummary`, `WatchListingSnapshot`, `WatchGateRow`, `record_watch_run`. |
| `README.md` | b1, b2 | b1: watch section explains the config file, the review page, gate errors, the exit codes 0, 1, 2, and 3, the marker, and `--ack`. b2: the database requirement, recording, and the version 6 upgrade procedure. |
| `docs/BACKLOG.md` | b1 | RC-24b "Touches" line. |
| `tests/conftest.py` | b1 | An autouse fixture points `watch.review_page.REVIEW_DIR` at a folder in `tmp_path` and `watch.review_latch.MARKER_PATH` at a file in `tmp_path`, so no test writes into the repository. |
| `tests/rc24b_config.py` (new) | b1 | `config_text(**overrides)` and `write_config(path, text)` helpers that build valid TOML for tests. |
| `tests/rc24b_html.py` (new) | b1 | Test helpers that build listings and shared stages, and an `html.parser` reader for the review page (added by the test-writer; amendment 2026-11-29). |
| `tests/test_rc24b_config.py`, `tests/test_rc24b_keywords.py`, `tests/test_rc24b_gates.py`, `tests/test_rc24b_review_page.py`, `tests/test_rc24b_review_latch.py`, `tests/test_rc24b_cli.py` (new) | b1 | The RC-24b1 criteria except 26 and 27. |
| `tests/test_rc24b_matching_parity.py` (new) | b1 | Criteria 26 and 27, the parity test (D46); the only RC-24b test file that imports `matching`, kept separate so RC-24e deletes it in one step. |
| `tests/test_rc24a_cli.py` | b1, b2 | b1: every `main` call gets a test config; RC-24a criteria 33, 34, 36, 37 (exact output), and 42 (imports) are superseded by RC-24b criteria 51, 52, 58, 59, and 69 and updated to match; RC-24a's argument criteria (usage errors exit 2) still hold, although the usage text now shows the `--ack` group. b2: every `main` call also gets a version 6 database; RC-24a criterion 43 (no database) is superseded by criterion 94. |
| `tests/test_rc24a_gates.py` | b1 | The gate error half of `test_rc24a_c30_no_gates_passes_and_gate_errors_propagate` expects an error result instead of a propagated exception (criterion 34). |
| `tests/rc24b_db.py` (new) | b2 | `build_v5_database(path)`: the version 5 schema from `tests/fixtures/db/schema_v5.sql` with rows in all six tables, stamped 5. |
| `tests/fixtures/db/schema_v5.sql` (new) | b2 | An exact copy of `src/schema.sql` as of `ac085e6` (version 5), frozen for migration tests. |
| `tests/test_rc24b_schema_v6.py`, `tests/test_rc24b_recording.py`, `tests/test_rc24b_upgrade.py` (new) | b2 | The RC-24b2 criteria. |
| `tests/test_rc22_schema_v5.py` | b2 | Assertions of "current version is 5" become relative to `db.SCHEMA_VERSION`; "version 6 is newer" becomes `db.SCHEMA_VERSION + 1`; the constant check `== 5` moves to criterion 72. Historical facts (a version 4 database migrates and keeps its rows) stay. |
| `tests/rc22_fixtures.py` | b2 | Fixture databases built from `src/schema.sql` are stamped 6 instead of 5, and the module docstring says so. |
| `tests/tools/build_bench_db.py`, `tests/test_rc22_bench_builder.py` | b2 | The benchmark database is stamped 6, and the test expects 6. |
| `tests/dbhelpers.py` | b2 | `TABLE_ORDER` gains `watch_runs` (`id`), `watch_run_listings` (`run_id, auction_id`), and `watch_gate_results` (`run_id, auction_id, gate`). |
| `tests/test_migration.py` | b2 | `TABLES` includes the three new tables, so the fresh versus migrated shape comparison covers them. |

### The watch config file (D31, D32, D33)

`CONFIG_PATH` is `<repository root>/config/watches.toml`, computed from `src/watch/config.py`'s location and looked up at call time, so tests can replace it (the `db.CATALOG_PATH` pattern, `src/db.py:20`).
The committed file:

```toml
# Watch settings for the RC-24 watch pipeline (docs/specs/RC-24b-shared-gates.md).
# Every change to a list is proposed in a pull request and approved by Nick (D14).

[not_womens]
# Women's categories that are the same for every brand, checked on Yahoo on 2026-11-28 (D32).
category_ids = [
    23288,       # レディースファッション
    23312,       # レディースシューズ
    2084005069,  # レディースバッグ
    2084005204,  # 女性和服、着物
]

[brands.rick_owens]
name = "Rick Owens"
yahoo_brand_id = "103538"
womens_category_ids = [2084199089]  # 女性用 under リックオウエンス

[[brands.rick_owens.negative_keywords]]
keyword = "風"
unless = ["風合い", "防風"]  # 風合い = texture, 防風 = windproof
reason = "-style: marks a lookalike; 8 of 9 labeled titles with it are replicas"
added = 2026-11-28
```

The models are Pydantic models with `ConfigDict(frozen=True, strict=True, extra="forbid")`, like `Listing`, so a typo such as `negative_keyword` is an error instead of silently meaning "no keywords".
TOML gives native `str`, `int`, `list`, and `datetime.date` values, so strict mode needs no conversions.

```python
class NegativeKeyword(BaseModel):
    keyword: str                        # see rules below
    unless: tuple[str, ...] = ()        # exceptions (D33)
    reason: str                         # stripped, not blank, at most 200 characters
    added: date                         # a TOML date, not a string and not a datetime

class NotWomensConfig(BaseModel):
    category_ids: tuple[int, ...]       # the general women's categories, same for every brand

class BrandConfig(BaseModel):
    name: str                           # stripped, not blank
    yahoo_brand_id: str                 # non-empty ASCII digits, the build_most_bid_url rule
    womens_category_ids: tuple[int, ...] = ()   # the brand's own 女性用 ID, if it has one
    negative_keywords: tuple[NegativeKeyword, ...] = ()

class WatchConfig(BaseModel):
    not_womens: NotWomensConfig
    brands: dict[str, BrandConfig]      # key: ^[a-z][a-z0-9_]{0,39}$
```

Strict mode rejects a list where a tuple is declared, so the tuple fields accept the parsed list through a before validator that converts only a `list` to a `tuple`; every other type still fails.

**Validation rules.**

- `brands` has at least one entry; each key matches `^[a-z][a-z0-9_]{0,39}$`.
- `name` values are unique across brands, and so are `yahoo_brand_id` values.
- Category IDs, in both `not_womens.category_ids` and each brand's `womens_category_ids`: each is a strict `int` (not `bool`) of at least 1, with no duplicates within a list.
  None may be `23000` (`ファッション`) or `23172` (`ブランド別`), because every listing from the most-bid source has `23000` in its path (`auccat=23000` in `MOST_BID_URL`) and every brand-branch listing has `23172`, so either would remove nearly everything; `0` (the root `オークション`) is already excluded by the minimum of 1.
- `not_womens.category_ids` has at least one ID; a brand's `womens_category_ids` may be empty (Chrome Hearts has no `女性用` branch).
- No brand lists an ID that is already in `not_womens.category_ids`, so each ID is configured in exactly one place.
- `keyword`: a `str` that is not blank after stripping, at most 40 characters, with no character of Unicode category `Cc`; it is stored as written.
  Within one brand, no two keywords are equal after `unicodedata.normalize("NFKC", k).strip().lower()`, so `ＲＩＣＫ` and `rick` count as duplicates.
  The 40-character cap keeps the gate reason within `GateResult`'s 80 characters.
- Each `unless` entry follows the same text rules as `keyword` (not blank, at most 40 characters, no `Cc` character), and, compared after `keywords.normalize_text`:
  - it contains the keyword (an exception that cannot contain a match can never apply, so it is a mistake);
  - it is not equal to the keyword (that would cancel every match);
  - no two entries of one keyword are equal.
- Unknown keys anywhere are errors, including a `blocked_sellers` key in a brand (the blocklist is deferred, D30).

**Loading.**
`load_watch_config(path=None) -> LoadedWatchConfig` reads the file's bytes once, computes their SHA-256, decodes them as UTF-8, parses them, and validates them.
`LoadedWatchConfig` is a frozen dataclass with `config: WatchConfig`, `sha256: str` (64 lowercase hex characters), and `path: Path`.
The hash ties every recorded run (RC-24b2) to the exact config that produced it, so a funnel change can be matched to a keyword change.
Every failure raises `WatchConfigError(ValueError)`:

- Missing file: `Watch config not found at <path>`.
- Not UTF-8: `Watch config at <path> is not valid UTF-8`.
- Syntax error: `Watch config at <path> is not valid TOML: <parser message>`, where the parser message is `tomllib`'s own text, which gives only a position, for example `Invalid value (at line 1, column 5)` (checked on Python 3.13 during planning).
- Validation: `Watch config at <path> is invalid:` followed by one line per problem, `- <location>: <message>`, in the order Pydantic reports them.
  The location is the dotted path built from the error's `loc`, with list positions in brackets, for example `brands.rick_owens.negative_keywords[0].unless[1]`.
  The message is the error's `msg` only, never its `input` or `ctx`, so no keyword text is echoed.
  Pydantic reports every field error of every entry in one `ValidationError`, so a file with three independent mistakes in two brands lists all three.
  Cross-entry checks (duplicate names, IDs, and keywords, and IDs listed twice) run in model validators, which Pydantic only reaches when the fields they compare are valid; that is the one case where fixing a file can reveal a further problem.

### The bids pre-filter (D28)

`apply_bids_prefilter(listings) -> PrefilterResult`, where `PrefilterResult` is a frozen dataclass with `with_bids: tuple[Listing, ...]` (input order) and `zero_bid_count: int`.
It decides with `BidsAboveZeroGate().check`, so the rule lives in one place, and stores no per-listing result.
An exception from the pre-filter is not a gate error; it propagates and fails the run, because the pre-filter only compares an already-validated integer.

### Gate results and gate errors (D37)

`GateResult` gains a fourth field, `error: bool = False`; RC-24a's three-argument construction keeps working.
Its validation adds:

- `error` is exactly a `bool`;
- when `error` is true, `passed` is false and `reason` starts with `error: `;
- when `error` is false, `reason` does not start with `error: `, so an error result can never be confused with an ordinary one.

`run_gates` wraps each `gate.check(listing)` call:

- When it raises an `Exception` (not a `BaseException` such as `KeyboardInterrupt`), `run_gates` records `GateResult(gate.name, False, ("error: " + type(error).__name__)[:80], error=True)` for that listing and gate, logs one warning `Gate <name> raised <ExceptionClassName> on listing <auction_id>` on the `watch.gates` logger, and continues with the next gate and the next listing.
- The warning and the reason never include the exception's message or a traceback, because the message could carry a title.
- The `ValueError`s that `run_gates` itself raises (duplicate gate names, a result naming the wrong gate) are programming errors, are unchanged, and still propagate.

`funnel_counts` is unchanged: an error result counts as a fail of its gate.
`SharedStage.error_count` is the number of error results across all listings and gates; a listing that errors in two gates counts twice.

### The shared gates

Each gate follows the RC-24a `Gate` protocol and returns a `GateResult` with a reason of at most 80 characters.
The fixed order is `not_womens`, `negative_keywords` (the outline's order without the deferred blocklist); it is not configurable.

**`NotWomensGate(womens_category_ids)`, name `not_womens` (D32).**

- The constructor takes a non-empty collection of strict `int` IDs (not `bool`) and raises `ValueError` otherwise.
- `check` looks at `listing.category_path` root first, then `listing.category`, and fails at the first entry whose `id` is in the set: reason `women's category <id>`, for example `women's category 2084199089`.
- When neither the path nor the leaf matches: pass, reason `not a women's category`.
- When the path is empty and the leaf is `None`: pass, reason `no category data`.
  This follows the RC-24a principle that in listing finding a broken or missing optional field must not hide a listing; the lenient parser turns a malformed path into `()`.
- **Names warn:** for every path entry and the leaf, the gate normalizes the name with NFKC and strips it; when the result is exactly `女性用` or starts with `レディース` or `女性`, and the entry's ID is not in the set, the gate logs a warning on the `watch.gates` logger: `Category <id> looks like a women's category but is not in the watch config`.
  Each gate instance warns at most once per category ID, in first-seen order, and `build_shared_gates` builds a new instance per run, so the warning appears once per run per ID.
  The warning never changes the result: IDs decide.
  It names only the category ID, never a title, auction ID, or category name.
- Because the gate runs only on listings with bids, a women's-sounding category seen only on zero-bid listings does not warn.

**`KeywordRule(keyword, unless=())`** is a frozen dataclass in `src/watch/gates.py` holding one keyword and its exceptions, so the gates module does not import the config models.
Its `__post_init__` raises `ValueError` for a non-`str` or blank keyword, a non-`str` or blank exception, an exception that does not contain the keyword after `keywords.normalize_text`, or a non-tuple `unless`.

**`NegativeKeywordsGate(rules)`, name `negative_keywords` (D33).**

- The constructor takes a tuple of `KeywordRule` values (possibly empty) and raises `ValueError` for anything else.
- `check` computes `text = keywords.normalize_text(listing.title)` once, then tests each rule in config order:
  - the keyword's occurrences are `keywords.keyword_spans(text, rule.keyword)`;
  - the exception spans are the union of `keywords.keyword_spans(text, exception)` over `rule.unless`;
  - an occurrence `(s, e)` is excused when some exception span `(a, b)` has `a <= s` and `e <= b` (fully inside);
  - the rule matches when at least one occurrence is not excused.
- The first matching rule fails the listing with reason `negative keyword <keyword as written in the config>`, for example `negative keyword 風`.
- No matching rule: pass, reason `no negative keyword`.
- Examples with `風` unless `風合い`, `防風`: `風合いの良いレザー` passes; `防風ジャケット` passes; `防風 ジオバスケット風` fails, because the second `風` is outside every exception.

**The watch keyword matcher, `src/watch/keywords.py` (D45).**

The module is a self-contained copy of the matching behavior of `src/matching.py` as of `ac085e6`, extended with match spans.
It imports only `unicodedata` from the standard library and never imports `matching`, so the watch package depends on nothing in the old code, and `src/matching.py` and its tests stay untouched.

- `normalize_text(text: str) -> str` returns `unicodedata.normalize("NFKC", text).lower()`, the transform `title_matches` applies; a non-`str` argument raises `TypeError`.
- `keyword_spans(normalized_text: str, keyword: str) -> tuple[tuple[int, int], ...]` normalizes the keyword with `normalize_text` and returns every `(start, end)` occurrence of it in `normalized_text`, in order, including overlapping occurrences, that satisfies the boundary rule; a keyword that is blank after normalizing and stripping returns `()`, and a non-`str` argument raises `TypeError`.
- The boundary rule, copied from `_contains_keyword`: when the keyword's first character is an ASCII letter or digit, the character before the occurrence must be absent or not an ASCII letter or digit; when the keyword's last character is an ASCII letter or digit, the character after must be absent or not an ASCII letter or digit.
  Each edge is checked on its own, and an edge that is not an ASCII letter or digit needs no boundary, so a Japanese keyword such as `風` is a plain substring match, and `hexa` does not match inside `hexagon`.
- About 20 lines duplicate `src/matching.py` until RC-24e parks the deal path.
  Its own tests pin its behavior (criteria 21 to 25), and a parity test checks it against `src/matching.py` (D46, criteria 26 and 27).
- **Parity (D46).** The watch matcher's answer for a title and a keyword is `len(keyword_spans(normalize_text(title), keyword)) > 0`; the `src/matching.py` answer is its public `title_matches(title, (keyword,), ())`, the only public matching function there.
  The two must agree on every case in the parity corpus, and both must raise `TypeError` for the same non-`str` inputs.
  Exception lists are not part of parity, because `src/matching.py` has none; with no `unless`, the gate must also agree, so `NegativeKeywordsGate((KeywordRule(keyword),))` fails a listing exactly when `title_matches` is true.
  The copy may still change for watch reasons without touching the live jobs (D45), but only together with the parity test in the same pull request, so the difference is deliberate and reviewed.
  RC-24e deletes the parity test when it retires `src/matching.py`.

**`build_shared_gates(config: WatchConfig, brand: BrandConfig) -> tuple[Gate, ...]`** in `src/watch/pipeline.py` returns `NotWomensGate` over `config.not_womens.category_ids` plus `brand.womens_category_ids`, then `NegativeKeywordsGate` over the brand's keywords as `KeywordRule` values.

**`run_shared_stage(listings, gates) -> SharedStage`** applies the pre-filter, then `run_gates(prefilter.with_bids, gates)`.
`SharedStage` is a frozen dataclass with `prefilter: PrefilterResult`, `verdicts: tuple[ListingVerdict, ...]`, `counts` (the `funnel_counts` tuple for `gates`), and `error_count: int`.

### The photo review page (D34, D35, D37)

`src/watch/review_page.py` holds three names.

- `REVIEW_DIR` is `<repository root>/watch_review`, looked up at call time so tests can replace it; `.gitignore` gains `watch_review/` with a comment saying the folder holds local review pages.
- `render_review_page(stage: SharedStage, *, yahoo_brand_id: str, started_at: datetime) -> str` is a pure function: it reads only the stage it is given and makes no request.
- `write_review_page(page_html: str, *, yahoo_brand_id: str, started_at: datetime) -> Path` creates `REVIEW_DIR` (with parents) if needed and writes the page as UTF-8 to `REVIEW_DIR / "<started_at in UTC as %Y%m%dT%H%M%S%fZ>-<yahoo_brand_id>.html"`, for example `20261128T130000000000Z-103538.html`.
  It opens the file in exclusive-create mode (`"x"`), so it never overwrites an earlier page, and returns the path.

**What the page shows.**

- A keyword card for every listing with bids whose `negative_keywords` result failed without an error, in source order.
  A listing that also failed `not_womens` still gets a keyword card (D24 shows every gate's view).
  A listing that failed only `not_womens` gets no card.
- A gate error card for every error result, in source order and then gate order; a listing that errors in two gates gets two cards, and a listing that is both keyword-removed and errored appears in both sections.
- Each card is an `<article class="card" data-auction-id="<auction ID>">` containing, in order:
  - the cover photo `<img src="<image_url>" alt="Listing photo" loading="lazy">` when the image URL is usable, otherwise `<p class="no-photo">No photo</p>`;
  - for a gate error card, `<p class="gate">Gate: <gate name></p>`;
  - `<p class="reason"><reason></p>`, which names the matched keyword (`negative keyword 風`) or the error (`error: KeyError`);
  - `<p class="title" lang="ja"><title></p>`, the raw title, escaped;
  - `<a href="<url>" target="_blank" rel="noopener noreferrer">Open listing <auction ID></a>` when the listing URL is usable, otherwise `<p class="no-link">No valid link</p>`.
- Two sections, in order, `<h2>Removed by a negative keyword (<n>)</h2>` and `<h2>Gate errors (<n>)</h2>`, each followed by its cards or by a short line saying there are none.
- When both sections are empty, the page also contains exactly `Nothing was removed by a negative keyword, and no gate raised an error.`
  A page is written on every successful run, even an empty one, so a missing page always means something went wrong.

**Safety.**

- Every scraped or configured value placed in the page (title, reason, gate name, auction ID, brand ID, and both URLs) goes through `html.escape(value, quote=True)`, in text and in attributes alike.
- A URL is usable only when `urllib.parse.urlsplit(url)` gives a scheme of `http` or `https` (compared lowercased) and a non-empty network location; anything else (`javascript:`, `data:`, a scheme-relative `//host/...`, a relative path, or `None`) produces the "No photo" or "No valid link" text instead of an element.
- The page has no script: no `<script>` element, no `on...=` attribute, and a `<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src http: https:; style-src 'unsafe-inline'">` as defense in depth.
- The page starts with `<!DOCTYPE html>`, uses `<html lang="ja">` so Chrome offers to translate it, and has `<meta charset="utf-8">`, a `<title>` and `<h1>` of `RainCheck review: brand <id>`, and a line with `started_at` in ISO 8601 UTC.
- Styling is a small inline `<style>` block: a responsive grid of cards with photos at most 240 pixels wide, so the page is readable at a glance.

### When the review page cannot be written (D41, D42)

Writing the page can fail with an `OSError`, for example a read-only or missing-permission `watch_review/` folder, a full disk, or a file that already exists (`FileExistsError`, from the exclusive-create mode).
Such a failure does not fail the run (D41): the run stores (from b2) and prints everything as usual, and records the failure in a marker file that makes every later run nag until Nick acknowledges it (D42).
The marker logic lives in `src/watch/review_latch.py`, separate from rendering, so `src/watch/review_page.py` stays a page module.

**Where the marker lives.**
`MARKER_PATH` is `<repository root>/watch_review_missing.json`, next to the `watch_review/` folder rather than inside it, so a broken or unwritable review folder does not also block the marker.
It is computed from the module's location and looked up at call time, so tests can replace it.
`.gitignore` gains `watch_review_missing.json*` (the marker and its temporary files) beside `watch_review/`, with a comment that both are local review files.
Neither is created by tests, because the conftest fixture points both at `tmp_path`.

**Exact format.**
The marker is UTF-8 JSON written with `json.dumps(data, indent=2, ensure_ascii=True)` followed by one newline, so it is readable in any editor:

```json
{
  "format": 1,
  "failures": [
    {
      "started_at": "2026-11-30T00:00:05+00:00",
      "yahoo_brand_id": "103538",
      "run_id": null,
      "error": "PermissionError"
    }
  ]
}
```

- `format` is the integer 1; a later change to the shape bumps it.
- `failures` is a non-empty list in the order the failures happened, one entry per run whose page could not be written.
- `started_at` is the run's start converted to UTC, written with `datetime.isoformat()`, so it ends `+00:00` as in the database.
- `yahoo_brand_id` is the run's brand, non-empty ASCII digits.
- `run_id` is `null` in RC-24b1 and the stored `watch_runs.id` from RC-24b2, a JSON integer of at least 1, so Nick can find the run's snapshots and rebuild the page.
- `error` is the exception class name only, matching `[A-Za-z_][A-Za-z0-9_]{0,79}`, never the message, so no path or title is copied into the file.

**Interfaces.**

```python
@dataclass(frozen=True)
class ReviewFailure:
    started_at: datetime        # timezone-aware; written converted to UTC
    yahoo_brand_id: str
    run_id: int | None          # None in RC-24b1
    error: str                  # exception class name

@dataclass(frozen=True)
class ReviewMarkerState:
    failures: tuple[ReviewFailure, ...]   # empty when there is no marker or it is unreadable
    unreadable: bool                      # a marker file exists but is not a valid marker

    @property
    def unacked_count(self) -> int: ...   # len(failures), or 1 when unreadable

    @property
    def since(self) -> date | None: ...   # UTC date of the earliest failure; None when none or unreadable

class ReviewMarkerError(Exception): ...  # adding to a marker that exists but is unreadable

def read_review_marker() -> ReviewMarkerState: ...
def add_review_failure(failure: ReviewFailure) -> None: ...
def clear_review_marker() -> ReviewMarkerState: ...
def nag_line(state: ReviewMarkerState) -> str | None: ...
```

- `read_review_marker` returns an empty, readable state when the file does not exist.
  Any other problem (an `OSError` while reading, bytes that are not UTF-8, text that is not JSON, or any value outside the format above, including an unknown or missing key, an empty `failures` list, or a `started_at` that is naive or not at UTC) gives `unreadable=True`, never an exception, because an unreadable marker still means a page went missing.
- `add_review_failure` reads the marker first; when it is unreadable, it raises `ReviewMarkerError` and leaves the file untouched, so evidence of an earlier failure is never overwritten.
  Otherwise it appends the entry and writes the whole marker atomically: a temporary file from `tempfile.mkstemp(dir=MARKER_PATH.parent, prefix=MARKER_PATH.name + ".", suffix=".tmp")`, flushed and `os.fsync`ed, then `os.replace`d onto `MARKER_PATH`.
  On any error it removes the temporary file (ignoring an `OSError` while removing) and re-raises, so the old marker stays as it was.
  It does not create folders.
- `clear_review_marker` reads the state, then, if a file exists, deletes it with `MARKER_PATH.unlink()`, and returns the state it read; an `OSError` from deleting propagates and leaves the marker in place.
- `nag_line` returns `None` when `unacked_count` is 0, `REVIEW PAGE MISSING SINCE <YYYY-MM-DD>, run --ack after checking` for a readable marker, and `REVIEW PAGE MISSING SINCE AN UNKNOWN DATE (unreadable marker at <MARKER_PATH>), run --ack after checking` for an unreadable one.
  The date is the UTC date of the earliest failure; the daily run starts at 09:00 `Asia/Tokyo`, which is 00:00 UTC, so it is also that run's Tokyo date.

**What a run does with the marker** is in "Run order" (steps 4, 9, and 11).
In short: every run reads the marker and prints the nag line first; a run whose page write fails adds an entry and prints a severe line; and the funnel line always carries `unacked_review_failures=<n>`.

**If the marker itself cannot be written** (an `OSError` or `ReviewMarkerError` from `add_review_failure`), the run prints one explicit stderr line, `ERROR: could not write the review page failure marker at <MARKER_PATH> (<ExceptionClassName>); later runs will not warn about this failure`, and carries on.
There is no further latch: no second marker, no other file, and no change to the database.

**`--ack`** (`.venv/bin/python src/watch_run.py --ack`) calls `clear_review_marker` and nothing else: it loads no config, opens no database, fetches nothing, and writes no page.
Output on stdout, printed only after the marker was deleted, so a failed `--ack` prints nothing there:

- no marker: `No unacknowledged review page failures.`, exit 0;
- a readable marker: `Acknowledged <n> review page failure[s] since <YYYY-MM-DD>:` (singular `failure` when n is 1), then one line per entry in file order, `- <started_at> brand=<id> run=<id or none> error=<ExceptionClassName>`, then `Cleared <MARKER_PATH>.`, exit 0;
- an unreadable marker: `Cleared an unreadable review page failure marker at <MARKER_PATH>.`, exit 0;
- deleting fails: stdout empty, stderr `Error: could not remove the review page failure marker (<ExceptionClassName>)`, exit 1, and the marker stays.

### Storage: schema version 6 (RC-24b2, D38, D39)

Three new tables, created identically by `src/schema.sql` and `MIGRATIONS[6]`.
They have no foreign key to `brands`, because the config file, not the brands table, is the source of brands for the watch path (RC-24a spec, `src/watch_run.py` section).

```sql
-- watch_runs: one row per successful watch run (RC-24b2).
-- zero-bid listings are only counted here (D28); listings with bids get snapshot and gate rows.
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
```

- Gate rows reference the snapshot instead of repeating listing facts (D39, normalized), and the composite foreign key also guarantees that a gate row's run exists.
- The snapshot stores no seller value of any kind; the title is stored raw (unsanitized), exactly as `Listing.title` holds it, and display sanitizing stays an output concern.
- The leaf category ID is `Listing.category.id`, or `NULL` when the listing has no leaf category; the photo URL is `Listing.image_url`, possibly `NULL`, stored as given (the review page, not the database, decides whether a URL is usable).
- Timestamps are ISO 8601 UTC strings with `+00:00`, as elsewhere (`src/db.py:1132`), so text comparison orders them correctly.
- Per-gate counts and the error count are not stored in `watch_runs`, because they are derivable from `watch_gate_results` with `GROUP BY gate` and `SUM(error)`, and storing them twice could let them disagree.
- The record and survivor invariants are `CHECK`s so the database itself refuses a funnel that does not add up; `record_watch_run` also checks them and the cross-table rules first, so callers get a clear `ValueError` instead of an `IntegrityError`.
- No extra index: each child table's primary key starts with its foreign key columns, which serves lookups by run and the cascade; at about 14 snapshots and 28 gate rows a day any query is instant, and RC-22's rule is to add indexes from `EXPLAIN QUERY PLAN` evidence.
- Rows are kept forever (D36), and RC-24b has no deletion code; at today's rate that is about 5,000 snapshots and 10,000 gate rows a year.
  `ON DELETE CASCADE` is kept so a future retention rule deletes a run with one statement.

**Migration 6** is a tuple of exactly the three `CREATE TABLE` statements above, in the order shown, without `IF NOT EXISTS` (as migration 2 does, `src/db.py:42-49`, so a leftover table makes the step fail instead of being silently reused).
It runs inside the existing `_migrate` transaction (`src/db.py:369-414`), so any failure leaves the file at version 5, and the version bump commits with the statements.
It only creates tables: no existing row, column, or migration changes.
`SCHEMA_VERSION` and the `src/schema.sql` header change to 6 together.

### `src/db.py` interfaces (RC-24b2)

```python
@dataclass(frozen=True)
class WatchRunSummary:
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
    auction_id: str
    title: str
    bid_count: int              # at least 1
    price_yen: int              # at least 1
    leaf_category_id: int | None
    image_url: str | None

@dataclass(frozen=True)
class WatchGateRow:
    auction_id: str
    gate: str
    passed: bool
    error: bool
    reason: str

def record_watch_run(
    summary: WatchRunSummary,
    listings: Iterable[WatchListingSnapshot],
    gate_results: Iterable[WatchGateRow],
) -> int: ...
```

- `db.py` does not import the watch package; the command converts its records into these plain values, so storage stays one module with no dependency on the stages (D11).
- `record_watch_run` consumes each iterable once and validates everything before opening a connection, raising `ValueError` on the first problem:
  - every count is an `int` (not `bool`) of at least 0, `pages_fetched` at least 1, `page_cap_reached` exactly a `bool`, and the three funnel equations hold;
  - `yahoo_brand_id` and `config_sha256` follow the column rules, and both datetimes are timezone-aware with `finished_at >= started_at`;
  - each snapshot has a valid auction ID, a non-blank `str` title, `bid_count` and `price_yen` as `int` (not `bool`) of at least 1, a `leaf_category_id` that is `None` or an `int` (not `bool`), and an `image_url` that is `None` or a non-blank `str`;
  - snapshot auction IDs are unique, and their number equals `with_bids_count`;
  - each gate row has an auction ID that is one of the snapshots, a gate name and reason that `GateResult` would accept, `passed` and `error` exactly `bool`, and `error` only with `passed` false and a reason starting `error: ` (and a reason starting `error: ` only with `error`);
  - no `(auction_id, gate)` pair repeats;
  - every snapshot has gate rows for the same set of gate names (D24 at the storage boundary);
  - the number of snapshots whose gate rows all passed equals `survivor_count`.
- Then it opens `get_connection()` (which refuses a missing database or a wrong version and creates nothing), runs `BEGIN IMMEDIATE`, inserts the run row, every snapshot, and every gate row, commits, and returns the new run's `id`.
  Any exception rolls back, so a run is stored completely or not at all, and the connection is closed on every path (the `record_listing_matches` pattern, `src/db.py:1093-1174`).
- Parameterized SQL only.

### Run order in `src/watch_run.py`

The command line for a normal run is unchanged: `.venv/bin/python src/watch_run.py --yahoo-brand-id 103538`.
Keeping `--yahoo-brand-id` (rather than a config brand key) keeps RC-24a's usage and its argument tests; the ID must name a brand in the config.
The second form, `.venv/bin/python src/watch_run.py --ack`, acknowledges review page failures (D42).
The two options form a required, mutually exclusive `argparse` group, so giving both or neither is a usage error.

1. Parse arguments (usage errors exit 2 before anything else, as in RC-24a).
2. Set up logging (unchanged); from b2, a normal run calls `load_dotenv()` so `RAINCHECK_DB_PATH` in `.env` is honored like the other scripts.
3. With `--ack`, run the acknowledgment described in "When the review page cannot be written" and exit; nothing below runs.
4. Read the marker with `read_review_marker()`; when `nag_line` returns a line, print it on stderr now, so even a run that fails later shows it.
5. Load and validate the config; find the brand whose `yahoo_brand_id` equals the argument.
6. Build the shared gates.
7. From b2, check the database: open `db.get_connection()` and close it at once, so a missing or wrong-version database fails before any Yahoo request.
8. Take `started_at`, fetch with `fetch_most_bid_listings`, run `run_shared_stage`, take `finished_at`.
   Times come from a module-level `_utc_now()` so tests can replace it.
9. Render the review page and try to write it.
   An `OSError` from `write_review_page` does not fail the run (D41); the run keeps the exception class name and continues without a page.
10. From b2, record the run with `db.record_watch_run`.
    If recording fails, delete the page written in step 9 if there is one (ignoring an `OSError` while deleting) and exit 1; the marker is not touched, because a failed run is already reported by its `Error:` line and exit code.
11. If the page write failed, call `add_review_failure` with this run's `started_at`, brand, run ID (from step 10 in b2, `None` in b1), and the exception class name, then print on stderr:
    - when adding succeeded: `ERROR: REVIEW PAGE NOT WRITTEN (<ExceptionClassName>), recorded in <MARKER_PATH>`;
    - when adding failed: `ERROR: REVIEW PAGE NOT WRITTEN (<ExceptionClassName>)` and then the marker line from "If the marker itself cannot be written";
    - in both cases, then the nag line for the failures this run knows about: the marker's state after the update, plus this run's failure if it could not be added.
12. Log `Review page: <path>` at `INFO` on stderr when a page was written, then print the survivors and the funnel line to stdout, so printed output always matches a stored run.
13. Exit 3 when `errors` or `unacked_review_failures` is above 0, otherwise 0 (D43, D47; see "Exit codes").

A run that fails at any step from 5 on writes nothing to the database, leaves no review page, adds no marker entry, and prints nothing to stdout; it may already have printed the nag line in step 4.
A gate error (D37) and a page that could not be written (D41) are not failed runs.

**Exit codes.**

| Code | Meaning |
| --- | --- |
| 0 | A clean run: everything stored (from b2), written, and printed, with no gate error, a review page written, and `unacked_review_failures=0`; also a successful `--ack`, including one with no marker. |
| 1 | A failure: config, brand, database, Yahoo, or recording errors, nothing recorded and nothing on stdout; also an `--ack` that could not remove the marker. A failure exits 1 even while the marker holds unacknowledged failures, because 1 is more severe than 3 (D47). |
| 2 | A usage error from `argparse`. |
| 3 | Finished with errors: everything is stored, written as far as possible, and printed, but at least one gate raised (D43), or `unacked_review_failures` is above 0 (D47). The second case covers the run whose page could not be written, every later run until `--ack`, and a run that sees an unreadable marker. |

The rule for a run that reaches step 13 is: exit 3 when `errors` or `unacked_review_failures` on its funnel line is above 0, otherwise exit 0.
So the exit code and the funnel line can never disagree, and a run with both a gate error and an unacknowledged page failure exits 3.
A run that fails before step 13 exits 1, whatever the marker holds (D47).
The run whose marker entry could not be written exits 3 because its own failure counts; later runs then see no marker and exit by their own result, since there is no further latch (D42).

**Output on success (stdout).**
Survivor lines keep RC-24a's exact format and display sanitizing, in source order, for listings with bids that passed every shared gate.
Then exactly one funnel line, always last:

```
funnel brand=<id> pages=<n> records=<n> parsed=<n> invalid=<n> duplicate=<n> zero_bids=<n> with_bids=<n> gate.<name>.pass=<n> gate.<name>.fail=<n> ... errors=<n> unacked_review_failures=<n> survivors=<n> page_cap_reached=<yes|no> run=<id>
```

The `gate.` pairs appear once per shared gate in the fixed order, and their counts are over listings with bids only; an error result counts as a fail of its gate.
`errors` is `SharedStage.error_count`.
`unacked_review_failures` is always present: the marker's `unacked_count` after this run's update, plus 1 when this run's page failed and could not be added to the marker (D42); an unreadable marker counts as 1.
`zero_bids` and `with_bids` replace RC-24a's `gate.bids_above_zero` pair, because bids above 0 is now a pre-filter (D28).
` run=<id>` appears from b2 on.

**Errors (stderr, exit 1, stdout empty, nothing recorded, no review page, no marker entry).**

| Situation | stderr line |
| --- | --- |
| Config missing or invalid | `Error: ` followed by the `WatchConfigError` message (several lines for validation problems) |
| Brand not in config | `Error: Yahoo brand <id> is not in the watch config` |
| Database missing, empty, not SQLite, or wrong version (b2) | `Error: ` followed by the `SchemaVersionError` message |
| Yahoo network, HTTP, or source errors | Unchanged from RC-24a |
| Recording failed, `sqlite3.Error` (b2) | `Error: could not record the watch run (<ExceptionClassName>)` |
| `--ack` could not remove the marker | `Error: could not remove the review page failure marker (<ExceptionClassName>)` |

### Backup-first upgrade procedure (RC-24b2, D38)

Subagents never touch the production or real local database.
The orchestrator runs each step with Nick, one at a time, shows every result, and stops at the first unexpected result.
The production steps run right after RC-24b2 merges (D38), before any other deploy from `main`.
Until then, `main` stays at version 5 (RC-24b1 touches no database file), so it stays deployable throughout RC-24b1.

**Production database (the versioned S3 object used by the daily Lambda, region `us-east-2`).**

- **P0.** Confirm the RC-24b2 merge is on `main`, no RC-21 keyword operation record is in a `prepared` or `dispatching` state, and the time is well away from the 09:00 `Asia/Tokyo` daily run.
  Do not run `src/live_keywords.py` between P4 and P5.
- **P1.** Download the current S3 object version into a new directory under `~/RainCheck-backups` with mode 0700, recording its `VersionId`, `ETag`, and SHA-256.
  Require `PRAGMA user_version = 5`, `PRAGMA integrity_check` = `ok`, an empty `PRAGMA foreign_key_check`, and no table named `watch_runs`, `watch_run_listings`, or `watch_gate_results`; record the row counts of `brands`, `items`, `item_keywords`, `listings`, `listing_matches`, and `ebay_listing_prices`.
  This file is the backup and is never modified.
- **P2.** Copy the backup to a separate working file, then run `RAINCHECK_DB_PATH=<working file> .venv/bin/python src/db.py` from the merged `main`, without `--seed`.
  It prints `Migrated database at <working file> from schema version 5 to 6.`
- **P3.** On the working file, require `user_version = 6`, `integrity_check` = `ok`, an empty `foreign_key_check`, unchanged row counts, every row of the six old tables equal to the backup's, and all three new tables present and empty.
  Then run `reports.py doctor` against the working file as a read-only smoke test and show its output.
- **P4.** Build and deploy the version 6 release from `main` through the README's reviewed change-set procedure.
  The Lambda's logic is unchanged; only `db.py` and `schema.sql` in the package differ.
  From here until P5 completes, a daily run fails at the schema check without changing S3, which is safe and raises the existing error alarm.
- **P5.** Upload the working file with SSE-S3 and `If-Match` set to the P1 `ETag`, record the new `VersionId`, download that exact version, and repeat the P3 version, integrity, and foreign key checks on the downloaded bytes.
  A `412 Precondition Failed` means something wrote the object after P1; stop and restart from P1.
- **P6.** After the next daily run, confirm it succeeded, the deal tables changed only as a normal run changes them, and all three watch tables are still empty (the Lambda does not write them until RC-24d).
  Keep the P1 backup at least until then.

**A local database (for example `src/raincheck.db`, or whichever file Nick points `RAINCHECK_DB_PATH` at for local watch runs).**

- **L1.** With no job running, make a SQLite online backup (`sqlite3 <db> ".backup <file>"`) into a new 0700 directory under `~/RainCheck-backups`, and require the P1 checks on the backup (version 5, integrity, foreign keys, row counts).
- **L2.** Copy the backup to a working file and migrate it as in P2.
- **L3.** Apply the P3 checks to the working file.
- **L4.** Replace the database file with the working file, then run `watch_run.py` once and confirm a `run=1` funnel line.

A brand new local database needs no upgrade: `python3 src/db.py --seed` creates version 6 directly.

## Acceptance criteria

"The fixture" is `tests/fixtures/rc24/most_bid_rick_owens_2026-11-28.html`.
"The test config" is the TOML produced by `tests/rc24b_config.py` with defaults: `not_womens.category_ids = [23288, 23312, 2084005069, 2084005204]`; one brand `rick_owens` with `name = "Rick Owens"`, `yahoo_brand_id = "103538"`, `womens_category_ids = [2084199089]`, and one negative keyword `風` with `unless = ["風合い", "防風"]`, a reason, and `added = 2026-11-28`.
"The general IDs" are the four `not_womens.category_ids` above.

### RC-24b1: config, gates, gate errors, the photo review page, and its failure marker

**Config file**

1. The committed `config/watches.toml` loads with `load_watch_config()` without error; `not_womens.category_ids == (23288, 23312, 2084005069, 2084005204)`; it has exactly one brand, key `rick_owens`, with `name == "Rick Owens"`, `yahoo_brand_id == "103538"`, `womens_category_ids == (2084199089,)`, and a first negative keyword `風` with `unless == ("風合い", "防風")`, a non-blank reason, and `added == date(2026, 11, 28)`.
2. `load_watch_config(path)` on the test config returns a `LoadedWatchConfig` whose `sha256` equals `hashlib.sha256(path.read_bytes()).hexdigest()` and whose `path` is the given path; changing one byte of the file changes the hash.
3. The returned config is frozen: assigning to `config.brands["rick_owens"].name` raises `pydantic.ValidationError`, and its tuples cannot be mutated.
4. A missing path raises `WatchConfigError` with the message `Watch config not found at <path>`.
5. A file containing the bytes `b"\xff"` raises `WatchConfigError` with `is not valid UTF-8`.
6. A file containing `x = \n` raises `WatchConfigError` whose message ends with `is not valid TOML: Invalid value (at line 1, column 5)`.
7. A file with three independent mistakes, a blank keyword in brand `a`, `yahoo_brand_id = "12a"` in brand `b`, and an unknown key `exclude` in brand `b`, raises one `WatchConfigError` whose message starts with `Watch config at <path> is invalid:` and contains three lines starting `- brands.a.negative_keywords[0].keyword:`, `- brands.b.yahoo_brand_id:`, and `- brands.b.exclude:`.
8. Each of these raises `WatchConfigError`:
   - an empty file; a missing `[not_womens]` table; `brands` with no entries;
   - brand keys `Rick`, `1x`, and 41 characters; a blank `name`; `yahoo_brand_id` of `""`, `"12a"`, `"１２"`, or the integer `103538`; two brands with the same `yahoo_brand_id`; two brands with the same `name`;
   - `not_womens.category_ids` that is empty;
   - in `not_womens.category_ids` and, separately, in a brand's `womens_category_ids`: `true`, `"2084199089"`, `1.5`, `0`, `-1`, `23000`, `23172`, or a repeated ID;
   - a brand `womens_category_ids` containing `23288` (already a general ID);
   - a keyword that is blank, 41 characters long, or contains a newline or tab; two keywords in one brand that are equal after NFKC, strip, and lowercase (`ＲＩＣＫ` and `rick`);
   - for keyword `風`: an `unless` entry that is blank, 41 characters long, or contains a tab; `防水` (does not contain the keyword); `風` (equal to the keyword); two entries `風合い` and `風合い`; `unless` given as a string instead of a list;
   - a reason that is blank or 201 characters; `added` written as the string `"2026-11-28"` or as a datetime `2026-11-28T00:00:00`;
   - an unknown key at the top level, in `[not_womens]`, in a brand (including `blocked_sellers`), and in a keyword entry.
9. Accepted: a brand with no `womens_category_ids` key (empty tuple, the Chrome Hearts case); a brand with no `negative_keywords` key; a keyword with no `unless` key (empty tuple); a 40-character keyword and a 40-character exception; a 200-character reason; two brands with different names and IDs.
10. No input value reaches an error: a config whose only problem is a 41-character keyword `SECRET-KW-` followed by 31 `x` characters raises a message that does not contain `SECRET-KW`, and the same holds for a 41-character `unless` entry `SECRET-EX-` followed by 31 `x` characters.

**Pre-filter**

11. `apply_bids_prefilter` on the fixture's 100 listings returns 14 listings with bids in source order, the first being `h1253314322`, and `zero_bid_count == 86`.
12. `apply_bids_prefilter(())` returns `PrefilterResult((), 0)`, and a list whose listings all have 0 bids returns no listings and their count.

**Not women's gate (D32)**

13. `NotWomensGate(frozenset({2084199089, 23312})).name == "not_womens"`; on the fixture's `h1253314322` it returns `GateResult("not_womens", False, "women's category 2084199089")`, and on `q1253457050` (`男性用`, 2084199088) it returns `GateResult("not_womens", True, "not a women's category")`.
14. A listing whose path is `オークション(0) > ファッション(23000) > レディースシューズ(23312) > スニーカー(1)` fails with `women's category 23312`, because any path entry counts, not only the leaf; the same holds for a listing in `女性和服、着物` (2084005204) when the gate is built from the general IDs.
15. A listing whose path contains two configured IDs is reported with the one nearest the root.
16. A listing with `category_path == ()` and `category is None` passes with `no category data`; one with an empty path and a women's leaf `category` fails with that leaf's ID.
17. The constructor raises `ValueError` for an empty collection, a `bool`, and a `str` ID.
18. A gate built from the general IDs only (without 2084199089), run over the fixture's 14 listings with bids, passes all 14, and logs exactly one `WARNING` record on the `watch.gates` logger whose message is exactly `Category 2084199089 looks like a women's category but is not in the watch config`, although two listings are in that category.
    With 2084199089 configured, the same run logs no warning.
19. Name rules, each on an unconfigured category ID: entries named `女性用`, `女性和服、着物`, `レディース腕時計`, and the halfwidth `ﾚﾃﾞｨｰｽ` (NFKC gives `レディース`) each warn; `男性用`, `メンズ`, `その他`, and `ブランド別レディース` (does not start with `レディース`) do not.
    A women's-sounding leaf `category` with an empty path also warns.
    Two different unconfigured IDs warn once each, in first-seen order, and no warning message contains a title, an auction ID, or a category name.
20. Known gap, documented as a test: with the general IDs plus 2084027663 (Dior `女性用`) configured, a listing whose path ends `ブランド別(23172) > ディオール(<id>) > かばん、バッグ(<id>)` passes with `not a women's category` and logs no warning.

**Keyword matcher (D45)**

21. `keywords.normalize_text("ＨＥＸＡ")` returns `"hexa"`, `keywords.normalize_text("ﾚﾃﾞｨｰｽ")` returns `"レディース"`, and a non-`str` argument raises `TypeError`.
22. ASCII word boundaries: `keywords.keyword_spans("hexa hexagon hexa", "hexa")` returns `((0, 4), (13, 17))`, so `hexa` does not match inside `hexagon`; `keyword_spans(normalize_text("Rick Owens HEXAGON tee"), "hexa")` returns `()`; `keyword_spans("dunk-low", "dunk")` returns `((0, 4),)`; `keyword_spans("dunks", "dunk")` and `keyword_spans("2dunk", "dunk")` return `()`; and the keyword is normalized itself, so `keyword_spans("hexa", "ＨＥＸＡ")` returns `((0, 4),)`.
23. Non-ASCII edges are plain substrings: `keyword_spans("ジオバスケット風スニーカー", "風")` returns `((7, 8),)`; `keyword_spans("風合い 防風", "風")` returns `((0, 1), (5, 6))`; `keyword_spans("cafés", "café")` returns `((0, 4),)`, because `é` is not ASCII; and overlapping occurrences are all returned, so `keyword_spans("ーーー", "ーー")` returns `((0, 2), (1, 3))`.
24. Each edge of a mixed keyword is checked on its own: `keyword_spans("ageo風", "geo風")` returns `()`, because the ASCII left edge needs a boundary, and `keyword_spans("a geo風x", "geo風")` returns `((2, 6),)`, because the non-ASCII right edge needs none.
25. A keyword that is blank after normalizing and stripping (`""`, `"   "`, or the ideographic space `"\u3000"`) returns `()`; a non-`str` text or keyword raises `TypeError`; a static `ast` check finds that `src/watch/keywords.py` imports only standard library modules and does not import `matching`; and `tests/test_matching.py` is unchanged on the branch and passes.

**Parity with `src/matching.py` (D46)**

Both criteria live in `tests/test_rc24b_matching_parity.py`, which imports `matching` and `watch.keywords`; "the watch answer" for a title and a keyword is `len(keywords.keyword_spans(keywords.normalize_text(title), keyword)) > 0`, and "the old answer" is `matching.title_matches(title, (keyword,), ())`.

26. For every case below, the watch answer equals the old answer, and the test also asserts the old answer listed here, so a corpus that stops exercising a rule fails instead of passing quietly.
    Any difference fails the test with the title and keyword in the message.
    - Full-width ASCII: `ＧＥＯ BASKET` with `geo` (true), and `Rick Owens geo basket` with `ＧＥＯ` (true).
    - Uppercase: `RICK OWENS GEOBASKET` with `rick` (true), and `rick owens` with `RICK` (true).
    - ASCII word boundaries: with `hexa`, the titles `Rick Owens HEXAGON tee` (false), `hexagon` (false), `hexa2` (false), `2hexa` (false), `hexa` (true), `mega lace hexa` (true, at the end), `hexa-mid` (true, at the start), `(hexa)` (true), and `hexagon hexa` (true, a later occurrence with valid edges); and `Rick Owens HEXAGON tee` with the full-width `ｈｅｘａ` (false).
    - Japanese substrings, before any exception list: `ジオバスケット風 スニーカー` with `風` (true), and `風合いの良いレザー` with `風` (true).
    - NFKC compatibility characters: `ﾚﾃﾞｨｰｽ ジャケット` with `レディース` (true, halfwidth katakana); `ﬁnal sale` with `final` (true, a ligature); `Rick Owens ①` with `1` (true, a circled digit); `10㌔` with `キロ` (true, a squared word); and `Ｒｉｃｋ\u3000Ｏｗｅｎｓ` with `rick owens` (true, the ideographic space).
    - Mixed edges: `ageo風` with `geo風` (false), `a geo風x` with `geo風` (true), and `cafés` with `café` (true).
    - Blank keywords and an empty title: `Rick Owens` with `""`, `"   "`, and `"\u3000"` (all false), and `""` with `風` (false).
    - The fixture: the titles of all 100 listings in the fixture, each with `風`, `hexa`, `rick`, `geo`, `ジオバスケット`, and `drkshdw`; here only agreement is asserted.
    - Non-`str` inputs: a title of `None`, and a keyword of `None` or `1`, raise `TypeError` in both.
27. With no exception list, the gate agrees too: for every case of criterion 26 whose keyword is not blank and whose title is not empty, a listing built with `parse_record(make_record(...))` with that title fails `NegativeKeywordsGate((KeywordRule(keyword),))` exactly when the old answer is true.
    Exception lists are watch-only and are not compared with `src/matching.py`; criteria 31 and 32 check them after parity.
    The file contains no case with an `unless`.

**Negative keywords gate (D33, D45)**

28. `NegativeKeywordsGate((KeywordRule("風"),)).name == "negative_keywords"`; it fails the title `Rick Owens GEOBASKET リックオウエンス ジオバスケット風 スニーカー ブラック` with `negative keyword 風`, and passes the fixture title of `q1253457050` with `no negative keyword`.
29. With the rule `hexa`: the title `Rick Owens DRKSHDW風 mega lace hexa` fails, `Rick Owens HEXAGON tee` passes (ASCII word boundary), and `Rick Owens ＨＥＸＡ` fails (NFKC and lowercase).
30. With rules `風` then `hexa`, a title containing both fails with `negative keyword 風` (config order).
31. With the rule `風` unless `風合い` and `防風`: `Rick Owens 風合いの良いレザー` and `Rick Owens 防風ジャケット` pass with `no negative keyword`; `Rick Owens 防風 ジオバスケット風` and `ジオバスケット風` fail with `negative keyword 風`.
32. Exceptions are normalized like titles: with the rule `hexa` unless `hexa-mid`, `Rick Owens ＨＥＸＡ-ＭＩＤ` passes, and `Rick Owens hexa-mid and hexa low` fails because the second `hexa` is outside the exception.
33. With no rules, every listing passes with `no negative keyword`; `KeywordRule` raises `ValueError` for a non-`str` or blank keyword, a blank exception, an exception that does not contain the keyword, and an `unless` that is a list instead of a tuple; `NegativeKeywordsGate` raises `ValueError` for an entry that is not a `KeywordRule`.

**Gate errors and the shared stage (D37)**

34. When a gate's `check` raises `RuntimeError("SECRET-TITLE-1")` on listing `a1` of two listings `a1` and `a2`, `run_gates` returns two verdicts; `a1`'s result for that gate is `GateResult(<name>, False, "error: RuntimeError", error=True)`; every other gate still has a result for `a1`, and `a2` is checked normally.
    Exactly one `WARNING` record on `watch.gates` reads `Gate <name> raised RuntimeError on listing a1`, and no log record contains `SECRET-TITLE-1`.
    An exception class whose name is 80 characters gives a reason of exactly 80 characters.
    Duplicate gate names and a mismatched result name still raise plain `ValueError`, and a `KeyboardInterrupt` from `check` propagates.
35. `GateResult` raises `ValueError` for `error=True` with `passed=True`, `error=True` with a reason not starting `error: `, `error=False` with a reason starting `error: `, and an `error` that is not a `bool`; `GateResult("g", True, "ok")` still works and has `error is False`.
36. `build_shared_gates(config, config.brands["rick_owens"])` on the test config returns gates named, in order, `not_womens` and `negative_keywords`, and its `NotWomensGate` fails a listing in each of the five configured IDs.
37. `run_shared_stage` on the fixture's listings with the test config's gates returns `zero_bid_count == 86`, 14 verdicts in source order with one result per gate each, the counts `(("not_womens", 12, 2), ("negative_keywords", 14, 0))`, and `error_count == 0`.
38. Every gate runs on every listing with bids: a listing that fails `not_womens` still has a `negative_keywords` result (D24), and a listing whose `not_womens` check raised still has a `negative_keywords` result.

**Photo review page (D34, D35, D37)**

Review page tests build stages with `run_shared_stage` over listings from `parse_record(make_record(...))`, with `imageUrl` values such as `https://img.example.test/a1.jpg`.

39. For a stage where `a1` (3 bids, title `Rick Owens ジオバスケット風 スニーカー`, an https image URL) fails `negative_keywords` and `a2` (2 bids, no keyword) passes, `render_review_page` returns a page with exactly one `<article class="card"`, whose `data-auction-id` is `a1`, containing an `<img>` whose `src` is `a1`'s image URL, the reason `negative keyword 風`, the escaped title in an element with `lang="ja"`, and an `<a>` whose `href` is `https://auctions.yahoo.co.jp/jp/auction/a1` with `rel="noopener noreferrer"`; `a2` appears nowhere on the page.
40. A listing that fails both `not_womens` and `negative_keywords` gets a keyword card; a listing that fails only `not_womens` gets no card.
41. When `not_womens.check` raises `KeyError` on `a1`, the page's "Gate errors (1)" section has one card for `a1` showing `Gate: not_womens`, the reason `error: KeyError`, the photo, the link, and the title; if `a1` also failed `negative_keywords`, it also has a card in the keyword section, so the page has two cards.
42. Escaping: a title `<script>alert("x")</script> & 'q'` appears in the page exactly as `html.escape(title, quote=True)`, an image URL `https://img.example.test/a.jpg?x="><b>` appears in its `src` attribute only in escaped form, and the page contains no `<script` and no ` on` event attribute anywhere.
43. URL rules: image URLs `javascript:alert(1)`, `data:image/png;base64,AAAA`, `//img.example.test/a.jpg`, `img/a.jpg`, and `None` each produce no `<img>` on that card and the text `No photo`; `HTTPS://img.example.test/a.jpg` is accepted.
    A listing URL that is not usable produces no `<a>` and the text `No valid link` (tested by calling `render_review_page` on a stage built from a `Listing` constructed directly with such a URL).
44. Empty state: for the fixture with the test config, the page has no `<article`, shows `Removed by a negative keyword (0)` and `Gate errors (0)`, and contains exactly `Nothing was removed by a negative keyword, and no gate raised an error.`
45. Page frame: the page starts with `<!DOCTYPE html>`, contains `<html lang="ja">`, `<meta charset="utf-8">`, the Content-Security-Policy meta with exactly `default-src 'none'; img-src http: https:; style-src 'unsafe-inline'`, the heading `RainCheck review: brand 103538`, and `started_at` as `2026-11-28T13:00:00+00:00` for a `started_at` of 2026-11-28 22:00:00 at UTC+09:00.
46. `write_review_page` with `REVIEW_DIR` set to `tmp_path / "watch_review"` (not yet existing) creates the folder and writes `20261128T130000000000Z-103538.html` for that `started_at`, with the given text as UTF-8, and returns its path; a second call with the same arguments raises `FileExistsError` and leaves the first file unchanged.
47. The page lands only in the git-ignored folder: the default `REVIEW_DIR` equals `<repository root>/watch_review`; `git check-ignore --no-index watch_review/20261128T130000000000Z-103538.html` succeeds (following `tests/test_repo_hygiene.py`); and the conftest fixture points `REVIEW_DIR` at `tmp_path`, so after the whole suite the repository has no `watch_review` folder created by tests (reviewer check).

**Review page failure marker (D42)**

Marker tests set `watch.review_latch.MARKER_PATH` to a file in `tmp_path` through the conftest fixture.

48. The default `review_latch.MARKER_PATH` equals `<repository root>/watch_review_missing.json`, next to the default `REVIEW_DIR`; `git check-ignore --no-index watch_review_missing.json` and `git check-ignore --no-index watch_review_missing.json.abc123.tmp` succeed; and after the whole suite the repository has no marker file created by tests (reviewer check).
49. With no marker, `add_review_failure(ReviewFailure(<2026-11-28 22:00:00 at UTC+09:00>, "103538", None, "PermissionError"))` creates the marker whose bytes are exactly the format shown in "When the review page cannot be written", with `started_at` `"2026-11-28T13:00:00+00:00"`, `run_id` `null`, and one trailing newline.
    A second call with a failure started 2026-11-29 13:00:00 UTC appends it after the first.
    No temporary file remains in the marker's folder after either call, and when writing the temporary file raises `OSError` (simulated), the error propagates, the existing marker is byte-identical to before, and no temporary file remains.
50. `read_review_marker()` returns `unacked_count == 0`, `since is None`, and `unreadable is False` when no marker exists, and `unacked_count == 2` with `since == date(2026, 11, 28)` for a two-failure marker, even when the earlier failure is listed second.
    It returns `unreadable is True`, `unacked_count == 1`, and `since is None`, without raising, for each of: bytes that are not UTF-8; text that is not JSON; a JSON list; `format` 2; an empty `failures` list; a missing or an extra key at either level; a naive `started_at` and one at `+09:00`; a `yahoo_brand_id` of `"12a"`; a `run_id` of `0`, `true`, or `"1"`; and an `error` that is blank, 81 characters, or contains a space.
    `add_review_failure` on such a marker raises `ReviewMarkerError` and leaves its bytes unchanged.
    `nag_line` returns `None` for the empty state, `REVIEW PAGE MISSING SINCE 2026-11-28, run --ack after checking` for the two-failure marker, and `REVIEW PAGE MISSING SINCE AN UNKNOWN DATE (unreadable marker at <MARKER_PATH>), run --ack after checking` for an unreadable one.

**Command (b1 behavior; b2 adds the database)**

Command tests replace `watch.yahoo_source.fetch_page`, set `watch.config.CONFIG_PATH` to a test config in `tmp_path`, rely on the conftest `REVIEW_DIR` and `MARKER_PATH` fixtures, replace `watch_run._utc_now` where a criterion needs fixed times (2026-11-28 13:00:00 UTC unless stated), and (from b2) create a version 6 database at `RAINCHECK_DB_PATH` with `db.init_db()`.

51. With the fixture and the test config, `main(["--yahoo-brand-id", "103538"])` returns 0 and prints 13 lines: 12 survivor lines whose auction IDs are, in order, `q1253457050`, `k1238908792`, `w1253638859`, `r1253690094`, `g1253685291`, `g1253587518`, `h1253639756`, `s1254022708`, `v1254014004`, `o1253345731`, `t1253436786`, `r1253321861`, then the funnel line.
52. On that run (in b2, the first run on a new database) the funnel line is exactly `funnel brand=103538 pages=1 records=100 parsed=100 invalid=0 duplicate=0 zero_bids=86 with_bids=14 gate.not_womens.pass=12 gate.not_womens.fail=2 gate.negative_keywords.pass=14 gate.negative_keywords.fail=0 errors=0 unacked_review_failures=0 survivors=12 page_cap_reached=no run=1`.
    In b1 it is the same line without ` run=1`.
53. That run writes exactly one file in `REVIEW_DIR`, the empty-state page of criterion 44; stderr contains `Review page: <that path>` and no `REVIEW PAGE` line; stdout does not contain the path; and no marker file exists afterwards.
54. A run on a page built with `make_page` where `a1` (3 bids) has a `風` title and `a2` (2 bids) does not prints only `a2` as a survivor, has `gate.negative_keywords.pass=1 gate.negative_keywords.fail=1 errors=0`, and writes a page with one keyword card for `a1`.
55. When `NotWomensGate.check` is replaced with a function that raises `KeyError` for `a1` only, on the criterion 54 page: `main` returns 3 (D43) after printing everything; stdout has the `a2` survivor line and the funnel line, with `gate.not_womens.pass=1 gate.not_womens.fail=1` and `errors=1`; `a1` is not a survivor; stderr contains `Gate not_womens raised KeyError on listing a1`; and the page has a gate error card for `a1` as well as its keyword card.
    With an unacknowledged marker in place as well, the same run still returns 3, so a gate error and a page failure share one code.
56. With the config file missing, or with an invalid config, `main` returns 1, stdout is empty, stderr contains a line starting `Error: Watch config`, `fetch_page` is never called, no review page or marker is written, and (b2) `db.get_connection` is never called.
57. With `--yahoo-brand-id 999` (valid digits, not in the config), `main` returns 1, stdout is empty, stderr contains `Error: Yahoo brand 999 is not in the watch config`, `fetch_page` is never called, and no review page or marker is written.
58. When every listing has 0 bids, stdout is exactly one funnel line with `with_bids=0`, every `gate.` count 0, `errors=0`, `unacked_review_failures=0`, and `survivors=0`, the exit code is 0, and an empty-state review page is written.
59. When the page cap is reached, the exit code is 0 and the funnel line contains `page_cap_reached=yes`.
60. Page write failure (D41, D42): when `watch.review_page.write_review_page` raises `PermissionError` (simulated) on the criterion 51 run with no marker, `main` returns 3 (D47); stdout is the same 12 survivor lines and the funnel line of criterion 52 except `unacked_review_failures=1`; stderr contains `ERROR: REVIEW PAGE NOT WRITTEN (PermissionError), recorded in <MARKER_PATH>` followed later by `REVIEW PAGE MISSING SINCE 2026-11-28, run --ack after checking`, and no `Review page:` line; `REVIEW_DIR` holds no page; and the marker holds exactly one failure with brand `103538`, `error` `PermissionError`, and `run_id` `null` (b1) or `1` (b2).
61. Nagging: with the criterion 60 marker in place, a later normal run whose page write succeeds and which has no gate error returns 3 (D47), although its own data and page are clean; its stderr contains `REVIEW PAGE MISSING SINCE 2026-11-28, run --ack after checking` before the `Review page:` line; its funnel line has `unacked_review_failures=1`; it writes its review page; and the marker is byte-identical after the run.
62. A second page write failure, on a run started 2026-11-29 13:00:00 UTC, appends a second entry; that run returns 3, its funnel line has `unacked_review_failures=2`, and its nag line still reads `REVIEW PAGE MISSING SINCE 2026-11-28, run --ack after checking`.
63. The marker cannot be written: when the page write raises `PermissionError` and `add_review_failure` raises `PermissionError` (both simulated), with no earlier marker, the run still prints the same stdout as criterion 60 and returns 3 (D47), because its own failure is unacknowledged even though no marker holds it; stderr contains `ERROR: REVIEW PAGE NOT WRITTEN (PermissionError)`, then `ERROR: could not write the review page failure marker at <MARKER_PATH> (PermissionError); later runs will not warn about this failure`, then `REVIEW PAGE MISSING SINCE 2026-11-28, run --ack after checking`; the funnel line has `unacked_review_failures=1`; and no marker or other new file exists afterwards (no further latch), so the next run, with no gate error and its page written, returns 0.
64. Unreadable marker: with a marker containing `not json`, a normal run whose page write succeeds returns 3 (D47, an unreadable marker counts as one unacknowledged failure), stderr contains `REVIEW PAGE MISSING SINCE AN UNKNOWN DATE (unreadable marker at <MARKER_PATH>), run --ack after checking`, the funnel line has `unacked_review_failures=1`, and the marker is byte-identical after the run.
    If the page write also fails, stderr also contains the criterion 63 marker line ending `(ReviewMarkerError); later runs will not warn about this failure`, the funnel line has `unacked_review_failures=2`, the run returns 3, and the marker is still byte-identical.
65. The nag survives a failed run: with the criterion 60 marker, a run whose fetch raises `requests.ConnectionError` returns 1, not 3, because a real failure wins over an unacknowledged one (D47), with stderr containing both the nag line and the RC-24a error line, and the same holds for a missing config file (the marker is read before the config); in both cases the marker is unchanged.
66. `--ack` with the two-failure marker of criterion 62 returns 0, and stdout is exactly these four lines:

    ```
    Acknowledged 2 review page failures since 2026-11-28:
    - 2026-11-28T13:00:00+00:00 brand=103538 run=none error=PermissionError
    - 2026-11-29T13:00:00+00:00 brand=103538 run=none error=PermissionError
    Cleared <MARKER_PATH>.
    ```

    In b2 the entries read `run=1` and `run=2`.
    The marker no longer exists; `fetch_page` is never called; no review page is written; it succeeds with the config file missing (the config is not loaded); and (b2) `db.get_connection` is never called and it succeeds with no database file.
    The next normal run has `unacked_review_failures=0` and no `REVIEW PAGE` line, and returns 0 (D47: the latch is cleared); a one-failure marker prints `Acknowledged 1 review page failure since <date>:`.
67. Other `--ack` cases: with no marker, stdout is exactly `No unacknowledged review page failures.` and the exit code is 0; with an unreadable marker, stdout is exactly `Cleared an unreadable review page failure marker at <MARKER_PATH>.`, the marker is removed, and the exit code is 0; when deleting the marker raises `PermissionError` (simulated), the exit code is 1, stdout is empty, stderr contains `Error: could not remove the review page failure marker (PermissionError)`, and the marker is unchanged; and `--ack --yahoo-brand-id 103538` and an empty argument list each exit 2 with a usage error before the marker is read.
68. When fetching fails (`requests.ConnectionError`, HTTP 503, or a page without `__NEXT_DATA__`), the RC-24a stderr lines and exit code 1 are unchanged, and no review page or marker entry is written.

**Isolation and the rest of the suite (both parts)**

69. A static `ast` check finds that no file in `src/watch/` imports `matching`, `db`, `sqlite3`, `sendemail`, `digest`, `yahoo_scrape`, `ebay_pricing`, `lambda_handler`, `listing_images`, `smtplib`, or `boto3`, and that `src/watch_run.py` imports none of these except `db` and `sqlite3` (from b2).
70. Each branch's diff against `main` changes none of `src/matching.py`, `tests/test_matching.py`, `src/yahoo_scrape.py`, `src/digest.py`, `src/ebay_pricing.py`, `src/sendemail.py`, `src/listing_images.py`, `src/live_keywords.py`, `src/reports.py`, `src/lambda_handler.py`, `src/http_retry.py`, `src/catalog.json`, `src/watch/listing.py`, `src/watch/yahoo_source.py`, `template.yaml`, `Makefile`, or any requirements file; the RC-24b1 diff touches neither `src/schema.sql` nor `src/db.py`; and each diff touches only files listed for its part in "Files touched" (reviewer check).
71. The full test suite passes with no warnings, including the updated RC-24a tests.

### RC-24b2: schema version 6, recording, and the production upgrade

**Schema and migration**

72. `db.SCHEMA_VERSION == 6`, the first line of `src/schema.sql` is `-- Schema version 6 (PRAGMA user_version = 6).`, and `sorted(db.MIGRATIONS) == [1, 2, 3, 4, 5, 6]`.
73. `MIGRATIONS[6]` has exactly three statements, starting in order `CREATE TABLE watch_runs (`, `CREATE TABLE watch_run_listings (`, and `CREATE TABLE watch_gate_results (`; none contains `IF NOT EXISTS`, `ALTER`, `DROP`, or `INDEX`.
74. The diff against `main` changes no statement in `MIGRATIONS[1]` to `MIGRATIONS[5]` (reviewer check), and the SHA-256 of `tests/fixtures/db/schema_v5.sql` is `2dff6a468c2c4a36b5e7256ca10d1855be3fcd0ab06426c3142e9f0e32c964d7`, the hash of `src/schema.sql` at `ac085e6`, which the test holds as a literal.
75. On a new path, `db.init_db()` creates a version 6 database whose `PRAGMA table_info` lists exactly these columns:
    - `watch_runs`: `id, yahoo_brand_id, config_sha256, started_at, finished_at, pages_fetched, record_count, parsed_count, invalid_count, duplicate_count, zero_bid_count, with_bids_count, survivor_count, page_cap_reached`;
    - `watch_run_listings`: `run_id, auction_id, title, bid_count, price_yen, leaf_category_id, image_url`, primary key `(run_id, auction_id)`, and one foreign key `run_id` to `watch_runs(id)` with `ON DELETE CASCADE`;
    - `watch_gate_results`: `run_id, auction_id, gate, passed, error, reason`, primary key `(run_id, auction_id, gate)`, and one composite foreign key `(run_id, auction_id)` to `watch_run_listings(run_id, auction_id)` with `ON DELETE CASCADE`.
    No column of any `watch_` table is named `seller`, `seller_id`, or `seller_hmac`.
76. A version 5 database from `build_v5_database`, with rows in all six tables, migrated by `db.init_db()`: prints `Migrated database at <path> from schema version 5 to 6.`; has `user_version == 6`; has every row of the six old tables equal to before; has all three new tables empty; passes `integrity_check` and `foreign_key_check`; and has the same `table_info`, index list, and foreign keys for all nine tables as a freshly created version 6 database.
77. A version 4 database (the existing RC-22 builder) migrates through 5 to 6 in one `init_db()` call and keeps every row.
78. When `MIGRATIONS[6]` is extended with a failing last statement, `init_db()` on a version 5 database raises `sqlite3.OperationalError`, and the file keeps `user_version == 5`, has no `watch_` table, and has unchanged rows.
79. A version 5 database that already has a table named `watch_runs` fails migration 6 with `sqlite3.OperationalError` and stays at version 5.
80. `init_db()` on a version 6 database is a no-op: version and every row unchanged.
81. `get_connection()` and `get_read_only_connection()` refuse a version 5 database with a message containing `schema version 5`, `expects version 6`, and `Back up the database, then run python3 src/db.py`, and refuse a version 7 database as from a newer RainCheck.

**Constraints**

82. On a version 6 database, each of these `watch_runs` rows raises `sqlite3.IntegrityError`: `yahoo_brand_id` `''` or `'12a'`; `config_sha256` of 63 characters or with an uppercase letter; `finished_at` before `started_at`; `pages_fetched = 0`; any negative count; `page_cap_reached = 2`; `record_count` not equal to `parsed_count + invalid_count + duplicate_count`; `parsed_count` not equal to `zero_bid_count + with_bids_count`; `survivor_count` greater than `with_bids_count`.
83. Each of these `watch_run_listings` rows raises `sqlite3.IntegrityError` (foreign keys on): a `run_id` with no run; `auction_id` of `''` or `'../x'`; a blank title; `bid_count = 0`; `price_yen = 0`; `leaf_category_id = '5x'` or `1.5`; `image_url` of `''` or `'  '`; a repeated `(run_id, auction_id)`.
    `leaf_category_id` and `image_url` of `NULL` are accepted.
84. Each of these `watch_gate_results` rows raises `sqlite3.IntegrityError`: a `(run_id, auction_id)` with no snapshot row, even when the run exists; `passed = 2`; `error = 2`; `error = 1` with `passed = 1`; `error = 1` with reason `'broken'`; `error = 0` with reason `'error: KeyError'`; a reason blank or 81 characters; `gate` of `'Bad'`, `'1gate'`, or 41 characters; a repeated `(run_id, auction_id, gate)`.
85. Deleting a `watch_runs` row (with a `WHERE`) deletes its snapshots and gate rows and no other run's rows; deleting one snapshot deletes only its own gate rows.

**`record_watch_run`**

86. With a valid summary (`started_at` 2026-11-28 13:00:00 UTC, `finished_at` 13:00:05 UTC), two snapshots (one with `leaf_category_id=None` and `image_url=None`), and two gate rows each (one of them an error row), it returns the new run's `id`; stores the run with `started_at == "2026-11-28T13:00:00+00:00"`, `page_cap_reached == 0`, and every count as given; stores both snapshots exactly as given, including the raw title and the `NULL`s; and stores the four gate rows with `passed` and `error` as 0 or 1 and the exact reasons.
87. A `started_at` given at UTC+09:00 is stored converted to `+00:00`.
88. Each of these raises `ValueError` before any connection is opened (checked by replacing `db.get_connection` with a function that fails the test), and leaves all three tables empty:
    - summary: a naive datetime; `finished_at` before `started_at`; a `bool` or negative count; `pages_fetched = 0`; `page_cap_reached = 1` (not a `bool`); each funnel equation broken; a bad `yahoo_brand_id` or `config_sha256`;
    - snapshots: a repeated auction ID; a number of snapshots not equal to `with_bids_count`; an invalid auction ID; a blank title; `bid_count` of 0 or `True`; `price_yen` of 0; a `bool` `leaf_category_id`; a blank `image_url`;
    - gate rows: an auction ID that is not a snapshot; an invalid gate name or reason; a non-`bool` `passed` or `error`; `error=True` with `passed=True`; `error=True` with a reason not starting `error: `; `error=False` with a reason starting `error: `; a repeated `(auction_id, gate)`; one snapshot missing a gate that the others have; all-passed snapshots not equal to `survivor_count`.
89. With `with_bids_count = 0`, `survivor_count = 0`, no snapshots, and no gate rows, the run is stored with no snapshot or gate rows.
90. When the database rejects an insert after the run row and a snapshot were written (simulated by a connection wrapper whose fourth `execute` raises `sqlite3.OperationalError`), the error propagates, all three tables are still empty, and no connection is left open (the suite's `ResourceWarning` guard passes).
91. A missing database file raises `SchemaVersionError` and no file is created; a version 5 file raises `SchemaVersionError` and is unchanged.
92. Two calls with the same arguments store two runs with ids 1 and 2; the first run's rows are unchanged by the second.

**Command with recording**

93. The criterion 51 run stores exactly one `watch_runs` row: `yahoo_brand_id '103538'`, `config_sha256` equal to the test config file's SHA-256, `pages_fetched 1`, `record_count 100`, `parsed_count 100`, `invalid_count 0`, `duplicate_count 0`, `zero_bid_count 86`, `with_bids_count 14`, `survivor_count 12`, `page_cap_reached 0`, and `started_at <= finished_at`, both ending `+00:00`.
    It stores 14 `watch_run_listings` rows, one per listing with bids; for `h1253314322` the row has `bid_count 46`, `price_yen 26000`, `leaf_category_id 2084199089`, and the fixture's exact title and `image_url`.
    It stores 28 `watch_gate_results` rows (14 listings times 2 gates); for `h1253314322` they are `("not_womens", 0, 0, "women's category 2084199089")` and `("negative_keywords", 1, 0, "no negative keyword")` as `(gate, passed, error, reason)`.
    No row has gate `bids_above_zero`, and no zero-bid listing (for example any `z` flea market listing in the fixture) has a snapshot or gate row (D28).
94. With `RAINCHECK_DB_PATH` set to a nonexistent path, `main` returns 1, stdout is empty, stderr contains `Error: No database found at <path>`, `fetch_page` is never called, no review page is written, and the path still does not exist.
95. With a version 5 database, `main` returns 1, stderr contains `expects version 6`, `fetch_page` is never called, no review page is written, and the file's SHA-256 is unchanged.
96. When `db.record_watch_run` raises `sqlite3.OperationalError`, `main` returns 1, stdout is empty, stderr contains `Error: could not record the watch run (OperationalError)`, and `REVIEW_DIR` holds no page (the one written for this run was deleted).
    When the page write had also failed on that run, no marker entry is added and stderr has no `ERROR: REVIEW PAGE NOT WRITTEN` line, because the run failed (step 10 of "Run order").
97. When fetching fails (as in criterion 68), all three watch tables stay empty.
98. Running the command twice on the fixture stores two runs (the second funnel line ends `run=2`), 28 snapshots, and 56 gate rows, writes two review pages, and leaves the first run's rows unchanged.
99. The criterion 58 run (no listings with bids) stores one run with `zero_bid_count` equal to `parsed_count`, `with_bids_count 0`, `survivor_count 0`, and no snapshot or gate rows.
100. The criterion 55 run (a gate error) exits 3 and is stored with `a1`'s rows `("not_womens", 0, 1, "error: KeyError")` and `("negative_keywords", 0, 0, "negative keyword 風")`, and `SELECT SUM(error) FROM watch_gate_results WHERE run_id = 1` gives 1.
101. The criterion 60 run (the review page could not be written) is stored completely (D41): one `watch_runs` row, 14 snapshots, and 28 gate rows, as in criterion 93, and its marker entry's `run_id` equals that run's `id`, 1.

**Production upgrade (D38)**

102. The README has a section "Upgrading a database to schema version 6" that lists steps P0 to P6 and L1 to L4 as in this spec and says the production upgrade runs right after RC-24b2 merges by redeploying the unchanged Lambda from `main`; a docs test checks that each step label appears in order, and the reviewer checks the commands against this spec.
103. Rehearsal of P2 and P3, automated: with `RAINCHECK_DB_PATH` pointing at a copy of a `build_v5_database` file, running `src/db.py` without `--seed` in a subprocess exits 0 and prints `Migrated database at <copy> from schema version 5 to 6.`; the copy then has `user_version 6`, `integrity_check` `ok`, an empty `foreign_key_check`, the six old tables' rows equal to the original's, and the three new tables empty; the original file is byte-identical to before.
104. Orchestrator check, not automated: right after the RC-24b2 merge and before any other deploy from `main`, the orchestrator runs P0 to P6 with Nick, shows each result, and records the P1 and P5 `VersionId` values and the P6 outcome in the pull request.

**The rest of the suite**

105. The full test suite passes with no warnings, including the updated RC-22 and RC-24a tests.

## Edge cases

- **Empty results:** a brand page with no records produces a run with every count 0 except `pages_fetched`, an empty-state review page, only the funnel line on stdout, and (b2) one stored run with no snapshot or gate rows.
  No listings with bids is a normal day (criteria 58 and 99).
- **`None` or missing values:** no category data passes `not_womens` (criterion 16); a missing image URL shows `No photo` (criterion 43) and is stored as `NULL` (criterion 86); a missing leaf category is stored as `NULL`; a missing `womens_category_ids`, `negative_keywords`, or `unless` key means an empty list (criterion 9).
- **Network failure or bad HTTP status:** unchanged from RC-24a; no review page, no marker entry, and nothing recorded (criteria 68 and 97); an earlier unacknowledged failure still nags (criterion 65).
- **Malformed input:** an invalid config fails before any fetch or database access and lists every field problem (criteria 7, 8, and 56); a malformed database or version fails before any fetch (criteria 94 and 95); a malformed marker counts as one unacknowledged failure with an unknown date and is never overwritten by a run (criteria 50 and 64).
- **Hostile scraped text:** titles and URLs are escaped on the page, and only `http` and `https` URLs become links or images (criteria 42 and 43); terminal output keeps RC-24a's display sanitizing; a keyword or exception with a control character is a config error; the marker stores only the exception class name, never a message or title.
- **Duplicates:** two runs are two rows and two pages (criteria 92 and 98); a repeated snapshot or `(auction_id, gate)` in one run is refused before writing (criterion 88) and by the primary keys (criteria 83 and 84); duplicate config keywords, exceptions, IDs, and names are config errors; a page file that already exists is never overwritten (criterion 46), and if a run hits one, it is a page write failure that goes into the marker.
- **A config value that would remove everything:** category IDs `0`, `23000`, and `23172` are rejected (criterion 8); an exception equal to its keyword is rejected.
- **A women's category nobody configured:** IDs decide, so the listing passes, and one warning per run names the ID (criteria 18 and 19).
- **A women's item in a brand branch not split by gender:** passes; recorded as a known gap (criterion 20).
- **ASCII keywords inside longer words, and Japanese keywords inside longer words:** `hexa` does not match `hexagon` (criteria 22 and 29), while `風` matches anywhere, so `風合い` needs its exception (criteria 23 and 31).
- **A run that fails while the marker is unacknowledged:** it exits 1, not 3, because a real failure is more severe; it still prints the nag line first (criterion 65).
- **A gate error:** the listing fails that gate with an error reason, every other gate and listing still runs, `errors=` counts it, the page shows a gate error card, and the run exits 3 after everything is stored and printed (criteria 34, 55, and 100).
- **The review page cannot be written:** the run finishes and is stored, a marker entry is added, and every later run nags until `--ack` (criteria 60 to 62 and 101); every one of those runs exits 3 until `--ack`, and the first clean run after `--ack` exits 0 (D47, criteria 60 to 64 and 66).
- **The marker cannot be written either:** one explicit stderr line says later runs will not warn, and nothing else is created (criterion 63).
- **`--ack` while a run is in progress:** if the run adds a failure after `--ack` read the marker, `--ack` may delete that new entry with the old ones; at one manual run a day this is unlikely, and the run's own stderr and funnel line still showed the failure.
- **A database write failure halfway:** the transaction rolls back completely, the run's review page is deleted, and no marker entry is added (criteria 90 and 96).
- **Concurrent runs:** `BEGIN IMMEDIATE` serializes the two writes; each gets its own run id, and pages have distinct microsecond file names; two runs adding marker entries at the same moment could lose one entry (the second `os.replace` wins), which is accepted at today's one run a day.
- **Photos that expire:** the page hotlinks Yahoo's image URLs, so an old page may later show broken images; the snapshot keeps the URL and title.
- **Partial rollback:** version 5 code refuses a version 6 database and version 6 code refuses version 5 (criterion 81), so mismatches fail loudly.

## Test plan

- **No network, no real database, no email, no files in the repository:** `tests/conftest.py` already blocks sockets and DNS, points `RAINCHECK_DB_PATH` at `tmp_path`, sets dry run, and makes `load_dotenv` a no-op; RC-24b1 adds an autouse fixture pointing `watch.review_page.REVIEW_DIR` and `watch.review_latch.MARKER_PATH` at `tmp_path`; every command test replaces `fetch_page`.
- **Fixtures:** the existing sanitized fixture page; `tests/rc24_pages.py` (`make_record`, `make_page`) for synthetic pages, including titles with `風` and `imageUrl` values on a reserved `.test` host; and, for b2, `tests/fixtures/db/schema_v5.sql`, a frozen copy of the version 5 schema, and `tests/rc24b_db.py`, whose `build_v5_database` inserts at least one row into each of the six version 5 tables with literal values.
- **Config tests** write TOML into `tmp_path` with `tests/rc24b_config.py`, never edit `config/watches.toml`, and compare whole error messages where a criterion gives one.
  Criterion 1 is the one test that reads the committed file.
- **Keyword matcher tests** call `watch.keywords` directly with the literal strings of criteria 21 to 25 and never import `matching`.
- **Parity tests (D46)** live only in `tests/test_rc24b_matching_parity.py`, which imports `matching` from `src/` and `watch.keywords`, and parametrizes over the literal cases of criterion 26 with the expected old answer beside each, plus the fixture titles; a failure message names the title and keyword.
  The test-writer copies no matching logic into the test; both answers come from the real modules.
  RC-24e deletes this file when it retires `src/matching.py`.
- **Marker tests** write marker bytes into `tmp_path` directly for the unreadable cases, simulate write and delete failures by replacing `os.replace`, `tempfile.mkstemp`, or `Path.unlink` inside `watch.review_latch` with `monkeypatch`, and compare whole files byte for byte.
- **Gate tests** build listings with `parse_record(make_record(...))` or from the fixture, so they use real `Listing` values, and read warnings with `caplog` filtered to the `watch.gates` logger.
- **Review page tests** parse the page with the standard library `html.parser` to find cards, attributes, and text, and use plain string checks only for the escaping and "no script" criteria.
- **Schema tests** use `tests/dbhelpers.py` (plain `sqlite3`, bypassing the version check) to insert rows and compare shapes, following `tests/test_rc22_schema_v5.py`.
- **Atomicity test (criterion 90)** replaces `db.get_connection` with a function returning a thin wrapper around a real connection to the temp database whose fourth `execute` raises, then checks all three tables with a fresh connection.
- **Command tests** call `watch_run.main(argv)` in-process with `capsys` and `caplog`, replace `watch_run._utc_now` where a criterion needs fixed times, and read the database with `dbhelpers.rows`.
- **Existing tests updated** as listed in "Files touched"; the test-writer changes them only as far as the new command requirements (b1) and the version bump (b2) force, and says which RC-24a criterion each superseded test now checks.
- **Verification (verifier stage), RC-24b1:** run `.venv/bin/python src/watch_run.py --yahoo-brand-id 103538` once live (a read-only GET of at most a few pages), confirm the funnel line, that women's listings are gone from the survivors, and that a review page was written under `watch_review/`; open the page in Chrome and check that photos render, cards are aligned, the empty state or cards read well, and Chrome offers translation.
  Then run once with a temporary test config whose keyword matches at least one live listing with bids, and check the card's photo, reason, link, and title.
  Then make `watch_review/` read-only (`chmod 0500`), run once, and confirm the run finishes with the survivors, the `ERROR: REVIEW PAGE NOT WRITTEN` and nag lines, `unacked_review_failures=1`, exit code 3, and a marker in the documented format; restore the folder's permissions, run again and confirm the nag and exit code 3; then run `--ack`, confirm its output, exit code 0, and that the marker is gone, and run once more to confirm `unacked_review_failures=0` and exit code 0.
- **Verification, RC-24b2:** against a throwaway database created with `python3 src/db.py` under a temporary `RAINCHECK_DB_PATH`, run the command once live and confirm that the three watch tables hold one run, snapshots only for listings with bids, and two gate rows per snapshot; also run the P2 and P3 checks on a throwaway version 5 database built from `tests/fixtures/db/schema_v5.sql`.
  The verifier never touches `src/raincheck.db` or S3.

## Shared-file conflicts

- **RC-24b1 touches no shared file** (`src/schema.sql`, `src/db.py`, and `src/catalog.json` are untouched).
  It does not touch `src/matching.py` or `tests/test_matching.py` (D45).
  Its parity test reads `src/matching.py` (D46), so a later feature that changes the deal path's matching must also update `tests/test_rc24b_matching_parity.py` or decide deliberately where the two should differ; that is a review dependency, not a file conflict.
  It also edits `src/watch/gates.py`, `src/watch_run.py`, `tests/conftest.py`, `.gitignore`, and the RC-24a tests, so it runs one at a time with RC-24b2 and RC-24c.
- **RC-24b2 touches `src/schema.sql` and `src/db.py`**, so it must not run in parallel with any feature touching either, including RC-24c.
  It also edits RC-22 tests and test tooling, so any RC-22 follow-up must be merged one at a time with it.
- **The `remove-seller-ids` branch (D29)** edits only `eval/sneaker_labeling`, which RC-24b does not touch, so it can merge in any order.
- `README.md` and `docs/BACKLOG.md` may need small merges if other branches edit the same sections.

## Open questions

None.
Nick settled the last question of the third draft as D47.

## Amendments

**2026-11-29, after the RC-24b1 review (D48):**

- A negative keyword or an `unless` entry with leading or trailing whitespace is a config error, reported like every other field problem with its location (for example `brands.rick_owens.negative_keywords[0].keyword` or `...negative_keywords[0].unless[1]`) and without echoing the value.
  Whitespace inside a keyword, such as `box logo`, stays allowed.
  Nick's reason: keywords are words; word-plus-space variants would bloat the list, and a typo must fail loudly instead of silently weakening the keyword.
- The loader's "each exception contains its keyword" check uses exactly the same comparison as `KeywordRule` (both sides passed through `keywords.normalize_text`, with no stripping), so any config the loader accepts can be turned into gates without error.
  The RC-24b1 review found the loader stripped the keyword while `KeywordRule` did not, so `keyword = "風 "` with `unless = ["風合い"]` loaded and then crashed `watch_run.py` with a traceback.
- A config path that exists but cannot be read (for example a directory or a permission error) raises `WatchConfigError` with the message `Watch config at <path> could not be read (<ClassName>)`, so the command exits 1 with a clean `Error:` line.
- New acceptance criteria, added to RC-24b1 without renumbering:
  - 7a. A keyword with leading or trailing whitespace, and separately an `unless` entry with leading or trailing whitespace, each raise `WatchConfigError` naming the exact location; the message never contains the keyword text.
  - 7b. A keyword with whitespace in the middle loads.
  - 7c. Every config that `load_watch_config` accepts in the config tests also builds its shared gates with `build_shared_gates` without raising.
  - 7d. `load_watch_config` pointed at a directory raises `WatchConfigError` with the "could not be read" message, and `watch_run.py` then exits 1 with one `Error:` line and no traceback.
- `tests/rc24b_html.py` is added to "Files touched".

**2026-11-30, after the RC-24b2 review (approved with minor findings):**

- `src/watch_run.py`: any `ValueError` from `record_watch_run` (for example the clock stepping backwards between `started_at` and `finished_at`) is reported like a database failure: the page is deleted, no marker entry is added, stderr gets `Error: could not record the watch run (ValueError)`, stdout stays empty, and the run exits 1.
  The existing clean errors for an unopenable database at the early check (`Error: could not open the database (<Class>)`) and for `SchemaVersionError` during recording (`Error: <message>`) are now specified and tested.
- README upgrade procedure, so a person following it cannot slip:
  - P1 and L1: after copying, make the backup read-only with `chmod 0400`, so a mistaken path in a later step fails with "attempt to write a readonly database" instead of changing the backup.
  - P3: give the full smoke-test command, `RAINCHECK_DB_PATH=<working file> .venv/bin/python src/reports.py doctor`, in the same form as P2.
  - L1 to L4: keep every local job stopped from L1 until L4 is done, and before replacing the file confirm there is no `<db>-journal` or `<db>-wal` file next to it.
  - P2: if `db.py` prints only `Database initialized at <path>.` and no `Migrated database ...` line, the path was wrong and a new empty database was created; stop.
- `docs/reports.md` and `docs/database.md` are updated for version 6 (they are added to "Files touched" for RC-24b2), and `tests/test_rc24b_cli.py` is listed for RC-24b2 as well as RC-24b1.
- New acceptance criteria, added to RC-24b2 without renumbering:
  - 96a. `db.get_connection` raising `sqlite3.OperationalError` at the early check makes the command exit 1 with `Error: could not open the database (OperationalError)`, no fetch, and no exception text in the output.
  - 96b. `record_watch_run` raising `db.SchemaVersionError` makes the command exit 1 with `Error: <message>`, an empty stdout, and no review page left behind.
  - 96c. `record_watch_run` raising `ValueError` makes the command exit 1 with `Error: could not record the watch run (ValueError)`, an empty stdout, no review page left behind, and no marker entry.
- Found while checking the amended procedure (2026-11-30): a copy of a `chmod 0400` backup is also read-only, so P2 as written failed with "attempt to write a readonly database" (reproduced with a version 5 test database).
  P2 and L2 therefore make the working file writable with `chmod 0600 <working file>` right after copying it, before migrating; the backup stays read-only.
  - 102b. The README's P2 and L2 each contain `chmod 0600` for the working file, after the copy and before the migration command.
  - 102a. The README procedure contains the `chmod 0400` step in P1 and L1, the full P3 command, the L4 journal and WAL check, and the P2 "only initialized means wrong path" warning; `docs/reports.md` and `docs/database.md` mention version 6.

- Found by the verifier's rehearsal of L1 to L4 (2026-11-30): a successful migration prints two lines, `Migrated database ...` and then `Database initialized at <path>.`, and on data with existing findings `reports.py doctor` exits 3, which a reader could mistake for a failed migration.
  - 102c. The README's P2 says a successful migration prints the `Migrated database ...` line followed by `Database initialized at <path>.`.
  - 102d. The README's P3 says doctor exits 0 with no error findings and 3 with at least one, that its findings describe the existing deal data rather than the migration, and that the checks above are what decide whether the migration succeeded; only an `Error:` line with exit 1 means stop.

## Rollback

- **RC-24b1:** revert its merge commit; it writes no database, so no data changes, and reverting restores RC-24a's command exactly.
  Review pages already written and the review page failure marker are local, git-ignored files and can simply be deleted (or the marker cleared with `--ack` before reverting).
- **RC-24b2 before any database upgrade:** revert the merge commit; no data changed.
- **Local database after L4:** restore the L1 backup over the database path with the previous release checked out.
  Watch runs recorded since are lost, which loses only funnel and snapshot history.
- **Production after P2 or P3 but before P5:** discard the working file; production is untouched.
  If P4 already deployed version 6, redeploy the previous release.
- **Production after P5:** redeploy the previous release, then restore the P1 `VersionId` as the current object after verifying its integrity and version 5, as in the README's S3 restore guidance; keep the version 6 object for investigation.
  Because the Lambda does not write the watch tables until RC-24d, and the deal tables changed only through normal runs, the loss is at most the deal rows recorded since P5, which may be emailed once more.
- Version 5 code refuses a version 6 database and version 6 code refuses version 5, so a partial rollback fails loudly instead of corrupting data.
