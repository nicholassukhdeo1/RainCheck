# RC-30: Watch Chrome Hearts under Nick's own rule

**Status:** Draft, waiting for Nick's approval
**Backlog item:** RC-30, new; the proposed entry is at the end of this file

## Summary

Chrome Hearts joins the daily email, limited to men's clothing that enough people bid on at a high enough price.
Five sellers are banned, and one trusted store skips every rule.

## Motivation

Chrome Hearts was left out because many of its listings with bids are fakes (D84).
On 2026-12-23 Nick settled a rule that makes it usable (D97, D98).

What one snapshot that day showed:

| Source | Records read | With bids | Fit the price and bid rule |
| --- | --- | --- | --- |
| Men's page | 100 (page 1) | 20 | 7: three type A, four type B |
| Searches `クロムハーツ` and `"chrome hearts"` | 200 each | the same 192 | 64 more, nearly all jewelry, eyewear, wallets, and bags |

- After the five bans, the men's page keeps its three type A listings: ¥681,000 with 37 bids, ¥82,000 with 3, and ¥80,000 with 1.
- Of the 64 others, only one was men's clothing: a jacket whose title says `クロムハーツ 風` ("Chrome Hearts style").
- The trusted store had 3 listings with bids: a glasses frame at ¥63,800, a ring at ¥33,001, and a pendant at ¥11,273.
  None had the brand's Yahoo tag, and all were filed under fashion accessories, so only its bypass can let them through.

## Settled rules

1. Only men's clothing is watched.
2. A listing must fit one of two types, by its **current** price, and every limit is strict:
   - **Type A:** more than ¥35,000 and more than 0 bids.
   - **Type B:** more than ¥10,000 and more than 5 bids.
3. The rules hold for every Chrome Hearts listing, whichever brand's search finds it.
4. The sources are the men's page plus whole-site name searches.
5. The men's page's `その他` (other) subsection is kept, so a ring or tracksuit filed there can pass.
6. Five sellers are banned.
7. The trusted store bypasses every requirement: price, bids rule, clothing only, women's, skip words, and brand name.
8. Seller lists are stored as one-way hashes in `config/watches.toml`.
   Known and accepted cost: someone who already has a seller ID can check whether it is listed.

**How this spec reads "men's clothing":** the brand's men's section (2084237910) and Yahoo's general `メンズファッション` section (23176).
Men's shoes (`メンズシューズ`, 23200) are a separate section and are left out.
Both general IDs come from the repository's saved pages: `tests/fixtures/yahoo/brand_page_live.html` and `tests/fixtures/rc24/most_bid_rick_owens_2026-11-28.html`.
There, `ジャケット、上着` (23196) sits under 23176.

## Scope

**Out of scope:**

- Judging photos, and fake detection beyond these rules.
- Using these price and bid limits for any other brand.
- A trusted-sellers-only brand such as Supreme (D86).
- Marking the trusted store's rows in the email; the footer counts them.
- Checking more than once a day.

## Design

### The config

Every new setting is optional and per brand, so any brand can use it later.

```toml
[brands.chrome_hearts]
name = "Chrome Hearts"
yahoo_brand_id = "100710"
category_page_id = 2084237910                # read this section's page instead of the Fashion brand page
only_category_ids = [2084237910, 23176]      # 男性用 under クロムハーツ, メンズファッション
name_searches = ["クロムハーツ", "chrome hearts"]  # the third spelling is measured in RC-30c
strict_everywhere = true                     # other brands must respect these rules too

[[brands.chrome_hearts.price_bid_rules]]     # type A; a listing must fit at least one rule
price_above_yen = 35000
bids_above = 0

[[brands.chrome_hearts.price_bid_rules]]     # type B
price_above_yen = 10000
bids_above = 5

[[brands.chrome_hearts.banned_sellers]]      # five of these
id_sha256 = "<64 lowercase hex characters>"
note = "replica seller 1"
added = 2026-12-23

[[brands.chrome_hearts.trusted_sellers]]     # one of these
id_sha256 = "<64 lowercase hex characters>"
note = "trusted store 1"
added = 2026-12-23
```

`price_bid_rules` is separate from `min_price_yen`, which is one inclusive limit that ignores bids.
A brand may use one or the other, not both, so there is never a question of which limit applies.

### Reading the men's page

- `fetch_most_bid_listings` gets an optional `category_page_id`.
  With it, the first source is `https://auctions.yahoo.co.jp/category/list/<category>/<brand>?select=3&mode=3&b=<start>&n=100&nockie=1`.
