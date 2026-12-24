# RC-34e: Short titles and sizes on the website

**Status:** Approved by Nick on 2026-12-23
**Backlog item:** RC-34 in `docs/BACKLOG.md`, which gets a line for this piece

## Summary

Each listing on the website gets a short English title under its photo, such as `Visvim Purser Deck Jacket`, and its size on the next line.
Word rules on the Mac make the title, and the nightly seller lookup finds sizes that the title does not give.

## Motivation

The page shows no title today, so the photo is the only sign of what a listing is.
Sellers fill their titles with words such as "brand new", "starts at 1 yen", and the brand written twice, and Nick wants only the words that identify the product.

## Decisions already made

| | Decision |
| --- | --- |
| D120 | Our own word rules shorten titles, in English, with no model and no paid API; without a clean translation the title is `[brand] [type]` |
| D121 | The size is its own line under the title, looked for in the title, the description, and wherever else it can be found |
| D118 | Auction pages are opened only after the daily check, never by a price update |

The seller's full title shows when the pointer is held over the short one.

## Scope

**In scope:** the short title, the size line, and one database upgrade for sizes found on auction pages.

**Out of scope:**

- The email, the review pages, the gates, and the order menu.
- Filtering or sorting by size, and converting sizes (a Visvim 2 stays `2`).
- Sizes read from photos, and clothing measurements such as chest width.
- A second crawler, or any new kind of request to Yahoo.

## Pull requests

| Piece | Content | Database upgrade |
| --- | --- | --- |
| **RC-34e1** | The short title, and the size when the title gives it | None |
| **RC-34e2** | Sizes from auction pages, inside the nightly lookup | Version 9 to 10 |

RC-34e1 is useful alone: 62 of today's 94 listings give a size in their title.

## What the rules do with real titles

A prototype ran on the 94 listings that were on the page on 2026-12-23:

| Result | Listings |
| --- | --- |
| A short title with at least one identifying word | 87 |
| Only `[brand] [type]` | 5 |
| Only `[brand]`, because the type is unclear too | 2 |

These numbers flatter the rules, because the word lists were written while looking at the same titles.
On 9 other listings that had passed the gates earlier, 7 got a short title and 2 fell back.
So expect more fallbacks for new listings at first, and fewer as words are added.

"With an identifying word" does not mean perfect: the table shows some that lost a word.

