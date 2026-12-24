"""
The size that an auction's page gives (RC-34e2): the description, Yahoo's size field, the category,
and for a bag its measurements. Word rules only: no clock, database, or network.

A description is long free text, and a wrong size is worse than none. So it is read with one idea:
blank what is not a size, and answer only when exactly one size is left and it stands clearly beside
the item's own label. Only text made of our own size patterns comes out, never the seller's words.
"""

import html
import re
import unicodedata

from watch import title_words as words
from watch.size_patterns import FOOT_LENGTH, FRACTION, LETTERS, NEVER_A_SIZE, ignoring_case

# Far longer than a real description; a stranger's text must not keep the lookup busy.
MAX_DESCRIPTION_CHARS = 30_000
MAX_SENTENCE_CHARS = 500
MAX_SIZE_CHARS = 30

# ---- The pieces of a pattern. Text is read after NFKC, so "：" is ":" and "Ｍ" is "M" -----------------

_REGION = r"(?:(?P<region>us|uk|eu|it|jp) ?)?"  # "US 9"
_NUMBER = rf"(?:\d{{1,2}}(?:\.5| {FRACTION})?)"  # "42", "9.5", "43 1/2"
# what turns a number into a length, a weight, or a count: "42 cm", "3枚", "5段階"
_UNITS = "|".join(map(re.escape, (*words.COUNTED, "度", "種", "段", "パターン", "kg", "g", "センチ", "インチ")))
# "m" but not "medium", "9" but not "9.7", and not the "7" of a hat's "7-1/4", whose fraction is blanked
_NOT_MORE = r"(?![a-z0-9'])(?!\.\d)(?![.\-・]§)"
_NO_UNIT = rf"(?! ?(?:{_UNITS}))"
_SIZE = rf"(?P<size>(?:{LETTERS}){_NOT_MORE}|{_NUMBER}{_NOT_MORE}{_NO_UNIT})号?"
_FOOT_CM = rf"(?P<cm>{FOOT_LENGTH}) ?cm(?![a-z0-9])"  # "27.5cm"

_LABEL = r"(?:表記サイズ|サイズ表記|タグ表記|表記|サイズ|(?<![a-z])size(?![a-z]))"
# "サイズ：", "【サイズ】", "サイズ…", "サイズは", "サイズ：メンズ", and "約" before a ring's number: "サイズ：約21号".
# Any signs may stand between, but not "§" (something blanked) or "〜" ("up to").
_SEPARATORS = r"(?:[^\w§~〜]|は)*(?:(?:メンズ|レディース|ユニセックス)の? ?)?(?:約 ?(?=\d{1,2}(?:\.5)?号))?"
# what may stand right after the size; "寄り", "も", or "に近い" may not
_ENDS_CLEANLY = ignoring_case(
    r" ?(?:$|です|で(?!も)|になり|となり|表記|サイズ|と ?サイズ|の(?!方)"
    r"|[\s,.、:;()\[\]【】「」<>■□◆◇●○★☆※/・|♪~〜\-→§])"
)

# the three ways a size is written
_AFTER_LABEL = ignoring_case(rf"{_LABEL}{_SEPARATORS}{_REGION}(?:{_FOOT_CM}|{_SIZE})")  # "サイズ：2"
_BEFORE_LABEL = ignoring_case(  # "Lサイズ", "M size"; a small number here counts sizes: "2サイズ持っています"
    rf"(?<![a-z0-9.\-]){_REGION}(?P<size>{LETTERS}|2[2-9]|[34]\d|5[0-6])(?: ?サイズ| size(?![a-z]))"
)
_REGION_LINE = ignoring_case(  # "US M" alone on a line
    rf"\W*(?P<region>us|uk|eu|it|jp) ?(?:{_FOOT_CM}|{_SIZE})(?:サイズ)?(?:です)?\W*"
)
# anything that looks like a size, wherever it stands
_ANY_SIZE_TOKEN = ignoring_case(rf"(?<![a-z0-9.'])(?<![0-9],){_REGION}{_SIZE}")
_CHART_ROW = ignoring_case(  # "M 身幅50", "2：着丈70"
    rf"\W*{_SIZE}(?:サイズ)?[ :/|]*(?=§|肩|身幅|身丈|着丈|袖|胸|ウエスト|股|総丈)"
)
_HAS_LABEL = ignoring_case(_LABEL)

# ---- What is not the item's size ---------------------------------------------------------------------

