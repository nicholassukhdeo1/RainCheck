# RC-24c1: Bids email

**Status:** Approved by Nick on 2026-12-21; the four open questions are settled (D73 to D76)
**Backlog item:** RC-24 in `docs/BACKLOG.md`, piece RC-24c1 (the first half of the old RC-24c outline)

## Summary

RC-24c1 emails the watch pipeline's survivors: every listing on a brand's most-bid page that has at least one bid, is not women's wear, and has no negative keyword.
Each row has a photo, the bid count, the price, the end time, and a link, and each listing is emailed once.

## Motivation

On 2026-12-21 the first real email from the Mac came from the old deal job (`src/yahoo_scrape.py`), which compares catalog items with a market price and never looks at bids.
Neither emailed item was among the page's listings with bids.
Nick restated his rule that day: look at the brand page of items with bids, and send everything there that is not women's wear.

The watch pipeline already applies that rule but only stores and prints the result (`src/watch_run.py`).
Its stored run from that day, read from the local database, shows 100 records, 92 without bids, 8 with bids, 2 removed as women's, and 6 survivors.

`RAINCHECK_LOCAL_JOBS` is now `ebay,watch`, so the old deal email is off and Nick gets no listing email at all until this piece ships.
That is why it is kept small and goes before the type classifier.

### The negative keyword gate is an extra filter

Nick's sentence names two rules: has bids, and not women's.
The pipeline also has a third, settled rule (D33): the negative keyword bank, today only `風` ("-style", a lookalike marker).
This piece keeps it.
It removed nothing on 2026-12-21, every removal is shown on the review page, and the email's footer counts removals, so it can never hide a listing silently.

### Open fact: 5 listings or 6

Nick counted 5 listings on the page, and the pipeline found 6 survivors.
The reason is unknown, and this spec does not guess it.
To resolve it, compare his 5 with the six stored survivors:

| Auction ID | Bids | Price |
| --- | --- | --- |
| `t1255454907` | 16 | ¥30,500 |
| `g1257010302` | 5 | ¥23,000 |
| `k1256981338` | 5 | ¥36,000 |
| `u1256991502` | 3 | ¥51,000 |
| `w1249215095` | 3 | ¥1,200 |
| `m1257130118` | 2 | ¥23 |

The two removed as women's (category `2084199089`) were `o1256627165` (6 bids) and `p1257086841` (2 bids).
A link is `https://auctions.yahoo.co.jp/jp/auction/` followed by the ID.
If the comparison shows a wrong survivor, that is a gate problem with its own fix; it does not change this email's design.

## Scope

### Settled decisions that apply

- **A listing is emailed once.**
  Settled decision 3 in `docs/specs/RC-24-watch-pipeline.md` says "Report each survivor once per watch".
  Nick's new wording says which listings qualify and says nothing about repeating them, so it does not reopen that decision, and this spec builds "once".
  The consequence to know when approving: a listing emailed at 1 bid is not emailed again when it reaches 16 bids.
- **There are no watches yet, so "once per watch" means once per brand here.**
  RC-24c2 gives each listing at most one watch within its brand, so once per brand stays correct after it.
- **Recorded as emailed only after a successful send** (the RC-10 rule).
- **The review page nag goes in the subject** (D42).
- **Bids above 0, not women's, and negative keywords decide a survivor** (D28, D32, D33).

### In scope

- A pure email builder in `src/watch/`.
- `src/watch_run.py` flags `--email`, `--preview`, and `--send-preview`.
- Schema version 7: one new table that remembers which listings were emailed.
- The local runner passes `--email`, understands exit code 4 from a watch job, and gives watch jobs the stamp reserve.
- A fix in `src/sendemail.py`, so an error while closing the Gmail connection cannot turn a delivered email into a "failed" one.
- README and handoff updates.

### Out of scope

- The type classifier, buckets, routing, and per-watch gates (RC-24c2).
- Any change to the gates, `config/watches.toml`, or what counts as a survivor.
- Prices in dollars, market prices, discounts, and translated titles.
- Emailing a listing again when its bids or price change.
- Any change to `src/yahoo_scrape.py`, `src/digest.py`, `src/lambda_handler.py`, `template.yaml`, `Makefile`, or `src/catalog.json`.
- Any AWS action, and any upload of the local database.
- Deleting old runs or emailed rows.

