# Text models for the Rick Owens watch

A first experiment: can small text models answer three questions about a listing better than simple rules?

1. Is it shoes?
2. Would Nick want it?
3. Is it a replica?

It trains on the hand labels in `eval/sneaker_labeling/` and never touches the app.

## Running it

```bash
/usr/local/bin/python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -I train_eval.py
```

It prints the report and writes `results.md`.

## Design

- Each model reads character 2-4 grams of the title and category, because Japanese titles have no spaces between words.
- Logistic regression keeps each model inspectable: the report lists the text pieces that push hardest toward yes and no.
- The replica model also sees log price and a flea-market flag.
- Every model is scored against a rule on the same held-out listings; a model is only worth keeping if it beats the rule.
- The shoes model trains only on auto-sorted types and is tested only on types Nick reviewed by hand, so the score measures agreement with Nick, not with the auto-sort script.
- The want and replica models use one fixed 20% test split, stratified by label.

## Results (2026-11-28, `results.md`)

- **Shoes:** on typical listings both the auto-sort rule and the model are perfect.
  On the 57 hard listings the rule found 1 of 15 shoes and the model found 10, with no false alarms.
  The model learned word pieces such as `スニ` and `ブーツ` well enough to read titles the rule could not.
- **Want:** Nick's own out list (Hexa, adidas, Veja, Converse) caught 6 of 24 unwanted listings with no false alarms.
  The model caught 10 but raised 19 false alarms, so it is not usable yet; taste from text alone needs more data.
- **Replica:** across all listings the model beat the flea-market rule on precision (44% against 30%) at similar recall.
  On real auctions, what the live pipeline sees, there are only 2 replicas in the test set, too few to measure the model.
  The title keyword `風` ("-style") is nearly perfect: 8 of the 9 titles containing it are replicas, and the ninth is a lookalike from another brand.

## What this suggests

- Shoes: the model is worth keeping as a fallback for titles the rule cannot read.
- Want: keep explicit rules (the out list, and later a negative keyword bank) and collect more labels before trusting a model.
- Replica: `風` belongs in the negative keyword bank, and real-auction replicas are too rare in this data to train on.

The test sets are small, so one listing moves a percentage by several points.
