"""First text models for the Rick Owens watch, each compared with a simple baseline on held-out data.

Three questions, three small models:
  shoes  - is the listing shoes?             (types from eval/sneaker_labeling/types_v1.jsonl)
  want   - would Nick want it?               (yes + yes_ugly_color against undesirable)
  rep    - is it a replica?                  (replica against every real item)

Model: character 2-4 grams of the title and category (Japanese has no spaces, so whole words are not
available), fed to logistic regression. The rep model also sees log price and a flea-market flag.

Test data is never trained on:
  shoes - trained only on auto-sorted types, tested only on the 107 types Nick reviewed by hand,
          so the score measures agreement with Nick, not with the auto-sort script.
  want, rep - one random 20% of listings, stratified by label, fixed seed.

Usage: .venv/bin/python train_eval.py   (prints the report and writes results.md)
"""
import json
import math
import random
from collections import Counter
from pathlib import Path

import numpy as np
from scipy.sparse import csr_matrix, hstack
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression

HERE = Path(__file__).resolve().parent
# Nick's stated out list for Rick Owens sneakers (2026-11-28), in English and katakana.
OUT_LIST = ("hexa", "ヘキサ", "adidas", "アディダス", "veja", "ヴェジャ", "ベジャ", "converse", "コンバース")
DATA = HERE.parent / "sneaker_labeling"
SEED = 23
TEST_SHARE = 0.2


def load():
    listings = {row["id"]: row for row in json.loads((DATA / "sold_rick_owens.json").read_text())}
    labels = {}
    for line in (DATA / "labels_v2.jsonl").read_text().splitlines():
        row = json.loads(line)
        labels[row["auction_id"]] = row["label"]
    types = {}
    for line in (DATA / "types_v1.jsonl").read_text().splitlines():
        row = json.loads(line)
        types[row["auction_id"]] = (row["type"], row["type_source"])
    suggestions = {row["id"]: row for row in json.loads((DATA / "type_suggestions.json").read_text())}
    return listings, labels, types, suggestions


def text_of(listing):
    return f"{listing['t']} | {listing['cat']}"


def is_flea(auction_id):
    # In this dataset every PayPay Flea Market item, and only those, has an auction ID starting with "z".
    return auction_id.startswith("z")


def stratified_split(ids, label_of):
    """Return (train_ids, test_ids): TEST_SHARE of each label goes to test, chosen with a fixed seed."""
    rng = random.Random(SEED)
    by_label = {}
    for i in sorted(ids):
        by_label.setdefault(label_of(i), []).append(i)
    train, test = [], []
    for group in by_label.values():
        rng.shuffle(group)
        cut = round(len(group) * TEST_SHARE)
        test += group[:cut]
        train += group[cut:]
    return train, test


def scores(truth, predicted):
    tp = sum(t and p for t, p in zip(truth, predicted))
    fp = sum((not t) and p for t, p in zip(truth, predicted))
    fn = sum(t and (not p) for t, p in zip(truth, predicted))
    tn = len(truth) - tp - fp - fn
    precision = tp / (tp + fp) if tp + fp else float("nan")
    recall = tp / (tp + fn) if tp + fn else float("nan")
    return {"n": len(truth), "tp": tp, "fp": fp, "fn": fn, "tn": tn, "precision": precision, "recall": recall}


def fmt(s):
    p = "n/a" if math.isnan(s["precision"]) else f"{s['precision']:.0%}"
    r = "n/a" if math.isnan(s["recall"]) else f"{s['recall']:.0%}"
    return f"precision {p:>4}, recall {r:>4}  (n={s['n']}: {s['tp']} caught, {s['fp']} false alarms, {s['fn']} missed)"


class TextModel:
    """Character n-gram TF-IDF plus logistic regression, with optional extra numeric features."""

    def __init__(self, extra=None, extra_names=()):
        self.vectorizer = TfidfVectorizer(analyzer="char", ngram_range=(2, 4), lowercase=True,
                                          min_df=2, sublinear_tf=True)
        # Balanced weights, because the positive class is the minority in every task here.
        self.model = LogisticRegression(class_weight="balanced", max_iter=5000)
        self.extra = extra
        self.extra_names = list(extra_names)

    def _features(self, texts, ids, fit):
        x = self.vectorizer.fit_transform(texts) if fit else self.vectorizer.transform(texts)
        if self.extra:
            x = hstack([x, csr_matrix(np.array([self.extra(i) for i in ids], dtype=float))]).tocsr()
        return x

    def fit(self, texts, ids, y):
        self.model.fit(self._features(texts, ids, fit=True), y)
        return self

    def predict(self, texts, ids):
        return [bool(v) for v in self.model.predict(self._features(texts, ids, fit=False))]

    def top_features(self, k=12):
        names = list(self.vectorizer.get_feature_names_out()) + self.extra_names
        coef = self.model.coef_[0]
        order = np.argsort(coef)
        return [(names[j], coef[j]) for j in order[::-1][:k]], [(names[j], coef[j]) for j in order[:k]]


def show_features(out, model):
    pos, neg = model.top_features(k=40)
    for label, pairs in (("YES", pos), ("NO: ", neg)):
        seen = []
        # The same characters appear with and without a neighboring space; show each piece once.
        for name, _ in pairs:
            name = name.strip()
            if name and name not in seen:
                seen.append(name)
        out.append(f"  Text pieces pushing toward {label} " + ", ".join(f"`{n}`" for n in seen[:12]))