## Design

### What can be reused

| Module | Decision | Why |
| --- | --- | --- |
| `src/sendemail.py` | Reused | It knows nothing about deals and already supports inline photos and dry run. |
| `src/listing_images.py` | Reused | It takes a listing URL and an image URL, imports nothing from the deal code, and RC-24e does not park it. |
| `src/digest.py` | Not reused | Its rows need a market price and a discount, and RC-24e parks its deal parts. |

A test forbids every file in `src/watch/` from importing `db`, `sendemail`, `listing_images`, or `digest`.
That stays true: the builder in `src/watch/` is pure, and only `src/watch_run.py` imports `sendemail` and `listing_images`.
The builder carries its own small end-time helper instead of importing `digest.py`, for the same reason as D45.

Checked while planning: all six photos of 2026-12-21 downloaded through `prepare_listing_image`, all 14 listings with bids in the saved fixture have an accepted photo URL and an end time, and Yahoo's source photos are at most 300 by 300 pixels.

### Files touched

| File | Change |
| --- | --- |
| `src/watch/bids_email.py` (new) | `PageSummary`, `BidsEmail`, `build_bids_email`. |
| `src/watch/review_latch.py` | New `nag_subject(state)`, the short nag for a subject. |
| `src/watch_run.py` | The three flags, photos, sending, recording, and exit code 4. |
| `src/schema.sql`, `src/db.py` | Version 7, migration 7, `get_emailed_auction_ids`, `recording_watch_email`. |
| `src/local_runner.py` | `--email` in the watch command, exit 4 for watch jobs, the reserve for watch jobs, neutral wording. |
| `src/sendemail.py` | Report success once Gmail accepted the message. |
| `README.md`, `docs/usage.md`, `docs/database.md`, `docs/reports.md` | The email, the flags, exit codes, and version 7 upgrade steps. |
| `.env.example` | The comment for `watch` says that it sends the bids email. |
| `CLAUDE.md`, `AGENTS.md` | Handoff, and "schema version 6" becomes 7 (`tests/test_rc10_docs.py` fails otherwise). |
| `docs/BACKLOG.md` | The edits listed below. |
| Tests | See "Test plan". |

### Schema changes and migration

Schema version 7 adds one table, and migration 7 is the single matching `CREATE TABLE` statement:

```sql
CREATE TABLE IF NOT EXISTS watch_emailed_listings (
    yahoo_brand_id  TEXT NOT NULL CHECK (length(yahoo_brand_id) > 0 AND yahoo_brand_id NOT GLOB '*[^0-9]*'),
    auction_id      TEXT NOT NULL,
    run_id          INTEGER NOT NULL,
    emailed_at      TEXT NOT NULL,
    PRIMARY KEY (yahoo_brand_id, auction_id),
    FOREIGN KEY (run_id, auction_id) REFERENCES watch_run_listings(run_id, auction_id)
);
```

- The primary key is the "once" rule, enforced by the database.
- `run_id` names the run whose email carried the listing, so its bids and price at that time can be looked up.
- There is no `ON DELETE CASCADE` on purpose: deleting an old run must fail loudly instead of erasing the memory that a listing was emailed.

A table is needed because nothing stored today says whether a listing was emailed; a survivor row only says it passed the gates.

**Upgrading Nick's Mac (version 6 to 7).**
The hourly runner uses the main checkout, so pulling the new code before upgrading makes every start fail its database check and send an email.
The README gets these steps, each run by Nick:

1. Run `.venv/bin/python src/local_runner.py uninstall`.
2. Pull `main`.
3. Back up, migrate a copy, check it, and swap it in with the existing steps L1 to L4, now from version 6 to 7.
4. Run `.venv/bin/python src/watch_run.py --yahoo-brand-id 103538 --preview` to see the email.
5. Run `.venv/bin/python src/local_runner.py install`.

The first scheduled email then carries every current survivor, because the new table is empty.
If that day's watch job already has a stamp, the email comes the next day, unless Nick deletes that stamp as the README already describes.

**Production.**
The S3 database is still at version 5.
When AWS returns, one `src/db.py` run on a copy applies migrations 6 and 7 together, with the existing steps P0 to P6.
The README section is renamed "Upgrading a database to schema version 7", and every link to it is updated.

