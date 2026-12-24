# RC-35: Sold listings with their final price

**Status:** Draft, waits for Nick's approval and the answers under "Open questions"
**Backlog item:** RC-35, which `docs/BACKLOG.md` gets with the first pull request

## Summary

Every listing of the website that ends with a sale moves to a "Sold listings" page, with its final price and the date it sold.
The nightly lookup learns this by opening the page of each ended auction once, and the sold rows are kept forever.

## Motivation

On 2026-12-24 a Visvim knit was marked `uncertain` although it had been sold by "buy it now".
RainCheck reads only Yahoo's search lists, and a sold listing simply disappears from them.
Listings that end normally are lost too: `plan_changes` in `src/watch/website.py` deletes each row 15 minutes after its end, and its final price was never read.

## Decisions already made

| | Decision |
| --- | --- |
| D123 | Sold listings have a "sold" box and are seen only through a "Sold listings" filter; the normal page shows only what is open |
| D123 | Every sold listing goes in, also one that ends at its normal time, and it is kept forever |
| D123 | A listing that ends without a bid is not sold |
| D118 | Auction pages are opened only after the daily check, never by a price update (see Open question 2) |

Nick accepted these costs: one extra page per ended listing, a list of over 1,000 within a couple of months, and old photos that Yahoo may take down.

## Scope

**In scope:** reading how a listing ended, storing sales, and the sold page with a brand filter.

**Out of scope:**

- Any change to the daily email, the gates, the review pages, or the reports.
- Listings that the website never showed, such as those the gates removed.
- Search, other orders, averages, or charts of sold listings; the stored rows allow them later.
- Saving the photos themselves.
- Listings that ended before RC-35a runs.
  Their rows are already deleted, and each day without RC-35a loses about 15 to 36 more.

## Pull requests

| Piece | Content | Database upgrade |
| --- | --- | --- |
| **RC-35a** | Keep ended listings until their page is read, and store the sales; nothing new is visible, except that a settled `uncertain` listing leaves | Version 10 to 11 |
| **RC-35b** | The sold page, its brand filter, and the link to it | None |

RC-35a comes first and is useful alone, because the history starts on the day it is installed.
RC-34e2 must be merged before it.

## What is known, and what is assumed

| Point | Status |
| --- | --- |
| Fields of a closed page: `status`, `price`, `taxinPrice`, `bids`, `endTime`, `bidorbuy` | Seen on **one** page, a "buy it now" sale |
| The lists' `price` includes tax | Known: `docs/specs/RC-07-yahoo-parsing.md` found it 1.1 times the price before tax wherever the seller charges tax |
| How a closed page without bids, or a cancelled auction, looks in this data | **Not known** |
| Whether a closed page names a winner | Not known; `docs/specs/RC-18-auction-completion-feasibility.md` found no visible label |
| How long a closed page stays | Yahoo's guide, as recorded in RC-18: up to five years with a buyer, 120 days without one, and possibly shorter |
| An auction ID is never reused after a sale | Yahoo's guide, as recorded in RC-18: only a relisting without bidders keeps its ID |

The lookup needs the page within about a day of the end, so the documented times leave a wide margin.
They were not tested by RainCheck, so the design also survives a page that is gone.

**Checked on 2026-12-24** by the main session, on the saved page of the sold knit:

1. `endTime` is text with a time zone, such as `2026-12-24T14:07:28+09:00`.
2. `price` equals `bidorbuy` (91500) for the "buy it now" sale.
3. No field names a sale or a cancellation outright.
   `highestBidders` lists one bidder there, but whether a cancelled auction empties it is not known.

## Design: how a listing ends (RC-35a)

### An ended listing waits for its page

A row past its end time plus 15 minutes is no longer deleted at once.
It stays in `website_listings`, invisible as today, until one of these happens:

- Its page was read, and it is settled.
- Its page could not be used on 3 nights.
- 30 days have passed since its end, for example because the Mac was off.

Three rules stay as they are.
A row is deleted when a read finds it and it no longer passes, or when its brand leaves the config, and a flea market row is deleted 15 minutes after its end.
If an ended listing is found open again, for example after a late bid extended it, its row is replaced and it is open again.

### What a page can say

