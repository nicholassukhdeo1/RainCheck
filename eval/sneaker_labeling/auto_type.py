"""Suggest a coarse item type (shoes, bottoms, tops, bags, accessories) for each labeled listing.

These suggestions are weak labels: a human reviews every unclear one and a random sample of the rest.
Numbers are never used as evidence, because shoe sizes (EU 39-46) and clothing sizes (IT 44-54) overlap.

Usage: python3 -I auto_type.py   (reads labels_v2.jsonl and sold_rick_owens.json, writes type_suggestions.json)
"""
import json
import random
import re
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
TYPES = ("shoes", "bottoms", "tops", "bags", "accessories")

# Yahoo category names, checked against the seller-chosen category path.
CATEGORY_WORDS = {
    "shoes": ("シューズ", "スニーカー", "ブーツ", "サンダル"),
    "bottoms": ("パンツ", "ジーンズ", "スラックス", "ショートパンツ", "スカート"),
    "tops": ("ジャケット", "コート", "Tシャツ", "シャツ", "ニット", "セーター", "パーカ",
             "カーディガン", "ベスト", "トップス", "スウェット", "カットソー", "タンクトップ"),
    "bags": ("バッグ",),
    "accessories": ("ファッション小物", "アクセサリー", "帽子", "ベルト", "財布", "マフラー", "手袋"),
}

# Title words. Model names count only when they always mean one type.
TITLE_PATTERNS = {
    "shoes": r"スニーカー|ブーツ(?!カット)|シューズ|サンダル|靴|sneaker|boots?(?! ?cut)|sandal|ramones|ラモーンズ|geobasket|ジオバス"
             r"|bumper|バンパー|dunks?\b|ダンク|creeper|クリーパー|strobe|vintage sneak|jumbolace|ジャンボレース",
    "bottoms": r"パンツ|ジーンズ|デニム|カーゴ|スカート|ショーツ|ショートパンツ|トラウザ|ボトム|pants\b|boots? ?cut|ブーツカット|jeans|denim|cargo|trouser"
               r"|shorts|detroit|デトロイト|creatch|クリーチ|pods|ポッズ|bela\b|ベラ",
    "tops": r"ジャケット|コート|シャツ|ニット|セーター|パーカ|フーディ|カーディガン|ベスト|ブルゾン|ライダース|カットソー|タンクトップ"
            r"|ロンT|スウェット|トレーナー|アウター|ボンバー|\btee\b|t-shirt|\bshirt|jacket|coat|hoodie|knit|sweater|cardigan"
            r"|\bvest\b|blouson|bomber|\btank\b|flight|フライト|\bjkt\b",
    "bags": r"バッグ|トート|ポーチ|\bbag\b|tote|pouch|backpack|リュック",
    # Not リング: it hides inside ドローストリング (drawstring). ストール (stole) was dropped as a precaution.
    "accessories": r"キャップ|帽子|ハット|ビーニー|ネックレス|ブレスレット|イヤーカフ|ベルト|マフラー|サングラス|手袋|ヘアバンド|ハンガー"
                   r"|グローブ|財布|ウォレット|\bcap\b|\bhat\b|beanie|necklace|bracelet|\bbelt\b|scarf|sunglass|gloves?\b|wallet",
}


def category_type(path):
    found = {t for t, words in CATEGORY_WORDS.items() if any(w in path for w in words)}
    return found.pop() if len(found) == 1 else None


def title_types(title):
    return {t for t, pattern in TITLE_PATTERNS.items() if re.search(pattern, title, re.IGNORECASE)}


def main():
    items = {row["id"]: row for row in json.loads((HERE / "sold_rick_owens.json").read_text())}
    labels = {}
    for line in (HERE / "labels_v2.jsonl").read_text().splitlines():
        row = json.loads(line)
        labels[row["auction_id"]] = row["label"]

    suggestions = []
    for auction_id, label in labels.items():
        if label in ("replica", "unsure"):
            continue
        item = items[auction_id]
        from_category = category_type(item["cat"])
        from_title = title_types(item["t"])
        if from_category and (not from_title or from_title == {from_category}):
            suggested, source = from_category, "category"
        elif from_category:
            suggested, source = from_category, "category disagrees with title"
        elif len(from_title) == 1:
            suggested, source = next(iter(from_title)), "title word"
        elif from_title:
            suggested, source = None, "title words conflict"
        else:
            suggested, source = None, "no clue"
        suggestions.append({"id": auction_id, "label": label, "suggested": suggested, "source": source,
                            "title_types": sorted(from_title)})

    unclear = [s for s in suggestions if s["source"] not in ("category", "title word")]
    confident = [s for s in suggestions if s["source"] in ("category", "title word")]
    # A fixed seed keeps the random check reproducible, so the same 50 are reviewed every time.
    check = random.Random(23).sample(confident, 50)
    for s in unclear:
        s["review"] = "unclear"
    for s in check:
        s["review"] = "random check"

    (HERE / "type_suggestions.json").write_text(json.dumps(suggestions, ensure_ascii=False, indent=1))
    print(len(suggestions), "items |", Counter(s["source"] for s in suggestions))
    print("to review:", len(unclear), "unclear +", len(check), "random check")
    print("suggested types:", Counter(s["suggested"] for s in suggestions))


if __name__ == "__main__":
    main()
