# RC-34d: Bid counts, an order menu, and seller details on the website

**Status:** Approved by Nick on 2026-12-23
**Backlog item:** RC-34 in `docs/BACKLOG.md`, which gets a line for this piece

## Summary

Each listing on the website shows its number of bids, and a menu at the top orders the page.
Each listing also shows its seller's username and number of reviews, which RainCheck learns after the daily email by opening one auction page per new seller.

## Motivation

Nick asked for three things on 2026-12-23:

- To see the bid count on the page.
- A menu that orders the page, with one order that puts high price and high bid count together first.
- The seller's username, number of reviews, and percentage score.

Today a listing shows no bids, the order is always ending soonest, and the last line is only `Seller 99.8%` (`_seller_html` in `src/watch/website.py`).
Yahoo's search lists have the bid count, but they mask every username (`ab****12`) and have no review count.
An auction's own page has both.
The trial on 2026-12-23 showed one exception: a seller without a nickname is masked there too, as `abc********`, and the website shows that.

## Decisions already made

| | Decision |
| --- | --- |
| D113, extended here | Usernames and review counts are kept in the local database too, beside the seller IDs |
| D117 | Photos and columns are 122 pixels wide |
| D118 | Sellers are looked up only at the daily check, after the email, never by a price update |

This replaces two lines of `docs/specs/RC-34-website.md`: the page now shows bids, and it has a control.

## Scope

**In scope:**

- Bid counts, the order menu, and seller details, with one database upgrade.

**Out of scope:**

- Hiding listings by brand, price, or anything else: the menu orders and never filters.
- Any change to the email, its order, the review pages, the reports, or the gates.
- Flea market sellers, whose pages were not examined; they keep the score only.
- Lookups during a price update, or a progress line for the lookup.

## Pull requests

| Piece | Content |
| --- | --- |
| **RC-34d1** | Version 9 for everything, the bid count, and the order menu |
| **RC-34d2** | The seller lookup and the seller's two lines; no database upgrade |

## Design: bids and order (RC-34d1)

### The bid count

It stands on its own line under the price: `37 bids`, `1 bid`, or `1,204 bids`.
The daily check, its retries, and price updates save it with the price, from the lists they already read.

Rows stored before the upgrade have no count until the next good read finds them.
They show `Bids unavailable`.
Opening the page usually starts an update that fills them; an `uncertain` listing may keep the words until it leaves.

### The menu

One `<select>` above everything else, with the accessible name `Order`:

| Choice | First | Listings that cannot be placed |
| --- | --- | --- |
| `Most wanted` | See below | Unknown bids: last |
| `Ending soonest` | As today | No end time: last, as today |
| `Highest price` | The highest | - |
| `Lowest price` | The lowest | - |
| `Most bids` | The most | Unknown bids: last |
| `Fewest bids` | The fewest | Unknown bids: last |

Equal listings, and those placed last, are in the order of `Ending soonest`.

- `Ending soonest` is used until Nick picks another.
- The browser remembers the choice in `localStorage`, under `raincheck-order`.
  If that is blocked or holds an unknown value, the menu still works, and a reload starts with `Ending soonest`.
- Choosing an order moves the listings in the browser at once and goes to the top of the window.
  It sends no request, so it asks Yahoo for nothing and never starts an update.
- When an update replaces the listings, the new ones are put in the chosen order before the window's place is restored.
  The rule stays the same: the listing at the top of the window stays where it is, even if its rank changed, so its neighbors may be different.
  A window that is not scrolled stays at the top.
- While the page is open, nothing moves by itself: when a listing ends and leaves, the others keep their order.

### Most wanted

For every listing on the page with a known bid count, among those listings:

- **P** is the share with a lower price, counting ties as half.
- **B** is the same share for bids.
- The score is the square root of P x B, and the highest comes first.

A listing ties with itself, so P is (number lower + half the number equal, itself included) / number of listings.
That way no share is 0, and a listing that is lowest on one side is still ranked by its other side.

