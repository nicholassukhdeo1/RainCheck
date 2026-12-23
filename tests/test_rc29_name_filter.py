"""The loose filter for name searches (RC-29, D96)."""
from urllib.parse import parse_qs, urlsplit

import pytest

from rc24_pages import make_page
from rc24b_config import config_data, render_toml, write_config
from rc24b_html import category_path, make_listing

KAPITAL = 106095
FASHION = category_path((0, "オークション"), (23000, "ファッション"))
JEWELRY = category_path((0, "オークション"), (23140, "アクセサリー、時計"))
OUTDOOR = category_path((0, "オークション"), (24698, "スポーツ、レジャー"), (24802, "アウトドアウエア"))
CARS = category_path((0, "オークション"), (26318, "自動車、オートバイ"))


def gate(names=("Kapital", "キャピタル", '"KOUNTRY"'), sections=(23000, 23140)):
    from watch.gates import NameMatchGate

    return NameMatchGate(KAPITAL, names, sections)


def check(title, path=FASHION, **fields):
    result = gate().check(make_listing(title=title, categoryPath=path, **fields))
    return result.passed, result.reason


@pytest.mark.parametrize("title", [
    "KAPITAL◆ジャケット", "ｋａｐｉｔａｌ shirt", "Supreme x K A P I T A L tee", "キャピタル デニム", "キャ・ピタル",
    "KOUNTRY hat", "US ARMY parka RRL 45RPM KAPITAL",
])
def test_the_name_may_be_anywhere_and_in_any_spelling(title):
    assert check(title) == (True, "brand name in the title")


@pytest.mark.parametrize("name, title", [
    ("vetements", "VÊTEMENTS hoodie"),
    ("ナンバーナイン", "ナンバ-ナイン tee"),  # a hyphen typed for the long vowel mark
    ("ナンバーナイン", "ナンバ―ナイン tee"),  # a dash
    ("ナンバーナイン", "ﾅﾝﾊﾞｰﾅｲﾝ tee"),
])
def test_accents_and_long_vowel_marks_do_not_matter(name, title):
    assert gate(names=(name,)).check(make_listing(title=title, categoryPath=FASHION)).passed


def test_japanese_voicing_marks_do_matter():
    assert not gate(names=("ビズビム",)).check(make_listing(title="ヒスヒム", categoryPath=FASHION)).passed


def test_quotation_marks_reach_yahoo():
    from watch.yahoo_source import build_name_search_url

    assert "&p=%22KOUNTRY%22&" in build_name_search_url('"KOUNTRY"')


@pytest.mark.parametrize("title", ["Wrangler jeans", "TOYO OPEN COUNTRY", "capital"])
def test_a_title_without_the_name_fails(title):
    assert check(title) == (False, "brand name not in the title")


def test_only_the_clothing_sections_pass():
    assert check("KAPITAL ring", JEWELRY)[0]
    assert check("キャピタル voucher", CARS) == (False, "outside the clothing sections")
    assert check("KAPITAL coat", None)[0]  # no category data is not a reason to drop a listing


def test_a_listing_with_the_brands_tag_always_passes():
    assert check("no name here", CARS, brandId=KAPITAL) == (True, "has the brand's Yahoo tag")
    assert not check("no name here", FASHION, brandId=1)[0]  # another brand's tag
    assert check("KAPITAL x other", FASHION, brandId=1)[0]  # collabs are kept (D92)


def test_a_broken_brand_id_does_not_drop_the_record():
    assert make_listing(brandId="x").yahoo_brand_id is None


@pytest.mark.parametrize("names", [(), ("!!",), ("kapital", " - ")])
def test_a_name_that_would_match_everything_is_rejected(names):
    with pytest.raises(ValueError):
        gate(names=names)


# ---------------------------------------------------------------- the brand page


def fetch(monkeypatch, tag, name):
    import watch.yahoo_source as source

    monkeypatch.setattr(
        source, "fetch_page", lambda url: make_page(tag if "brand_id" in parse_qs(urlsplit(url).query) else name)
    )
    result = source.fetch_most_bid_listings(str(KAPITAL), name_searches=("kapital",), sleep=lambda _: None)
    return {listing.auction_id: (listing.bid_count, listing.yahoo_brand_id) for listing in result.listings}


def record(auction_id, bids, **fields):
    return {"auctionId": auction_id, "title": "t", "price": 1, "bidCount": bids, **fields}