| Seller's title | Short title | Size line | Note |
| --- | --- | --- | --- |
| 【100円スタート】 SUPREME シュプリーム x THE NORTH FACE 19SS ARC LOGO FLEECE DENALI JACKET フリース デナリ ジャケット サイズM | Supreme x The North Face Arc Logo Fleece Denali Jacket 19SS | Size M | 5 lines, so the end is cut |
| 美品 CHROME HEARTS クロムハーツ レザー クロスパッチ デニムパンツ ジーンズ ボタンフライ イエロー 38 | Chrome Hearts Leather Cross Patch Jeans | Size 38 | |
| VISVIM PURSER DECK ジャケット　サイズ5 ダメージ加工　チャコールグレー | Visvim Purser Deck Jacket | Size 5 | |
| Rick Owens/リックオウエンス 24SS Lido Low Sneaks ローカットスニーカー/41 /080 | Rick Owens Lido Low Sneaks 24SS | Size 41 | |
| 【新品同様】Dr.Martens ドクターマーチン 43066001 RICK OWENS QUAD MEGALACE ミュール UK7 メンズ | Rick Owens x Dr. Martens Quad Megalace Mules | Size UK 7 | |
| アンダーカバー　UNDERCOVER　ワイヤー　ツイード　パンツ　96年　サイズＬ | Undercover Wire Tweed Pants | Size L | All translated |
| 希少 KAPITAL KOUNTRY ワッペンスナフキン バッグ | Kapital Patch Snufkin Bag | Size 58 x 32 x 20 cm | No size line until RC-34e2 |
| 幻のシープスキンレザー！国内正規品最終入荷分！歴代ナンバー1！廃盤品！クロムハーツ STIFF レザーダウンベスト | Chrome Hearts Stiff Down Vest | Size M | `Size unknown` until RC-34e2 |
| CHROME HEARTS/クロムハーツ SBT BAND/SBT バンドリング/21号 /000 | Chrome Hearts SBT Band Ring | Size 21 | |
| ★ KAPITAL キャピタル ベスト アウター 切りっぱなしデザイン 裏起毛 重ね着 日本製 カジュアル ブラウン系 2 メンズ | Kapital Vest | Size 2 | Fallback: nothing to translate |
| 1円スタート！　良品　超激レア　Supreme × Nike SB Dunk High Red Stars 28.5cm 307385-161 | Supreme x Nike SB Dunk High Stars | Size 28.5 cm | Bad: "Red" is part of the name, but colors are dropped |
| Supreme x north face bones ヌプシ Black M Jacket | Supreme x The North Face Bones Jacket | Size M | Weak: loses "Nuptse", which is only in Japanese |
| UNKNOWN イギリス製 英国製 US ARMY 米軍 M-51タイプ モッズコート コットンサテン 綿100%裏ボア ミリタリーパーカーRRL HRM 45RPM KAPITAL | Kapital Mod Coat | Size unknown | Stuffed with other brands: fallback |
| helmut lang coated denim jacket drkshdw rick owens raf simons archive ann | Rick Owens Jacket | Size unknown | Bad: probably a Helmut Lang jacket |
| 新品 42 リックオウエンス RICK OWENS クリーパー レザーブーツ デニム スニーカー Tシャツ DRKSHDW ビートル トラクター | Rick Owens | Size 42 | Stuffed with types: brand only |

The Helmut Lang row shows the limit: the rules shorten what a seller wrote, and cannot tell whether it is true.

## Design: the short title (RC-34e1)

### The rules

The parts are always in this order: brand, `x` partner, product words with the type, season.

1. **Clean:** make full-width letters normal, and separate a brand from the text glued to it.
2. **Cut stuffing:** a run of four or more type words without a gap, such as `シャツニットパンツパーカー`, is removed.
3. **Take out** the brand, partner, season, size, colors, product codes, and seller filler.
4. **English first:** if English words are left, they are the product words, in the seller's order.
   They are usually the product's real name, such as `GEOBASKET JUMBOLACE`.
5. **Otherwise translate:** up to three Japanese words from our list, such as `ウール` (Wool).
6. **Add the type** from our list if no type word is there yet, such as `ジャケット` (Jacket).
   Repeated words are shown once.

A Japanese word that is not in the lists is left out, so the short title never contains Japanese letters.
An unknown English word is kept, because product names cannot all be listed; the cost is an occasional odd word.

- **Partners are kept**, such as `x Nike`, because they change what the item is and what it is worth.
  Only partners in our list are shown, also when the seller wrote no `x`.
- **Seasons are kept**, last and in one form: `04ss` and `F/W25` become `04SS` and `25FW`.
  Collectors of these brands tell versions apart by season: `Undercover Leather Jacket` says much less than `Undercover Leather Jacket 97AW`.
  Being last, the season is also what a cut title loses first.

### When a title falls back

The title is `[brand] [type]` when any of these hold:

- Nothing is left after rule 3, nothing can be translated, and there is no partner.
  With a partner, `Rick Owens x Dr. Martens` is a title of its own.
- **Several kinds:** the type rule of RC-24c2b finds more than one of shoes, bottoms, tops, bags, and accessories.
- **Several garments:** more than two different kinds of one type, such as shirt, coat, and vest.
- **Several brands:** another brand from a short list, such as Helmut Lang, or two partners.
- More than seven product words are left.

