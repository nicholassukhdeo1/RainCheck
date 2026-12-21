# RC-25: Local daily runner on macOS

**Status:** Approved by Nick on 2026-12-20 (design decisions D49 to D67); amended 2026-12-20 after review with D68 and D69 (see "Review amendment").
**Backlog item:** RC-25 (not yet in `docs/BACKLOG.md`; the implementer adds the entry, see "Files touched")

## Summary

RC-25 adds a small local runner, started by macOS launchd, that runs RainCheck's daily jobs on Nick's Mac: the eBay price refresh, the Yahoo deal digest, and the watch pipeline for every brand in `config/watches.toml`.
Each day's run opens at 09:00 JST, the old Lambda time (19:00 EST, 20:00 EDT), and stays open until the Mac's local midnight.
If the Mac was off or asleep at 09:00 JST, the run starts as soon as the Mac is back on within that window.
Failed jobs are retried every hour until the window closes, the deal digest is never resent, Nick gets an email for every problem, and two runs never overlap.
Completion is recorded per job per day, so a retry runs only the jobs that have not completed.

## Motivation

The AWS account is suspended (Nick opened a case), so the daily Lambda does not run.
That Lambda (`src/lambda_handler.py:135-167`, `_run_jobs`) runs `ebay_pricing.refresh_market_prices()` and then `yahoo_scrape.main()`, which emails the deal digest; it is scheduled at 09:00 JST (`template.yaml:188-189`) and reads its keys from SSM, which is now locked.
The watch pipeline (`src/watch_run.py --yahoo-brand-id 103538`) has no scheduler at all: it runs only when Nick types the command, and it stays local until RC-24d moves it to a container Lambda.
So RainCheck needs a scheduler on the Mac now, and the watch half of it stays useful after AWS returns.

### Facts found while planning

- **The deal job can fail after the email was sent.**
  `yahoo_scrape.main` sends the digest at `src/yahoo_scrape.py:591`, then exits 1 if recording the shown deals fails (`:607-609`), if some items failed (`:611-616`), or on any later exception (`:624-626`).
  So today an exit code of 1 does not tell a caller whether the digest went out.
  A retry after the recording failure at `:609` would email the same deals again, because nothing marked them as sent; a retry after `:616` would email a second digest with any newly found deals.
  D62 resolves this with a new exit code 4.
- **The other jobs are safe to rerun.**
  `ebay_pricing.py` exits 1 when any item failed (`src/ebay_pricing.py:202-212`) and stores prices idempotently by eBay listing ID; a rerun only adds new observations.
  `watch_run.py` exits 0 (clean), 1 (could not run, for example a Yahoo request failure at `src/watch_run.py:165-177` or a database failure), 2 (usage error, from `argparse`), or 3 (finished with errors: a gate raised, or a review page failure is unacknowledged, D43 and D47).
  It sends no email, so a rerun only records one more `watch_runs` row.
  An unexpected exception in `watch_run.main` is re-raised (`src/watch_run.py:243`), which Python turns into exit 1 with a traceback.
- **While the review page failure marker is unacknowledged, every watch run exits 3 (D47).**
  Under D55 that means a notification every day until Nick runs `src/watch_run.py --ack`, which is the nag D47 asked for.
- **Every job already reads the repository's `.env`.**
  `src/sendemail.py:11` and `src/ebay_pricing.py:9` call `load_dotenv()` at import, and `src/watch_run.py:127` calls it before a normal run.
  `load_dotenv()` searches upward from the calling file's folder, so `src/` code finds the `.env` at the repository root regardless of the working directory, and it never overrides a variable already set in the environment.
  `RAINCHECK_DB_PATH` from `.env` therefore reaches every job (`src/db.py:245-253`).
- **launchd timing (official `launchd.plist(5)` man page):** `StartCalendarInterval` "will start the job the next time the computer wakes up" if the Mac was asleep, coalescing missed events into one; `StartInterval` intervals that fall during sleep "will be missed due to shortcomings in kqueue(3)"; `RunAtLoad` starts the job once when it is loaded, which for a per-user agent in `~/Library/LaunchAgents` is at login.
  Missing `StartCalendarInterval` fields are wildcards, so `{Minute = 0}` means "every hour on the hour".
  This is why D65 uses `StartCalendarInterval`.
- **launchd never starts a second copy of the same job while one is running**, so the D56 lock matters for a manual run overlapping a launchd run, or two manual runs.
- **macOS privacy protection (TCC) and `~/Desktop`.**
  The repository lives at `~/Desktop/RainCheck-main`, and Desktop, Documents, and Downloads are privacy-protected folders.
  Many reports (Apple Developer Forums and Apple Community threads, not official documentation) say a launchd job cannot read or write those folders unless its executable has been granted access, and that no permission prompt may appear.
  If that happens, the runner cannot even read its own source file, so it cannot notify anyone; the only trace is launchd's own stdout and stderr file.
  The watch review page and its marker are also written inside the repository (`src/watch/review_page.py:14`, `src/watch/review_latch.py:17`).
  D64 moves the checkout before install.
- **The local database is new (D49).**
  It has no `listing_matches` rows, so the first local deal run treats every current matching listing as new, and its digest can be larger than a normal day's (still capped at 5 deals per item).
  It has no eBay observations either; the eBay job runs first, and an item without 5 retained eBay prices is skipped by the deal job until it has them.
- **When AWS returns, two digests can start without warning.**
  The EventBridge schedule (`template.yaml:184-196`) resumes on its own once the account is reinstated, and the Lambda's S3 database does not know which deals the local database already emailed, so its first digest would repeat them.
  D67 lets Nick switch the local deal jobs off with one `.env` line.

## Scope

### Settled decisions from before this spec

These were decided by Nick before this spec and are not reopened here.

- **D49, the local database:** a fresh schema version 6 database from `python3 src/db.py --seed`, at `src/raincheck.db` or `RAINCHECK_DB_PATH`.
  It is never uploaded over the S3 copy.
  Applied in "Database preflight" and criteria 32, 33, and 56.
- **D50, scheduling with launchd and catch-up:** the runner runs on a schedule with macOS launchd, and if the Mac was off or asleep at the scheduled time, the day's run still happens as soon as the Mac is back on that day.
  `RunAtLoad` covers a Mac that was shut down, an hourly trigger covers sleep and retries, and every start checks "already done today".
  D65 refines which launchd key carries the hourly trigger.
  Applied in "The launchd agent" and criteria 1 to 6 and 47 to 48.
- **D51, the old deal jobs run locally too:** the eBay refresh, then the Yahoo deal digest, in the same order as the Lambda's `_run_jobs`, with keys from the local git-ignored `.env` that Nick fills in himself (`.env.example` exists).
  Applied in "Jobs" and criteria 11 to 14.
- **D52, a stamp records that today's run succeeded**, stored outside the repository.
  Applied in "Completion stamps" and criteria 7 to 10.
- **D53, after a failed attempt, retry hourly until one succeeds that day.**
  Applied in "Run attempt" and criteria 19 to 22; D60 confirms how it reads for watch exit codes, and D62 how it applies to the deal job.
