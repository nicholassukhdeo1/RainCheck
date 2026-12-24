"""
The website's short English title, and the size that a seller's title gives (RC-34e).

Word rules only: no clock, database, or network. The words are in title_words.py.
A title is a stranger's text, so whoever shows a result must still escape it.
"""

from functools import lru_cache
import re
import unicodedata

from watch import title_words as words
from watch.item_type import TypeRule

# The rule of the spec: a longer title is not a title any more.
MAX_PRODUCT_WORDS = 7
MAX_TRANSLATED_WORDS = 3
# What a title falls back to when the seller's own type word cannot be used.
GENERAL_TYPE_WORDS = {"shoes": "Shoes", "bottoms": "Bottoms", "tops": "Top", "bags": "Bag", "accessories": "Accessory"}
# Things that have no size to report, so an unknown size is not worth a line.
KINDS_WITHOUT_SIZE = frozenset({"bags", "accessories", "object"})

# Sellers write a cross with several characters, some of which NFKC would turn into a plain letter x.
_CROSSES = re.compile("[×✕✖╳ⅹⅩ]")
# "ジャケットxNike": an x glued to Japanese is a cross too
_GLUED_CROSS = re.compile(r"(?<=[ぁ-ヿ一-鿿])x(?=[a-z])")
# Latin accents, so that "Stüssy" stays one word. Japanese voicing marks lie elsewhere and stay.
_ACCENTS = re.compile("[\u0300-\u036f]")
_STUFFED_WORD = "(?:ロング|ショート)?(?:" + "|".join(words.STUFFED_TYPES) + ")"
_STUFFING = re.compile(f"(?:{_STUFFED_WORD}){{4,}}")

# 90 to 29 as a two-digit year; a number from 30 to 89 beside "FW" is a size, not a year
_YEAR = r"(?P<year>9\d|[0-2]\d)"
_HALF = r"(?P<half>aw|fw|a/w|f/w|ss(?![a-z])|s/s(?![a-z]))"
# Tried in this order, so that in "48 fw21" the season is "fw21" and 48 is left as the size.
_SEASON_FORMS = (
    # "21aw", "2019aw", "26f/w"
    re.compile(rf"(?<![0-9])(?:19|20)?{_YEAR}{_HALF}"),
    # "fw21", "ss 2019", "f/w22"; "s/s" only when glued, because alone it means short sleeves
    re.compile(rf"(?<![a-z])(?P<half>(?:aw|fw|a/w|f/w|ss) ?|s/s)(?:20)?{_YEAR}(?![0-9])"),
    # "26 f/w"
    re.compile(rf"(?<![0-9])(?:19|20)?{_YEAR} (?P<half>aw|fw|a/w|f/w|ss)(?![a-z])"),
    # "1997年秋冬"
    re.compile(rf"(?:19|20){_YEAR}年(?P<half>秋冬|春夏)"),
)
_HALF_SHOWN = {"aw": "AW", "a/w": "AW", "fw": "FW", "f/w": "FW", "ss": "SS", "s/s": "SS", "秋冬": "AW", "春夏": "SS"}
# English words before "期", such as "touch me i'm sick期". 期間 and 期限 mean a time limit, not a collection.
_BEFORE_COLLECTION_MARK = re.compile(r"(?<![a-z'&\-])(?:[a-z'&\-]+ )*[a-z'&\-]+(?= ?期(?![間限]))")
_SLEEVES = re.compile(r"(?<![a-z])[sl]/s(?![a-z])")
# "made in canada" says where, not what
_MADE_IN = re.compile(r"(?<![a-z])made in (?:the )?[a-z.]+")
# "size small" is the size; "small box logo" is a name
_SIZE_IN_WORDS = re.compile(r"(?<![a-z])size ?:? ?(?:x[- ]?)?(?:small|medium|large)(?![a-z])")
# "box logo tee medium": at the very end such a word is the size too
_SIZE_WORD_AT_END = re.compile(r"(?<![a-z])(?:small|medium|large) *$")
# "3 way" is a feature; without its number the "way" would look like part of the name
_NUMBER_OF_WAYS = re.compile(r"(?<![a-z0-9])\d ?way(?![a-z])")
# a knit cap is one thing, not a knit and a cap
_KNIT_CAP = re.compile("ニット(?:帽|キャップ)")

