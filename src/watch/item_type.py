"""The item type rule: shoes, bottoms, tops, bags, or accessories, from the category and the title (RC-24c2b).

The logic comes from eval/sneaker_labeling/auto_type.py, where it was measured on labeled listings.
It never picks between two types: when unsure it says so, because a wrong type can misroute a listing.
The general words are here, and a brand's model names are in its type_words in config/watches.toml.

Numbers are never used as evidence, because shoe sizes (EU 39-46) and clothing sizes (IT 44-54) overlap.
"""

from dataclasses import dataclass
import re
from typing import Mapping

from watch.keywords import keyword_spans, normalize_text
from watch.listing import Listing

ITEM_TYPES = ("shoes", "bottoms", "tops", "bags", "accessories")

# Yahoo category names, checked against the seller-chosen category path.
_CATEGORY_WORDS = {
    "shoes": ("シューズ", "スニーカー", "ブーツ", "サンダル"),
    "bottoms": ("パンツ", "ジーンズ", "スラックス", "ショートパンツ", "スカート"),
    "tops": ("ジャケット", "コート", "Tシャツ", "シャツ", "ニット", "セーター", "パーカ",
             "カーディガン", "ベスト", "トップス", "スウェット", "カットソー", "タンクトップ"),
    "bags": ("バッグ",),
    "accessories": ("ファッション小物", "アクセサリー", "帽子", "ベルト", "財布", "マフラー", "手袋"),
}


def _any_of(*words: str) -> re.Pattern:
    return re.compile("|".join(words))


# Title words, as patterns. They are matched against normalize_text(title), so they are all lowercase.
_TITLE_PATTERNS = {
    "shoes": _any_of(
        "スニーカー", "シューズ", "サンダル", "靴", "クリーパー", "sneaker", "sandal", "creeper",
        # "boot cut" is a shape of pants, not a boot
        "ブーツ(?!カット)", "boots?(?! ?cut)",
    ),
    "bottoms": _any_of(
        "パンツ", "ジーンズ", "カーゴ", "スカート", "ショーツ", "ショートパンツ", "トラウザ", "ボトム", "ブーツカット",
        r"pants\b", "boots? ?cut", "jeans", "cargo", "trouser", "shorts",
    ),
    "tops": _any_of(
        "ジャケット", "コート", "シャツ", "ニット", "セーター", "パーカ", "フーディ", "カーディガン", "ベスト",
        "ブルゾン", "ライダース", "カットソー", "タンクトップ", "ロンt", "トレーナー", "アウター", "ボンバー",
        # スウェット is the fabric, so it is not a top when the title goes on to say sweatpants or sweat shorts
        "スウェット(?!パンツ|ショーツ)",
        r"\btee\b", "t-shirt", r"\bshirt", "jacket", "coat", "hoodie", "knit", "sweater", "cardigan",
        r"\bvest\b", "blouson", "bomber", r"\btank\b", "flight", "フライト", r"\bjkt\b",
    ),
    "bags": _any_of(
        "バッグ", "トート", "ポーチ", r"\bbag\b", "tote", "pouch", "backpack",
        # リュック is a backpack, but リュックオーエン is a common misspelling of Rick Owens
        "リュック(?!オ)",
    ),
    # Not リング (ring): it hides inside ドローストリング (drawstring). ストール (stole) was dropped as a precaution.
    "accessories": _any_of(
        "キャップ", "帽子", "ハット", "ビーニー", "ネックレス", "ブレスレット", "イヤーカフ", "ベルト", "マフラー",
        "サングラス", "手袋", "ヘアバンド", "ハンガー", "グローブ", "財布", "ウォレット",
        r"\bcap\b", r"\bhat\b", "beanie", "necklace", "bracelet", r"\bbelt\b", "scarf", "sunglass",
        r"gloves?\b", "wallet",
    ),
}
# デニム names a fabric as well as pants, so it counts only when the title has no other type word
_DENIM = _any_of("デニム", "denim")


@dataclass(frozen=True)
class TypeAnswer:
    item_type: str | None  # None means unsure
    source: str  # "category", "title word", "title words conflict", "category disagrees with title", or "no clue"


def _category_type(listing: Listing) -> str | None:
    """The one type the category path names; None when it names none or several."""
    entries = list(listing.category_path)
    if listing.category is not None:
        entries.append(listing.category)
    path = " > ".join(entry.name for entry in entries)
    found = [item_type for item_type, words in _CATEGORY_WORDS.items() if any(word in path for word in words)]
    return found[0] if len(found) == 1 else None


class TypeRule:
    """The rule with one brand's own words added to the general ones."""

    def __init__(self, brand_words: Mapping[str, tuple[str, ...]]):
        self._brand_words = dict(brand_words)

    def title_types(self, title: str) -> set[str]:
        """Every type that the title's words point to. The website's short titles use this too (RC-34e)."""
        text = normalize_text(title)
        found = {item_type for item_type, pattern in _TITLE_PATTERNS.items() if pattern.search(text)}
        # a brand's words match by the skip list's rules, so "bela" does not match inside "belair"
        found |= {
            item_type
            for item_type, words in self._brand_words.items()
            if any(keyword_spans(text, word) for word in words)
        }
        if not found and _DENIM.search(text):
            found.add("bottoms")
        return found

    def classify(self, listing: Listing) -> TypeAnswer:
        from_category = _category_type(listing)
        from_title = self.title_types(listing.title)
        if from_category is not None:
            if from_title <= {from_category}:
                return TypeAnswer(from_category, "category")
            return TypeAnswer(None, "category disagrees with title")
        if len(from_title) == 1:
            return TypeAnswer(from_title.pop(), "title word")
        return TypeAnswer(None, "title words conflict" if from_title else "no clue")