- **D54, the full feature workflow:** this spec, failing tests, implementer, reviewer, verifier, pull request.
- **D55, a watch run that finishes with errors (exit 3) counts as the day's completed run and is not retried, but Nick is notified of every problem when it happens.**
  Applied in "Outcomes" and criteria 23 and 36 to 40.
- **D56, a lock stops a second runner while one is running.**
  Applied in "The lock" and criteria 29 to 31.

### Decisions on the RC-25 open questions

Nick answered the 11 open questions of the first draft; the IDs are the ones on the Notion "Design Decisions" page, where the options and reasons are recorded.

- **D57 (question 1, when the run opens):** option C, 09:00 JST, the old Lambda time, expressed in JST.
  On Nick's Mac that is 19:00 EST in winter and 20:00 EDT in summer, because Japan has no daylight saving time.
  Options considered: A, about 20:00 JST, before the evening close; B, about 00:00 to 01:00 JST, just after the close; C, 09:00 JST.
  Applied in "Settings", "Schedule window", and criteria 1 to 6.
- **D58 (question 2, which day a run belongs to):** option A, the Mac's local date; the window closes at local midnight.
  Options considered: A, the Mac's local date; B, the Japan date; C, a window from one scheduled time to the next.
  Applied in "Schedule window" and criteria 3, 4, and 21.
- **Confirmed consequence of D57 plus D58 (Nick, "Keep it"):** the window opens at 19:00 EST (20:00 EDT) and closes at the Mac's local midnight, which is 5 hours in winter and 4 hours in summer.
  An evening with the Mac closed or off from the opening time to midnight has no run that day, and there is no catch-up the next morning: the next morning is a new local date whose window does not open until that evening.
  Failed jobs likewise get at most 5 attempts (4 retries), or 4 attempts (3 retries) in summer.
  Nick accepted this; criterion 4 tests it, and "Edge cases" records it.
- **D59 (question 3, how Nick is notified):** option A, an email through the existing Gmail sender, `sendemail.send_email`.
  A Gmail failure cannot be reported by email, so it is written to `runner.log` only.
  Options considered: A, email; B, a macOS notification; C, both.
  Applied in "Notifications" and criteria 38 and 39.
- **D60 (question 4, watch exit codes):** option A, the reading is confirmed: exit 3 is done for the day and notified, and every failure (exit 1, exit 2, a crash, a timeout, a child that cannot start) is retried at every hourly start until the window closes.
  Options considered: A, retry every failure until the window closes; B, at most 3 attempts per job per window.
  Applied in "Outcomes" and criteria 21 and 23 to 25.
- **D61 (question 5, code, install, and logs):** code option A, `src/local_runner.py` with `install` and `uninstall` subcommands that render the plist with `plistlib` and call `launchctl`; logs option B, one `runner.log` plus `launchd.log` in `LOG_DIR`, never pruned.
  Options considered for code: A, `src/local_runner.py` with subcommands; B, `scripts/` plus a committed plist template and README steps.
  Options considered for logs: A, one file per job per day, pruned after 30 days; B, one `runner.log`, never pruned (about 7 to 18 MB a year).
  Applied in "Logs", "The launchd agent", "Commands", and criteria 41 to 55.
- **D62 (question 6, never resending the digest):** option B, retry unless the digest was sent.
  `src/yahoo_scrape.py` exits 4 instead of 1 for any failure after `send_email` returned True, and the runner treats exit 4 from the deal job as done for the day (and notifies).
  Options considered: A, at most one deal attempt per day, stamped before it starts; B, retry unless sent, with exit 4.
  Accepted cost: a kill in the moment between Gmail accepting the message and the process exiting (a timeout or a power loss) is still retried and resends.
  Applied in "Outcomes", "The deal job exit code", and criteria 26 to 28 and 58 to 60.
- **D63 (question 7, notification frequency):** option A, every failed attempt sends its own email.
  Options considered: A, every failed attempt; B, the first failure, then one notice at recovery or when the window closes.
  Applied in "Notifications" and criterion 37.
- **D64 (question 8, repository location):** option A, the checkout moves out of `~/Desktop` before the agent is installed, as a documented one-time step Nick does himself.
  `install` refuses to run from a protected folder, so the step cannot be skipped by accident.
  Options considered: A, move the checkout; B, keep it on the Desktop and grant the virtual environment's Python Desktop or Full Disk Access.
  Applied in "The launchd agent", the README section, and criteria 52 and 61.
- **D65 (question 9, the hourly trigger; refines how D50 is built):** option A, `StartCalendarInterval` `[{Minute: 0}]` plus `RunAtLoad`, with no `StartInterval`.
  It fires as soon as the Mac wakes and starts the run exactly at the scheduled hour.
  Options considered: A, `StartCalendarInterval` on the hour; B, `StartInterval` 3600, as D50 was first worded.
  Applied in "The launchd agent" and criterion 48.
- **D66 (question 10, how jobs run):** option A, child processes of the existing commands.
  Options considered: A, child processes; B, in-process calls like the Lambda.
  Applied in "Execution" and criteria 41 to 45.
- **D67 (question 11, switching the deal jobs off when AWS returns):** option A, `RAINCHECK_LOCAL_JOBS` in `.env`, defaulting to all jobs when unset or empty; an unknown name is a preflight failure that is notified.
  Options considered: A, a job list in `.env`; B, a job list fixed at install time in the plist.
  Applied in "Job selection" and criteria 15 to 18.

### In scope

- `src/local_runner.py` with the commands `run`, `status`, `install`, and `uninstall`.
- Per-job, per-day completion stamps in a state folder outside the repository.
- Job selection from `RAINCHECK_LOCAL_JOBS` (D67).
- Job execution as child processes of the existing entry points, with a timeout, output captured to `runner.log` (D61, D66).
- Classification of each job's exit into done, done with errors, done after sending, or failed.
- A job-list and database preflight before any job.
- An email for every problem (D59, D63).
- A file lock (D56).
- Rendering the launchd property list with `plistlib`, and refusing to install from a privacy-protected folder (D64).
- A new exit code 4 in `src/yahoo_scrape.py`: the digest was sent, then a later step failed (D62).
- README section: moving the checkout, setup, install, uninstall, status, logs, rerunning a job, and switching the deal jobs off when AWS returns.
- A `docs/BACKLOG.md` entry for RC-25, and one Layout line each in `AGENTS.md` and `CLAUDE.md`.

### Out of scope

- Any change to `src/lambda_handler.py`, `template.yaml`, `Makefile`, S3, SSM, or EventBridge, and any upload of the local database (D49).
  The Lambda already treats any non-zero deal exit, including 4, as a failure (`src/lambda_handler.py:159-160`).
