# RainCheck

RainCheck finds fashion listings on Yahoo Auctions Japan, compares them with eBay asking prices, and emails a daily digest of new deals.
I built it to learn Python, web scraping, SQL, and AWS while finding pieces I care about, like Rick Owens Ramones.

## What it does

- Tracks items by brand, size, and include/exclude keywords.
- Builds market estimates from distinct eBay listings, with outlier filtering and a minimum sample size.
- Fetches Yahoo listings, normalizes English and Japanese keywords, and converts yen prices to dollars.
- Sends one email with verified listing photos and up to five new deals per item, skipping empty digests.
- Remembers reported listings so later runs surface new finds.

The daily job runs on AWS Lambda in `us-east-2`, scheduled for 09:00 Tokyo time.
The deployed job uses keyword matching; the Claude classifier is an offline evaluation experiment.

## How it works

```text
eBay Browse API -> distinct asking-price history -> market estimates
                                                        |
Yahoo Auctions -> keyword matching -> price comparison -> email digest
                                                        |
                                                   SQLite history
```

Python, SQLite, Requests, BeautifulSoup, and SMTP power the pipeline.
On AWS, EventBridge Scheduler invokes Lambda, S3 stores the versioned database, and SSM Parameter Store supplies credentials.
CloudWatch and AWS Budgets provide failure and cost alerts.

## Quick start

Run these commands from the repository root.

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
```

Copy `.env.example` to `.env` and fill in the Gmail app password and eBay API credentials described in the [setup guide](docs/usage.md#setup).
Keep `.env` private and out of git.

For a local trial, create a throwaway database and print the digest:

```bash
trial_dir=$(mktemp -d)
export RAINCHECK_DB_PATH="$trial_dir/trial.db"
export RAINCHECK_DRY_RUN=1
python3 src/db.py --seed
python3 src/ebay_pricing.py
python3 src/yahoo_scrape.py
```

These jobs make live network requests.
Dry run suppresses email but still writes listing history, so keep both environment variables set for the trial.
The jobs read tracked items from SQLite; `src/catalog.json` is seed input only.
See [local usage and previews](docs/usage.md) for normal operation and [item management](docs/database.md#item-management) for CLI commands.

## Watch pipeline (RC-24a, RC-24b)

The watch command reads Yahoo Auctions Japan's most-bid listings for one brand, or for every configured brand with `--all-brands`, follows additional pages when they can contain listings with bids, and prints the listings that pass every shared gate.
By default it does not send email; the flags below add the bids email (RC-24c1).
Since RC-24b2, a normal run needs a RainCheck database at the current schema version (13), and it checks that before its first Yahoo request.
It stores every successful run there: one row of funnel counts, plus a snapshot and the gate results of each listing with bids.
The `run=<id>` at the end of the funnel line names the stored run.
An existing database must be upgraded first; see [Upgrading a database to schema version 13](#upgrading-a-database-to-schema-version-13).

```bash
python3 src/watch_run.py --yahoo-brand-id 103538
```

### The bids email (RC-24c1, RC-26)

The daily bids email holds every watched brand in one list, most bids first, with the brand name on each row.
It lists every survivor of each brand's most-bid page, plus its name searches if it has any: at least one bid, not women's wear, no negative keyword, and at least the brand's minimum price if it has one.
A banned seller's listing is left out, and a trusted seller's listing needs only a bid, unless it is something nobody wants from any brand, such as socks (RC-30, D104).
A brand can also be limited to some categories and to price and bid rules.
Each row has a photo, the item type, the bid count, the price, the end time in JST, the time left when the email was made, and a link.
The type is shoes, bottoms, tops, bags, or accessories, or `unsure` when the category and the title do not settle it (RC-24c2b).
Nothing is removed because of its type.
Each listing is emailed once, whichever brand finds it, so a listing emailed at 1 bid is not emailed again when it reaches 16 bids.
A listing that several brands find has one row, which names them all (RC-28).
The subject has the Mac's local date, for example `RainCheck: 27 listings with bids - 2026-12-22`, and starts with `REVIEW PAGE MISSING SINCE <date>` while a review page failure is unacknowledged.
The footer has one line per brand that counts what it read (listings read, listings with bids, and those removed as women's, by a keyword, by the minimum price, or as unrelated), so you can compare the email with the Yahoo page yourself.
When above zero, it also counts the listings removed for a banned or unknown seller, and those that passed only because the seller is trusted.
A brand limited to categories or to price and bid rules also has those counts, and another brand's line says how many listings the strict brand's rules removed, when above zero.
A listing whose photo cannot be downloaded is still emailed, with `Photo unavailable`.
When nothing new passed, a short `nothing new with bids` email is sent, so a missing email always means that something is wrong.
When one brand cannot be checked, the email still goes out with the others, and its first line names that brand.
The daily runner then tries that brand again at the next hourly starts and sends what it finds in a second email (RC-31).
When no brand can be checked, nothing is sent and the runner tries again an hour later.
`--yahoo-brand-id` with an email flag makes an email for that brand alone, with the brand in the subject.

| Command | Stores a run | Sends | Marks as emailed |
| --- | --- | --- | --- |
| `--all-brands` | Yes, one per brand | No | No |
| `--all-brands --email` | Yes, one per brand | Yes, one email | Yes |
| `--all-brands --preview` | No | No, prints the email | No |
| `--all-brands --send-preview` | No | Yes, labeled PREVIEW | No |
| `--yahoo-brand-id 103538` | Yes | No | No |
| `--yahoo-brand-id 103538 --email` | Yes | Yes | Yes |
| `--yahoo-brand-id 103538 --preview` | No | No, prints the email | No |
| `--yahoo-brand-id 103538 --send-preview` | No | Yes, labeled PREVIEW | No |

Only the daily runner uses `--email`, so typing the plain command by hand can never send anything or use up a listing.
The three flags exclude each other and `--ack`.
A preview shows every current survivor, opens no database, writes no review page, and leaves the failure marker alone.
`--send-preview` needs `RAINCHECK_DRY_RUN` off, because a dry run would only print the email, and it is refused with exit code 1 before anything is fetched.
A listing is marked as emailed only after Gmail accepted the email.
With `RAINCHECK_DRY_RUN` on, `--email` prints the email and marks nothing.

### The config file

`config/watches.toml` holds the watch settings, and the brand ID on the command line must name a brand in it.
It watches Rick Owens (`103538`), Kapital (`106095`), Number Nine (`115256`), Undercover (`103696`), Visvim (`105731`), Vetements (`164094`), Chrome Hearts (`100710`), and Supreme (`106605`).
Chrome Hearts has many fakes, so only its men's clothing is watched, over ¥35,000 with a bid or over ¥10,000 with more than 5 bids.
Supreme gets many bids, so it is kept only at ¥25,250 or more, or over ¥20,000 with more than 20 bids.
A trusted store is the one exception to the Chrome Hearts rules: its Chrome Hearts listings need only a bid (RC-30), unless it is something nobody wants from any brand, such as socks.
The file lists the women's category IDs and negative keywords that apply to every brand, such as socks (`靴下`), and each brand's own settings: its name, its Yahoo brand ID, its own women's category IDs, its own negative keywords, an optional minimum price, an optional list of name searches, and optional type words.
Each negative keyword has an optional `unless` list of exceptions, a reason, and the date it was added.
For example, `風` (as in "-style", a lookalike) has the exceptions `風合い` (texture) and `防風` (windproof), so those titles are not removed.
`min_price_yen` is a whole number of yen; leave it out and the brand has no minimum.
Undercover's is 8000.
`[brands.<brand>.type_words]` lists model names that always mean one item type, such as `ramones` for Rick Owens shoes.
Its keys are `shoes`, `bottoms`, `tops`, `bags`, and `accessories`, each word may appear only once, and the words match like negative keywords.
Words that mean the same for every brand, such as `スニーカー`, are in `src/watch/item_type.py`.
`name_searches` is a list of texts to search for across all of Yahoo Auctions, like the search bar on its home page (RC-27, RC-28).
They find listings the seller did not tag with the brand, and listings outside the Fashion section.
Their results are added to the brand page's, each listing is kept once, and every gate checks them all.
Each brand gets its three most common spellings, even when one finds nothing extra today (D95).
Yahoo also matches similar words, so put a text in quotation marks when that finds too much: `'"KOUNTRY"'` finds 178 listings, and `KOUNTRY` finds every "country".
A listing without the brand's Yahoo tag is kept only if it is in one of the `[clothing] section_ids` and its title contains the brand's name or one of its `name_searches` (RC-29, D96).
Case, spaces, punctuation, and accents do not matter, and a listing with no category data skips the section check.
`[clothing]` is required as soon as one brand has name searches.
Use `src/brand_check.py` to choose a new brand's texts: it counts the spellings and tests which ones need quotation marks (see `.claude/skills/add-brand/SKILL.md`).
This filter is loose on purpose, so a listing that only mentions the brand can still get through; remove unwanted ones with negative keywords.
An invalid file stops the run before anything is fetched, and the error lists every problem at once.
List changes are proposed in a pull request, and nothing edits the file automatically.

### Category and price rules (RC-30)

A brand can have these optional settings; of the watched brands, only Chrome Hearts uses them:

```toml
[brands.example]
name = "Example"
yahoo_brand_id = "100000"
category_page_id = 2084237910
only_category_ids = [2084237910, 23176]
strict_everywhere = true