# "①" becomes a plain "1" under NFKC, so circled numbers are blanked before it
_CIRCLED_NUMBERS = re.compile("[①-⓿❶-➓]")
# "(1)着丈", "1.身幅", "2)肩幅": the number of a line in a list
_LIST_NUMBER = re.compile(r"\(\d{1,2}\)(?=[^\d\s)]{2})|(?<![\d.])\d{1,2}[.)、] ?(?=[^\d\s§a-zA-Z(]{2})")
# "(S)" or "(27cm)" right after a size only says it another way
_REMARK_AFTER_A_SIZE = ignoring_case(r"(?<=[a-z0-9号]) ?\([^()]*\)")
_NOT_A_SIZE = (
    _LIST_NUMBER,
    *NEVER_A_SIZE,
    ignoring_case(r"\d+(?:\.\d+)? ?x ?\d+(?:\.\d+)?|(?<![a-z])[sl]/s(?![a-z])"),  # "8 x 32"; sleeves
)
# A sentence is cut here, because what follows is an estimate and not what the item's label says.
_ESTIMATE = ignoring_case(
    r"(?:参考|推奨|目安|推定|対応|適応|対象|希望|体感|日本|国内|実寸)(?:の| )?(?:サイズ|size)"
    r"|サイズ(?:の)?(?:目安|イメージ|感)"
)
# A sentence about someone or something else is not read at all. "他のサイト" is only another website.
_SOMEONE_ELSE = ignoring_case(
    r"モデル(?:さん)?[ の:は]*(?:身長|着用|\d)|モデル(?:情報| ?[:(])|着用モデル|model(?: is| wears| ?:)"
    r"|^\W*(?:モデル|model)\W*$|着用者|着用サイズ|スタッフ|マネキン|トルソー|画像|写真|着画|サンプル|身長|体重|\d ?kg"
    r"|他に|他の(?!サイト)|他も|ほかに|別の|別で|別に|同梱|関連商品|こちらもおすすめ"
    r"|発送|送料|梱包|配送|急便|宅急便|宅配|ヤマト|クロネコ|佐川|ゆうパ|レターパック|ネコポス|クリックポスト"
    r"|らくらく|定形|ダンボール|(?<![a-z])ems(?![a-z])"
)
# Sentences about a person, or about how the item was altered, never give the answer.
_ABOUT_A_PERSON = re.compile("普段|いつも|の方|方に|お探し|探して|おすすめ|オススメ|お勧め|私|自分|当方|合わな|合わず|欲し|展開")
_ALTERED = re.compile("直し|詰め|元は|元々|もともと|元の|縮")
# a length in centimeters beside one of these measures a part, not the foot
_MEASURES_A_PART = re.compile("ソール|ヒール|幅|丈|股|ウエスト|裾|全長|長さ|高さ|実寸|実測|採寸|ロゴ|パッチ|ワッペン|プリント|チェーン|直径|縦|横|マチ")

# ---- What makes a size clearly the item's own --------------------------------------------------------

# before the label of a line that is about the size: bullets, and only words that mean "this item"
_OWN_LINE = ignoring_case(
    r"\W*(?:(?:こちらの|表記|商品|実物|本体|タグ|メーカー|リング|メンズ)の?\W*)*"
    r"(?:(?:カラー|色)[: ]*\S{1,8}[ /、,]+)?"
)
# or a sentence that leads to it: "こちらは", "希少な". A noun before the label ("ロゴサイズ") would own the size.
_LEADS_TO_IT = re.compile(r"(?:こちらは|商品は|品は|出品は|な|(?<!違)い|(?:希少|人気|貴重|大きめ|小さめ)の|^\W*メンズ)\W*$")


def _size_text(match: re.Match) -> str:
    """The size as we show it: "US 9.5", "27.5 cm", "M"."""
    found = match.groupdict()
    size = f"{found['cm']} cm" if found.get("cm") else found["size"].upper()
    return f"{found['region'].upper()} {size}" if found.get("region") else size


def _plain(line: str) -> str:
    """One line of the page: entities decoded, full-width letters made normal, and spaces single."""
    text = _CIRCLED_NUMBERS.sub("§", html.unescape(line))
    text = text.replace("½", " 1/2")  # before NFKC, which would glue it to the number
    text = unicodedata.normalize("NFKC", text).replace("×", " x ")
    return " ".join(text.split())


# ---- Step 1: which lines are read --------------------------------------------------------------------


def _is_only_sizes(line: str) -> bool:
    """A line such as "M", "US 9.5", or "・S / M": it belongs to the label above it."""
    rest = re.sub(r"\([^()]*\)|\d+(?:\.\d)? ?cm", "", line, flags=re.IGNORECASE)
    rest, found = _ANY_SIZE_TOKEN.subn("", rest)
    return bool(found) and not re.sub(r"サイズ|です|号|\W", "", rest)


