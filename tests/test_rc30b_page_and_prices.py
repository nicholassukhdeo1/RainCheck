"""RC-30b: the category page, the category limit, the price and bid rules, and strict_everywhere
(docs/specs/RC-30-chrome-hearts.md).

Test names carry the acceptance criterion they cover (c14 to c21, and the RC-30b parts of c22 and c23).
The committed Chrome Hearts config is RC-30c, so every config here is a test config.

Every seller ID here is made up. Yahoo's pages, the sender, and the photos are fakes, and the database is a
fresh temporary file, so nothing touches the network.
"""
import contextlib
import datetime
import io
import itertools
import re
from datetime import timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
import requests

from rc24b_config import config_data, install_test_config, render_toml, write_config
from rc24b_html import category_path, make_listing, parse_review_page
from rc24c1_helpers import (
    NOW, PhotoFactory, Sender, db_rows, html_facts, patch_photos, patch_sender, with_bids_record,
)
from rc24_pages import make_page
from test_rc30a_sellers import (
    TRUSTED, brand_footer, break_gate, emailed_ids, entry, footer, results_of, run_stage,
)

CH, RICK = "100710", "103538"
CH_NAME = "Chrome Hearts"
MEN, MENS_FASHION = 2084237910, 23176
STRICT_PREFIX = "Chrome Hearts rule: "
NOT_STRICT = "not a Chrome Hearts listing"
RULES = ((35000, 0), (10000, 5))
CATEGORY_PAGE = f"https://auctions.yahoo.co.jp/category/list/{MEN}/{CH}?select=3&mode=3&b={{start}}&n=100&nockie=1"

ROOT_PATH = [(0, "オークション"), (23000, "ファッション")]
MEN_ENTRIES = ROOT_PATH + [(23172, "ブランド別"), (2084237909, CH_NAME), (MEN, "男性用")]
MEN_PATH = category_path(*MEN_ENTRIES)
MEN_OTHER_PATH = category_path(*MEN_ENTRIES, (2084237999, "その他"))
MENS_FASHION_PATH = category_path(*ROOT_PATH, (MENS_FASHION, "メンズファッション"), (23196, "ジャケット、上着"))
SHOES_PATH = category_path(*ROOT_PATH, (23200, "メンズシューズ"))
SMALL_GOODS_PATH = category_path(*ROOT_PATH, (23336, "ファッション小物"))
JEWELRY_PATH = category_path(*ROOT_PATH, (23140, "アクセサリー、時計"))


def rule(price_above_yen, bids_above):
    return {"price_above_yen": price_above_yen, "bids_above": bids_above}


def keyword(text, **fields):
    return {"keyword": text, "reason": "made up", "added": datetime.date(2026, 12, 23), **fields}


def ch_brand(**overrides):
    """Chrome Hearts as the spec writes it; an override of None removes the setting."""
    brand = {
        "name": CH_NAME,
        "yahoo_brand_id": CH,
        "category_page_id": MEN,
        "only_category_ids": [MEN, MENS_FASHION],
        "name_searches": ["クロムハーツ", "chrome hearts"],
        "strict_everywhere": True,
        "price_bid_rules": [rule(*pair) for pair in RULES],
        "negative_keywords": [keyword("風", unless=["風合い", "防風"])],
        **overrides,
    }
    return {key: value for key, value in brand.items() if value is not None}


def ch_data(ch=None, *, rick=None, banned=None, trusted=False):
    """The RC-24b test config (Rick Owens) plus Chrome Hearts."""
    data = config_data()
    brand = ch_brand() if ch is None else dict(ch)
    if trusted:
        brand["trusted_sellers"] = [entry(TRUSTED, "trusted store 1")]
    data["brands"]["rick_owens"].update(rick or {})
    data["brands"]["chrome_hearts"] = brand
    if banned is not None:
        data["banned_sellers"] = banned
    return data


def load(tmp_path, data):
    from watch.config import load_watch_config

    return load_watch_config(write_config(tmp_path / "rc30b.toml", render_toml(data))).config


def gates_for(tmp_path, data, brand):
    from watch.pipeline import build_shared_gates

    config = load(tmp_path, data)
    return build_shared_gates(config, config.brands[brand])


def listing(*, tag=None, path=None, seller_id=None, **fields):
    record = dict(fields)
    if tag is not None:
        record["brandId"] = int(tag)
    if path is not None:
        record["categoryPath"] = path
    if seller_id is not None:
        record["seller"] = {"userId": seller_id}
    return make_listing(**record)


def judge(gates, item):
    (verdict,) = run_stage(gates, item).verdicts
    return results_of(verdict)


# ---------------------------------------------------------------- criterion 14: the category page


@pytest.mark.parametrize("start", [1, 101, 401])
def test_rc30b_c14_the_category_page_address(start):
    from watch.yahoo_source import build_category_page_url

    assert build_category_page_url(MEN, CH, start) == CATEGORY_PAGE.format(start=start)


def test_rc30b_c14_the_category_page_address_starts_at_the_first_listing_by_default():
    from watch.yahoo_source import build_category_page_url

    assert build_category_page_url(MEN, CH) == CATEGORY_PAGE.format(start=1)


@pytest.mark.parametrize("category_id, brand_id", [
    (0, CH), (-1, CH), (str(MEN), CH), (True, CH), (None, CH), (MEN, ""), (MEN, "10a"), (MEN, None),
])
def test_rc30b_c14_the_category_page_address_refuses_bad_ids(category_id, brand_id):
    from watch.yahoo_source import build_category_page_url

    with pytest.raises(ValueError):
        build_category_page_url(category_id, brand_id)


