# RC-27: Search a brand's name across all of Yahoo

**Status:** Approved by Nick on 2026-12-22 ("Let's just implement this"), with D91, D92, and D93

## Goal

RainCheck finds a brand's listings even when the seller did not tag them with the brand.
Today it reads only the brand tag's page inside Yahoo's Fashion section.
On 2026-12-22 that page had 1 Visvim listing with a bid, and a search for "visvim" across the whole site had 7 others.

## Decisions

- **D91:** the search covers all of Yahoo Auctions, like the search bar on the home page, not only Fashion.
- **D92:** listings that the seller tagged as another brand are kept, because dropping them could lose good collaborations.
  Unwanted ones are removed with the brand's negative keywords.
- **D93:** Visvim gets it first, and other brands are turned on later, one at a time.
- **Still open:** what to do with whole sections of unrelated items, such as vehicle parts for "undercover".
  Visvim does not need it.

## Behavior

1. A brand in `config/watches.toml` may have `name_search`, the text to search for.
   Visvim's is `"visvim"`.
   A brand without it works exactly as before.
2. For a brand with `name_search`, a run reads the brand tag's page first and then the name search, both sorted by most bids.
   It needs both: the one tagged listing with a bid did not have "visvim" in its title.
3. The name search follows more pages by the same rule as the brand page, with its own limit of 5 pages.
4. A listing on both is kept once, and the second one counts as a duplicate.
   The brand page's copy is kept, unless the name search shows more bids: a bid placed between the two reads must not be lost.
   The combined list is sorted by most bids, and ties keep the brand page's listings first.
5. Every gate then runs on the combined list: women's categories, negative keywords, and the minimum price if the brand has one.
6. The run's stored counts, the email's footer, and the page-limit warning cover both sources together.
   The footer says that a name search was included, and warns when it returned nothing at all, because Yahoo's search may have changed.
7. If either source cannot be read, the brand counts as failed for that run, exactly as today.
   The email names it, and its listings come with the next email, so a half-read brand never looks complete.

8. The daily runner's time limit for the watch job grows with each name search, as it does with each brand.

## No schema change

The database stays at version 7.
A listing that was already emailed is not emailed again, whichever source finds it.

## Known limits

- The search depends on how Yahoo matches words.
  "visvim" and "ビズビム" returned the same number of results, but "ヴィズヴィム" returned fewer.
- Yahoo sometimes returns a listing whose title does not contain the name.
- Listings with neither the tag nor the name are still missed.

## Files

`src/watch/config.py`, `src/watch/yahoo_source.py`, `src/watch_run.py`, `src/watch/bids_email.py`, `src/local_runner.py`, `config/watches.toml`, `README.md`, `docs/BACKLOG.md`, `CLAUDE.md`, `AGENTS.md`, and tests.
