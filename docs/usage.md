# Local setup and usage

[Back to the project overview](../README.md)

Run commands from the repository root unless stated otherwise.

## Setup

1. Create and activate a virtual environment, then install dependencies:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```
2. Copy `.env.example` to `.env` and fill in your Gmail and eBay values (this file is gitignored and must never be committed):
   ```
   SENDER_EMAIL=you@gmail.com
   SENDER_PASSWORD=your_gmail_app_password
   RECEIVER_EMAIL=you@gmail.com
   EBAY_CLIENT_ID=your_ebay_client_id
   EBAY_CLIENT_SECRET=your_ebay_client_secret
   ```
   `SENDER_PASSWORD` is a Gmail [app password](https://myaccount.google.com/apppasswords), not your normal account password.
   If the log says `Gmail rejected the login`, the app password was revoked or belongs to a different account than `SENDER_EMAIL`, so create a new one.
   `load_dotenv()` searches upward from the script's own folder (`src/`), so the `.env` file can live in `src/` or in the repository root.
   (Under a debugger it searches from the current directory instead.)
   See [Configuration](#configuration) below for the optional variables.
3. Create and seed the database:
   ```bash
   python3 src/db.py --seed
   ```

## Usage

1. Edit `src/catalog.json` to change what is tracked.
2. Run `python3 src/db.py --seed` to copy the catalog into the database.
3. Update the market prices (this needs the eBay credentials), then scrape and email the best deals:

```bash
python3 src/ebay_pricing.py   # update market prices from eBay
python3 src/yahoo_scrape.py   # scrape and email the best deals
```

Both can be run from any directory.

- Both jobs read the items only from the database, never from `catalog.json`, so a `catalog.json` edit takes effect only after you seed.
- Both jobs ignore listings whose title contains an exclude keyword.
- Matching normalizes Unicode (NFKC), ignores case, and requires boundaries around ASCII letters and digits at a keyword's edges, so `low` does not match `yellow`.
- eBay is searched with the item's `search_query`, or with the item name when it has none.
- eBay searches the newest-first first 50 results and stores each distinct fixed-price listing's first observed USD ask for that item.
  Variations that share a legacy listing ID count once, and a later asking-price change never rewrites the first observation.
  The table keeps these observations permanently, including prices that are currently outliers.
  The current market price is the all-time arithmetic mean of prices retained after the median absolute deviation (MAD) filter: prices more than 3.5 scaled MADs from the pool median are excluded, and when MAD is zero only prices equal to the median remain.
  RainCheck updates that price once at least five retained distinct listings have accumulated; otherwise it preserves the existing market price.
  Each run logs new and duplicate counts plus cumulative candidate, outlier, and retained counts.
  The first-page limit means listings beyond the newest 50 can be missed when more than 50 relevant new listings arrive between runs.
  Listing history can be inspected with `SELECT ebay_listing_id, first_price_usd, first_seen_at FROM ebay_listing_prices WHERE item_id = ? ORDER BY first_seen_at, ebay_listing_id`.
- If a job finds an outdated or missing database, it prints one `Error:` line naming the command that fixes it and stops before any network request.
- HTTP 429 and 5xx responses are retried up to two times with short bounded waits; transport errors are not retried.
  Requests retain their explicit per-call timeouts, and server `Retry-After` delays above five seconds stop that request from retrying.
- Job status and failures are logged to stderr.
  A job exits with status 1 after a terminal failure, including an isolated item failure; successful no-work runs exit 0.
  The deal job exits with status 4 instead of 1 when the failure happens after its digest email was sent, so the local runner (RC-25) never sends that digest twice.
- eBay item failures leave that item's prior data intact and do not stop later item searches, except a final HTTP 429 stops further eBay searches.
- Yahoo sends at most one digest per run and records all displayed deals together only after a successful send.
  If SMTP accepts a message and the later database transaction fails, the deals can be emailed again on a later run.
- The digest embeds a verified photo from each shown Yahoo listing as an inline image.
  A listing whose photo is unavailable is deferred and can be offered again on a later run.

### Read-only live email preview

Create a separate database outside `src/raincheck.db`, then use it for either preview command.
The preview reads the current Yahoo pages and your tracked item prices without changing listing history.
It can show listings already seen in the daily job.

```bash
preview_dir=$(mktemp -d)
RAINCHECK_DB_PATH="$preview_dir/preview.db" python3 src/db.py --seed
RAINCHECK_DB_PATH="$preview_dir/preview.db" python3 src/yahoo_scrape.py --preview
```

`--preview` prints the subject, plain text, and CID-based HTML without sending email.
To email the same kind of one-time preview to `RECEIVER_EMAIL` (or `SENDER_EMAIL` when unset), explicitly turn off dry run:

```bash
RAINCHECK_DB_PATH="$preview_dir/preview.db" RAINCHECK_DRY_RUN=0 python3 src/yahoo_scrape.py --send-preview
```

The send-preview command rejects dry-run mode, a missing or invalid database, and any path resolving to `src/raincheck.db` before fetching Yahoo or sending email.
Both modes use verified listing photos and omit rows whose photos cannot be retrieved.
The photo fallback only uses a Yahoo detail page whose canonical listing identity matches the requested listing.

### Bids email (watch pipeline)

`src/watch_run.py` emails the listings with bids that pass the watch gates.
Only the daily runner sends it, with `--email`, which also marks each listing as emailed so it is sent only once, whichever brand finds it.
Each row shows the listing's item type, or `unsure`, and nothing is removed because of it.
The daily email holds every watched brand in one list; `--all-brands` checks every brand and `--yahoo-brand-id` checks one, and the email flags work with both.
To see the email without sending anything or touching a database, use `--preview`; it prints the subject and the text version:

```bash
python3 src/watch_run.py --all-brands --preview
```

To email yourself one preview, turn dry run off; the subject starts with `RainCheck PREVIEW:` and nothing is marked as emailed:

```bash
RAINCHECK_DRY_RUN=0 python3 src/watch_run.py --all-brands --send-preview
```

`--send-preview` is refused with exit code 1 while dry run is on.
With dry run on, `--email` prints the email and marks nothing.
Exit code 4 means the email was sent but marking its listings failed; see the README's "Output and exit codes".
When a brand could not be checked, the daily runner tries it again at the next hourly starts and sends what it finds with a `RainCheck RETRY:` subject (RC-31).
It does that with `--failed-file` and `--retry`, which you do not need by hand; see the README's "When it runs".

For item add, update, remove, and adopt commands, see [Item management](database.md#item-management).

## Configuration

Two optional environment variables change how RainCheck behaves.
Set them in your shell or in `.env`.

- `RAINCHECK_DB_PATH` - path to the SQLite database file.
  When unset or empty, RainCheck uses `src/raincheck.db`.
  A relative path is resolved against the directory you run the command from.
  The parent directory must already exist.
- `RAINCHECK_DRY_RUN` - when set to anything except `0`, `false`, `no`, `off`, or empty, the whole digest (subject, text part, and HTML part) is printed instead of sent.
  Unrecognized values (such as a typo like `ture`) also count as on, so a typo never sends real email.
  Dry run only affects email.
  Database writes still happen, so a dry run against your real database marks listings as seen and they will not be emailed later.
  Pair `RAINCHECK_DRY_RUN=1` with a throwaway `RAINCHECK_DB_PATH`.

eBay pricing also needs `EBAY_CLIENT_ID` and `EBAY_CLIENT_SECRET` (see `.env.example`).