_TYPE_PATTERNS = tuple((re.compile(pattern), shown, garment, kind) for pattern, shown, garment, kind in words.TYPES)
_TRANSLATION_PATTERNS = tuple((re.compile(pattern), shown) for pattern, shown in words.TRANSLATIONS)
# "ベルト付き" (with a belt): the bag or accessory that comes along does not change what the item is
_COMES_WITH = re.compile(
    "(?:" + "|".join(
        [pattern for pattern, _, _, kind in words.TYPES if kind in ("bags", "accessories")] + ["ハンガー", "巾着"]
    ) + ") ?付(?:き|属)?"
)
_TIDY = dict(words.TIDY)
_DROPPED = frozenset(words.FILLER) | frozenset(words.COLORS)
# an English word, or one of the spellings of several words that stay together
_ENGLISH_WORD = re.compile(
    "|".join(rf"(?<![a-z]){re.escape(spelling)}(?![a-z])" for spelling, _ in words.TIDY if " " in spelling)
    + r"|[a-z0-9][a-z0-9.'&\-]*"
)


# ---- Reading the title -----------------------------------------------------------------------------


def _normalize(title: str) -> str:
    """Full-width letters made normal, accents off, every cross written as " x ", and lowercase."""
    text = unicodedata.normalize("NFKC", _CROSSES.sub(" x ", title)).lower().replace("’", "'")
    text = unicodedata.normalize("NFC", _ACCENTS.sub("", unicodedata.normalize("NFD", text)))
    return _GLUED_CROSS.sub(" x ", text)


def _plain_text(title: str) -> str:
    """The normalized title as both the short title and the type check read it."""
    return _KNIT_CAP.sub("ビーニー", _STUFFING.sub(" ", _normalize(title)))


@lru_cache(maxsize=256)
def _spelling_pattern(spellings: tuple[str, ...]) -> re.Pattern:
    """Finds any of the spellings, also when glued to other text, but not inside a longer English word."""
    alternatives = []
    # longest first, so "rick owens drkshdw" is taken whole and not only its "rick owens"
    for spelling in sorted(spellings, key=len, reverse=True):
        before = "(?<![a-z])" if "a" <= spelling[0] <= "z" else ""
        after = "(?![a-z])" if "a" <= spelling[-1] <= "z" else ""
        # spaces are the seller's choice: "number (n)ine" also finds "number(n)ine", "rick owens" "rickowens"
        pieces = [piece for piece in re.split(r" +|(?=\()|(?<=\))", spelling) if piece]
        alternatives.append(before + r"[ \-]*".join(map(re.escape, pieces)) + after)
    return re.compile("|".join(alternatives), re.IGNORECASE)


def _brand_spellings(brand) -> tuple[str, ...]:
    """Every way a seller writes a configured brand: its name, its name searches, and our extras."""
    extras = dict(words.BRAND_SPELLINGS).get(brand.name, ())
    # a name search may be in quotation marks, which are Yahoo's syntax and not part of the word
    written = (brand.name, *(search.strip('"') for search in brand.name_searches), *extras)
    return tuple({_normalize(spelling) for spelling in written} - set(words.PRODUCT_LINES))


def _take_out(spellings: tuple[str, ...], text: str) -> tuple[bool, str]:
    """Whether any spelling is in the text, and the text without them."""
    text, found = _spelling_pattern(spellings).subn(" ", text)
    return found > 0, text


def _take_out_partners(text: str, brand, partners) -> tuple[list[str], str]:
    """The partners that the title names, and the text without their names."""
    known = list(words.PARTNERS)
    known += [(other.name, _brand_spellings(other)) for other in partners if other.name != brand.name]
    named = []
    for shown, spellings in known:
        found, text = _take_out(tuple(spellings), text)
        if found:
            named.append(shown)
    return named, text


def _take_out_season(text: str) -> tuple[str, str]:
    """The season as shown, such as "21AW", or "", and the text without any season."""
    season = ""
    for form in _SEASON_FORMS:
        match = form.search(text)
        if match and not season:
            season = match["year"] + _HALF_SHOWN[match["half"].strip()]
        text = form.sub(" ", text)
    return season, text


