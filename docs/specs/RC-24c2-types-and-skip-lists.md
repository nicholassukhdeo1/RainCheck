# RC-24c2: Item types, watches, and skip lists

**Status:** Approved by Nick on 2026-12-23; RC-24c2a is merged in [PR #65](https://github.com/nicholassukhdeo1/RainCheck/pull/65), RC-24c2b is in [PR #67](https://github.com/nicholassukhdeo1/RainCheck/pull/67), and RC-24c2d needs its own spec (D83)
**Backlog item:** RC-24 in `docs/BACKLOG.md`, piece RC-24c2 (from the outline in `docs/specs/RC-24-watch-pipeline.md`)

## Summary

RC-24c2 gives every brand a skip list of lines nobody wants, and gives every listing an item type: shoes, bottoms, tops, bags, or accessories.
A watch is a brand plus a type, and adding a brand stays a config entry.
It ships as four small pull requests, and the first one is config only.

## Motivation

On 2026-12-22 Nick reviewed that day's page and said the result is right: 8 passed, 3 were dropped as women's, and 89 had no bids.
They also said that every brand has a few items that are genuine trash, so every brand needs its own skip list.
For Rick Owens that is Hexa, adidas, Veja, and Converse.
They chose the full feature, item types plus skip lists, over a brand-wide skip list alone.

Today Rick Owens has one negative keyword, `風`, and nothing knows what kind of item a listing is.
On the saved 2026-11-28 page an adidas Runner with 5 bids (`g1253587518`) passes the keyword gate, so a listing like it would be emailed today.

**What must not change by accident:** 5 of the 8 listings Nick approved are not clearly shoes.
A type step that quietly kept only sneakers would remove jackets and pants they want.

### Where this fits

Nick's order is: listings with bids first, then about 30 brands, then a basic website, then pricing that is more robust than eBay alone, and monitoring all new listings last (D78).
This spec covers only the first step and keeps the second one cheap.

### What changed since the first draft

The first draft was written on 2026-12-22 for one brand page and one email per brand.
RC-26 to RC-31 changed that, and this version follows them:

- Seven brands are watched, and one daily email holds them all, most bids first (D88, D89).
- Name searches find listings without the brand's Yahoo tag, and one listing can come from several brands (D94, D96).
- Chrome Hearts has its own rules, and one trusted store needs only a bid (D97, D99).
- Adding a brand has its own skill, `.claude/skills/add-brand/`.
- Undercover already blocks adidas and GU in the same way as RC-24c2a.

## Facts measured while planning

The labeled data is `eval/sneaker_labeling/`: 873 labeled sold Rick Owens listings, of which 781 have a type.
The numbers in this section are Rick Owens only, except in "All seven brands".

### All seven brands

A prototype of the rule in this spec ran on the 309 listings with bids from the trial run of 2026-12-23, from a private copy of the database.

| | Count |
| --- | --- |
| Passed every gate, so emailed | 61 |
| Of those, the rule names a type | 59 |
| Of those, unsure | 2 |

The types were 36 tops, 9 bottoms, 7 shoes, 5 accessories, and 2 bags.
Nobody has checked these 59 answers by hand yet; that is what RC-24c2b is for.

The two unsure ones:

| Listing | Brand | Bids | Why it is unsure |
| --- | --- | --- | --- |
| `w1249215095` | Rick Owens | 5 | Boots with a stuffed title: words for shoes and tops |
| `1256486379` | Undercover | 23 | A 2002 `LOSER` piece at ¥25,500: the title names a T-shirt, a jacket, a coat, and pants |

The Undercover listing shows what RC-24c2c costs: an archive piece that many people are bidding on would be reported to Nick and not emailed.

The four skip words match no Rick Owens listing with bids in the runs saved from 2026-12-21 to 2026-12-23.
They guard against listings that come and go, such as the adidas Runner of 2026-11-28.

### The seller's category rarely gives the type

Most listings sit in `リックオウエンス > 男性用` ("Rick Owens, for men"), which names no type.
In the labeled data the category decides 192 of 781 types, and title words decide 532.
So the type depends mostly on the title.

### Type accuracy

The first three rows were re-run for this spec with `type_eval.py` and match the recorded results.

| Approach | Typical (50) | Hard (57) | Estimated real-world |
| --- | --- | --- | --- |
| Rule alone | 49 | 3 | 91.2% |
| Model alone (title) | 47 | 39 | 92.1% |
| Rule, then model (title) | 49 | 39 | 95.8% |
| Rule, then model (title and start of description) | 49 | 41 | 96.1%, not re-run |

"Estimated real-world" counts a wrong answer and no answer the same way.
For RainCheck they differ: a wrong type can misroute a listing, while no answer can be shown honestly as "unsure".
Seen that way, a prototype of the rule in this spec gives:

| Labeled listings | Count |
| --- | --- |
| Rule answers | 731 of 781 (93.6%) |
| Right, among the 58 answers Nick checked by hand | 57 |
| Unsure | 50 of 781 (6.4%), of which 36 are listings Nick wants |

### Stuffed titles

Sellers add unrelated words to be found in more searches.
This is what the rule and the four skip words do with real titles:

| Title (shortened) | Type words found | Type | Skip word |
| --- | --- | --- | --- |
| `新品 42 ... クリーパー レザーブーツ デニム スニーカー Tシャツ ...` (boots, 3 bids) | shoes, tops (`デニム` is ignored, see the rule) | unsure | none |
| `【正規品】リックオウエンス ゲスランナー ...` (Geth Runner, 16 bids) | shoes, through the new brand word `ランナー` | shoes | none |
| `RickOwens BY2932 ADIDAS LEVEL RUNNER HIGH アディダス ... スニーカー` | shoes | shoes | adidas |
| `VEJA × Rick Owens PERFORMANCE RUNNER 41 ... ニット スニーカー 26.5` | shoes, tops (`ニット` is knit) | unsure | veja |
| `★Rick Owens★adidas ... SUPERSTAR ANKLE BOOT ...` | shoes | shoes | adidas |
| `Rick Owens DRKSHDW Mastdon Cut Pants ... ☆Champion Adidas カーゴパンツ` (labeled as wanted) | bottoms | bottoms | adidas |

- When words of two types appear, the rule never picks one; it answers "unsure".
- A skip word cannot tell a real adidas shoe from a title that only mentions adidas.
  The last row is a pair of pants Nick wants.
- A removed listing is never silent: the review page shows it with its photo, and the email's footer counts it.

### What the four skip words catch

24 of the 873 labeled titles contain one of them: 21 labeled not wanted, 1 replica, and 2 wanted.
The 2 wanted ones are the pants above and an orange adidas runner that Nick marked as a good item in an ugly color.
The labels hold 119 not-wanted listings in total, so these four words are a start, not the whole list.
No labeled title contains `hexa`; the saved page has one, which `風` already removes.

## Scope

### Settled decisions that apply

- A watch is a brand plus a type, and each listing goes to at most one watch (RC-24 decision 5).
- The keyword rule answers first, and the text model is the fallback (RC-24 decision 10).
- Settings live in `config/watches.toml`, and every list change is a pull request Nick approves (D14).
- Every gate checks every listing with bids, and results are stored (D16, D24).
- Women's items are decided by category ID (D32).
- Keywords match by the rules and exceptions of D33 and D45, and the review page shows every keyword removal (D34).
- A listing is emailed once, whichever brands find it (D94), a day with nothing new still sends a short email (D73), and a listing without a photo is still sent (D74).
- A trusted seller's listing for that brand skips every rule except bids (D99), so its type never holds it back.

### One mechanism for skip lists

The skip list **is** the existing `negative_keywords` list.
It is already per brand, has a reason and a date for each word, supports exceptions, and shows its removals on the review page.
A second list would need its own gate, its own review cards, and a rule for which list a word belongs in.

### The pieces

| Piece | What Nick gets | Waits for |
| --- | --- | --- |
| **RC-24c2a** | Hexa, adidas, Veja, and Converse stop arriving. Config and tests only. | Approval |
| **RC-24c2b** | Every listing in the email shows its type. Nothing is removed, so Nick can check the types for a few days first. | Approval, and `remove-seller-ids` on `main` (see "Shared-file conflicts") |
| **RC-24c2c** | A brand can watch only some types, listings without a watch are reported to Nick instead of emailed, and the add-brand skill covers type words. | Approval |
| **RC-24c2d** | The text model answers when the rule cannot. | More brands (D83); it needs its own spec |

RC-24c2a applies the four words to the whole brand (D80), so the Champion pants are removed and visible on the review page.

**What is lost until the model exists:** about 3 to 6 in 100 listings say "unsure" instead of a type.
From RC-24c2c on, those are reported to Nick instead of emailed (D81).

### Out of scope

- The website, user accounts, and monitoring listings without bids.
- Adding brands, another marketplace, or a generic "source" setting.
- Allow lists (D44).
- Holding another brand's finds to a brand's skip words.
  Only Chrome Hearts does that, with `strict_everywhere`; no saved listing needed it for these words.
- Judging photos or descriptions, and translating titles.
- Any automatic change to a list.
- Changes to `src/schema.sql`, `src/catalog.json`, `src/local_runner.py`, `src/matching.py`, and the Lambda.

## Design

### Files touched

| File | Piece | Change |
| --- | --- | --- |
| `config/watches.toml` | a, b, c | Skip words; brand type words; `watch_types` for a brand that needs it. |
| `src/watch/item_type.py` (new) | b, d | The type rule; later the model fallback. |
| `src/watch/config.py` | b, c | `type_words`; `watch_types`. |
| `src/watch/gates.py`, `src/watch/pipeline.py` | b, c | `ItemTypeGate`, the last of the brand's own gates. |
| `src/watch/bids_email.py`, `src/watch_run.py` | b, c | The type in each row, the layout, and the footer. |
| `src/watch/left_out_page.py` (new), `src/watch/review_page.py` | c | The daily page of listings left out by type (D103); it reuses the review page's cards. |
| `src/db.py` | c | One read-only query for that page. |
| `eval/text_models/`, `requirements-watch.txt` (new), a model file | d | See "RC-24c2d". |
| `.claude/skills/add-brand/SKILL.md` | c | Checking a new brand's types, and adding type words. |
| `README.md`, `docs/usage.md`, `docs/evaluation.md` | a to d | The new settings and the model. |
| `CLAUDE.md`, `AGENTS.md`, `docs/BACKLOG.md` | a to d | Handoff and status. |
| Tests | a to d | See "Test plan". |

### Schema changes and migration

None; the database stays at version 7.
The outline expected a schema change, but the type fits in an existing table: each listing gets one more `watch_gate_results` row, with gate `item_type` and a reason such as `shoes (title word)`.
Older runs simply have no such row.
So Nick can pull each piece without the uninstall, back up, migrate, and swap steps.

### RC-24c2a: the skip words

Seven entries join Rick Owens' `negative_keywords`: `hexa`, `adidas`, `アディダス`, `veja`, `ヴェジャ`, `converse`, and `コンバース`.
Each has a reason and the date it was added.
`ヘキサ` and `ベジャ` are left out: no labeled title uses them, and `ヘキサ` would also match `ヘキサゴン` (hexagon).

### RC-24c2b: the type rule

```python
# src/watch/item_type.py
ITEM_TYPES = ("shoes", "bottoms", "tops", "bags", "accessories")

@dataclass(frozen=True)
class TypeAnswer:
    item_type: str | None   # None means unsure
    source: str             # "category", "title word", "title words conflict",
                            # "category disagrees with title", or "no clue"

class TypeRule:
    def __init__(self, brand_words: Mapping[str, tuple[str, ...]]): ...
    def classify(self, listing: Listing) -> TypeAnswer: ...
```

The logic comes from `eval/sneaker_labeling/auto_type.py`:

1. Collect the types named by the category path and by the title.
2. If the category names exactly one type, and the title names none or only that one, answer it (`category`).
3. If the category names one type and the title says otherwise, the answer is unsure.
4. Without a category type, exactly one title type is the answer (`title word`); two or more, or none, is unsure.

Titles are normalized with `normalize_text` first, so full-width and half-width letters match.
On the labeled data this changes no answer.

Three words need care:

- **`デニム` and `denim` name a fabric as well as pants.**
  They count as bottoms only when no other type word is in the title, so a denim shirt is a top and `68デニム` alone is still bottoms.
  This gives 4 more labeled listings a type, all 4 right by Nick's hand-checked types, and no new wrong answer.
- **`スウェット` (sweat fabric) is a top, but `スウェットパンツ` is sweatpants.**
  It does not count as a top when `パンツ` or `ショーツ` follows.
  This gives 3 more labeled listings a type, all 3 right, and types Number Nine sweatpants with 13 bids on 2026-12-23.
- **`リュック` (backpack) also starts a common misspelling of Rick Owens, `リュックオーエン`.**
  It does not count when `オ` follows.
  Without this, Dr. Martens x Rick Owens shoes with 24 bids are unsure on 2026-12-23.

**General words live in code, brand words in the config.**
`スニーカー` means shoes for every brand, but `ramones` means shoes only for Rick Owens.
The model names now inside `auto_type.py` move to the brand's entry and match by the skip list's keyword rules:

```toml
[brands.rick_owens.type_words]
shoes = ["ramones", "ラモーンズ", "geobasket", "ジオバス", "bumper", "バンパー", "dunk", "dunks", "ダンク",
         "strobe", "vintage sneaks", "vintage sneakers", "jumbolace", "ジャンボレース", "runner", "ランナー"]
bottoms = ["detroit", "デトロイト", "creatch", "クリーチ", "pods", "ポッズ", "bela", "ベラ"]
```

`runner` and `ランナー` are new, because the most-bid listing on the page (the Geth Runner) had no type without them.
They change 2 of the 781 answers: a Geth Runner goes from unsure to shoes, which is right, and a Veja knit shoe goes from tops to unsure.

No other brand gets type words yet: without any brand's words, the same 2 of 61 listings are unsure on 2026-12-23.

**There is no "other" type.**
RC-24 decision 3 lists six buckets, but only 4 labeled listings are "other", and neither the rule nor the model can ever answer it.
A setting that names it would never match, so such an item is "unsure" and the config rejects `other`.

**The gate.**
`ItemTypeGate`, name `item_type`, is the last of the brand's own gates in `_brand_gates`, before `banned_seller` and `strict_brand`.
There it gets the trusted sellers' bypass.
It is not among the Chrome Hearts gates inside `strict_brand`: the brand that found the listing already judges its type, and a second verdict would count one problem twice and hide it from the report.
In RC-24c2b it always passes, with the reason `<type> (<source>)` or `unsure (<source>)`.
A rule that raises is handled like any gate error (D37).
The funnel line gains `gate.item_type.pass` and `gate.item_type.fail`.

**The email.**
Each row gains the line `Type: shoes` or `Type: unsure`, in both the HTML and the text version.
Both email builders receive a mapping from auction ID to type, so they stay pure.
The type comes from the rule itself, not from the stored reason, because the trusted sellers' bypass changes that text.
A listing that several brands found has one row (D94); it shows the first type that any of them gives, in config order.
Only the brands named in the row count: a brand whose own gates removed the listing, or whose rule raised on it, does not decide its type.
Rows stay in one list, most bids first (D82).

### RC-24c2c: watches

A brand may list the types it watches:

```toml
[brands.some_brand]
watch_types = ["shoes", "bags"]   # leave it out to watch every type
```

Every brand leaves it out for now, so every type stays watched and jackets and pants keep arriving.
Routing needs no other setting: a listing's watch is its brand plus its type, if that type is watched.
Two kinds of listing have no watch: one whose type is unsure, and one whose type the brand does not watch.
Neither is emailed, and both are reported to Nick (D81).
The report lists only listings that failed `item_type` and nothing else: on 2026-12-23 that is 2, while 48 of all 309 with bids are unsure.
A listing that several brands found is emailed when it passes for any of them (D94).

**The report is one page per day for all brands (D103).**

- The file is `watch_review/left-out-<date>.html`, where the date is the Mac's local day.
- Each run of `--all-brands --email` rebuilds the day's page from the stored runs of that day, before the email is built.
  So a retry (RC-31) adds its brands to the same file instead of making a second one.
- Only each brand's latest stored run of that day counts.
  A listing is on the page when `item_type` is its single failure there, it passed for no brand, and it was never emailed.
- A listing appears once, with its photo, title, link, bids, price, the brands that found it, and the reason.
  The link is built from the auction ID, because the database stores no address; listings with bids are auctions, never flea market ones.
- The day is the Mac's local date when the run started, chosen once and used for the query, the file name, and the footer.
  The database stores times in UTC, where 19:00 in New York is already the next day, so the query uses the local day's start and end.
- Listings left out for the first time come first, under "New today"; the others follow under "Left out before".
  Without this split, an auction that stays open for a week would look new every day.
- A day with nothing left out still gets a page that says so, so a missing page always means a problem.
- The file is replaced in one step, so a crash never leaves half a page.
- A page that cannot be built or written, also because of a database error, does not stop the email.
  The email's footer then says so instead of naming the file, the run prints the problem and exits 3, and the runner's notice reports it.
  It does not use the review page's failure marker, whose entries each need one brand ID and run.
  The next run that day rebuilds the page; after midnight, those listings are under "Left out before".
- Each brand's footer line counts the listings that `item_type` alone left out, and one line below names the file.
  A preview shows the counts and no file name, because it reads no database.
- The brands' own review pages stay as they are.

A skip word has no `types` setting, because it blocks the whole brand (D80).

**This piece changes every brand's email from its first day**, because unsure listings stop arriving.

### Adding a brand

The add-brand skill stays the way to add a brand, and a brand needs no type setting to work.
RC-24c2c adds one step to it: look at the types of the brand's current listings with bids, and propose type words for model names that always mean one type.
Unsure listings are not emailed (D81), so this step matters before the brand is turned on.

### "More websites"

Nick said more websites will come, each with its own skip list.
**Assumption:** that means more brands, or other marketplaces, and neither is built now.

- **More brands** need a config entry, as above.
- **Another marketplace** needs a new source module that produces the same `Listing` record.
  The gates, the type rule, and the email read only `Listing`, so they stay.
  Two things would need their own spec: the config and the tables `watch_runs` and `watch_emailed_listings` identify a brand by its Yahoo ID, and the general type words are English and Japanese.

### RC-24c2d: the model fallback

Postponed by D83, and the training data changes to the whole Fashion section.
The rest of this section is a starting point for its own spec.

The model is the settled one: character 2 to 4 letter pieces with TF-IDF, then logistic regression, on the title and category.
It is asked only when the rule is unsure.

**A minimum confidence of 0.5.**
Of the 56 unsure listings Nick checked by hand:

| Model use | Answers | Right | Wrong | Still unsure |
| --- | --- | --- | --- | --- |
| Always answer | 56 | 38 | 18 | 0 |
| Answer at 0.5 or more | 23 | 21 | 2 | 33 |

A wrong type can misroute a listing and "unsure" cannot, so an answer below 0.5 stays unsure.
On the stuffed boots title it says shoes at 0.48, so that listing stays unsure.
The limit was picked on these same 56 listings, so expect somewhat worse on new ones.

**What must come into the repository first:**

1. The branch `remove-seller-ids` (decided in D29), if it is not on `main` by then.
2. Bring `eval/text_models/type_eval.py` and `type_results.md` from the local branch `wip-local-notes-and-eval`, limited to the title version.
   Never bring `descriptions.jsonl`, whose photo links can identify sellers.
3. A training script that writes the model file, and new results that use the production rule.

**Dependencies.**
scikit-learn, NumPy, and SciPy take about 180 MB installed.
The Lambda package installs all of `requirements.txt`, so they go in a new `requirements-watch.txt` that starts with `-r requirements.txt`, and the Mac installs that file.
RC-24d decides how the Lambda gets them.

**Safety.**
The model file is loaded only from its fixed path in the repository and only when its SHA-256 matches the one in the code, because loading such a file can run code.
If the file, the package, or the match is missing, one warning is logged, the rule alone answers, and the email still goes out.

### What does not scale to 30 brands

None of this is fixed here; it is listed so that it is not a surprise.

| Today | At 30 brands |
| --- | --- |
| One review page per brand per run, 7 a day now | 30 pages a day to open for the skip word and seller removals; the left-out page stays one (D103) |
| One failure marker for all brands (D42) | One missing page makes the whole daily run nag and exit 3 |
| Skip words, type words, and the women's category ID are found by hand | 30 small research tasks by someone who knows the brand |
| Rick Owens has 873 hand-labeled listings, 107 of them with a hand-checked type | No other brand has any |
| One skip list per brand, holding Nick's taste | Other users may want other lists |
| Brands are read one after another in one job, whose time limit grows with them | The time limit is 7 hours for today's 7 brands, already more than the 5-hour evening window; real runs are far shorter, but a stuck one is not cut off in time |

The first row is what the website is for.

## Acceptance criteria

"The saved page" is `tests/fixtures/rc24/most_bid_rick_owens_2026-11-28.html`, and "the labeled data" is `eval/sneaker_labeling/`.

**RC-24c2a: skip words**

1. The committed config loads, the other brands' keywords are unchanged, and Rick Owens' keywords are `風` followed by the seven words above, each with a non-blank reason and a date.
2. With the committed config, the adidas, Veja, and Superstar titles in "Stuffed titles" fail `negative_keywords`, and the boots and Geth Runner titles pass it.
3. On the saved page, `g1253587518` fails `negative_keywords` with `negative keyword adidas` and appears on the review page; the keyword result of the other 13 listings with bids is unchanged.
4. `Rick Owens HEXAGON tee` and `Rick Owens ヘキサゴン` pass, and `Rick Owens ＨＥＸＡ` fails.
5. Over the labeled titles, the seven words match exactly 24 listings: 21 `undesirable`, 1 `replica`, 1 `yes`, and 1 `yes_ugly_color`.

**RC-24c2b: types**

6. `TypeRule` gives the types in the "Stuffed titles" table for its six titles, with the category path `リックオウエンス > 男性用`.
7. Each step of the rule has a case: category alone, category and title agreeing, category and title disagreeing, one title type, two title types, and no clue; the `source` matches.
8. Over the 781 typed labeled listings with Rick Owens' brand words, the rule answers 731, and it differs from `auto_type.py` only on `v1248228823` and `e1239866635` (unsure to shoes), `e1250677180`, `q1243807744`, and `b1235994605` (unsure to tops), `1243879208`, `t1241678428`, and `o1242166333` (unsure to bottoms), and `q1240310662` (tops to unsure).
9. With no brand words it answers 714 of the 781.
10. `ブーツカット` and `boot cut` count as bottoms and not shoes, `ドローストリング` is not an accessory, and half-width `ﾊﾟﾝﾂ` counts as bottoms.
    A denim shirt is a top, `デニム` alone is bottoms, `スウェットパンツ` is bottoms, `リュック` alone is a bag, and `リュックオーエン` is not.
11. The config rejects a `type_words` key that is not one of the five types (including `other`), a blank word, and a word listed twice after normalizing, also under two types; every problem is reported at once.
12. A brand without `type_words` loads and runs.
13. For every brand, `item_type` is the last gate before `banned_seller`, the other gates keep their order, and every listing with bids has a stored `item_type` row whose reason is `<type or unsure> (<source>)`.
14. Every listing passes `item_type`, except when the rule raises (criterion 15), and the survivors of every brand are the same as before this piece.
15. When the rule raises on one listing, that listing gets `error: <class name>`, is not emailed, and the exit code is 3; the others are unaffected.
16. Every row of the daily email, the retry email, and the one-brand email shows `Type: <type>` or `Type: unsure` in the HTML and the text; a listing found by two brands shows one type.
17. `db.SCHEMA_VERSION` stays 7, and `src/db.py` and `src/schema.sql` are unchanged.

**RC-24c2c: watches**

18. A brand without `watch_types` watches all five types, and no committed brand has `watch_types`.
19. The config rejects an empty `watch_types`, an unknown type, and a repeated type.
20. A trusted seller's listing is emailed whatever its type when the brand that trusts the seller finds it, and a listing that is unsure for one brand and passes for another is emailed.
    Only listings whose single failure is `item_type` are in the report, including a Chrome Hearts listing that only another brand found.
21. One brand's skip words, type words, and `watch_types` never affect another brand, except the Chrome Hearts skip words through `strict_everywhere`.
22. A listing left out because of its type is not marked as emailed, so it is emailed if a later config change lets it pass.
23. The add-brand skill has the type step above.
24. A day's first run and its retry leave one page, which holds the left-out listings of both.
25. A listing left out for two brands appears once and names both; one that passes for either brand is absent.
26. A listing also left out on an earlier day is under "Left out before", and a first one is under "New today".
27. A day with nothing left out still writes a page that says so.
28. When the page cannot be written or the query fails, the email still goes out, its footer says the page is missing, the output names the problem, and the exit code is 3.
    A run at 19:00 in New York and its retry use the same local date, also in the file name.
29. Titles and URLs on the page are escaped, and no seller ID or seller name is on it.
30. A preview, a dry run of the email, and a one-brand run write no left-out page.

**RC-24c2d: model** (postponed by D83; a starting point for its own spec)

31. The model is asked only when the rule is unsure; an answer of 0.5 or more is used with the source `model`, and a lower one stays unsure.
32. With the model file missing, its hash wrong, or scikit-learn not installed, the run logs one warning, exits as it would without a model, and sends the email.
33. `requirements.txt` is unchanged, and `requirements-watch.txt` pins every added package with `==`.
34. No committed file contains a description, or a seller ID in the labeled data.
35. The committed results file is reproduced by the evaluation script, and lists right, wrong, and unsure separately.

A listing with no watch always fails `item_type` (D81): the reason is `unsure (<source>)` or `<type> (<source>), not watched`, it is not emailed, and when nothing else failed, the brand's footer line counts it and the daily page shows it with that reason (D103).

## Edge cases

- **Empty results:** a page with no listings with bids sends the "nothing new" email as today.
- **Missing values:** a listing without a category is typed from its title alone.
- **Network failure:** nothing here adds a request, so failures behave as today.
- **Malformed input:** a bad config stops the run before any fetch and lists every problem, as today.
- **Duplicates:** a listing whose type changes between days is still emailed once, because it is recorded by its auction ID.
- **A listing that is both women's and skipped** fails both gates and is counted in both, as today.
- **A skip word added after a listing was emailed** has no effect on the email already sent.

## Test plan

- **Fixtures:** the saved page, the labeled data (read only), and pages built with `tests/rc24_pages.py`; the six stuffed titles are written into the tests.
- **New files:** `tests/test_rc24c2a_skip_words.py`, `tests/test_rc24c2b_item_types.py`, `tests/test_rc24c2c_watches.py`, and `tests/test_rc24c2d_model.py`.
- Tests replace the page fetch, photos, and `send_email`; nothing reaches the network, Gmail, or the real database.
- The normal test run does not need scikit-learn: criteria 31 and 32 use a fake model, and criterion 35 is run by the verifier.

Existing tests that change in RC-24c2b, because another gate exists: gate lists, funnel lines, stored gate row counts, and row text in the RC-24, RC-26, RC-29, and RC-30 tests.
The test-writer lists them by name before the implementer starts.
The implementer reports any other test that needs a change instead of editing it quietly.

The verifier runs `--all-brands --preview` once against live Yahoo for RC-24c2b and RC-24c2c, before 18:00.
Nick checks one `--send-preview` on a phone before merging RC-24c2b.

## Shared-file conflicts

None of the pieces touches `src/schema.sql` or `src/catalog.json`.
RC-24c2c adds one read-only query to `src/db.py`, so no other feature may change that file at the same time.
The pieces touch the same watch files, so they are built one at a time, in order.
The branch `remove-seller-ids` edits `auto_type.py` and the labeled data, so it was merged before RC-24c2b ([PR #66](https://github.com/nicholassukhdeo1/RainCheck/pull/66)), whose tests read both.

## Putting it on the Mac

Each piece is a normal pull of `main`, between two hourly starts.
RC-24c2d also needs `.venv/bin/python -m pip install -r requirements-watch.txt`; until that is run, the rule answers alone.

## Open questions

Each question names the piece that waits for it, so RC-24c2a can start as soon as the spec is approved.

### 1. Where do Hexa, adidas, Veja, and Converse apply? Settled: the whole brand (D80)

Nick chose option A on 2026-12-22: a skip word blocks every type of item from the brand.
Their reason: anything Rick Owens x adidas is unwanted, including the Champion Adidas pants.
Both labeled listings that this option was counted as losing are adidas items, so by this rule neither is a loss, although the labels still say wanted.

Options considered:

- **A. The whole brand:** removes 21 of 21 unwanted labeled listings and both listings labeled as wanted.
- **B. Only listings typed as shoes:** removes 16 and 1.
- **C. Listings typed as shoes, or unsure:** removes 21 and 1.

### 2. What happens to a listing that matches no watch? Settled: not emailed, but reported to Nick (D81)

Nick chose option C on 2026-12-22, with an addition: every listing left out is reported to them.
Their reason: once there are other users, a listing that could not be identified has not been filtered properly, so it must not reach their email.
Nick wants to see why it was not identified, and use that to improve the rules.

Options considered:

- **A.** Email both kinds in a last section.
- **B.** Email the unsure ones, and leave out the types the brand does not watch.
- **C.** Leave out both kinds.

**What it costs now:** 2 of 61 on 2026-12-23, see "All seven brands".

**What it cost when Nick chose:** a prototype of the rule on the 2026-12-22 listings that passed held back 3 of 21.

| Brand | Passed | Held back | Why |
| --- | --- | --- | --- |
| Rick Owens | 8 | 1 | The boots: words for shoes, bottoms, and tops |
| Kapital | 5 | 0 | |
| Number Nine | 8 | 2 | A cardigan whose title also says pants; a denim western shirt, because `デニム` counts as bottoms |

In the labels, 36 of 662 wanted Rick Owens listings (5.4%) are unsure with the rule in this version.
RC-24c2b ships first and removes nothing, so Nick can improve the words before RC-24c2c starts leaving listings out.

### 2b. How are the listings left out reported to Nick? Settled: on the review page (D85), then on a daily page (D103)

Nick chose option A on 2026-12-22: the review page already saved on the Mac.
It gains a section for listings left out by type, with the photo, title, link, bids, price, and the reason, such as the words that conflicted.
Nothing arrives by itself, so the footer count in the brand's email is the reminder to open the page.

Options considered:

- **A.** The review page, next to the skip word removals.
- **B.** One separate daily email that only Nick gets.

Question 5 moved it to a daily page once there were seven brands.

### 3. How does the email show types? Settled: one list, most bids first (D82)

Nick chose option A on 2026-12-22: one list sorted by number of bids, with a type line in each row.
Their reason: the ideal order would be the estimated difference from market value, but brand coverage comes before pricing, and bids are the best order available now.

Options considered:

- **A.** One list, most bids first, with a type line in each row.
- **B.** A section per type, most bids first inside each.

### 4. When is the text model built, and for which brands? Settled: one model for all of Yahoo, after more brands (D83)

Nick chose this on 2026-12-22.
Their reason: a model per brand is too narrow, because one brand never has enough listings, and brand coverage comes first.
RC-24c2d is therefore not built with the other pieces, and it gets its own spec when it starts.
Until then the word rule answers alone.

Options considered:

- **A.** Right after RC-24c2c, trained on and used for Rick Owens only.
- **B.** Right after RC-24c2c, trained on Rick Owens and used for every brand.
- **C.** Later, trained on hand-checked types from several brands.
- **D. Chosen:** later, trained on titles from the whole Fashion section.

**Nick's idea, 2026-12-22: one model for all of Yahoo, not one per brand.**
A single brand never has enough listings, while an item's type looks much the same in every brand's titles.

- **Where the labels come from:** sellers often file a listing under a category that already names its type, such as `メンズファッション > ジャケット、上着`.
  In a sample of 500 listings from Yahoo's Fashion section (about 13.9 million listings), 404 had a category that the word rule reads as one type.
  In the labeled Rick Owens data only 270 of 874 do, because brand categories often say only `男性用`.
- **What must be done right:** train on the title alone, because with the category included the model would only learn to read the category.
  Sellers sometimes choose the wrong category, the sample was mostly tops (252) with few shoes (17), and women's items are mixed in, so the types need balancing.
- **How to check it:** the 107 hand-checked Rick Owens types, plus some hand-checked titles from Kapital and Number Nine.
- **Not measured yet:** whether it beats the current model.

### 5. With seven brands, where does the report of left-out listings go? Settled: one page per day for all brands (D103)

Nick chose option B on 2026-12-23, and gave no reason.
It replaces the place chosen in D85; the report still stays on the Mac and nothing extra is emailed.

D85 put the report on the review page when there was one brand, so one page.
Now every run saves seven pages, one per brand, and on 2026-12-23 the 2 left-out listings would be on two different pages.

- **A. Each brand's own review page.**
  - Strength: everything about a brand's run is in one place, next to its skip word and seller removals, and nothing new is built.
    The unsure Undercover listing would sit beside Undercover's adidas removals.
  - Cost: seeing both listings of 2026-12-23 means opening two files out of seven, and 30 brands would mean 30.
    The email's footer says which brands have some.
- **B. One extra page per day with the left-out listings of every brand.**
  - Strength: one file to open each day, and it stays one file at 30 brands.
  - Cost: a new kind of page, with its own failure handling, and a brand's removals are then split between two files.
    With about 2 listings a day, the saving is small for now.

Both keep the reminder in the email's footer, and neither sends anything new.

## Rollback

- **Any piece:** revert its merge and pull; the database did not change, so nothing needs restoring.
- Code and config are reverted together, because older code refuses settings it does not know and stops before fetching.
- **One bad skip word:** remove its entry in a small pull request; a listing it removed is emailed at the next daily run if it is still on the page with bids.
- **The model only:** delete its file, and the rule answers alone.