- **Ranks, not raw numbers:** one listing at ¥681,000 or with 81 bids does not squash the rest together.
- **Multiplied, not averaged:** being strong on only one side is not enough.
  Of the 92 real listings of 2026-12-23, ¥681,000 with 37 bids came first, ¥90,000 with 81 bids second, and ¥57,000 with 41 bids third, while ¥110,000 with 1 bid came 39th.

An example with three listings:

| Price | Bids | P | B | Score |
| --- | --- | --- | --- | --- |
| ¥50,000 | 20 | 0.50 | 0.83 | 0.65, first |
| ¥90,000 | 5 | 0.83 | 0.50 | 0.65, second, because it ends later |
| ¥10,000 | 1 | 0.17 | 0.17 | 0.17 |

- The score is not shown.
- The code compares (2 x lower + equal) for price times the same for bids, in whole numbers.
  That gives the same order without a square root, and equal scores are exactly equal.
- `uncertain` listings count like all others, with their last known price and bids.
- One listing alone is simply first.
- The score compares only what is on the page now, so a listing's rank can change when others come or go.

### How it is built

`listings_html` keeps sending the listings by ending soonest, one per auction as now.
Each listing's `<div>` gets four whole numbers: `data-ending` and `data-wanted` (its place in those two orders), `data-price`, and `data-bids` (left out when unknown).
So the Most wanted rule is in Python, where it is easy to test, and the browser only sorts by a number.

The menu is part of `page_html`, not of `/listings`, so an update does not replace it, and the script must not remove it with the old listings.
It is not inside a `<div>`, because the script treats every `<div>` as a listing.

## Design: seller details (RC-34d2)

### What Nick sees

```text
example_user_01
(1,250) 99.8%
```

- Both lines are one link to the seller's Yahoo page, as now.
- The username stays on one line, and a longer one is cut with `…` at the column's edge, so it never widens the column or touches its neighbor.
  Holding the pointer over it shows the whole name.
- The score is still the one from the latest read of the listing.
  Without a usable score, the second line is only `(1,250)`.
- A seller who has not been looked up shows exactly what is shown today, such as `Seller 99.8%`.
  So does a flea market listing, or one whose seller ID cannot be linked, also when the seller is known from another listing.
- An open page shows new names after a reload or after its next price update.

The username is a `<span>` inside the link, never a `<div>`, for the reason above.
`website.STYLE` gets `.seller span{display:block;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}`.

### The lookup is its own step

A new command, `src/seller_lookup.py`, does the lookup, and the runner starts it after the watch job.
It is not part of `watch_run.py`, because the runner writes the day's stamp only when that process ends.
A lookup inside it that hung or was killed would turn a sent email into a failed job.

The runner starts it at the end of an attempt, after all stamps and notices, when all of these hold:

- the attempt ran `watch` or `watch-retry`
- the day's `watch` stamp exists and no retry waits
- no stop was requested, and `RAINCHECK_DRY_RUN` is off

Its result changes nothing: it has no stamp, sends no notice, is never tried again that day, and does not change the attempt's return value.
The runner stops it after 15 minutes if it hangs.

The command then asks Yahoo for nothing unless all of these hold:

- `RAINCHECK_DRY_RUN` is off
- it gets `yahoo.lock`, without waiting
- `daily_check_is_due` is false
- `website_state` exists and its `problem` is empty, so every brand worked in the latest read

| Day | Lookup |
| --- | --- |
| The check works, also with exit code 3 or 4 | After it |
| The email fails | Not then; after the later start that sends it |
| A brand fails, and a retry reads it | After that retry |
| A brand is given up | None that day, because Yahoo or the connection had trouble |
| `watch_run.py` run by hand, a preview, or a dry run | None |

### Which sellers, and how often

- One page per seller, however many listings or brands they have.
- Only sellers with an open auction listing that the latest read found (`missing = 0`), and an ID of ASCII letters and digits.
  The page opened is their listing that ends last, because it is the least likely to be gone; one without an end time is used last.