def is_fashion_brand_page(url):
    parts = urlsplit(url)
    return parts.path == "/category/list/23000" or "brand_id" in parse_qs(parts.query)


def fake_yahoo(monkeypatch, pages):
    """pages maps "category", "brand", or a search text to (records, total); returns the requested addresses."""
    import watch.yahoo_source as source

    calls = []

    def fetch(url):
        calls.append(url)
        parts = urlsplit(url)
        query = parse_qs(parts.query)
        start = int(query["b"][0])
        if "p" in query:
            key = query["p"][0]
        elif is_fashion_brand_page(url):
            key = "brand"
        else:
            key = "category"
        records, total = pages.get(key, ([], 0))
        return make_page(records[start - 1:start + 99], total=total)

    monkeypatch.setattr(source, "fetch_page", fetch)
    return calls


def fetch(**kwargs):
    from watch.yahoo_source import fetch_most_bid_listings

    return fetch_most_bid_listings(CH, sleep=lambda _: None, **kwargs)


def plain(auction_id, bids=2, **fields):
    return with_bids_record(auction_id, bids, 20000, **fields)


def test_rc30b_c14_the_category_page_is_read_first_and_the_fashion_brand_page_never(monkeypatch):
    calls = fake_yahoo(monkeypatch, {"category": ([plain("c1")], 1), "chrome hearts": ([plain("s1")], 1)})
    result = fetch(category_page_id=MEN, name_searches=("chrome hearts",))
    assert calls[0] == CATEGORY_PAGE.format(start=1)
    assert len(calls) == 2 and "p" in parse_qs(urlsplit(calls[1]).query)
    assert not any(is_fashion_brand_page(url) for url in calls)
    assert sorted(item.auction_id for item in result.listings) == ["c1", "s1"]
    assert (result.pages_fetched, result.record_count) == (2, 2)


def test_rc30b_c14_the_next_category_page_is_read_in_the_same_way(monkeypatch):
    records = [plain(f"c{n:03d}") for n in range(150)]
    calls = fake_yahoo(monkeypatch, {"category": (records, 150)})
    result = fetch(category_page_id=MEN)
    assert calls == [CATEGORY_PAGE.format(start=1), CATEGORY_PAGE.format(start=101)]
    assert len(result.listings) == 150


def test_rc30b_c14_an_empty_category_page_adds_nothing(monkeypatch):
    fake_yahoo(monkeypatch, {"chrome hearts": ([plain("s1")], 1)})
    result = fetch(category_page_id=MEN, name_searches=("chrome hearts",))
    assert [item.auction_id for item in result.listings] == ["s1"]
    assert result.empty_name_searches == ()


# ---------------------------------------------------------------- criterion 15: the tag


@pytest.mark.parametrize("own_tag", [None, 999999], ids=["untagged", "a-line-of-the-brand"])
def test_rc30b_c15_a_listing_from_the_category_page_gets_the_brands_id(monkeypatch, own_tag):
    record = plain("c1") if own_tag is None else plain("c1", brandId=own_tag)
    fake_yahoo(monkeypatch, {"category": ([record], 1)})
    (item,) = fetch(category_page_id=MEN).listings
    assert item.yahoo_brand_id == int(CH)


@pytest.mark.parametrize("search_bids", [1, 3], ids=["tie", "more-bids"])
def test_rc30b_c15_the_category_page_listing_keeps_the_id_when_a_search_sees_it_too(monkeypatch, search_bids):
    fake_yahoo(monkeypatch, {
        "category": ([plain("c1", bids=1)], 1),
        "chrome hearts": ([plain("c1", bids=search_bids)], 1),
    })
    (item,) = fetch(category_page_id=MEN, name_searches=("chrome hearts",)).listings
    assert (item.yahoo_brand_id, item.bid_count) == (int(CH), search_bids)


# ---------------------------------------------------------------- criterion 16: only these categories


CATEGORY_CASES = {
    "men": (MEN_PATH, True),
    "men-other": (MEN_OTHER_PATH, True),
    "mens-fashion": (MENS_FASHION_PATH, True),
    "mens-shoes": (SHOES_PATH, False),
    "small-goods": (SMALL_GOODS_PATH, False),
    "jewelry": (JEWELRY_PATH, False),
    "no-category-data": (None, False),
}


@pytest.mark.parametrize("name", list(CATEGORY_CASES))
def test_rc30b_c16_the_category_match_gate(name):
    from watch.gates import CategoryMatchGate

    path, passed = CATEGORY_CASES[name]
    result = CategoryMatchGate((MEN, MENS_FASHION)).check(listing(tag=CH, path=path))
    reason = "in a watched category" if passed else (
        "no category data" if path is None else "outside the watched categories"
    )
    assert (result.gate, result.passed, result.reason, result.error) == ("category_match", passed, reason, False)


@pytest.mark.parametrize("name", list(CATEGORY_CASES))
def test_rc30b_c16_the_brands_tag_does_not_get_a_listing_past_the_category_limit(tmp_path, name):
    path, passed = CATEGORY_CASES[name]
    found = judge(gates_for(tmp_path, ch_data(), "chrome_hearts"), listing(tag=CH, path=path, price=50000))
    assert found["name_match"].passed
    assert found["category_match"].passed is passed


# ---------------------------------------------------------------- criteria 17 and 18: price and bids


PRICE_CASES = [(35000, 1, False), (35001, 1, True), (10000, 20, False), (10001, 5, False), (10001, 6, True)]


