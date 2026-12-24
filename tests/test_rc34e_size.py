"""RC-34e1 criteria 12 to 14: the size in a title."""
import pytest

from rc34e_helpers import *  # noqa: F401,F403

WITH_SIZE = [(brand_id, title, found) for brand_id, title, _, found in EXAMPLES if found]
# the others' sizes come from their pages (RC-34e2), or there is none
WITHOUT_SIZE = [(brand_id, title) for brand_id, title, _, found in EXAMPLES if not found]


@pytest.mark.parametrize("brand_id, title, expected", WITH_SIZE, ids=range(len(WITH_SIZE)))
def test_rc34e_c12_each_example_title_with_a_size_gives_it(brand_id, title, expected):
    assert size(title, brand_id) == expected


@pytest.mark.parametrize("brand_id, title", WITHOUT_SIZE, ids=range(len(WITHOUT_SIZE)))
def test_rc34e_c12_an_example_title_without_a_size_gives_none(brand_id, title):
    assert size(title, brand_id) is None


@pytest.mark.parametrize(
    "written, expected",
    [
        ("Mサイズ", "M"), ("SIZE:50", "50"), ("size43", "43"), ("US9.5 27.5㎝", "US 9.5"), ("/41 /080", "41"),
        ("21号", "21"), ("黄色XL", "XL"), ("サイズＬ", "L"),
    ],
)
def test_rc34e_c13_a_size_is_read_however_it_is_written(written, expected):
    assert size(f"SUPREME ジャケット {written}") == expected


@pytest.mark.parametrize(
    "written",
    [
        "S/S", "L/S", "Air Jordan 5", "ナンバー1", "1円", "1 円", "3枚", "2000年代", "19SS", "/080", "オーバーサイズ",
        "No.1", "定価4,000円", "定価3万円", "2月5日",
    ],
)
def test_rc34e_c14_other_numbers_and_letters_give_no_size(written):
    assert size(f"SUPREME ジャケット {written}") is None


@pytest.mark.parametrize("number", ["1", "5", "28", "56"])
def test_rc34e_c14_a_number_alone_counts_from_1_to_5_and_28_to_56(number):
    assert size(f"VISVIM ジャケット {number}", VISVIM) == number


@pytest.mark.parametrize("number", ["0", "6", "27", "57", "100"])
def test_rc34e_c14_any_other_number_alone_is_no_size(number):
    assert size(f"VISVIM ジャケット {number}", VISVIM) is None


@pytest.mark.parametrize(
    "written, expected",
    [
        ("22cm", "22 cm"), ("32cm", "32 cm"), ("EU 42", "EU 42"), ("IT48", "IT 48"),
        ("サイズ2 M", "2"), ("M サイズ 3", "3"), ("US9 M", "US 9"),
    ],
)
def test_rc34e_c13_the_surest_form_wins(written, expected):
    assert size(f"SUPREME ジャケット {written}") == expected


@pytest.mark.parametrize("written", ["21cm", "33cm"])
def test_rc34e_c14_centimeters_outside_22_to_32_are_no_size(written):
    assert size(f"SUPREME ジャケット {written}") is None


@pytest.mark.parametrize("title", ["", "★☆！？", "x" * 1000, "あ" * 1000, "SUPREME シュプリーム"])
def test_rc34e_c14_a_title_without_a_size_gives_none_without_an_error(title):
    assert size(title) is None


# ---------------------------------------------------------------- review findings: a wrong size is worse than none

NONE = (None,)


def check_size(title, brand_id, *allowed):
    found = size(title, brand_id)
    assert found in allowed, f"{title!r} gave {found!r}, wanted one of {allowed}"


@pytest.mark.parametrize(
    "brand_id, title, expected",
    [
        (SUPREME, "Supreme パーカー サイズ2XL", "2XL"),
        (SUPREME, "SUPREME Antihero 45 パーカー 2XL", "2XL"),
        (SUPREME, "Supreme パーカー 3XL", "3XL"),
        (SUPREME, "Supreme パーカー 4XL", "4XL"),
        (SUPREME, "Supreme ジーンズ サイズ4×32", "4"),
        (KAPITAL, "KAPITAL ジャケット サイズ 3XL", "3XL"),
        (VISVIM, "VISVIM Tシャツ 2XLサイズ", "2XL"),
        (RICK, "Rick Owens ジャケット size 4XL", "4XL"),
        (UNDERCOVER, "UNDERCOVER 68 デニム 2XL", "2XL"),
    ],
)
def test_rc34e_review1_extra_large_sizes_are_read_whole(brand_id, title, expected):
    check_size(title, brand_id, expected)


