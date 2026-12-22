# RC-24c2: Item types, watches, and skip lists

**Status:** Draft, waiting for Nick's approval; four open questions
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

Today the config has one negative keyword, `風`, and nothing knows what kind of item a listing is.
On the saved 2026-11-28 page an adidas Runner with 5 bids (`g1253587518`) passes every gate, so it would be emailed today.

**What must not change by accident:** 5 of the 8 listings Nick approved are not clearly shoes.
A type step that quietly kept only sneakers would remove jackets and pants they want.

### Where this fits

Nick's order is: listings with bids first, then about 30 brands, then a website, and monitoring all new listings much later.
This spec covers only the first step and keeps the second one cheap.

## Facts measured while planning

The labeled data is `eval/sneaker_labeling/`: 873 labeled sold Rick Owens listings, of which 781 have a type.
Every number here is Rick Owens only.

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
| Rule answers | 724 of 781 (92.7%) |
| Right, among the 51 answers Nick checked by hand | 50 |
| Unsure | 57 of 781 (7.3%), of which 43 are listings Nick wants |

On the 2026-12-22 page the prototype is unsure about 1 of the 8 passed listings, and about 10 of all 84 that are not women's.

### Stuffed titles

Sellers add unrelated words to be found in more searches.
This is what the rule and the four skip words do with real titles:

| Title (shortened) | Type words found | Type | Skip word |
| --- | --- | --- | --- |
| `新品 42 ... クリーパー レザーブーツ デニム スニーカー Tシャツ ...` (boots, 3 bids) | shoes, bottoms, tops | unsure | none |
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
- A listing is emailed once per brand, a day with nothing new still sends a short email (D73), and a listing without a photo is still sent (D74).

### One mechanism for skip lists

The skip list **is** the existing `negative_keywords` list.
It is already per brand, has a reason and a date for each word, supports exceptions, and shows its removals on the review page.
A second list would need its own gate, its own review cards, and a rule for which list a word belongs in.

### The pieces

| Piece | What Nick gets | Waits for |
| --- | --- | --- |
| **RC-24c2a** | Hexa, adidas, Veja, and Converse stop arriving. Config and tests only. | Approval |
| **RC-24c2b** | Every listing in the email shows its type. Nothing is removed, so Nick can check the types for a few days first. | Question 3 |
| **RC-24c2c** | A brand can watch only some types, listings without a watch follow Nick's rule, and the README explains how to add a brand. | Questions 1 and 2 |
| **RC-24c2d** | The text model answers when the rule cannot. | Question 4 |

RC-24c2a applies the four words to the whole brand, because that is what exists today.
If question 1 is answered differently, RC-24c2c narrows them; until then, a listing like the Champion pants would be removed and visible on the review page.

**What is lost until the model exists:** about 7 in 100 listings say "unsure" instead of a type.
None is removed for that reason, unless question 2 is answered with option C.

### Out of scope

- The website, user accounts, and monitoring listings without bids.
- Adding a second brand, another marketplace, or a generic "source" setting.
- Reading a Yahoo section other than Fashion, and allow lists (D44).
- Merging several brands into one email.
- Judging photos or descriptions, and translating titles.
- Any automatic change to a list.
- Changes to `src/schema.sql`, `src/db.py`, `src/catalog.json`, `src/local_runner.py`, `src/matching.py`, and the Lambda.

## Design

### Files touched

| File | Piece | Change |
| --- | --- | --- |
| `config/watches.toml` | a, b, c | Skip words; brand type words; watch settings if questions 1 and 2 need them. |
| `src/watch/item_type.py` (new) | b, d | The type rule; later the model fallback. |
| `src/watch/config.py` | b, c | `type_words`; `watch_types`; `types` on a skip word if question 1 needs it. |
| `src/watch/gates.py`, `src/watch/pipeline.py` | b, c | `ItemTypeGate`, added after the two shared gates. |
| `src/watch/bids_email.py`, `src/watch_run.py` | b, c | The type in each row, the layout, and the footer. |
| `src/watch/review_page.py` | c | A section for listings left out by type, if question 2 needs it. |
| `eval/text_models/`, `requirements-watch.txt` (new), a model file | d | See "RC-24c2d". |
| `README.md`, `docs/usage.md`, `docs/evaluation.md` | a to d | The new settings, "Adding a brand", and the model. |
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

