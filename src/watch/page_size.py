"""
The size that an auction's page gives (RC-34e2): the description, Yahoo's size field, the category,
and for a bag its measurements. Word rules only: no clock, database, or network.

A description is long free text, so it is read much more strictly than a title: a size counts only
where it visibly is one, and two different sizes give none. A wrong size is worse than no size.
Only text made of our own size patterns comes out, never a piece of the seller's words.
"""

import html
import re
import unicodedata

from watch import title_words as words
from watch.size_patterns import FOOT_LENGTH, FRACTION, LETTERS, NEVER_A_SIZE, NUMBER, ignoring_case

# Far longer than a real description; a stranger's text must not keep the lookup busy.
MAX_DESCRIPTION_CHARS = 30_000
MAX_SENTENCE_CHARS = 500
MAX_SIZE_CHARS = 30

# ---- The pieces of a pattern. Text is read after NFKC, so "：" is ":" and "Ｍ" is "M" -----------------

_REGION = r"(?:(?P<region>us|uk|eu|it|jp) ?)?"  # "US 9"
_COUNTERS = "|".join(map(re.escape, (*words.COUNTED, "度")))  # "3点", "1度": counted, so no size
_NOT_MORE = r"(?![a-z0-9%])(?!\.\d)"  # "m" but not "mサイズs"'s "size", "9" but not "9.7"
_NUMBER_ENDS = rf"(?! ?(?:cm|mm|センチ|x ?\d))(?! {FRACTION})(?!{_COUNTERS})"  # "42 cm", "3枚"
# "27.5cm", "21号", "42", "M"
_VALUE_AND_UNIT = (
    rf"(?:(?P<cm>{FOOT_LENGTH}) ?cm{_NOT_MORE}"
    rf"|(?P<size>(?:{LETTERS}){_NOT_MORE}|{NUMBER}{_NOT_MORE}{_NUMBER_ENDS})号?)"
)
# "サイズ", "表記サイズ", "size"; an "オーバーサイズ" or a box's size is not one
_LABEL = (
    r"(?:表記サイズ|タグ表記|(?<!オーバー)(?<!フリー)(?<!ビッグ)(?<!ワン)(?<!box)サイズ(?:表記)?"
    r"|(?<![a-z])size(?![a-z]))"
)
# "サイズ：", "【サイズ】", "サイズは", "サイズ：メンズ"
_SEPARATORS = r"(?:[ :=】\])>」』〉》◇◆■□\[(【<「〈《・/|\-→]|は)*(?:(?:メンズ|レディース|ユニセックス)の? ?)?"
# what may stand after a size; "寄り", "が", or "に近い" may not
_ENDS_CLEANLY = (
    r"(?= ?(?:$|です|で(?!も)|になり|となり|表記|サイズ|と ?サイズ|の(?!方)"
    r"|[\s,.、:;()\[\]【】「」<>■□◆◇●○★☆※/・|♪~〜\-→§]))"
)
_BULLETS = r"[ ■□◆◇●○★☆※・▼▶◎*#\-【\[(<「『〈《]*"  # "■", "【"

# "サイズ2", "size: M"
_AFTER_LABEL = ignoring_case(rf"{_LABEL}{_SEPARATORS}{_REGION}{_VALUE_AND_UNIT}")
# "Lサイズ", "M size"; a small number here counts sizes ("2サイズ持っています")
_BEFORE_LABEL = ignoring_case(
    rf"(?:^|(?<=[ :、,/【\[(「<■□◆◇●○★☆※・なのは])|(?<=メンズ)|(?<=レディース)|(?<=ユニセックス)){_REGION}"
    rf"(?P<size>{LETTERS}|2[2-9]|[34]\d|5[0-6])(?: ?サイズ| size(?![a-z]))"
)
_CLEAN_END = ignoring_case(_ENDS_CLEANLY)
# "US M" alone on a line
_REGION_LINE = ignoring_case(
    rf"^{_BULLETS}(?P<region>us|uk|eu|it|jp) ?{_VALUE_AND_UNIT}(?:サイズ)?(?:です)?[ )】\]]*$"
)
# what may stand before the label in a line that is about the size: bullets, or "ジャケット:"
_LINE_START = ignoring_case(rf"{_BULLETS}(?:[^:、, ]{{1,8}}: ?)?(?:商品|本体)?")