def _without_collection_name(match: re.Match) -> str:
    """
    Drops the English words before "期", but keeps everything up to the last type word among them:
    in "leather riders jacket scab期" only "scab" is the collection.
    """
    found = match[0].split(" ")
    type_places = [
        place for place, word in enumerate(found) if any(pattern.search(word) for pattern, *_ in _TYPE_PATTERNS)
    ]
    return " ".join(found[: type_places[-1] + 1] if type_places else [])


def _find_types(text: str, brand) -> tuple[list, set]:
    """
    The type words of the text as (position, shown, kind of garment), and every type the title points to.

    The types also come from the item type rule of RC-24c2b, which knows the brand's model names.
    """
    found, kinds = [], set()
    text = _COMES_WITH.sub(" ", text)
    rest = text
    for pattern, shown, garment, kind in _TYPE_PATTERNS:
        for match in pattern.finditer(rest):
            found.append((match.start(), shown, garment))
            kinds.add(kind)
        # blanked, so that the ジャケット inside ダウンジャケット is not counted a second time
        rest = pattern.sub(lambda match: "\0" * len(match[0]), rest)
    kinds |= TypeRule(brand.type_words).title_types(text)
    return found, kinds


def _shown_english_word(word: str, previous: str) -> str:
    """How one English word of the title is shown, or "" when it is dropped."""
    if word in _TIDY:
        return _TIDY[word]
    if previous in ("Jordan", "Force", "Max") and re.fullmatch(r"\d\d?", word):
        return word  # a model's number: Air Jordan 5, Air Force 1, Air Max 95
    if word in _DROPPED or len(word) < 3:
        return ""
    if re.fullmatch(r"\d+fill", word):
        return word[:-4] + "Fill"  # how much down a jacket has
    if any(character.isdigit() for character in word):
        return ""  # a product code, a price, or a measurement
    return word.title() if word.isalpha() or "-" in word else word.capitalize()


def _english_words(text: str) -> list[str]:
    """The English words worth showing, in the seller's order. Unknown ones are kept: they are often the name."""
    shown = []
    for word in _ENGLISH_WORD.findall(text):
        result = _shown_english_word(word.strip(".-'&"), shown[-1] if shown else "")
        if result:
            shown.append(result)
    return shown


def _translated_words(text: str) -> list[str]:
    """Up to three Japanese words that we know, in the seller's order. Others are left out."""
    found = []
    for pattern, shown in _TRANSLATION_PATTERNS:
        found += [(match.start(), match.end(), shown) for match in pattern.finditer(text) if shown]
    # where two words overlap, the one starting first and reaching furthest wins
    found.sort(key=lambda match: (match[0], -match[1]))
    translated, taken_up_to = [], 0
    for start, end, shown in found:
        if start >= taken_up_to:
            translated.append(shown)
            taken_up_to = end
    return translated[:MAX_TRANSLATED_WORDS]


# ---- The short title -------------------------------------------------------------------------------


def _fallback(brand, type_word: str) -> str:
    """[brand] [type], or the brand alone when the type is unclear: a guessed type could be wrong."""
    return f"{brand.name} {type_word}".strip()


