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