@pytest.mark.parametrize("price, bids, passed", PRICE_CASES)
def test_rc30b_c17_the_price_and_bid_table_from_the_config(tmp_path, price, bids, passed):
    gates = gates_for(tmp_path, ch_data(), "chrome_hearts")
    result = judge(gates, listing(tag=CH, path=MEN_PATH, price=price, bidCount=bids))["price_bids"]
    assert (result.passed, result.error) == (passed, False)
    assert len(result.reason) <= 80


@pytest.mark.parametrize("rules", [RULES, RULES[::-1]], ids=["a-then-b", "b-then-a"])
@pytest.mark.parametrize("price, bids, passed", PRICE_CASES)
def test_rc30b_c17_the_order_of_the_rules_does_not_matter(rules, price, bids, passed):
    from watch.gates import PriceBidsGate

    result = PriceBidsGate(rules).check(listing(price=price, bidCount=bids))
    assert (result.gate, result.passed, result.error) == ("price_bids", passed, False)


@pytest.mark.parametrize("price, bids, words", [
    (11273, 1, ("¥11,273", "1 bid")),
    (10000, 20, ("¥10,000", "20 bids")),
])
def test_rc30b_c17_a_failure_names_the_price_and_the_bids(price, bids, words):
    from watch.gates import PriceBidsGate

    reason = PriceBidsGate(RULES).check(listing(price=price, bidCount=bids)).reason
    assert all(word in reason for word in words), reason
    assert "1 bids" not in reason
    assert len(reason) <= 80


@pytest.mark.parametrize("price, bids, threshold", [(40000, 1, 35000), (12000, 6, 10000)], ids=["type-a", "type-b"])
def test_rc30b_c17_a_pass_names_the_rule_it_fits(price, bids, threshold):
    from watch.gates import PriceBidsGate

    reason = PriceBidsGate(RULES).check(listing(price=price, bidCount=bids)).reason
    assert "rule" in reason or f"{threshold:,}" in reason or str(threshold) in reason, reason
    assert len(reason) <= 80


@pytest.mark.parametrize("price, buy_now, passed", [
    (20000, 100000, False),
    (36000, 1000, True),
    (36000, None, True),
    (9000, 36000, False),
])
def test_rc30b_c18_the_buy_now_price_never_counts(tmp_path, price, buy_now, passed):
    fields = {} if buy_now is None else {"buyNowPrice": buy_now}
    item = listing(tag=CH, path=MEN_PATH, price=price, bidCount=1, **fields)
    assert item.buy_now_price_yen == buy_now
    assert judge(gates_for(tmp_path, ch_data(), "chrome_hearts"), item)["price_bids"].passed is passed


# ---------------------------------------------------------------- criteria 19 and 20: strict_everywhere


def rick_gates(tmp_path, data=None):
    return gates_for(tmp_path, ch_data() if data is None else data, "rick_owens")


def test_rc30b_c19_every_brand_but_the_strict_one_has_the_strict_gate_last(tmp_path):
    data = ch_data(banned=[entry("Zq7BannedOneMadeUpSellerAbc12")])
    assert [gate.name for gate in gates_for(tmp_path, data, "chrome_hearts")] == [
        "not_womens", "negative_keywords", "name_match", "category_match", "price_bids", "item_type",
        "banned_seller",
    ]
    assert [gate.name for gate in gates_for(tmp_path, data, "rick_owens")] == [
        "not_womens", "negative_keywords", "item_type", "banned_seller", "strict_brand",
    ]


def test_rc30b_c19_every_optional_gate_comes_in_order(tmp_path):
    ch = ch_brand(price_bid_rules=None, min_price_yen=5)
    assert [gate.name for gate in gates_for(tmp_path, ch_data(ch), "chrome_hearts")] == [
        "not_womens", "negative_keywords", "min_price", "name_match", "category_match", "item_type",
    ]


def test_rc30b_c19_a_cheap_tagged_listing_fails_the_strict_gate_on_another_brand(tmp_path):
    found = judge(rick_gates(tmp_path), listing(tag=CH, path=MENS_FASHION_PATH, price=20000, bidCount=1))
    result = found["strict_brand"]
    assert (result.passed, result.error) == (False, False)
    assert result.reason.startswith(STRICT_PREFIX) and len(result.reason) <= 80
    assert found["not_womens"].passed and found["negative_keywords"].passed


def test_rc30b_c19_a_tagged_listing_that_fits_passes_the_strict_gate(tmp_path):
    found = judge(rick_gates(tmp_path), listing(tag=CH, path=MENS_FASHION_PATH, price=36000, bidCount=1))
    assert (found["strict_brand"].passed, found["strict_brand"].error) == (True, False)


@pytest.mark.parametrize("price, passed", [(20000, False), (36000, True)])
def test_rc30b_c19_the_mens_section_marks_an_untagged_listing_as_the_strict_brands(tmp_path, price, passed):
    # the title names Chrome Hearts, so its name gate passes and only the price decides
    item = listing(path=MEN_PATH, title="Rick Owens chrome hearts", price=price, bidCount=1)
    result = judge(rick_gates(tmp_path), item)["strict_brand"]
    assert (result.passed, result.error) == (passed, False)
    assert result.reason != NOT_STRICT


