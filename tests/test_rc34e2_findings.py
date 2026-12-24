"""RC-34e2: the review's findings, and one test for each mistake that no earlier test caught.

Every description, title, and seller is made up.  "None" means page_size gives no size: a wrong size is
worse than no size.
"""
import re
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from rc34b_helpers import NOW, make_db, store
from rc34d2_helpers import sellers_stored
from rc34e2_helpers import *  # noqa: F401,F403

ROOT = Path(__file__).resolve().parent.parent
ONE = seller_id(1)
BAG_LINE = "マチ20cm,高さ32cm,幅58cm"
SHOE_TITLE = "VISVIM スニーカー"


def read(description=None, field=None, category=None, *, bag=False, **options):
    from watch import short_title

    return short_title.page_size(description, field, category, bag, **options)


# ---------------------------------------------------------------- M1: a numbered measurement is not size 1


NUMBERED = [
    ["サイズ：①着丈68 ②身幅52"],
    ["【サイズ】①肩幅 45cm ②身幅 52cm"],
    ["【サイズ】(1)着丈68cm (2)身幅52cm"],
    ["サイズ 1.着丈68cm 2.身幅52cm"],
    ["■サイズ：１．肩幅46 ２．身幅55"],
    ["【サイズ】1)着丈68cm 2)身幅52cm"],
    ["サイズ詳細 ①ウエスト40cm ②股下70cm"],
    ["サイズ：1、着丈68cm 2、身幅52cm"],
    ["【サイズ】", "①着丈68cm", "②身幅52cm"],
    ["【サイズ】", "1.着丈68cm", "2.身幅52cm"],
]


@pytest.mark.parametrize("lines", NUMBERED, ids=range(len(NUMBERED)))
def test_rc34e_m1_the_number_of_a_measurement_is_no_size(lines):
    assert read(lines) is None


@pytest.mark.parametrize(
    "lines, expected",
    [
        (["■サイズ", "表記サイズ：M", "①着丈68cm", "②身幅52cm"], "M"),
        (["【サイズ】", "表記サイズ：L", "(1)着丈68cm", "(2)身幅52cm"], "L"),
        (["■サイズ", "表記サイズ：2", "1.肩幅44cm", "2.身幅52cm"], "2"),
        (["サイズ2 肩幅44"], "2"),
        (["サイズ1 肩幅44"], "1"),
        (["サイズ3 着丈70cm 身幅55cm"], "3"),
        (["サイズ：2（着丈68cm）"], "2"),
    ],
)
def test_rc34e_m1_a_real_size_beside_measurements_still_counts(lines, expected):
    assert read(lines) == expected


# ---------------------------------------------------------------- M2: several sizes give none


SEVERAL = [
    ["サイズ：S 着丈68 身幅50 / M 着丈70 身幅53"],
    ["サイズ：M(着丈70)、L(着丈72)"],
    ["ジャケットのサイズはM、パンツはLです"],
    ["サイズ：M（ジャケット）L（パンツ）"],
    ["サイズ：1", "2", "3"],
    ["サイズ：S", "M", "L"],
    ["サイズ：2 着丈70 身幅52 / 3 着丈72 身幅55"],
    ["サイズ：S（身幅50）・M（身幅53）"],
    ["トップスのサイズは2、ボトムは3です"],
    ["サイズはジャケットがL、パンツがMです"],
    ["サイズ：S（トップス）/ M（ボトムス）"],
    ["サイズ：38", "40", "42"],
    ["サイズ：M", "L", "XL"],
    ["サイズ：S", "・M", "・L"],
]


@pytest.mark.parametrize("lines", SEVERAL, ids=range(len(SEVERAL)))
def test_rc34e_m2_several_sizes_give_none(lines):
    assert read(lines) is None


# ---------------------------------------------------------------- M3: centimeters


NOT_SHOES = [
    ["サイズ：25cm"],
    ["サイズ 28cm 股上"],
    ["背中のクロスパッチのサイズは25cmです"],
    ["【サイズ】24cm"],
    ["SIZE: 30cm"],
    ["サイズは27.5cmです"],
    ["サイズ：約22cm"],
]


