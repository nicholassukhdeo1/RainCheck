# RC-34: A bare website of everything still open

**Status:** Approved by Nick on 2026-12-23
**Backlog item:** RC-34 in `docs/BACKLOG.md`

## Summary

One blank page on Nick's Mac shows every listing that passed the checks and is still open for bidding.
Each listing is its photo, its price, a ticking red countdown, and the seller's rating.
Opening the page shows it at once and starts a price update, with a loading bar.

**The daily email does not change.**
Whether it stays once the website works is not decided, and this spec does not decide it.

## Decisions

Nick decided these on 2026-12-23:

| | Decision | Not chosen |
| --- | --- | --- |
| D109 | Only Nick opens it, on the Mac | Hosting and accounts |
| D110 | It shows everything still open | - |
| D111 | "new" lasts until the next daily check | Until midnight |
| D112 | A small server on the Mac makes the page | A file rewritten after each check |
| D113 | The seller's address is in the local database, version 8 | A private file outside the repository |
| D114 | A listing that a later read does not find stays until its end time, with a red "uncertain" box | Removing it at once |
| D115 | Opening or reloading the page updates the prices, with a bar that says "updating prices..." | Only the daily check, or extra checks on a schedule |
| D116 | Going back to a tab that is already open does not start an update | An update on every return to the tab |

RC-33 will later add listings whose price reaches the rules in the last 10 minutes (D107, D108).
It is not part of this, but it can write to the same table and use the same lock.

**Also out of scope:** opening the page from a phone, search, filters, buttons, and showing the title, brand, bids, or item type.

## The page

Each listing, top to bottom:

1. The photo, which opens the listing on Yahoo in a new tab, with at most one box in its top right corner: `new` or `uncertain`.
2. The current price, such as `¥34,990`.
3. A small gray clock, then the time left in red, ticking every second: `4d 02:11:05`, or `02:11:05` on the last day.
4. `Seller 99.8%`, which opens the seller's Yahoo page in a new tab.

There is no heading, menu, or other text, except the line about the update at the top.
Since D140, a header with a drawing and a picture stands above everything.

Three details were additions to Nick's description, and Nick saw them in the mockup without objecting: the photo opens the listing, listings ending soonest come first, and the page fits a phone's width.

### Look, from the mockup

Photos are as wide as on Yahoo's brand page in Nick's browser: 122 pixels, at most seven in a row, with the whole block centered (D117).
The text is smaller than in the first version, so that a price of a million yen still fits under its photo.