- Sellers never looked up come first, then those read at least 6.5 days ago, oldest first.
  That is about once a week; half a day less than 7 because the check does not end at the same minute each day.
- At most 40 pages a night, with 5 seconds between them, which is an estimated 4 to 5 minutes.
  The 61 sellers of 2026-12-23 would take two nights.
- No page is started more than 10 minutes after the lookup began, by the wall clock, so one that slept stops when the Mac wakes.
- Each seller is saved as soon as their page is read, so stopping early keeps the rest.

### What is read

From the page's `__NEXT_DATA__`, under `props.pageProps.initialState.item.detail.item.seller`:

| Field | Use |
| --- | --- |
| `aucUserId` | Must equal the stored seller ID |
| `displayName` | The username, after cleaning |
| `rating.ult.goodPoint` + `rating.ult.badPoint` | The number of reviews |

`rating.summary` and `ult.allPoint` are not used: they are good minus bad, not a number of reviews.
Both points must be whole numbers of at least 0.

A username is text written by a stranger, so it is cleaned before it is stored:

1. Control characters and line separators (Unicode `Cc`, `Zl`, `Zp`) become spaces.
2. Direction marks, zero-width characters, and other invisible or invalid ones (`Cf`, `Cs`, `Co`, `Cn`) are removed.
3. Runs of spaces become one, both ends are trimmed, and the rest is cut to 100 characters.

A name with nothing left counts as an unusable page.
The page HTML-escapes the name in the text and in the `title` attribute.

### When Yahoo does not answer as expected

| Answer | What happens |
| --- | --- |
| HTTP 404 or 410, a page without usable seller data, or another seller's ID | That seller is skipped and keeps what is stored; the third such page in a row ends the lookup |
| Any other status than 200, including a redirect, a timeout, or a lost connection | The lookup ends at once |

There is no second try: the lookup does not use `http_retry`, which would ask up to three times.
Each request has the usual 30-second timeout and does not follow redirects.

### Effect on price updates

- No update can start during the lookup: the daily check already forbids one for 30 minutes, and the lookup holds `yahoo.lock` as well.
- When the lookup ends, the next update is allowed 30 minutes later, or one hour later if Yahoo's answers ended it.
  This uses `db.delay_website_update` without a problem, so no failure line appears.
- A lookup that asked for nothing does not move that time.
  One that was killed does not either, and then the 30 minutes after the check still hold.
- `waiting for the daily check` goes away when the check is done, as now, and the page says nothing about the lookup.

## Design: both pieces

### Files touched

| File | Piece | Change |
| --- | --- | --- |
| `src/schema.sql` | 1 | Version 9 |
| `src/db.py` | 1, 2 | The migration and `bid_count`; then the seller queries and cleanup |
| `src/watch/website.py` | 1, 2 | Bids, Most wanted, the menu and its script; then which sellers to read and their two lines |
| `src/watch/yahoo_source.py` | 2 | Read one auction page and its seller; the `__NEXT_DATA__` step is shared with `_parse_page` |
| `src/seller_lookup.py` (new) | 2 | The command |
| `src/local_runner.py` | 2 | Start it after the check |
| `docs/aws-operations.md` | 1 | Also empty `website_sellers` in the copy it uploads |
| `README.md`, `docs/database.md`, `docs/reports.md`, `docs/BACKLOG.md`, `CLAUDE.md`, `AGENTS.md` | 1, 2 | Version 9, the upgrade, and what the page shows |
| Tests | 1, 2 | See the test plan |

### Schema changes and migration

Version 9 adds one column, empty on every existing row, and one table:

```sql
-- the last column of website_listings; NULL until a read after the upgrade
ALTER TABLE website_listings ADD COLUMN bid_count INTEGER CHECK (bid_count IS NULL OR bid_count >= 0);

-- website_sellers: names and review counts for the website (RC-34d).
-- A row is deleted with the seller's last row in website_listings. Never printed.
CREATE TABLE website_sellers (
    seller_id     TEXT PRIMARY KEY NOT NULL,
    name          TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 100),
    review_count  INTEGER NOT NULL CHECK (review_count >= 0),
    read_at       TEXT NOT NULL
);
```

A separate table fits because one seller can have several listings, and because a listing's row is replaced at every read.
A JSON file would need no table, but its rows could not be deleted in the same transaction as the listings.
The table stays empty until RC-34d2.

From RC-34d2, `_apply_website_changes` ends by deleting every seller without a row in `website_listings`, so a daily check and a price update both clean up.
A seller who comes back later is looked up again.
The comments in `src/schema.sql` and `docs/database.md` that call `website_listings` the only table with seller IDs are corrected.

**On the Mac**, once, with RC-34d1, and not between 18:30 and the end of the daily check.
These are the README's local steps, rewritten from version 7 to 8 into 8 to 9:

1. Stop the runner and the website (`uninstall` for both).
2. Pull `main`.
3. Make a read-only backup in a new folder under `~/RainCheck-backups`, and check its version (8), integrity, foreign keys, and row counts.
4. Copy the backup and run `src/db.py` on the copy.
   Require version 9, the same checks, every old row unchanged, `bid_count` empty on every row, and an empty `website_sellers`.
5. Replace the database with the copy, after checking that no `-journal` or `-wal` file is left.
6. Install the runner and the website again.

RC-34d2 needs only a pull; names appear after the next daily check.
Production goes from 5 to 9 in one run of `src/db.py` when AWS returns, and its website tables stay empty.

### Interfaces

- `website.WebsiteRow` gets `bid_count`, and `db.get_website_rows()` returns it.
- `website.most_wanted(listings) -> list` puts rows that are already in the order of ending soonest into the Most wanted order.
- `yahoo_source.fetch_seller(url, seller_id) -> SellerDetails(name, review_count)` raises `SellerPageError` for a page to skip, and lets every other error through, which ends the lookup.
- `website.sellers_to_read(rows, now) -> list[(seller_id, url)]` holds the rules for which sellers and in what order, without the cap.
- `db.get_website_seller_rows()` gives those rows, and `db.save_website_seller(seller_id, name, review_count, read_at)` adds or replaces one seller.
- From RC-34d2, `db.get_website_rows()` also returns `seller_name` and `review_count`, both `None` for an unknown seller.
- `src/seller_lookup.py` takes no arguments and prints one last line, such as `sellers read=12 skipped=1 left=0 result=ok`.
  The result is `ok`, `stopped` (the cap or 10 minutes), `yahoo_error`, `busy`, `not_ready`, or `failed` (the database or lock).
  It exits 0 for `ok`, `stopped`, `busy`, and `not_ready`, and 1 otherwise.
  Errors print the class name only.

### Safety and privacy

- The Content-Security-Policy keeps the same rules: the server already computes the hashes of the one style and the one script, and nothing inline or from another address is added.
- Seller IDs and usernames are only in the local database and its backups, and on the served page.
- They never appear in the repository, output, logs, notices, error messages, the email, or the review pages.
- The lookup prints no auction address either, because that leads to the seller.
- The browser stores only the name of the chosen order.
- Tests and this spec use made-up sellers only, and the saved sample page is never committed.

## Acceptance criteria

All are tested offline with made-up sellers, a fake clock, a fake pause, and a fake Yahoo.

**RC-34d1: the upgrade and bid counts**

1. A version 8 database reaches 9 with every existing value unchanged, `bid_count` empty, and an empty `website_sellers`; a fresh database has the same shape, and a second run changes nothing.
2. A daily check, a retry, and a price update each store the count they read, also over an older one; a listing they do not find keeps its count.
3. A listing shows `37 bids`, `1 bid`, or `1,204 bids` between its price and its countdown, and `Bids unavailable` when the count is unknown.
4. The AWS upload steps empty `website_sellers` in the copy before `VACUUM`.