### Command line

| Command | Stores a run | Sends | Marks as emailed |
| --- | --- | --- | --- |
| `--yahoo-brand-id N` (unchanged) | Yes | No | No |
| `--yahoo-brand-id N --email` | Yes | Yes | Yes |
| `--yahoo-brand-id N --preview` | No | No, prints it | No |
| `--yahoo-brand-id N --send-preview` | No | Yes, labeled PREVIEW | No |

The three new flags exclude each other and `--ack`; a bad combination is a usage error (exit 2) before any fetch.
Only the runner needs `--email`, so typing the plain command by hand can never send or use up a listing.

### The email

One email per brand, because the runner already runs one job per brand.
Rows keep the page's order, most bids first, with no row limit.

- **Subject:** `RainCheck: 6 listings with bids - Rick Owens - 2026-12-21` (`1 listing with bids` for one).
  The date is the Mac's local date.
  With unacknowledged review page failures it becomes `RainCheck: REVIEW PAGE MISSING SINCE 2026-11-30 - 6 listings with bids - ...`, or `REVIEW PAGE MISSING SINCE AN UNKNOWN DATE` for an unreadable marker.
  The nag goes first so a phone does not cut it off.
  A preview starts with `RainCheck PREVIEW:`.
- **Nothing new (D73):** the subject is `RainCheck: nothing new with bids - Rick Owens - 2026-12-21`, with the nag first when there is one.
  The body says that no new listing passed, followed by the footer, and has no rows or photos.
- **Row:** the photo, linked to the listing; the title, linked, with `lang="ja"`; `16 bids`; `Current price ¥30,500`; `Ends 2026-12-22 22:10 JST (may change)`; `Time left when this email was made: 1d 3h 5m`.
  A missing end time shows `End time unavailable`, and a past one shows `End time passed; check the listing`.
- **Footer:** the page's counts in plain words, so Nick can compare the email with the page himself, for example:

  ```
  Yahoo page: 100 listings read, 92 with no bids, 8 with bids.
  Removed: 2 women's, 0 negative keyword, 0 gate errors.
  Passed: 6, of which 0 were emailed before.
  ```

  It adds a line when some records could not be read or the page cap was reached, because both can hide a listing.
  A listing can fail two gates, so the removed counts can add up to more than the number of removed listings.
- **Nag line in the body:** the full `nag_line` text, which names `--ack`.
- **Text version:** the same facts, with the plain link.
- Every value is escaped with `html.escape(..., quote=True)`, and control characters and line breaks in titles and the brand name become spaces.
  Photos are inline (`cid:`), so the HTML has no remote image.
- The HTML uses the old deal email's look (Arial, 16 px margins, at most 600 px wide) with inline styles only, and it fits a 390 px phone without scrolling sideways.

### Photos

`src/watch_run.py` calls `listing_images.prepare_listing_image(listing.url, listing.image_url)` for each listing to be emailed, inside one `image_budget()`.
That module already limits a run to 60 requests and 300 seconds.
An unexpected exception counts as "no photo" and logs only its class name.
Photos past 8 MiB in total count as "no photo", as in RC-19.
A listing without a photo is still emailed, with `Photo unavailable` where the photo would be, and it is marked as emailed (D74).
Photos are 100 by 100 pixels, the size `listing_images.py` already makes, so that file does not change (D75).

### Interfaces

```python
# src/watch/bids_email.py
def build_bids_email(listings, photos, summary: PageSummary, *, brand_name: str, run_date: date,
                     created_at: datetime, nag_subject: str | None, nag_line: str | None,
                     preview: bool = False) -> BidsEmail
```

`photos` maps an auction ID to an object with a `cid`, so the builder never imports `listing_images`.
`BidsEmail` is a frozen dataclass with `subject`, `html`, `text`, and `inline_images` (exactly the photos of the rows shown).
A `created_at` without a timezone raises `ValueError`.

```python
# src/db.py
def get_emailed_auction_ids(yahoo_brand_id: str) -> set[str]

@contextmanager
def recording_watch_email(yahoo_brand_id: str, run_id: int, auction_ids, emailed_at: datetime)
```