```css
body{font:12px/1.5 "Courier New",Courier,"Hiragino Kaku Gothic ProN","Hiragino Sans",Meiryo,monospace;color:#2f2c2b;text-transform:lowercase;max-width:920px;margin:8px auto;padding:0 8px;display:grid;grid-template-columns:repeat(auto-fill,122px);justify-content:center;gap:24px 11px}
body>p{grid-column:1/-1}
.photo{margin-bottom:8px;display:flex;height:122px;align-items:center;justify-content:center}
.frame{position:relative;display:block;font-size:0}
img{max-width:122px;max-height:122px}
.new{position:absolute;top:0;right:0;padding:2.5px 4px;background:#fff;color:#ccc;border-left:1px solid #e0e0e0;border-bottom:1px solid #e0e0e0;font:13px/1.2 "Courier New",Courier,monospace}
.uncertain{background:#e9173d;color:#fff;border:0}
.sold{background:#2f2c2b;color:#fff;border:0}
.top{display:flex;justify-content:space-between;align-items:baseline}
.choices,.requests{margin-top:-20px}
.choices>*{display:inline-block;margin-right:7px}
select{text-transform:lowercase}
#update{grid-column:1/-1}
#update[hidden]{display:none}
progress{display:block;width:240px;height:8px;margin-top:4px;accent-color:#e9173d}
p{margin:4px 0}
a{color:#0f55e8;text-decoration:none}
a:hover{text-decoration:underline}
.price{font-size:18px;font-weight:bold;line-height:1.3}
.time{display:flex;align-items:center;gap:4px}
.time svg{color:#6c6a69}
.left{color:#e9173d;font:14px/1.5 "Hiragino Kaku Gothic ProN","Hiragino Sans",Meiryo,sans-serif;font-variant-numeric:tabular-nums}
#login{grid-column:1/-1;display:grid;grid-template-rows:1fr auto 1fr;justify-items:center;height:calc(100vh - 16px)}
#login section{display:flex;flex-direction:column;align-items:center;gap:8px}
#login section:first-child{grid-row:2}
#login section:last-child{grid-row:3;align-self:start;margin-top:8px}
#login div{display:flex;gap:16px}
#login input,.ask input{font:inherit;color:inherit;width:200px;padding:3px 8px;border:1px solid #ccc;border-radius:3px}
#login button{font:inherit;color:inherit;padding:3px 8px;border:1px solid #ccc;border-radius:3px;background:#fff;opacity:0}
#login button:focus-visible{opacity:1}
.out{grid-column:1/-1}
.out button,.ask button,.request button{font:inherit;color:#0f55e8;padding:0;border:0;background:none;cursor:pointer}
.ask{grid-column:1/-1;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:8px;min-height:calc(100vh - 16px);text-align:center}
#login.leaving{opacity:0;transition:opacity .6s linear}
.waiting body{visibility:hidden;opacity:0}
.appear body{animation:appear 1.2s linear}
@keyframes appear{from{opacity:0}}
.go{font:inherit;color:#0f55e8;text-transform:lowercase;text-align:left;padding:0;border:0;background:none;cursor:pointer}
.go:hover{text-decoration:underline}
button.photo{width:100%}
.seller .go{display:block;width:100%}
.end{text-align:right}
.request{grid-column:1/-1;overflow-wrap:anywhere}
.request button+button{margin-left:64px}
.request button{animation:rest .8s}
@keyframes rest{from,to{pointer-events:none}}
```

```html
<section id="update"><label for="bar">updating prices...</label><progress id="bar" max="8" value="0"></progress></section>
<a class="photo"><span class="frame"><img><span class="new">new</span></span></a>
<a class="photo"><span class="frame"><img><span class="new uncertain">uncertain</span></span></a>
<svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M11.99 2C6.47 2 2 6.48 2 12s4.47 10 9.99 10C17.52 22 22 17.52 22 12S17.52 2 11.99 2zM12 20c-4.42 0-8-3.58-8-8s3.58-8 8-8 8 3.58 8 8-3.58 8-8 8zm.5-13H11v6l5.25 3.15.75-1.23-4.5-2.67z"/></svg>
```

### "new" and "uncertain"

- **new:** the listing was first added by the latest daily check that worked, or by an update after it.
  So one found at 19:00, or at 14:00 the next day, is new until the check at about 19:00 that next day.
- A retry (RC-31) belongs to the same day's check, so it adds labels and removes none.
- If no brand can be checked on a day, the labels stay until the next check that works.
  If only some brands fail, the check counts, and older labels go for every brand.
- A listing that leaves and returns on a later day is not new, because its first day is remembered for good.
- The very first check and its retries give no labels, because everything would have one.
- **uncertain:** the latest good read of its brand did not find the listing, and its end time has not come.
  A daily check, a retry, or an update can set it, and the next one that finds the listing clears it.
  A brand that could not be read never sets it.
  A listing of several brands is uncertain only when none of them finds it.
- If both apply, `uncertain` is shown.

### When something is missing

| Missing | Shown instead |
| --- | --- |
| Photo, an address that fails the rules below, or a photo that does not load | `Photo unavailable` in normal text size, in the same 122 pixel square, still a link and with its box |
| End time | `End time unavailable` beside the clock; the listing comes last, and leaves when a good read does not find it |
| Listing address, or one that fails the rules below | The photo without a link |
| Rating, or one that is not a percentage from 0 to 100 | `Seller`, still a link |
| Seller ID, or a flea market listing | The rating without a link, or `Seller unknown` without both |
| Every listing | `No open listings.` |