| The page | What happens |
| --- | --- |
| `closed` with at least 1 bid | **Sold:** stored, and its rows leave `website_listings` in the same transaction (for early ends see Open question 1) |
| `closed` with 0 bids | Its rows are deleted and nothing is stored |
| `open` | Nothing changes: an `uncertain` listing stays `uncertain`, and an ended one is read again the next night |
| Gone (404 or 410), about another auction, another `status`, or a needed value that is missing or malformed | Nothing changes, except that one failed try is counted |

This rule is safe for the pages we have not seen: only the exact word `closed` with a proper bid count, price, and end time can create a sold row.
A closed page that looks different is counted as a failed try and given up after 3, so it is never shown as sold.
The one gap is a cancelled auction that still shows its bids, which is Open question 1.

Every stored listing had at least 1 bid, because the gates require one.
So nearly every ended listing should be sold, and 0 bids at the end means that the bids were withdrawn.

### The final price

It is `taxinPrice` when the page has one, and otherwise `price`.
On the page that was seen, that is ¥100,650 and not ¥91,500.
This matches the price that the website showed before, because the lists' price includes tax.
A `taxinPrice` that is present but is not a whole number of at least 1, or is lower than `price`, makes the page unusable.
Falling back to `price` would store a sale about 10% too low.

### When, in which order, and how many

The pages are read by the nightly lookup only, after the daily email, as D118 says.
Auctions often end in the Japanese evening, which is the morning on this Mac, so most sales appear the same evening.

One night's pages, in this order:

| | Pages | Order | Why here |
| --- | --- | --- | --- |
| 1 | `uncertain` listings | Ending soonest first | They are on the page now and may be wrong |
| 2 | Open listings without a size (RC-34e) | As today | Their size is of no use after they end |
| 3 | Ended listings | The one that ended first | A closed page should stay for months, so it can wait a day |
| 4 | Due sellers whom steps 1 to 3 do not cover (RC-34d) | As today | A name can come a day later |
| 5 | Pages of steps 1 and 3 that failed on an earlier night | The one that ended first | Dead pages at the front could end every night's lookup, which stops after 3 unusable pages in a row |

The cap goes from 40 to 60 pages:

| Pages per night | Quiet | Typical | Busy |
| --- | --- | --- | --- |
| `uncertain` | 1 | 1 | 1 |
| Sizes (estimate of RC-34e) | 7 | 7 | 7 |
| Ended listings | 15 | 25 | 36 |
| New sellers and weekly refresh (estimates of RC-34d and RC-34e) | 17 | 17 | 17 |
| **Total** | **40** | **50** | **61** |

With 40, a typical night would leave 10 pages over, and seller names would fall further behind each day.
With 60, only the busiest nights leave a page for the next one.

The pause stays 5 seconds, which is about 5 minutes for 60 pages, plus about 1 to 2 minutes of loading if a page takes 1 to 2 seconds.
The limits of 10 minutes and 3 unusable pages in a row, the single request per page, and the stop at the first unexpected answer stay.
No lookup runs on a day with a failed brand, as today, and ended listings then wait.

One page answers everything: a page opened for a sale also gives the size and the seller, as in RC-34e.
A page opened for a size or a seller that turns out to be `closed` settles its listing as well.

### What is stored

A sold row needs nothing from the other tables, which are cleaned up:

- the auction ID, brand ID, and brand name
- the full title and the photo's address
- the final price, the number of bids, and the time it sold
- the planned end time, so that early sales can be told apart later
- the size from the auction page, if one was found
- when the page was read

**No seller is stored:** no ID, name, score, or number of reviews.
A price history per brand does not need them, and the photo opens Yahoo's page, which shows the seller while it exists.
The cost is that sales can never be grouped by seller later.
The photo's address can hold a code that may identify a seller, as in the snapshots that `watch_run_listings` already keeps.
So this table also stays on the Mac.

## Design: the sold page (RC-35b)

### Its own address

`http://127.0.0.1:8734/sold` is a separate page, reached by a `Sold listings` link beside the order menu.
Its first line has an `Open listings` link back.

A separate page fits better than hiding sold listings in the normal one.
The normal page keeps its script, orders, and speed, and never loads a sold listing.
Measured on 2026-12-24 with made-up rows and today's code:

| Listings on one page | Time to build | Size |
| --- | --- | --- |
| 100 | 0.04 seconds | 126 KiB |
| 1,000 | 0.4 seconds | 1.2 MiB |
| 5,000 | 2.6 seconds | 6.2 MiB |