@pytest.mark.parametrize("fields", [
    {"title": "jacket レプリカ"},
    {"path": SMALL_GOODS_PATH},
    {"path": category_path(*ROOT_PATH, (MENS_FASHION, "メンズファッション"), (42187, "女性用"))},
    {"path": category_path(*ROOT_PATH, (MENS_FASHION, "メンズファッション"), (777, "made up"))},
], ids=["skip-word", "category", "womens-everywhere", "womens-of-the-strict-brand"])
def test_rc30b_c19_each_of_the_strict_brands_own_gates_counts(tmp_path, fields):
    data = ch_data(ch_brand(negative_keywords=[keyword("レプリカ")], womens_category_ids=[777]))
    data["not_womens"]["category_ids"].append(42187)
    fitting = {"tag": CH, "path": MENS_FASHION_PATH, "title": "jacket", "price": 36000, "bidCount": 1}
    gates = rick_gates(tmp_path, data)
    assert judge(gates, listing(**fitting))["strict_brand"].passed
    result = judge(gates, listing(**{**fitting, **fields}))["strict_brand"]
    assert (result.passed, result.error) == (False, False)
    assert result.reason.startswith(STRICT_PREFIX) and len(result.reason) <= 80


def test_rc30b_c19_the_strict_brands_price_rules_alone_are_enough(tmp_path):
    ch = ch_brand(category_page_id=None, only_category_ids=None)
    gates = rick_gates(tmp_path, ch_data(ch))
    assert not judge(gates, listing(tag=CH, price=20000))["strict_brand"].passed
    # without a category page, the men's section alone does not make a listing Chrome Hearts
    assert judge(gates, listing(path=MEN_PATH, price=20000))["strict_brand"].reason == NOT_STRICT


def test_rc30b_c19_a_long_strict_reason_is_cut_to_80_characters(tmp_path):
    long_name = "Chrome Hearts Chrome Hearts Chrome Hearts"
    long_keyword = "k" * 40
    ch = ch_brand(name=long_name, negative_keywords=[keyword(long_keyword)])
    item = listing(tag=CH, path=MEN_PATH, title=f"jacket {long_keyword}", price=36000)
    result = judge(rick_gates(tmp_path, ch_data(ch)), item)["strict_brand"]
    assert (result.passed, result.error) == (False, False)
    assert result.reason.startswith(f"{long_name} rule: ")
    assert len(result.reason) == 80


@pytest.mark.parametrize("inner", ["PriceBidsGate", "CategoryMatchGate"])
@pytest.mark.parametrize("price", [36000, 20000], ids=["would-pass", "would-fail"])
def test_rc30b_c19_an_error_in_an_inner_gate_is_an_error_of_the_strict_gate(tmp_path, monkeypatch, inner, price):
    break_gate(monkeypatch, inner)
    stage = run_stage(rick_gates(tmp_path), listing(tag=CH, path=MEN_PATH, price=price))
    (verdict,) = stage.verdicts
    result = results_of(verdict)["strict_brand"]
    assert (result.passed, result.error) == (False, True)
    assert result.reason.startswith("error: ") and len(result.reason) <= 80
    assert not verdict.passed
    assert stage.error_count == 1


def test_rc30b_c19_a_later_inner_error_wins_over_an_earlier_removal(tmp_path, monkeypatch):
    break_gate(monkeypatch, "PriceBidsGate")
    item = listing(tag=CH, path=SMALL_GOODS_PATH, price=20000)  # category_match, which comes first, removes it
    result = judge(rick_gates(tmp_path), item)["strict_brand"]
    assert (result.passed, result.error) == (False, True)


def test_rc30b_c19_a_listing_with_only_the_last_category_is_recognized(tmp_path):
    from watch.gates import CategoryMatchGate

    leaf = {"id": MEN, "name": "男性用"}
    cheap = listing(title="silver ring", price=20000, bidCount=1, category=leaf)
    assert cheap.category_path == () and cheap.category.id == MEN
    assert CategoryMatchGate((MEN,)).check(cheap).passed
    assert judge(rick_gates(tmp_path), cheap)["strict_brand"].reason.startswith(STRICT_PREFIX)


def test_rc30b_c19_a_broken_inner_gate_does_not_touch_another_brands_own_listing(tmp_path, monkeypatch):
    break_gate(monkeypatch, "PriceBidsGate")
    result = judge(rick_gates(tmp_path), listing(tag=RICK, path=MENS_FASHION_PATH))["strict_brand"]
    assert (result.passed, result.error, result.reason) == (True, False, NOT_STRICT)


@pytest.mark.parametrize("tag, path", [
    (None, None),
    (None, SMALL_GOODS_PATH),
    (None, MENS_FASHION_PATH),
    (RICK, SHOES_PATH),
], ids=["no-data", "small-goods", "mens-fashion", "rick-tag"])
def test_rc30b_c20_a_title_alone_never_makes_a_listing_the_strict_brands(tmp_path, tag, path):
    item = listing(tag=tag, path=path, title="Chrome Hearts クロムハーツ 風 ring", price=100, bidCount=1)
    result = judge(rick_gates(tmp_path), item)["strict_brand"]
    assert (result.gate, result.passed, result.reason, result.error) == ("strict_brand", True, NOT_STRICT, False)


def test_rc30b_c20_a_trusted_sellers_tagged_listing_always_passes_the_strict_gate(tmp_path):
    doomed = dict(
        tag=CH, path=category_path((23288, "レディースファッション")), title="風 ring", price=11273, bidCount=1
    )
    gates = rick_gates(tmp_path, ch_data(trusted=True))
    assert not judge(gates, listing(**doomed))["strict_brand"].passed
    result = judge(gates, listing(seller_id=TRUSTED, **doomed))["strict_brand"]
    assert (result.passed, result.error) == (True, False)