**There is no "other" type.**
RC-24 decision 3 lists six buckets, but only 4 labeled listings are "other", and neither the rule nor the model can ever answer it.
A setting that names it would never match, so such an item is "unsure" and the config rejects `other`.

**The gate.**
`ItemTypeGate`, name `item_type`, runs after `not_womens` and `negative_keywords`.
In RC-24c2b it always passes, with the reason `<type> (<source>)` or `unsure (<source>)`.
A rule that raises is handled like any gate error (D37).
The funnel line gains `gate.item_type.pass` and `gate.item_type.fail`.

**The email.**
Each row gains the line `Type: shoes` or `Type: unsure`, in both the HTML and the text version.
`build_bids_email` receives a mapping from auction ID to type, so the builder stays pure.
Question 3 decides the layout.

### RC-24c2c: watches

A brand may list the types it watches:

```toml
[brands.some_brand]
watch_types = ["shoes", "bags"]   # leave it out to watch every type
```

Rick Owens leaves it out, so every type stays watched and jackets and pants keep arriving.
Routing needs no other setting: a listing's watch is its brand plus its type, if that type is watched.
Two kinds of listing have no watch: one whose type is unsure, and one whose type the brand does not watch.
Question 2 decides what happens to each.

`negative_keywords` entries may gain an optional `types` list, depending on question 1.

**If all types stay watched and question 1 keeps the words brand-wide, this piece changes nothing in the Rick Owens email.**
Its value is then for the next brand, and it can wait until that brand is added.

### Adding a brand

The runner already starts one job per brand in the config, so a new brand needs only this entry:

```toml
[brands.some_brand]
name = "Some Brand"
yahoo_brand_id = "123456"
```

The README lists the steps: find the Yahoo brand ID in the brand page's address, add the brand's women's category ID, run `--preview`, add skip words and type words, and open a pull request.

A brand with no labeled data and no trained model works from the first day:

- The bids, women's, and skip list rules need no data.
  Without the brand's own women's category ID, women's items from that category pass, and the log names the missing ID.
- The type comes from the general words only, so more listings are unsure.
  Rick Owens without its brand words gives an idea: 74 of 781 are unsure instead of 57, and 18 of 84 on the 2026-12-22 page instead of 10.
  The real figure for another brand is unknown until its titles are checked.
- Unless question 2 is answered with option C, nothing is removed because its type is unsure.

**A trial on 2026-12-22 showed where a config entry is enough and where it is not.**
Today's filters were run once on three more brands, with nothing stored or emailed:

| Brand | With bids | Passed | What it showed |
| --- | --- | --- | --- |
| Kapital | 5 | 5 | A config entry looks like enough. |
| Number Nine | 8 | 8 | A config entry looks like enough. |
| Chrome Hearts, Fashion section | 60 | 60 | Too many rows for one email, and some titles look suspect. |
| Chrome Hearts, Accessories section | 90 | 90 | Not read today: the source's address is fixed to Fashion, category 23000. |

A heavily copied brand needs more than this spec gives it: another Yahoo section, and possibly an allow list (D44, deferred until such a brand is added).
Both are out of scope here and need their own spec.

### "More websites"

Nick said more websites will come, each with its own skip list.
**Assumption:** that means more brands, or other marketplaces, and neither is built now.

- **More brands** need a config entry, as above.
- **Another marketplace** needs a new source module that produces the same `Listing` record.
  The gates, the type rule, and the email read only `Listing`, so they stay.
  Two things would need their own spec: the config and the tables `watch_runs` and `watch_emailed_listings` identify a brand by its Yahoo ID, and the general type words are English and Japanese.

### RC-24c2d: the model fallback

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

1. Merge the branch `remove-seller-ids` (decided in D29), which is not on `main` yet.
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
| One email per brand per day, also when nothing is new (D73) | 30 emails a day |
| One review page per brand per run | 30 pages a day to open |
| One failure marker for all brands (D42) | One missing page makes all 30 runs nag and exit 3 |
| Skip words, type words, and the women's category ID are found by hand | 30 small research tasks by someone who knows the brand |
| Rick Owens has 873 hand-labeled listings, 107 of them with a hand-checked type | No other brand has any |
| One skip list per brand, holding Nick's taste | Other users may want other lists |
| Jobs run one after another, about 7 seconds each | About 4 minutes, which is fine; the limit of 300 seconds of photos per brand makes the worst case far longer |