# "サイズ：M、L", "size: 1, 2", "サイズ2とサイズ3", "3 or 4", "M L XL": several sizes, so none is the size
_AND_OR = "と|か|や|又は|または|もしくは|or|and|&|[+]"
_ONE = rf"(?:(?:us|uk|eu|it|jp) ?)?(?:{LETTERS}|{NUMBER}){_NOT_MORE}{_NUMBER_ENDS}"
_SEVERAL = (
    ignoring_case(
        rf"{_LABEL}{_SEPARATORS}{_ONE}(?:号|サイズ)? ?(?:[/・,、~〜\-→]|{_AND_OR}| ) ?(?:サイズ)? ?{_ONE}"
    ),
    # "M・Lサイズ"
    ignoring_case(rf"(?<![a-z0-9.])(?:{LETTERS}|\d\d) ?(?:[/・,、~〜]|{_AND_OR}) ?(?:{LETTERS}|\d\d) ?サイズ"),
)

# a size chart without the label on each row: "M 身幅50", "2：着丈70"
_CHART_ROW = ignoring_case(
    rf"^{_BULLETS}(?P<size>{LETTERS}|{NUMBER})(?:サイズ)?[ :/|]*(?=§|肩|身幅|身丈|着丈|袖|胸|ウエスト|股|総丈)"
)

# "【サイズ】" or "size:" with the size on a later line
_HEADING = ignoring_case(rf"{_BULLETS}(?:商品|実物)?(?:{_LABEL})[ :】\])>」』〉》◇◆■□→]*")
_UNDER_HEADING = ignoring_case(
    rf"[ ・]*{_REGION}{_VALUE_AND_UNIT}(?: ?サイズ)?(?:です)?(?: ?\([^()]*\))?"
)
_LIST_LINE = ignoring_case(rf"[ ・]*{_ONE}(?: ?[/・,、 ] ?{_ONE})+")

# "ポケットのサイズ", "箱サイズ": the size of a part or of a box, not of the item
_SIZE_OF_A_PART = re.compile(
    "(?:ポケット|ハンガー|箱|袋|ロゴ|プリント|ワッペン|柄|袖|襟|フード|石|チャーム|バックル|ボタン|ファスナー|カード|ソール)の? ?サイズ"
)

# Sentences about something else: a model, a parcel, or another listing. They are not read at all.
_ABOUT_SOMETHING_ELSE = ignoring_case(
    r"モデル(?:さん)?[ の:は]*(?:身長|着用|\d)|モデル(?:さん)? ?[:(]|(?<![a-z])model(?: is| wears| ?:)"
    r"|身長|体重|\d ?kg|着用サイズ|他に|他の|他も|ほかに|別の|別で|別に"
    r"|発送|送料|梱包|配送|宅急便|宅配|ゆうパ|レターパック|定形"
)
# Sentences about the buyer, the seller, or how the item was before an alteration: their size never is the answer, but it can make one unsure.
_ABOUT_A_PERSON = re.compile("普段|いつも|の方|方に|お探し|探して|おすすめ|オススメ|お勧め|私|自分|当方|合わな|合わず|欲し|展開|元々|もともと|元の")
# the lines right under these, up to an empty line, are about something else too
_BLOCK_HEADING = ignoring_case(
    rf"{_BULLETS}(?:着用)?(?:モデル(?:情報|着用)?|model)[ :】\]]*|.*(?:他に|他の|他も|ほかに|別の).*(?:出品|商品).*"
)