- Paging, merging, and errors stay as they are.
- Listings on this page get the brand's tag, as brand page listings do today, so `name_match` always passes them.
- `name_match` itself does not change: its shortcut for tagged listings is safe, because the category rule below is a separate gate.

### The gates

A listing still passes only if every gate passes, and every result is still stored (D24).

| Gate | Runs for | Fails a listing when |
| --- | --- | --- |
| `category_match` | a brand with `only_category_ids` | none of the IDs is in its category path, or it has no category data |
| `price_bids` | a brand with `price_bid_rules` | it fits none of the rules |
| `banned_seller` | a brand with `banned_sellers` | its seller's hash is listed, or it has no seller ID |
| `strict_brand` | every brand except the strict one | it is a Chrome Hearts listing and fails any of Chrome Hearts' own gates |

- `category_match` is needed because the existing clothing sections include jewelry and accessories.
- **A missing seller ID fails.**
  If Yahoo ever renames that field, all bans would otherwise stop working without a sign.
  The footer counts these listings separately, so an empty Chrome Hearts section explains itself.
- `strict_brand` recognizes a Chrome Hearts listing by its Yahoo tag or its men's section; question 3 asks whether the title counts too.
- `strict_brand` uses Chrome Hearts' gates with the trusted store's bypass included, so it never removes that store's Chrome Hearts listing.

### The trusted store's bypass

For a brand with trusted sellers, each of its gates is wrapped.
When a trusted seller's listing would fail, the wrapper returns a pass with a reason such as `trusted seller, skipped: ¥11,273 with 1 bid fits no rule`.

The database checks that a stored survivor passed every gate (`_validate_watch_run` in `src/db.py`).
Wrapping keeps that true, and the stored reasons still show what was skipped.
A gate that raises an error still fails, because a bug must not be hidden.

The bypass belongs to the brand that lists the seller.
The same store's Rick Owens listing goes through the normal Rick Owens gates.

### Adding a seller

`python src/seller_hash.py` asks for a seller page's address and prints the lines for the config:

```toml
id_sha256 = "..."
note = "describe without naming the seller"
added = 2026-12-23
```

- The address is typed at a prompt, not as an argument, so it does not stay in the shell's history.
- The hash is SHA-256 of the ID exactly as Yahoo writes it; upper and lower case matter.
- The command uses no network, and no message it prints contains the ID.
- IDs shorter than 20 characters are refused, because a short one could be guessed from its hash.

### The email and the review page

- The brand's footer line also counts: outside its categories, failed the price and bid rule, banned sellers, seller unknown, and passed as a trusted seller.
  Each count appears only for a brand with that setting.
- Another brand's footer line says how many listings `strict_brand` removed, only when that is above zero.
- The review page gets a section, "Removed by seller", with the photo, title, and reason of each banned or unknown-seller listing.
  A ban's reason is its note, for example `banned seller: replica seller 1`.
- Listings removed by category or by the price and bid rule are counted and stored but get no card, because there are about 190 a day.

### Schema changes and migration

None.
Results go into the existing `watch_gate_results` table, and the database stays at version 7.

### Files touched, in three pull requests

Each piece is safe to merge alone, and no email changes before the last one.
They run one after another, because they share the config and gate files.

| Piece | What it adds | Files |
| --- | --- | --- |
| **RC-30a** | Seller lists: ban, trust, hash command, review section | `src/watch/config.py`, `gates.py`, `pipeline.py`, `bids_email.py`, and `review_page.py`; `src/watch_run.py`; new `src/seller_hash.py`; `README.md`; tests |
| **RC-30b** | Category page, category limit, price and bid rules, `strict_everywhere` | the same `src/watch/` files except `review_page.py`, plus `yahoo_source.py`; `src/watch_run.py`; `src/brand_check.py` (reads the category page when the brand has one); `README.md`; tests |
| **RC-30c** | Turns Chrome Hearts on | `config/watches.toml`, pinned settings in tests, `README.md`, `CLAUDE.md`, `AGENTS.md`, `docs/BACKLOG.md`, `.claude/skills/add-brand/SKILL.md` |

`src/local_runner.py` needs no change: its time limit already grows with each brand and name search.

**Steps for RC-30c**, before 18:00 and with pauses between Yahoo pages:

1. Nick runs the hash command for the six sellers.
2. Measure the third most common spelling with `src/brand_check.py` (D95), and show Nick the result.
3. Run one `--preview` for Chrome Hearts, and compare it with the table under "Motivation".

