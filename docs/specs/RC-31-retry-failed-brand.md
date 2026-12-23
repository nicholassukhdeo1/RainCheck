# RC-31: Try a failed brand again an hour later

**Status:** Approved by Nick on 2026-12-23 (D100, D101)
**Backlog item:** RC-31, see `docs/BACKLOG.md`

## Summary

When some brands cannot be checked in the daily run, the next hourly start checks only those brands again.
What it finds comes in a second email whose subject says that it is a retry.

## Motivation

On 2026-12-22 the Mac was on battery and kept falling asleep during the run.
The Rick Owens check lost its connection, the other five brands were emailed at 7:50 PM, and Rick Owens was not tried again.
`src/local_runner.py` counts exit code 3 from the watch job as done for the day (`classify`), so nothing was left to retry.

Nick chose a retry over keeping the Mac awake (D100), and wants the subject to say that the email comes from a run that failed at first.

## Behavior

1. The first run works as today: the brands that worked are emailed at once, and the email names the ones that could not be checked.
   That line now adds "RainCheck will try again within the next hours."
2. The next hourly start checks **only** the brands that failed.
3. If a brand works this time, its new listings are sent in one email with this subject:

   `RainCheck RETRY: 4 listings with bids - Rick Owens - 2026-12-22`

   The brand names come after the count, and the count uses the same words as the normal email.
4. The first line of that email says: "These brands could not be checked in today's first run: Rick Owens."
5. A listing that was already emailed is never repeated, because the retry uses the same record of emailed listings.
6. With two failed brands, the one that works is emailed and only the other is tried again.
7. A brand gets at most 3 retries after the first run, one per hourly start.
   Then RainCheck gives up for the day, and one problem notice names the brands that were missed.
   A failed retry before that sends no notice of its own.
8. A retry that works but finds nothing new still sends a short email: `RainCheck RETRY: nothing new with bids - Rick Owens - 2026-12-22`.
9. If every brand fails, nothing was sent, so the whole run is repeated as today, with a normal subject.

## Scope

**Out of scope:**

- Keeping the Mac awake.
- Retrying a gate error or a review page failure, which are not connection problems.
- Any change to the eBay and deal jobs.

## Design

### How the runner knows what failed

- The runner gives the watch job a file to write: `watch_run.py --all-brands --email --failed-file <path>`.
  The file is `<state folder>/stamps/<day>.watch-failed.json` and holds the Yahoo brand IDs that failed.
- The runner counts the retries in its own file, `<day>.watch-retry-count.json`, and adds one **before** each retry starts, so a crash can never cause endless tries.
- The job writes it only after the email was sent and only when a brand failed, by writing a temporary file and renaming it.
- The watch job's completion stamp is written as today, so the first email can never be sent twice.
- At the next start, a file with brands in it adds one more job, `watch-retry`, with its own stamp.
  It runs `watch_run.py --all-brands --email --retry --failed-file <path>`, which reads the file, checks those brands, and writes back the ones that still fail.
- An empty or missing file means there is nothing to retry.
  When the last brand is done, the job's stamp is written.
- The file belongs to one day, so yesterday's failures are never retried in today's run.

If the file cannot be written, the brand is not retried that day, and the log and the problem notice say so.
That is what happens today, and it can never send an email twice.

### Details settled while planning the tests

These follow from the rules above and change none of them.

- **No promise that cannot be kept:** the runner passes `--failed-file` to the first run only when another hourly start fits before midnight.
  Without it, the email says "could not be checked today." as before, so a run by hand is unchanged too.
  One limit is accepted: a first run that starts before the last hourly start and ends after it has already made the promise.
  Its notice then says "Will retry today: no" and names the brand, and the retry is stamped as given up.
- **What the retry email names:** the subject and the first line name the brands that worked this time.
  A brand that failed again gets its own line, "Kapital still could not be checked.", without a promise.
- **Exit codes of a retry** are those of a normal run: 1 when nothing was sent, 3 when it was sent but a brand failed again.
- **When `watch-retry` is stamped:** when no brand is left, or when RainCheck gives up.
  It gives up after the third retry, or earlier when no other start fits before midnight.
- **The file could not be updated after a retry was sent:** its list is then unchanged, which cannot happen otherwise, so the runner stamps the job and reports it.
- **Notices during retries:** none while a brand is still waiting, except when the email was sent but not recorded (exit 4).
  A retry that leaves no brand waiting but had another problem, such as a gate error, sends the usual notice.
- **Exit 4 while a brand still fails:** the notice about the unrecorded email is sent, and only the brand still in the file is tried again.
  The same holds for the first run, whose notice then says that a retry comes.
- **The counter cannot be saved:** the retry does not run, and a notice says so, as for the completion stamp today.
  A damaged counter counts as used up, so RainCheck gives up with its usual notice and stamp.