@pytest.mark.parametrize("lines", NOT_SHOES, ids=range(len(NOT_SHOES)))
def test_rc34e_m3_centimeters_are_no_size_when_it_cannot_be_a_shoe(lines):
    assert read(lines, may_be_shoes=False) is None


@pytest.mark.parametrize("value", ["25cm", "28.5cm", "30cm"])
def test_rc34e_m3_nor_from_yahoos_field_or_the_category(value):
    assert read(field=value, may_be_shoes=False) is None
    assert read(category=value, may_be_shoes=False) is None


def test_rc34e_m3_other_sizes_are_read_as_before_when_it_cannot_be_a_shoe():
    assert read(["サイズ：M"], may_be_shoes=False) == "M"
    assert read(["サイズは42です。"], may_be_shoes=False) == "42"
    assert read(field="XL", may_be_shoes=False) == "XL"


MEASURED = [
    ["実寸サイズ：30cm（アウトソール）"],
    ["サイズ：30cm（アウトソール実寸）"],
    ["サイズ:22cm(裾幅)"],
    ["実寸サイズ：44"],
    ["実寸サイズ：29cm"],
    ["サイズ：31cm（アウトソール全長）"],
    ["サイズ：29.5cm (ソール実測)"],
    ["サイズ：25cm(着丈)"],
    ["サイズ：24cm（ウエスト平置き）"],
    ["実寸のサイズ：42"],
    ["実寸サイズ 2"],
]


@pytest.mark.parametrize("lines", MEASURED, ids=range(len(MEASURED)))
def test_rc34e_m3_a_measured_length_is_no_size_even_for_a_shoe(lines):
    assert read(lines, may_be_shoes=True) is None


@pytest.mark.parametrize("length", ["27.5", "24", "28"])
def test_rc34e_m3_a_shoes_length_still_counts(length):
    assert read([f"サイズ：{length}cm"], may_be_shoes=True) == f"{length} cm"
    assert read(field=f"{length}cm", may_be_shoes=True) == f"{length} cm"


# ---------------------------------------------------------------- M4: a mannequin, a photo, or an estimate


SOMEONE_ELSES = [
    ["使用マネキン：Mサイズ"],
    ["当店のトルソーはMサイズです"],
    ["参考画像はLサイズです"],
    ["サイズ表記なし", "参考サイズ：メンズL"],
    ["サイズ：表記なし（参考サイズ L）"],
    ["マネキンのサイズ：M"],
    ["トルソーにはサイズ2を着せています"],
    ["参考画像はサイズ3のものです"],
    ["写真のサンプルはサイズLです"],
    ["表記サイズ無し", "目安サイズ：L"],
    ["サイズの目安はLサイズです"],
] + [
    [f"{label}サイズ：{value}"]
    for label, value in zip(
        ["推奨", "目安", "推定", "対応", "適応", "対象", "希望", "体感", "日本", "実寸", "参考"],
        ["M", "L", "XL", "42", "M", "L", "2", "M", "L", "M", "S"],
    )
] + [["推奨 サイズ：M"], ["推定サイズはLです"]]


@pytest.mark.parametrize("lines", SOMEONE_ELSES, ids=range(len(SOMEONE_ELSES)))
def test_rc34e_m4_a_size_that_is_not_the_listings_is_no_size(lines):
    assert read(lines) is None


@pytest.mark.parametrize(
    "lines, expected",
    [
        (["サイズ：1（日本サイズ：S）"], "1"),
        (["サイズ：48（日本サイズ：L）"], "48"),
        (["サイズ：2", "参考サイズ：M"], "2"),
        (["サイズ：3", "推奨サイズ：L"], "3"),
        (["サイズ：44（体感サイズ：M）"], "44"),
        (["サイズ：L", "使用マネキン：Mサイズ"], "L"),
    ],
)
def test_rc34e_m4_and_it_is_not_counted_as_a_second_size(lines, expected):
    assert read(lines) == expected


