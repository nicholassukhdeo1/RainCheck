# RC-26: One daily email for every brand

**Status:** Approved by Nick on 2026-12-22 with layout B (D89)

## Goal

Nick gets one bids email a day that holds every watched brand, instead of one email per brand (D88).

## Behavior

1. `watch_run.py --all-brands` checks every brand in `config/watches.toml`, in file order, and combines with `--email`, `--preview`, or `--send-preview`.
   `--yahoo-brand-id N` keeps working for one brand.
2. Each brand still gets its own stored run and its own review page, exactly as today.
3. After the last brand, one email is sent with every new listing in one list, most bids first across all brands, and the brand name on each row (D89).
4. The subject counts the listings across all brands, for example `RainCheck: 27 listings with bids - 2026-12-22`.
5. The footer has one line per brand with its counts, so each brand can still be compared with its Yahoo page.
6. When no brand has anything new, one short "nothing new with bids" email is sent (D73), so quiet brands never add emails.
7. Every listing in the email is marked as emailed in one database transaction, after Gmail accepts the email.
   Either all of them are marked or none are.
8. The photo limit (60 downloads and 300 seconds) applies to each brand, not to the whole email, so later brands do not lose their photos.
9. The daily runner starts one job named `watch` with one daily stamp, instead of one job per brand.
   Its time limit must allow for every brand.
   On the day of the upgrade, a brand whose old stamp exists must not have its listings sent twice; the emailed-listings table already prevents that.

## When one brand cannot be read

The email goes out with the other brands, and its first line names the brand that failed, for example `Kapital could not be checked today`.
Nothing from that brand is marked, so its listings come in the next day's email.
If every brand fails, nothing is sent and the runner tries again the next hour, as today.

The alternative is to hold the whole email and try again every hour until all brands work.
It keeps everything together, but one broken brand page would delay every brand.

## No schema change

The database stays at version 7: `watch_emailed_listings` already stores the brand and run of each listing.
`recording_watch_emails` in `src/db.py` replaces `recording_watch_email` and accepts several brands at once.

## Limits

Gmail hides the end of an email whose HTML is over about 102 KB.
The 27 rows of 2026-12-22 take about 25 KB, so that is roughly 100 new listings in one day.

## Layout (D89)

Nick chose one list over a section per brand, so the most wanted items are always on top.
Listings with the same number of bids keep the order of the brands in the config file, then the order of the Yahoo page.

## Files

`src/watch_run.py`, `src/watch/bids_email.py`, `src/db.py`, `src/local_runner.py`, `README.md`, `CLAUDE.md`, `AGENTS.md`, and tests.