def test_every_brand_page_listing_counts_as_tagged(monkeypatch):
    # Yahoo tags some of a brand page's listings with the ID of one of the brand's lines
    found = fetch(monkeypatch, [record("line", 2, brandId=7), record("none", 1)], [record("search", 1, brandId=9)])
    assert found == {"line": (2, KAPITAL), "none": (1, KAPITAL), "search": (1, 9)}


def test_the_tag_survives_when_a_search_saw_more_bids(monkeypatch):
    assert fetch(monkeypatch, [record("a", 1)], [record("a", 2)]) == {"a": (2, KAPITAL)}


# ---------------------------------------------------------------- the config


def load(tmp_path, data):
    from watch.config import load_watch_config

    return load_watch_config(write_config(tmp_path / "w.toml", render_toml(data))).config


def data_with(searches, clothing=True):
    data = config_data()
    data["brands"]["rick_owens"]["name_searches"] = searches
    data.pop("clothing", None)
    return data | ({"clothing": {"section_ids": [23000]}} if clothing else {})


def test_only_a_brand_with_searches_gets_the_gate(tmp_path):
    from watch.pipeline import build_shared_gates

    def names(config):
        return [each.name for each in build_shared_gates(config, config.brands["rick_owens"])]

    with_searches = load(tmp_path, data_with(["DRKSHDW"]))
    assert names(with_searches) == ["not_womens", "negative_keywords", "name_match", "item_type"]
    assert names(load(tmp_path, data_with([], clothing=False))) == ["not_womens", "negative_keywords", "item_type"]
    gates = build_shared_gates(with_searches, with_searches.brands["rick_owens"])
    (last,) = [each for each in gates if each.name == "name_match"]
    # the brand's own name counts, not only its searches
    assert last.check(make_listing(title="RICK OWENS coat", categoryPath=FASHION)).passed
    assert last.check(make_listing(title="drkshdw coat", categoryPath=FASHION)).passed
    assert not last.check(make_listing(title="DRKSHDW ring", categoryPath=JEWELRY)).passed


def test_searches_need_the_clothing_sections(tmp_path):
    from watch.config import WatchConfigError

    with pytest.raises(WatchConfigError, match=r"clothing: section_ids is required when a brand has name_searches"):
        load(tmp_path, data_with(["DRKSHDW"], clothing=False))


@pytest.mark.parametrize("ids", [[], [0], ["23000"], [23000, 23000]])
def test_bad_clothing_sections_are_rejected(tmp_path, ids):
    from watch.config import WatchConfigError

    with pytest.raises(WatchConfigError, match=r"clothing\.section_ids"):
        load(tmp_path, data_with([]) | {"clothing": {"section_ids": ids}})


def test_a_search_without_a_letter_or_digit_is_rejected(tmp_path):
    from watch.config import WatchConfigError

    with pytest.raises(WatchConfigError, match=r"name_searches\[1\]: a name search needs a letter or digit"):
        load(tmp_path, data_with(["DRKSHDW", "--"]))


def test_a_brand_name_without_a_letter_or_digit_is_rejected_when_it_has_searches(tmp_path):
    from watch.config import WatchConfigError

    data = data_with(["DRKSHDW"])
    data["brands"]["rick_owens"]["name"] = "--"
    with pytest.raises(WatchConfigError, match=r"rick_owens\.name: the name of a brand with name searches needs"):
        load(tmp_path, data)


def test_the_committed_settings_keep_real_pieces_and_drop_junk():
    from watch.config import load_watch_config
    from watch.pipeline import build_shared_gates

    config = load_watch_config().config

    def passes(brand, title, path=FASHION):
        # a seller, because the committed config bans sellers and so also removes an unknown one (RC-30c)
        seller = {"userId": "MadeUpSellerForTheseTests123"}
        listing = make_listing(title=title, categoryPath=path, price=20000, seller=seller)
        return all(each.check(listing).passed for each in build_shared_gates(config, config.brands[brand]))

    assert config.clothing.section_ids == (23000, 23140, 24802)
    assert passes("number_nine", "SUPREME シュプリーム × NUMBER (N)INE ナンバーナイン 25AW SWEAT PANT")
    assert passes("number_nine", "NUMBER(N)INE 06SS ring", JEWELRY)
    assert passes("visvim", "VISVIM ビズビム レザー グローブ", OUTDOOR)
    assert passes("undercover", "UNDER COVER ISM 02AW jacket")
    assert passes("kapital", "KOUNTRY◆長袖シャツ")
    assert not passes("undercover", "ジムニー エンジンアンダーカバー", CARS)
    assert not passes("kapital", "Tricker's カントリーブーツ")