The first two rows are what the website is for.

## Acceptance criteria

"The saved page" is `tests/fixtures/rc24/most_bid_rick_owens_2026-11-28.html`, and "the labeled data" is `eval/sneaker_labeling/`.

**RC-24c2a: skip words**

1. The committed config loads, and Rick Owens' keywords are `風` followed by the seven words above, each with a non-blank reason and a date.
2. With the committed config, the adidas, Veja, and Superstar titles in "Stuffed titles" fail `negative_keywords`, and the boots and Geth Runner titles pass it.
3. On the saved page, `g1253587518` fails with `negative keyword adidas` and appears on the review page; the other 11 listings that pass today still pass.
4. `Rick Owens HEXAGON tee` and `Rick Owens ヘキサゴン` pass, and `Rick Owens ＨＥＸＡ` fails.
5. Over the labeled titles, the seven words match exactly 24 listings: 21 `undesirable`, 1 `replica`, 1 `yes`, and 1 `yes_ugly_color`.

**RC-24c2b: types**

6. `TypeRule` gives the types in the "Stuffed titles" table for its six titles, with the category path `リックオウエンス > 男性用`.
7. Each step of the rule has a case: category alone, category and title agreeing, category and title disagreeing, one title type, two title types, and no clue; the `source` matches.
8. Over the 781 typed labeled listings with Rick Owens' brand words, the rule answers 724, and it differs from `auto_type.py` only on `v1248228823` (unsure to shoes) and `q1240310662` (tops to unsure).
9. With no brand words it answers 707 of the 781.
10. `ブーツカット` and `boot cut` count as bottoms and not shoes, `ドローストリング` is not an accessory, and half-width `ﾊﾟﾝﾂ` counts as bottoms.
11. The config rejects a `type_words` key that is not one of the five types (including `other`), a blank word, and a word listed twice after normalizing, also under two types; every problem is reported at once.
12. A brand without `type_words` loads and runs.
13. `build_shared_gates` returns `not_womens`, `negative_keywords`, and `item_type`, in that order, and every listing with bids has a stored `item_type` row whose reason is `<type or unsure> (<source>)`.
14. On the saved page every listing with bids passes `item_type`, and the survivors are the same as before this piece.
15. When the rule raises on one listing, that listing gets `error: <class name>`, is not emailed, and the exit code is 3; the others are unaffected.
16. Every email row shows `Type: <type>` or `Type: unsure` in the HTML and the text.
17. `db.SCHEMA_VERSION` stays 7, and `src/db.py` and `src/schema.sql` are unchanged.

**RC-24c2c: watches**

18. A brand without `watch_types` watches all five types, and the committed Rick Owens entry has no `watch_types`.
19. The config rejects an empty `watch_types`, an unknown type, and a repeated type.
20. A config with a second brand that has only `name` and `yahoo_brand_id` loads, the runner builds one watch job for each brand, and a run for the second brand sends its email.
21. One brand's skip words, type words, and `watch_types` never affect another brand.
22. A listing left out because of its type is not marked as emailed, so it is emailed if a later config change lets it pass.
23. The README has an "Adding a brand" section with the steps above.

**RC-24c2d: model** (details follow question 4)

24. The model is asked only when the rule is unsure; an answer of 0.5 or more is used with the source `model`, and a lower one stays unsure.
25. With the model file missing, its hash wrong, or scikit-learn not installed, the run logs one warning, exits as it would without a model, and sends the email.
26. `requirements.txt` is unchanged, and `requirements-watch.txt` pins every added package with `==`.
27. No committed file contains a description, or a seller ID in the labeled data.
28. The committed results file is reproduced by the evaluation script, and lists right, wrong, and unsure separately.

**Criteria that depend on an open question**