# ---------------------------------------------------------------- the real page that was missed


@pytest.mark.parametrize(
    "line, expected",
    [
        ("希少なサイズ4でブルーです他のサイトでもこの色は希少です", "4"),
        ("他のサイトには出回らないサイズ3の一着です", "3"),
        ("こちらはサイズ2で他のサイトでも人気の色です", "2"),
        ("希少なサイズ42で他サイトではなかなか見つかりません", "42"),
    ],
)
def test_rc34e_other_websites_are_not_another_listing(line, expected):
    assert read([line]) == expected


@pytest.mark.parametrize(
    "line",
    [
        "他の商品はサイズ4です",
        "他に出品中のサイズ4もご覧ください",
        "他にもサイズ2があります",
        "他の出品物はサイズ3です",
        "ほかに出品しているのはサイズLです",
        "他のサイトでも出品中です他の商品はサイズ5です",
    ],
)
def test_rc34e_another_listings_size_stays_excluded(line):
    assert read([line]) is None


# ---------------------------------------------------------------- bags: something else is measured


OTHER_THINGS = [
    ["A4書類(縦29.7cm 横21cm)が入ります"],
    ["底に汚れ 縦2cm 横3cmあり"],
    ["保存袋 縦40cm 横35cm"],
    ["付属ポーチ：横15cm 高さ10cm"],
    ["ロゴ：横10cm 縦3cm"],
    ["タグ 縦5cm 横3cm"],
    ["13インチPC（横30cm 縦21cm）も収納可能です"],
    ["内側にシミ 横4cm 高さ1cm"],
    ["付属の巾着 縦20cm 横18cm"],
    ["長財布(横19cm 縦10cm)が入ります"],
    ["角にキズ 縦1cm 横5cm"],
    ["【保存袋】", "縦40cm 横35cm"],
]


@pytest.mark.parametrize("lines", OTHER_THINGS, ids=range(len(OTHER_THINGS)))
def test_rc34e_minor1_the_measurements_of_something_else_are_not_the_bags(lines):
    assert read(lines, bag=True, may_be_shoes=False) is None


@pytest.mark.parametrize(
    "lines, expected",
    [
        ([BAG_LINE, "A4書類(縦29.7cm 横21cm)が入ります"], "58 x 32 x 20 cm"),
        (["幅58cm 高さ32cm", "保存袋 縦40cm 横35cm"], "58 x 32 cm"),
        (["底に汚れ 縦2cm 横3cmあり", "", "幅40cm 高さ30cm マチ10cm"], "40 x 30 x 10 cm"),
    ],
)
def test_rc34e_minor1_the_bags_own_sides_on_another_line_still_count(lines, expected):
    assert read(lines, bag=True, may_be_shoes=False) == expected


# ---------------------------------------------------------------- rings


@pytest.mark.parametrize(
    "line, expected",
    [
        ("サイズ：約21号", "21"),
        ("【サイズ】約15号", "15"),
        ("サイズは約19号です", "19"),
        ("リングサイズ：約 9.5号", "9.5"),
    ],
)
def test_rc34e_minor3_about_so_many_go_is_a_rings_size(line, expected):
    assert read([line], may_be_shoes=False) == expected


# ---------------------------------------------------------------- M5: an empty result keeps a stored size


def read_at_of(database, auction_id="a1"):
    conn = sqlite3.connect(database)
    (stamp,) = conn.execute("SELECT read_at FROM website_sizes WHERE auction_id = ?", (auction_id,)).fetchone()
    conn.close()
    return datetime.fromisoformat(stamp)


