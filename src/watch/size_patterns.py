"""
The patterns of a size, shared by the title's rules (short_title.py) and the page's rules (page_size.py).

A wrong size is worse than no size, so NEVER_A_SIZE names what only looks like one.
"""

import re

LETTERS = "[2-5]xl|xxxl|xxl|xl|xs|s|m|l"  # "2xl", "m"
FRACTION = "[1357]/[248]"  # "1/2", "3/8"
NUMBER = rf"[1-5]?[0-9](?:\.5| {FRACTION})?"  # "42", "9.5", "43 1/2"
VALUE = rf"(?:{LETTERS}|{NUMBER})"
ANY_SIZE = rf"(?<![a-z0-9])(?:{LETTERS}|\d\d?)"  # where one starts, inside the patterns below
# "28.5": from 22 to 32 centimeters, the length of a foot
FOOT_LENGTH = r"(?:2[2-9]|3[01])(?:\.[05])?|32(?:\.0)?"


def ignoring_case(pattern: str) -> re.Pattern:
    return re.compile(pattern, re.IGNORECASE)


# What is blanked before any form is tried. The order matters: a measurement goes before "実寸" is looked at.
NEVER_A_SIZE = (
    # "肩幅45", "着丈約70", "股下 28cm", "裾幅：22": a measurement of the garment or bag
    ignoring_case(
        r"(?:肩幅|身幅|着丈|袖丈|総丈|股下|股上|ウエスト|裾|渡り|長さ|全長|ヒール|高さ|幅|マチ|丈|縦|横|胸囲)"
        r"(?:幅|約|は| |:|】)*\d+(?:\.\d+)?(?: ?cm)?"
    ),
    # "47x37cm", "47×37×12 cm": the sides of a bag
    ignoring_case(r"\d+(?:\.\d+)?(?: ?cm)?(?: ?x ?\d+(?:\.\d+)?)+ ?cm"),
    # "¥9,800", "1円スタート", "1万円": a price
    re.compile(r"¥ ?\d[\d,]*|(?<![\d,])\d[\d,]* ?[万千]? ?円"),
    # "ランクs", "状態s", "sランク", "s級": how good the condition is
    ignoring_case(r"(?:ランク|状態|評価) ?:? ?s(?![a-z]| ?(?:サイズ|size))|(?<![a-z0-9])s ?(?:ランク|級)"),
    # "11号帆布": how heavy the canvas is
    re.compile(r"\d+号(?=帆布|キャンバス)"),
    # "1サイズ大きめ": how much bigger it fits
    ignoring_case(r"\d ?サイズ(?:大き|小さ|アップ|ダウン|up|down)"),
    # "m/l", "s〜m", "42~44": a range names no one size
    ignoring_case(rf"(?<![a-z0-9/])(?:{LETTERS}) ?[/~〜\-] ?(?:{LETTERS})(?![a-z])|\d+ ?[~〜] ?\d+"),
    # "25-26cm": the same with a plain dash, which without "cm" can be a product code
    ignoring_case(r"(?<![\d.])\d+(?:\.\d)? ?- ?\d+(?:\.\d)? ?cm"),
    # "実寸m", "実寸lサイズ": what it measures like
    ignoring_case(rf"実寸 ?:?(?:サイズ)? ?(?:{LETTERS}|\d\d?)(?:サイズ)?(?:相当)?"),
    # "m相当", "lサイズ相当", "mより大きめ": what it fits like
    ignoring_case(rf"{ANY_SIZE} ?(?:サイズ)? ?(?:相当|程度|くらい|ぐらい|位|より)"),
    # "l字ファスナー", "sロゴ", "s logo": the shape of a letter; "m様": a buyer called M
    ignoring_case(r"(?<![a-z0-9])[sml](?: ?[字型様]|ロゴ|(?<!サイズ.)(?<!size .) logo)"),
    # "1/2 zip": a fraction without a whole number before it
    re.compile(rf"(?<![0-9] )(?<![0-9]){FRACTION}(?![0-9])"),
)