- Any change to `src/watch/`, `src/watch_run.py`, `src/ebay_pricing.py`, `src/sendemail.py`, `src/digest.py`, `src/matching.py`, or `config/watches.toml`.
- Any change to `src/yahoo_scrape.py` other than the exit code after a sent digest (D62).
- Any schema change, and any change to `src/db.py`, `src/schema.sql`, or `src/catalog.json`.
- Catching up a missed earlier day (the confirmed consequence of D57 plus D58).
- Locking out manual runs of `src/yahoo_scrape.py`, `src/ebay_pricing.py`, or `src/watch_run.py` typed by hand outside the runner; the lock covers runner instances only.
- macOS notifications (D59), and any notification channel other than email.
- Deleting, rotating, or truncating any log file (D61).
- Linux, Windows, cron, or a LaunchDaemon (system-wide, runs without login).
- Moving the repository or changing macOS privacy settings; the README documents the move (D64), and Nick does it himself.
- Syncing the local database with the S3 copy, in either direction.
- Retrying inside a job (the jobs already retry individual HTTP requests through `src/http_retry.py`).
- New dependencies: `fcntl`, `plistlib`, `subprocess`, `zoneinfo`, `json`, and `os` are standard library, and `python-dotenv` is already pinned.

## Design

### Files touched

| File | Change |
| --- | --- |
| `src/local_runner.py` (new) | Settings, schedule window, stamps, lock, job selection and list, execution, classification, notification, `run`, `status`, plist rendering, `install`, and `uninstall`. |
| `src/yahoo_scrape.py` | Exit 4 instead of 1 for a failure after `send_email` returned True in a normal (non-preview) run (D62). |
| `tests/test_yahoo_scrape.py` | Tests that expect exit 1 after a sent digest now expect 4, for example `test_rc10_c21_c22_batch_failure_rolls_back_then_next_run_resends_all_deals` and `test_rc10_c21_atomic_batch_failure_rolls_back_every_displayed_deal`; `test_rc10_c20_unsuccessful_send_records_no_deals_and_exits_failure` still expects 1, and the test-writer lists every changed assertion. |
| `tests/conftest.py` | An autouse fixture sets `RAINCHECK_STATE_DIR` and `RAINCHECK_LOG_DIR` to folders in `tmp_path` and removes `RAINCHECK_LOCAL_JOBS`, so no test writes into `~/Library` or depends on Nick's `.env`. |
| `tests/test_rc25_schedule.py` (new) | Criteria 1 to 6. |
| `tests/test_rc25_runner.py` (new) | Criteria 7 to 40 with fake jobs, a fake clock, and a fake notifier. |
| `tests/test_rc25_execute.py` (new) | Criteria 41 to 46, running tiny Python scripts written into `tmp_path` as real child processes. |
| `tests/test_rc25_launchd.py` (new) | Criteria 47 to 52. |
| `tests/test_rc25_cli.py` (new) | Criteria 53 to 57. |
| `tests/test_rc25_deal_exit.py` (new) | Criteria 58 to 60. |
| `tests/test_rc25_docs.py` (new) | Criterion 61. |
| `README.md` | A "Running daily on your Mac (RC-25)" section, and exit code 4 in the deal job's description. |
| `.env.example` | Comments documenting `RAINCHECK_LOCAL_JOBS`, `RAINCHECK_STATE_DIR`, and `RAINCHECK_LOG_DIR`. |
| `docs/BACKLOG.md` | New RC-25 entry with Size, Depends on, Touches, Why, Scope. |
| `AGENTS.md`, `CLAUDE.md` | One Layout line naming the runner; the two files stay in sync. |

### Schema changes and migration

None.
The runner only opens and closes a connection through `db.get_connection()` to check the database before any job runs; it writes nothing to the database.

### Settings

All paths and the clock are injectable, so tests never touch `~/Library`, the real database, or the real time.

- `STATE_DIR`: `RAINCHECK_STATE_DIR` if set and non-empty, otherwise `~/Library/Application Support/RainCheck/`.
  Created with mode `0o700` on first use.
- `LOG_DIR`: `RAINCHECK_LOG_DIR` if set and non-empty, otherwise `~/Library/Logs/RainCheck/`.
- `SCHEDULE_TIME = time(9, 0)` and `SCHEDULE_ZONE = ZoneInfo("Asia/Tokyo")` (D57).
- The local zone is the Mac's system zone, including daylight saving time; tests inject `ZoneInfo("America/New_York")` instead of reading the system.
- `JOB_TIMEOUT_SECONDS = 1800`: a backstop only; every network call inside the jobs already has its own timeout.
- `REPO_ROOT`: the folder holding `src/`, derived from the runner file's location, not the working directory.

### Schedule window (D57, D58)

`schedule_window(now, settings) -> Window` returns `key` (a `datetime.date`), `opens_at`, and `closes_at` (aware datetimes):

- `key` is the Mac's local date of `now`.
- `opens_at` is the instant of 09:00 in `Asia/Tokyo` whose local date is `key`, for example 2026-12-20 19:00 EST (2026-12-21 09:00 JST) and 2026-07-01 20:00 EDT (2026-07-02 09:00 JST).
- `closes_at` is the next local midnight after `key` begins.

A start is "due" when `opens_at <= now < closes_at` and at least one selected job has no stamp for `key`.
A start before `opens_at` does nothing (unless `run --now`), and the window ends at `closes_at` even if a job is still pending; the next local date starts fresh, and the missed day is not caught up (the confirmed consequence of D57 plus D58).

### Completion stamps (D52, per job per day)

A stamp is a small JSON file `STATE_DIR/stamps/<key>.<job>.json`, for example `2026-12-20.deals.json`, holding `job`, `day`, `outcome`, `exit_code`, `started_at`, and `finished_at`.
The file's existence alone means "this job is complete for this day"; the content is for `status` and for a person reading the folder.
It is written atomically: a temporary file in the same folder, `fsync`, then `os.replace`.
Stamps are never deleted by the runner; at 3 to 4 files a day they total under 2 MB a year, which is negligible.

Why one stamp per job rather than one stamp for the whole run:
the three jobs have different retry safety.
The deal job must never run again after its email went out, while the eBay and watch jobs are safe to rerun.
With one stamp for everything, a day where the digest was sent but the watch run failed would either rerun the whole sequence (resending the digest) or stop retrying (losing the watch run, against D53).
Per-job stamps let each retry run exactly the jobs that have not completed, in the original order, and they make each job's state visible in `status`.
Separate files rather than one JSON state file per day avoid any read-modify-write of shared state: each write is one atomic file creation, so a crash mid-write can never corrupt another job's state.

### Job selection (D67)

`RAINCHECK_LOCAL_JOBS` is read after `.env` is loaded.
Unset or empty (after trimming) selects all three kinds: `ebay`, `deals`, and `watch`.
Otherwise it is a comma-separated list; each name is trimmed, duplicates are ignored, and the jobs still run in the fixed order below whatever order the list uses.
`watch` selects every watch job (one per configured brand).
An unknown name, or a value with no names at all (for example `,`), is a preflight failure: no job runs, one notice with job `preflight` names the bad value, and the next hourly start tries again, so a typo such as `waatch` cannot silently stop every job.
Jobs that are not selected never count as pending, so with `RAINCHECK_LOCAL_JOBS=watch` a day is complete once its watch jobs are.