def test_rc34e_m5_saving_nothing_keeps_the_size_and_a_new_size_replaces_it():
    import db

    database = make_db()
    store(database, wanted("a1"), wanted("b1"))
    db.save_website_size("a1", "M", NOW)
    for hours in (1, 2):
        db.save_website_size("a1", None, NOW + timedelta(hours=hours))
        assert stored_sizes(database) == {"a1": "M"}
    db.save_website_size("a1", "L", NOW + timedelta(hours=3))
    assert stored_sizes(database) == {"a1": "L"}
    assert read_at_of(database) == NOW + timedelta(hours=3)
    db.save_website_size("b1", None, NOW)
    db.save_website_size("b1", "2", NOW)
    assert stored_sizes(database) == {"a1": "L", "b1": "2"}


def refresh(nightly, answer):
    """A stored size, then a night on which the page is read again for its seller."""
    import db

    nightly.store(sized("a1"))
    db.save_website_size("a1", "M", nightly.clock.now - timedelta(days=8))
    nightly.known(ONE, ago=timedelta(days=8))
    nightly.auctions.by_url[AUCTION + "a1"] = answer
    nightly.run()
    assert asked(nightly) == ["a1"]
    return stored_sizes(nightly.db)


@pytest.mark.parametrize(
    "fields",
    [{}, {"description": ["made-up"]}, {"size": 42, "category": "その他"}, {"description": None, "size": None}],
    ids=["nothing", "no-size", "wrong-type", "nulls"],
)
def test_rc34e_m5_the_weekly_seller_refresh_keeps_the_size(nightly, fields):
    assert refresh(nightly, page(ONE, **fields)) == {"a1": "M"}


def test_rc34e_m5_the_weekly_seller_refresh_takes_a_new_size(nightly):
    assert refresh(nightly, page(ONE, size="L")) == {"a1": "L"}
    assert read_at_of(nightly.db) == nightly.started[0]


def test_rc34e_m5_an_error_in_the_rules_keeps_the_size(nightly, monkeypatch):
    from watch import short_title

    def broken(*args, **kwargs):
        raise ValueError("made-up")

    monkeypatch.setattr(short_title, "page_size", broken)
    assert refresh(nightly, page(ONE, size="L")) == {"a1": "M"}


def test_rc34e_m5_an_unusable_seller_the_night_before_does_not_cost_the_size(nightly):
    nightly.store(wanted("a1", hours=200))
    nightly.auctions.by_url[AUCTION + "a1"] = page(ONE, size="M", good=-1)
    nightly.run()
    assert stored_sizes(nightly.db) == {"a1": "M"}
    nightly.auctions.calls.clear()
    nightly.clock.forward(days=1)
    nightly.auctions.by_url[AUCTION + "a1"] = page(ONE, description=["made-up"])
    nightly.run()
    assert asked(nightly) == ["a1"]
    assert stored_sizes(nightly.db) == {"a1": "M"}
    assert ONE in sellers_stored(nightly.db)


# ---------------------------------------------------------------- a page with none of the three parts


@pytest.mark.parametrize("seller", [1, None], ids=["with-a-seller", "without-a-seller"])
@pytest.mark.parametrize("extra", [{}, {"title": "made-up", "price": 1000}], ids=["bare", "other-fields"])
def test_rc34e_minor2_without_description_item_spec_and_category_no_size_row_is_stored(nightly, seller, extra):
    import json

    html = page(None if seller is None else ONE)
    head, rest = html.split('type="application/json">', 1)
    text, tail = rest.split("</script>", 1)
    data = json.loads(text)
    data["props"]["pageProps"]["initialState"]["item"]["detail"]["item"].update(extra)
    nightly.store(wanted("a1", seller, hours=200))
    nightly.auctions.by_url[AUCTION + "a1"] = head + 'type="application/json">' + json.dumps(data) + "</script>" + tail
    done = nightly.run()
    assert (done.read, done.skipped, done.sizes) == (1, 0, 0)
    assert stored_sizes(nightly.db) == {}
    assert (ONE in sellers_stored(nightly.db)) is (seller is not None)
    nightly.auctions.calls.clear()
    nightly.clock.forward(days=1)
    nightly.run()
    assert asked(nightly) == ["a1"]


# ---------------------------------------------------------------- what the lookup says about shoes