def short_title(title: str, brand, partners) -> str:
    """
    Brand, "x" partner, product words with the type, season.

    brand is the watch config's entry of the listing's brand, and partners are the entries that may be named
    beside it. A title that cannot be shortened safely gives [brand] [type].
    """
    text = _plain_text(title)
    _, text = _take_out(_brand_spellings(brand), text)
    partners_named, text = _take_out_partners(text, brand, partners)
    other_brand_named, text = _take_out(words.OTHER_BRANDS, text)

    season, text = _take_out_season(text)
    text = _SLEEVES.sub(" ", text)
    text = _BEFORE_COLLECTION_MARK.sub(_without_collection_name, text)
    text = _SIZE_WORD_AT_END.sub(" ", _SIZE_IN_WORDS.sub(" ", _MADE_IN.sub(" ", text)))
    text = _NUMBER_OF_WAYS.sub(" ", text)

    found, kinds = _find_types(text, brand)
    # "object" is not one of the item types, so it does not make the type unclear
    item_types = kinds - {"object"}
    general = GENERAL_TYPE_WORDS[next(iter(item_types))] if len(item_types) == 1 else ""
    if len(item_types) > 1:
        return _fallback(brand, "")
    if len({garment for _, _, garment in found}) > 2:
        # several garments of one type: naming one of them would be a guess
        return _fallback(brand, general)

    # the seller's own type word: the most exact one, and of equals the later one
    type_word = max(found, key=lambda match: (len(match[1].split()), match[0]))[1] if found else ""
    if other_brand_named or len(partners_named) > 1:
        return _fallback(brand, type_word or general)

    # English words are usually the product's real name; Japanese is translated only without them
    shown = _english_words(text) or _translated_words(text)
    english = " ".join(shown).lower()
    if type_word and not any(pattern.search(english) for pattern, *_ in _TYPE_PATTERNS):
        added = type_word.split()
        shown = [word for word in shown if word not in added] + added
    shown = list(dict.fromkeys(" ".join(shown).split()))  # each word once, in its first place
    if "Jeans" in shown and "Denim" in shown:
        shown.remove("Denim")

    if len(shown) > MAX_PRODUCT_WORDS or not (shown or partners_named):
        return _fallback(brand, type_word or general)
    partner = f"x {partners_named[0]}" if partners_named else ""
    return " ".join(part for part in (brand.name, partner, *shown, season) if part)


def takes_a_size(title: str, brand) -> bool:
    """False for a bag, an accessory, or an object, which get no "Size unknown" line. Unclear counts as True."""
    _, kinds = _find_types(_plain_text(title), brand)
    return not (len(kinds) == 1 and kinds <= KINDS_WITHOUT_SIZE)


# ---- The size in a title ---------------------------------------------------------------------------
#
# A wrong size is worse than no size. So first everything that only looks like a size is blanked, then the
# forms are tried from the surest to the least sure, and a number on its own must visibly stand as a size.

_LETTERS = "[2-5]xl|xxxl|xxl|xl|xs|s|m|l"  # "2xl", "m"
_FRACTION = "[1357]/[248]"  # "1/2", "3/8"
_NUMBER = rf"[1-5]?[0-9](?:\.5| {_FRACTION})?"  # "42", "9.5", "43 1/2"
_VALUE = rf"(?:{_LETTERS}|{_NUMBER})"
_ANY_SIZE = rf"(?<![a-z0-9])(?:{_LETTERS}|\d\d?)"  # where one starts, inside the patterns below


def _ignoring_case(pattern: str) -> re.Pattern:
    return re.compile(pattern, re.IGNORECASE)


_SLEEVES_AND_SEASONS = tuple(_ignoring_case(form.pattern) for form in (_SLEEVES, *_SEASON_FORMS))

# What is blanked before any form is tried. The order matters: a measurement goes before "実寸" is looked at.
_NEVER_A_SIZE = (
    # "肩幅45", "着丈約70", "股下 28cm", "裾幅：22": a measurement of the garment or bag
    _ignoring_case(
        r"(?:肩幅|身幅|着丈|袖丈|総丈|股下|股上|ウエスト|裾|渡り|長さ|全長|ヒール|高さ|幅|マチ|丈|縦|横|胸囲)"
        r"(?:幅|約|は| |:|】)*\d+(?:\.\d+)?(?: ?cm)?"
    ),
    # "47x37cm", "47×37×12 cm": the sides of a bag
    _ignoring_case(r"\d+(?:\.\d+)?(?: ?cm)?(?: ?x ?\d+(?:\.\d+)?)+ ?cm"),
    # "¥9,800", "1円スタート", "1万円": a price
    re.compile(r"¥ ?\d[\d,]*|(?<![\d,])\d[\d,]* ?[万千]? ?円"),
    # "ランクs", "状態s", "sランク", "s級": how good the condition is
    _ignoring_case(r"(?:ランク|状態|評価) ?:? ?s(?![a-z]| ?(?:サイズ|size))|(?<![a-z0-9])s ?(?:ランク|級)"),
    # "11号帆布": how heavy the canvas is
    re.compile(r"\d+号(?=帆布|キャンバス)"),
    # "1サイズ大きめ": how much bigger it fits
    _ignoring_case(r"\d ?サイズ(?:大き|小さ|アップ|ダウン|up|down)"),
    # "m/l", "s〜m", "42~44": a range names no one size
    _ignoring_case(rf"(?<![a-z0-9/])(?:{_LETTERS}) ?[/~〜\-] ?(?:{_LETTERS})(?![a-z])|\d+ ?[~〜] ?\d+"),
    # "25-26cm": the same with a plain dash, which without "cm" can be a product code
    _ignoring_case(r"(?<![\d.])\d+(?:\.\d)? ?- ?\d+(?:\.\d)? ?cm"),
    # "実寸m", "実寸lサイズ": what it measures like
    _ignoring_case(rf"実寸 ?:?(?:サイズ)? ?(?:{_LETTERS}|\d\d?)(?:サイズ)?(?:相当)?"),
    # "m相当", "lサイズ相当", "mより大きめ": what it fits like
    _ignoring_case(rf"{_ANY_SIZE} ?(?:サイズ)? ?(?:相当|程度|くらい|ぐらい|位|より)"),
    # "l字ファスナー", "sロゴ", "s logo": the shape of a letter; "m様": a buyer called M
    _ignoring_case(r"(?<![a-z0-9])[sml](?: ?[字型様]|ロゴ|(?<!サイズ.)(?<!size .) logo)"),
    # "1/2 zip": a fraction without a whole number before it
    re.compile(rf"(?<![0-9] )(?<![0-9]){_FRACTION}(?![0-9])"),
)