### Jobs (D51, D66)

Each attempt considers the selected jobs in this fixed order:

1. `ebay`: `python src/ebay_pricing.py`.
2. `deals`: `python src/yahoo_scrape.py`.
3. `watch-<yahoo_brand_id>`, one per brand in `config/watches.toml`, in file order, for example `watch-103538`: `python src/watch_run.py --yahoo-brand-id 103538`.

`python` is `sys.executable` of the runner, so the jobs use the same virtual environment.
Each child runs with the working directory `REPO_ROOT` and the runner's environment, after the runner has loaded `REPO_ROOT/.env` without overriding variables already set.
A job's failure never stops a later job in the same attempt, matching the Lambda, which runs the deal job with saved prices after an eBay failure (`src/lambda_handler.py:146-149`).
The brand list is read with `watch.config.load_watch_config()`.
If the config cannot be loaded, the attempt sends one notice with job `watch-config` naming the error class, runs the other pending jobs, writes no watch stamps, and counts the watch part as pending, so the next hourly start tries again.

### Outcomes (D55, D60, D62)

| Job | Exit | Outcome | Stamp written | Notify |
| --- | --- | --- | --- | --- |
| any | 0 | `ok` | yes | no |
| `watch-*` | 3 | `finished_with_errors` | yes (D55) | yes |
| `deals` | 4 | `sent_then_failed` | yes (D62) | yes |
| any | any other code (including 1, 2, a negative signal code, and 3 or 4 from a job they do not apply to), a timeout, or a child that could not start | `failed` | no (retried at the next hourly start, D60) | yes |

### Run attempt

`run_attempt(*, now, settings, execute, notify, preflight, force=False) -> int` does, in order:

1. Take the lock; if another runner holds it, log one line and return 0.
2. Compute the window; if `now` is before `opens_at` and `force` is false, log one line and return 0.
3. Load `.env` and read the job selection; compute the pending jobs (selected, no stamp for `key`); if none, log one line and return 0.
   A job list that cannot be built (bad `RAINCHECK_LOCAL_JOBS`) goes straight to step 4's failure path.
4. Run the preflight (job selection, then the database); on failure, notify once, write no stamps, and return 1.
5. Run each pending job in order: execute it, classify the exit, write a stamp if the outcome is complete, and notify if the outcome is not `ok`.
6. Return 0 if no selected job is pending for `key` afterwards, otherwise 1.

The lock is released when the function returns or the process dies.
If `RAINCHECK_DRY_RUN` is on, every attempt logs `DRY RUN is on: no email is sent` before running jobs.
`main` wires in the real clock (`datetime.now(timezone.utc)`, a module-level function tests can replace), the real executor, the real notifier, and the real preflight.

### Database preflight (D49)

`db.get_connection()` opened and closed, exactly as `src/watch_run.py:150-158` does.
A missing file, a wrong schema version, or an `sqlite3.Error` fails the preflight with a message naming the problem (the `SchemaVersionError` text, or the error class name only for `sqlite3.Error`).
Failing here means no job runs against a missing or old database, which matches the Lambda's refusal at `src/lambda_handler.py:96` and its skip of Yahoo after a database failure (`:142-145`).

### The lock (D56)

`STATE_DIR/runner.lock`, held with `fcntl.flock(fd, LOCK_EX | LOCK_NB)` for the whole attempt.
The operating system releases a `flock` when the holding process exits for any reason, including a crash or `kill -9`, so a lock can never go stale and no cleanup code exists.
A second runner that cannot take the lock logs `another RainCheck run is in progress; exiting` and exits 0 without notifying, because the first runner is doing the day's work.

### Execution (D66)

`execute(job) -> JobResult(exit_code: int | None, timed_out: bool, output_tail: str)`.
The child is started in its own session (`start_new_session=True`), with stdout and stderr both appended to `LOG_DIR/runner.log`.
After `JOB_TIMEOUT_SECONDS`, the runner sends `SIGTERM` to the child's process group, waits 10 seconds, then sends `SIGKILL`, and reports `timed_out=True` with `exit_code=None`.
`output_tail` is the last 20 lines this child wrote in this attempt, with control characters other than newline replaced by spaces.
A child that cannot start (`OSError`) gives `exit_code=None`, `timed_out=False`, and the error class name in `output_tail`.

### Logs (D61)

`LOG_DIR/runner.log` holds the runner's own log lines and the output of every child, each job framed by `--- <ISO time> start <job> ---` and `--- <ISO time> end <job> exit=<code or timeout> ---` lines.
The runner logs to `runner.log`, and also to stderr only when stderr is a terminal, so a launchd start does not copy every line into `launchd.log`.
`LOG_DIR/launchd.log` receives the agent's stdout and stderr from launchd, which catches anything printed before the runner's logging starts, such as an import error or a privacy refusal.
Neither file is ever deleted, rotated, or truncated by RainCheck; at roughly 20 to 50 KB a day they grow about 7 to 18 MB a year, and with dry run on every digest's HTML lands in `runner.log` too.

### Notifications (D55, D59, D63)

`notify(notice)` receives a `Notice` with `day`, `job` (or `preflight` or `watch-config`), `outcome`, `exit_code`, `output_tail`, and `will_retry`.
`will_retry` is true when the job stays pending and the next on-the-hour instant after `now` is before `closes_at`.
Every failed attempt sends its own notice (D63): a job that fails at three hourly starts sends three emails.
The real notifier sends an email with `sendemail.send_email(subject, html, text)`:

- The subject is `RainCheck problem: <job> <outcome> for <day>`.
- The text body names the job, outcome, exit code (or `timed out after 1800 seconds`), whether it will be retried, the path of `runner.log`, and the output tail; the HTML body has the same content with every value escaped by `html.escape(..., quote=True)`.
- `RAINCHECK_DRY_RUN` prints the email instead of sending it, exactly like the digest.
- A notice never contains `.env` values; the runner never reads them into a notice, and `output_tail` comes from jobs that already print only error class names for failures that could carry secrets.
- When `send_email` returns False or raises, the runner writes one line to `runner.log` (with the exception class name, if any) and continues; the notice is not retried, and stamps and the exit code are unchanged.
  A Gmail failure therefore reaches only `runner.log` (D59).

### The launchd agent (D50, D61, D64, D65)

`render_plist(*, python: Path, repo_root: Path, log_dir: Path) -> bytes` returns an XML property list made with `plistlib.dumps`:

- `Label`: `com.raincheck.local-runner`.
- `ProgramArguments`: `[python, repo_root/src/local_runner.py, "run"]`, where `python` is the virtual environment's interpreter path as given, not resolved through its symlink (resolving it would lose the virtual environment's packages).
- `WorkingDirectory`: `repo_root`.
- `RunAtLoad`: true (a start at login, which covers a Mac that was shut down).
- `StartCalendarInterval`: `[{"Minute": 0}]`, every hour on the hour, which also fires on wake from sleep (D65); no `StartInterval`.
- `StandardOutPath` and `StandardErrorPath`: `log_dir/launchd.log`.
- No `KeepAlive`, no `EnvironmentVariables` (the runner loads `.env` itself), and no secrets.

