"""RC-34e1 criteria 1 to 10: the short title, and the word lists."""
import re

import pytest

from rc34e_helpers import *  # noqa: F401,F403


def check_form(result, brand_id):
    """Criterion 2: starts with the configured brand name, and has no Japanese letter."""
    name = brand_of(brand_id).name
    assert result == name or result.startswith(name + " "), result
    assert not JAPANESE.search(result), result
    assert result == " ".join(result.split()), f"extra spaces in {result!r}"


# ---------------------------------------------------------------- criterion 1


@pytest.mark.parametrize("brand_id, title, expected, _size", EXAMPLES, ids=range(1, len(EXAMPLES) + 1))
def test_rc34e_c1_each_row_of_the_example_table_gives_its_short_title(brand_id, title, expected, _size):
    assert short(title, brand_id) == expected


# ---------------------------------------------------------------- criteria 2 and 3 on real titles


def test_rc34e_c2_every_real_title_starts_with_its_brand_and_has_no_japanese():
    titles = fixture_titles()
    assert len(titles) == 94
    for brand_id, title in titles:
        check_form(short(title, brand_id), brand_id)


def test_rc34e_c3_every_real_title_names_its_brand_once():
    for brand_id, title in fixture_titles():
        result = short(title, brand_id)
        name = brand_of(brand_id).name
        assert result.lower().count(name.lower()) == 1, result
        rest = result.lower().replace(name.lower(), "", 1)
        for spelling in spellings(brand_id):
            assert not re.search(rf"(?<![a-z]){re.escape(spelling.lower())}(?![a-z])", rest), (spelling, result)


@pytest.mark.parametrize(
    "brand_id, title, expected",
    [
        (SUPREME, "SUPREMEシュプリームxDickies ジャケット", "Supreme x Dickies Jacket"),
        (SUPREME, "Supreme supreme シュプリーム シュープリーム ジャケット", "Supreme Jacket"),
        (RICK, "Rick Owens/リックオウエンス RICK OWENS DRKSHDW ジャケット", "Rick Owens Jacket"),
        (RICK, "リックオウエンスRick Owensジャケット", "Rick Owens Jacket"),
        (KAPITAL, "KAPITAL KOUNTRY キャピタル ジャケット", "Kapital Jacket"),
        (NUMBER_NINE, "NUMBER (N)INE ナンバーナイン NUMBER NINE ジャケット", "Number Nine Jacket"),
        (UNDERCOVER, "アンダーカバー UNDERCOVERISM undercover ジャケット", "Undercover Jacket"),
        (VISVIM, "VISVIM ビズビム ヴィズヴィム ジャケット", "Visvim Jacket"),
        (VETEMENTS, "VETEMENTS/ヴェトモン ヴェットモン ジャケット", "Vetements Jacket"),
        (CHROME, "CHROME HEARTS/クロムハーツ ジャケット", "Chrome Hearts Jacket"),
    ],
)
def test_rc34e_c3_the_brand_appears_once_whatever_spellings_the_seller_used(brand_id, title, expected):
    assert short(title, brand_id) == expected


def test_rc34e_c3_a_brand_new_to_the_config_works_at_once():
    from watch import short_title

    brand = brand_of(SUPREME).model_copy(update={"name": "Blorptex", "name_searches": ("ブロープ", '"blorp tex"')})
    assert short_title.short_title("blorp tex ブロープ BLORPTEX ジャケット", brand, ()) == "Blorptex Jacket"


# ---------------------------------------------------------------- criterion 4


@pytest.mark.parametrize(
    "noise",
    [
        "新品未使用", "超激レア", "名作", "希少", "美品", "中古", "国内正規", "archive vintage rare", "used authentic",
        "black", "white", "navy", "ブラック", "グレー", "RU19F4742-TED2", "DU17S5280-F/M", "UC2E4206-2", "307385-161",
        "0117205013029", "43066001", "【1円スタート】",
    ],
)
def test_rc34e_c4_filler_colors_and_product_codes_do_not_appear(noise):
    assert short(f"{noise} Rick Owens {noise} UMBO ジャケット {noise}", RICK) == "Rick Owens Umbo Jacket"