| Question | If A | If B | If C |
| --- | --- | --- | --- |
| 1 | No `types` setting exists; the Champion pants are removed. | The six adidas, Veja, and Converse words and `hexa` have `types = ["shoes"]`; the pants pass, and the Veja title (unsure) passes. | As B, but the words also apply when the type is unsure; the pants pass, and the Veja title is removed. |
| 2 | Both kinds pass `item_type` and are emailed in a last section, `Not in a watch`. | Unsure passes; an unwatched type fails with `<type> (<source>), not watched`, is on the review page, and is counted in the footer. | Both fail, are on the review page, and are counted in the footer. |
| 3 | Rows stay in page order, most bids first. | Rows are grouped under a heading per type in the order of `ITEM_TYPES`, then unsure; most bids first inside a group. | - |
| 4 | The model runs for a brand only when its config turns it on, and only Rick Owens does. | The model runs for every brand. | RC-24c2d is not built now. |

With question 2 option A, listings without a watch come after all others in either layout of question 3.

## Edge cases

- **Empty results:** a page with no listings with bids sends the "nothing new" email as today.
- **Missing values:** a listing without a category is typed from its title alone.
- **Network failure:** nothing here adds a request, so failures behave as today.
- **Malformed input:** a bad config stops the run before any fetch and lists every problem, as today.
- **Duplicates:** a listing whose type changes between days is still emailed once, because the record is per brand.
- **A listing that is both women's and skipped** fails both gates and is counted in both, as today.
- **A skip word added after a listing was emailed** has no effect on the email already sent.

## Test plan

- **Fixtures:** the saved page, the labeled data (read only), and pages built with `tests/rc24_pages.py`; the six stuffed titles are written into the tests.
- **New files:** `tests/test_rc24c2a_skip_words.py`, `tests/test_rc24c2b_types.py`, `tests/test_rc24c2c_watches.py`, and `tests/test_rc24c2d_model.py`.
- Tests replace the page fetch, photos, and `send_email`; nothing reaches the network, Gmail, or the real database.
- The normal test run does not need scikit-learn: criteria 24 and 25 use a fake model, and criterion 28 is run by the verifier.

Existing tests that change in RC-24c2b, because a third gate exists: the gate list and counts in `test_rc24b_gates.py`, the funnel lines in `test_rc24a_cli.py`, `test_rc24b_cli.py`, and `test_rc24c1_cli.py`, any stored gate row counts in `test_rc24b_recording.py`, and the row text in `test_rc24c1_email.py`.
The implementer reports any other test that needs a change instead of editing it quietly.

The verifier runs `--preview` against live Yahoo for each piece.
Nick checks one `--send-preview` on a phone before merging RC-24c2b.

## Shared-file conflicts

None of the pieces touches `src/schema.sql`, `src/db.py`, or `src/catalog.json`.
The pieces touch the same watch files, so they are built one at a time, in order.
The branch `remove-seller-ids` edits `auto_type.py` and the labeled data, so merge it before RC-24c2b, whose tests read both.

## Putting it on the Mac

Each piece is a normal pull of `main`, between two hourly starts.
RC-24c2d also needs `.venv/bin/python -m pip install -r requirements-watch.txt`; until that is run, the rule answers alone.

## Open questions

Each question names the piece that waits for it, so RC-24c2a can start as soon as the spec is approved.

### 1. Where do Hexa, adidas, Veja, and Converse apply? (RC-24c2c)

Measured on the labeled titles, using the type the rule gives:

| Option | Unwanted listings caught (of 21) | Wanted listings lost (of 2) |
| --- | --- | --- |
| A. The whole brand | 21 | 2 |
| B. Only listings typed as shoes | 16 | 1 |
| C. Listings typed as shoes, or unsure | 21 | 1 |

- **A. The whole brand.**
  - Strength: the simplest rule to explain, with no extra setting, and it works even when the type is wrong.
  - Cost: it removes other items that only mention the word.
  - Example: the Champion Adidas cargo pants are removed; an exception such as `unless = ["champion adidas"]` can rescue a case after someone notices it on the review page.
  - Fits when a word is unwanted on anything the brand sells.
- **B. Only shoes.**
  - Strength: it never removes pants or jackets, whatever their titles say.
  - Cost: a stuffed or unclear shoe title gets through.
  - Example: the pants arrive, and so does the Veja Performance Runner on the 2026-12-22 page, because `ニット` makes its type unsure.
  - Fits when missing a good item is worse than seeing a bad one.
- **C. Shoes, or unsure.**
  - Strength: it catches the unclear shoe titles and keeps items clearly typed as something else.
  - Cost: the hardest to explain, and a wanted item with an unclear title that mentions a skip word is removed.
  - Example: the Veja runner is removed and the pants arrive, but the stuffed boots would be removed if their seller had also added `コンバース`.
  - Fits when most unclear titles with these words are shoes, as in the labels.