### When an auction ends

The page removes the listing by itself.
A late bid can move the end, so at zero the countdown first changes to `May have ended` for 15 minutes, and Nick can still click it.
An `uncertain` box goes away at that moment, because the text now says it.
15 minutes is a chosen margin, not a Yahoo rule.
A listing extended by more disappears, and comes back when a read finds its new end time.

## Updating the prices

### What Nick sees

- The stored listings appear at once, and the bar appears above them.
  It moves one step when a brand is done.
- When the update ends, the bar goes away, and prices, boxes, and listings change in place.
  The listing at the top of the window stays where it is, so the page does not jump.
  A window that is not scrolled stays at the top, so new listings that end soonest are in sight.
- A second tab or a reload joins the running update, with the same progress.

| Situation | At the top of the page |
| --- | --- |
| An update is running | `updating prices...` and the bar |
| The last read finished less than 30 minutes ago | Nothing |
| Yahoo gave an error before any brand was done | `prices not updated` |
| Some brands were updated | `some prices not updated` |
| The Mac could not connect | `no connection` |
| From 18:30 until the daily check and its retries are done | `waiting for the daily check` |

A failure line stays, also after a reload, until an update or a daily check in which every brand worked.
A daily check with a failed brand sets the same lines: `some prices not updated`, or `prices not updated` when no brand could be read.
A later read that updates some brands turns `prices not updated` or `no connection` into `some prices not updated`.
After an update that read nothing, the line describes that update.
A retry of the daily check that read nothing leaves the line as it was, because it only asked for the brands that had failed.

### What it reads

An update reads the same 32 lists as the daily check: 8 brand pages and 24 name searches.
That refreshes every listing it finds, while one page per listing would be about 86 requests.
The estimate is 40 to 50 requests and 1.5 to 2.5 minutes, from about 2.5 seconds per page in the stored runs.
A real update on 2026-12-23 took 1 minute 43 seconds.
The code's limit of 5 pages per list allows at most 160.

The same gates run, so an update also **adds** listings that pass and are not on the page yet.
It sends no email, marks nothing as emailed, and writes no daily stamp, so those listings still come in the next email.

It stores no run in `watch_runs` and writes no review page.
That table is training data, and an update can run every half hour: it would mostly repeat the same titles and photos, an estimated 1,000 to 2,000 rows each time.
The cost is that the prices between two daily checks are not kept as a history.

### Protecting Yahoo and the daily email

- **One read at a time.**
  A new lock file, `yahoo.lock`, is held by the update, or by the runner around its Yahoo jobs.
  It is not `runner.lock`, because the runner gives up until the next hour when that one is taken.
- **30 minutes** after any finished read, also the daily check, before an update can start.
- **One hour** after an error from Yahoo: an HTTP error, a timeout, or a page that cannot be read.
  The update stops at the first one and does not try the other brands.
- **One minute** when the Mac could not connect before any brand was done, for example just after it wakes.
  A connection lost after some brands counts as a finished read, so the wait is 30 minutes and the line is `some prices not updated`.
  A connection that times out or that Yahoo cuts off counts as an error from Yahoo.
- The next allowed time is stored before an update starts, set to one hour ahead, so a crash cannot cause quick repeats.
- **No update from 18:30** until the daily check is stamped and no retry waits.
  18:30 means 30 minutes before the window opens, so it follows daylight saving time.
  This also holds when the Mac wakes at 21:00 with the check still to do.
- An update has a 20-minute limit and looks at this rule again before each brand, so one that slept until 19:05 stops.
  An update stopped by either rule counts as one that updated some brands, and the next may start 30 minutes later.
  The server ends an update that hangs inside one brand after 30 minutes.
- When the server is stopped, for example before a database upgrade, it stops a running update too.
- If the lock is still taken when the runner needs it, the runner waits, at most 10 minutes, and then goes ahead.
  So an update can delay the daily check a little, but never cancel it.