# ---------------------------------------------------------------- criterion 5


@pytest.mark.parametrize(
    "written, shown",
    [("04ss", "04SS"), ("2019AW", "19AW"), ("F/W25", "25FW"), ("26F/W", "26FW"), ("1997年秋冬", "97AW")],
)
@pytest.mark.parametrize("place", ["before", "after"])
def test_rc34e_c5_a_season_is_written_one_way_and_stands_last(written, shown, place):
    words = [written, "UNDERCOVER", "ジャケット"] if place == "before" else ["UNDERCOVER", written, "ジャケット"]
    assert short(" ".join(words), UNDERCOVER) == f"Undercover Jacket {shown}"


@pytest.mark.parametrize("sleeves", ["S/S", "L/S"])
def test_rc34e_c5_sleeves_give_no_season(sleeves):
    assert short(f"VISVIM {sleeves} ジャケット", VISVIM) == "Visvim Jacket"


def test_rc34e_c5_a_fallback_title_has_no_season_and_no_partner():
    assert short("SUPREME x Nike x THE NORTH FACE 19SS ジャケット", SUPREME) == "Supreme Jacket"


# ---------------------------------------------------------------- criterion 6


@pytest.mark.parametrize(
    "title",
    [
        "SUPREME × NIKE ジャケット", "SUPREME x Nike ジャケット", "SUPREME NIKE ジャケット", "Nike x SUPREME ジャケット",
        "NIKEⅹSUPREME ジャケット", "シュプリーム ナイキ Supreme Nike ジャケット",
    ],
)
def test_rc34e_c6_a_known_partner_appears_once_after_an_x(title):
    assert short(title, SUPREME) == "Supreme x Nike Jacket"


def test_rc34e_c6_a_watched_brand_can_be_the_partner():
    title = "SUPREME シュプリーム NUMBER (N)INE ナンバーナイン ジャケット"
    assert short(title, NUMBER_NINE) == "Number Nine x Supreme Jacket"
    assert short(title, SUPREME) == "Supreme x Number Nine Jacket"


def test_rc34e_c6_a_known_partner_needs_no_watched_brands():
    assert short("SUPREME NIKE ジャケット", SUPREME, partners=()) == "Supreme x Nike Jacket"


def test_rc34e_c6_with_a_partner_and_nothing_else_the_two_brands_are_the_title():
    assert short("Rick Owens × Dr. Martensドクターマーチンリュックオーエン", RICK) == "Rick Owens x Dr. Martens"


@pytest.mark.parametrize("title", ["SUPREME × Blorptex ジャケット", "SUPREME x Blorptex ジャケット"])
def test_rc34e_c6_an_unknown_partner_never_gets_an_x(title):
    assert short(title, SUPREME) == "Supreme Blorptex Jacket"


# ---------------------------------------------------------------- criteria 7 and 8


@pytest.mark.parametrize(
    "brand_id, title, expected",
    [
        # two kinds of type leave the type unclear, so the brand stands alone
        (SUPREME, "SUPREME ARC LOGO ジャケット スニーカー", "Supreme"),
        (SUPREME, "SUPREME ARC LOGO バッグ ジャケット", "Supreme"),
        (SUPREME, "SUPREME ARC LOGO パンツ ネックレス", "Supreme"),
        (RICK, "helmut lang ARCHIVE COATED rick owens ジャケット", "Rick Owens Jacket"),
        (RICK, "Raf Simons Rick Owens UMBO ジャケット", "Rick Owens Jacket"),
        (SUPREME, "SUPREME x Nike x THE NORTH FACE ARC LOGO ジャケット", "Supreme Jacket"),
        (VISVIM, "VISVIM Alpha Bravo Charlie Delta Echo Foxtrot Golf Hotel ジャケット 19SS", "Visvim Jacket"),
        # a brand's model name says the type, and the seller gave no type word of our list
        (RICK, "helmut lang Rick Owens ramones", "Rick Owens Shoes"),
    ],
)
def test_rc34e_c7_a_doubtful_title_gives_the_brand_and_the_type(brand_id, title, expected):
    assert short(title, brand_id) == expected