[[brands.example.price_bid_rules]]
price_above_yen = 35000
bids_above = 0

[[brands.example.price_bid_rules]]
price_above_yen = 10000
bids_above = 5
```

- `category_page_id` reads the brand's page inside that section instead of its Fashion page, and it must also be in `only_category_ids`.
- `only_category_ids` keeps only listings with one of these IDs in their category path, so a listing without category data is removed.
- `price_bid_rules` keeps a listing that fits at least one rule: a current price over `price_above_yen` with more than `bids_above` bids.
  Both limits are strict, the buy-now price is ignored, and a brand cannot also have `min_price_yen`.
- `strict_everywhere` holds other brands' results to this brand's rules when they have its Yahoo tag or are on its `category_page_id` section.
  The title is not used to decide this.
  It needs `only_category_ids` or `price_bid_rules`, and only one brand may set it.

### Banned and trusted sellers (RC-30)

The config has two optional seller lists, and both are empty when left out.
`[[banned_sellers]]` is one list at the top level that applies to every brand.
`[[brands.<brand>.trusted_sellers]]` belongs to one brand: that seller's listing needs only a bid there, and goes through the normal gates for every other brand.
The one exception is a brand with `strict_everywhere`: its trusted sellers also skip its rules when another brand finds their listing.
The shared `[[negative_keywords]]` still apply to a trusted seller, because they name things nobody wants from anyone, such as socks (D104).
Each entry has the same three keys:

```toml
[[banned_sellers]]
id_sha256 = "<64 lowercase hex characters>"
note = "replica seller 1"
added = 2026-12-23
```

To add a seller, run the command below, paste the seller page's address at the prompt, and copy the three printed lines under `[[banned_sellers]]` or the brand's `trusted_sellers`.
Then replace the note with one that describes the seller without naming them.

```bash
python3 src/seller_hash.py
```

Seller IDs and seller page addresses never go in the repository, because it is public; this includes commit messages, notes, and tests.
The config holds only a one-way SHA-256 hash of the ID, although someone who already has an ID can check whether it is listed.
Upper and lower case in an ID matter.
A note is at most 40 characters and cannot hold 20 or more letters and digits in a row, so a pasted ID is refused.
The config is also refused when a list repeats a seller, or a seller is both banned and trusted.

### What the gates do

Listings with zero bids are only counted, because they were never really in consideration.
Every listing with bids then goes through the brand's gates, and each gate checks every listing:

- `not_womens` fails a listing with a configured women's category ID anywhere in its category path.
  A women's-sounding category name that is not configured only logs a warning naming its ID.
- `negative_keywords` fails a listing whose title contains a shared keyword or one of the brand's own, unless every occurrence sits inside one of its exceptions.
  English keywords must match whole words, so `hexa` does not match `hexagon`, while Japanese keywords match anywhere in the title.
- `min_price` fails a listing whose current price is below the brand's `min_price_yen`, and it runs only for a brand that has one.
  A listing it fails is not marked as emailed, so it is sent on a later day if its price has reached the minimum by then.
  Prices often rise in the last hours, so an auction that passes the minimum after its last daily run is missed.
- `name_match` runs only for a brand that has name searches, and always passes a listing with the brand's Yahoo tag.
  It fails any other listing that is outside the clothing sections or does not name the brand in its title.
- `category_match` runs only for a brand with `only_category_ids`, and the brand's Yahoo tag does not get a listing past it.
- `price_bids` runs only for a brand with `price_bid_rules`.
- `item_type` runs for every brand and always passes (RC-24c2b).
  Its stored reason gives the type and where it came from, such as `shoes (title word)` or `unsure (no clue)`.
  A category that names one type answers, unless the title names another; otherwise the title must name exactly one.
- `banned_seller` runs for every brand once `banned_sellers` has an entry.
  It fails a listed seller's listing, and also a listing with no seller ID, so a change in Yahoo's data cannot switch the bans off unnoticed.
- `strict_brand` runs only when a brand has `strict_everywhere`, and then for every other brand.
  It applies the strict brand's own gates, except `item_type`, to that brand's listings, and only the strict brand's trusted sellers skip them.

For a brand with trusted sellers, a trusted seller's listing passes every gate it would have failed except `strict_brand` and the shared negative keywords, and the stored reason starts with `trusted seller, skipped: `.
A listing with no bids is still dropped, and a gate that raises an error still fails it.

A gate that raises an error does not stop the run.
It is recorded as a failed result such as `error: KeyError`, the run finishes, and the run exits with code 3.

### The review page

Every run writes an HTML page into the git-ignored `watch_review/` folder.
It shows each listing a negative keyword removed, with its photo, the keyword that matched, a link, and the title, so a keyword that removes good listings is easy to spot.
Listings removed for a banned or unknown seller are under "Removed by seller".
Listings where a gate raised an error appear on the page too.
Open the page in Chrome and use its translate option to read the titles.

When the page cannot be written, the run still finishes and prints its results.
It writes a marker file, `watch_review_missing.json`, and exits with code 3.
Every later run prints `REVIEW PAGE MISSING SINCE <date>, run --ack after checking` and exits with code 3 until you acknowledge it:

```bash
python3 src/watch_run.py --ack
```

`--ack` deletes the marker, prints what it cleared, and fetches nothing.

### Output and exit codes

Each survivor prints on its own line, followed by one funnel line that counts every stage, for example:

```
funnel brand=103538 pages=1 records=100 parsed=100 invalid=0 duplicate=0 zero_bids=86 with_bids=14 gate.not_womens.pass=12 gate.not_womens.fail=2 gate.negative_keywords.pass=14 gate.negative_keywords.fail=0 gate.item_type.pass=14 gate.item_type.fail=0 errors=0 unacked_review_failures=0 survivors=12 page_cap_reached=no run=1
```

| Code | Meaning |
| --- | --- |
| 0 | A clean run, or a successful `--ack`. |
| 1 | A real failure: the config, the brand, the database, Yahoo, or recording the run failed, and nothing is printed to stdout. With `--email`, also when the email was not sent; the run is still stored and printed. |
| 2 | A usage error. |
| 3 | The run finished, but a gate raised an error, a review page failure is still unacknowledged, with `--all-brands` some brands could not be checked, or with `--website-day` the website tables could not be updated. With `--email`, the email part succeeded. |
| 4 | Only with `--email`: the email was sent, but marking its listings as emailed failed. The runner does not retry it, and a later email can repeat those listings once. |

With `--email` the last line is `email brand=103538 new=6 already_emailed=0 no_photo=0 result=sent`, where `result` is `sent`, `nothing_new`, `dry_run`, `failed`, or `sent_not_recorded`.
With `--all-brands --email` it is `email brands=4 new=27 already_emailed=3 no_photo=0 failed_brands=0 result=sent`.
The daily runner also passes `--failed-file <path>`, where the run saves the brands it could not check, and for a retry adds `--retry`, which checks only those brands (RC-31).
It also passes `--website-day <date>`, so that what passed is saved for the local website (RC-34a).
That is the last step of the run, after the email, and a run by hand without the flag leaves the website tables alone.
If it fails, it changes nothing and prints `Error: could not update the website (<class name>)`.
Exit code 4 wins over 1, and 1 wins over 3.
The website updates its prices with `--all-brands --update-website` (RC-34c); see [Updating the prices](#updating-the-prices-rc-34c).
The command checks one Yahoo brand ID per run, or every configured brand with `--all-brands`.

## Upgrading a database to schema version 13

RC-24b2 moved the database from schema version 5 to 6 by adding three tables, `watch_runs`, `watch_run_listings`, and `watch_gate_results`.
RC-24c1 moves it from 6 to 7 by adding one more, `watch_emailed_listings`, which remembers which listings the bids email already sent.
RC-34a moves it from 7 to 8 by adding `website_listings`, `website_first_added`, and `website_state`, which hold what the local website shows.
RC-34d1 moves it from 8 to 9 by adding the `bid_count` column to `website_listings` and the `website_sellers` table, which the seller lookup fills (RC-34d2).
RC-34e2 moves it from 9 to 10 by adding the `website_sizes` table, which holds the sizes that the lookup finds on auction pages.
RC-35a moves it from 10 to 11 by adding the `website_sold` table, which keeps every sold listing, and the `page_tries` column to `website_listings`, which counts the nights on which an auction's page could not be used.
RC-37a moves it from 11 to 12 by adding `website_users`, `website_sessions`, and `website_clicks`, which hold the website's accounts and logins.
RC-38a moves it from 12 to 13 by adding `website_codes` and `website_requests`, which hold the 6-digit codes sent by email and the requests for an account.
Nothing else in the database changes.
Version 13 code refuses an older database and older code refuses version 13, so a mismatch fails loudly instead of corrupting anything.
A version 5 database reaches 13 in one run of `src/db.py`, and a version 12 database (your Mac) needs only the last step.
Since version 11 the database holds a history that cannot be read again later: Yahoo's pages of sold auctions disappear, and RainCheck opens each one only once.
So keep your backups.
Each step below is run one at a time, and you stop at the first unexpected result.

### Production

The production database is the versioned S3 object that the daily Lambda uses, in `us-east-2`.
The production upgrade runs right after the RC-24b2 merge, before any other deploy from `main`; while AWS is unavailable it waits for the account to return, and then one run on a copy applies migrations 6, 7, 8, 9, 10, 11, 12, and 13 together.
It works by redeploying the unchanged Lambda from `main`: the function's logic does not change, only `db.py` and `schema.sql` in its package differ.
The Lambda does not write the watch tables until RC-24d, and the website tables stay empty there.

- **P0.** Confirm the RC-24b2 merge is on `main`, no RC-21 keyword operation record is in a `prepared` or `dispatching` state, and the time is well away from the 09:00 `Asia/Tokyo` daily run.
  Do not run `src/live_keywords.py` between P4 and P5.
- **P1.** Download the current S3 object version into a new directory under `~/RainCheck-backups` with mode 0700, and record its `VersionId`, `ETag`, and SHA-256.
  Right after the download, make the backup read-only with `chmod 0400 <backup file>`, so a mistaken path in a later step fails with "attempt to write a readonly database" instead of changing the backup.
  Require `PRAGMA user_version` to be 5, `PRAGMA integrity_check` to be `ok`, `PRAGMA foreign_key_check` to be empty, and no table named `watch_runs`, `watch_run_listings`, `watch_gate_results`, `watch_emailed_listings`, `website_listings`, `website_first_added`, `website_state`, `website_sellers`, `website_sizes`, `website_sold`, `website_users`, `website_sessions`, `website_clicks`, `website_codes`, or `website_requests`.
  Record the row counts of `brands`, `items`, `item_keywords`, `listings`, `listing_matches`, and `ebay_listing_prices`.
  This file is the backup and is never modified.
- **P2.** Copy the backup to a separate working file.
  A copy of the read-only backup is read-only too, so make the working file writable with `chmod 0600 <working file>`; the backup stays read-only.
  Then run `RAINCHECK_DB_PATH=<working file> .venv/bin/python src/db.py` from the merged `main`, without `--seed`.
  It prints `Migrated database at <working file> from schema version 5 to 13.`, followed by `Database initialized at <path>.`
  If it prints only `Database initialized at <path>.` and no `Migrated database ...` line, the path was wrong and a new empty database was created; stop.
- **P3.** On the working file, require `user_version` 13, `integrity_check` `ok`, an empty `foreign_key_check`, and unchanged row counts.
  Require every row of the six old tables to equal the backup's, and all four watch tables, all six website tables, the three account tables, and `website_codes` and `website_requests` to be present and empty.
  Then run `RAINCHECK_DB_PATH=<working file> .venv/bin/python src/reports.py doctor` as a read-only smoke test.
  Doctor exits 0 with no error findings and exits 3 with at least one; its findings describe the existing deal data, not the migration, so an exit 3 alone is not a reason to stop.
  The checks above decide whether the migration succeeded; only an `Error:` line with exit 1 means doctor could not read the working file, so stop.
- **P4.** Build and deploy the version 13 release from `main` through the reviewed change set procedure in [AWS operations](docs/aws-operations.md).
  From here until the next step finishes, a daily run fails at the schema check without changing S3, which is safe and raises the existing error alarm.
- **P5.** Upload the working file with SSE-S3 and `If-Match` set to the `ETag` from P1, record the new `VersionId`, and download that exact version.
  Repeat the version, integrity, and foreign key checks of P3 on the downloaded bytes.
  A `412 Precondition Failed` means something wrote the object after P1; stop and restart from P1.
- **P6.** After the next daily run, confirm it succeeded, the deal tables changed only as a normal run changes them, and the watch and website tables are still empty.
  Keep the P1 backup at least until then.

### A local database

This covers `src/raincheck.db`, or whichever file you point `RAINCHECK_DB_PATH` at for local watch runs.
Your Mac was upgraded to version 13 on 2026-12-25 with these steps; they stay here for any other database.
Do them once, and not between 18:30 (19:30 in summer) and the end of that day's check and its lookup.
The hourly runner and the website both use the main checkout, so pulling the new code first would make every start of the runner fail its database check and send an email, and the website could not read the listings.
Run these in order:

1. Stop the runner: `.venv/bin/python src/local_runner.py uninstall`.
   Stop the website too, if it is installed: `.venv/bin/python src/website_server.py uninstall`.
2. Pull `main`.
3. Upgrade the database with steps L1 to L4 below, from version 12 to 13 (L1 requires version 12 on the backup and neither of the two new tables).
4. See the email, start the runner and the website again, and log in; the commands are given after L4.

- **L1.** With no job running, make a SQLite online backup with `sqlite3 <db> ".backup <file>"` into a new 0700 directory under `~/RainCheck-backups`.
  Keep every local job stopped from this step until L4 is done.
  Right after the backup, make it read-only with `chmod 0400 <backup file>`, so a mistaken path in a later step fails instead of changing the backup.
  The backup holds the website's emails and password hashes, and a backup made from version 13 on can also hold waiting requests and their password hashes, so keep it private.
  Require the checks of P1 on the backup: the version (12 on your Mac), integrity, foreign keys, and row counts.
  A version 12 database already has `watch_runs`, `watch_run_listings`, `watch_gate_results`, `watch_emailed_listings`, `website_listings`, `website_first_added`, `website_state`, `website_sellers`, `website_sizes`, `website_sold`, `website_users`, `website_sessions`, and `website_clicks`, so record their row counts too; only `website_codes` and `website_requests` must be missing.
  A version 11 database has no `website_users`, `website_sessions`, or `website_clicks` yet, a version 10 database has no `website_sold` either, and a version 9 database has no `website_sizes`.
- **L2.** Copy the backup to a working file, and make the working file writable with `chmod 0600 <working file>` before migrating, because the copy inherits the read-only mode.
  Then migrate it as in P2; on a version 12 file it prints `from schema version 12 to 13.`
  On a version 11 file it prints `from schema version 11 to 13.`, and likewise for versions 10 and 9.
- **L3.** Apply the checks of P3 to the working file, with one difference for a version 12 database.
  Its `watch_runs`, `watch_run_listings`, `watch_gate_results`, `watch_emailed_listings`, `website_listings`, `website_first_added`, `website_state`, `website_sellers`, `website_sizes`, `website_sold`, `website_users`, `website_sessions`, and `website_clicks` tables hold your stored runs, emailed marks, website rows, seller names, sizes, sales, and accounts, so they must not be empty: require the same row counts as in L1 and every old value to equal the backup's.
  `website_sellers`, `website_sizes`, `website_sold`, `website_sessions`, and `website_clicks` can be empty if nothing has been stored in them; their row counts still have to match L1.
  The new `website_codes` and `website_requests` tables must be present and empty.
  On a version 11 file, the three account tables are new and empty too; on a version 10 file, so is `website_sold`, and the new `page_tries` column of `website_listings` is 0 on every row; on a version 9 file, so is `website_sizes`.
- **L4.** Confirm there is no `<db>-journal` or `<db>-wal` file next to the database, because a leftover one would be applied to the wrong file.
  Replace the database file with the working file, then run `watch_run.py` once and confirm a funnel line ending `run=<id>` (`run=1` for a new file).
  Only then may the local jobs run again.

After L4, on your Mac:

- See the email with `.venv/bin/python src/watch_run.py --yahoo-brand-id 103538 --preview`.
- Start the runner again with `.venv/bin/python src/local_runner.py install`.
- If you stopped the website, start it again with `.venv/bin/python src/website_server.py install`.
- Log in; your admin account and its sessions are still there.
  A database that came from version 11 or older has no account yet, so make one with `.venv/bin/python src/website_accounts.py add <email> --admin`; it asks for the password twice.
  Without an account every login is wrong (see [Accounts and logging in](#accounts-and-logging-in-rc-37a)).

A brand new local database needs no upgrade, because `python3 src/db.py --seed` creates version 13 directly.
After an upgrade from version 6 or older, the first scheduled email carries every current survivor, because `watch_emailed_listings` is new and empty.
If that day's watch job already has a stamp, that email comes the next day, unless you delete the stamp as described in "Running a job again".
An upgrade from version 9, 10, 11, or 12 does not change the email.

The way back from version 13 is the [rollback in the RC-38 spec](docs/specs/RC-38-create-account-and-forgot-password.md#rollback), which drops the two new tables and so loses only open codes and undecided requests.
Do not restore the backup from L1 for this, because that would also lose the sales, watch runs, and emailed marks stored since.

## Running daily on your Mac (RC-25)

While the AWS account is unavailable, `src/local_runner.py` runs the daily jobs on your Mac, started by macOS launchd.
Each day it runs, in this order, the eBay price refresh, the Yahoo deal email, and the watch pipeline for every brand in `config/watches.toml`.
The `watch` job checks every brand and sends one bids email with all of them, so `watch` in `RAINCHECK_LOCAL_JOBS` is what makes it arrive; your `.env` should say `RAINCHECK_LOCAL_JOBS=ebay,watch`, which leaves the old deal email off.
A failure in one job never stops the next one.
The deal job and the watch job exit with code 4 when they fail after the email was sent, so the runner knows never to send that email again.

### When it runs

The day's run opens at 09:00 JST, the old Lambda time.
Japan has no daylight saving time, so on your Mac that is 19:00 EST in winter and 20:00 EDT in summer.
The window closes at your Mac's local midnight.
If the Mac was off or asleep when the window opened, the run starts as soon as the Mac is back on, as long as that is before midnight.
There is no catch-up for a missed evening: if the Mac is off from the opening time until midnight, that day has no run, and the next morning does not make it up.
A job that fails is retried every hour on the hour until it succeeds or the window closes, which gives a failing job at most 5 attempts in winter and 4 in summer.
Every failed attempt sends you an email, except a failed retry of single brands, which is described below.
A brand added to the config after the day's email was sent is first checked the next day.
A watch run that finishes with errors (exit code 3) counts as done for the day, so its email is never sent twice, but you are still emailed about the problem.
If some brands could not be checked, the next hourly start checks only those brands again (RC-31).
The first email says "RainCheck will try again within the next hours.", and what a retry finds comes in a second email whose subject starts with `RainCheck RETRY:` and names the brands.
A retry that finds nothing new still sends a short email, and a listing that was already emailed is never repeated.
A brand gets at most 3 retries, one per start (hourly, or at login) and fewer when midnight comes first.
Then RainCheck gives up for the day and sends one problem email that names the missed brands.
A gate error or a review page failure is not retried, because it is not a connection problem.
If every brand fails, nothing was sent, so the whole watch run is repeated with a normal subject.
A watch run whose email was sent but not marked (exit code 4) is also done for the day; a later email can repeat those listings once, and the notice says so.
A watch run whose email Gmail refused exits 1 and is retried at the next start, which fetches the page again and sends the listings still on it.
Two runs never overlap: a second runner sees the lock and exits quietly.
A job that reads Yahoo (the deal job, the watch job, or a retry) also waits while the website is updating its prices, at most 10 minutes for each job, and then goes ahead (RC-34c).
Stopping the runner (Ctrl-C, closing its terminal, logout, shutdown, `install`, or `uninstall`) stops the job it is running, so a half-finished run does not leave a job behind.
The one exception: a stop that lands after Gmail accepted the digest (or a bids email) but before the job finished can lead to a second digest, or a repeated bids email, at the next start.
A job that was already finishing with a complete result is still marked done.
Before the deal job and the watch job start, the runner also sets aside a small reserve file next to its stamp, so that a full disk cannot stop the stamp from being saved.
If that file cannot be written, the job does not start and you are emailed.

### One-time setup

1. Move the checkout out of `~/Desktop`.
   macOS keeps `~/Desktop`, `~/Documents`, and `~/Downloads` private from background jobs, so a launchd job could not even read its own code there.
   `install` refuses to run from those folders (and from iCloud Drive) until you do this step.
   For example:

   ```bash
   mkdir -p ~/Developer
   mv ~/Desktop/RainCheck-main ~/Developer/RainCheck
   cd ~/Developer/RainCheck
   ```

   The `.env` file moves with the checkout.
2. Rebuild the virtual environment, because its paths still point at the old location:

   ```bash
   rm -rf .venv
   python3 -m venv .venv
   .venv/bin/python -m pip install -r requirements.txt
   ```

3. Fill in `.env` (copy `.env.example`) with the Gmail and eBay keys.
4. Create the local database.
   It is a fresh schema version 13 database and is never uploaded to the AWS copy:

   ```bash
   .venv/bin/python src/db.py --seed
   ```

   The first deal digest from a new database can be larger than a normal day's, because every current matching listing counts as new.
5. Install the agent from the virtual environment, so the jobs use its packages:

   ```bash
   .venv/bin/python src/local_runner.py install
   ```

   If today's window is already open, the first run starts right away.

   Running `install` again replaces the installed copy, for example after you move the checkout or change the virtual environment.
   `install` and `uninstall` stop a run in progress, and the next hourly start picks up what is left.
   If `install` says `launchctl bootstrap` failed, wait a few seconds and run `install` again.

### Everyday commands

```bash
.venv/bin/python src/local_runner.py status      # today's window and each job: pending, done, or not selected
.venv/bin/python src/local_runner.py run --now   # run pending jobs now, even before the window opens
.venv/bin/python src/local_runner.py uninstall   # remove the agent (stamps and logs stay)
```

Plain `run`, without `--now`, is what launchd starts every hour; before the window opens it does nothing.
A job that finishes under `run --now` counts as done for that local day, so running it in the morning means that evening's scheduled run skips that job.
In a terminal, `run` shows only the runner's own progress lines.
Each job's full output goes to `runner.log`, which you can follow with:

```bash
tail -f ~/Library/Logs/RainCheck/runner.log
```

### Where things are stored

- `STATE_DIR` is `~/Library/Application Support/RainCheck/`, or `RAINCHECK_STATE_DIR` if set.
  It holds two lock files (`runner.lock`, and `yahoo.lock` for whoever is reading Yahoo) and one small stamp file per job per day in `stamps/`, such as `2026-12-20.deals.json`.
  A stamp's existence means that job is complete for that day.
  On a day with a failed brand it also holds `<date>.watch-failed.json` (the brands still waiting), `<date>.watch-retry-count.json` (the retries used), and, once no brand is waiting or RainCheck gave up, the stamp `<date>.watch-retry.json`.
- `LOG_DIR` is `~/Library/Logs/RainCheck/`, or `RAINCHECK_LOG_DIR` if set.
  `runner.log` holds the runner's lines and every job's output, and `launchd.log` holds anything launchd captured before the runner started, such as an import error.
  RainCheck never deletes or truncates either file; they grow by roughly 7 to 18 MB a year.

### Running a job again

To rerun a job that is already done today, delete its stamp and run again:

```bash
rm "$HOME/Library/Application Support/RainCheck/stamps/2026-12-20.watch.json"
.venv/bin/python src/local_runner.py run --now
```

Only the job without a stamp runs.
A new watch run also clears that day's retry files, so its failed brands get up to 3 retries of their own.
Be careful with the deal job: deleting `<date>.deals.json` lets the next run email the deals again.
Deleting a watch stamp is safe after a normal run: the next run emails only the listings not yet marked as emailed.
The exception is a stamp that says `sent_then_failed` (exit code 4): its listings were emailed but not marked, so the next run emails them again.

### When AWS returns

The Lambda's daily schedule restarts on its own when the account is reinstated, and it would email the old deal digest again.
The old deal email stays off (D76).
Do these steps in order:

1. First, turn off the `DailySchedule` schedule in the AWS console (Amazon EventBridge Scheduler, Region `us-east-2`).
2. Before the next deployment, change its `State` in `template.yaml` to `DISABLED` in its own small pull request, because a deployment of today's template turns it on again.
3. Leave `RAINCHECK_LOCAL_JOBS=ebay,watch` on the Mac, so the bids email keeps coming from the local runner.

If a 09:00 JST run comes before step 1, one old deal email can still arrive.
With the schedule off, the Lambda also stops collecting eBay prices; the Mac's `ebay` job keeps collecting them in the local database.
The Lambda has no watch code until RC-24d, so the bids email cannot be sent twice.
When RC-24d moves the watch run to AWS, the production `watch_emailed_listings` table will be empty, so that spec must stop the local watch job and decide how to carry the emailed IDs over, never by uploading the local database.

`RAINCHECK_LOCAL_JOBS` is a comma-separated list of `ebay`, `deals`, and `watch`; unset or empty means all three.
A name that does not exist is reported by email and nothing runs until you fix it.

## The website on your Mac (RC-34b)

A bare page of every listing that passed the checks and is still open for bidding: its photo, short title, size, price, number of bids, countdown, and seller.
A menu named `order` at the top sorts the page (RC-34d1):

| Choice | First |
| --- | --- |
| `most wanted` | High in both price and bids, ranked against the others on the page |
| `ending soonest` | The end that comes first; this is the order until you pick another |
| `highest price` | The highest |
| `lowest price` | The lowest |
| `most bids` | The most |
| `fewest bids` | The fewest |

Equal listings are ordered by ending soonest, and in the three orders that use bids, a listing with unknown bids comes last.
The menu only reorders what is already on the page, so it asks Yahoo for nothing, and your browser remembers the choice.
Only this Mac can open it, and every page needs a login (RC-37a), except the pages of `create account` and `forgot password`.
The picture in the browser tab is `src/watch/tab_picture.png` (D137).
The header of the open and sold pages is the drawing `src/watch/header.png`, then the tab's picture, which opens a TikTok page (D140); its sizes and link are in `HEADER` in `src/watch/website.py`.
The hand that shows a normal user's clicks is `src/watch/hand3.png` to `hand0.png`, and its size is `HAND_HEIGHT` in `src/watch/hand.py` (D138).
After the login it shows the stored listings at once, and opening the page starts a price update.
Every word on this page and on the page of sold listings is lowercase (D124); holding the pointer over a title shows the seller's own letters.
Holding the pointer over a price shows when it was read.

A photo may carry one box in its top right corner:

- `new`: the listing was first added by the latest daily check, one of its retries, or a price update after it.
  The very first check gives no `new` boxes, because everything would have one.
- `uncertain`: the latest good read of its brand did not find the listing, and its end time has not come.

When a countdown reaches zero it says `May have ended`, because a late bid can move the end, and the listing leaves the page 15 minutes later.
It stays in the database until the nightly lookup has learned how it ended (see "Sold listings").
The `sold` link at the right end of the menu's line opens the page of what sold (RC-35b).

### Accounts and logging in (RC-37a)

The website opens on a white page with two fields, `email` and `password`.
No listing, price, or photo is sent before a correct login.
After a correct login the fields fade out, the screen is white for a moment, and the listings fade in once the first photos are there (RC-37b), at most 3 seconds after the page began to load.
Opening or reloading the page while logged in shows the listings at once, and nothing fades with JavaScript off or reduced motion on.
A person can ask for a normal account on the website, which you approve or decline (RC-38; see [Requests for an account](#requests-for-an-account-rc-38)).
You can also make and change accounts on the Mac, from the main checkout:

```bash
.venv/bin/python src/website_accounts.py add user@example.com --admin
.venv/bin/python src/website_accounts.py add friend@example.com
.venv/bin/python src/website_accounts.py password user@example.com
.venv/bin/python src/website_accounts.py remove user@example.com
```

`add` and `password` ask for the password twice, without showing it, and there is no option for it, so it never reaches the shell's history.
A password has 12 to 200 characters.
An email needs an `@`, and is stored in lowercase.
`password` also logs that account out of every browser, including a login with the old password that is still being checked, and `remove` deletes it.
Both also end every open code of that address.
`add` with `--admin` makes an account that sees everything, and `add` without it makes a normal account, which can have 3 listings open at a time (RC-37c).

A normal user who forgot the password sets a new one on the website (RC-38b).
After a wrong password the login page shows the link `forgot password`, also after `too many tries`.

1. Type the email and press `send code`.
2. Type the 6 digits from the email, and the new password twice, in the same browser, within 15 minutes.
3. Press `change password`, and log in with the new password.
   After 10 wrong logins, every login still has to wait for up to 15 minutes, also with the new password.

The change logs that account out of every browser, and its owner gets an email about it.
A code has 5 tries, one address gets at most 5 codes in 24 hours, and everybody together 40.
The page answers the same for every address, so it does not tell who has an account.
It needs `SENDER_EMAIL` and `SENDER_PASSWORD` in `.env`; without them, or in a dry run, it says that emails cannot be sent.
After changing them, run `.venv/bin/python src/website_server.py install` again.
An admin account cannot be reset this way: the email only says to run the command `password` above on the Mac.

#### Requests for an account (RC-38)

The login page always shows the link `create account` under the two fields (RC-38d).
A person asks for an account like this:

1. Press `create account`, type the email, and press `send code`.
2. Type the 6 digits from the email, and a password of 12 to 200 characters twice, in the same browser, within 15 minutes.
3. Press `create account`.
   The page says `your request is waiting for approval. you get an email with the answer.`
   Nobody is logged in, and there is no account until you approve.

You then get the email `raincheck: somebody asks for an account`, at the address that the daily email goes to.
It names the address that asks, and `http://127.0.0.1:8734/requests`, which opens on this Mac only.
Proving a waiting address a second time replaces its password, starts the 30 days again, and sends you nothing.