## Acceptance criteria

All tests use made-up seller IDs.

**Sellers (RC-30a)**

1. A listing whose seller ID hashes to a `banned_sellers` entry fails `banned_seller` with the reason `banned seller: <note>`.
2. The same ID with one letter's case changed is not banned.
3. For a brand with banned sellers, a listing without a seller ID fails with the reason `seller unknown`; a brand without them has no such gate.
4. A trusted seller's listing with 1 bid passes even when it fails the women's, skip word, name, and minimum price gates, and each skipped gate is stored as passed with a reason starting `trusted seller, skipped: `.
5. The bypass has no effect on a brand that does not list the seller.
6. If a gate raises on a trusted seller's listing, the result is stored as an error and the listing does not pass.
7. A run with a trusted survivor is stored by `record_watch_run` without an error, and every stored reason is at most 80 characters.
8. The config is rejected when a hash is not 64 lowercase hex characters, a hash repeats in one brand (including once as banned and once as trusted), or a note is blank, longer than 40 characters, or contains 20 or more ASCII letters and digits in a row.
9. `seller_hash.py` prints a valid entry for a seller page address, with or without a trailing slash or a query string.
10. For any other text, or an ID under 20 characters, it exits with 1 and its output does not contain the text.
11. After a run with a banned, a trusted, and an unknown seller, no made-up ID appears in stdout, stderr, the log, the email, the review page, or any database table.
12. The review page shows a card for each banned or unknown-seller listing, and none for a trusted one.
13. A repository test fails if any tracked file contains a Yahoo seller page address with an ID.

**Page, categories, and price rules (RC-30b)**

14. With `category_page_id`, the first page requested is the address in "Reading the men's page", and the Fashion brand page is never requested.
15. A listing from that page gets the brand's ID, also when a later search saw it with more bids.
16. With `only_category_ids = [2084237910, 23176]`, paths under `男性用` (including its `その他`) and under `メンズファッション` pass; `メンズシューズ`, `ファッション小物`, `アクセサリー、時計`, and a listing without category data fail, even with the brand's tag.
17. `price_bids` gives these results:

    | Price | Bids | Result |
    | --- | --- | --- |
    | ¥35,000 | 1 | fails |
    | ¥35,001 | 1 | passes |
    | ¥10,000 | 20 | fails |
    | ¥10,001 | 5 | fails |
    | ¥10,001 | 6 | passes |

18. The buy-now price never affects `price_bids`.
19. A Rick Owens search result with Chrome Hearts' tag, at ¥20,000 with 1 bid, fails `strict_brand` for Rick Owens; at ¥36,000 with 1 bid in `メンズファッション`, it passes that gate.
20. A listing without the tag or the men's section passes `strict_brand`; this depends on question 3.
    A trusted seller's listing with the tag always passes it.
21. The config is rejected when a brand has both `min_price_yen` and `price_bid_rules`, when a rule repeats, or when `category_page_id` is not in `only_category_ids`.
22. The footer shows each new count as described, and a gate error is never counted as a removal.
23. With no brand using the new settings, the email, funnel line, and stored gates are the same as before.

**Chrome Hearts on (RC-30c)**

24. The committed config has the two rules above, five banned sellers, one trusted seller, and three name searches for Chrome Hearts.
25. No other brand has `price_bid_rules`, and Undercover is still the only brand with a minimum price.
26. One `--all-brands` run gives one email that includes Chrome Hearts, with a listing found by two brands on one row.

## Edge cases

- **Empty results:** an empty men's page or search behaves as today, and an empty search is named in the footer.
- **Network failure or a changed page:** Chrome Hearts is named as not checked, and the other brands still go out.
- **Duplicates:** the men's page listings are in the searches too, and each is kept once with its newest bid count.

## Known limits

- Yahoo is read once a day, so an auction that crosses a limit after its last check is missed.
  For example, one at ¥9,000 during the run that ends that night at ¥50,000 is never emailed.
- A real piece filed outside the two sections, for example under accessories, is dropped unless the trusted store sells it.
- A banned seller who opens a new account is unknown again.
- The numbers above are one snapshot.

## Test plan

Built pages from `tests/rc24_pages.py` and listings from `tests/rc24b_html.py` are enough, so no new saved Yahoo page is needed.
The saved pages have had their sellers removed, so seller tests add a made-up `seller.userId`.

## Shared-file conflicts