- **The stamp's reserved space (D68)** is set aside for `watch-retry` too, because it sends email.
- **Only unknown brand IDs in the file** means there is nothing to retry: no job, no stamp, and no notice.
- **`watch` taken out of `RAINCHECK_LOCAL_JOBS`** also stops a waiting retry.
- **Old retry files of the same day** (list, count, and stamp) are removed before a first run starts, for example after its stamp was deleted by hand.
- **The time limit** of `watch-retry` is computed from the brands it checks.

### The subject

`build_daily_email` gets an optional list of retried brands.
With it, the subject starts with `RainCheck RETRY: `, in the same place as `RainCheck PREVIEW: `.
The reminder about a failed review page still comes first after that.

### Files touched

| File | Change |
| --- | --- |
| `src/watch_run.py` | `--failed-file` and `--retry` |
| `src/watch/bids_email.py` | The retry subject and first line, and the new words in the first email |
| `src/state_files.py` | New: the shared atomic JSON write, and the failed-brands file |
| `src/local_runner.py` | The `watch-retry` job, its stamp, its line in `status`, and the notice's "Will retry today" |
| `README.md`, `docs/usage.md`, `docs/BACKLOG.md`, `CLAUDE.md`, `AGENTS.md` | The new behavior |
| Tests | See "Test plan" |

### Schema changes and migration

None.

## Acceptance criteria

1. When one of two brands raises a connection error, the email is sent, the file holds only the failed brand's ID, and the exit code is 3.
2. When every brand works, when no brand works, when the email is not sent, and in a dry run, no file is written.
3. After criterion 1, the next attempt requests only the failed brand's pages from Yahoo.
4. That attempt's email has the subject `RainCheck RETRY: <count> - <brands> - <date>` and names the brands in its first line, in the HTML and the text.
5. A listing already emailed in the first run is not in the retry email, also when both brands find it.
6. After a retry that worked, `watch-retry` has a stamp, and the next hourly start requests nothing.
7. When two brands failed and one works in the retry, it is emailed, and the next attempt checks only the other.
8. A retry in which every brand fails again sends no listings email and writes no stamp, so the next start tries again.
9. After the third failed retry, no more pages are requested that day, exactly one notice names the missed brands, and `watch-retry` is stamped.
   The first and second failed retries send no notice.
10. A retry that finds nothing new sends one email with the subject from "Behavior" step 8.
11. A retry whose email was sent but could not be recorded (exit 4) is stamped and not repeated for the brands that worked.
12. A file from an earlier day, an empty file, and a brand ID that is no longer in the config are ignored; a damaged file is logged and not retried.
13. If the file cannot be written, the watch stamp is still written and the notice says that the brand will not be retried.
14. The first run's problem notice says "Will retry today: yes, at the next hourly start" when a retry is due.
15. `local_runner.py status` shows a waiting retry and its brands by name.
16. `--retry` without `--all-brands`, `--email`, and `--failed-file` is refused before any fetch.
17. A day without failures gives the same requests, email, and stamps as before.

## Edge cases

- **The Mac is asleep at the next hour:** macOS starts the runner when it wakes up, as it does for the first run.
- **Midnight:** the day's window closes at local midnight, so no retry starts after it.
  A first run that starts late can therefore have fewer than 3 retries, and the giving-up notice is then sent after the last start that fits.
- **The Mac stays off until the next day:** no giving-up notice is sent, because nothing ran.
  The first email and notice already named the brand.
- **The Mac falls asleep during the retry too:** the brand fails again and waits for the next start.
- **The next day:** the new day's run covers every brand, and an old retry is dropped.

## Test plan

Tests use the runner's existing fake jobs and clock, and the fake Yahoo pages from `tests/rc24_pages.py`.
One end-to-end test runs the real runner twice against a temporary database, with Yahoo and Gmail replaced: the first start loses one brand's connection, and the second start recovers it.
This reproduces the failure of 2026-12-22 and is written first.

## Shared-file conflicts

`src/schema.sql`, `src/db.py`, and `src/catalog.json` are not touched.
RC-30 also changes `src/watch_run.py` and `src/watch/bids_email.py`, so the two are built one after the other.

## Settled questions

Nick answered both on 2026-12-23 (D101) and gave no reasons.

| Question | Choice | Not chosen |
| --- | --- | --- |
| When does it stop trying? | After 3 retries, about 3 hours | Every hour while the day's window is open, until midnight |
| What if a retry finds nothing new? | Send a short email | Stay silent |

The accepted cost of the first choice: an outage longer than about 3 hours means that the brand is missed that day.

## Rollback

Revert the merge and pull.
A leftover `watch-failed.json` file is ignored by the older code.