def test_rc34e_c7_three_kinds_of_garment_give_the_brand_and_one_type_word():
    result = short("SUPREME ARC LOGO シャツ コート ベスト 19SS", SUPREME)
    assert result in {"Supreme Shirt", "Supreme Coat", "Supreme Vest", "Supreme Top"}


def test_rc34e_c7_six_product_words_are_still_shown():
    title = "VISVIM Alpha Bravo Charlie Delta Echo Foxtrot ジャケット"
    assert short(title, VISVIM) == "Visvim Alpha Bravo Charlie Delta Echo Foxtrot Jacket"


@pytest.mark.parametrize(
    "title",
    ["新品 SUPREME 超レア", "SUPREME シュプリーム", "SUPREME ジャケット パンツ", "SUPREME x Nike ジャケット パンツ 19SS"],
)
def test_rc34e_c8_with_an_unclear_type_and_nothing_to_show_the_title_is_the_brand_alone(title):
    assert short(title, SUPREME) == "Supreme"


# ---------------------------------------------------------------- criterion 9


def test_rc34e_c9_a_long_run_of_type_words_is_ignored():
    title = "KAPITAL ステンカラーコート ◆ シャツニットパンツパーカースウェットブルゾン"
    assert short(title, KAPITAL) == "Kapital Coat"


# ---------------------------------------------------------------- criterion 10


@pytest.mark.parametrize(
    "title",
    [
        "", "   ", "1円スタート！ 新品未使用 超レア 美品", "★☆◆■【】！？…／×・", "x" * 1000, "a " * 500,
        "ジャケット" * 200, "あ" * 1000, "Supreme" * 143, "Alpha Bravo " * 84, "( [ * + ? \\ $ ^ | { } ) .",
    ],
    ids=["empty", "spaces", "filler", "symbols", "one-word", "letters", "types", "kana", "brands", "repeats", "regex"],
)
def test_rc34e_c10_odd_titles_give_a_title_without_an_error(title):
    check_form(short(title, SUPREME), SUPREME)


# ---------------------------------------------------------------- how the words are chosen


def test_rc34e_c1_english_words_keep_the_sellers_order():
    title = "Rick Owens GEOBASKET JUMBOLACE 42 ジオバスケット レザー"
    assert short(title, RICK) == "Rick Owens Geobasket Jumbolace"


def test_rc34e_c2_without_english_words_known_japanese_words_are_translated_and_others_left_out():
    assert short("KAPITAL ほげほげ ウール ベスト", KAPITAL) == "Kapital Wool Vest"


def test_rc34e_c1_at_most_three_japanese_words_are_translated():
    words = short("KAPITAL ウール コーデュロイ キャンバス ナイロン ジャケット", KAPITAL).split()
    assert words[0] == "Kapital" and words[-1] == "Jacket"
    assert len(words) == 5 and set(words[1:-1]) <= {"Wool", "Corduroy", "Canvas", "Nylon"}, words


def test_rc34e_c1_an_unknown_english_word_is_kept_and_a_repeated_word_is_shown_once():
    assert short("KAPITAL Blorptex blorptex ジャケット jacket", KAPITAL) == "Kapital Blorptex Jacket"


# ---------------------------------------------------------------- the word lists (test plan)

WORD_LISTS = ("FILLER", "COLORS", "OTHER_BRANDS", "TYPES", "TRANSLATIONS", "TIDY", "PARTNERS", "BRAND_SPELLINGS")
# which column of an entry is shown on the page
SHOWN_COLUMN = {"TYPES": 1, "TRANSLATIONS": 1, "TIDY": 1, "PARTNERS": 0}