`recording_watch_email` checks its input (`ValueError` before opening the database), runs `BEGIN IMMEDIATE`, inserts one row per listing, and then hands control to the caller, who sends the email.
It commits when the block ends normally and rolls back on any exception.

**Why the rows are inserted before the send but committed after it.**
Almost everything that can go wrong with the database (locked, read-only, wrong run ID, already emailed) then goes wrong before the email leaves, so nothing was sent and a retry is safe.
Only the final commit can still fail after the send.
The cost is a database lock during the send, which is negligible: the runner runs one job at a time.

### Run order with `--email`

Everything up to and including the funnel line is unchanged, so the run, its snapshots, and its review page are stored whatever happens to the email.
Then:

1. Read the emailed IDs for the brand and keep the survivors that are not among them.
2. Prepare photos, then take `created_at`, then build the email.
3. If there is nothing new, the email is the short "nothing new" one (D73); steps 4 to 6 apply to it, except that there is nothing to mark, so it is sent without `recording_watch_email`.
4. If dry run is on, print the email through `send_email` and mark nothing as emailed.
5. Otherwise send inside `recording_watch_email`.
6. Print `email brand=103538 new=6 already_emailed=0 no_photo=0 result=sent`, where `result` is `sent`, `nothing_new` (the short email was sent), `dry_run`, `failed`, or `sent_not_recorded`.

### Exit codes

| Code | Meaning with `--email` |
| --- | --- |
| 0 | Clean run; the email was sent, either with listings or as "nothing new". |
| 1 | A failure as today, or the email was not sent. In the second case the run is stored and printed. |
| 3 | The email part succeeded, but a gate raised an error or a review page failure is unacknowledged. |
| 4 (new) | The email was sent, but marking its listings as emailed failed. |

4 wins over 1, and 1 wins over 3.

### The runner: what happens after each failure

`classify` treats exit 4 from a `watch-*` job as `sent_then_failed`, the same as the deal job: done for the day, no retry, and an email to Nick.

| What happened | Exit | Stamp | Next hourly start | Result |
| --- | --- | --- | --- | --- |
| Yahoo, config, or database failure before the send | 1 | No | Runs again | Nothing was sent or marked. |
| Run stored, then Gmail refused or timed out | 1 | No | Fetches and stores a new run, and sends the listings still on the page | Nothing was marked, so nothing is lost. |
| Email sent and marked, then a gate error or nag | 3 | Yes | Nothing | Sent once. |
| Email sent and marked, but the stamp and the reserve both failed | 0 or 3 | No | Runs again, finds them marked | Sent once. |
| Email sent, then the commit failed | 4 | Yes | Nothing | Sent once that day; the next day's email can repeat them once, and the notice says so. |
| Process killed between Gmail's acceptance and the commit | none | No | Runs again | Can be sent twice. |
| Gmail refused the "nothing new" email | 1 | No | Runs again | Tried again; any listing that appeared since is in it. |

The exit 4 row and the killed-process row can repeat a listing, and no row loses one.
There is one more rare repeat: Gmail accepts the message but its answer never arrives, so `send_email` reports a failure and the next start sends again.
No program can tell that case from a real failure, and D62 already chose a repeat over a loss.
If, in the exit 4 case, the stamp and the reserve also both fail, the repeat can come at the next hourly start instead of the next day.
The kill case is the cost Nick already accepted for the deal job (D62): no program can make "Gmail accepted it" and "the database saved it" happen in one step, so it must risk either a repeat or a loss, and D62 chose the repeat.

**The reserve file (RC-25, D68) applies too.**
The table protects against a lost stamp in every case except exit 4.
A full disk could cause both the failed commit and a failed stamp, and the job would then email every hour, so watch jobs also get the 4,096-byte reserve before they start.
The runner's messages that say "digest" become "email".
For a watch job, the "both failed" message says to set `RAINCHECK_LOCAL_JOBS=ebay`, instead of the deal job's advice.
It names the exact value because an empty list means all three jobs, which would turn the old deal email back on.
The watch command also keeps its exit code when its log cannot be written: a failed write would otherwise turn it into 1 (or 120 when output is buffered), and the runner would retry an email that was already sent.

If Gmail itself is down, the runner's failure notice cannot arrive either; it is only in `runner.log` (D59, unchanged).

### Preview safety rules