**RC-34d1: the menu**

5. The page has exactly one `<select>` with the six choices in the order above, `Ending soonest` is chosen on a first visit, and there is no other form control.
6. Each choice gives the order in its table, with equal listings by ending soonest, and unknown bids last in `Most wanted`, `Most bids`, and `Fewest bids`.
7. Choosing an order sends no request.
8. After a reload the last choice is used; with `localStorage` blocked, or holding `"nonsense"`, the page works, starts with `Ending soonest`, and logs no error.
9. After an update, the chosen order and the menu are still there, new listings are in their place, and the listing at the top of a scrolled window has not moved.
10. Countdowns, `May have ended`, removal after 15 minutes, `Photo unavailable`, and `No open listings.` work in every order.

**RC-34d1: Most wanted**

11. The three listings of the example above come in the order shown.
12. The listing with both the highest price and the most bids is first, and equal scores are ordered by ending soonest.
13. Raising only the top price from ¥100,000 to ¥1,000,000 changes no place.
14. One listing alone, all listings equal, and no listing with a known count each give an order without an error.
15. A listing with an unknown count does not change the places of the others among themselves.
16. An `uncertain` listing is placed by its stored price and bids, and a listing found by two brands counts once.
17. The score appears nowhere in the visible text.

**RC-34d2: storing sellers**

18. When a check or a price update deletes a seller's last listing, the seller's row goes in the same transaction; with one listing left, it stays.

**RC-34d2: the lookup**

19. A seller with three listings under two brands costs one request, to the listing that ends last.
20. No request is made for a flea market listing, an ended or missing one, one without a seller ID, or an ID with other characters.
21. With 61 new sellers, one night makes 40 requests with a 5-second pause between them, and the next night the other 21.
22. A seller read 6 days ago is not read again, one read 7 days ago is, and new sellers come before them.
23. `goodPoint` 1240 and `badPoint` 10 store 1250, whatever `summary` and `allPoint` say.
24. A 404, a page without seller data, a negative or missing point, an empty name, and another seller's ID each skip that seller, keep an older row, and let the next one be read; three in a row end the lookup.
25. HTTP 500, 429, 403, and 302, a timeout, and a failed connection each end the lookup after exactly one request to that page, and earlier sellers stay saved.
26. No request starts more than 10 minutes after the lookup began, also when the clock jumps during a pause.
27. A name with a line break, a right-to-left override, and a zero-width space is stored without them, and one of 500 characters is stored as 100.

**RC-34d2: the daily run**

28. The email, its marks, and the watch job's exit code, stamp, retry files, and notices are the same whether the lookup works, fails, raises, hangs until its timeout, or cannot start.
29. The lookup starts only after the `watch` stamp exists, and also after exit codes 3 and 4.
30. It does not start after a failed email, while a brand waits for a retry, after a stop, or in a dry run; it starts after the retry that reads the last brand.
31. It asks Yahoo for nothing after a day on which a brand was given up, before the first daily check, while something else holds `yahoo.lock`, or when the daily check is due.
32. A price update and `watch_run.py` run by hand never request an auction's page.
33. No price update starts during the lookup, within 30 minutes after it, or within an hour after Yahoo's answers ended it; the line at the top stays empty.

**RC-34d2: the seller's lines**

34. A known seller shows the username, then `(1,250) 99.8%`, in one link to the seller's page; without a score it shows `(1,250)`, and a seller with 0 reviews shows `(0)`.
35. An unknown seller, a flea market listing, and an ID that cannot be linked show exactly today's text.
36. A name of 100 wide characters stays on one line within 122 pixels, ends with `…`, and moves no other listing.
37. A name with `"><script>` appears only escaped, in the text and in `title`.

**Both pieces**

38. Apart from the style's and script's hashes, the Content-Security-Policy is unchanged, and the browser reports no violation.
39. After runs that include failures, a made-up seller ID and username appear only in `website_listings`, `website_sellers`, and the served page and listings: not in any output, log, notice, email, review page, or other table.

