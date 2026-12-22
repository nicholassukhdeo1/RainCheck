# RC-28: Several name searches per brand, and each listing once

**Status:** Approved by Nick on 2026-12-22 (D94)

## Goal

Rick Owens is searched under every name sellers use for it, and no listing appears twice, in one email or on a later day.

On 2026-12-22 the Rick Owens brand page had 8 listings with bids after the women's filter.
Searching "rick owens" added 5, "リックオウエンス" added 1, and "DRKSHDW" (the diffusion line) added 1.

## Behavior

1. `name_searches` in `config/watches.toml` is a list of texts, and replaces the single `name_search` of RC-27.
   Rick Owens has `["rick owens", "リックオウエンス", "DRKSHDW"]`, and Visvim has `["visvim"]`.
   A brand without it, or with an empty list, reads only its brand page.
   Two texts that differ only in case or character width are an error.
2. The brand page is read first, then each search in the listed order, each with its own page limit.
   Each listing is kept once per brand, exactly as in RC-27: the copy with more bids, and the earlier source on a tie.
3. If any of them cannot be read, the brand counts as not checked, as in RC-27.
4. A search that returns nothing at all is named in the email's footer.
5. **A listing that matches several brands has one row in the email**, and the row names all of those brands.
   It shows the bids and price that the first of those brands read.
   The subject counts it once, and it has one photo.
   Each brand's footer line still counts it, so the line still matches what that brand's searches found.
6. **A listing is emailed once, whichever brand finds it.**
   One that was emailed under one brand is not emailed again when a second brand finds it later.
7. The daily runner's time limit for the watch job grows with each search.

## No schema change

The database stays at version 7.
`watch_emailed_listings` keeps a row for each brand that had the listing in the email, and the check before a send looks at every brand's rows.

## Known limits

- A listing passes if any brand's checks let it through.
  For example, an Undercover jacket below Undercover's ¥8,000 minimum is still emailed if its title also says "Rick Owens".
- The same item listed again under a new auction ID counts as a new listing.

## Files

`src/watch/config.py`, `src/watch/yahoo_source.py`, `src/watch/bids_email.py`, `src/watch_run.py`, `src/db.py`, `src/local_runner.py`, `config/watches.toml`, `README.md`, `docs/usage.md`, `docs/database.md`, `docs/BACKLOG.md`, `CLAUDE.md`, `AGENTS.md`, and tests.