RC-19's rules exist so that a preview can never change real history.
This preview keeps them as follows:

- It never opens any database, so the RC-19 rule "name a separate database file" has nothing to protect and is not needed.
- It writes no review page and no marker; it reads the marker so the nag shows.
- `--send-preview` with dry run on is refused with exit 1 before any fetch.
- The subject and the body say it is a preview, that it may repeat listings, and that nothing was marked as emailed.
- It shows every current survivor, and with no survivors it prints `No listings to preview` and sends nothing.
- It exits 0, 1, or 3 by the same rules as above.

### When AWS returns

- The Lambda has no watch code until RC-24d, so the bids email cannot be sent twice.
- The old deal digest cannot be sent twice either, as long as `RAINCHECK_LOCAL_JOBS` leaves out `deals`, which it does today.
- **The old deal email stays off (D76).**
  The Lambda's daily schedule restarts on its own when the account is reinstated, so it must be switched off by hand.
  The README's "When AWS returns" section gets these steps, run by Nick:
  1. First, turn off the `DailySchedule` schedule in the AWS console (Amazon EventBridge Scheduler, Region `us-east-2`).
  2. Before the next deployment, change its `State` in `template.yaml` to `DISABLED` in its own small pull request, because a deployment of today's template turns it on again.
  3. Leave `RAINCHECK_LOCAL_JOBS=ebay,watch` on the Mac.
- If AWS returns and a 09:00 JST run comes before step 1, one old deal email can still arrive.
- With the schedule off, the Lambda also stops collecting eBay prices; the Mac's `ebay` job keeps collecting them in the local database.
- `README.md`, `.env.example`, `CLAUDE.md`, `AGENTS.md`, and `docs/BACKLOG.md` say to set `RAINCHECK_LOCAL_JOBS=watch` when AWS returns, so the Lambda owns the digest; this piece replaces that advice with the steps above.
- When RC-24d moves the watch run to AWS, the production table `watch_emailed_listings` will be empty, so that spec must stop the local watch job and decide how to carry the emailed IDs over without uploading the local database.
  The outline now says so.

### Backlog edits (for the implementer)

In the RC-24 entry of `docs/BACKLOG.md`:

- **Size:** `L (split into RC-24a, RC-24b, RC-24c1, RC-24c2, RC-24d, and RC-24e; see the spec's proposed split)`.
- **Touches:** add `- **Touches (RC-24c1):** see docs/specs/RC-24c1-bids-email.md; src/schema.sql and src/db.py (schema version 7), new src/watch/bids_email.py, src/watch/review_latch.py, src/watch_run.py, src/local_runner.py, src/sendemail.py`, and change `(RC-24c)` to `(RC-24c2)` in "later pieces".
- **Scope:** replace "RC-24c adds the type classifier, routing, report-once storage, and a preview email" with "RC-24c1 emails each new survivor once, with report-once storage and a preview; RC-24c2 adds the type classifier, routing, and per-watch gates".

The outline in `docs/specs/RC-24-watch-pipeline.md` was updated together with this spec.

## Acceptance criteria

"The page" is a synthetic page with six new survivors, two women's listings, and 92 listings without bids, unless a criterion says otherwise.

**Builder**

1. Six listings give the subject `RainCheck: 6 listings with bids - Rick Owens - 2026-12-21`; one listing gives `1 listing with bids`.
2. Every listing appears once in the HTML and once in the text, in the given order, with its bids (`1 bid` or `16 bids`), `¥30,500` style price, end time in JST, time left, and link.
3. End time `None` shows `End time unavailable`, and one at or before `created_at` shows `End time passed; check the listing`.
4. A title containing `<script>`, quotes, and a line break is escaped, stays on one line, and adds no tag; a brand name with a line break gives a one-line subject.
5. Every `<img>` source is a `cid:` that matches exactly one item of `inline_images`, and no image is unused.
6. The footer shows the counts of the page above exactly as in "The email"; `invalid_count` above 0 and `page_cap_reached` each add their line.
7. With a nag, the subject and body carry it as described, for a dated and for an unreadable marker; without one, neither contains `REVIEW PAGE`.
8. `preview=True` gives a subject starting with `RainCheck PREVIEW:` and the notice in both bodies.
9. A `created_at` without a timezone raises `ValueError`.

