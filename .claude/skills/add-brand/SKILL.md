---
name: add-brand
description: Add a brand to RainCheck, or add or change a brand's name searches. Use whenever the user proposes a new brand to watch (Issey Miyake, Hysteric Glamour), asks which spellings to search for, or asks whether a search needs quotation marks.
---

# Add a brand to RainCheck

Never guess a brand's search texts: measure them with `src/brand_check.py`.
It reads Yahoo slowly, changes nothing, and sends nothing.

## 1. Get what only the user can give

- **The brand page:** the number after `brand_id=` in its Yahoo address.
- **A minimum price,** if they want one.
  Never guess it, and never reuse another brand's (D87).
- **Known trouble:** fakes, unwanted collabs, or trusted sellers only.
  A brand with many fakes can have a category limit, price and bid rules, and banned or trusted sellers, as Chrome Hearts has (RC-30); Supreme uses price and bid rules alone (D105, D106).
  Never put a seller ID in this repository, because it is public; `src/seller_hash.py` turns a seller's page address into the lines for the config.

## 2. Find the spellings

```bash
python src/brand_check.py <brand_id>
```

This lists the most common words in the brand page's titles.
Pick every way sellers write the name: English, Japanese, and lines of the brand such as DRKSHDW or KOUNTRY.
It also lists women's categories that `config/watches.toml` does not have yet.

If few titles name the brand, the brand ID is probably wrong, so stop and ask.

## 3. Test the spellings and the quotation marks

```bash
python src/brand_check.py <brand_id> --name "<Name>" --spelling "<one>" --spelling "<two>"
```

Give every spelling you found, without quotation marks.
The check then:

1. counts each spelling and keeps the three most common (D95);
2. searches for each one **with and without quotation marks**;
3. shows which extra listings with bids the real filters keep and drop (D96);
4. prints the `name_searches` line for the config.

**How it decides on quotation marks:** without them, Yahoo adds similar words.
That is good when it adds the brand's other spellings, and bad when it adds another word.
`KOUNTRY` found 113,393 listings, nearly all "country", and `"KOUNTRY"` found 178 real ones.
So the check uses them only when fewer than 80% of the first page's titles name the brand and quotation marks raise that share.

Read the kept and dropped lists yourself, because the 80% rule is only a guide:

- A real piece under "Dropped" means that the filter is too strict for this brand.
- A lot of junk under "Kept" means that it needs skip words.
- The check reads one page per search, so "no extra listings today" does not mean that a spelling is useless.
  Never compare spellings by listings with bids alone.

## 4. Propose it

Show the user the spellings with their percentages, the quotation mark results, and the kept and dropped listings.
Ask about every skip word: each list change needs their approval (D14).

## 5. Make the change

In a worktree, never in the main checkout (D70):

1. Add the brand to `config/watches.toml`, with a comment for anything surprising.
2. Update the pinned settings in `tests/test_watched_brands.py`, `tests/test_rc24b_config.py`, `tests/test_rc27_name_search.py`, and `tests/test_rc24c2b_item_types.py`, and for a brand with price and bid rules also `tests/test_rc30c_chrome_hearts_on.py`.
3. Update the brand lists in `README.md`, `CLAUDE.md`, and `AGENTS.md`.
4. Run all the tests, then the real daily command on a copy of the database with the sender replaced, adding `--website-day` with today's date.
5. Check the website's short titles of the new brand (RC-34e), with the copy's path and the brand's config key:

   ```bash
   RAINCHECK_DB_PATH=<the copy> python -c '
   import sys; sys.path.insert(0, "src")
   import db
   from watch import short_title
   from watch.config import load_watch_config
   brands = load_watch_config().config.brands
   brand = brands["<key>"]
   for row in db.get_website_rows():
       if row["yahoo_brand_id"] == brand.yahoo_brand_id:
           short = short_title.short_title(row["title"], brand, brands.values())
           print(short, "|", short_title.title_size(row["title"], brand), "|", row["title"])
   '
   ```

   The brand's name and name searches are removed from titles without any change to the code.
   If a title still repeats the brand in another spelling, add it to `BRAND_SPELLINGS` in `src/watch/title_words.py`.
   If a name search is a line of the brand that should stay in the title, as `matty boy` does, add it to `PRODUCT_LINES`.
   Show the user the short titles beside the full ones.
6. Open a pull request, and save the decision on the Notion page "Design Decisions".

## Be gentle with Yahoo

On 2026-12-22, dozens of quick requests were followed by over an hour of errors on every listing page.

- Load one page at a time, and never run two checks at once.
- If the check stops with an error, wait an hour instead of retrying, and do not switch to another connection to get around it.
- The check refuses to run after 18:00, because the daily run at 19:00 needs the same pages.