So the sold page shows 100 at a time, and stays as fast with 5,000 stored as with 100.
At 15 to 36 sales a day, there are 1,000 after 1 to 2 months and 5,000 after 5 to 11 months.
A stored row takes about 500 bytes, so a year needs roughly 3 to 7 MB.

### What Nick sees

```text
Open listings
All (1,204)  Chrome Hearts (212)  Kapital (187)  ...
1-100 of 1,204   Older
```

- The latest sale comes first, and equal times are ordered by auction ID.
- **The brand filter is included now**, because the list needs it after about a month.
  Its choices are plain links, so they need no script, the security policy stays as strict, and each can be bookmarked.
  Only brands with a sale are listed, by name, and the chosen one is plain bold text.
- `Newer` and `Older` appear only when there is such a page.
- There is no order menu, countdown, or update line, and opening the page asks Yahoo for no auction data.
  The browser loads the photos from Yahoo, as on the normal page.

Each listing, top to bottom: photo with its box, short title, size, final price, bids, and `Sold 2026-12-24`.

- The box reads `sold`, in the shape and font of `new` and `uncertain`, white on the dark gray of the text (`.sold{background:#2f2c2b;color:#fff;border:0}`).
- The date is in the Mac's time zone, in the normal text, not in the red of the countdown.
  It has no clock icon, because the icon and the date together would be wider than 122 pixels.
  Holding the pointer over it shows the time as well.
- The photo opens the auction on Yahoo, which may be gone one day.
- The short title and size follow today's rules when the page is drawn, so a corrected word fixes old sales too.
  A brand that has left the config shows its stored name as the title and only a size from the auction page, and stays in the filter.

### Photos that are gone

They show `Photo unavailable`, as on the normal page, and the rest of the listing stays.
That needs the small part of the script that handles a failed photo.
It becomes a constant of its own, which both pages use, and the security policy names one more script hash.

### Addresses

`/sold` takes `brand` (a brand ID) and `page` (from 1), such as `/sold?brand=105731&page=2`.
A malformed or repeated value, an unknown name, or a brand without a sale and outside the config gives 404.
A page after the last one shows `No sold listings.` with its links.

## The daily email

It does not change.
Nothing it uses reads the website tables, and the lookup starts only after the email, its stamp, and its notices, as in RC-34d.

## Files touched

| File | Piece | Change |
| --- | --- | --- |
| `src/schema.sql` | a | Version 11 |
| `src/db.py` | a, b | The migration, storing and settling; then reading one page of sales |
| `src/watch/website.py` | a, b | Keep ended rows, choose the pages, judge the outcome; then the sold page and the link |
| `src/watch/yahoo_source.py` | a | Read the sale facts from the auction page |
| `src/seller_lookup.py` | a | Settle listings, count failed tries, and the cap of 60 |
| `src/website_server.py` | b | `/sold`, and the second script hash |
| `docs/aws-operations.md` | a | Also empty `website_sold` in the copy it uploads |
| `README.md`, `docs/database.md`, `docs/reports.md`, `docs/BACKLOG.md`, `CLAUDE.md`, `AGENTS.md` | a, b | Version 11, the upgrade, the new cap, and the page |
| Tests | a, b | See the test plan |

`src/local_runner.py` and `src/watch_run.py` do not change.

## Schema changes and migration (RC-35a)

Version 11 adds one table and one column, and changes no existing value:

```sql
-- the last column of website_listings: nights on which the auction's page could not be used.
-- a read that finds the listing replaces the row, so it starts at 0 again
ALTER TABLE website_listings ADD COLUMN page_tries INTEGER NOT NULL DEFAULT 0 CHECK (page_tries >= 0);

-- website_sold: every listing of the website that was sold (RC-35). Kept forever, and holds no seller.
CREATE TABLE website_sold (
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
```

- `sold_at` is stored in UTC with whole seconds, so that ordering the text orders the times.
- No index is needed: with 20,000 made-up rows, one page takes about 6 ms and the counts about 3 ms.
- No foreign key and no cleanup refers to this table.
- The unused `listings.ended_at` and `final_price_yen` belong to the old deal job and stay empty.

**On the Mac**, once, with RC-35a, and not between 18:30 (19:30 in summer) and the end of the daily check and its lookup.
These are the README's local steps, rewritten for version 11:

1. Stop the runner and the website (`uninstall` for both).
2. Pull `main`.
3. Make a read-only backup in a new folder under `~/RainCheck-backups`, and check its version (10, or 9 if the upgrade for RC-34e2 was not done yet), integrity, foreign keys, and row counts.
4. Copy the backup and run `src/db.py` on the copy.
   Require version 11, the same checks, every old value unchanged, `page_tries` 0 on every row, and an empty `website_sold`.