def test_rc30b_c20_a_seller_only_the_other_brand_trusts_does_not_skip_the_strict_gate(tmp_path):
    data = ch_data()
    data["brands"]["rick_owens"]["trusted_sellers"] = ch_data(trusted=True)["brands"]["chrome_hearts"]["trusted_sellers"]
    item = listing(tag=CH, path=MEN_PATH, seller_id=TRUSTED, title="風 ring", price=20000, bidCount=1)
    found = judge(rick_gates(tmp_path, data), item)
    assert found["negative_keywords"].passed and found["negative_keywords"].reason.startswith("trusted seller, skipped: ")
    assert (found["strict_brand"].passed, found["strict_brand"].error) == (False, False)
    assert found["strict_brand"].reason.startswith(STRICT_PREFIX)


@pytest.mark.parametrize("price, passed", [(36000, True), (20000, False)])
def test_rc30b_c20_a_mens_section_listing_need_not_name_the_brand(tmp_path, price, passed):
    item = listing(tag=None, path=MEN_PATH, title="silver ring", price=price, bidCount=1)
    result = judge(rick_gates(tmp_path), item)["strict_brand"]
    assert (result.passed, result.error) == (passed, False)
    if not passed:
        assert "¥20,000" in result.reason


def test_rc30b_c19_a_trusted_listing_with_an_inner_error_does_not_pass(tmp_path, monkeypatch):
    break_gate(monkeypatch, "PriceBidsGate")
    item = listing(tag=CH, path=MEN_PATH, seller_id=TRUSTED, price=36000)
    result = judge(rick_gates(tmp_path, ch_data(trusted=True)), item)["strict_brand"]
    assert (result.passed, result.error) == (False, True)


def test_rc30b_c20_the_strict_brands_own_trusted_listing_skips_the_new_gates(tmp_path):
    gates = gates_for(tmp_path, ch_data(trusted=True), "chrome_hearts")
    found = judge(gates, listing(seller_id=TRUSTED, path=JEWELRY_PATH, price=11273, bidCount=1))
    for name in ("category_match", "price_bids"):
        assert found[name].passed and found[name].reason.startswith("trusted seller, skipped: "), name
    assert "¥11,273" in found["price_bids"].reason and "1 bid" in found["price_bids"].reason


# ---------------------------------------------------------------- criterion 21: the config


def test_rc30b_c21_the_settings_load_as_tuples_with_defaults(tmp_path):
    config = load(tmp_path, ch_data())
    chrome = config.brands["chrome_hearts"]
    assert chrome.category_page_id == MEN
    assert chrome.only_category_ids == (MEN, MENS_FASHION)
    assert chrome.strict_everywhere is True
    assert isinstance(chrome.price_bid_rules, tuple)
    assert [(item.price_above_yen, item.bids_above) for item in chrome.price_bid_rules] == list(RULES)
    rick = config.brands["rick_owens"]
    assert (rick.category_page_id, rick.only_category_ids, rick.price_bid_rules, rick.strict_everywhere) == (
        None, (), (), False
    )


@pytest.mark.parametrize("ch", [
    ch_brand(category_page_id=None, price_bid_rules=None),
    ch_brand(category_page_id=None, only_category_ids=None),
    ch_brand(price_bid_rules=None, min_price_yen=8000),
    ch_brand(price_bid_rules=[rule(0, 0)]),
    ch_brand(price_bid_rules=[rule(10000, 0), rule(10000, 5)]),
], ids=["categories-only", "rules-only", "min-price-without-rules", "zeros", "same-price-other-bids"])
def test_rc30b_c21_these_are_allowed(tmp_path, ch):
    assert load(tmp_path, ch_data(ch)).brands["chrome_hearts"].strict_everywhere is True


BAD_BRANDS = {
    "min-price-and-rules": ch_brand(min_price_yen=8000),
    "repeated-rule": ch_brand(price_bid_rules=[rule(10000, 5), rule(10000, 5)]),
    "page-not-in-the-ids": ch_brand(only_category_ids=[MENS_FASHION]),
    "page-without-ids": ch_brand(only_category_ids=None),
    "strict-with-nothing-to-be-strict-about": ch_brand(
        category_page_id=None, only_category_ids=None, price_bid_rules=None
    ),
    "negative-price": ch_brand(price_bid_rules=[rule(-1, 0)]),
    "negative-bids": ch_brand(price_bid_rules=[rule(10000, -1)]),
    "price-as-text": ch_brand(price_bid_rules=[rule("10000", 0)]),
    "bids-as-bool": ch_brand(price_bid_rules=[rule(10000, True)]),
    "price-as-float": ch_brand(price_bid_rules=[rule(10000.5, 0)]),
    "no-bids": ch_brand(price_bid_rules=[{"price_above_yen": 10000}]),
    "no-price": ch_brand(price_bid_rules=[{"bids_above": 0}]),
    "unknown-rule-key": ch_brand(price_bid_rules=[{**rule(10000, 0), "bids_below": 5}]),
    "page-as-text": ch_brand(category_page_id=str(MEN)),
    "ids-as-text": ch_brand(only_category_ids=[str(MEN), MEN]),
    "strict-as-text": ch_brand(strict_everywhere="true"),
}


@pytest.mark.parametrize("name", list(BAD_BRANDS))
def test_rc30b_c21_these_are_rejected(tmp_path, name):
    from watch.config import WatchConfigError

    # the control: without it, a loader that does not know these settings at all would pass this test
    load(tmp_path, ch_data())
    with pytest.raises(WatchConfigError, match="chrome_hearts"):
        load(tmp_path, ch_data(BAD_BRANDS[name]))


