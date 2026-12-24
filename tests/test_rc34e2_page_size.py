"""RC-34e2 criteria 26 to 30: short_title.page_size(description, size_field, category_name, is_bag).

The description is a list of lines, as on Yahoo's page.  A wrong size is worse than no size.
Every description here is made up.
"""
import re
import time

import pytest

from rc34e_helpers import JAPANESE


def read(description=None, field=None, category=None, *, bag=False):
    from watch import short_title

    return short_title.page_size(description, field, category, bag)


BAG_LINE = "マチ20cm,高さ32cm,幅58cm"


# ---------------------------------------------------------------- criterion 26


@pytest.mark.parametrize(
    "description, field, category, expected",
    [
        (["サイズ：S", BAG_LINE], "M", "Lサイズ", "S"),
        ([BAG_LINE], "M", "Lサイズ", "M"),
        ([BAG_LINE], None, "Lサイズ", "L"),
        ([BAG_LINE], None, "その他", "58 x 32 x 20 cm"),
        (["made-up"], None, "その他", None),
    ],
    ids=["description", "field", "category", "measurements", "nothing"],
)
def test_rc34e_c26_the_first_source_that_gives_a_size_wins(description, field, category, expected):
    assert read(description, field, category, bag=True) == expected


def test_rc34e_c26_the_sellers_own_number_beats_yahoos_letter():
    assert read(["■サイズ2：約バスト116cm"], "M", "Mサイズ") == "2"


# ---------------------------------------------------------------- criterion 27


@pytest.mark.parametrize(
    "lines, expected",
    [
        (["サイズは42です。"], "42"),
        (["■サイズ2：約バスト116cm"], "2"),
        (["【サイズ】M"], "M"),
        (["US M"], "US M"),
        (["希少なサイズ4でブルーです"], "4"),
    ],
)
def test_rc34e_c27_the_specs_descriptions(lines, expected):
    assert read(lines) == expected


@pytest.mark.parametrize(
    "lines, expected",
    [
        (["made-up jacket", "", "■状態：未使用", "■サイズ2：約バスト112cm 着丈70cm 肩幅57cm", "made-up"], "2"),
        (["新品未使用", "", "ブラック", "", "US M", "", "made-up shipping"], "US M"),
        (["肩幅：44  身幅：51  着丈：71 ", "希少なサイズ4でブルーです"], "4"),
        (["サイズは42です。", "", "made-up: no returns"], "42"),
        (["【サイズ】", "M", "【カラー】黒"], "M"),
        (["【サイズ】", "42"], "42"),
        (["SIZE：XL"], "XL"),
        (["size 43"], "43"),
        (["サイズ：Ｌ"], "L"),
        (["サイズ表記：48"], "48"),
        (["サイズ：US9.5"], "US 9.5"),
        (["サイズ：27.5cm"], "27.5 cm"),
        (["サイズ：43 1/2"], "43 1/2"),
        (["サイズ：2XL"], "2XL"),
        (["サイズ：M", "普段サイズLの方にもおすすめです"], "M"),
        (["サイズ：M", "サイズが合わないので出品します"], "M"),
        (["【サイズ】M", "モデルは身長180cmです"], "M"),
        (["サイズ2です", "サイズ2をお探しの方へ"], "2"),
        (["サイズ：M", "発送は60サイズです"], "M"),
    ],
)
def test_rc34e_c27_common_ways_of_writing(lines, expected):
    assert read(lines) == expected


@pytest.mark.parametrize(
    "line, expected",
    [
        ("サイズ：&nbsp;M", "M"),
        ("サイズ&#65306;42", "42"),
        ("SIZE&nbsp;&nbsp;43", "43"),
        ("【サイズ】&#65325;", "M"),  # a full-width M
        ("&lt;サイズ&gt; L", "L"),
    ],
)
def test_rc34e_c27_the_lines_of_a_page_hold_entities(line, expected):
    assert read([line]) == expected


# ---------------------------------------------------------------- criterion 28, and what only looks like a size