def show_errors(out, ids, truth, predicted, listings, k=8):
    wrong = [(i, t) for i, t, p in zip(ids, truth, predicted) if t != p]
    for i, t in wrong[:k]:
        kind = "missed" if t else "false alarm"
        out.append(f"    {kind:11} | {listings[i]['t'][:70]}")
    if len(wrong) > k:
        out.append(f"    ... and {len(wrong) - k} more")


def main():
    listings, labels, types, suggestions = load()
    out = ["# Text model results", "",
           f"Seed {SEED}. Small test sets: one listing can move a percentage by several points.", ""]

    # 1. Is it shoes?
    train_ids = sorted(i for i, (_, src) in types.items() if src == "auto")
    test_ids = sorted(i for i, (_, src) in types.items() if src == "human")
    model = TextModel().fit([text_of(listings[i]) for i in train_ids], train_ids,
                            [types[i][0] == "shoes" for i in train_ids])
    out += ["## 1. Is it shoes?", "",
            f"Trained on {len(train_ids)} auto-sorted types, tested on {len(test_ids)} types Nick reviewed.", ""]
    for name, subset in (("random check (typical listings)", "random check"), ("unclear (hard listings)", "unclear")):
        ids = [i for i in test_ids if suggestions[i].get("review") == subset]
        truth = [types[i][0] == "shoes" for i in ids]
        rule = [suggestions[i]["suggested"] == "shoes" for i in ids]
        pred = model.predict([text_of(listings[i]) for i in ids], ids)
        out += [f"- {name}:", f"  - rule  (auto-sort): {fmt(scores(truth, rule))}",
                f"  - model:             {fmt(scores(truth, pred))}"]
        if subset == "unclear":
            show_errors(out, ids, truth, pred, listings)
    show_features(out, model)
    out.append("")

    # Shared split for want and rep: every human-labeled listing except "unsure".
    ids_all = [i for i, label in labels.items() if label != "unsure"]
    train_ids, test_ids = stratified_split(ids_all, lambda i: labels[i])

    # 2. Would Nick want it? (Replicas are left out: "real but unwanted" is the question.)
    def out_list(i):
        title = listings[i]["t"].lower()
        return any(word in title for word in OUT_LIST)

    wanted = {"yes", "yes_ugly_color"}
    tr = [i for i in train_ids if labels[i] != "replica"]
    te = [i for i in test_ids if labels[i] != "replica"]
    model = TextModel().fit([text_of(listings[i]) for i in tr], tr, [labels[i] in wanted for i in tr])
    truth = [labels[i] in wanted for i in te]
    pred = model.predict([text_of(listings[i]) for i in te], te)
    out += ["## 2. Would Nick want it?", "",
            f"Trained on {len(tr)}, tested on {len(te)} ({sum(truth)} wanted).",
            "Scored on catching the NOT-wanted ones, since the baseline already says yes to everything.", "",
            f"  - baseline (always yes):  {fmt(scores([not t for t in truth], [False] * len(te)))}",
            f"  - rule (Nick's out list): {fmt(scores([not t for t in truth], [out_list(i) for i in te]))}",
            f"  - model:                  {fmt(scores([not t for t in truth], [not p for p in pred]))}"]
    show_errors(out, te, [not t for t in truth], [not p for p in pred], listings)
    show_features(out, model)
    out.append("")

    # 3. Is it a replica?
    def extra(i):
        return [math.log10(max(listings[i]["p"], 1)), 1.0 if is_flea(i) else 0.0]

    model = TextModel(extra=extra, extra_names=["log10(price)", "flea market"]).fit(
        [text_of(listings[i]) for i in train_ids], train_ids, [labels[i] == "replica" for i in train_ids])
    out += ["## 3. Is it a replica?", "",
            f"Trained on {len(train_ids)}, tested on {len(test_ids)} "
            f"({sum(labels[i] == 'replica' for i in test_ids)} replicas).", ""]
    for name, keep in (("all test listings", lambda i: True),
                       ("real auctions only (what the live pipeline sees)", lambda i: not is_flea(i))):
        ids = [i for i in test_ids if keep(i)]
        truth = [labels[i] == "replica" for i in ids]
        rule = [is_flea(i) for i in ids]
        pred = model.predict([text_of(listings[i]) for i in ids], ids)
        lookalike = ["風" in listings[i]["t"] for i in ids]
        out += [f"- {name}:", f"  - rule  (flea market = rep): {fmt(scores(truth, rule))}",
                f"  - rule  (title has 風):      {fmt(scores(truth, lookalike))}",
                f"  - model:                     {fmt(scores(truth, pred))}"]
        if keep("x"):
            show_errors(out, ids, truth, pred, listings)
    show_features(out, model)
    weights = dict(zip(model.extra_names, model.model.coef_[0][-2:]))
    out.append(f"  Weights on the extra features: " + ", ".join(f"{k} {v:+.2f}" for k, v in weights.items()))
    out.append("")

    report = "\n".join(out)
    print(report)
    (HERE / "results.md").write_text(report + "\n")


if __name__ == "__main__":
    main()