def test_rc30b_c21_only_one_brand_may_be_strict(tmp_path):
    from watch.config import WatchConfigError

    rules = {"price_bid_rules": [rule(1, 0)]}
    load(tmp_path, ch_data(rick=rules))
    with pytest.raises(WatchConfigError, match="strict_everywhere"):
        load(tmp_path, ch_data(rick={**rules, "strict_everywhere": True}))


# ---------------------------------------------------------------- whole runs


def record(auction_id, *, bids=2, price=20000, path=None, tag=None, seller_id=None, title=None):
    fields = {}
    if path is not None:
        fields["categoryPath"] = path
    if tag is not None:
        fields["brandId"] = int(tag)
    if seller_id is not None:
        fields["seller"] = {"userId": seller_id}
    return with_bids_record(auction_id, bids, price, title=title or f"Chrome Hearts {auction_id}", **fields)


@pytest.fixture
def run_env(monkeypatch, tmp_path):
    """Runs the real watch_run.main with Yahoo, the photos, and send_email replaced.

    env.pages maps "category", a brand ID (its Fashion brand page), or a search text to records.
    """
    import db
    import watch.yahoo_source as source
    import watch_run

    ticks = itertools.count()
    monkeypatch.setattr(watch_run, "_utc_now", lambda: NOW + timedelta(seconds=next(ticks)))
    monkeypatch.setattr(source, "PAGE_PAUSE_SECONDS", 0)
    monkeypatch.delenv("RAINCHECK_DRY_RUN", raising=False)
    pages, calls, down = {}, [], []

    def fetch_page(url):
        calls.append(url)
        parts = urlsplit(url)
        query = parse_qs(parts.query)
        if "p" in query:
            key = query["p"][0]
        elif is_fashion_brand_page(url):
            key = query["brand_id"][0]
        else:
            key = "category"
        if key in down:
            raise requests.HTTPError("503 Error")
        return make_page(sorted(pages.get(key, []), key=lambda item: -item["bidCount"]))

    monkeypatch.setattr(source, "fetch_page", fetch_page)
    sender = patch_sender(monkeypatch, Sender())
    patch_photos(monkeypatch, PhotoFactory())
    with contextlib.redirect_stdout(io.StringIO()):
        db.init_db()

    class Env:
        def install(self, data):
            install_test_config(monkeypatch, tmp_path, render_toml(data))

    env = Env()
    env.pages, env.calls, env.down, env.sender, env.run = pages, calls, down, sender, watch_run.main
    env.db = Path(db.get_db_path())
    return env


ALL_BRANDS = ["--all-brands", "--email"]
ONLY_CH = ["--yahoo-brand-id", CH, "--email"]
RICK_SEARCH = "rick owens"


def run_config():
    return ch_data(rick={"name_searches": [RICK_SEARCH]}, trusted=True)


def run_pages():
    """Chrome Hearts: 3 pass (one on trust), 1 outside the categories, 2 fail the price rule.

    Rick Owens: its own listing and a fitting Chrome Hearts one pass, a cheap Chrome Hearts one does not.
    """
    return {
        "category": [
            record("typea", bids=37, price=681000, path=MEN_PATH),
            record("typeb", bids=6, price=12000, path=MEN_OTHER_PATH),
            record("cheap", bids=3, price=20000, path=MEN_PATH),
        ],
        "クロムハーツ": [
            record("small", price=50000, path=SMALL_GOODS_PATH, tag=CH),
            record("limit", bids=1, price=35000, path=MENS_FASHION_PATH),
            record("trust", bids=1, price=11273, path=JEWELRY_PATH, seller_id=TRUSTED),
        ],
        "chrome hearts": [record("small", price=50000, path=SMALL_GOODS_PATH, tag=CH)],
        RICK: [record("rickok", path=MENS_FASHION_PATH, title="Rick Owens coat")],
        RICK_SEARCH: [
            record("collab", bids=1, price=20000, path=MENS_FASHION_PATH, tag=CH, title="Rick Owens x CH one"),
            record("collok", bids=1, price=36000, path=MENS_FASHION_PATH, tag=CH, title="Rick Owens x CH two"),
        ],
    }


def test_rc30b_c14_a_run_reads_the_category_page_and_not_the_fashion_brand_page(run_env):
    run_env.install(run_config())
    run_env.pages.update(run_pages())
    assert run_env.run(ONLY_CH) == 0
    assert run_env.calls[0] == CATEGORY_PAGE.format(start=1)
    assert not any(is_fashion_brand_page(url) for url in run_env.calls)
    assert len(run_env.calls) == 3


def test_rc30b_c19_a_run_emails_and_stores_only_what_passes(run_env):
    run_env.install(run_config())
    run_env.pages.update(run_pages())
    assert run_env.run(ALL_BRANDS) == 0
    (sent,) = run_env.sender.calls
    assert emailed_ids(sent) == ["collok", "rickok", "trust", "typea", "typeb"]
    rows = db_rows(run_env.db, "SELECT auction_id, gate, passed, error, reason FROM watch_gate_results")
    stored = {(auction_id, gate): (passed, error, reason) for auction_id, gate, passed, error, reason in rows}
    assert stored["small", "category_match"] == (0, 0, "outside the watched categories")
    assert stored["cheap", "price_bids"][:2] == (0, 0)
    assert stored["collab", "strict_brand"][:2] == (0, 0)
    assert stored["collab", "strict_brand"][2].startswith(STRICT_PREFIX)
    assert stored["rickok", "strict_brand"] == (1, 0, NOT_STRICT)
    assert stored["trust", "price_bids"][2].startswith("trusted seller, skipped: ")
    assert all(len(reason) <= 80 for _, _, reason in stored.values())