NO_SIZE = {
    "two-sizes-in-sentences": ["こちらはサイズ3です", "普段サイズ4の方におすすめ"],
    "two-in-one-sentence": ["今回はサイズ2とサイズ3があります"],
    "does-not-fit": ["サイズが合わない"],
    "does-not-fit-so-selling": ["サイズが合わないため出品します"],
    "feels-bigger": ["Mより大きめのサイズ感"],
    "measurements": ["肩幅45", "身幅53", "着丈70", "袖丈65"],
    "measurements-on-one-line": ["肩幅：46cm 身幅：53cm 着丈：74cm 袖丈：65cm"],
    "measurements-under-size": ["サイズ：肩幅45cm 身幅53cm 着丈70cm"],
    "measurements-under-a-heading": ["【サイズ】", "着丈約53cm", "身幅約44cm"],
    "label-above-the-number": ["身幅", "53"],
    "label-above-the-number-cm": ["肩幅（cm）", "46"],
    "chart-header": ["サイズ(cm) 肩幅46 身幅53 着丈30"],
    "waist": ["サイズ：ウエスト32cm 股下30cm"],
    "measured": ["実寸M"],
    "measured-label": ["サイズ：実寸M"],
    "fits-like": ["M相当"],
    "fits-like-label": ["サイズ：M相当"],
    "about": ["サイズ感はLくらいです"],
    "model": ["モデル身長180cm Lサイズ着用"],
    "model-wears": ["モデル：175cm 65kg サイズ3着用"],
    "model-line": ["モデル着用サイズ：M"],
    "height": ["身長180cm 体重70kgで普段着ています"],
    "chart": ["サイズ1：身幅50cm", "サイズ2：身幅53cm", "サイズ3：身幅56cm"],
    "sizes-sold": ["サイズ展開：S/M/L"],
    "sizes-listed": ["サイズ：S・M・L・XL"],
    "sizes-with-commas": ["size: 1, 2, 3"],
    "range": ["サイズ：M〜L"],
    "two-items": ["ジャケット：サイズM", "パンツ：サイズL"],
    "two-items-labels-first": ["サイズM（ジャケット）", "サイズ32（パンツ）"],
    "another-listing": ["他にもサイズ4を出品しています"],
    "parcel": ["発送は60サイズです"],
    "parcel-label-first": ["サイズ60で発送します"],
    "parcel-shipping": ["送料：宅急便サイズ80"],
    "parcel-small": ["宅急便コンパクト（専用BOXサイズ）で1点ずつ発送"],
    "one-size-bigger": ["1サイズ大きめの作りです"],
    "washing": ["洗濯表示：30℃以下", "洗濯機で2回洗いました"],
    "price": ["定価35,000円", "¥42,000で購入", "1円スタート"],
    "count": ["数量", "1"],
    "count-of-items": ["サイズ違いを3点出品中"],
    "date": ["2024年3月に購入", "26FW"],
    "rank": ["状態ランク：S", "Sランク"],
    "letters-of-words": ["M様専用", "L字ファスナー", "It&#39;s a nice item", "men&#39;s", "S/S", "L/S"],
    "entity-numbers": ["&#40;中古&#41;", "&yen;42,000", "&#34;made-up&#34;"],
    "not-said": ["サイズ：不明"],
    "see-photos": ["サイズは写真をご確認ください"],
    "free": ["サイズ：フリーサイズ"],
    "no-returns": ["サイズ交換、返品はできません。3日以内にご連絡ください"],
    "empty": [""],
    "no-lines": [],
}


@pytest.mark.parametrize("lines", NO_SIZE.values(), ids=NO_SIZE.keys())
def test_rc34e_c28_a_description_without_a_sure_size_gives_none(lines):
    assert read(lines) is None


# ---------------------------------------------------------------- criterion 29


@pytest.mark.parametrize(
    "lines, expected",
    [
        ([BAG_LINE], "58 x 32 x 20 cm"),
        (["【サイズ】", BAG_LINE], "58 x 32 x 20 cm"),
        (["サイズ：" + BAG_LINE], "58 x 32 x 20 cm"),
        (["幅58cm", "高さ32cm", "マチ20cm"], "58 x 32 x 20 cm"),
        (["高さ32cm,幅58cm"], "58 x 32 cm"),
        (["幅37.5cm 高さ28cm"], "37.5 x 28 cm"),
        (["マチ20cm,高さ32cm"], None),
        (["幅58cm"], None),
        (["ショルダー幅4cm", "高さ32cm"], None),
        (["持ち手の幅3cm", "高さ32cm"], None),
        (["持ち手の高さ10cm", "幅58cm"], None),
        (["幅123456789012345678cm 高さ123456789012345678cm"], None),
    ],
)
def test_rc34e_c29_a_bags_measurements(lines, expected):
    assert read(lines, bag=True) == expected