# "lサイズ", "32サイズ": glued to its label, so a number after the label is something else ("lサイズ 3枚")
_GLUED_TO_LABEL = _ignoring_case(rf"(?<![a-z0-9.\-])(?P<size>{_VALUE})サイズ")
# "サイズ2", "size:50", "size us 9", "サイズ表記48", "表記m"
_AFTER_LABEL = _ignoring_case(
    rf"(?:サイズ表記|表記サイズ|表記|サイズ|(?<![a-z])size)[ :】\]]*"
    rf"(?:(?P<region>us|uk|eu|it|jp) ?)?(?P<size>{_VALUE})(?![a-wyz0-9.])"
)
# "m サイズ", "2xl size"
_BEFORE_LABEL = _ignoring_case(rf"(?<![a-z0-9.\-])(?P<size>{_VALUE}) ?(?:サイズ|size(?![a-z]))")
# Read with capitals kept: "US 9" is a size and "us" is a word.
_REGION_FORM = re.compile(
    rf"(?<![A-Za-z0-9])(?P<region>US|UK|EU|IT|JP) ?(?P<size>\d\d?(?:\.5| {_FRACTION})?|XXL|XL|XS|S|M|L)(?![A-Za-z0-9.\-])"
)
# "28.5cm": from 22 to 32, the length of a foot
_CENTIMETERS = re.compile(r"(?<![0-9.])(?P<size>(?:2[2-9]|3[01])(?:\.[05])?|32(?:\.0)?) ?(?:cm|CM)")
# "21号" or "9.5号", a ring
_JAPANESE_NUMBER = re.compile(r"(?<![0-9.])(?P<size>\d\d?(?:\.5)?)号")
# "43 1/2" without a label; "1/2 zip" is a zipper
_HALF_SIZE = _ignoring_case(
    rf"(?<![0-9./])(?P<size>(?:[4-9]|[1-4]\d) {_FRACTION})(?![0-9])(?! ?(?:zip|ジップ))"
)
# "M" standing alone, in capitals: the m of "n(n)" is not a size
_LETTER_ALONE = re.compile(r"(?<![A-Za-z0-9.'&\-])(?P<size>[2-5]XL|XXXL|XXL|XL|XS|S|M|L)(?![A-Za-z0-9.'&\-/])")

# A number on its own can be a size only from 1 to 5 (Japanese makers) or 28 to 56 (waists, shoes, jackets).
_SIZE_NUMBER = r"(?P<size>(?:2[89]|[34]\d|5[0-6])(?:\.5)?|[1-5])"
# it must not be part of a code, a decimal, or a price, and "第3" is "the third"
_NOT_PART_OF_MORE_BEFORE = r"(?<![A-Za-z0-9.\-#第])(?<!\d,)"
_NOT_PART_OF_MORE_AFTER = r"(?![A-Za-z0-9\-])(?![.,]\d)"
_NUMBER_ALONE = re.compile(_NOT_PART_OF_MORE_BEFORE + _SIZE_NUMBER + _NOT_PART_OF_MORE_AFTER)