def test_rc30b_c19_category_and_price_removals_get_no_card_on_the_review_page(run_env):
    import watch.review_page as review_page

    run_env.install(run_config())
    run_env.pages.update(run_pages())
    assert run_env.run(ONLY_CH) == 0
    (path,) = Path(review_page.REVIEW_DIR).glob(f"*-{CH}.html")
    assert parse_review_page(path.read_text(encoding="utf-8")).cards == []


def test_rc30b_c14_a_failed_category_page_fails_only_that_brand(run_env):
    run_env.install(run_config())
    run_env.pages.update(run_pages())
    run_env.down.append("category")
    assert run_env.run(ALL_BRANDS) == 3
    (sent,) = run_env.sender.calls
    assert f"{CH_NAME} could not be checked today." in sent.text
    assert emailed_ids(sent) == ["collok", "rickok"]


# ---------------------------------------------------------------- criterion 22: the footer


OUTSIDE, PRICE_RULE, AS_STRICT = "outside its categories", "failed the price and bid rule", "removed as Chrome Hearts"


def assert_count(line, count, words):
    assert re.search(rf"(?<![\d,]){count} {words}", line), line


def test_rc30b_c22_the_daily_footer_counts_each_removal_on_its_brands_line(run_env):
    run_env.install(run_config())
    run_env.pages.update(run_pages())
    assert run_env.run(ALL_BRANDS) == 0
    (sent,) = run_env.sender.calls
    chrome = brand_footer(sent, CH_NAME)
    assert_count(chrome, 1, OUTSIDE)
    assert_count(chrome, 2, PRICE_RULE)
    assert_count(chrome, 1, "passed as a trusted seller")
    assert "Passed: 3," in chrome and AS_STRICT not in chrome
    rick = brand_footer(sent, "Rick Owens")
    assert_count(rick, 1, AS_STRICT)
    assert OUTSIDE not in rick and PRICE_RULE not in rick
    assert "Passed: 2," in rick
    page_text = html_facts(sent.html).text
    assert chrome in page_text and rick in page_text


def test_rc30b_c22_the_one_brand_footer_counts_each_removal(run_env):
    run_env.install(run_config())
    run_env.pages.update(run_pages())
    assert run_env.run(ONLY_CH) == 0
    (sent,) = run_env.sender.calls
    text = footer(sent)
    assert_count(text, 1, OUTSIDE)
    assert_count(text, 2, PRICE_RULE)
    assert AS_STRICT not in text


def test_rc30b_c22_the_one_brand_footer_of_another_brand_counts_the_strict_removals(run_env):
    run_env.install(run_config())
    run_env.pages.update(run_pages())
    assert run_env.run(["--yahoo-brand-id", RICK, "--email"]) == 0
    (sent,) = run_env.sender.calls
    assert_count(footer(sent), 1, AS_STRICT)


@pytest.mark.parametrize("argv", [ALL_BRANDS, ONLY_CH], ids=["daily", "one"])
def test_rc30b_c22_a_brands_own_counts_are_shown_at_zero_and_the_strict_count_is_not(run_env, argv):
    run_env.install(run_config())
    run_env.pages.update({"category": run_pages()["category"][:1], RICK: run_pages()[RICK]})
    assert run_env.run(argv) == 0
    (sent,) = run_env.sender.calls
    assert_count(footer(sent), 0, OUTSIDE)
    assert_count(footer(sent), 0, PRICE_RULE)
    assert AS_STRICT not in footer(sent)


def test_rc30b_c22_a_brand_with_only_one_of_the_settings_shows_only_that_count(run_env):
    run_env.install(ch_data(ch_brand(price_bid_rules=None)))
    run_env.pages.update({"category": run_pages()["category"][:1]})
    assert run_env.run(ONLY_CH) == 0
    (sent,) = run_env.sender.calls
    assert_count(footer(sent), 0, OUTSIDE)
    assert PRICE_RULE not in footer(sent)


@pytest.mark.parametrize("inner", ["PriceBidsGate", "CategoryMatchGate"])
def test_rc30b_c22_a_gate_error_is_never_counted_as_a_removal(run_env, monkeypatch, inner):
    run_env.install(run_config())
    run_env.pages.update({
        "category": [record("cheap", price=20000, path=MEN_PATH)],
        RICK_SEARCH: [run_pages()[RICK_SEARCH][0]],
    })
    break_gate(monkeypatch, inner)
    run_env.run(ALL_BRANDS)
    (sent,) = run_env.sender.calls
    chrome, rick = brand_footer(sent, CH_NAME), brand_footer(sent, "Rick Owens")
    assert_count(chrome, 0, OUTSIDE)
    assert_count(chrome, 0 if inner == "PriceBidsGate" else 1, PRICE_RULE)
    assert "1 gate errors" in chrome and "1 gate errors" in rick
    assert AS_STRICT not in rick


@pytest.mark.parametrize("has_page, page", [(True, "category page"), (False, "brand page")])
def test_rc30b_c22_the_footer_names_the_page_it_read(run_env, has_page, page):
    data = run_config()
    if not has_page:
        del data["brands"]["chrome_hearts"]["category_page_id"]
    run_env.install(data)
    fitting = [record("typea", bids=37, price=681000, path=MEN_PATH, tag=CH)]
    run_env.pages.update({"category": fitting, CH: fitting})
    assert run_env.run(ALL_BRANDS) == 0
    assert run_env.run(ONLY_CH) == 0
    daily, one = run_env.sender.calls
    assert f"Chrome Hearts: 1 listing read from the {page} and 2 name searches, 1 with bids." in footer(daily)
    assert f"Yahoo {page} and 2 name searches: 1 listing read, 0 with no bids, 1 with bids." in footer(one)


