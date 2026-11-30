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
It does not open the RainCheck database or send email.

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
funnel brand=103538 pages=1 records=100 parsed=100 invalid=0 duplicate=0 zero_bids=86 with_bids=14 gate.not_womens.pass=12 gate.not_womens.fail=2 gate.negative_keywords.pass=14 gate.negative_keywords.fail=0 errors=0 unacked_review_failures=0 survivors=12 page_cap_reached=no
```

| Code | Meaning |
| --- | --- |
| 0 | A clean run, or a successful `--ack`. |
| 1 | A real failure: the config, the brand, or Yahoo failed, and nothing is printed to stdout. |
| 2 | A usage error. |
| 3 | The run finished, but a gate raised an error or a review page failure is still unacknowledged. |

The command accepts one Yahoo brand ID per run.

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