def _size_text(match: re.Match) -> str:
    """The size as we show it: "US 9.5", "27.5 cm", "M"."""
    found = match.groupdict()
    size = f"{found['cm']} cm" if found.get("cm") else found["size"].upper()
    return f"{found['region'].upper()} {size}" if found.get("region") else size


def _plain(line: str) -> str:
    """One line of the page: entities decoded, full-width letters made normal, and spaces single."""
    text = html.unescape(line).replace("½", " 1/2")  # before NFKC, which would glue it to the number
    text = unicodedata.normalize("NFKC", text).replace("×", " x ")
    return " ".join(text.split())


# ---- The description ---------------------------------------------------------------------------------


class _Sizes:
    """Every size that a description names, sorted by how much each mention can be trusted."""

    def __init__(self, is_bag: bool):
        self.is_bag = is_bag
        self.lines = set()  # from a line that is about the size
        self.sentences = set()  # from inside a sentence
        self.answers = set()  # those of both that end cleanly, so they may be shown
        self.about_a_person = set()
        self.chart_rows = set()
        self.several = False  # a list or a range of sizes

    def add(self, match: re.Match, *, line: bool, clean: bool) -> None:
        if self.is_bag and match.groupdict().get("cm"):
            return  # a bag's "30cm" is a side of it, not a size
        size = _size_text(match)
        (self.lines if line else self.sentences).add(size)
        if clean:
            self.answers.add(size)

    def one_size(self) -> str | None:
        if self.several or len(self.chart_rows) > 1:
            return None
        named = self.lines | self.sentences
        if not self.lines:
            # without a line of its own, any other size that is mentioned makes it unsure
            named |= self.about_a_person
        if len(named) != 1:
            return None
        return next(iter(named & self.answers), None)


def _read_sentence(sentence: str, found: _Sizes) -> None:
    if _ABOUT_SOMETHING_ELSE.search(sentence):
        return
    blanked = sentence
    for pattern in (_SIZE_OF_A_PART, *NEVER_A_SIZE):
        # "§", not a space, so that what follows a measurement is not read as standing beside the label
        blanked = pattern.sub("§", blanked)
    mentions = [*_AFTER_LABEL.finditer(blanked), *_BEFORE_LABEL.finditer(blanked)]
    if _ABOUT_A_PERSON.search(sentence):
        found.about_a_person.update(_size_text(match) for match in mentions)
        return
    if any(pattern.search(sentence) for pattern in _SEVERAL):
        found.several = True
    if row := _CHART_ROW.match(blanked):
        found.chart_rows.add(row["size"].upper())
    if match := _REGION_LINE.match(blanked):
        found.add(match, line=True, clean=True)
    for match in mentions:
        found.add(
            match,
            line=bool(_LINE_START.fullmatch(blanked[: match.start()])),
            clean=bool(_CLEAN_END.match(blanked, match.end())),
        )


def _description_size(description, is_bag: bool) -> str | None:
    """The one size that the description's lines name, or None."""
    if not isinstance(description, list):
        return None
    raw = [line for line in description if isinstance(line, str)]
    if sum(map(len, raw)) > MAX_DESCRIPTION_CHARS:
        return None
    found = _Sizes(is_bag)
    skipping = under_heading = False
    for line in map(_plain, raw):
        if not line:
            skipping = False
            continue
        if skipping:
            continue
        if under_heading:
            # "【サイズ】" then "M"; more than one such line is a list
            if match := _UNDER_HEADING.fullmatch(line):
                found.add(match, line=True, clean=True)
                continue
            found.several = found.several or bool(_LIST_LINE.fullmatch(line))
            under_heading = False
        for sentence in re.split(r"[。!?]", line):
            sentence = sentence.strip()
            if len(sentence) > MAX_SENTENCE_CHARS:
                # too long to read, and if it speaks of a size we cannot know which
                found.several = found.several or bool(re.search("サイズ|size", sentence, re.IGNORECASE))
            elif sentence:
                _read_sentence(sentence, found)
        if len(line) <= MAX_SENTENCE_CHARS:
            under_heading = bool(_HEADING.fullmatch(line))
            skipping = bool(_BLOCK_HEADING.fullmatch(line))
    return found.one_size()