@pytest.mark.parametrize("lines", [[BAG_LINE], ["サイズ：" + BAG_LINE], ["【サイズ】", BAG_LINE]])
def test_rc34e_c29_a_jacket_gets_nothing_from_measurements(lines):
    assert read(lines) is None


# ---------------------------------------------------------------- Yahoo's field and the category


@pytest.mark.parametrize("value, expected", [("M", "M"), ("XL", "XL"), ("28.5cm", "28.5 cm"), ("Mサイズ", "M")])
def test_rc34e_c26_the_field_and_the_category_count_when_they_are_a_size(value, expected):
    assert read(field=value) == expected
    assert read(category=value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "フリーサイズ", "その他", "長袖", "ジャケット、上着", "男性用", "な～の", "ナイキ", "スニーカー", "長袖シャツ一般",
        "S/M", "XL以上", "Sサイズ以下", "", "   ", "60", "2000", "made-up words " * 20,
    ],
)
def test_rc34e_c26_the_field_and_the_category_count_only_as_a_size(value):
    assert read(field=value) is None
    assert read(category=value) is None


# ---------------------------------------------------------------- criterion 30, malformed and large input


@pytest.mark.parametrize("wrong", [None, 7, 2.5, True, {}, {"size": "M"}, [], [None], [7, {"a": 1}, ["M"]]])
def test_rc34e_c30_a_missing_or_wrongly_typed_value_counts_as_no_size(wrong):
    assert read(wrong, wrong, wrong) is None
    assert read(wrong, wrong, wrong, bag=True) is None


@pytest.mark.parametrize("wrong", [None, 7, {}, ["M"]])
def test_rc34e_c30_a_wrongly_typed_source_leaves_the_others(wrong):
    assert read(["サイズは42です。"], wrong, wrong) == "42"
    assert read(wrong, "M", wrong) == "M"
    assert read(wrong, wrong, "Mサイズ") == "M"


def test_rc34e_c30_a_description_that_is_one_text_is_never_misread():
    assert read("サイズ：M") in (None, "M")


@pytest.mark.parametrize(
    "lines",
    [
        ["made-up words and no size at all"] * 5000,
        ["サイズ" * 30_000],
        ["サイズ " + " " * 100_000 + "x"],
        ["1 " * 60_000],
        ["幅" * 30_000 + "1" * 30_000],
        ["&amp;" * 20_000],
        [""] * 50_000,
    ],
    ids=["many-lines", "one-word", "spaces", "numbers", "measure", "entities", "empty-lines"],
)
def test_rc34e_c30_a_very_long_description_is_read_quickly(lines):
    started = time.perf_counter()
    for bag in (False, True):
        read(lines, bag=bag)
    assert time.perf_counter() - started < 3


@pytest.mark.parametrize(
    "lines, bag",
    [
        (["サイズは42です。made-up secret words"], False),
        (["サイズ：<script>alert(1)</script>"], False),
        (["サイズ：" + "9" * 200], False),
        (["サイズ：M" + " made-up" * 100], False),
        ([BAG_LINE + " made-up secret words"], True),
    ],
)
def test_rc34e_c30_only_a_size_of_our_own_form_comes_out(lines, bag):
    found = read(lines, bag=bag)
    if found is not None:
        assert len(found) <= 30 and not JAPANESE.search(found)
        number = r"\d{1,3}(?:\.\d+)?(?: \d/\d)?"
        single = rf"(?:(?:US|UK|EU|IT|JP) )?(?:{number}|[2-5]XL|XXXL|XXL|XL|XS|S|M|L)(?: cm)?"
        assert re.fullmatch(rf"{single}|{number}(?: x {number}){{1,2}} cm", found), found
