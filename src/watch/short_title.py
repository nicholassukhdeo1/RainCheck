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
_STUFFED_WORD = "(?:ロング|ショート)?(?:" + "|".join(words.STUFFED_TYPES) + ")"
_STUFFING = re.compile(f"(?:{_STUFFED_WORD}){{4,}}")

# "04ss", "2019aw", "f/w25", "1997年秋冬". "s/s" counts only next to its year, because alone it means short sleeves.
_SEASON = re.compile(
    r"(?<![0-9])(?:19|20)?(?P<year>\d\d)"
    r"(?:(?P<glued>aw|fw|a/w|f/w|ss(?![a-z])|s/s(?![a-z]))| (?P<spaced>aw|fw|a/w|f/w|ss)(?![a-z]))"
    r"|(?<![a-z])(?:(?P<first>aw|fw|a/w|f/w|ss) ?|(?P<slash>s/s))(?:20)?(?P<year_after>\d\d)(?![0-9])"
    r"|(?:19|20)(?P<year_japanese>\d\d)年(?P<half>秋冬|春夏)"
)
# A collection's nickname, such as "languid期". 期間 and 期限 mean a time limit, not a collection.
_COLLECTION_NAME = re.compile(r"[a-z]+(?: [a-z]+)*(?= ?期(?![間限]))")
_SLEEVES = re.compile(r"(?<![a-z])[sl]/s(?![a-z])")

_TYPE_PATTERNS = tuple((re.compile(pattern), shown, garment, kind) for pattern, shown, garment, kind in words.TYPES)
_TRANSLATION_PATTERNS = tuple((re.compile(pattern), shown) for pattern, shown in words.TRANSLATIONS)
_TIDY = dict(words.TIDY)
_DROPPED = frozenset(words.FILLER) | frozenset(words.COLORS)
# an English word, or one of the spellings of several words that stay together
_ENGLISH_WORD = re.compile(
    "|".join(rf"(?<![a-z]){re.escape(spelling)}(?![a-z])" for spelling, _ in words.TIDY if " " in spelling)
    + r"|[a-z0-9][a-z0-9.'&\-]*"
)


# ---- Reading the title -----------------------------------------------------------------------------


def _normalize(title: str) -> str:
    """Full-width letters made normal, every cross written as " x ", and lowercase."""
    text = unicodedata.normalize("NFKC", _CROSSES.sub(" x ", title)).lower().replace("’", "'")
    return _GLUED_CROSS.sub(" x ", text)


@lru_cache(maxsize=256)
def _spelling_pattern(spellings: tuple[str, ...]) -> re.Pattern:
    """Finds any of the spellings, also when glued to other text, but not inside a longer English word."""
    alternatives = []
    # longest first, so "rick owens drkshdw" is taken whole and not only its "rick owens"
    for spelling in sorted(spellings, key=len, reverse=True):
        before = "(?<![a-z])" if "a" <= spelling[0] <= "z" else ""
        after = "(?![a-z])" if "a" <= spelling[-1] <= "z" else ""
        alternatives.append(before + re.escape(spelling) + after)
    return re.compile("|".join(alternatives))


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


def _season_text(match: re.Match) -> str:
    if match["year_japanese"]:
        return match["year_japanese"] + ("AW" if match["half"] == "秋冬" else "SS")
    half = match["glued"] or match["spaced"] or match["first"] or match["slash"]
    return (match["year"] or match["year_after"]) + half.replace("/", "").upper()


def _find_types(text: str, brand) -> tuple[list, set]:
    """
    The type words of the text as (position, shown, kind of garment), and every type the title points to.

    The types also come from the item type rule of RC-24c2b, which knows the brand's model names.
    """
    found, kinds = [], set()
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
    if previous == "Jordan" and re.fullmatch(r"\d\d?", word):
        return word  # the model number of an Air Jordan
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
    text = _STUFFING.sub(" ", _normalize(title))
    _, text = _take_out(_brand_spellings(brand), text)
    partners_named, text = _take_out_partners(text, brand, partners)
    other_brand_named, text = _take_out(words.OTHER_BRANDS, text)

    season_match = _SEASON.search(text)
    season = _season_text(season_match) if season_match else ""
    text = _COLLECTION_NAME.sub(" ", _SLEEVES.sub(" ", _SEASON.sub(" ", text)))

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
    _, kinds = _find_types(_STUFFING.sub(" ", _normalize(title)), brand)
    return not (len(kinds) == 1 and kinds <= KINDS_WITHOUT_SIZE)