# ---- Yahoo's size field and the category -------------------------------------------------------------

# the whole value must be a size: "M", "28.5cm", "Mサイズ", but not "S/M", "XL以上", or "フリーサイズ"
_WHOLE_VALUE = ignoring_case(
    rf"{_REGION}(?:(?P<cm>{FOOT_LENGTH}) ?cm|(?P<size>{LETTERS}|(?:[1-4]?[0-9]|5[0-6])(?:\.5)?))(?: ?サイズ)?"
)


def _listed_size(value, is_bag: bool) -> str | None:
    if not isinstance(value, str) or len(value) > MAX_SIZE_CHARS:
        return None
    match = _WHOLE_VALUE.fullmatch(_plain(value))
    if match is None or (is_bag and match["cm"]):
        return None
    return _size_text(match)


# ---- A bag's measurements ----------------------------------------------------------------------------

# A side's word must start its piece of the line: "身幅" and "持ち手の高さ" are not the bag's sides.
_SIDE_START = r"(?:(?<![^ ,、。:/(【】\[\]・■□◆●★※])|(?<=本体)|(?<=本体の)|(?<=約))"
_LENGTH = r"[ :】]*(?:約 ?)?(?P<cm>[1-9]\d?(?:\.\d)?|1\d\d) ?(?:cm|センチ)"
_WIDTH, _HEIGHT, _DEPTH = (
    ignoring_case(rf"{_SIDE_START}(?:{side}){_LENGTH}")
    for side in ("横幅|全幅|幅|横|ヨコ", "高さ|縦|タテ", "マチ幅|マチ|奥行き|奥行")
)
# after one of these, a line speaks of a part of the bag and no longer of the bag
_PART_OF_A_BAG = re.compile("持ち手|ハンドル(?!バッグ)|ショルダー(?!バッグ)|ストラップ|ベルト|紐|ヒモ|チェーン|ポケット")


def _bag_size(description) -> str | None:
    """ "58 x 32 x 20 cm": width, height, and depth if given. Without both of the first two, nothing."""
    if not isinstance(description, list):
        return None
    raw = [line for line in description if isinstance(line, str)]
    if sum(map(len, raw)) > MAX_DESCRIPTION_CHARS:
        return None
    sides = {_WIDTH: set(), _HEIGHT: set(), _DEPTH: set()}
    about_a_part = False
    for line in map(_plain, raw):
        if not line:
            about_a_part = False
        if about_a_part:
            continue
        part = _PART_OF_A_BAG.search(line)
        whole = line[: part.start()] if part else line
        for side, lengths in sides.items():
            lengths.update(match["cm"] for match in side.finditer(whole))
        # "【ストラップ】" alone: the lines under it are the strap's
        about_a_part = bool(part) and not re.search(r"\d", line)
    width, height, depth = sides.values()
    # two widths are two things, and a guess would be wrong half of the time
    if len(width) != 1 or len(height) != 1 or len(depth) > 1:
        return None
    return " x ".join([*width, *height, *depth]) + " cm"


# ---- All sources -------------------------------------------------------------------------------------


def page_size(description, size_field, category_name, is_bag: bool) -> str | None:
    """
    The size of an auction's page, or None. The surest source that gives one wins.

    The values are the page's own, so any of them may be missing or of a wrong type.
    description is a list of lines. A bag's measurements count only for a bag.
    """
    return (
        _description_size(description, is_bag)
        or _listed_size(size_field, is_bag)
        or _listed_size(category_name, is_bag)
        or (_bag_size(description) if is_bag else None)
    )