@pytest.mark.parametrize(
    "brand_id, title, allowed",
    [
        (RICK, "RICK OWENS ジオバスケット 43 1/2 箱付き", ("43 1/2",)),
        (RICK, "Rick Owens SPHINX期 2015FW カーフレザー 41 1/2", ("41 1/2",)),
        (RICK, "Rick Owens size 42 1/2 ramones", ("42 1/2",)),
        (VISVIM, "visvim FBT シューズ 8 1/2", ("8 1/2", None)),
        (SUPREME, "Supreme New Era Box Logo Cap 7 3/8", ("7 3/8", None)),
        (SUPREME, "Supreme New Era サイズ7 1/4 キャップ", ("7 1/4",)),
        (SUPREME, "Supreme 1/2 Zip Pullover", NONE),
        (RICK, "Rick Owens/リックオウエンス ramones /41 /080", ("41",)),
        # variations
        (RICK, "リックオウエンス ramones 40 1/2", ("40 1/2",)),
        (VISVIM, "VISVIM ブーツ サイズ9 1/2", ("9 1/2",)),
        (CHROME, "クロムハーツ キャップ size 7 1/2", ("7 1/2",)),
        (UNDERCOVER, "UNDERCOVER ブーツ 9 1/2", ("9 1/2", None)),
        (KAPITAL, "KAPITAL 1/2ジップ スウェット", NONE),
        (VISVIM, "VISVIM 1/4 Zip Jacket", NONE),
    ],
)
def test_rc34e_review2_half_sizes_are_read_whole(brand_id, title, allowed):
    check_size(title, brand_id, *allowed)


@pytest.mark.parametrize(
    "brand_id, title",
    [
        (RICK, "リックオウエンス Tシャツ 肩幅45 身幅50 着丈75"),
        (SUPREME, "Supreme 着丈 70 身幅 52 肩幅 46 袖丈 60 Tシャツ"),
        (RICK, "RICK OWENS パンツ 総丈100 ウエスト40 股下70"),
        (RICK, "RICK OWENS パンツ 股下28cm"),
        (RICK, "Rick Owens パンツ 裾幅30"),
        (KAPITAL, "KAPITAL パンツ 渡り35"),
        (CHROME, "クロムハーツ ネックレス 長さ50"),
        (VISVIM, "VISVIM コート 全長 55"),
        (RICK, "Rick Owens ブーツ ヒール5"),
        # variations
        (VISVIM, "VISVIM シャツ 肩幅：44 身幅：55"),
        (KAPITAL, "KAPITAL デニム 股上30 裾幅 22"),
        (NUMBER_NINE, "ナンバーナイン コート 着丈約48 袖丈約56"),
        (UNDERCOVER, "UNDERCOVER パンツ 股下 30cm"),
        (VETEMENTS, "VETEMENTS パンツ 渡り幅 32cm"),
        (SUPREME, "Supreme バッグ 全長30cm"),
    ],
)
def test_rc34e_review3_a_measurement_is_no_size(brand_id, title):
    check_size(title, brand_id, *NONE)


@pytest.mark.parametrize(
    "brand_id, title",
    [
        (SUPREME, "Supreme Nike Air Force 1 スニーカー 白"),
        (SUPREME, "Supreme Air Max 1 スニーカー"),
        (RICK, "リックオウエンス 1オーナー ジャケット"),
        (CHROME, "クロムハーツ 3連リング"),
        (KAPITAL, "KAPITAL 5ポケット デニム パンツ"),
        (NUMBER_NINE, "ナンバーナイン 5分袖 カットソー 黒"),
        (RICK, "Rick Owens x Dr.Martens 3ホール シューズ"),
        (KAPITAL, "キャピタル 2トーン ジャケット"),
        (SUPREME, "Supreme 5 Panel キャンプキャップ"),
        (SUPREME, "Supreme Tシャツ 第3弾"),
        (SUPREME, "Supreme Tシャツ 3枚 2セット"),
        # variations
        (SUPREME, "Supreme x Nike Air Force 1 Low White"),
        (SUPREME, "Supreme Camp Cap 5 Panel"),
        (VISVIM, "ビズビム 2オーナー シャツ"),
        (CHROME, "クロムハーツ 5連 ブレスレット"),
        (UNDERCOVER, "アンダーカバー 2タック スラックス"),
        (VISVIM, "VISVIM 3ボタン ジャケット"),
        (KAPITAL, "KAPITAL 5分丈 パンツ"),
        (VETEMENTS, "VETEMENTS 第2弾 パーカー"),
        (RICK, "リックオウエンス 4ポケット カーゴパンツ"),
    ],
)
def test_rc34e_review4_a_number_of_a_model_or_feature_is_no_size(brand_id, title):
    check_size(title, brand_id, *NONE)