def word_list(name):
    from watch import title_words

    words = getattr(title_words, name)
    assert isinstance(words, tuple) and words, name
    return words


@pytest.mark.parametrize("name", WORD_LISTS)
def test_rc34e_c2_no_word_is_twice_in_a_list(name):
    words = word_list(name)
    if name in ("PARTNERS", "BRAND_SPELLINGS"):
        keys = [shown for shown, _ in words]
        spelled = [spelling.lower() for _, entry in words for spelling in entry]
        assert len(spelled) == len(set(spelled)), name
    else:
        keys = [entry if isinstance(entry, str) else entry[0] for entry in words]
    keys = [key.lower() for key in keys]
    assert sorted({key for key in keys if keys.count(key) > 1}) == []


@pytest.mark.parametrize("name", SHOWN_COLUMN)
def test_rc34e_c2_no_shown_text_contains_japanese(name):
    column = SHOWN_COLUMN[name]
    assert [entry[column] for entry in word_list(name) if JAPANESE.search(entry[column])] == []


# ---------------------------------------------------------------- review findings: a wrong product is worse than a fallback


def title_words_of(title, brand_id):
    """The words of the short title after the brand's name, which check_form requires at the start."""
    result = short(title, brand_id)
    check_form(result, brand_id)
    return result[len(brand_of(brand_id).name):].split()


@pytest.mark.parametrize(
    "brand_id, title, season",
    [
        (RICK, "Rick Owens レザージャケット 48 FW21", "21FW"),
        (RICK, "RICK OWENS パンツ 46 SS19", "19SS"),
        (UNDERCOVER, "UNDERCOVER ジャケット 44 AW18", "18AW"),
        (VISVIM, "VISVIM シャツ 30 F/W22", "22FW"),
        (SUPREME, "Supreme パンツ 32 SS24", "24SS"),
    ],
)
def test_rc34e_review6_a_size_before_a_season_does_not_become_the_year(brand_id, title, season):
    words = title_words_of(title, brand_id)
    assert words[-1] == season, words


@pytest.mark.parametrize(
    "brand_id, title",
    [
        (NUMBER_NINE, "NUMBER(N)INE ナンバーナイン スカル Tシャツ 3"),
        (NUMBER_NINE, "NUMBERNINE ナンバーナイン Tシャツ"),
        (NUMBER_NINE, "Number  (N) ine Tシャツ"),
        (CHROME, "ChromeHearts クロムハーツ パーカー XL"),
        (CHROME, "CHROMEHEARTS chrome  hearts パーカー"),
        (RICK, "RickOwens リックオーエンス レザージャケット 48"),
        (RICK, "rickowens Rick　Owens ジャケット"),
    ],
)
def test_rc34e_review9_the_brand_appears_once_however_it_is_spaced(brand_id, title):
    rest = " ".join(title_words_of(title, brand_id)).lower()
    squeezed = re.sub(r"[^a-z]", "", rest)
    for spelling in spellings(brand_id):
        letters = re.sub(r"[^a-z]", "", spelling.lower())
        assert not letters or letters not in squeezed, rest
    assert not set(re.findall(r"[a-z]+", rest)) & {"rick", "owens", "chrome", "hearts", "number", "nine", "ine"}, rest


@pytest.mark.parametrize(
    "brand_id, title, expected",
    [
        (CHROME, "ChromeHearts クロムハーツ パーカー XL", "Chrome Hearts Hoodie"),
        (RICK, "RickOwens リックオーエンス レザージャケット 48", "Rick Owens Leather Jacket"),
        (CHROME, "CHROMEHEARTS ジャケット", "Chrome Hearts Jacket"),
        (RICK, "rickowens ジャケット", "Rick Owens Jacket"),
        (NUMBER_NINE, "NUMBERNINE ジャケット", "Number Nine Jacket"),
    ],
)
def test_rc34e_review9_a_brand_written_without_its_space_is_still_taken_out(brand_id, title, expected):
    assert short(title, brand_id) == expected