The agent is a per-user LaunchAgent at `~/Library/LaunchAgents/com.raincheck.local-runner.plist`, so it runs only while Nick is logged in.
`install` first refuses, with exit 1 and a message pointing to the README's move step, when `REPO_ROOT` is inside `~/Desktop`, `~/Documents`, `~/Downloads`, or `~/Library/Mobile Documents` (iCloud Drive) (D64); it then removes any installed copy with `launchctl bootout gui/<uid>/com.raincheck.local-runner`, tolerating "not loaded" (D69), writes the plist with `sys.executable` and `REPO_ROOT`, creates `LOG_DIR`, and runs `launchctl bootstrap gui/<uid> <plist path>`.
`uninstall` runs `launchctl bootout gui/<uid>/com.raincheck.local-runner`, tolerating "not loaded", and deletes the plist; it leaves stamps and logs in place.
Because of `RunAtLoad`, installing after the window opens starts the day's run right away; the README says so.
Tests never call `launchctl`; the command runner is injected.

### The deal job exit code (D62)

`yahoo_scrape.main` sets a local flag once `send_email` returns True in a normal run.
Every failure exit after that point (recording failure, item failures after the send, and an unexpected exception caught at `src/yahoo_scrape.py:624-626`) raises `SystemExit(4)` instead of `SystemExit(1)`, keeping its existing log line.
Failures before the send, including `send_email` returning False, still exit 1.
The preview paths (`--preview`, `--send-preview`) are unchanged.

### Commands

- `python src/local_runner.py run [--now]`: one attempt; `--now` runs pending jobs even before `opens_at` (still respecting stamps, selection, and the lock).
- `python src/local_runner.py status`: prints the window (key, and opening and closing times in local time) and one line per job, for example `deals: done ok at 2026-12-20 19:03 EST (exit 0)`, `watch-103538: pending`, or `ebay: not selected`.
  It takes no lock, runs no job, and exits 0.
- `python src/local_runner.py install` and `python src/local_runner.py uninstall`, as above.

## Acceptance criteria

Unless stated, tests call the runner's functions in-process with a fake clock, fake jobs, a fake notifier, a fake preflight, the local zone `America/New_York`, and `STATE_DIR` and `LOG_DIR` in `tmp_path`.

### Schedule window (D57, D58)

1. A start at 2026-12-20 18:59 EST with every job pending runs no job, notifies nothing, writes no stamp, and returns 0.
2. A start at 2026-12-20 19:00 EST (2026-12-21 09:00 JST) runs every pending job.
3. A start at 2026-12-20 23:30 EST, after a Mac that was off all evening, runs every pending job for key 2026-12-20 (catch-up after shutdown).
4. A start at 2026-12-21 00:30 EST, with no stamps for 2026-12-20, belongs to key 2026-12-21, runs no job, writes no stamp for either day, and returns 0 (the confirmed consequence: a missed evening is not caught up).
5. For key 2026-07-01, `opens_at` is 2026-07-01 20:00-04:00, and for key 2026-12-20 it is 2026-12-20 19:00-05:00; both equal 09:00 in `Asia/Tokyo` on the following JST date, and `closes_at` is the next local midnight.
6. `SCHEDULE_TIME` is `time(9, 0)` and `SCHEDULE_ZONE` is `ZoneInfo("Asia/Tokyo")`.

### Stamps (D52)

7. After a job finishes `ok`, `STATE_DIR/stamps/<key>.<job>.json` exists and parses as JSON with `job`, `day` (ISO date), `outcome`, `exit_code`, `started_at`, and `finished_at` (ISO 8601 with offset).
8. A stamp is written through a temporary file in the same folder and `os.replace`; a test that makes `os.replace` raise leaves no stamp file and no partial file named like a stamp, and the attempt logs the error class and notifies.
9. A stamp file whose content is not valid JSON still counts as complete (existence decides), and `status` shows that job as `done (unreadable stamp)`.
10. `STATE_DIR` is created with mode `0o700` when missing; an existing folder's mode is not changed.

### Jobs and order (D51, D66)