# Numbers that belong to a model's name or to two sides. Blanked after the label forms: "サイズ4×32" is a 4.
_NUMBER_OF_SOMETHING_ELSE = _ignoring_case(
    r"(?:jordan|ジョーダン|air force|エアフォース|air max|エアマックス|ナンバー|number|no\.) ?\d+"
    r"|(?<![\d.])\d+(?:\.\d+)?(?: ?cm)? ?x ?\d+(?:\.\d+)?"
)

# stands where the brand's name was, so that a number before the brand is still seen as one
_BRAND_MARK = "§"
_COLOR = "|".join(map(re.escape, words.COLORS))
# looked for right after a number
_SIZE_FOLLOWS = _ignoring_case("|".join(map(re.escape, (_BRAND_MARK, *words.AFTER_A_SIZE))) + "|" + _COLOR)
_SOMETHING_COUNTED = _ignoring_case("|".join(map(re.escape, words.COUNTED)))
_COLOR_PRECEDES = _ignoring_case(rf"(?:{_COLOR}) ?$")
_DIVIDERS = tuple("/|()[]【】「」,、")


def _stands_as_size(before: str, after: str) -> bool:
    """
    Whether a number on its own is placed like a size: at the end, before the brand, a color, or "メンズ",
    before a divider such as "/", or after a color. "5ポケット" and "5 Panel" are none of these.
    """
    following = after.lstrip()
    if _SIZE_FOLLOWS.match(following):
        return True
    # a word glued to the number, or a counted thing after it, takes the number for itself
    if _SOMETHING_COUNTED.match(following) or (after[:1].isalpha()):
        return False
    at_the_end = not any(character.isalnum() for character in following)
    # only the last few characters matter, and a short piece keeps a long title fast
    return at_the_end or following.startswith(_DIVIDERS) or bool(_COLOR_PRECEDES.search(before[-12:]))


def _is_counted(match: re.Match, text: str) -> bool:
    """Whether a counted thing is glued to a labeled number: "size 3枚". "サイズ2日本製" is a size."""
    after = text[match.end() :]
    return bool(match["size"][-1].isdigit() and _SOMETHING_COUNTED.match(after) and not _SIZE_FOLLOWS.match(after))


def _size_text(match: re.Match) -> str:
    size = match["size"].upper()
    if match.re is _CENTIMETERS:
        return f"{size} cm"
    region = match.groupdict().get("region")
    return f"{region.upper()} {size}" if region else size


def _without_what_only_looks_like_a_size(title: str, brand) -> str:
    """The title, with capitals kept, and everything blanked that holds a letter or number but is no size."""
    # "43½" first, because NFKC would glue the fraction to the number
    text = unicodedata.normalize("NFKC", _CROSSES.sub(" x ", title.replace("½", " 1/2")))
    text = _spelling_pattern(_brand_spellings(brand)).sub(f" {_BRAND_MARK} ", text)
    # sleeves and seasons first: "サイズL19AW"
    for pattern in _SLEEVES_AND_SEASONS:
        text = pattern.sub(" ", text)
    for pattern in _NEVER_A_SIZE:
        text = pattern.sub(" ", text)
    return text


def title_size(title: str, brand) -> str | None:
    """The size that the seller's title gives, as the seller wrote it, or None."""
    text = _without_what_only_looks_like_a_size(title, brand)
    for form in (_GLUED_TO_LABEL, _AFTER_LABEL, _BEFORE_LABEL, _REGION_FORM):
        for match in form.finditer(text):
            if not _is_counted(match, text):
                return _size_text(match)

    text = _NUMBER_OF_SOMETHING_ELSE.sub(" ", text)
    for form in (_CENTIMETERS, _JAPANESE_NUMBER, _HALF_SIZE):
        if match := form.search(text):
            return _size_text(match)
    # alone, the last one counts: sellers put the size at the end
    if letters := list(_LETTER_ALONE.finditer(text)):
        return _size_text(letters[-1])
    for match in reversed(list(_NUMBER_ALONE.finditer(text))):
        if _stands_as_size(text[: match.start()], text[match.end() :]):
            return _size_text(match)
    return None
