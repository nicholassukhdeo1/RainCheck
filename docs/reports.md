# Reports and SQL queries

[Back to the project overview](../README.md)

Run commands from the repository root unless stated otherwise.

`python3 src/reports.py` reads the database and never writes to it.
It opens the file read-only and runs one SQL file per question from `src/sql/`.
The agents wrote those queries and they were reviewed, as recorded in Amendment 1 of the RC-22 spec.
It honors `RAINCHECK_DB_PATH` like the jobs, and it needs a schema version 10 database.
An older database must be upgraded first; see [Upgrading a database to schema version 10](../README.md#upgrading-a-database-to-schema-version-10).
No report reads the website tables, so no seller ID or username appears in one.

```bash
python3 src/reports.py report --min-deals 2 --since 2026-10-01
python3 src/reports.py trends --item 1 --latest 5 --window 3
python3 src/reports.py doctor
```

- `report` shows deal statistics per brand: deals, auction watches, priced deals, average and best discount, and the date of the latest deal.
  `--min-deals N` keeps brands with at least N deals (default 1, and 0 shows every brand).
  `--since YYYY-MM-DD` keeps pairs recorded on or after that UTC date.
  Deals recorded before version 5 count as deals but have no discount, and the output says how many.
- `trends` shows, per active item, the latest eBay asking prices RainCheck discovered, the change from the previous one, and a rolling average.
  `--latest N` (default 10) and `--window W` (default 5) choose how many rows to show and how many rows each average covers.
  `--item ID` picks one item, and `--include-inactive` adds inactive items.
  These are first-seen asking prices of newly discovered listings, not past market prices.
- `doctor` runs seven data-quality checks: dangling references, listing and item brand mismatches, non-canonical timestamps, stored discounts that do not match their inputs, items with no include keyword, items with no usable price, and items with too few eBay prices.
  It exits 0 when there are no error findings (warnings are allowed), 3 when there is at least one error finding, and 1 when it could not run.
- Every command accepts `--json`.
  Arguments that are not valid exit 2, and any other failure prints one `Error:` line and exits 1.

## Query files

- `src/sql/report.sql`, `src/sql/trends.sql`, and `src/sql/doctor/<check>.sql` each hold exactly one statement.
  The comment at the top of each file says what the query must return, which parameters it can use, and the column order.
  A file with only that comment prints `Error: src/sql/<name>.sql has no query yet.`
- Queries use named parameters such as `:min_deals`, and the program binds every value.
  Try one in the `sqlite3` shell with `.parameter set :min_deals 1` before running it through `reports.py`.
- A query must return exactly the columns listed in its header, in that order, or the command fails and shows both lists.
- To run the reports against production, download a copy of the database from S3 into a directory outside the repository, then set `RAINCHECK_DB_PATH` to that copy.
  `reports.py` makes no network calls and does not fetch the database itself.