A command run by hand, such as a preview, does not take the lock, as today.

## Design

### Keeping the listings

- `_YahooSeller` also reads `goodRating`, and `Listing` gets `seller_rating`, default `None`.
  A rating of another shape becomes `None` and never drops the listing.
- A good read of a brand changes only that brand's rows.
  A passing listing is added or replaced.
  One that was read but no longer passes is removed, and one whose gate raised an error keeps its old row.
  One that was not found gets `missing = 1`, or is deleted if it has no end time, because it would never leave.
- Rows past their end time plus 15 minutes, and rows of brands no longer in the config, are deleted at each save, also when the brand of an expired row could not be read.
  When no brand could be read there is no save, so they wait.
- A listing found by several brands is shown once: a row that is not missing first, then the one read last.

### The daily job

- The runner passes `--website-day <date>`, the day its stamps use, to the daily job and to retries.
  Without this flag, `watch_run.py` leaves the website tables alone, so a run by hand changes nothing.
  A dry run changes nothing either, also with the flag.
- A check in which every brand worked allows an update 30 minutes after it finished, and one with a failed brand after one hour.
- The website step is the last one, after the email and the failed-brands file, whatever their result.
- If it fails, it changes nothing, prints `Error: could not update the website (<class name>)`, and turns exit code 0 into 3.
  The runner sends its usual notice and never repeats the email.
  One rare case is accepted without a notice: the step fails in a retry while another brand still waits, because the runner stays quiet then.
  The log has the line, and the next check fills the rows.

### The update

`watch_run.py --all-brands --update-website` takes the lock, reads the brands one by one, and saves each brand when it is done.
It prints one line per finished brand, which the server reads for the bar.
The server starts it as a child process, so it always uses the current code and brands.

### The server

- `src/website_server.py` uses only Python's standard library and listens on `127.0.0.1`, port 8734.
  Nick bookmarks `http://127.0.0.1:8734/`.
- `install` and `uninstall` add and remove a second launchd agent, `com.raincheck.website`, from the main checkout, like the runner's.
  launchd starts it at login and again whenever it stops.
- After a pull, the server sees within 10 seconds that a Python file under `src/` changed, waits for a running update, and exits; launchd then starts the new code.
- It logs to `~/Library/Logs/RainCheck/website.log`: starts, stops, and each update's result, never a seller ID, title, or address.
- It reads all rows and closes the database before it answers, because an open read can block the daily job's save.

| Request | Answer |
| --- | --- |
| `GET /` | The page |
| `GET /listings` | Only the listings, for the change in place |
| `GET /status` | The update's state and progress |
| `POST /update` | Starts or joins an update, or says why not |

### Safety

- No `GET` changes anything.
- Every request needs `Host` to be `127.0.0.1:8734`, and `POST /update` also needs `Origin` to be `http://127.0.0.1:8734`.
  Otherwise the answer is 403.
- Another website could still open the page itself, whose script would then ask for an update.
  So when the browser says that the visit came from another site (`Sec-Fetch-Site` is `cross-site` or `same-site`), the page is shown without starting one.
- When the listings cannot be read, for example from a locked database, the answer is 503 with `The listings could not be read.`
- The page cannot be put in a frame, and its security policy allows only its own style, script, and requests, and images from Yahoo's photo host.
- The referrer policy is `same-origin`, so Yahoo is told nothing and the `Origin` check still works.
- Everything from Yahoo is HTML-escaped.
  Addresses must be `https`, without a user name, port, or fragment, and in one of these forms:

| Address | Allowed |
| --- | --- |
| Listing | `auctions.yahoo.co.jp/jp/auction/<ID>` and `paypayfleamarket.yahoo.co.jp/item/<ID>` |
| Photo | `auc-pctr.c.yimg.jp`, under the rule the email uses (`listing_images._image_url`, made public) |
| Seller | `auctions.yahoo.co.jp/seller/<ID>`, with an ID of ASCII letters and digits only; none for a flea market listing |

### Privacy