@pytest.mark.parametrize(
    "title, may_be_shoes",
    [
        (SHOE_TITLE, True),
        ("VISVIM ブーツ", True),
        (NO_SIZE_TITLE, False),
        ("VISVIM jacket", False),
        ("VISVIM リング", False),
        ("VISVIM バッグ", False),
        ("VISVIM 希少な一点", True),
        ("VISVIM ジャケット スニーカー", True),
    ],
    ids=["shoe", "boots", "jacket", "english-jacket", "accessory", "bag", "no-type", "two-types"],
)
def test_rc34e_m3_the_lookup_says_whether_the_title_may_be_shoes(nightly, monkeypatch, title, may_be_shoes):
    from watch import short_title

    real, told = short_title.page_size, []

    def spy(*args, **kwargs):
        told.append(kwargs.get("may_be_shoes"))
        return real(*args, **kwargs)

    monkeypatch.setattr(short_title, "page_size", spy)
    nightly.store(wanted("a1", title=title))
    nightly.auctions.by_url[AUCTION + "a1"] = page(ONE, size="27cm")
    nightly.run()
    assert told == [may_be_shoes]
    assert stored_sizes(nightly.db).get("a1") == ("27 cm" if may_be_shoes else None)


# ---------------------------------------------------------------- mistakes that no earlier test caught


def test_rc34e_mistake_a_sentence_too_long_to_read_is_not_read():
    assert read(["made-up words " * 30 + "サイズ3" + " made-up words" * 30]) is None


def test_rc34e_mistake_several_chart_rows_leave_the_size_unsure():
    assert read(["サイズ：M", "S 身幅50", "M 身幅53", "L 身幅56"]) is None


def test_rc34e_mistake_a_size_that_does_not_end_cleanly_is_not_shown():
    assert read(["サイズL寄りです"]) is None


def test_rc34e_mistake_the_size_of_a_part_is_not_the_items():
    assert read(["ポケットのサイズは2です"]) is None


def test_rc34e_mistake_an_altered_size_is_not_answered():
    assert read(["サイズ L（購入後 S にお直し）"]) is None


def test_rc34e_mistake_a_list_number_does_not_hide_the_size():
    assert read(["サイズ：M (1)着丈68cm (2)身幅52cm"]) == "M"


def test_rc34e_mistake_the_lines_under_a_model_heading_are_not_read():
    assert read(["【モデル】", "サイズ：M"]) is None


def test_rc34e_mistake_a_bags_centimeters_are_not_its_size():
    assert read(["サイズ：30cm"], bag=True) is None


def test_rc34e_mistake_a_bags_centimeters_in_yahoos_field_are_not_its_size():
    assert read(field="30cm", bag=True) is None
    assert read(category="30cm", bag=True) is None


def test_rc34e_mistake_the_lines_under_a_strap_heading_are_not_the_bags():
    assert read(["【ストラップ】", "幅4cm 高さ100cm"], bag=True) is None


def test_rc34e_mistake_two_different_bag_widths_give_none():
    assert read(["幅58cm 高さ32cm", "幅40cm"], bag=True) is None


def test_rc34e_mistake_without_a_readable_config_no_size_is_stored(nightly):
    nightly.config.write_text("this is not toml [", encoding="utf-8")
    nightly.store(sized("a1"))
    nightly.auctions.by_url[AUCTION + "a1"] = page(ONE, description=["made-up"], size="M")
    done = nightly.run()
    assert (done.read, done.sizes) == (1, 0)
    assert stored_sizes(nightly.db) == {}


# ---------------------------------------------------------------- the README


def test_rc34e_the_readme_says_that_a_page_that_always_errs_stops_each_nights_lookup():
    lines = (ROOT / "README.md").read_text(encoding="utf-8").splitlines()
    assert any(
        re.search(r"\berror", line, re.IGNORECASE) and "until" in line and re.search(r"listing ends", line)
        for line in lines
    ), "no README sentence says that such a page ends each night's lookup until its listing ends"