The type is the seller's own word if there is one (`Vest`), otherwise `Shoes`, `Bottoms`, `Top`, `Bag`, or `Accessory`.
When the type is unclear too, the title is the brand alone, because a guessed type could be wrong.
A fallback title has no partner and no season, so it is exactly the form Nick asked for.

### Added after the first review (2026-12-23)

The review tried 140 made-up titles and found confident wrong answers, so these points were made exact:

- A wrong size is worse than `Size unknown`: a number that belongs to a measurement, a model, a feature, or a count is not a size.
- Halves are read whole (`43 1/2`), and `2XL` to `4XL` are sizes.
- `サイズ表記` (the label's size) counts, and `実寸M` or `M相当` (fits like M) does not.
- What comes with a garment does not change its type: `ベルト付き コート` (a coat with a belt) is a coat.
- The limit of seven product words counts the type word.

### Where the words live

The words are in one new file, `src/watch/title_words.py`, which holds only lists: filler, colors, types, translations, partners, other brands, extra brand spellings, and spellings to tidy (`jkt` is `Jacket`).
Brand names and their usual spellings come from `config/watches.toml`, so a new brand works at once.

The general type words of `src/watch/item_type.py` are in code for the same reason: they are language, not settings.
It also has a practical benefit: the website restarts by itself when a pull changes a Python file, but not for a TOML file.

**These lists never remove a listing**, so they are not skip lists, and D14 does not require Nick to approve each word.
They still change only through a pull request that he merges, and that pull request shows each changed title before and after.
To change a word, Nick names the listing and the title he expected.

### Computed when the page is drawn

Nothing is stored: the short title is made from the stored full title each time.
All 94 take about 30 milliseconds, and a corrected word fixes every listing at once.

## Design: the size

### Which source is trusted

The first source that gives a size wins:

| | Source | Example | Why here |
| --- | --- | --- | --- |
| 1 | The title | `サイズ2`, `size43`, `UK7`, `28.5cm`, or `M` standing alone | The brand's own size in the seller's words, and it needs no request |
| 2 | The description | `サイズは42です。`, `■サイズ2：約バスト116cm` | Also the seller's words, but longer text is easier to misread |
| 3 | Yahoo's size field | `M` | Picked from a fixed list that has no Visvim `2` |
| 4 | The last part of the category path | `Mサイズ` | The same kind of fixed list |
| 5 | A bag's measurements | `マチ20cm,高さ32cm,幅58cm` | Only for bags, which have no other size |

One Visvim shirt says `2` in its title and description, while Yahoo's field says `M`.
`2` is what the shirt's own label says, so it is shown.

**In a title**, sizes are read from the surest form to the least sure: a number or letter beside `サイズ` or `size`, a region (`US`, `UK`, `EU`, `IT`, `JP`), centimeters from 22 to 32, `21号`, a letter alone, and a number alone.
A number alone counts only if it is 1 to 5 or 28 to 56, and not in `Air Jordan 5`, `No.1`, a price, a count, a date, or a code.
`S/S` and `L/S` are sleeves, not sizes.

**In a description**, a line that starts with `サイズ` or `size` counts, or a line that holds only a size (`US M`).
Otherwise `サイズ4` inside a sentence counts only if the description names exactly one such size.
Sentences such as "サイズが合わない" (does not fit) hold no value, so they never match.

A search list's category path rarely holds a size: 1 of 100 listings in the saved Rick Owens list.
The auction page has the same path, so lists are not read for sizes.

### The line

| Situation | Line |
| --- | --- |
| Size known | `Size M`, `Size US 9.5`, `Size 27.5 cm`, or `Size 58 x 32 x 20 cm` |
| Unknown, and the type is shoes, bottoms, tops, or unclear | `Size unknown` |
| Unknown, and the type is a bag, an accessory, or an object such as a doll | No line |

`Size unknown` means that no source gave one, or that the page has not been opened yet.

### Layout

From the top: photo, short title, size, price, bids, countdown, seller.

- The title uses the page's 14-pixel text with a line height of 1.35, in 122 pixels.
- It takes at most 4 lines, and a longer one ends in `…`.
  Measured in the page's font, 77 of the 94 titles need at most 3 lines, 12 need 4, and 5 are cut.
- A single word that is wider than the column breaks, so it never touches its neighbor.
- Nothing has a fixed height, so prices in one row may stand at different heights.
  Reserving 4 lines for all would leave a gap under most titles.
- The title and size are `<p>` elements, because the page's script treats every `<div>` as a listing.
- The title is not a link; the photo already is.
- Columns, their width, and the seven per row stay as they are.

## Design: sizes from auction pages (RC-34e2)

Of the 10 saved auction pages, 4 have no size in the title, and their pages give one for 3 of those: a coat, a vest, and a bag.
The fourth, a Kapital vest, has only measurements and shows `Size unknown`.

### One visit, two answers

`src/seller_lookup.py` already opens one auction page per new seller after the daily email.
The same page now gives the size too, and pages are added for listings whose title gives none.
A page opened for either reason saves both answers.

Everything that protects Yahoo stays: at most 40 pages a night, 5 seconds apart, one request each with no second try, 10 minutes in all, and a stop at the first unexpected answer.

The pages of one night are, in this order:

1. Open auctions that the latest read found, whose title gives no size and whose page was not read yet, the one ending soonest first.
2. Sellers who are due by the RC-34d rules and are not covered by step 1, in the order of today.

Sizes come first because a listing is gone in a few days, while a seller's name can come a day later.

### How many pages

| | Pages |
| --- | --- |
| Listings of 2026-12-23 without a size in the title | 32 |
| New sellers those 32 do not cover | 14 |
| **First run** | **46, so two nights** |
| An ordinary night, as an estimate | about 25 |

The estimate assumes about 20 new listings a day, because 15 to 36 of the 94 end on most days.
That is about 7 pages for sizes, 8 for new sellers, and 9 for the weekly refresh.
There is only one day of real numbers so far, so the last line of `runner.log` must be watched for `result=stopped`.

- A size in the title shows at once.
- Other new listings get theirs a few minutes after that evening's email, if the lookup runs.
- A listing first found by a daytime price update waits for that evening.
- One that ends before then keeps `Size unknown`.
- With more than 40 pages, the rest waits a day, and names wait before sizes do.

### What is read and stored

From `props.pageProps.initialState.item.detail.item`: `auctionId`, `description`, `itemSpec.size`, and the last name in `category.path`.

- `auctionId` must be the listing's own, or nothing from the page is saved.
- Only the size is stored, as at most 30 characters made of our own patterns.
  The description is never stored or printed.
- Yahoo's field and the category count only if they match a size pattern: `M`, `28.5cm`, or `Mサイズ`, but not `フリーサイズ` or `その他`.
- A page without a size is stored as read with an empty size, so it is not opened again.
- A size and a seller are independent: if only one of them is usable, that one is saved.
  The count of unusable pages in a row still follows the seller, as now, and a listing without a seller ID counts as usable when its `auctionId` matches.
- A 404 stores nothing.

### Made exact while the tests were written (2026-12-24)

- On Yahoo's page the description is a list of lines, not one text, and the lines can hold HTML entities.
- Two different sizes in one description give no size, even when both lines start with `サイズ`: it is a size chart, or several items.
- The size of a model, of a parcel (`60サイズ`), or of another listing is never the listing's size.
- The length of a strap or handle is never a bag's width or height.
- `website.pages_to_read` also gets the configured brands, because it must know which titles give no size.
- A page about this auction whose seller cannot be used still saves its size.
  In the last line, `skipped` counts it, and `sizes` counts the sizes found.
- An accessory whose title gives no size gets a page too, because a ring has a size.
- If reading a size fails on one page, its seller is still saved, and the next pages are still read.

### Made exact after the first review of RC-34e2 (2026-12-24)

- A list number (`①`, `(1)`, `1.`) before a measurement is never a size.
- Several sizes give none, on one line or on lines below each other.
- Centimeters are a size only for shoes, or when the title's type is unclear, and never for a sole or another part.
- The size of a mannequin or a photo is ignored, and so is an estimate such as `参考サイズ`.
- An empty result never replaces a stored size, and a page without all three size parts stores nothing.

## Files touched

| File | Piece | Change |
| --- | --- | --- |
| `src/watch/short_title.py` (new) | 1 | The title rules, and the size in a title |
| `src/watch/title_words.py` (new) | 1 | The word lists |
| `src/watch/item_type.py` | 1 | `_title_types` becomes public as `title_types`; no change in behavior |
| `src/watch/website.py` | 1, 2 | The two lines and their style; then which pages to open |
| `src/website_server.py` | 1 | Pass the configured brands to the page |
| `src/db.py` | 1, 2 | `get_website_rows` returns `yahoo_brand_id`; then the migration, size queries, and cleanup |
| `src/schema.sql` | 2 | Version 10 |
| `src/watch/yahoo_source.py` | 2 | Read the size facts from the same page |
| `src/seller_lookup.py` | 2 | Open pages for sizes too, and save them |
| `README.md`, `docs/database.md`, `docs/reports.md`, `docs/aws-operations.md`, `docs/BACKLOG.md`, `CLAUDE.md`, `AGENTS.md` | 1, 2 | The two lines, version 10, and the upgrade |
| `.claude/skills/add-brand/SKILL.md` | 1 | Check the short titles of a new brand |
| Tests | 1, 2 | See the test plan |

## Schema changes and migration (RC-34e2)

Version 10 adds one table and changes no existing row:

```sql
-- website_sizes: what an auction's page said about its size (RC-34e). NULL means read, but no size found.
-- A row is deleted with the listing's last row in website_listings.
CREATE TABLE website_sizes (
    auction_id  TEXT PRIMARY KEY NOT NULL,
    size        TEXT CHECK (size IS NULL OR length(size) BETWEEN 1 AND 30),
    read_at     TEXT NOT NULL
);
```

It is not a column of `website_listings`, because those rows are replaced at every read, and one auction can have a row per brand.

**Cleanup:** `_apply_website_changes` also deletes every size without a row in `website_listings`, in the same transaction, as it does for sellers.

**On the Mac**, once, with RC-34e2, and not between 18:30 and the end of the daily check:

1. Stop the runner and the website (`uninstall` for both).
2. Pull `main`.
3. Make a read-only backup in a new folder under `~/RainCheck-backups`, and check its version (9), integrity, foreign keys, and row counts.
4. Copy the backup and run `src/db.py` on the copy.
   Require version 10, the same checks, every old row unchanged, and an empty `website_sizes`.
5. Replace the database with the copy, after checking that no `-journal` or `-wal` file is left.
6. Install the runner and the website again.

Production goes from 5 to 10 in one run when AWS returns.
The AWS upload steps also empty `website_sizes` in the copy.

## Interfaces

- `short_title.short_title(title, brand, partners) -> str`, where `brand` and `partners` are entries of the watch config.
  It is a pure function: no clock, database, or network.
- `short_title.title_size(title, brand) -> str | None`.
- `short_title.page_size(description, size_field, category_name, is_bag) -> str | None`, from RC-34e2.
- `website.listings_html` gets the configured brands as a new keyword argument.
- `website.pages_to_read(listing_rows, seller_rows, now)` replaces the direct use of `sellers_to_read` and returns the pages in order, without the cap.
- `yahoo_source.fetch_auction_page(url, auction_id, seller_id)` replaces `fetch_seller`, with the same errors for the same answers.
- `db.save_website_size(auction_id, size, read_at)` adds or replaces one row, and `db.get_website_rows()` also returns `page_size`.
- The lookup's last line gets one number: `sellers read=12 skipped=1 left=0 sizes=7 result=ok`.
  `read`, `skipped`, and `left` now count pages.

## Safety and privacy

- A title is a stranger's text, so the short and the full title are HTML-escaped, in the text and in `title`.
- The Content-Security-Policy keeps the same rules; only the style's hash changes.
- No output, log, or error message contains a title, a size, a description, an auction address, or a seller.
- Real titles are in this spec without auction IDs or sellers; tests use made-up pages.

## Acceptance criteria

All are tested offline.

**RC-34e1: the title**

1. Each row of the example table gives exactly its short title.
2. For all titles in the tests, the short title starts with the configured brand name and contains no Japanese letter.
3. The brand appears once, whichever spellings the seller used, also when glued to other text (`SUPREMEシュプリームxDickies`).
4. Filler, colors, and product codes such as `RU19F4742-TED2` do not appear.
5. `04ss`, `2019AW`, `F/W25`, `26F/W`, and `1997年秋冬` give `04SS`, `19AW`, `25FW`, `26FW`, and `97AW`, at the end of a title that does not fall back; `S/S` alone gives no season.
6. A known partner appears once as `x Nike`, with or without a cross in the title; an unknown one never gets an `x`.
7. Titles with two kinds of type, three kinds of garment, another brand from the list, two partners, or more than seven product words give `[brand] [type]`.
8. With an unclear type, the title is the brand alone, without a space at the end.
9. `シャツニットパンツパーカースウェットブルゾン` glued together is ignored, so `ステンカラーコート ◆` before it still gives `Coat`.
10. A title of only filler, only symbols, or 1,000 characters gives a title without an error.
11. A title found by two brands uses the brand of the row that the page shows.

**RC-34e1: the size in a title**

12. Each example row whose title holds a size gives that size.
13. `Mサイズ`, `SIZE:50`, `size43`, `US9.5 27.5㎝`, `/41 /080`, `21号`, `黄色XL`, and `サイズＬ` give `M`, `50`, `43`, `US 9.5`, `41`, `21`, `XL`, and `L`.
14. `S/S`, `L/S`, `Air Jordan 5`, `ナンバー1`, `1円`, `1 円`, `3枚`, `2000年代`, `19SS`, `/080`, and `オーバーサイズ` give no size.

**RC-34e1: the page**

15. The title and then the size stand between the photo and the price, and the page has no new form control, button, or link.
16. The seller's full title is the title line's `title` attribute, and a title with `"><script>` appears only escaped in both places.
17. A known size shows `Size M`; without one, clothing, shoes, and an unclear type show `Size unknown`, and bags, accessories, and objects show no line.
18. In a browser, a title of 12 long words takes 4 lines and ends in `…`, one unbroken 60-letter word stays within 122 pixels, and nothing touches a neighbor at full width and at 375 pixels.
19. At full width there are still seven columns of 122 pixels.
20. The order menu, countdowns, and an update that replaces the listings work as before, and new listings get both lines.
21. If the rules raise an error for one title, that listing shows the brand name and no size, and all others are normal.
22. If `config/watches.toml` cannot be read, or a brand is no longer in it, the page still shows those listings, without the title and size lines.
23. The same listings pass the gates and are in the email as before.

**RC-34e2: the upgrade**

24. A version 9 database reaches 10 with every existing value unchanged and an empty `website_sizes`; a fresh database has the same shape, and a second run changes nothing.
25. When a listing's last row is deleted, its size goes in the same transaction; with a second brand's row left, it stays.

**RC-34e2: reading a size**

26. With all sources present, the title wins, then the description, the field, the category, and a bag's measurements; taking away each one gives the next.
27. `サイズは42です。`, `■サイズ2：約バスト116cm`, `【サイズ】M`, a line `US M`, and `希少なサイズ4でブルーです` give `42`, `2`, `M`, `US M`, and `4`.
28. A description that names two sizes in sentences, `サイズが合わない`, or `Mより大きめのサイズ感` gives none.
29. `マチ20cm,高さ32cm,幅58cm` gives `58 x 32 x 20 cm` for a bag and nothing for a jacket; without the depth it gives `58 x 32 cm`, and without the width nothing.
30. A missing or wrongly typed `description`, `itemSpec`, or `category` counts as no size, and the seller is still saved.

**RC-34e2: the lookup**

31. One page saves both the size and the seller, and a seller covered by a size page costs no second request that night.
32. A listing with a size in its title is never opened for its size.
33. Listings that need a size come first, ending soonest first, then the due sellers in today's order.
34. With 46 pages to read, one night makes 40 requests with 5 seconds between them, and the next night the other 6.
35. A page without a size is not opened again for its size; one that answered 404 is tried the next night while the listing is still open and found.
36. A page about another auction saves nothing.
37. A listing without a seller ID gets its size.
38. No page is opened for an ended or missing listing, or for one from the flea market.
39. Every RC-34d criterion about when the lookup starts, what ends it, and price updates still holds.
40. After runs that include failures, a made-up description, title, and auction address appear in no output, log, or notice.

## Edge cases

- **Empty results:** with no page to open, no request is made, as now.
- **Missing values:** a listing without an end time comes last among those that need a size.
- **Network failure:** the lookup ends, sizes already read stay, and the rest wait a day.
- **Malformed input:** covered by criteria 10, 30, and 36.
- **Duplicates:** two listings may get the same short title; photo, size, and price tell them apart.
- **A listing with several sizes for sale:** the title's rules pick one, and the full title shows on hover.
- **A seller edits the title:** the next read stores it, and both lines follow.
- **A phone has no pointer:** the full title is on Yahoo's page, one tap away.
- **Lookup not run that day**, because a brand failed: sizes wait like names do.

## Test plan

- Fixtures: the example table, copied into the tests as plain titles, and made-up auction pages with only the fields above.
  The saved real pages are never committed.
- Unit tests cover the title rules, the title sizes, the page sizes, and the choice of pages.
- One test checks that no word is twice in a list and that no shown text contains Japanese.
- The page's script is tested in Node with `tests/rc34b_dom.js`, as before.
- The verifier checks criteria 18 to 20 in a real browser, and shows Nick every short title of the day beside the full one before the merge.

Tests that change on purpose: those that compare all text of a listing, those that expect version 9 or the exact website tables, and those of `fetch_seller` and the lookup's last line.

## Shared-file conflicts

Yes: `src/db.py` in both pieces and `src/schema.sql` in RC-34e2, so they run one after the other, and alone.
RC-24c2c and RC-33 come before or after them, not beside them.

## Assumptions

Approving the spec accepts these:

- Colors are left out, because they were not chosen; the photo shows them.
- Seasons and known partners are kept.
- An unclear type gives the brand alone, not a guess.
- Unknown English words are kept, and unknown Japanese words are dropped.
- The size is shown as the seller wrote it, never converted.
- Clothing that has only measurements shows `Size unknown`: a chest width is not a size, and turning it into one would be a guess.
- At most 4 title lines, with prices at different heights in one row.
- Sizes are looked up before seller names, within the same 40 pages.

## Open questions

None.

## Rollback

**RC-34e1** can be reverted alone if RC-34e2 is not merged; no data changes.

**RC-34e2** needs the database back at version 9:

1. Stop the runner and the website, and make a backup.
2. On a copy of it, run the statements below, and check the version, integrity, and row counts.
3. Revert the merge, pull, replace the database with the copy, and install both again.

```sql
BEGIN IMMEDIATE;
DROP TABLE website_sizes;
PRAGMA user_version = 9;
COMMIT;
```

This keeps the runs and emailed marks stored since, so no listing is emailed twice.