- Seller IDs are stored for the first time, only in `website_listings`, and each is deleted with its row.
- They never appear in the repository, tests, logs, error messages, the email, or the review pages.
- Git ignores the database, and no job uploads it.
- Copies do contain them: `~/RainCheck-backups`, and the private S3 bucket if the first-time AWS steps in `docs/aws-operations.md` are followed again.
  Those steps get a line that empties `website_listings` in the copy first.

### Schema changes and migration

Version 8 only creates three tables, so no existing row changes:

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
    missing         INTEGER NOT NULL DEFAULT 0 CHECK (missing IN (0, 1)),
    PRIMARY KEY (yahoo_brand_id, auction_id)
);
-- The daily check a listing first belonged to. Kept after the listing is gone.
CREATE TABLE website_first_added (
    auction_id  TEXT PRIMARY KEY NOT NULL,
    check_day   TEXT NOT NULL
);
-- One row, written by the first daily check. No update starts before that.
CREATE TABLE website_state (
    id               INTEGER PRIMARY KEY CHECK (id = 1),
    first_check_day  TEXT NOT NULL,
    check_day        TEXT NOT NULL,
    next_update_at   TEXT NOT NULL,
    problem          TEXT CHECK (problem IS NULL OR problem IN ('all', 'some', 'connection'))
);
```

On the Mac: stop the runner, pull, back up, run `src/db.py`, check, and start the runner, as for version 7.
From then on, a database upgrade must stop the website too.
Production is still behind and goes to 8 in one run of `src/db.py` when AWS returns; its new tables stay empty.

### Files touched

| File | Change |
| --- | --- |
| `src/schema.sql`, `src/db.py` | Version 8 and the website's queries |
| `src/watch/yahoo_source.py`, `src/watch/listing.py` | The rating |
| `src/watch/website.py` (new) | The rules for rows and boxes, and the page |
| `src/website_server.py` (new) | The server and its launchd commands |
| `src/watch_run.py` | `--website-day` and `--update-website` |
| `src/local_runner.py` | The flag, `yahoo.lock`, and its launchd and schedule functions made reusable |
| `src/listing_images.py` | The two address checks made public, with no change in behavior |
| `README.md`, `docs/`, `CLAUDE.md`, `AGENTS.md` | Upgrade steps, how to open the page, and what is kept |
| Tests | New `tests/test_rc34_*.py`, and the tests that expect version 7 or the watch job's exact arguments |

## Pull requests

| Piece | Content |
| --- | --- |
| **RC-34a** | Version 8, the rating, and the daily job filling the tables; nothing visible yet |
| **RC-34b** | The server and the page with its boxes, showing what is stored |
| **RC-34c** | The update, the bar, and `yahoo.lock` |

RC-34a must run alone, because it changes `src/schema.sql` and `src/db.py`.
RC-24c2c and RC-33 also change `src/watch_run.py`, so build them one after the other.

## Acceptance criteria

All are tested offline with made-up sellers, a fake clock, and a fake Yahoo.

**RC-34a: the daily job**

1. `goodRating` `"99.8%"` is read as the rating; a missing one, `"101%"`, `"good"`, and a number give `None`, and the listing is still read.
2. Databases at versions 5 and 7 reach 8 with every existing row unchanged, a fresh one has the same shape, and a second run changes nothing.
3. A listing emailed on an earlier day and read again has today's price and end time, and `missing` is 0.
4. When one brand fails, its rows are unchanged, except expired ones, and the other brands are updated; when every brand fails, no listing row, first day, or check day changes.
5. A listing that no longer passes is removed, one whose gate raised keeps its row, one not found gets `missing = 1`, and one found again gets 0.
6. A row is deleted at the first save more than 15 minutes after its end time, or after its brand left the config.
7. The runner passes `--website-day` to the daily job and to retries, also after midnight; without it, or in a preview, no website row changes.
8. The email and the Yahoo requests are identical with and without the flag, and the email also when the website step raises.
9. When that step raises after a sent email, the listings are marked as emailed, the exit code is 3, and the next hourly start sends nothing; when the email fails, its exit code is kept and the website rows are saved.

**RC-34b: the page and the server**

10. A complete listing shows, in order, the photo linking to the listing, `¥34,990`, the clock and countdown, and `Seller 99.8%` linking to the seller, with this spec's style and no other text.
11. Listings are ordered by end time, then auction ID, with those without an end time last, and one found by two brands appears once.
12. Each row of the "missing" table gives exactly what it says.
13. A listing added by the second day's check, or by a retry that evening, is `new` until the third day's check; the first day gives no labels; a listing that returns on a later day has none; a day without a working check changes none.
14. A listing with `missing = 1` in all its brands is `uncertain`, also when it is new; if one brand found it, or its end time has passed, it is not.
15. The countdown shows `4d 02:11:05`, then `4d 02:11:04`; under a day shows no days; zero shows `May have ended`; 15 minutes later the listing is hidden, and after the last one `No open listings.` appears.
16. A title with `"><script>` appears only escaped; an address with another scheme, host, user name, or port, or a look-alike host, never appears; a seller ID with other characters gives no link.
17. The server listens only on `127.0.0.1`, answers 403 to another `Host`, forbids framing, and shows an error line instead of stopping when the database cannot be read.
18. The database is closed before an answer is sent.
19. A changed Python file ends the server once no update is running, and the installed agent starts at login, restarts, and points at the main checkout.