The page after `send code` is the same for every address, but the email is not:

| The address | What it gets |
| --- | --- |
| Has no account, or is waiting | The code |
| Has an account | An email that says so, without a code |
| Was declined less than 30 days ago | Nothing |

The limits are those of `forgot password`, and count both together: at most 5 codes for one address in 24 hours, and everybody together 40.
It needs the same email settings as `forgot password`.

Only the admin can answer a request, on the website.

1. Log in as the admin.
   While somebody waits, the page of open listings says `1 request` or `2 requests` below the menu.
   The page is also at <http://127.0.0.1:8734/requests>.
2. Each request shows the email address, the day it was asked (this Mac's local date), and two buttons, the oldest first.
3. Press `approve` or `decline`.
   Neither asks again.

`approve` makes a normal account, with the password that the person chose and the limit of 3, and emails them.
`decline` deletes their password hash at once, keeps the address for 30 days so that it cannot ask again, and emails them.
A request that nobody answers is over after 30 days.
While it waits, the right password on the login page gives `your account is waiting for approval.`
For a normal account `/requests` does not exist, and their pages never say that somebody waits.

The command above undoes either answer: `remove` deletes an approved account, and `add` makes an account for a declined address.
`add` also answers a waiting request, with the password typed at the Mac.
`add` sends no email, and the password that the person chose does not work then, so tell them the new one, or that they can use `forgot password`.
Answering works without the email settings too; the person then gets no email, but an approved one can simply log in.

A login lasts 30 days in that browser, whether you visit or not.
`log out` is below the last listing.
After 10 wrong logins within 15 minutes, every login is refused until fewer than 10 are younger than that, also a correct one; browsers that are logged in are not affected, and restarting the server clears the count.

### Normal accounts and the 3 clicks (RC-37c)

A normal account sees every listing, but can have only 3 of them open at a time.

- Clicking a photo or a seller opens Yahoo in a new tab and spends one click on that listing.
  The listing then says `opened`, and opening it again, also its seller, costs nothing.
- A click comes back when the auction ends: 15 minutes after its end time, and it moves when a check finds a new end time.
  A listing without an end time gives it back 7 days after the check that read it, and no click is held longer than 30 days from that check.
  When no check has read the listing for that long, for example because the Mac was off, the 7 or 30 days count from the opening.
  When the nightly lookup finds that an auction is over, its click comes back at once.
- With all 3 held, the page says `0 clicks. one comes back when an auction you opened ends.`
- Before a listing is opened, the seller's name shows as its first 3 characters and 8 asterisks, and the seller's full title is not shown.
  A listing without a short title reads `untitled`.
- A normal account's page holds no Yahoo address, auction ID, or seller ID.
  Each listing is named by a reference that only our server can turn back into the auction.

This limits what one account can open through the website.
It does not stop a person from finding the same auction on Yahoo by hand, from its photo and price.

The admin account has no limit, and its page keeps its plain links.

**Privacy.**
Emails and password hashes are only in the local database and its backups.
A password is stored only as a salted scrypt hash, and a login only as the SHA-256 of a random token, which the browser keeps in a cookie.
The website's log says only `login ok`, `login wrong`, or `login refused` about logins, and never who opened which listing.
About a forgotten password it says only `code asked`, `code refused`, `code wrong`, and `password changed`, about requests only `account approved` and `account declined`, and about emails `email sent` or `email not sent`.
If the database could not be used, it says `could not store a code`, `could not change a password`, `could not read the requests`, or `could not decide a request`, with the kind of error and nothing else.
The [AWS upload steps](docs/aws-operations.md) empty the account tables in the copy that is uploaded.

### Seller names and reviews (RC-34d2)

Under each listing are the seller's username, then the number of reviews and the score, such as `(1,250) 99.8%`.
Both lines link to the seller's Yahoo page.
A long username is cut with `…`, and holding the pointer over it shows the whole name.
A seller who has not been looked up shows only the score, as do flea market listings.
Yahoo masks the name of a seller without a nickname on every page, so that seller stays as `abc********`.

Names appear after the next daily check.
An open page shows them after a reload or after its next price update.

The daily runner starts `src/seller_lookup.py` after the watch job, only when the day's email left, no brand waits for a retry, and `RAINCHECK_DRY_RUN` is off.
It also asks Yahoo for nothing if a brand failed in the latest read, if the daily check is due, or while something else is reading Yahoo.
So there is no lookup on a day that gives a brand up, and a run of `watch_run.py` by hand starts none.

- It opens auction pages 5 seconds apart, at most 60 a night, and starts none after 10 minutes, so many pages take several nights.
- First come the `uncertain` listings, the one ending soonest first.
- Then come the open listings whose title gives no size and whose page was not read yet, again the one ending soonest first.
- Then come the ended listings, the one that ended first ahead.
- Then come sellers who are due and are not covered by those pages: new sellers, then those read at least 6.5 days ago.
- Last come `uncertain` and ended listings whose page could not be used on an earlier night, the one that ended first ahead.
- One page answers everything: it says whether the auction sold, and gives the size and the seller's name, so none of them costs a second page.
- A page that is gone, is about another auction, or lacks what was needed from it (the expected seller, or how the auction stands) is skipped, and the third such page in a row ends the lookup.
- Any other error ends it at once, with no second try.
- An error also counts one failed try for an `uncertain` or ended listing's page, also when the connection failed.
  So such a page that always answers with an error goes last from the next night, and is given up after 3 tries.
- A page opened only for a size or a seller counts no try, so one that always answers with an error ends each night's lookup there until its listing ends.
- The next price update waits 30 minutes after a lookup, or one hour if Yahoo's answers ended it.

A seller is forgotten when their last listing leaves the database, and so is a size.
A failed lookup sends no email and changes nothing else; it is only in `runner.log`, between `start sellers` and `end sellers`, with a last line such as `sellers read=48 skipped=1 left=0 sizes=9 sold=24 result=ok`.
`read`, `skipped`, and `left` count pages, `sizes` counts the pages of that night that gave a size, and `sold` counts the sales stored that night.
The result is `ok`, `stopped` (60 pages or 10 minutes), `yahoo_error`, `busy`, `not_ready`, or `failed` (the database or `yahoo.lock`).

### Sold listings (RC-35)

Every listing of the website that ends with a sale is stored with its final price and the time it sold.
They have a page of their own, http://127.0.0.1:8734/sold, which the `sold` link on the normal page opens (RC-35b).
Its `open` link, in the same place, leads back, which loads the normal page again and so may start a price update.

- It shows 100 sales at a time, the latest first, with `newer` and `older` when there are more.
- It has the same `order` menu, with `recently sold` where `ending soonest` stands.
  An order covers every sale of the chosen brand and not only the 100 on the screen, so choosing one loads the page again from its first 100.
  The order is in the address, so reload, back, and bookmarks keep it; it is not remembered for the next visit.
- The brands at the top filter the page to one brand: each brand with a sale is listed with its number of sales, and `all` has the total.
  Each choice has its own address, so it can be bookmarked.
- Each listing shows its photo with a `sold` box, the short title, the size, the final price, the number of bids, and the date it sold on this Mac's calendar.
  Holding the pointer over the date shows the time.
- The photo opens the auction on Yahoo, which may be gone one day.
  Yahoo can also take down old photos, which then show `Photo unavailable`; the rest of the listing stays.
- A brand that has left the config keeps its sales, with the brand's name as their title.
- Opening the page changes nothing, starts no price update, and asks Yahoo for no auction data; your browser loads the photos from Yahoo.

The nightly lookup learns this from the auction's own page.
A listing is sold when the page says that the auction is closed and lists a highest bidder, which is when Yahoo shows its `SOLD` banner, also if it ended early by "buy it now".
A cancelled auction is never a sale.
The final price is the one with tax, when the page has one.
It does not include shipping.

| The page says | What happens |
| --- | --- |
| Closed with a highest bidder | The sale is stored, and the listing leaves the website |
| Closed without a highest bidder and without bids, or cancelled | The listing leaves, and nothing is stored |
| Open | Nothing changes, and an ended listing is read again the next night |
| Gone, about another auction, or something that RainCheck does not know | Nothing changes, except that one failed try is counted |

A page is given up after 3 failed tries.
An error that ends the lookup, such as an error 500 or a timeout, counts a try for its page too, and so does a failed connection.
An ended listing waits at most 30 days, for example when the Mac was off.
Flea market pages do not say how a sale ended, so those listings leave 15 minutes after their end as before.

A sale keeps the title, the photo's address, the price, the number of bids, the time it sold, the planned end, and the size.
It keeps no seller and no buyer.
The stored sales are never cleaned up, and they cannot be read again from Yahoo, so keep your backups of the database.

### Short titles and sizes (RC-34e)

Under each photo is a short English title, such as `Visvim Purser Deck Jacket`, and on the next line its size, such as `Size 5`.
Holding the pointer over the title shows the seller's full title.
Word rules on your Mac make both, with no model or paid service.
The title, and a size that the title gives, are worked out from the stored title each time the page is drawn.

A title is the brand, `x` and a partner such as `Nike`, the product words with the type, and the season.
English words are kept as the seller wrote them; without any, up to three Japanese words from our list are translated.
When a title cannot be shortened safely, for example because it names several kinds of item or another brand, it is only the brand and the type, such as `Supreme Jacket`, or the brand alone.
The rules shorten what a seller wrote and cannot tell whether it is true.

The size is the one the seller wrote, never converted.
The first source that gives one wins: the title, then the auction page's description, Yahoo's size field, the category, and for a bag its measurements, such as `58 x 32 x 20 cm`.
A description is read strictly: two different sizes in it, as in a size chart, give none, and the size of a model, a mannequin, a parcel, or another listing is never read, nor is an estimate such as `参考サイズ`.
Centimeters are a size only for shoes, or when the title's type is unclear.
A page that was read without finding a size never replaces a size stored earlier.
The description is never stored; only the size is taken from it.
A wrong size is worse than none, so a number of a measurement, a model, a feature, or a count is not read.
A number on its own counts only where it stands as a size, such as at the end or before the brand, a color, or `メンズ`.
`Size unknown` means that no source gave one, or that the page has not been opened yet; bags, accessories, and objects then have no size line.
A size from a page appears after the daily check, so a listing first found by a daytime price update waits for that evening.
A title is cut with `…` after 4 lines.

**To change a word,** name the listing and the title you expected.
The words are lists in `src/watch/title_words.py`: filler, colors, types, translations, partners, other brands, extra brand spellings, tidied spellings, and the words that may or may not follow a size.
Brand names and their usual spellings come from `config/watches.toml`, so a new brand works at once.
These lists never remove a listing, so they are not skip lists, but they still change only through a pull request that you merge, and it shows each changed title before and after.
The website restarts by itself after you pull the change.

### Updating the prices (RC-34c)

Opening or reloading the page starts an update when one is allowed.
Going back to a tab that is already open starts none, and neither does a visit from a link on another website.
A bar above the listings moves one step for each brand, and a second tab or a reload joins the running update.
When it ends, prices, bids, boxes, and listings change in place in the order you chose, and the listing at the top of your window stays where it is.

An update reads the same lists as the daily check, with the same gates, so it can also add listings.
It sends no email, marks nothing as emailed, stores no run, and writes no review page or daily stamp, so what it finds still comes in the next email.

It asks Yahoo for nothing:

- before the first daily check has filled the tables
- for 30 minutes after any finished read, also the daily check
- for one hour after an error from Yahoo (an HTTP error, a timeout, a cut-off connection, or a page that cannot be read), after a daily check with a failed brand, or after an update that crashed
- for one minute when the Mac could not connect before any brand was done
- from 18:30 on a winter evening (19:30 in summer), which is 30 minutes before the daily run opens, until that day's watch job is done and no retry waits
- while the runner or another update is reading Yahoo

An update stops at the first error without trying the other brands.
It also reads no further brand after 20 minutes, or once 18:30 has come.

The line at the top says:

| Line | Meaning |
| --- | --- |
| `updating prices...` | An update is running. |
| nothing | The last read worked. |
| `prices not updated` | Yahoo gave an error before any brand was done, or a daily check could read no brand. |
| `some prices not updated` | Some brands were updated and others were not. |
| `no connection` | The Mac could not connect. |
| `waiting for the daily check` | It is after 18:30, and the daily check or its retry is not done. |

A failure line stays, also after a reload, until an update or a daily check in which every brand worked.
If the daily job is not selected in `RAINCHECK_LOCAL_JOBS`, or the runner is uninstalled, the check is never done, so there are no updates from 18:30 to midnight.
While `RAINCHECK_DRY_RUN` is on, there are no updates at all; after changing it in `.env`, run `install` again.

### Install and open

From the main checkout, with the virtual environment of the one-time setup above:

```bash
.venv/bin/python src/website_server.py install
```

Then bookmark <http://127.0.0.1:8734/>.
Make your account first, or no login works (see "Accounts and logging in").
The server starts at every login, and launchd starts it again whenever it stops.
After you pull new code, it notices the changed Python files within 10 seconds, stops, and launchd starts the new code.
A change to `.env` is not noticed, so run `install` again after one.

To remove it:

```bash
.venv/bin/python src/website_server.py uninstall
```

### When it does not work

The log is `website.log` in `~/Library/Logs/RainCheck/` (or `RAINCHECK_LOG_DIR`), with starts, stops, errors, and each update's result, and never a seller ID, title, or address.
It also has `email sent`, `email not sent`, and `cleanup failed`, when old codes and requests could not be deleted; the next hour tries again.
An update leaves two lines, `update started` and, for example, `update ended: result=ok, 8 of 8 brands, exit 0`.
The result is one of these:

- `ok`: every brand was read.
- `stopped`: the 20-minute limit or 18:30 came first.
- `yahoo_error` or `no_connection`: reading a brand failed.
- `failed`: the database or `yahoo.lock` could not be used.
- `busy` or `too_soon`: nothing was asked, because the runner or another update was reading, or a waiting rule applied.
- `none`: the update ended without saying, for example because it was stopped with the server, or ended after 30 minutes because it hung.

`stopping the running update` means the server was stopped while one ran.
The brands it had already saved stay.
`website-launchd.log` beside it holds anything printed before the server could log, such as an import error.
If the page says `The listings could not be read.`, the database is missing, locked, or at another schema version; see [Upgrading a database to schema version 13](#upgrading-a-database-to-schema-version-13).
If the page does not open at all, port 8734 may be taken by another program: the log says so, and launchd keeps trying.

## Running tests

The suite runs offline, blocks network access, and uses throwaway databases and fake email delivery.

```bash
python3 -m pip install -r requirements-dev.txt
python3 -m pytest
```

## Project structure

```text
src/
  db.py, schema.sql                 # database access, migrations, and seeding
  ebay_pricing.py, matching.py      # market estimates and shared keyword matching
  yahoo_scrape.py                   # listing acquisition and deal selection
  digest.py, listing_images.py,
  sendemail.py                     # digest construction, photos, and delivery
  setup.py, live_keywords.py        # local item and production keyword management
  reports.py, sql/                  # read-only SQL reports and data-quality checks
  eval_matching.py                 # offline keyword and Claude evaluation
  lambda_handler.py                # scheduled AWS entry point
  local_runner.py                  # local daily runner started by macOS launchd
  website_server.py                # local website of everything still open, also kept running by launchd
  website_accounts.py              # the website's accounts: password hashes and the command
  website_mail.py                  # the website's emails, sent by a background thread
  seller_lookup.py                 # sales, sizes, and sellers from auction pages, after the daily email
  watch/                           # watch pipeline rules, including the website's rows and page
  state_files.py                   # small JSON files the runner and its jobs keep
                                   # (the locks, including yahoo.lock, are in local_runner.py)
tests/                             # offline regression suite and fixtures
docs/                              # user guides, operations, backlog, and specs
eval/listing_match/                 # evaluation formats and labeling guide
template.yaml, Makefile             # AWS infrastructure and Lambda packaging
```

## Documentation

| Guide | What you will find |
| --- | --- |
| [Local setup and usage](docs/usage.md) | Credentials, jobs, pricing rules, email previews, retries, and environment variables |
| [Database and item management](docs/database.md) | Item CLI, catalog ownership, backups, and schema upgrades |
| [Reports and SQL](docs/reports.md) | Deal reports, eBay trends, data-quality checks, and query files |
| [Listing recognition evaluation](docs/evaluation.md) | Keyword versus Claude evaluation, spend controls, and saved predictions |
| [AWS operations](docs/aws-operations.md) | Live keywords, deployment, recovery, alerts, and rollback |
| [Backlog](docs/BACKLOG.md) and [feature specs](docs/specs/) | Planned work, design decisions, and acceptance criteria |