# ---- The size in a title ---------------------------------------------------------------------------

_LETTERS = "xxxl|xxl|xl|xs|s|m|l"
_LABEL = r"(?:サイズ|(?<![a-z])size)"
_VALUE = rf"(?:{_LETTERS}|[1-5]?[0-9](?:\.5)?)"

# The forms, the surest first. Each has a group "size", and some a group "region".
_SIZE_FORMS = (
    # "サイズ2", "size:50", "size US 9"
    re.compile(rf"{_LABEL}[\s:】\]]*(?:(?P<region>us|uk|eu|it|jp) ?)?(?P<size>{_VALUE})(?![a-wyz0-9.])"),
    # "Mサイズ", "4サイズ"; "1サイズ大きめ" is about the fit
    re.compile(rf"(?<![a-z0-9.\-])(?P<size>{_VALUE}) ?(?:サイズ|size(?![a-z]))(?!大|小|アップ|ダウン)"),
)
# Read with capitals kept: "US 9" is a size and "us" is a word, "M" is a size and the m of "n(n)" is not.
_REGION_FORM = re.compile(
    r"(?<![A-Za-z0-9])(?P<region>US|UK|EU|IT|JP) ?(?P<size>\d\d?(?:\.5)?|XXL|XL|XS|S|M|L)(?![A-Za-z0-9.\-])"
)
_CENTIMETERS = re.compile(r"(?<![0-9.])(?P<size>(?:2[2-9]|3[01])(?:\.[05])?|32(?:\.0)?) ?(?:cm|CM)")
_JAPANESE_NUMBER = re.compile(r"(?<![0-9])(?P<size>\d\d?)号")
_LETTER_ALONE = re.compile(r"(?<![A-Za-z0-9.'&\-])(?P<size>XXXL|XXL|XL|XS|S|M|L)(?![A-Za-z0-9.'&\-/])")
_NUMBER_ALONE = re.compile(
    r"(?<![A-Za-z0-9.\-#])(?<!\d,)(?P<size>[1-5]|2[89]|[34]\d|5[0-6])(?![A-Za-z0-9\-])(?![.,]\d)"
    # a number with a unit is a count, a price, or a date
    r"(?! ?(?:[円%点回年期着本枚個つ万千月代色割倍件時週目歳番]|日(?!本)|人(?!気)|cm|mm))"
)
# numbers that belong to something else: a price, a model's number, or the sides of a bag
_NOT_SIZES = re.compile(
    r"¥ ?\d[\d,]*|\d[\d,]* ?[万千]? ?円|(?:jordan|ジョーダン|ナンバー|number|no\.) ?\d+|\d+(?:\.\d+)? ?x ?\d+(?:\.\d+)?",
    re.IGNORECASE,
)
# a garment's or bag's measurement is not its size
_MEASUREMENT = re.compile(r"(?:高さ|幅|マチ|丈|縦|横|胸囲|ウエスト)[^0-9]{0,3}\d+(?:\.\d+)? ?cm", re.IGNORECASE)


def _size_text(match: re.Match, form: re.Pattern) -> str:
    size = match["size"].upper()
    if form is _CENTIMETERS:
        return f"{size} cm"
    region = match.groupdict().get("region")
    return f"{region.upper()} {size}" if region else size


def title_size(title: str, brand) -> str | None:
    """The size that the seller's title gives, as the seller wrote it, or None."""
    # capitals are kept here, unlike in _normalize, because some forms depend on them
    text = unicodedata.normalize("NFKC", _CROSSES.sub(" x ", title))
    # the brand's name, sleeves, and seasons hold letters and numbers that look like sizes
    for pattern in (_spelling_pattern(_brand_spellings(brand)), _SLEEVES, _SEASON):
        text = re.sub(pattern.pattern, " ", text, flags=re.IGNORECASE)
    text = _MEASUREMENT.sub(" ", text)

    lowered = text.lower()
    for form in _SIZE_FORMS:
        if match := form.search(lowered):
            return _size_text(match, form)
    for form in (_REGION_FORM, _CENTIMETERS, _JAPANESE_NUMBER):
        if match := form.search(text):
            return _size_text(match, form)
    # alone, the last one counts: sellers put the size at the end
    for form, searched in ((_LETTER_ALONE, text), (_NUMBER_ALONE, _NOT_SIZES.sub(" ", text))):
        if matches := list(form.finditer(searched)):
            return _size_text(matches[-1], form)
    return None