These are 24 listings, so one listing moves a result by several points.

### 2. What happens to a listing that matches no watch? (RC-24c2c)

There are two kinds: the type is unsure, or the brand does not watch that type.
Rick Owens watches every type, so today only the first kind exists there.

- **A. Email both kinds, in a last section called "Not in a watch".**
  - Strength: nothing that passed the other rules is ever hidden.
  - Cost: `watch_types` then only sorts the email and does not shorten it.
  - Example: the boots (3 bids, ¥1,200) arrive in the last section; for a brand that watches only shoes, its T-shirts arrive there too.
  - Fits when there are few brands and few listings with bids.
- **B. Email the unsure ones, and leave out the types the brand does not watch.**
  - Strength: `watch_types` really shortens the email, and an unclear title never costs a listing.
  - Cost: a confident but wrong type hides a listing from the email; it is only on the review page.
  - Example: the boots arrive; for a brand that watches only shoes, the T-shirts do not.
    The rule was wrong on 1 of the 51 answers Nick checked: a `WIG` listing called accessories that they had typed as tops.
  - Fits when some brands are watched for one or two types only.
- **C. Leave out both kinds.**
  - Strength: the shortest email, holding only listings with a known, watched type.
  - Cost: unclear titles are lost from the email, also for Rick Owens.
  - Example: the boots disappear from the email Nick approved on 2026-12-22.
    In the labels, 43 of 662 wanted listings (6.5%) are unsure.
  - Fits when there are too many listings to read, and missing some is acceptable.

### 3. How does the email show types? (RC-24c2b)

- **A. One list, most bids first, with a type line in each row.**
  - Strength: the most wanted listing is always on top, and the email keeps the look Nick knows.
  - Cost: finding all shoes means reading every row.
  - Example: on 2026-12-22 the order would be Geth Runner (16 bids), parka (7), Vintage Sneaks (5), bomber (5), boots (3), and so on.
  - Fits when an email has about ten rows.
- **B. A section per type, most bids first inside each.**
  - Strength: easy to jump to one kind of item, and closer to how a website might be browsed.
  - Cost: headings add length, and a popular item can sit low.
  - Example: 2026-12-22 gives shoes (3), bottoms (1), tops (3), and unsure (1), so the parka with 7 bids comes after the Lido sneakers with 2.
  - Fits when an email has dozens of rows.

At 8 listings the difference is small, and either can be changed later without touching stored data.

### 4. When is the text model built, and for which brands? (RC-24c2d)

That the model is the fallback is settled; this is only about timing and reach.

- **A. Right after RC-24c2c, for Rick Owens only.**
  - Strength: it runs only where it was measured, and Rick Owens gets fewer "unsure" rows.
  - Cost: about 180 MB of packages and a model file to maintain, for a small gain: about 3 more typed listings in every 100.
  - Example: the boots stay unsure at 0.48; a new brand gets rule answers only.
  - Fits when Rick Owens stays the main brand for a while.
- **B. Right after RC-24c2c, for every brand.**
  - Strength: new brands, which have the most unsure titles, get more answers from the first day.
  - Cost: nobody has measured it outside Rick Owens, so its errors there are unknown.
  - Example: without the brand word, the Geth Runner title is typed as tops, although at 0.30, so the 0.5 limit keeps it unsure; another brand's model names could be misread with more confidence.
  - Fits when a wrong type costs little, which depends on question 2.
- **C. Later, after several brands are added and some of their types are checked by hand.**
  - Strength: the time goes to adding brands first, and the model learns from more than one brand.
  - Cost: "unsure" rows stay longer, and someone has to check types for the new brands.
  - Example: 7.3% of labeled Rick Owens listings, and the boots, stay unsure until then.
  - Fits when more brands matter sooner than fewer unsure rows.

## Rollback

- **Any piece:** revert its merge and pull; the database did not change, so nothing needs restoring.
- Code and config are reverted together, because older code refuses settings it does not know and stops before fetching.
- **One bad skip word:** remove its entry in a small pull request; a listing it removed is emailed at the next daily run if it is still on the page with bids.
- **The model only:** delete its file, and the rule answers alone.