## Edge cases

- **Empty results:** without listings, the menu stays above `No open listings.`; with no seller to read, no request is made and the next update's time stays.
- **Missing values:** unknown bids and end times are covered above; a listing without an end time is used for a lookup only when the seller has no other.
- **Network failure:** the lookup ends, and the sellers left wait for the next day.
- **Malformed input:** if Yahoo changes the auction page, each night costs three requests, the log says `yahoo_error`, and new sellers show only the score.
- **Duplicates:** two sellers may have the same name; the ID tells them apart.
- **Two open tabs:** each keeps its own order until it is reloaded.
- **An auction that ended or was removed since the check:** a 404 is skipped, and a page that still shows the seller is used.
- **A changed username:** it is seen within about a week.
- **The database is locked:** the lookup ends with `failed`, and nothing else changes.
- **A lookup that runs past the hour:** launchd may skip that hour's start.
  Nothing from the watch job waits then, so at most a failed eBay job is tried an hour later.

## Test plan

- Fixtures: the made-up lists of `tests/rc34_helpers.py`, and a made-up auction page with only the fields above.
- Unit tests cover Most wanted, the bid line, the page reading, the name cleaning, the choice of sellers, and the two lines.
- The menu is tested in Node with `tests/rc34b_dom.js`, which needs a `<select>`, its `change` event, and a `localStorage` that can be blocked.
- Runner tests use the real runner with a fake executor for criteria 28 to 30, and one real child process that hangs.
- One end-to-end test runs the real runner on two days with a brand that fails and is retried, then loads the page.
- The verifier works on a copy of the database with made-up sellers, and checks criteria 9, 36, and 38 in a real browser at full width and at 375 pixels.

Existing tests that change on purpose:

- `test_rc34_c10_a_complete_listing_shows_photo_price_clock_countdown_and_seller_and_no_other_text` compares all the text on the page, so it now expects the menu's words and the bids.
- `test_rc34_c10_the_page_fits_a_phone_and_has_no_heading_button_or_update_line` forbids `button`, `form`, and `input`; it keeps that and allows exactly one `select`.
- Tests that expect version 8, the exact website tables, the runner's exact jobs, or seller IDs in one table only.

## Shared-file conflicts

Yes: `src/schema.sql` and `src/db.py`, so the two pieces run one after the other, and alone.
RC-24c2c and RC-33 come before or after them, not beside them.

## Assumptions

Defaults chosen here; approving the spec accepts them:

- `Ending soonest` stays the default, and the bids have their own line under the price.
- `Most wanted` compares only listings that are on the page now.
- 40 seller pages a night, 5 seconds apart, at most 10 minutes, and a refresh about once a week.
- A seller is forgotten when their last listing leaves the page.
- "Number of reviews" is good plus bad.
  This comes from one saved page, where it also matches the score; Yahoo's own page may show good minus bad, which is a little lower.
- No lookup on a day that ends with a failed brand.
- A failed lookup is only in `runner.log`, without a notice email.

## Open questions

None.

## Rollback

**RC-34d2** can be reverted alone, without touching the database.
The names already stored then stay until the table is emptied with `DELETE FROM website_sellers WHERE 1;`, because the cleanup is reverted too.

**RC-34d1** needs the database back at version 8, after RC-34d2 is reverted:

1. Stop the runner and the website, and make a backup.
2. On a copy of it, run the statements below, and check the version, integrity, and row counts.
3. Revert the merge, pull, replace the database with the copy, and install both again.

```sql
BEGIN IMMEDIATE;
DROP TABLE website_sellers;
ALTER TABLE website_listings DROP COLUMN bid_count;
PRAGMA user_version = 8;
COMMIT;
```

This works because version 9 only adds that table and that column.
Unlike restoring the old backup, it keeps the runs and emailed marks stored since, so no listing is emailed twice.