5. Replace the database with the copy, after checking that no `-journal` or `-wal` file is left.
6. Install the runner and the website again.

RC-35b needs only a pull.
Production goes from 5 to 11 in one run when AWS returns, and its website tables stay empty.

From then on the database holds a history that cannot be read again later, so the README says to keep its backups.

## Interfaces

- `yahoo_source.AuctionPage` gets `sale`: `None` when the facts cannot be used, and otherwise a `SaleFacts` with `is_open`, `price_yen`, `bid_count`, `end_time`, and `at_buy_now_price`.
  An open page needs only its `status`.
- `website.sale_outcome(sale, planned_end) -> "open" | "sold" | "not_sold"` is the one place for the rule.
- `website.plan_changes` also gets each stored row's address and `page_tries`, and keeps ended rows as described.
- `website.pages_to_read` keeps its form and returns the five steps in order, without the cap.
- `website.sales_to_check(listing_rows, now, brands) -> set[str]` names the auctions of steps 1, 3, and 5, for which a page without usable sale facts counts as unusable.
- `db.save_website_sold(...)` stores a sale, or replaces an earlier one of the same auction, and deletes the auction's rows with its size and seller cleanup, in one transaction.
- `db.delete_website_listing(auction_id)` does the same without a sale, and `db.add_page_try(auction_id)` counts a failed try.
- `db.get_sold_page(brand_id, offset, limit)` returns the rows and the number of sales per brand from one read, and closes the database before it returns.
- `website.sold_page_html(...)` draws the page with the address checks passed in, as `listings_html` gets them.
- The lookup's last line gets one number: `sellers read=48 skipped=1 left=0 sizes=9 sold=24 result=ok`.

If the watch config cannot be read, only sellers are looked up, as today, and nothing is settled.

## Safety and privacy

- Titles, brand names, and addresses are HTML-escaped, and addresses pass the same checks as on the normal page.
- The Content-Security-Policy keeps its rules; only script and style hashes change.
- `/sold` needs the same `Host`, allows only `GET`, and changes nothing.
- No output, log, or error holds a title, price, auction ID, address, or seller.
- Tests and documents use made-up auctions and sellers, and the saved real pages are never committed.

## Acceptance criteria

All are tested offline with made-up pages, a fake clock, and a fake Yahoo.

**RC-35a: the upgrade**

1. A database at version 9 or 10 reaches 11 with every existing value unchanged, `page_tries` 0 on every row, and an empty `website_sold`; a fresh database has the same shape, and a second run changes nothing.
2. The AWS upload steps empty `website_sold` in the copy before `VACUUM`.

**RC-35a: reading the page**

3. `price` 91500 with `taxinPrice` 100650 gives ¥100,650; with `taxinPrice` missing or null it gives ¥91,500.
4. A `taxinPrice` of `"100650"`, 0, `true`, or 90000 with `price` 91500 makes the page unusable.
5. A `status` that is missing, `"cancelled"`, `"Closed"`, or not text makes the page unusable, and so does a closed page whose `bids` is missing, negative, or not a whole number.
6. A closed page with bids but without a proper price, or an end time without a time zone, is unusable; with 0 bids it needs neither.

**RC-35a: how a listing ends**

7. An ended listing whose page is closed with 2 bids is stored with that page's price, bids, and end time, and with the title, photo, brand, and planned end of the row that the page showed.
8. An `uncertain` listing sold before its planned end is stored the same way and is no longer on the normal page.
9. A listing with bids that closed early at a price other than its "buy it now" price follows the answer to Open question 1.
   An end is early when the page's end is more than 1 minute before the stored one, or when no end was stored.
10. A closed page with 0 bids deletes the listing's rows and stores no sale.
11. An open page changes no listing: an `uncertain` one keeps its box, an ended one stays invisible, and both are read again the next night without a counted try.
12. A 404, another auction's page, and an unusable page each leave the listing as it is and count one try.
    After the third, the page is not opened again; an ended row is deleted at the next save, and an `uncertain` one keeps its box until its end.