@pytest.mark.parametrize(
    "brand_id, title, expected",
    [(VISVIM, "VISVIM ジャケット 2メンズ", "2"), (KAPITAL, "KAPITAL ベスト 3日本製", "3"),
     (NUMBER_NINE, "NUMBER (N)INE ネルシャツ 2ナンバーナイン", "2")],
)
def test_rc34e_review4_a_size_before_mens_japan_made_or_the_brand_still_counts(brand_id, title, expected):
    check_size(title, brand_id, expected)


@pytest.mark.parametrize(
    "brand_id, title, allowed",
    [
        (SUPREME, "Supreme Tee M/L", ("M/L", None)),
        (SUPREME, "Supreme 700-Fill Down Parka 19FW S/M", ("S/M", None)),
        (SUPREME, "Supreme Tee M〜L", NONE),
        (RICK, "リックオウエンス レザーライダース サイズ表記48 実寸M相当", ("48",)),
        (SUPREME, "Supreme Tee サイズ表記L 実寸M", ("L",)),
        (SUPREME, "Supreme ジャケット Lサイズ相当 表記M", ("M",)),
        # variations
        (KAPITAL, "KAPITAL シャツ L/XL", ("L/XL", None)),
        (VISVIM, "VISVIM ジャケット S～M", NONE),
        (UNDERCOVER, "UNDERCOVER ニット M~L", NONE),
        (RICK, "Rick Owens コート 表記46 実寸L相当", ("46",)),
        (VISVIM, "VISVIM シャツ 表記サイズ2 実寸Lサイズ", ("2",)),
        (UNDERCOVER, "アンダーカバー ニット 表記L Mサイズ相当", ("L",)),
    ],
)
def test_rc34e_review5_a_range_or_a_fit_is_not_taken_for_the_size(brand_id, title, allowed):
    check_size(title, brand_id, *allowed)


@pytest.mark.parametrize(
    "brand_id, title, expected",
    [
        (RICK, "Rick Owens レザージャケット 48 FW21", "48"),
        (RICK, "RICK OWENS パンツ 46 SS19", "46"),
        (UNDERCOVER, "UNDERCOVER ジャケット 44 AW18", "44"),
        (VISVIM, "VISVIM シャツ 30 F/W22", "30"),
        (SUPREME, "Supreme パンツ 32 SS24", "32"),
    ],
)
def test_rc34e_review6_a_size_before_a_season_is_read(brand_id, title, expected):
    check_size(title, brand_id, expected)


@pytest.mark.parametrize(
    "brand_id, title",
    [
        (CHROME, "クロムハーツ L字ファスナー 財布"),
        (SUPREME, "Supreme Sロゴ パーカー 黒"),
        (SUPREME, "Supreme S Logo ニット帽"),
        # variations
        (VISVIM, "VISVIM L字ジップ ウォレット"),
        (KAPITAL, "KAPITAL S字フック キーホルダー"),
        (SUPREME, "Supreme M Logo Cap"),
        (UNDERCOVER, "UNDERCOVER Lロゴ キャップ"),
    ],
)
def test_rc34e_review7_a_letter_of_a_shape_or_logo_is_no_size(brand_id, title):
    check_size(title, brand_id, *NONE)


@pytest.mark.parametrize(
    "brand_id, title",
    [
        (KAPITAL, "KAPITAL 11号帆布 トート バッグ"),
        (KAPITAL, "キャピタル 8号帆布 ショルダーバッグ"),
        (VISVIM, "VISVIM 6号帆布 トートバッグ"),
        (SUPREME, "Supreme 9号キャンバス バッグ"),
    ],
)
def test_rc34e_review8_a_canvas_weight_is_no_size(brand_id, title):
    check_size(title, brand_id, *NONE)


# ---------------------------------------------------------------- mistakes that no test caught


@pytest.mark.parametrize(
    "brand_id, title, expected",
    [(SUPREME, "SUPREME M ジャケット 黒 L", "L"), (VISVIM, "VISVIM 2 ジャケット 黒 3", "3")],
)
def test_rc34e_mistake2_of_sizes_that_stand_alone_the_last_one_counts(brand_id, title, expected):
    check_size(title, brand_id, expected)


@pytest.mark.parametrize(
    "brand_id, title",
    [(KAPITAL, "KAPITAL バッグ 幅28cm"), (VISVIM, "VISVIM トート 高さ30cm マチ 25cm"), (SUPREME, "Supreme バッグ 縦27cm 横31cm")],
)
def test_rc34e_mistake4_centimeters_of_a_measurement_are_no_size(brand_id, title):
    check_size(title, brand_id, *NONE)


@pytest.mark.parametrize(
    "brand_id, title, expected",
    [(SUPREME, "SUPREME ジャケット M 4", "M"), (VISVIM, "VISVIM ジャケット 黒 L 2", "L")],
)
def test_rc34e_mistake5_a_letter_alone_is_surer_than_a_number_alone(brand_id, title, expected):
    check_size(title, brand_id, expected)