**RC-34c: the update**

20. `GET` requests start nothing; a `POST /update` with a missing or foreign `Origin` gets 403; a visit from another site shows a page that does not ask for an update.
21. A full update reads the daily check's lists once each, moves the bar once per brand, and saves new prices.
22. It sends no email and changes no stamp, retry file, review page, or row in `watch_runs`, `watch_run_listings`, `watch_gate_results`, or `watch_emailed_listings`.
23. A passing listing it finds first is `new`, is in the next daily email, and loses the label at that check.
24. A second `POST /update` during an update starts no second one and gets the same progress.
25. No update starts within 30 minutes of a finished read, within an hour of a Yahoo error or a crashed update, or within a minute of a failed connection; it does right after.
26. After a Yahoo error on the third brand, no other brand is requested, the first two are saved, nothing of the rest becomes `uncertain`, and the page says `some prices not updated`.
27. Each situation in the table of messages gives exactly its text.
28. No update starts from 18:30 until the daily check is stamped and no retry waits, also after a late wake; a running one stops before its next brand when that time comes.
29. When an update holds the lock as the daily check starts, the check waits and then sends its email in the same start; with the lock held for more than 10 minutes, it goes ahead.
30. After the update, listings change without a reload, and the listing at the top of the window does not move.

**Every piece**

31. After runs and updates that include failures, a made-up seller ID appears only in `website_listings` and the served page and listings: not in any output, log, email, review page, or other table.

## Edge cases

- **Old prices:** holding the pointer over a price shows when it was read, because the page itself has no text for it.
- **Port 8734 is taken:** the server logs it and launchd tries again; the page does not open until the port is free.
- **The runner is uninstalled:** the daily check is never stamped, so there are no updates from 18:30 to midnight.
- **A wrong clock:** a next allowed time more than an hour ahead is ignored.

## Test plan

- Made-up pages come from `tests/rc24_pages.py`, with a made-up `seller.userId`, `goodRating`, `endTime`, and `imageUrl`.
- One end-to-end test runs the real runner on three days, with a brand that fails and is retried, and updates in between.
- The page's script is tested in Node, and skipped with a clear reason where Node is not installed.
- The verifier opens the page in a real browser at full width and at 375 pixels, compares it with the mockup, and checks criterion 30.

## Rollback

Uninstall the website's launchd agent, revert the merges, and pull.
RC-34b and RC-34c can be reverted alone, without touching the database.
After reverting RC-34a, the older code refuses a version 8 database, so restore the backup made before the upgrade.
The runs and emailed marks stored since then are lost, so listings emailed since then can be emailed again.
