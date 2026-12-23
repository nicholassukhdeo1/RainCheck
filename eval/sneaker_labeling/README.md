# Rick Owens labeled listings

Hand-labeled sold Rick Owens listings from Yahoo Auctions Japan, collected 2026-11-28.
They are the training and test data for the listing-finding filters (the "watches").

## How the data was made

1. `collect_sold.py` collected all 1,033 sold Rick Owens auctions from the last six months (2026-06-02 to 2026-11-28).
2. Listings with 0 bids or in a women's category were dropped, leaving 874 in `sold_rick_owens.json`.
   Seller IDs are not kept: they identify real people and the repository is public (removed on 2026-12-23).
3. Nick labeled each one by hand in `label.html`, judging from the cover photo, title, and price: yes, no (undesirable), or replica.
   The result is `labels_v1.jsonl` (873 labeled, one skipped).
4. Nick gave each "no" a reason in `no_review.html` (`no_reasons_raw.json`): good item but ugly color, item not wanted, or actually a replica.
   Merging the reasons gives `labels_v2.jsonl`.
5. `auto_type.py` suggested a coarse type (shoes, bottoms, tops, bags, accessories) from Yahoo's category and title words, never from size numbers, because EU shoe sizes and Italian clothing sizes overlap.
   It writes `type_suggestions.json`.
6. Nick reviewed every unclear suggestion plus a random 50 confident ones in `type_review.html` (`type_review_raw.json`).
   The auto-sort matched him on 49 of the 50 random checks.
   Merging gives `types_v1.jsonl`, where `type_source` says whether a human or the auto-sort set each type.

## Labels in `labels_v2.jsonl`

| Label | Count | Meaning |
|---|---|---|
| `yes` | 644 | A piece Nick would want |
| `yes_ugly_color` | 18 | A good item in a color he dislikes; kept for a future color or image model |
| `undesirable` | 119 | Not wanted |
| `replica` | 90 | A fake, even if the model is one he wants |
| `unsure` | 2 | Left out of training |

## Findings so far

- 75 of the 90 replicas are PayPay Flea Market items, which show one "bid" for a single fixed-price purchase.
  Real auctions have a replica rate of about 2%, flea-market items about 31%.
- Short Japanese keywords match inside longer words: `ドローストリング` (drawstring) contains `リング` (ring).
  Keyword rules need care for the same reason.

## Using the pages

The pages work offline from this folder; each one stores answers in the browser and downloads them as JSONL.
Adding `?test` to a page's address keeps test clicks in separate storage.