`src/schema.sql`, `src/db.py`, and `src/catalog.json` are not touched.
RC-24c2 changes the same config, gate, email, and review page files, so it must not run at the same time.

## Open questions

### 1. Does the trusted store's bypass include listings with 0 bids?

Everything else is already bypassed.
Today, listings with 0 bids are dropped before any gate, and reading stops at the first page that has one.

**Option A: at least 1 bid is still needed.**

- Strength: it works with this spec as written; all 3 of the store's listings with bids, such as the ¥11,273 pendant, get through.
- Strength: a bid shows that someone else wants the piece, and the email stays a list of listings with bids.
- Cost: a piece nobody has bid on stays invisible.
  If the ¥63,800 glasses frame had 0 bids, you would hear about it only on the first daily run after a bid, or never if the only bid came in the last hours.

**Option B: 0 bids is fine too.**

- Strength: you see everything the store lists, early, including quiet pieces such as a frame with no competition.
- Cost: it needs a separate item after this one.
  The store's own page must be read, and its address needs the real seller ID, which cannot be recovered from a hash, so the ID would also live in a private file on the Mac.
- Cost: the database only accepts listings with at least 1 bid, so it needs version 8 and a migration.
- Cost: the first email could hold the store's whole stock; how many that is has not been measured.

### 2. Should `風` ("-style") be a skip word for Chrome Hearts?

Rick Owens already has it, with the exceptions `風合い` (texture) and `防風` (windproof).

**Option A: add it, with the same two exceptions.**

- Strength: it removes the one lookalike that would otherwise pass, the `クロムハーツ 風` jacket.
- Strength: each removal is on the review page with its photo, so a mistake is visible.
- Cost: `風` is also in ordinary words such as `和風` (Japanese-style), so a real piece described that way is removed from the email.

**Option B: leave it out and watch the first emails.**

- Strength: no real piece is lost to a word that was seen on only 1 of the 64 extra listings.
- Cost: that jacket, and others like it, would be emailed until you add the word.

### 3. When another brand's search finds a listing, what makes it a Chrome Hearts listing?

Your rule must hold whatever finds the listing, so the other brands need a way to recognize one.
How often this happens has not been measured.

**Option A: Yahoo's tag or the men's section.**

- Strength: a real Rick Owens jacket whose seller only adds "chrome hearts" as a search keyword is still judged as Rick Owens.
- Cost: an untagged Chrome Hearts tee at ¥9,000 with 2 bids that also says "Rick Owens" could be emailed under Rick Owens.
  Untagged listings are real: none of the trusted store's 3 had the tag.

**Option B: the tag, the section, or the name in the title.**

- Strength: that untagged tee is caught, so the rule holds as widely as possible.
- Cost: the real Rick Owens jacket with the extra keyword is now held to Chrome Hearts' limits, so at ¥20,000 with 3 bids it is dropped.
  The footer counts it, but it is not on the review page.

### 4. Do the five bans cover only Chrome Hearts, or every brand?

**Option A: only Chrome Hearts.**

- Strength: a ban affects only the brand you judged the seller on, and a real Undercover piece from the same account still arrives.
- Cost: if one of them sells a fake Vetements hoodie, it can be emailed.

**Option B: every brand.**

- Strength: one list protects all seven brands, and later ones; these sellers accounted for all four type B listings on the men's page.
- Cost: a real piece of another brand from them is lost, though it is shown on the review page.
- Cost: a listing with no seller ID would then be dropped for every brand, not only Chrome Hearts.

With B, `banned_sellers` moves to the top level of the config, and criteria 3 and 23 change to match.

## Proposed backlog entry

> ### RC-30: Watch Chrome Hearts under Nick's own rule
>
> - **Size:** M, in three pull requests (RC-30a, RC-30b, RC-30c)
> - **Depends on:** RC-29 merged
> - **Touches:** see docs/specs/RC-30-chrome-hearts.md; `src/watch/`, `src/watch_run.py`, new `src/seller_hash.py`, `src/brand_check.py`, `config/watches.toml`, `README.md`, tests (no schema change)
> - **Why:** Chrome Hearts has many fakes with bids, so bids above 0 is not enough for it (D84).
> - **Scope:** Only men's clothing, only above two price and bid limits, without five banned sellers, and with one trusted store that skips every rule (D97, D98).
>   Seller lists are stored as hashes, because the repository is public.

## Rollback

Remove the `[brands.chrome_hearts]` entry, and the next run no longer reads it.
Stored runs stay valid, because nothing in the database changed.
