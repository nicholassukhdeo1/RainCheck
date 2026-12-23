# RC-34: A bare website of everything still open

**Status:** Draft, waits for Nick's answers to the four open questions
**Backlog item:** RC-34, not yet in `docs/BACKLOG.md`; add it when this spec is approved

## Summary

One blank page on Nick's Mac shows every listing that passed the checks and is still open for bidding.
Each listing is its photo, its price, a ticking red countdown, and the seller's rating, with a small "new" label if the latest daily check added it.

## Motivation

The daily email shows each listing once, with the price and time left of that moment.
Nothing shows what is still open now.

Nick decided on 2026-12-23:

- The site is very bare, and only Nick opens it, so it runs on the Mac without accounts or hosting (D109).
- It shows everything still open: a listing stays until its auction ends (D110).
- A listing keeps its "new" label until the next daily check (D111).
- RC-33 will later add listings whose price reaches the rules in the last 10 minutes (D107, D108).

**The daily email does not change.**
Whether it stays once the website works is not decided, and this spec does not decide it.

## Scope

**In scope:** reading the seller's rating, keeping the open listings on the Mac, and the page.

**Out of scope:**

- Any change to the email, the gates, or the brands.
- RC-33: watching listings that fail the price rules, and checks every 5 minutes.
- Opening the page from a phone or another computer; the page only has to fit a narrow window.
- Hosting, accounts, search, filters, and buttons.
- Showing the title, brand, bids, or item type; the title is only the photo's alternative text.
- Reloading by itself: the countdown ticks, but new listings, prices, and labels change when Nick reloads.

## The page

### Each listing, top to bottom

1. The photo, which opens the listing on Yahoo in a new tab, with the "new" label in its top right corner when it applies.
2. The current price, such as `¥34,990`.
3. A small gray clock icon, then the time left in red, ticking every second: `4d 02:11:05`, or `02:11:05` on the last day.
4. `Seller 99.8%`, which opens the seller's Yahoo page in a new tab.

There is no heading, menu, border, or other text.

Three details were additions to Nick's description.
Nick saw them in the mockup and did not object:

- The photo opens the listing.
- Listings ending soonest come first; ties go by auction ID.
- The page fits a phone's width.

### Look, from the mockup

```css
body{font:16px/1.5 "Hiragino Kaku Gothic ProN","Hiragino Sans",Meiryo,sans-serif;color:#2f2c2b;display:flex;flex-wrap:wrap;gap:32px}
div{width:240px}
.photo{margin-bottom:8px;display:flex;width:240px;height:240px;align-items:center;justify-content:center}
.frame{position:relative;display:block;font-size:0}
img{max-width:240px;max-height:240px}
.new{position:absolute;top:0;right:0;padding:2.5px 4px;background:#fff;color:#ccc;border-left:1px solid #e0e0e0;border-bottom:1px solid #e0e0e0;font:13px/1.2 "Courier New",Courier,monospace}
p{margin:4px 0}
a{color:#0f55e8;text-decoration:none}
a:hover{text-decoration:underline}
.price{font-size:24px;font-weight:bold;line-height:1.3}
.time{display:flex;align-items:center;gap:4px}
.time svg{color:#6c6a69}
.left{color:#e9173d;font-variant-numeric:tabular-nums}
```

The photo is `<a class="photo"><span class="frame"><img><span class="new">new</span></span></a>`, so the label sits on the corner of the photo itself, not of the square around it.
The label copies the one on Supreme's shop page: lowercase, with a thin line on its left and bottom only.
Its white background is Nick's request, and its 13px size was matched to Nick's screenshot.

The clock is this 20 by 20 pixel drawing:

```html
<svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M11.99 2C6.47 2 2 6.48 2 12s4.47 10 9.99 10C17.52 22 22 17.52 22 12S17.52 2 11.99 2zM12 20c-4.42 0-8-3.58-8-8s3.58-8 8-8 8 3.58 8 8-3.58 8-8 8zm.5-13H11v6l5.25 3.15.75-1.23-4.5-2.67z"/></svg>
```

### Which listings are "new"

A listing is new when the latest daily check that worked is the one that first put it on the page (D111).
So a listing found at 19:00 tonight stays new until the check at about 19:00 tomorrow.