@pytest.mark.parametrize(
    "brand_id, title, expected",
    [(SUPREME, "SUPREME パーカー サイズL19AW", "L"), (VISVIM, "VISVIM ジャケット サイズM2021SS", "M")],
)
def test_rc34e_mistake6_a_season_glued_to_the_size_is_taken_out_first(brand_id, title, expected):
    check_size(title, brand_id, expected)


@pytest.mark.parametrize(
    "brand_id, title, allowed",
    [
        (VISVIM, "VISVIM ジャケット 1サイズ大きめ M", ("M",)),
        (SUPREME, "Supreme パーカー 2サイズ小さめ L", ("L",)),
        (VISVIM, "VISVIM ジャケット 1サイズ大きめ", NONE),
    ],
)
def test_rc34e_mistake7_how_much_bigger_it_fits_is_not_the_size(brand_id, title, allowed):
    check_size(title, brand_id, *allowed)


# ---------------------------------------------------------------- the real titles keep their sizes

# the size of each title of fixtures/rc34e_titles.tsv, in the file's order, ten to a line
FIXTURE_SIZES = [
    "L", "38", None, "M", "L", None, None, "21", None, "42",
    None, "43", "48", "42", "US 36", "M", "50", "1", "41", "42",
    None, "UK 7", None, None, None, None, "M", None, "L", "L",
    "3", "2", None, "2", None, "4", "5", "1", None, "2",
    "3", "3", "1", "4", "2", None, None, "3", None, "2",
    None, "S", None, None, "L", "M", "M", "28.5 cm", "S", "M",
    None, "S", "XL", "30", "27.5 cm", "L", "M", None, "M", None,
    "US 9.5", None, None, None, None, "L", None, "M", "2", None,
    "4", "4", "M", None, "4", None, "2", "L", "2", None,
    "3", "2", "2", "L",
]


def test_rc34e_c12_the_real_titles_keep_their_sizes():
    titles = fixture_titles()
    assert len(titles) == len(FIXTURE_SIZES) == 94
    changed = [
        (title, size(title, brand_id), expected)
        for (brand_id, title), expected in zip(titles, FIXTURE_SIZES)
        if size(title, brand_id) != expected
    ]
    assert changed == []


# ---- the second review: a label between the size and another number, and what else it found ----


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Supreme パーカー Lサイズ 1円スタート", "L"),
        ("Supreme パーカー Lサイズ 1万円スタート", "L"),
        ("Supreme パーカー Mサイズ 10,000円", "M"),
        ("Supreme パーカー M size 1円スタート", "M"),
        ("Supreme Tシャツ Lサイズ 3枚セット", "L"),
        ("Supreme Tシャツ M size 3枚セット", "M"),
        ("Supreme Tシャツ Mサイズ 2点セット", "M"),
        ("Supreme ジャケット XLサイズ 5ポケット", "XL"),
        ("Supreme Tシャツ Mサイズ 48時間以内発送", "M"),
        ("Supreme Tシャツ Lサイズ 30周年", "L"),
        ("Supreme デニム 32サイズ 5ポケット", "32"),
        ("Supreme パーカー Lサイズ Sランク", "L"),
        ("Supreme パーカー サイズ 1円スタート", None),
        ("Supreme パーカー サイズ 10,000円", None),
        ("Supreme パーカー サイズ2日本製", "2"),
        ("Supreme ブーツ サイズ10日本製", "10"),
        ("Supreme スニーカー サイズ27cm", "27 cm"),
    ],
)
def test_rc34e_second_review_a_number_after_the_label_is_not_always_the_size(title, expected):
    assert size(title, SUPREME) == expected


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Rick Owens ランクS レザージャケット", None),
        ("RICK OWENS Sランク 美品 ウールコート 48", "48"),
        ("Rick Owens 状態S ブーツ 42", "42"),
        ("Rick Owens S級 レザー コート", None),
        ("Rick Owens 良い状態 Sサイズ コート", "S"),
        ("Rick Owens Tシャツ M様専用", None),
        ("Rick Owens トートバッグ 小サイズ 47x37cm ロゴ", None),
        ("Rick Owens ブーツ 25-26cm", None),
        # of two numbers that stand as sizes, the last one counts
        ("Rick Owens パンツ 2 ブラック 48", "48"),
        ("Rick Owens パンツ 黒 5 ポケット", None),
        ("Rick Owens ブーツ 41½", "41 1/2"),
        ("Rick Owens コート US 38 サイズ48", "48"),
    ],
)
def test_rc34e_second_review_ranks_buyers_and_dimensions_are_no_size(title, expected):
    assert size(title, RICK) == expected