**Database**

10. `SCHEMA_VERSION` is 7, `schema.sql`'s header says 7, and a fresh database and a migrated version 6 database have identical `watch_emailed_listings` columns, keys, and constraints.
11. Migrating a version 6 database with stored runs keeps every existing row and creates the new table empty; a version 5 database reaches 7 in one run; a failing migration leaves version 6 untouched.
12. `recording_watch_email` commits its rows when the block ends normally, and stores none when the block raises.
13. Recording the same brand and auction ID twice raises `sqlite3.IntegrityError` before the block runs; the same auction ID for another brand is accepted.
14. Invalid input (a non-digit brand, an empty ID list, a naive datetime) raises `ValueError` without opening the database.
15. Deleting a run that has an emailed listing raises `sqlite3.IntegrityError`.

**Command**

16. With `--email` on the page, `send_email` is called once, six rows are marked with this run's ID, the exit code is 0, and the last stdout line is `email brand=103538 new=6 already_emailed=0 no_photo=0 result=sent`.
17. A second `--email` run on the same page sends the "nothing new" email with no listing in it and prints `result=nothing_new`; with one added survivor, the email contains only that one.
18. An emailed listing whose bids rise from 1 to 16 is not emailed again.
19. When `send_email` returns False or raises, the exit code is 1, the run is stored and printed, nothing is marked, and stderr holds no exception text beyond the class name; the next run with a working sender emails all six.
20. When the database is locked at `BEGIN IMMEDIATE`, `send_email` is never called and the exit code is 1.
21. When the commit fails after a successful send, the exit code is 4, also when a gate error happened in the same run, and also when the log file cannot be written.
22. A gate error or an unacknowledged marker with a successful send gives exit 3, and the listing whose gate raised is not emailed or marked.
23. With dry run on, `--email` prints the email, marks nothing, prints `result=dry_run`, and exits 0.
24. Without `--email`, no photo is fetched, `send_email` is not called, nothing is marked, and stdout is the same as before this piece.
25. `--preview` and `--send-preview` work when the database file does not exist, create no file, and leave the marker unchanged; `--preview` never calls `send_email`, and `--send-preview` calls it once.
26. `--send-preview` with dry run on exits 1 before any fetch.
27. `--email --preview`, and any new flag with `--ack` or without `--yahoo-brand-id`, exits 2 before any fetch.

**Nothing new, photos, and AWS** (D73 to D76)

28. With nothing new to email, one email is sent with the subject `RainCheck: nothing new with bids - Rick Owens - <date>` and the footer; nothing is marked, and the exit code is 0. When that send fails, the exit code is 1.
29. A survivor without a photo is in the email with `Photo unavailable` and its link, is marked as emailed, and is counted in `no_photo`.
30. Photos are 100 by 100 pixels, and `src/listing_images.py` is unchanged.

**Runner and sender**

31. The watch job's command ends with `--yahoo-brand-id 103538 --email`.
32. Watch exit 4 is stamped `sent_then_failed`, notified once with no retry, and not run again that day; watch exit 1 is not stamped and runs again at the next start.
33. A 4,096-byte reserve exists while a watch job runs and is gone afterwards; when it cannot be written, the job does not start and Nick is notified; when the stamp cannot be written, the reserve takes its place.
34. The `ebay` job still has no reserve, and the deal job's behavior is unchanged.
35. `send_email` returns True when Gmail accepted the message and closing the connection then failed, and False when `sendmail` itself failed.

**Boundaries**

36. No file in `src/watch/` imports `db`, `sendemail`, `listing_images`, or `digest`, and `src/watch_run.py` does not import `digest` or `yahoo_scrape`.
37. The README describes the flags, exit code 4, the Mac upgrade steps in order, and that `watch` in `RAINCHECK_LOCAL_JOBS` sends the bids email.
    Its "When AWS returns" section has the D76 steps, and none of the files listed there still says to set `RAINCHECK_LOCAL_JOBS=watch` when AWS returns.

## Edge cases

