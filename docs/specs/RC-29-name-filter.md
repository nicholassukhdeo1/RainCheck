# RC-29: A loose filter for name searches

**Status:** Approved by Nick on 2026-12-23 (D96)

## Goal

Keep the real pieces that name searches find, drop the car parts and vouchers, and so make name searches usable for Kapital and Undercover.

On 2026-12-23 the searches found 1,997 Kapital, 1,283 Number Nine, and 850 Vetements listings that were not on the brands' own pages.
Many are real, but the seller did not add the brand's tag.
Others only share a word with the brand: `アンダーカバー` is also a car's undercover panel, and `キャピタル` is also "capital".

## Behavior

1. The filter is a new gate, `name_match`, for every brand that has `name_searches`.
   A brand without them has no such gate.
2. A listing that Yahoo files under the brand always passes.
   That means it is on the brand page, or its Yahoo record carries the brand's ID.
3. Any other listing passes only if both are true:
   - its category path includes one of the clothing sections, or it has no category path;
   - its title contains the brand's name or one of the brand's `name_searches`, anywhere in the title.
4. Titles are compared without case, character width, spaces, punctuation, accents, or the long vowel mark `ー`.
   So `NUMBER(N)INE`, `リック・オウエンス`, `VÊTEMENTS`, and `ナンバ-ナイン` all match.
5. The clothing sections are a list in `config/watches.toml`: `[clothing] section_ids`, holding Fashion (23000), Accessories and Watches (23140), and Outdoor Wear (24802).
   The section is required as soon as one brand has `name_searches`.
6. The email's footer counts what the filter removed as "unrelated", for brands with name searches only.
7. Name searches are turned on for Undercover and for Kapital.
   `"KOUNTRY"` is searched in quotation marks: without them Yahoo also matches "country", which gave 113,393 results instead of 178.
   Quotation marks are not needed for the other names, because there Yahoo's extra matches are the brand's other spellings.

## Why loose

Nick chose this over also requiring the name near the start of the title.
That would block more junk, but it would lose collabs that name the other brand first, such as a Supreme x Number (N)ine sweatpant that had 13 bids.
Better filters come later.

## Known limits

- A seller who lists brand names as keywords still gets through.
- Real pieces filed outside these sections, without the brand's tag, are dropped.
- Outdoor Wear lets an unrelated brand, "Marmot Capital", through for Kapital (11 listings on 2026-12-23).
  It is included because a real pair of Visvim gloves with 2 bids was filed there.
- A misspelled name without the brand's tag is dropped.

## No schema change

The gate's results use the existing `watch_gate_results` table, and the database stays at version 7.

## Files

`src/watch/gates.py`, `src/watch/pipeline.py`, `src/watch/config.py`, `src/watch/listing.py`, `src/watch/yahoo_source.py`, `src/watch/keywords.py`, `src/watch/bids_email.py`, `src/watch_run.py`, `config/watches.toml`, `README.md`, `docs/BACKLOG.md`, `CLAUDE.md`, `AGENTS.md`, and tests.