def _lines_to_read(description: list[str]) -> list[str]:
    """
    The lines that can speak of the item, each label together with the bare sizes under it.

    ["【サイズ】", "M"] is read as "【サイズ】 M", so "サイズ：S", "M", "L" is one line with three sizes.
    """
    lines = []
    skipping = after_label = False
    for line in map(_plain, description):
        if not line:
            skipping = False
        elif skipping:
            continue
        elif after_label and _is_only_sizes(line):
            lines[-1].append(line)
        else:
            lines.append([line])
            after_label = bool(_HAS_LABEL.search(line))
            # a short heading such as "【発送サイズ】" or "モデル情報": the lines under it are not the item's
            skipping = len(line) <= 20 and bool(_SOMEONE_ELSE.search(line)) and not _ANY_SIZE_TOKEN.search(line)
    return [" ".join(parts) for parts in lines]


# ---- Steps 2 and 3: the sizes of one sentence, and the answer ----------------------------------------


class _Sizes:
    """
    Every size that the description mentions, and which of them may be the answer.

    Worked example, for the lines "サイズ：2（着丈70cm）", "参考サイズ：M", and "モデルはサイズ3着用":
      1. "サイズ：2（着丈70cm）": the remark after the 2 is blanked. "2" stands beside a label at the
         start of the line, so it is mentioned on the item's own line, and it is clear.
      2. "参考サイズ：M": an estimate, so the sentence is cut before it. Nothing is left.
      3. "モデルはサイズ3着用": about a model, so it is not read.
    One size is mentioned and it is clear, so the answer is "2". Had a line said "サイズ：3" too,
    two sizes would be mentioned, and the answer would be none.
    """

    def __init__(self, is_bag: bool, may_be_shoes: bool):
        self.centimeters = may_be_shoes and not is_bag
        self.own = set()  # on a line that starts with the item's label
        self.other = set()  # anywhere else
        self.of_people = set()  # in a sentence about a person: "普段Lの方に"
        self.clear = set()  # may be shown
        self.unsure = False

    def read(self, sentence: str) -> None:
        if len(sentence) > MAX_SENTENCE_CHARS:
            # too long to read, and if it speaks of a size we cannot know which
            self.unsure = self.unsure or bool(_HAS_LABEL.search(sentence))
            return
        if _SOMEONE_ELSE.search(sentence):
            return
        # both are asked of the whole sentence, before anything in it is blanked
        measures_a_part = bool(_MEASURES_A_PART.search(sentence))
        altered = bool(_ALTERED.search(sentence))
        if estimate := _ESTIMATE.search(sentence):
            sentence = sentence[: estimate.start()]
        for pattern in _NOT_A_SIZE:
            # "§", not a space, so that what follows is not read as standing beside the label
            sentence = pattern.sub("§", sentence)
        sentence = _REMARK_AFTER_A_SIZE.sub(" ", sentence)

        mentions = [*_AFTER_LABEL.finditer(sentence), *_BEFORE_LABEL.finditer(sentence)]
        if region_line := _REGION_LINE.fullmatch(sentence):
            mentions.append(region_line)
        # a length counts only for what may be a shoe, and never beside a sole or another part
        mentions = [
            match for match in mentions
            if not match.groupdict().get("cm") or (self.centimeters and not measures_a_part)
        ]
        if _ABOUT_A_PERSON.search(sentence):
            self.of_people.update(map(_size_text, mentions))
            return
        if row := _CHART_ROW.match(sentence):
            self.other.add(_size_text(row))
        if not mentions:
            return
        # beside a label, every other size of the sentence counts too: "サイズ：M、L" or "M（上）L（下）"
        self.other.update(map(_size_text, _ANY_SIZE_TOKEN.finditer(sentence)))
        for match in mentions:
            before = sentence[: match.start()]
            own = match is region_line or bool(_OWN_LINE.fullmatch(before))
            (self.own if own else self.other).add(_size_text(match))
            leads = own or _LEADS_TO_IT.search(before)
            ends = match is region_line or _ENDS_CLEANLY.match(sentence, match.end())
            if leads and ends and not altered:
                self.clear.add(_size_text(match))

    def answer(self) -> str | None:
        mentioned = self.own | self.other
        if not self.own:
            # without a line of its own, a size named for a person makes it unsure
            mentioned |= self.of_people
        if self.unsure or len(mentioned) != 1:
            return None
        return next(iter(mentioned & self.clear), None)


def _text_lines(description) -> list[str]:
    """The page's description as a list of texts; anything else, or an absurdly long one, is empty."""
    if not isinstance(description, list):
        return []
    lines = [line for line in description if isinstance(line, str)]
    return lines if sum(map(len, lines)) <= MAX_DESCRIPTION_CHARS else []


