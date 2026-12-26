# Database and item management

[Back to the project overview](../README.md)

Run commands from the repository root unless stated otherwise.

## Item management

From the repository root, use the item CLI to manage one tracked product at a time:

```bash
python3 src/setup.py add --name "Pod Shorts Custom" --keyword "pod shorts" --search-query "rick owens pod shorts" --manual-price 250
python3 src/setup.py list
python3 src/setup.py update 3 --manual-price 275 --exclude-keyword fake
python3 src/setup.py remove 3
python3 src/setup.py list --all
python3 src/setup.py add --name "Pod Shorts Custom" --keyword "pod shorts"
python3 src/setup.py update 2 --manual-price 250
python3 src/setup.py adopt 2
```

Use the IDs printed by `list` in place of `3` and `2`; `2` is the catalog's `pod shorts` item in this example.
`add` reuses an inactive item's ID when its brand and name match.
The CLI edits the manual fallback USD price for a tracked item; each Yahoo auction keeps its own yen price and the eBay estimate takes priority when available.
`adopt` requires an exact brand and name match in `src/catalog.json` and copies that entry's configuration to the item.
The commands work from any directory and honor `RAINCHECK_DB_PATH`.
They require an initialized, current-version database.

## Database

- The database lives at `src/raincheck.db` by default, or at the path in `RAINCHECK_DB_PATH`.
- It is local to each machine and is not committed.
  `.gitignore` excludes `*.db` and the SQLite side files (`-journal`, `-wal`, `-shm`).
- Create or rebuild it with `python3 src/db.py --seed`.
- Rebuilding from scratch loses two things.
  The record of listings already seen is gone, so current deals are emailed again on the next run.
  The eBay-derived market prices are gone too, so items fall back to `market_price` from `catalog.json` until `ebay_pricing.py` runs again.
- Seeding (`python3 src/db.py --seed`) syncs `catalog.json` into catalog-managed rows in the database.
  CLI-managed and unclaimed rows remain unchanged, including when the catalog has a matching name or omits them.
  A new catalog row is marked `catalog`; new CLI rows are marked `cli`.
  Existing rows migrated from an older database are `unclaimed` because their ownership cannot be inferred safely.
  Use `python3 src/setup.py adopt ID` to let later seeds update or deactivate an individual item.
  Seeding keeps listing matches and eBay price history.
- `market_price` in `catalog.json` is only a fallback.
  It is stored as `manual_price_usd`, and it never overwrites the eBay-derived `market_price_usd`.
  Deal math uses the eBay price when there is one and the catalog price otherwise.
- Seeding checks the whole catalog first and reports every problem per entry (for example `entry 2 ("pod shorts"): market_price must be a number greater than 0`).
  If anything is invalid, nothing is written.
- The database has a schema version.
  After you update RainCheck, back up the database and run `python3 src/db.py` to upgrade it in place without losing listings or eBay prices.
  The jobs refuse to run on an outdated database and tell you to do this, so nothing is changed behind your back.
- For the version 4 upgrade, stop scheduled jobs and make a timestamped SQLite `.backup` outside the repository before running `python3 src/db.py` without `--seed`.
  Check `PRAGMA integrity_check` on the backup first.
  After upgrading, confirm `PRAGMA user_version` is 4, `PRAGMA integrity_check` returns `ok`, `PRAGMA foreign_key_check` is empty, and row counts for `items`, `item_keywords`, `listings`, `listing_matches`, and `ebay_listing_prices` are unchanged.
  All preexisting items should have `config_source = 'unclaimed'`; inspect `python3 src/setup.py list --all` before adopting any row.
  Keep the backup until the CLI and jobs work normally.