13. An ended row is kept on its 30th day and deleted by the first save after it, also if its page was never opened.
14. An ended row never appears on the normal page, in its orders, among the sellers to look up, or among the sizes to look up.
15. An ended listing that a later read finds with a new end time is open again, with 0 tries.
16. A flea market row is deleted 15 minutes after its end, and rows of a removed brand and rows that no longer pass are deleted as before.
17. A listing found by two brands costs one page and gives one sale, and all its rows leave.
18. The sale and the deletion of the rows, the size, and a seller without other listings happen in one transaction; if it fails, nothing changes.
19. Daily checks and price updates never change or delete a row of `website_sold`.

**RC-35a: the lookup**

20. The pages are read in the order of the five steps.
21. With 61 pages to read, one night makes 60 requests with 5 seconds between them, and the next night the last one.
22. With three pages that failed on an earlier night, all pages of steps 1 to 4 are still read first.
23. One page opened for a sale also saves its size and its seller, if that seller has another listing, and that seller costs no second request.
24. A page opened for a size or a seller that is closed with bids stores the sale; if its sale facts are unusable, its size and seller are saved as before.
25. Every criterion of RC-34d and RC-34e about when the lookup starts, what ends it, its 10 minutes, and price updates still holds.
26. The last line counts the sales in `sold`.
27. A price update and `watch_run.py` run by hand never open an auction's page.
28. The daily email, its marks, and the watch job's exit code, stamp, and notices are the same with and without ended listings in the database, and whatever the lookup does.

**RC-35b: the sold page**

29. The normal page shows no sold listing, and gains one link, `Sold listings`, in the line of the order menu; it works in every order and stays after a price update.
30. A sold listing shows, in order, the photo with the box `sold`, the short title, the size line of RC-34e, `¥100,650`, `2 bids`, and `Sold 2026-12-24`, and no countdown or seller.
31. The date is the Mac's: a sale at 03:00 UTC on December 24 shows `Sold 2026-12-23` in New York.
32. The latest sale comes first, with equal times by auction ID, over all pages, and no sale is missing or shown twice.
33. With 250 sales there are pages of 100, 100, and 50, with `Older`, both links, and `Newer`; `Older` keeps the chosen brand.
34. The filter lists each brand that has a sale with its number, and `All` with the total; a brand page shows only that brand.
35. With 5,000 stored sales, the first, last, and a brand's page each hold at most 100 listings and are answered within 1 second in the test.
36. A sale of a brand that left the config still shows, with the stored brand name, and its brand is still in the filter.
37. `page=0`, `page=x`, `page=1&page=2`, `brand=abc`, and an unknown name give 404; a page after the last one, or no sales at all, shows `No sold listings.`
38. A photo that does not load, a missing one, and an unsafe address show `Photo unavailable`, with the box and the rest of the listing.
39. Opening `/sold` starts no price update, writes nothing, and answers 403 to another `Host` and 503 when the database cannot be read.
40. A title with `"><script>` appears only escaped, and the browser reports no violation of the security policy on either page.
41. In a browser at full width and at 375 pixels, the box, title, and date stay within 122 pixels, and nothing touches a neighbor.

**Both pieces**

42. After runs that include failures, a made-up seller ID and username appear nowhere in `website_sold` or on `/sold`, and a made-up title, auction ID, and price appear in no output or log.

## Edge cases

- **Empty results:** without a page to read, no request is made, as today.
- **`None` or missing values:** a listing without a stored end time is deleted when a read does not find it, as today, so it is stored as sold only if a page opened for another reason says so.
- **Network failure:** the lookup ends as today, earlier sales stay, and no try is counted for the page that failed.
- **Yahoo changes its page:** each night costs three requests and counts one try for each of three listings.
  Different listings come first each night, so a change that is fixed within a few weeks loses few or no sales.
- **Duplicates:** a second reading of the same auction replaces the sale, so there is never more than one.
- **A sold listing that is still in Yahoo's lists for a moment:** it can return to the normal page until the next good read, and its sale stays stored.
- **Relisted without a buyer:** the same auction ID is open again and follows the normal rules.
- **Relisted after a sale:** it has a new ID and is a listing of its own, so one item can have two sales.
- **A buyer who never pays:** the page cannot tell us, so it counts as sold.
- **The lookup did not run, or the Mac slept:** ended listings wait up to 30 days.
- **An open tab:** a settled listing leaves it at the next price update or reload.

## Test plan

- Fixtures: the made-up auction page of `tests/rc34d2_helpers.py`, extended with the sale fields.
  Its default is an open page, so that the older lookup tests keep their meaning.