@pytest.mark.parametrize(
    "brand_id, title, must_have",
    [
        (KAPITAL, "KAPITAL KOUNTRY BORO スプリング カバーオール サイズ 3(L)", "Boro"),
        (KAPITAL, "KAPITAL スプリングコート", "Coat"),
        (KAPITAL, "KAPITAL ボーリングシャツ", "Shirt"),
        (KAPITAL, "KAPITAL シアリング ブルゾン", "Jacket"),
        (KAPITAL, "KAPITAL リングコート", "Coat"),
        # variations
        (UNDERCOVER, "UNDERCOVER スプリングジャケット", "Jacket"),
        (VISVIM, "VISVIM ボーリング シャツ", "Shirt"),
        (RICK, "Rick Owens シアリングコート", "Coat"),
        (NUMBER_NINE, "ナンバーナイン レイヤリング ニット", "Knit"),
    ],
)
def test_rc34e_review10_ring_inside_another_word_is_not_a_ring(brand_id, title, must_have):
    words = title_words_of(title, brand_id)
    assert "Ring" not in words and must_have in words, words


def test_rc34e_review10_an_earring_is_not_a_ring():
    assert "Ring" not in title_words_of("クロムハーツ CH プラス イヤリング", CHROME)


@pytest.mark.parametrize(
    "brand_id, title",
    [
        (CHROME, "CHROME HEARTS/クロムハーツ SBT BAND/SBT バンドリング/21号"),
        (CHROME, "クロムハーツ クロスバンドリング"),
        (VISVIM, "VISVIM シルバーリング 17号"),
        (UNDERCOVER, "アンダーカバー スカル リング"),
    ],
)
def test_rc34e_review10_a_ring_stays_a_ring(brand_id, title):
    assert "Ring" in title_words_of(title, brand_id)


@pytest.mark.parametrize(
    "brand_id, title, expected",
    [
        (SUPREME, "Supreme BRAND NEW Box Logo Hoodie 100% Authentic Made in Canada", "Supreme Box Logo Hoodie"),
        (VISVIM, "VISVIM men's limited edition ジャケット free shipping", "Visvim Jacket"),
        (RICK, "Rick Owens Mens GEOBASKET Made in Italy size Small", "Rick Owens Geobasket"),
        (CHROME, "Chrome Hearts Limited ジャケット Made in USA Free Shipping", "Chrome Hearts Jacket"),
        (KAPITAL, "KAPITAL mens 32 inch ジャケット made in China", "Kapital Jacket"),
        (UNDERCOVER, "UNDERCOVER ジャケット size small", "Undercover Jacket"),
        (SUPREME, "Supreme Small Box Logo Hoodie", "Supreme Small Box Logo Hoodie"),
        (SUPREME, "Supreme Small Box Tee size small", "Supreme Small Box T-Shirt"),
    ],
)
def test_rc34e_review11_sellers_filler_is_dropped(brand_id, title, expected):
    assert short(title, brand_id) == expected


@pytest.mark.parametrize(
    "brand_id, title, kept, dropped",
    [
        (UNDERCOVER, "UNDERCOVER LEATHER RIDERS JACKET SCAB期 M", "Leather Riders Jacket", ""),
        (VISVIM, "VISVIM LEATHER JACKET SCAB期", "Leather Jacket", ""),
        (NUMBER_NINE, "NUMBER (N)INE CASHMERE CARDIGAN BUT期", "Cashmere Cardigan", ""),
        (UNDERCOVER, "UNDERCOVER WOOL COAT languid期", "Wool Coat", ""),
        (UNDERCOVER, "UNDERCOVER TOUCH ME I'M SICK期 ジャケット", "Jacket", "Touch"),
        (NUMBER_NINE, "ナンバーナイン TOUCH ME I'M SICK期 カーディガン", "Cardigan", "Touch"),
        (UNDERCOVER, "UNDERCOVER DON'T STOP期 ジャケット", "Jacket", "Don Stop"),
        (NUMBER_NINE, "NUMBER (N)INE LET'S DANCE期 シャツ", "Shirt", "Let Dance"),
    ],
)
def test_rc34e_review12_a_collections_name_goes_and_the_product_words_stay(brand_id, title, kept, dropped):
    words = title_words_of(title, brand_id)
    assert set(kept.split()) <= set(words), words
    assert not {word.lower() for word in dropped.split()} & {word.lower().rstrip("'") for word in words}, words