def test_rc30b_c22_a_store_only_the_strict_brand_trusts_is_not_counted_as_the_other_brands(run_env):
    run_env.install(run_config())
    ring = record("ring", bids=1, price=900, path=JEWELRY_PATH, tag=CH, seller_id=TRUSTED, title="Rick Owens x CH")
    run_env.pages.update({"クロムハーツ": [ring], RICK_SEARCH: [ring]})
    assert run_env.run(ALL_BRANDS) == 0
    (sent,) = run_env.sender.calls
    assert emailed_ids(sent) == ["ring"]  # both brands find it, and it has one row
    assert "Rick Owens, Chrome Hearts" in sent.text
    assert "trusted" not in brand_footer(sent, "Rick Owens")
    assert_count(brand_footer(sent, CH_NAME), 1, "passed as a trusted seller")
    reasons = db_rows(run_env.db, "SELECT reason FROM watch_gate_results WHERE gate = 'strict_brand'")
    assert len(reasons) == 1 and reasons[0][0].startswith("Chrome Hearts trusted seller, skipped: ")


# ---------------------------------------------------------------- criterion 23: nothing changes without them


@pytest.mark.parametrize("written", [False, True], ids=["absent", "written-empty"])
def test_rc30b_c23_without_the_new_settings_the_page_email_funnel_and_gates_are_unchanged(run_env, capsys, written):
    data = config_data()
    if written:
        data["brands"]["rick_owens"].update(only_category_ids=[], price_bid_rules=[], strict_everywhere=False)
    run_env.install(data)
    run_env.pages[RICK] = [
        record("a1", title="Chrome Hearts a1", tag=CH, path=MEN_PATH),
        record("a2", title="title 風 a2"),
    ]
    assert run_env.run(ALL_BRANDS) == 0
    assert len(run_env.calls) == 1 and is_fashion_brand_page(run_env.calls[0])
    (sent,) = run_env.sender.calls
    assert footer(sent).splitlines() == [
        "Rick Owens: 2 listings read, 2 with bids. Removed: 0 women's, 1 negative keyword. Passed: 1, 0 emailed before."
    ]
    funnel = next(line for line in capsys.readouterr().out.splitlines() if line.startswith("funnel brand="))
    assert funnel == (
        "funnel brand=103538 pages=1 records=2 parsed=2 invalid=0 duplicate=0 zero_bids=0 with_bids=2 "
        "gate.not_womens.pass=2 gate.not_womens.fail=0 gate.negative_keywords.pass=1 gate.negative_keywords.fail=1 gate.item_type.pass=2 gate.item_type.fail=0 "
        "errors=0 unacked_review_failures=0 survivors=1 page_cap_reached=no run=1"
    )
    assert db_rows(
        run_env.db, "SELECT auction_id, gate, passed, reason FROM watch_gate_results ORDER BY auction_id, gate"
    ) == [
        ("a1", "item_type", 1, "unsure (no clue)"),
        ("a1", "negative_keywords", 1, "no negative keyword"),
        ("a1", "not_womens", 1, "not a women's category"),
        ("a2", "item_type", 1, "unsure (no clue)"),
        ("a2", "negative_keywords", 0, "negative keyword 風"),
        ("a2", "not_womens", 1, "no category data"),
    ]


# ---------------------------------------------------------------- the brand check reads the same page


@pytest.mark.parametrize("has_page", [True, False], ids=["category-page", "brand-page"])
def test_rc30b_c14_the_brand_check_reads_the_page_the_brand_has(monkeypatch, tmp_path, capsys, has_page):
    import brand_check

    data = ch_data() if has_page else ch_data(ch_brand(category_page_id=None))
    install_test_config(monkeypatch, tmp_path, render_toml(data))
    calls = []

    class Response:
        status_code = 200
        content = make_page([record("c1", path=MEN_PATH)]).encode("utf-8")

    def get(url, *, timeout):
        assert timeout > 0
        calls.append(url)
        return Response()

    monkeypatch.setattr(brand_check.requests, "get", get)
    monkeypatch.setattr(brand_check.time, "sleep", lambda _: None)
    monkeypatch.setattr(brand_check, "_now", lambda: datetime.datetime(2026, 12, 23, 9, 0))
    assert brand_check.main([CH]) == 0
    if has_page:
        assert calls == [CATEGORY_PAGE.format(start=1)]
    else:
        assert len(calls) == 1 and is_fashion_brand_page(calls[0])


def test_rc30b_c14_the_brand_check_reads_the_next_category_page(monkeypatch, tmp_path):
    import brand_check

    install_test_config(monkeypatch, tmp_path, render_toml(ch_data()))
    records = [record(f"c{n:03d}", path=MEN_PATH) for n in range(150)]
    calls = []

    def get(url, *, timeout):
        calls.append(url)
        start = int(parse_qs(urlsplit(url).query)["b"][0])

        class Response:
            status_code = 200
            content = make_page(records[start - 1:start + 99], total=150).encode("utf-8")

        return Response()

    monkeypatch.setattr(brand_check.requests, "get", get)
    monkeypatch.setattr(brand_check.time, "sleep", lambda _: None)
    monkeypatch.setattr(brand_check, "_now", lambda: datetime.datetime(2026, 12, 23, 9, 0))
    assert brand_check.main([CH]) == 0
    assert calls == [CATEGORY_PAGE.format(start=1), CATEGORY_PAGE.format(start=101)]
