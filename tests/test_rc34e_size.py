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