@pytest.mark.parametrize(
    "brand_id, title, whole",
    [
        (SUPREME, "Supreme Stüssy コラボ Tシャツ", "Stussy"),
        (KAPITAL, "KAPITAL Pañuelo ジャケット", "Panuelo"),
        (RICK, "Rick Owens Björk ジャケット", "Bjork"),
        (VISVIM, "VISVIM Chèvre ジャケット", "Chevre"),
    ],
)
def test_rc34e_review13_accents_are_stripped_and_the_word_stays_whole(brand_id, title, whole):
    words = title_words_of(title, brand_id)
    assert whole in words and len(words) == 2, words


@pytest.mark.parametrize(
    "brand_id, title, garment",
    [
        (KAPITAL, "KAPITAL ベルト付き コート", "Coat"),
        (VISVIM, "VISVIM ポーチ付き ジャケット", "Jacket"),
        (RICK, "Rick Owens ベルト付きパンツ", "Pants"),
        (UNDERCOVER, "UNDERCOVER バッグ付き コート", "Coat"),
    ],
)
def test_rc34e_review14_what_comes_with_a_garment_is_not_a_second_kind(brand_id, title, garment):
    assert garment in title_words_of(title, brand_id)


@pytest.mark.parametrize(
    "brand_id, title",
    [
        (SUPREME, "Supreme New Era Box Logo Cap 7 3/8"),
        (SUPREME, "Supreme x NEW ERA ビーニー"),
        (KAPITAL, "KAPITAL NEW ERA キャップ"),
        (UNDERCOVER, "UNDERCOVER new era Cap"),
    ],
)
def test_rc34e_review15_new_era_keeps_its_name(brand_id, title):
    assert "New Era" in " ".join(title_words_of(title, brand_id))


# ---------------------------------------------------------------- mistakes that no test caught


def test_rc34e_mistake1_eight_product_words_are_too_many():
    assert short("VISVIM Alpha Bravo Charlie Delta Echo Foxtrot Golf Hotel", VISVIM) == "Visvim"


def test_rc34e_mistake3_a_run_of_four_type_words_is_already_stuffing():
    assert short("KAPITAL ステンカラーコート ◆ シャツニットパンツパーカー", KAPITAL) == "Kapital Coat"


@pytest.mark.parametrize("limit", ["期間限定", "期限あり"])
def test_rc34e_mistake8_a_time_limit_is_not_a_collections_name(limit):
    assert short(f"SUPREME BOX LOGO {limit} ジャケット", SUPREME) == "Supreme Box Logo Jacket"


@pytest.mark.parametrize(
    "written, shown",
    [("1997年春夏", "97SS"), ("2004年春夏", "04SS"), ("2019年秋冬", "19AW")],
)
def test_rc34e_mistake9_spring_is_not_autumn(written, shown):
    assert short(f"UNDERCOVER {written} ジャケット", UNDERCOVER) == f"Undercover Jacket {shown}"


@pytest.mark.parametrize(
    ("brand_id", "title", "unwanted"),
    [
        (KAPITAL, "キャピタル ベルトループ デニム カツラギ", "Belt"),
        (RICK, "国内正規 Rick Owens 羊革レザージャケット sizeS ライダース", "Sizes"),
    ],
)
def test_rc34e_second_review_no_belt_from_a_belt_loop_and_no_size_word(brand_id, title, unwanted):
    assert unwanted not in short(title, brand_id)