11. With no stamps, one attempt executes `ebay`, then `deals`, then `watch-103538` (from the test's watch config), in that order, each with `sys.executable`, the script path under `REPO_ROOT/src`, and working directory `REPO_ROOT`.
12. With two brands in a test watch config, two watch jobs run in file order, named `watch-<yahoo_brand_id>`.
13. When `ebay` fails, `deals` and the watch jobs still run in the same attempt.
14. The runner loads `REPO_ROOT/.env` with `override=False`: a variable already in the environment keeps its value, and a variable only in `.env` reaches the child's environment (checked with a fake `.env` in a test repository root).

### Job selection (D67)

15. With `RAINCHECK_LOCAL_JOBS` unset, and again with it set to an empty or all-space value, `ebay`, `deals`, and every watch job are selected.
16. `RAINCHECK_LOCAL_JOBS=" watch , ebay ,watch"` selects `ebay` and the watch jobs only, and they run in the fixed order `ebay` then watch.
17. `RAINCHECK_LOCAL_JOBS=waatch`, and again `RAINCHECK_LOCAL_JOBS=","`, runs no job, writes no stamp, sends one notice with job `preflight` whose text contains the bad value, and returns 1; a start one hour later with a corrected value runs the jobs.
18. With `RAINCHECK_LOCAL_JOBS=watch` and every watch job stamped for the key, a start runs nothing and returns 0, and `status` shows `ebay: not selected` and `deals: not selected`.

### Retries (D53, D60)

19. After an attempt where `deals` and `watch-103538` succeeded and `ebay` failed, the next attempt in the same window executes only `ebay`.
20. After an attempt where `ebay` and `deals` succeeded and `watch-103538` exited 1, the next attempt executes only `watch-103538` and never `deals` (the critical case: a retry never resends the digest).
21. A job that fails at every start is executed at each of the starts 19:00, 20:00, 21:00, 22:00, and 23:00 EST on 2026-12-20, and the start at 00:00 EST on 2026-12-21 does not execute it for key 2026-12-20.
22. `run_attempt` returns 1 when a selected job is still pending after the attempt, and 0 when none is.

### Outcomes (D55, D60, D62)

23. `watch-103538` exiting 3 writes a stamp with outcome `finished_with_errors`, sends one notice with `will_retry` false, and is not executed again in that window.
24. Any job exiting 0 writes outcome `ok` and sends no notice.
25. A job exiting 1, a job exiting 2, a job exiting -15 (killed by a signal), `ebay` exiting 3, `watch-103538` exiting 4, a timed-out job, and a job that could not start are each `failed`: no stamp, and one notice with `will_retry` true at a 20:00 EST start and false at a 23:00 EST start.
26. `deals` exiting 4 writes a stamp with outcome `sent_then_failed`, sends one notice with `will_retry` false, and is not executed again in that window.
27. `deals` exiting 1 writes no stamp and is executed again at the next start.
28. Across 5 simulated hourly starts with every combination of `ebay` and `watch-103538` failing or succeeding, `deals` is never executed after an attempt in which it exited 0 or 4.

### The lock (D56)

29. While a test holds `flock` on `STATE_DIR/runner.lock` from a second open file description, `run_attempt` executes no job, notifies nothing, logs the line `another RainCheck run is in progress; exiting`, and returns 0.
30. After a child process that held the lock is killed with `SIGKILL`, the next `run_attempt` takes the lock and runs (no stale lock).
31. The lock is released after `run_attempt` returns, including when a job raised inside the fake executor.

### Database preflight (D49)

32. When the preflight fails (missing database, `SchemaVersionError`, or `sqlite3.OperationalError`), no job executes, no stamp is written, one notice with job `preflight` is sent, and `run_attempt` returns 1.
33. The real preflight against a database seeded at schema version 6 in `tmp_path` passes, and against a missing path fails with a message containing `python3 src/db.py --seed`.

### Watch config

34. When `load_watch_config` raises `WatchConfigError`, `ebay` and `deals` still run, no watch stamp is written, one notice with job `watch-config` is sent, and the attempt returns 1.
35. When every listed watch job has a stamp but the config now lists a new brand, the new brand's job runs in the next attempt of that window.

### Notifications (D55, D59, D63)

36. Every notice carries `day`, `job`, `outcome`, `exit_code`, `output_tail`, and `will_retry`; for a timeout the outcome is `failed` and the notice text says `timed out after 1800 seconds`.
37. A job failing at three hourly starts produces three notices, one per start, and a fourth start at which it succeeds produces none.
38. The real notifier calls `sendemail.send_email` once per notice with the subject `RainCheck problem: <job> <outcome> for <day>`; under `RAINCHECK_DRY_RUN=1` (set by `tests/conftest.py`) the email is printed and no SMTP connection is attempted; the text body contains the path of `runner.log`; and the HTML body of a notice whose `output_tail` contains `<script>` contains `&lt;script&gt;` and not `<script>`.
39. When `send_email` returns False, and again when it raises `smtplib.SMTPAuthenticationError`, the attempt continues to the next job, stamp state is unchanged, the return value is unchanged, and `runner.log` has one line saying the notice could not be emailed (with the exception class name in the second case).
40. With `SENDER_PASSWORD=sekrit-value` in the environment, no notice subject or body produced by a failing attempt contains `sekrit-value`.

### Execution and logs (real child processes, no network; D61, D66)

41. A child script that prints `hello` and exits 0 gives `exit_code` 0, and `hello` is appended to `runner.log` between the job's start and end lines.
42. A child script that exits 3 gives `exit_code` 3, and the end line reads `exit=3`.
43. A child that sleeps longer than a test timeout of 1 second is stopped, gives `timed_out` true and `exit_code` None, the end line reads `exit=timeout`, and no process from its process group is left running.
44. `output_tail` holds only the last 20 lines this child wrote in this attempt (earlier content of `runner.log` never appears in it), and a `\x1b` character in the output is replaced by a space.
45. A job whose executable path does not exist gives `exit_code` None, `timed_out` false, and an `output_tail` naming `FileNotFoundError`.
46. After two attempts, `runner.log` still contains the first attempt's lines (appended, never truncated), and no code path in the runner deletes or truncates `runner.log` or `launchd.log`.

### launchd agent and install (D50, D61, D64, D65)

47. `render_plist` output parses with `plistlib.loads` and has the label `com.raincheck.local-runner`, `RunAtLoad` true, `WorkingDirectory` equal to the given repository root, and `ProgramArguments` equal to `[python, <repo>/src/local_runner.py, "run"]` with `python` exactly as given (a symlink path stays unresolved).
48. The plist's `StartCalendarInterval` is `[{"Minute": 0}]`, and it has no `StartInterval` and no `KeepAlive` key.
49. `StandardOutPath` and `StandardErrorPath` are both `<log_dir>/launchd.log`.
50. The plist contains no `EnvironmentVariables` key and none of the strings `PASSWORD`, `SECRET`, or `CLIENT_ID`.
51. `install` (with a repository root outside the protected folders) writes the plist into an injected LaunchAgents folder and runs exactly two commands in order, `["launchctl", "bootout", "gui/<uid>/com.raincheck.local-runner"]` and then `["launchctl", "bootstrap", "gui/<uid>", <plist path>]` (amended by D69; see criterion 72); `uninstall` runs exactly `["launchctl", "bootout", "gui/<uid>/com.raincheck.local-runner"]`, deletes the plist, leaves stamps and logs, and exits 0 when the agent is not loaded.
52. With a fake home folder, `install` from a repository root under `<home>/Desktop`, `<home>/Documents`, `<home>/Downloads`, or `<home>/Library/Mobile Documents` exits 1, prints a message that names the README's move step, writes no plist, and runs no `launchctl` command.

### Command line

53. `local_runner.main(["run"])` before `opens_at` exits 0 and executes nothing; `main(["run", "--now"])` at the same moment executes every pending job.
54. `local_runner.main(["status"])` prints the window key, its opening and closing times, and one line per job showing `pending`, `done <outcome>`, or `not selected`; it takes no lock (it works while a test holds the lock) and exits 0.
55. An unknown command exits 2 with a usage message.
56. A static check (parsing imports with `ast`) finds no import of `boto3`, `botocore`, or `lambda_handler` in the runner, so it cannot upload the local database (D49).
57. Every file the runner writes during the test suite is under `tmp_path`, checked by an autouse fixture that fails if `~/Library/Application Support/RainCheck`, `~/Library/Logs/RainCheck`, or `~/Library/LaunchAgents/com.raincheck.local-runner.plist` is created or modified during a test.

### Deal job exit code (D62)

58. When `send_email` returns True and recording the shown deals then raises, `yahoo_scrape.main` exits 4 and the existing "Post-send listing batch recording failed" log line is still written.
59. When the digest is sent and an item failed, and again when an unexpected exception is raised after the send, `yahoo_scrape.main` exits 4; when `send_email` returns False, and for every failure before the send, it still exits 1; the preview paths are unchanged.
60. The Lambda's `_run_jobs` returns a failure when `yahoo_scrape.main` raises `SystemExit(4)`.

### Documentation

61. `README.md` has a "Running daily on your Mac (RC-25)" section that contains: the one-time step to move the checkout out of `~/Desktop` before install (D64); the `install`, `uninstall`, `status`, and `run --now` commands; `STATE_DIR` and `LOG_DIR` with `runner.log` and `launchd.log`; that the run opens at 09:00 JST (19:00 EST, 20:00 EDT) and closes at local midnight, with no catch-up of a missed evening; how to rerun a job by deleting its stamp; that the local database is never uploaded (D49); and `RAINCHECK_LOCAL_JOBS=watch` as the step for when AWS returns (D67); the deal job's description mentions exit 4; a docs test checks each of those strings.

## Edge cases

- **Empty results:** no tracked items, or no brands in the watch config: the jobs exit 0 as today, so they are stamped `ok`; a config with zero brands selects no watch jobs.
- **`None` or missing values:** `RAINCHECK_STATE_DIR` or `RAINCHECK_LOG_DIR` set to an empty string falls back to the default; an empty `RAINCHECK_LOCAL_JOBS` selects every job; missing Gmail keys make the deal job fail inside `sendemail` (a `KeyError`, logged by class name, exit 1, retried) and make every notice fail, which is written to `runner.log`.
- **Network failure:** each job handles its own; a job that exits non-zero is `failed` and retried at the next hour.
  Wi-Fi not yet up right after login is the common case: the `RunAtLoad` start fails, and the next hourly start succeeds.
- **Sleep during a run:** the child is suspended with the Mac; its network calls then time out on wake, the job fails, and the next hourly start retries it.
  A Power Nap dark wake can start the runner briefly; the same rule applies.
- **A kill after the digest was sent:** a timeout, a power loss, or a force-quit between Gmail accepting the message and the child exiting leaves no exit 0 or 4, so the next start resends the digest; D62 accepts this rare case.
- **A whole evening with the Mac closed (confirmed by Nick):** if the Mac is closed or off from 19:00 EST (20:00 EDT) to local midnight, that day has no run and no notice, and the next morning does not catch up, because it is a new local date whose window opens that evening (criterion 4).
- **A failure late in the window:** a job that first fails at 23:00 EST gets no retry that day; its notice says `will_retry` false.
- **Clock or zone change:** each start recomputes the window from the current time and zone; travelling across zones can shift the window by the zone difference.
- **Malformed input:** an unreadable stamp counts as complete (criterion 9); a bad `RAINCHECK_LOCAL_JOBS` is a preflight failure (criterion 17); an invalid watch config is a `watch-config` notice (criterion 34).
- **Duplicates:** two runners at once are prevented by the lock (criteria 29 to 31); launchd never starts the same agent twice concurrently.
- **Dry run left on:** if `.env` sets `RAINCHECK_DRY_RUN`, the digest and the notices are printed into `runner.log`, and the deal job is stamped `ok`; the runner logs `DRY RUN is on: no email is sent` at the start of every attempt so the log shows why no email arrived.
- **The review page marker is unacknowledged:** every watch run exits 3 (D47), so Nick gets an email every day until he runs `--ack`.
- **First local run:** the fresh database makes the first digest larger than usual (see "Facts found while planning").

## Review amendment (2026-12-20)

The first review requested changes: two paths could send the digest twice, plus smaller problems.
This section wins wherever it differs from the text above.

### Decisions

- **D68 (review question 1, protecting "never resend" when files cannot be written):** option A, check before sending.
  Options considered: A, prove the `deals` stamp can be written before starting the job, and skip the job when it cannot; B, run the job as before and only fall back and warn afterwards.
  Applied in "Reserving the deals stamp" and criteria 66 to 69.
- **D69 (review question 2, `install` when already installed):** option A, `install` boots out any installed copy first.
  Options considered: A, boot out and then bootstrap; B, fail with a hint to run `uninstall`.
  Applied in "The launchd agent" and criteria 51 and 72.

### Stopping the runner stops its job

Jobs run in their own session, so a signal sent to the runner never reaches them.
Before this amendment, a stopped runner left its job running with no stamp, so `deals` could send the digest and the next start would send it again.

- The `run` command handles `SIGTERM` (sent by `launchctl bootout`, logout, and shutdown), `SIGINT` (Ctrl-C), and `SIGHUP` (closing the terminal window).
- While a job is running, the signal stops the job's whole process group exactly as a timeout does: `SIGTERM`, up to 10 seconds, then `SIGKILL`.
- If the job nevertheless finished with a complete outcome (for example `deals` exits 0 or 4), its stamp is written before the runner exits.
- A signal that arrives between a job's exit and its stamp never prevents that stamp.
- No later job starts, no notice is sent (a stop is deliberate), one line in `runner.log` names the signal, and the runner exits with 128 plus the signal number: 143, 130, or 129.
- More signals during this cleanup are ignored.
- The previous signal handlers are restored when `main` returns.
- `SIGKILL` and a power loss cannot be handled; D62 already accepts them.

### Reserving the deals stamp (D68)

Before `deals` starts, the runner writes `STATE_DIR/stamps/<key>.deals.reserve`: 4096 bytes, flushed with `fsync`.
This file is not a stamp, so it never counts as complete.

- If the reserve cannot be written (`OSError`), `deals` is not started, the later jobs still run, and one notice is sent with job `deals`, outcome `failed`, and text that says the digest was not sent because its completion stamp could not be saved, plus the error class name.
  The job stays pending and is tried again at the next hourly start.
- After a complete outcome, the stamp is written as before and the reserve is deleted.
- If writing the stamp fails, the reserve is renamed onto the stamp path.
  A rename needs no new disk space, and an existing stamp file counts as complete whatever it contains (criterion 9), so the digest is not resent.
  The notice has outcome `stamp_failed` and `will_retry` false.
- If the rename fails too, the notice has outcome `stamp_failed` and says plainly that the digest was sent and may be sent again, and how to prevent it: free disk space, or set `RAINCHECK_LOCAL_JOBS=watch`.
- After a failed outcome the reserve is deleted, and a failure to delete it is ignored; a leftover reserve is overwritten by the next start.

Only `deals` needs a reserve, because the other jobs are safe to rerun.

### Acceptance criteria added

62. With a real runner process running a real `deals` child that would write a marker file after a few seconds, `SIGTERM`, `SIGINT`, and `SIGHUP` to the runner each make it exit 143, 130, and 129; the child's process group is gone, the marker file is never written, no stamp and no reserve remain, and a following start runs `deals`.
63. When the signalled `deals` child catches `SIGTERM` and exits 0, its `ok` stamp exists after the runner exits, and the next start does not run `deals`.
64. After a signal, no later job starts, no notice is sent, and `runner.log` has one line naming the signal; the lock is free.
65. If reading the output tail or writing the end line fails with `OSError` after the child exited, `execute` still returns the child's real exit code, so `deals` exiting 0 is stamped and not run again.
66. When the reserve cannot be written, `deals` is not executed, no `deals` stamp exists, the other jobs run, one `deals` notice says the digest was not sent, and `run_attempt` returns 1; a later start with a writable folder runs `deals` once.
67. When `os.replace` of the temporary stamp file fails after `deals` exits 0 or 4 but the reserve can be renamed, the stamp exists, the notice is `stamp_failed` with `will_retry` false, the next start does not run `deals`, and `status` shows the job as done.
68. When both fail, the notice text says the digest may be sent again and contains `RAINCHECK_LOCAL_JOBS=watch`.
69. After a normal attempt no `.reserve` file remains, and a leftover `.reserve` file alone does not count as complete.
70. When the log folder cannot be written, `run` does not crash: runner lines go to stderr and problems are still emailed.
    When the state folder or the lock file cannot be opened, one notice with job `preflight` naming the error class is sent, no job runs, and the exit code is 1.
71. `system_zone` returns the named zone for `TZ=Asia/Tokyo`, for `TZ=:Asia/Tokyo`, and for an absolute `TZ=/usr/share/zoneinfo/Asia/Tokyo`; without `TZ` it reads an injectable `localtime` symlink path, by default `/etc/localtime`; with neither usable it returns the current fixed offset.
72. `install` runs `bootout` before it writes the plist, continues when `bootout` returns non-zero, and exits 1 with a message to run `install` again when `bootstrap` fails.
    Running `install` twice succeeds.
73. A `subprocess.TimeoutExpired` or `OSError` from `launchctl` makes `install` and `uninstall` exit 1 with a one-line error and no traceback; a failed `uninstall` keeps the plist.
74. `install` also refuses when a protected folder is itself a symlink and the checkout is inside its target.
75. The README says a failing job gets at most 5 attempts in winter and 4 in summer, that rerunning `install` replaces the installed copy, and that `install` and `uninstall` stop a run in progress.

### Second review pass (2026-12-20)

No design decision changed; these close the remaining gaps the re-review found.

- **A job that exits just before it is killed keeps its real exit code.**
  On macOS, signalling a process group whose only process has exited but has not been waited for raises `PermissionError`, not `ProcessLookupError`.
  Both mean there is nothing left to stop, so the runner always goes on to wait for the job.
- **Order in a run attempt:** the window check now comes before the lock, so a broken state folder cannot send an email every hour outside the window.
  This replaces the order of steps 1 and 2 in "Run attempt".

76. When the `deals` child has already exited 0 (or 4) but has not been waited for at the moment the runner decides to stop it, both for a stop signal and for a timeout, `execute` returns the real exit code with `timed_out` false, the stamp is written, and the next start does not run `deals`.
77. When a stop suppresses a notice, `runner.log` has a line with the notice's job, outcome, and, for `stamp_failed`, its full text including how to prevent a resend.
78. When `install` cannot create its folders or write the plist (`OSError`), it exits 1 with one line that says the agent is not installed and to run `install` again, and it does not run `bootstrap`.
79. The signal handlers that were in place before `main(["run"])` are restored when it returns and when the preflight raises; a signal during the preflight runs no job, sends no notice, and exits with 128 plus the signal number.
80. With the state folder unusable, a start before `opens_at` sends no notice and exits 0.
81. The README says stopping the runner stops its job, and names the one exception: a stop between Gmail accepting the digest and the job finishing can still lead to a second digest.

### Edge case accepted

If the disk fills up while `deals` is running, the job itself may fail to report exit 4 after sending, because it cannot write its own output.
The reserve makes this unlikely, since the disk had space when the job started, and it is the same class of rare loss that D62 accepts.

## Test plan

- **No fixtures from the network.**
  Fake jobs are `Job` records whose executor returns scripted `JobResult`s; a fake clock is a list of instants; a fake notifier records notices; a fake preflight returns success or a message.
- **Real child processes** (criteria 41 to 46) run tiny Python scripts written into `tmp_path` with `sys.executable`; they make no network call and send no email.
- **Watch config:** tests write a TOML file with `tests/rc24b_config.py` and point the loader at it.
- **Database:** criterion 33 seeds a version 6 database in `tmp_path` with the existing `seeded_db` fixture; no test touches `src/raincheck.db`.
- **Lock:** criteria 29 and 30 hold the lock from the test process or from a child process started with `sys.executable`.
- **launchd:** `plistlib.loads` on the rendered bytes; `launchctl` is never run; the injected command runner records calls; criterion 52 uses a fake home folder in `tmp_path`.
- **Email:** criteria 38 and 39 replace `sendemail.send_email` or rely on `RAINCHECK_DRY_RUN=1`; no test opens an SMTP connection.
- **Deal exit code:** criteria 58 to 60 reuse the existing `yahoo_scrape` test fixtures (`fake_http`, `seeded_db`, `sent_emails`) and the Lambda test helpers.
- **Isolation:** the new autouse fixture in `tests/conftest.py` sets `RAINCHECK_STATE_DIR` and `RAINCHECK_LOG_DIR` and removes `RAINCHECK_LOCAL_JOBS`, and criterion 57's guard fails a test that writes under `~/Library`.

### Verification plan (verifier stage)

With `RAINCHECK_DRY_RUN=1`, `RAINCHECK_DB_PATH`, `RAINCHECK_STATE_DIR`, and `RAINCHECK_LOG_DIR` all pointing at a throwaway folder, and a freshly seeded database:

1. `.venv/bin/python src/local_runner.py run --now` runs the three jobs against the live sites (read-only Yahoo GETs, eBay Browse calls only if eBay keys are present), writes the stamps, and prints dry-run notice emails into `runner.log` for any failure; the digest is printed, not sent.
2. A second `run --now` executes nothing and exits 0.
3. Deleting only the `watch-103538` stamp and running again executes only the watch job.
4. With `RAINCHECK_LOCAL_JOBS=waatch`, `run --now` runs nothing and writes a dry-run `preflight` notice; with `RAINCHECK_LOCAL_JOBS=watch` and fresh stamps, only the watch job runs.
5. Two `run --now` started at once: one runs, the other logs the lock line and exits 0.
6. `status` shows every job's state.
7. The rendered plist passes `plutil -lint`.
8. `install` from the worktree, which is under `~/Desktop`, refuses with the move message before any `launchctl` call.

The real LaunchAgent install happens with Nick after merge, not by the verifier, because it changes his login items and needs the checkout moved first (D64).
That session checks `launchctl print gui/<uid>/com.raincheck.local-runner` and `launchd.log`, a sleep-and-wake catch-up, and a shutdown-and-login catch-up.

## Shared-file conflicts

None of `src/schema.sql`, `src/db.py`, or `src/catalog.json` is changed, so RC-25 can run in parallel with a feature that touches them.
`src/yahoo_scrape.py` changes (D62), so RC-25 must not run in parallel with RC-24e, which parks the deal code.
`tests/conftest.py`, `README.md`, `docs/BACKLOG.md`, `AGENTS.md`, and `CLAUDE.md` are commonly edited files; merge conflicts there are likely but small.

## Open questions

None; all 11 are settled as D57 to D67, and Nick confirmed the consequence of D57 plus D58.
The review raised two more, settled as D68 and D69.

## Rollback

Run `python src/local_runner.py uninstall` (or `launchctl bootout gui/<uid>/com.raincheck.local-runner` and delete `~/Library/LaunchAgents/com.raincheck.local-runner.plist`), then revert the pull request.
Deleting `~/Library/Application Support/RainCheck/` and `~/Library/Logs/RainCheck/` removes every stamp, the lock file, and the logs; nothing else is written outside the repository.
The local database is untouched by a rollback, there is no schema change, and the Lambda and S3 are unaffected.
Reverting also restores exit 1 for post-send failures in `src/yahoo_scrape.py`, which the Lambda already treats the same way as 4.
Moving the checkout back to `~/Desktop` is not needed for a rollback.