- Unit tests cover the sale facts, the outcome, the choice of pages, `plan_changes`, the storage, and the sold page.
- Lookup tests use the fake Yahoo and clock of RC-34d2 over several nights for criteria 11 to 15 and 20 to 24.
- One end-to-end test runs the real runner for two days: a listing is bought early, one ends normally, and one ends without bids, and then both pages are loaded.
- The photo script and the order menu are tested in Node with `tests/rc34b_dom.js`.
- The verifier works on a copy of the database with made-up sales, checks criteria 29, 38, 40, and 41 in a real browser, and shows Nick a picture of the sold page before the merge.
- After the first real night, the main session compares three stored sales with Yahoo's pages, and looks for the first closed page without bids.

Tests that change on purpose: those that expect version 10 or the exact website tables, deletion 15 minutes after the end, a cap of 40, the lookup's last line, one script hash, or no link beside the menu.

## Shared-file conflicts

Yes: `src/schema.sql` and `src/db.py` in RC-35a, and `src/db.py` in RC-35b.
The two pieces run one after the other, and not beside RC-24c2c, RC-33, or RC-34e2.

## Assumptions

Approving the spec accepts these:

- The lookup may open 60 pages a night instead of 40.
- A page is given up after 3 failed nights, or 30 days after the end.
- No seller is kept with a sale.
- The sold page is a page of its own, 100 at a time, latest first, with a brand filter now and a search later.
- The price includes tax but not shipping, as on the normal page.
- Going back from the sold page loads the normal page again, so it may start a price update, like a reload.
- Early sales are kept apart only in the database (`planned_end_at`), not on the page.

## Open questions

### 1. Does every early end with bids count as sold?

An auction can end early because someone bought it, because the seller accepted the highest bid, or because the seller cancelled it.
From general knowledge of Yahoo, a seller can cancel even when there are bids; this was not checked, and we have not seen such a page.
If it still shows its bids, it looks like a sale.

**A. Every closed page with a bid is a sale.**

- Strength: no real sale is lost, and the rule is one sentence.
- Cost: a cancelled auction could enter the price history with a price that nobody paid.
- Example: a Kapital coat at ¥12,000 with 3 bids is cancelled two days early and shows as sold for ¥12,000.
  `planned_end_at` would let us find such rows later.

**B. An early end counts only at the "buy it now" price.**

- Strength: every early sale in the history is one that the page confirms.
- Cost: a seller who accepts the highest bid early made a real sale, and it is not stored; the listing just leaves.
- Example: the Visvim knit counts, if its page confirms the "buy it now" price, but a Number Nine shirt that its seller ended early at its highest bid of ¥30,000 would be missing for good.

A fits if a complete history matters most, and B if every price in it must be real.
Early ends seem rare, so the difference is probably a few listings a month, but that is a guess.

### 2. How soon should an "uncertain" listing be settled?

**A. Only by the nightly lookup, as D118 says.**

- Strength: opening the website never asks for auction pages, and no more code is needed.
- Cost: a sold listing can stay on the page as `uncertain` for up to a day, or longer after a day with a failed brand.
- Example: the knit is bought at 20:00, after the lookup, and stays `uncertain` until about 19:00 the next day.

**B. Also at the end of a price update.**

- Strength: opening the website settles it within minutes, when an update is allowed.
- Cost: it changes D118, adds up to 3 pages and about 20 seconds to an update, and needs a small third pull request (RC-35c) with its own failure rules.
- Example: Nick opens the page at 21:00, the update no longer finds the knit, opens its page, and moves it to the sold listings.

A fits if `uncertain` stays as rare as now, with one in about 100 listings, and B if an outdated listing on the page is what bothers Nick most.
The answer does not change RC-35a or RC-35b, so B can also be added later.

## Rollback

**RC-35b** can be reverted alone, without touching the database.

**RC-35a** needs the database back at version 10, after RC-35b is reverted:

1. Stop the runner and the website, and make a backup.
   Keep it for good, because it is then the only place with the sold listings.
2. On a copy of it, run the statements below, and check the version, integrity, and row counts.
3. Revert the merge, pull, replace the database with the copy, and install both again.

```sql
BEGIN IMMEDIATE;
DROP TABLE website_sold;
ALTER TABLE website_listings DROP COLUMN page_tries;
PRAGMA user_version = 10;
COMMIT;
```

The older code then deletes the ended rows at its next save.
This keeps the runs and emailed marks stored since, so no listing is emailed twice.
