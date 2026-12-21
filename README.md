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

The watch command reads Yahoo Auctions Japan's most-bid listings for one brand, follows additional pages when they can contain listings with bids, and prints the listings that pass every shared gate.
It does not send email.
Since RC-24b2, a normal run needs a RainCheck database at schema version 6, and it checks that before its first Yahoo request.
It stores every successful run there: one row of funnel counts, plus a snapshot and the gate results of each listing with bids.
The `run=<id>` at the end of the funnel line names the stored run.
An existing database must be upgraded first; see [Upgrading a database to schema version 6](#upgrading-a-database-to-schema-version-6).

```bash
python3 src/watch_run.py --yahoo-brand-id 103538
```

### The config file

`config/watches.toml` holds the watch settings, and the brand ID on the command line must name a brand in it.
It lists four women's category IDs that apply to every brand, and each brand's own settings: its name, its Yahoo brand ID, its own women's category IDs, and its negative keywords.
Each negative keyword has an optional `unless` list of exceptions, a reason, and the date it was added.
For example, `風` (as in "-style", a lookalike) has the exceptions `風合い` (texture) and `防風` (windproof), so those titles are not removed.
An invalid file stops the run before anything is fetched, and the error lists every problem at once.
List changes are proposed in a pull request, and nothing edits the file automatically.

### What the gates do

Listings with zero bids are only counted, because they were never really in consideration.
Every listing with bids then goes through two gates, and each gate checks every listing:

- `not_womens` fails a listing with a configured women's category ID anywhere in its category path.
  A women's-sounding category name that is not configured only logs a warning naming its ID.
- `negative_keywords` fails a listing whose title contains a keyword, unless every occurrence sits inside one of its exceptions.
  English keywords must match whole words, so `hexa` does not match `hexagon`, while Japanese keywords match anywhere in the title.

A gate that raises an error does not stop the run.
It is recorded as a failed result such as `error: KeyError`, the run finishes, and the run exits with code 3.

### The review page

Every run writes an HTML page into the git-ignored `watch_review/` folder.
It shows each listing a negative keyword removed, with its photo, the keyword that matched, a link, and the title, so a keyword that removes good listings is easy to spot.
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
funnel brand=103538 pages=1 records=100 parsed=100 invalid=0 duplicate=0 zero_bids=86 with_bids=14 gate.not_womens.pass=12 gate.not_womens.fail=2 gate.negative_keywords.pass=14 gate.negative_keywords.fail=0 errors=0 unacked_review_failures=0 survivors=12 page_cap_reached=no run=1
```

| Code | Meaning |
| --- | --- |
| 0 | A clean run, or a successful `--ack`. |
| 1 | A real failure: the config, the brand, the database, Yahoo, or recording the run failed, and nothing is printed to stdout. |
| 2 | A usage error. |
| 3 | The run finished, but a gate raised an error or a review page failure is still unacknowledged. |

The command accepts one Yahoo brand ID per run.

## Upgrading a database to schema version 6

RC-24b2 moves the database from schema version 5 to 6 by adding three tables, `watch_runs`, `watch_run_listings`, and `watch_gate_results`.
Nothing else in the database changes.
Version 6 code refuses a version 5 database and version 5 code refuses version 6, so a mismatch fails loudly instead of corrupting anything.
Each step below is run one at a time, and you stop at the first unexpected result.

### Production

The production database is the versioned S3 object that the daily Lambda uses, in `us-east-2`.
The production upgrade runs right after the RC-24b2 merge, before any other deploy from `main`.
It works by redeploying the unchanged Lambda from `main`: the function's logic does not change, only `db.py` and `schema.sql` in its package differ.
The Lambda does not write the three new tables until RC-24d.

- **P0.** Confirm the RC-24b2 merge is on `main`, no RC-21 keyword operation record is in a `prepared` or `dispatching` state, and the time is well away from the 09:00 `Asia/Tokyo` daily run.
  Do not run `src/live_keywords.py` between P4 and P5.
- **P1.** Download the current S3 object version into a new directory under `~/RainCheck-backups` with mode 0700, and record its `VersionId`, `ETag`, and SHA-256.
  Right after the download, make the backup read-only with `chmod 0400 <backup file>`, so a mistaken path in a later step fails with "attempt to write a readonly database" instead of changing the backup.
  Require `PRAGMA user_version` to be 5, `PRAGMA integrity_check` to be `ok`, `PRAGMA foreign_key_check` to be empty, and no table named `watch_runs`, `watch_run_listings`, or `watch_gate_results`.
  Record the row counts of `brands`, `items`, `item_keywords`, `listings`, `listing_matches`, and `ebay_listing_prices`.
  This file is the backup and is never modified.
- **P2.** Copy the backup to a separate working file.
  A copy of the read-only backup is read-only too, so make the working file writable with `chmod 0600 <working file>`; the backup stays read-only.
  Then run `RAINCHECK_DB_PATH=<working file> .venv/bin/python src/db.py` from the merged `main`, without `--seed`.
  It prints `Migrated database at <working file> from schema version 5 to 6.`, followed by `Database initialized at <path>.`
  If it prints only `Database initialized at <path>.` and no `Migrated database ...` line, the path was wrong and a new empty database was created; stop.
- **P3.** On the working file, require `user_version` 6, `integrity_check` `ok`, an empty `foreign_key_check`, and unchanged row counts.
  Require every row of the six old tables to equal the backup's, and all three new tables to be present and empty.
  Then run `RAINCHECK_DB_PATH=<working file> .venv/bin/python src/reports.py doctor` as a read-only smoke test.
  Doctor exits 0 with no error findings and exits 3 with at least one; its findings describe the existing deal data, not the migration, so an exit 3 alone is not a reason to stop.
  The checks above decide whether the migration succeeded; only an `Error:` line with exit 1 means doctor could not read the working file, so stop.
- **P4.** Build and deploy the version 6 release from `main` through the reviewed change set procedure in [AWS operations](docs/aws-operations.md).
  From here until the next step finishes, a daily run fails at the schema check without changing S3, which is safe and raises the existing error alarm.
- **P5.** Upload the working file with SSE-S3 and `If-Match` set to the `ETag` from P1, record the new `VersionId`, and download that exact version.
  Repeat the version, integrity, and foreign key checks of P3 on the downloaded bytes.
  A `412 Precondition Failed` means something wrote the object after P1; stop and restart from P1.
- **P6.** After the next daily run, confirm it succeeded, the deal tables changed only as a normal run changes them, and all three watch tables are still empty.
  Keep the P1 backup at least until then.

### A local database

This covers `src/raincheck.db`, or whichever file you point `RAINCHECK_DB_PATH` at for local watch runs.

- **L1.** With no job running, make a SQLite online backup with `sqlite3 <db> ".backup <file>"` into a new 0700 directory under `~/RainCheck-backups`.
  Keep every local job stopped from this step until L4 is done.
  Right after the backup, make it read-only with `chmod 0400 <backup file>`, so a mistaken path in a later step fails instead of changing the backup.
  Require the checks of P1 on the backup: version 5, integrity, foreign keys, and row counts.
- **L2.** Copy the backup to a working file, and make the working file writable with `chmod 0600 <working file>` before migrating, because the copy inherits the read-only mode.
  Then migrate it as in P2.
- **L3.** Apply the checks of P3 to the working file.
- **L4.** Confirm there is no `<db>-journal` or `<db>-wal` file next to the database, because a leftover one would be applied to the wrong file.
  Replace the database file with the working file, then run `watch_run.py` once and confirm a funnel line ending `run=1`.
  Only then may the local jobs run again.

A brand new local database needs no upgrade, because `python3 src/db.py --seed` creates version 6 directly.
To undo the local upgrade, restore the backup from L1 over the database path with the previous release checked out.

## Running daily on your Mac (RC-25)

While the AWS account is unavailable, `src/local_runner.py` runs the daily jobs on your Mac, started by macOS launchd.
Each day it runs, in this order, the eBay price refresh, the Yahoo deal digest, and the watch pipeline for every brand in `config/watches.toml`.
A failure in one job never stops the next one.
The deal job exits with code 4 when it fails after the digest email was sent, so the runner knows never to send that digest again.

### When it runs

The day's run opens at 09:00 JST, the old Lambda time.
Japan has no daylight saving time, so on your Mac that is 19:00 EST in winter and 20:00 EDT in summer.
The window closes at your Mac's local midnight.
If the Mac was off or asleep when the window opened, the run starts as soon as the Mac is back on, as long as that is before midnight.
There is no catch-up for a missed evening: if the Mac is off from the opening time until midnight, that day has no run, and the next morning does not make it up.
A job that fails is retried every hour on the hour until it succeeds or the window closes, which gives a failing job at most 5 attempts in winter and 4 in summer.
Every failed attempt sends you an email.
A watch run that finishes with errors (exit code 3) counts as done for the day and is not retried, but you are still emailed.
Two runs never overlap: a second runner sees the lock and exits quietly.
Stopping the runner (Ctrl-C, closing its terminal, logout, shutdown, `install`, or `uninstall`) stops the job it is running, so a half-finished run does not leave a job behind.
The one exception: a stop that lands after Gmail accepted the digest but before the job finished can lead to a second digest at the next start.
A job that was already finishing with a complete result is still marked done.
Before the deal job starts, the runner also sets aside a small `deals.reserve` file next to its stamp, so that a full disk cannot stop the stamp from being saved.
If that file cannot be written, the deal job does not start and you are emailed.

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
   It is a fresh schema version 6 database and is never uploaded to the AWS copy:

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
  It holds the lock file and one small stamp file per job per day in `stamps/`, such as `2026-12-20.deals.json`.
  A stamp's existence means that job is complete for that day.
- `LOG_DIR` is `~/Library/Logs/RainCheck/`, or `RAINCHECK_LOG_DIR` if set.
  `runner.log` holds the runner's lines and every job's output, and `launchd.log` holds anything launchd captured before the runner started, such as an import error.
  RainCheck never deletes or truncates either file; they grow by roughly 7 to 18 MB a year.

### Running a job again

To rerun a job that is already done today, delete its stamp and run again:

```bash
rm "$HOME/Library/Application Support/RainCheck/stamps/2026-12-20.watch-103538.json"
.venv/bin/python src/local_runner.py run --now
```

Only the job without a stamp runs.
Be careful with the deal job: deleting `<date>.deals.json` lets the next run email the digest again.

### When AWS returns

The Lambda schedule resumes on its own once the account is reinstated, and the Lambda's S3 database does not know which deals your local database already emailed.
To avoid two digests, add this line to `.env` so the local runner keeps running only the watch pipeline:

```text
RAINCHECK_LOCAL_JOBS=watch
```

`RAINCHECK_LOCAL_JOBS` is a comma-separated list of `ebay`, `deals`, and `watch`; unset or empty means all three.
A name that does not exist is reported by email and nothing runs until you fix it.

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