- **Empty results:** no survivors, or none that are new, send the "nothing new" email.
- **Missing values:** end time and photo can be missing; the bid count, price, and title cannot, because `Listing` requires them.
- **Network failure:** Yahoo failures exit 1 as today; a photo failure affects only its own row; Gmail failures are in the table above.
- **Malformed input:** a record Yahoo sends broken is skipped as today, and the footer now says how many.
- **Duplicates:** the source already removes repeats within a page, and the primary key blocks repeats across days.
- **A listing that ends between a failed attempt and the retry** is not emailed, because it is no longer on the page and can no longer be bought; its snapshot is still stored.
- **Two `--email` runs at the same time:** the second waits for the lock and then fails before sending, or finds the listings marked.
- **Many listings:** Gmail cuts off the display of a message above about 102 KB and offers a link to the whole message; at a few hundred bytes to 1 KB per row, that is far above the 6 to 12 listings seen so far.

## Test plan

- **Fixtures:** `tests/rc24_pages.py` builds the pages, the saved Rick Owens page is the realistic case, and a new frozen `tests/fixtures/db/schema_v6.sql` (a copy of today's `schema.sql`) is the start for migration tests.
- **New files:** `tests/test_rc24c1_email.py` (1 to 9), `test_rc24c1_db.py` (10 to 15), `test_rc24c1_cli.py` (16 to 30), and `test_rc24c1_runner.py` (31 to 34); criterion 35 goes in `tests/test_sendemail.py`.
- Tests replace `sendemail.send_email`, `listing_images.prepare_listing_image`, and `fetch_page`; nothing reaches the network, Gmail, or the real database.

Existing tests that change:

| Test | Change |
| --- | --- |
| `test_rc24a_cli.py`, criterion 42 | `watch_run.py` may also import `sendemail` and `listing_images`. |
| `test_rc24b_schema_v6.py` | Version checks after a full migration become 7, the header and migration list include 7, and the "newer database" case uses 8. |
| `test_rc24b_upgrade.py`, `test_rc24b_recording.py` | The README heading, "expects version 7", and "from schema version 5 to 7". |
| `rc24b_db.py`, `rc22_fixtures.py`, `test_rc22_bench_builder.py` | The new table in the table list, and the stamped version 7. |
| `test_rc25_runner.py`, criteria 11 and 25 | The watch command gains `--email`, and watch exit 4 is no longer a plain failure. |
| `test_rc25_reserve.py`, criterion 69 | A watch job now has a reserve. |

The verifier runs `--preview` against live Yahoo, and `--email` with dry run on against a throwaway database.
Nick runs one `--send-preview` and checks the email on his phone before the merge.

## Shared-file conflicts

- This piece changes `src/schema.sql` and `src/db.py`, so nothing else that touches them may run in parallel, including RC-24c2.
- Branch `smtp-login-rejection` also edits `send_email` in `src/sendemail.py`, so merge it first.

## Decisions on the open questions

Nick settled all four on 2026-12-21.
He chose without stating reasons, so each entry gives the chosen option's stated strength.

1. **A day with nothing new (D73): send a short "nothing new" email with the counts.**
   The other option was no email.
   Strength: a missing email then always means that something is wrong, and the counts let him check the page.
2. **A listing whose photo will not download (D74): email it with "Photo unavailable".**
   The other option was to hold it until the photo works, as RC-19 does for the deal email.
   Strength: nothing that passed the gates is missing or late.
3. **Photo size (D75): 100 by 100 pixels.**
   The other option was 240 by 240, like the review page.
   Strength: quick to scan, and `src/listing_images.py` stays untouched.
4. **The old deal email when AWS returns (D76): keep it off.**
   The other option was to let it return until RC-24d.
   Strength: only the bids email arrives.
   This changes one part of settled decision 1 in `docs/specs/RC-24-watch-pipeline.md`: the Lambda no longer sends deal emails until the switch.

## Rollback

- **Fastest stop, with no code change:** set `RAINCHECK_LOCAL_JOBS=ebay` in the `.env` file.
  This also stops recording watch runs.
- **Full rollback:** uninstall the agent, revert the merge, restore the version 6 backup from step L1, and install the agent again.
  Version 6 code refuses a version 7 database, so a forgotten restore fails loudly.
  Watch runs and eBay prices recorded since the backup are lost from the live file, so keep a copy of the version 7 file.
- Redeploying this piece after a rollback starts with the restored database, so listings emailed in between can arrive once more, unless the kept version 7 file is put back.