| Case | Result |
| --- | --- |
| A later check only refreshes its price | It loses the label |
| It leaves the page and returns on another day | No label: the first day is remembered for good |
| An hourly retry finds it (RC-31) | New: a retry belongs to the same day's check |
| A retry runs after tonight's first run | Labels from tonight's first run stay |
| One brand fails today and the others work | Today's check counts, so yesterday's labels go for every brand, also the failed one |
| No brand could be checked, or the Mac slept through the day | The labels stay until the next check that works |
| The very first check, and its retries that day | No labels, because everything would have one |
| A brand is added to the config later | Its listings are new on its first day |

### When something is missing

| Missing | Shown instead |
| --- | --- |
| Photo, an address that fails the rules below, or a photo the browser cannot load | `Photo unavailable` in the page's normal text size, in the same 240 pixel square, still a link to the listing; a "new" label goes in the square's corner |
| End time | `End time unavailable` beside the clock; the listing comes last, and leaves when its brand's next good check does not find it |
| Rating, or one that is not a percentage from 0 to 100 | `Seller`, still a link |
| Seller ID | The rating without a link |
| Both | `Seller unknown` |
| Every listing | One line: `No open listings.` |

### When an auction ends

- The page removes a listing by itself, without a reload.
- Yahoo can move the end after a late bid, so the stored time can be too early.
  At zero the countdown therefore changes to `May have ended`, and the listing stays 15 more minutes, so Nick can still click it.
- An auction extended by more than that disappears although it is open.
  It comes back if a later check reads it with a later end time.
- 15 minutes is a chosen margin, not a Yahoo rule.
  Only another request to Yahoo could tell for certain, and that belongs to RC-33.

## What today's check already refreshes

The daily check reads 32 lists: 8 brand pages and 24 name searches, up to 5 pages of 100 each, most bids first.
It reads **every** listing with bids in those lists again, not only new ones, and stores its price and bids in a new run.
Having been emailed before matters only for the email.
For example, `m1257130118` was ¥11,550 in one stored run and ¥12,100 in a later one.

So once a day, and with **no extra requests**, the check already gives a fresh price, end time, and seller for every open listing it finds.
The first check after the upgrade therefore fills the page, including listings emailed on earlier days.

It does not refresh:

- anything between two checks, so a price can be about 24 hours old;
- the brands of a failed check, until a retry works (RC-31);
- a listing that is no longer in the lists it reads.

## Design

### Reading and keeping

- `_YahooSeller` also reads `goodRating`, and `Listing` gets `seller_rating`, default `None`.
  A rating of another shape becomes `None` and never drops the listing.
- The **store** holds one row per brand and auction ID: listing address, title, price, photo address, end time, seller ID, rating, and when it was read.
  Question 3 decides where it lives.
- The store also remembers the day each auction ID was first added.
  This holds no seller, is never changed, and is kept after the row is deleted.
- A good check of a brand updates only that brand's rows.
  A passing listing is added or replaced, and one that was read but no longer passes, for example from a newly banned seller, is removed.
  A listing whose gate raised an error keeps its old row, because an error is not a verdict.
  Question 4 decides about listings the check did not find.
- Rows past their end time plus 15 minutes, and rows of brands no longer in the config, are deleted at each update.
- A listing found by several brands is shown once, from the row read last.

### Running it

- `watch_run.py` gets `--website <folder>` and `--website-day <date>`, allowed only together, with `--all-brands`, and never with a preview.
  The local runner passes them to the daily job and to retries: `<state folder>/website`, and the day its stamps use.
  With the runner's day, a first run that passes midnight and its retries still count as one check.
- A run by hand without the flags cannot change the real page, as with `--email`.
- The website is updated as the run's last step, after the email and the failed-brands file, whatever their result.
- If the update fails, the old page stays, one `Error: could not update the website (<class name>)` line is printed, and exit code 0 becomes 3.
  The runner then sends its usual problem notice and never repeats the email.
  The website is tried again at the next check.
- If no brand could be checked, nothing is updated, so the old page stays and its countdowns keep working.
- Files are written to a temporary file and renamed, so a crash never leaves half a page.
- RC-33 can later put its listings in the same store; nothing here assumes that a row came from the daily check.

### Safe output

Everything from Yahoo is untrusted:

- Every value is HTML-escaped, in text and in attributes.
- Every address is `https` without a user name, port, or fragment, and is allowed only in these forms:

| Address | Allowed |
| --- | --- |
| Listing | `auctions.yahoo.co.jp/jp/auction/<ID>` and `paypayfleamarket.yahoo.co.jp/item/<ID>` |
| Photo | `auc-pctr.c.yimg.jp`, under the same rule the email uses (`listing_images._image_url`, made public) |
| Seller | `auctions.yahoo.co.jp/seller/<ID>`, built from an ID of ASCII letters and digits only; a flea market listing gets no seller link |

- The page's security policy allows only its own style, its own script by hash, and images from the photo host.
- Links use `rel="noopener noreferrer"`, and the page sends no referrer.
- The browser loads the photos from Yahoo's image host, as the mockup did, and only when they come near the visible part of the page.
  Opening the page never requests a Yahoo auction page.

### Privacy

The page needs the seller's address, so seller IDs are kept on the Mac for the first time.

- They are only in the store and the page, and are deleted with the row.
- The folder is `~/Library/Application Support/RainCheck/website`, outside the repository, with mode 0700, and its files have mode 0600.
- They never appear in the repository, tests, logs, error messages, the email, or the review pages.

What leaves the Mac today, checked for question 3:

| File | Where it goes |
| --- | --- |
| `src/raincheck.db` | Git ignores `*.db`, and no job uploads it. The README's upgrade steps copy it to `~/RainCheck-backups`. The first-time AWS steps in `docs/aws-operations.md` upload a copy to a private S3 bucket |
| `watch_review/` pages | Ignored by git and never uploaded |
| The runner's state folder | Outside the repository and never uploaded |

A folder inside the checkout, even an ignored one, was ruled out: one forced `git add` would publish it.

### Files touched

| File | Change |
| --- | --- |
| `src/watch/yahoo_source.py`, `src/watch/listing.py` | The rating |
| `src/watch/website.py` (new) | The store's update rules and the page builder |
| `src/listing_images.py` | Make the two address checks public, with no change in behavior |
| `src/state_files.py` | Share the atomic write with the page |
| `src/watch_run.py`, `src/local_runner.py` | The two website flags, and passing them |
| `README.md`, `docs/usage.md`, `docs/BACKLOG.md`, `CLAUDE.md`, `AGENTS.md` | How to open the page, and what is kept |
| Tests | New `tests/test_rc34_*.py`, and the runner tests that compare the watch job's exact arguments |
| With 1B | Also a new `src/website_server.py` and its launchd agent in `src/local_runner.py` |
| With 3A | Also `src/schema.sql`, `src/db.py`, `docs/database.md`, the README's upgrade steps, and the tests that expect version 7 |

### Schema changes and migration

**With 3B: none.**

**With 3A: version 8.**
Migration 8 only creates two tables, so no existing row changes:

```sql
CREATE TABLE website_listings (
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
    PRIMARY KEY (yahoo_brand_id, auction_id)
);
CREATE TABLE website_first_added (
    auction_id  TEXT PRIMARY KEY NOT NULL,
    check_day   TEXT NOT NULL
);
```

These are not new columns in `watch_run_listings`, because that table is kept as training data and seller IDs must not pile up there.
On the Mac: stop the runner, pull, back up, run `src/db.py`, check, and start the runner, as for version 7.
Production is still behind and goes to 8 in one run of `src/db.py` when AWS returns; its new tables stay empty.

## Acceptance criteria

All are tested offline with made-up sellers.

**Reading**

1. A record with `goodRating` `"99.8%"` gives `seller_rating` `"99.8%"`; a missing one, `"101%"`, `"good"`, and a number give `None`, and the listing is still read.

**The page**

2. A complete listing shows, in this order, the photo inside a link to the listing, `¥34,990`, the clock and countdown, and `Seller 99.8%` linking to the seller; apart from a "new" label, the page has no other visible text.
3. The page's style, photo structure, and clock are the ones in this spec.
4. Listings are ordered by end time, then auction ID, and those without an end time come last.
5. Each row of the "missing" table gives exactly the text and links stated there.
6. A title with `"><script>` appears only escaped.
7. An address with `http:`, `javascript:`, another host, a look-alike such as `auctions.yahoo.co.jp.example.com`, a user name, or a port never appears in the page; for the photo, `Photo unavailable` is shown.
8. A seller ID with a character other than ASCII letters and digits gives no link.
9. The security policy's script hash matches the page's script, and its only image host is `auc-pctr.c.yimg.jp`.