def _description_size(description, is_bag: bool, may_be_shoes: bool) -> str | None:
    """The one size that the description names for this item, or None."""
    sizes = _Sizes(is_bag, may_be_shoes)
    for line in _lines_to_read(_text_lines(description)):
        for sentence in re.split("[。!?※]", line):
            if sentence.strip():
                sizes.read(sentence.strip())
    return sizes.answer()


# ---- Yahoo's size field and the category -------------------------------------------------------------

# the whole value must be a size: "M", "28.5cm", "Mサイズ", but not "S/M", "XL以上", or "フリーサイズ"
_WHOLE_VALUE = ignoring_case(
    rf"{_REGION}(?:(?P<cm>{FOOT_LENGTH}) ?cm|(?P<size>{LETTERS}|(?:[1-4]?[0-9]|5[0-6])(?:\.5)?))(?: ?サイズ)?"
)


def _listed_size(value, centimeters: bool) -> str | None:
    if not isinstance(value, str) or len(value) > MAX_SIZE_CHARS:
        return None
    match = _WHOLE_VALUE.fullmatch(_plain(value))
    if match is None or (match["cm"] and not centimeters):
        return None
    return _size_text(match)


# ---- A bag's measurements ----------------------------------------------------------------------------

# A side's word must start its piece of the line: "身幅" and "持ち手の高さ" are not the bag's sides.
_SIDE_START = r"(?:(?<![^ ,、。:/(【】\[\]・■□◆●★])|(?<=本体)|(?<=本体の)|(?<=約))"
_LENGTH = r"[ :】]*(?:約 ?)?(?P<cm>[1-9]\d?(?:\.\d)?|1\d\d) ?(?:cm|センチ)"
_WIDTH, _HEIGHT, _DEPTH = (
    ignoring_case(rf"{_SIDE_START}(?:{side}){_LENGTH}")
    for side in ("横幅|全幅|幅|横|ヨコ", "高さ|縦|タテ", "マチ幅|マチ|奥行き|奥行")
)
# after one of these, a line speaks of a part of the bag and no longer of the bag
_PART_OF_A_BAG = re.compile("持ち手|ハンドル(?!バッグ)|ショルダー(?!バッグ)|ストラップ|ベルト|紐|ヒモ|チェーン|ポケット")
# a short line with one of these and no number heads lines that measure something else
_OTHER_THING = re.compile(_PART_OF_A_BAG.pattern + "|保存袋|ダスト|ポーチ|巾着|箱|付属|ロゴ|タグ|刺繍|ワッペン|発送|梱包|配送")
# All that may stand beside the sides. Anything else ("底に汚れ", "A4書類") says that something else is measured.
_BESIDE_SIDES = ignoring_case(
    r"(?:(?:ショルダー|トート|ハンド)?バッグ|サイズ|size|本体|寸法|採寸|約|センチ|cm|程度?|ほど|くらい|です|x|\W)*"
)


def _bag_size(description) -> str | None:
    """ "58 x 32 x 20 cm": width, height, and depth if given. Without both of the first two, nothing."""
    sides = {_WIDTH: set(), _HEIGHT: set(), _DEPTH: set()}
    skipping = False
    for line in map(_plain, _text_lines(description)):
        if not line:
            skipping = False
        if skipping:
            continue
        if len(line) <= 20 and not re.search(r"\d", line) and _OTHER_THING.search(line):
            skipping = True
            continue
        part = _PART_OF_A_BAG.search(line)
        rest = line[: part.start()] if part else line
        if len(rest) > MAX_SENTENCE_CHARS:
            continue
        found = {side: [match["cm"] for match in side.finditer(rest)] for side in sides}
        for side in sides:
            rest = side.sub(" ", rest)
        if _BESIDE_SIDES.fullmatch(rest):
            for side, lengths in found.items():
                sides[side].update(lengths)
    width, height, depth = sides.values()
    # two widths are two things, and a guess would be wrong half of the time
    if len(width) != 1 or len(height) != 1 or len(depth) > 1:
        return None
    return " x ".join([*width, *height, *depth]) + " cm"


# ---- All sources -------------------------------------------------------------------------------------


def page_size(description, size_field, category_name, is_bag: bool, *, may_be_shoes: bool = True) -> str | None:
    """
    The size of an auction's page, or None. The surest source that gives one wins.

    The values are the page's own, so any of them may be missing or of a wrong type.
    description is a list of lines. A bag's measurements count only for a bag, and centimeters
    only for what may be a shoe.
    """
    centimeters = may_be_shoes and not is_bag
    return (
        _description_size(description, is_bag, may_be_shoes)
        or _listed_size(size_field, centimeters)
        or _listed_size(category_name, centimeters)
        or (_bag_size(description) if is_bag else None)
    )