- Schema version 5 (RC-22) adds six nullable `deal_*` columns to `listing_matches`.
  They record how each deal was priced when it was emailed: its kind, the yen price, the market price, the exchange rate, whether the rate was the fallback, and the discount.
  Pairs recorded before version 5 keep `NULL` in all six.
  For a local-only database, upgrade like version 4: stop any scheduled local jobs, make a `.backup`, run `python3 src/db.py` without `--seed`, then confirm `PRAGMA user_version` is 5, `PRAGMA integrity_check` returns `ok`, `PRAGMA foreign_key_check` is empty, row counts are unchanged, and the new columns are `NULL` on every existing `listing_matches` row.
  Until the database is upgraded, the jobs and `reports.py` refuse to run on it.
  The production database is the versioned S3 object, and its upgrade uses a different procedure that does not disable the schedule: steps U0 to U6 under [Production upgrade](specs/RC-22-sql-reporting.md#schema-changes-and-migration).
  Do not run the local-file steps above against production.
- Schema version 6 (RC-24b2) adds the `watch_runs`, `watch_run_listings`, and `watch_gate_results` tables, which store each watch run and a snapshot of its listings with bids.
  Nothing else in the database changes, and the jobs and `reports.py` refuse to run on a version 5 database until it is upgraded.
  Follow the backup-first steps in [Upgrading a database to schema version 13](../README.md#upgrading-a-database-to-schema-version-13), including the separate production procedure.
- Schema version 7 (RC-24c1) adds the `watch_emailed_listings` table, which remembers which listings the bids email already sent, so each listing is emailed once, whichever brand finds it.
  Nothing else in the database changes, and the jobs and `reports.py` refuse to run on a version 6 database until it is upgraded.
  A version 5 database reaches 7 in one run of `src/db.py`.
  The table has no `ON DELETE CASCADE` on purpose: deleting an old run that has an emailed listing fails instead of erasing that memory.
- Schema version 8 (RC-34a) adds three tables for the local website, which the daily runner's check fills.
  `website_listings` holds the listings that passed and are still open, `website_first_added` remembers the day each listing was first added, and `website_state` is one row about the latest check.
  Nothing else in the database changes, and the jobs and `reports.py` refuse to run on a version 7 database until it is upgraded.
  A seller ID in `website_listings` is deleted with its row.
- Schema version 9 (RC-34d1) adds `bid_count` to `website_listings` and adds the `website_sellers` table.
  `bid_count` is empty on rows stored before the upgrade, until the next good read finds them.
  `website_sellers` holds each seller's username and number of reviews, keyed by seller ID, and the seller lookup fills it (RC-34d2).
  A seller's row is deleted with their last listing in `website_listings`, and RC-34d2 needs no upgrade.
  `website_listings` and `website_sellers` are the only places for seller IDs.
  Nothing else in the database changes, and the jobs and `reports.py` refuse to run on a version 8 database until it is upgraded.
  Git ignores the database and no job uploads it, but a backup of it does contain seller IDs.
- Schema version 10 (RC-34e2) adds the `website_sizes` table.
  It holds, per auction, the size that the seller lookup found on the auction page, or nothing when the page was read and gave none.
  Only a size of at most 30 characters is stored, never the description.
  A row is deleted with the listing's last row in `website_listings`.
  Nothing else in the database changes, and the jobs and `reports.py` refuse to run on a version 9 database until it is upgraded.
- Schema version 11 (RC-35a) adds the `website_sold` table and the `page_tries` column of `website_listings`.
  `website_sold` holds one row per sold auction: the brand, title, photo address, final price with tax, number of bids, time sold in UTC, planned end, size, and when the page was read.
  It holds no seller and no buyer, and nothing ever deletes from it.
  It is a history that cannot be read again later, so keep your backups.
  `page_tries` counts the nights on which an ended or uncertain auction's page could not be used.
  An ended listing now stays in `website_listings`, invisible on the website, until the lookup has settled it, at most 30 days.
  Nothing else in the database changes, and the jobs and `reports.py` refuse to run on a version 10 database until it is upgraded.
- Schema version 12 (RC-37a) adds the `website_users`, `website_sessions`, and `website_clicks` tables for the local website's accounts.
  `website_users` holds each account's email, salted scrypt password hash, whether it is an admin, a secret random key, and when it was made.
  `website_sessions` holds one row per logged-in browser: the SHA-256 of its token, the account, and when it ends.
  `website_clicks` holds which listings a normal user has opened (RC-37c): the account, the auction ID, when it was opened, and when the click comes back.
  A click is held while the current time is before `returns_at`.
  The server writes a row when a listing is opened, a check or lookup that reads a new end time moves `returns_at` in the same transaction, and saving that an auction is over deletes its rows.
  A user's rows that came back more than a day ago are deleted when that user next opens a listing.
  Removing an account deletes its rows in the other two.
  Accounts are made with `src/website_accounts.py`, or by approving a request on the website (RC-38).
  Git ignores the database, but a backup of it does contain emails and password hashes.
  Nothing else in the database changes, and the jobs and `reports.py` refuse to run on a version 11 database until it is upgraded.
- Schema version 13 (RC-38a) adds the `website_codes` and `website_requests` tables.
  `website_codes` holds one row per ask for a 6-digit code sent by email: the SHA-256 of the browser's token, whether it is for a new account or a forgotten password, the email address, an HMAC of the code with the token as its key, the number of tries, and when it was asked.
  Neither the code nor the token is stored, and the HMAC is emptied once the code is used or replaced.
  A code works for 15 minutes and 5 wrong tries, and a row is kept 24 hours to count the asks: 5 for one address and 40 for everybody.
  `website_requests` holds a proven address with its password hash while it waits for the admin, or a declined address without one, for 30 days.
  The request is made by `create account` (RC-38d), and proving a waiting address again replaces its password hash and time but keeps its reference.
  Approving a request (RC-38c), or making an account for its address with the command, deletes its row in the same transaction.
  The website server deletes what is too old, when it starts and every hour.
  A backup can hold email addresses and password hashes from both tables.
  Nothing else in the database changes, and the jobs and `reports.py` refuse to run on a version 12 database until it is upgraded.
- To back it up safely, run `sqlite3 src/raincheck.db ".backup '<destination>'"`.
  This makes a consistent copy even if another process is writing, so store it outside the repository.
- Warning: checking out a commit from before this change (before the RC-02 merge) replaces your local database with the old committed copy without asking.
  Back it up first.