**The countdown** (the page's own script with a fake clock)

10. 4 days, 2 hours, 11 minutes, and 5 seconds before the end shows `4d 02:11:05`; one second later shows `4d 02:11:04`; under a day shows no days.
11. At zero it shows `May have ended`; 15 minutes later the listing is hidden without a reload; when the last one is hidden, `No open listings.` appears.

**The "new" label**

12. A listing first added by the second day's check has the label, still has it in a page made after midnight, and loses it at the third day's check.
13. A listing found by a retry has the label, and so do the listings that evening's first run added.
14. When every brand fails on a day, or no check runs, the labels do not change; when only one brand fails, no listing from an earlier day keeps its label.
15. A listing that left and is found again on a later day has no label.
16. The first check ever, and a retry on that day, give no labels.
17. A first run that ends after midnight and its retries count as the day the runner gave.

**Keeping listings**

18. A listing emailed on an earlier day and read again today is on the page with today's price and end time.
19. When one brand fails, its earlier listings stay and the other brands are updated; a retry that works updates only its own brands.
20. When every brand fails, the store and the page are byte for byte unchanged.
21. A listing that no longer passes is removed; one whose gate raised keeps its old row.
22. A listing found by two brands appears once, with the values read last.
23. At the first update more than 15 minutes after its end time, or after its brand left the config, a row is deleted.
24. A listing that a good check did not find follows the answer to question 4.

**Running**

25. The runner passes both flags to the daily job and to retries; without them, no website file or row is written.
26. One flag without the other, without `--all-brands`, or with a preview is refused before any fetch.
27. The email for the same listings is identical with and without the flags, and when the website update raises.
28. When the update raises after a sent email, the listings are marked as emailed, the exit code is 3, the old page is unchanged, and the next hourly start sends nothing.
29. When the email fails, its exit code is kept and the website is still updated.
30. A run with the flags makes exactly the same Yahoo page requests as one without them.

**Privacy**

31. After a run that includes a failed website update, a made-up seller ID appears only in the store and the page: not in stdout, stderr, the log, the email, the review pages, or any other database table.
32. The website folder has mode 0700 and its files 0600.

**Only for the chosen answers**

33. 1B: the server listens only on `127.0.0.1`, refuses a request whose `Host` is not its own, serves only the page, and answers with an error line instead of stopping when the store cannot be read.
34. 3A: databases at versions 5 and 7 reach 8 with every existing row unchanged, a fresh one has the same shape, and a second run changes nothing.
35. 3B: a damaged store file is reported as in "Running it", then rebuilt from the brands that this check read, without labels that day.

## Edge cases

- **The Mac sleeps:** the countdown uses the clock, so it is right again on wake.
- **The checks fail for days:** the page only gets shorter; the runner's notices report the failures.
- **Old prices:** the page does not say how old a price is, because Nick asked for a page with nothing else on it.
  Holding the pointer over the price shows when it was read.

## Test plan

- Use the made-up pages of `tests/rc24_pages.py`, with a made-up `seller.userId`, `goodRating`, `endTime`, and `imageUrl`.
- One end-to-end test runs the real runner on three days with fake Yahoo pages and a fake Gmail: a price changes, a listing is added, and one brand fails and is retried.
- The countdown tests run the script in Node, and are skipped with a clear reason where Node is not installed.
- The verifier opens the page in a real browser, at full width and at 375 pixels, and compares it with the mockup.

## Pull requests

This is more than one comfortable pull request, so split it:

| Piece | Content |
| --- | --- |
| **RC-34a** | The rating, the store with its first-added days, and the two flags, with the schema upgrade if 3A is chosen; nothing visible yet |
| **RC-34b** | The page, and the server if 1B is chosen |
| **RC-34c** | Only with 2B: the extra checks |

RC-34a goes first, so the store is already full when the page arrives, and its labels are right from the start.

## Shared-file conflicts

With 3A, RC-34a changes `src/schema.sql` and `src/db.py` and must run alone.
RC-24c2c and RC-33 also change `src/watch_run.py`, so build them one after the other.

## Open questions

### 1. How is the page made?

**A. A file, rewritten after each check.**
Nick bookmarks `file:///Users/<name>/Library/Application%20Support/RainCheck/website/index.html`.

- Strength: nothing has to be running.
  Example: with the runner stopped for an upgrade, the page still opens and counts down.
- Strength: RC-33 can rewrite the same file after each 5-minute check.
- Cost: the page cannot send anything back.
  Example: a later "hide this listing" button would need a server.
- Cost: seller IDs are in the page file as well as in the store; negligible, since both are private files on the same Mac.

**B. A small web server on the Mac that reads the store.**
Nick bookmarks `http://127.0.0.1:8734/`.

- Strength: every reload shows the store as it is now, whoever wrote to it.
  Example: RC-33 would only update a price and never build a page.
- Strength: it can grow buttons, and later be opened to a phone at home, which would be a separate decision.
- Cost: a second program must always run, with its own install, log, and restart after each update.
  Example: if it stops, the bookmark shows "can't connect" until it is started again.
- Cost: any program on the Mac can ask it for the page, so it needs the checks in criterion 33.

They are close today, because the data changes only when a check runs.
A fits a page that is only looked at, and B fits one that will get buttons.

### 2. How fresh are the prices of earlier listings?

**A. As fresh as the daily check.**

- Strength: no extra requests to Yahoo and no new schedule.
- Cost: a price can be about 24 hours old.
  Example: `m1257130118` was ¥23 in one stored run and ¥11,550 in another about 9 hours later.

**B. One or more extra checks a day that update the website and send no email.**

- Strength: prices are at most about 12 hours old with one extra check, and listings reach the page sooner.
  Example: a listing that gets its first bid at 23:00 is on the page the next morning instead of the next evening.
- Cost: each check reads the 32 lists again, about 3 minutes of slow requests.
  Example: dozens of quick requests led to over an hour of errors on 2026-12-22, so the checks must stay far apart.
- Cost: the runner knows only one run a day, so it needs a second schedule and its own failure rules (RC-34c).
  An extra check would count as part of the last daily check, so that labels still last until the next one.

Neither shows the last-minute jumps; that is RC-33.
A fits if the page is for choosing what to look at, and B fits if Nick decides from the price on the page.
B can also be added later without redoing A.
Loading each open listing's own page was ruled out: about 86 requests, more than reading the lists again usually takes.

### 3. Where is the seller's address kept?

**A. In the local database, in its own table (version 8).**

- Strength: one store with safe updates when two programs write at once.
  Example: RC-33 could write every 5 minutes while the daily check runs.
- Strength: it can be queried together with the stored runs.
- Cost: seller IDs travel wherever the database is copied.
  Example: they would be in `~/RainCheck-backups`, and in the private S3 bucket if the first-time AWS steps were followed again.
- Cost: a schema upgrade with a backup, on the Mac now and in production later.

**B. In a private file, `<state folder>/website/listings.json`.**

- Strength: the database stays free of seller IDs, so it can be copied or used for training data without a check.
  Example: seller IDs once had to be removed from `eval/sneaker_labeling` (PR #66).
- Strength: no schema upgrade, and deleting one folder removes every seller ID.
- Cost: a second place with listing data, with its own rules for a damaged file.
- Cost: two programs writing at once could lose a change.
  Example: this cannot happen today, because the runner's lock allows one run at a time, but RC-33 would have to share that lock.

A fits if RC-33 and later features will build on this data, and B fits if keeping seller IDs out of the database matters more.

### 4. A later check does not find a listing whose end time has not come. Does it stay?

The reason is not known: the seller may have cancelled it, it may have sold early, or Yahoo may have left it out that day.
A brand that could not be checked is a different case, and its listings always stay.

**A. It stays until its end time.**

- Strength: an open auction is never hidden by a bad search result.
  Example: if the search `"KOUNTRY"` returned nothing one day, Kapital's open listings from it would stay.
- Cost: a listing that ended early stays for up to several days with its last price, and clicking it shows a closed auction.

**B. It leaves at once.**

- Strength: every listing on the page was there at the last good check of its brand.
  Example: a jacket bought early on Monday is gone after Monday evening's check.
- Cost: a listing that Yahoo leaves out for one day disappears until a later check finds it.
  Example: one ending the next morning would never come back.

How often each happens has not been measured.
A follows D110 to the letter, and B reads "still open" as "still found".

## Rollback

Revert the merges, pull, and delete the `website` folder.
With 1B, uninstall its launchd agent first.
With 3A, the older code refuses a version 8 database, so restore the backup made before the upgrade.
The runs and emailed marks stored since then are lost, so listings emailed since then can be emailed again.
