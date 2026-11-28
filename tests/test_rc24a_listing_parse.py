"""RC-24a Yahoo record/page parsing contracts (criteria 1-2, 5-17, 51-56)."""
import json
import logging
import re
from pathlib import Path

import pytest

from rc24_pages import make_page, make_record


FIXTURE = Path(__file__).resolve().parent / "fixtures/rc24/most_bid_rick_owens_2026-11-28.html"


def source():
    import watch.yahoo_source as yahoo_source

    return yahoo_source


def valid_listing_kwargs_for_error():
    from watch.listing import Category

    return {
        "auction_id": "a1", "url": "https://auctions.yahoo.co.jp/jp/auction/a1",
        "title": "Rick Owens test", "bid_count": 3, "price_yen": 1000,
        "buy_now_price_yen": None, "is_fixed_price": None, "is_fleamarket": False,
        "end_time": None, "image_url": None, "category": Category(id=1, name="Shoes"),
        "category_path": (Category(id=0, name="Root"),), "seller_id": None,
        "seller_type": None, "watch_count": None,
    }


def records_parent(payload):
    return payload["props"]["pageProps"]["initialState"]["search"]["items"]["listing"]


def test_rc24a_c1_fixture_has_no_seller_personal_data():
    raw = FIXTURE.read_text(encoding="utf-8")
    payload = json.loads(re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', raw, re.S).group(1))
    assert '"userId"' not in raw
    listing_parent = records_parent(payload)
    assert listing_parent["setCookies"] == []
    assert all(not item.get("setCookies") for item in _walk(payload) if isinstance(item, dict) and "setCookies" in item)
    assert all("seller" not in item and "prefectureCode" not in item for item in listing_parent["items"])


def _walk(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child)


def test_rc24a_c2_fixture_contains_expected_listing_count_and_total():
    payload = json.loads(re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', FIXTURE.read_text(), re.S).group(1))
    listing_parent = records_parent(payload)
    assert len(listing_parent["items"]) == 100
    assert listing_parent["totalResultsAvailable"] == 2524


def test_rc24a_c5_c6_fixture_parses_counts_and_expected_first_listing(caplog):
    from datetime import datetime, timezone
    from watch.listing import Category

    caplog.set_level(logging.WARNING, logger="watch.yahoo_source")
    parsed = source().parse_page(FIXTURE.read_text(encoding="utf-8"))
    assert (len(parsed.listings), parsed.record_count, parsed.invalid_count, parsed.duplicate_count) == (100, 100, 0, 0)
    assert parsed.total_results == 2524
    assert not [record for record in caplog.records if record.levelno >= logging.WARNING]
    first = parsed.listings[0]
    assert first.auction_id == "h1253314322"
    assert first.bid_count == 46 and first.price_yen == 26000
    assert first.buy_now_price_yen is None and first.is_fixed_price is False
    assert first.is_fleamarket is False
    assert first.end_time == datetime(2026, 11, 28, 13, 22, 47, tzinfo=timezone.utc)
    assert first.category == Category(id=2084199089, name="女性用")
    assert len(first.category_path) == 6
    assert first.category_path[0] == Category(id=0, name="オークション")
    assert first.category_path[-1] == Category(id=2084199089, name="女性用")
    assert first.watch_count == 35
    assert first.seller_id is None and first.seller_type is None


def test_rc24a_c7_fixture_uses_correct_auction_urls_and_flea_market_has_zero_bids():
    listings = source().parse_page(FIXTURE.read_text(encoding="utf-8")).listings
    flea = [item for item in listings if item.is_fleamarket]
    assert len(flea) == 29
    assert all(item.url.startswith("https://paypayfleamarket.yahoo.co.jp/item/") for item in flea)
    assert all(item.bid_count == 0 for item in flea)
    assert all(item.url.startswith("https://auctions.yahoo.co.jp/jp/auction/") for item in listings if not item.is_fleamarket)


def test_rc24a_c8_hand_written_seller_is_kept_without_display_name():
    from watch.listing import Listing

    record = make_record(seller={"userId": "testSeller1", "type": "AUC_STORE", "displayName": "********"})
    listing = source().parse_record(record)
    assert listing.seller_id == "testSeller1"
    assert listing.seller_type == "AUC_STORE"
    assert "display_name" not in Listing.model_fields


@pytest.mark.parametrize("record", [
    "text", None, [],
    {"auctionId": "", "title": "x", "price": 1, "bidCount": 1},
    {"auctionId": "１２", "title": "x", "price": 1, "bidCount": 1},
    {"auctionId": "../x", "title": "x", "price": 1, "bidCount": 1},
    {"title": "x", "price": 1, "bidCount": 1},
    {"auctionId": "a1", "price": 1, "bidCount": 1},
    {"auctionId": "a1", "title": " ", "price": 1, "bidCount": 1},
    {"auctionId": "a1", "title": 2, "price": 1, "bidCount": 1},
    {"auctionId": "a1", "title": "\ud800", "price": 1, "bidCount": 1},
    *[make_record(price=value) for value in (0, -5, "100", 1.5, True)],
    {key: value for key, value in make_record().items() if key != "price"},
    *[make_record(bidCount=value) for value in (-1, "3", 2.0, None, True)],
    {key: value for key, value in make_record().items() if key != "bidCount"},
    {"auctionId": "a1", "price": 1, "bidCount": 1},
])
def test_rc24a_c10_parse_record_skips_invalid_required_values(record):
    assert source().parse_record(record) is None


@pytest.mark.parametrize("overrides,field,expected", [
    ({"buyNowPrice": 0}, "buy_now_price_yen", None),
    ({"buyNowPrice": -1}, "buy_now_price_yen", None),
    ({"buyNowPrice": True}, "buy_now_price_yen", None),
    ({"buyNowPrice": "5000"}, "buy_now_price_yen", None),
    ({"isFixedPrice": 1}, "is_fixed_price", None),
    ({"isFixedPrice": "false"}, "is_fixed_price", None),
    ({"isFleamarketItem": 1}, "is_fleamarket", False),
    ({"isFleamarketItem": "true"}, "is_fleamarket", False),
    ({"endTime": "2026-11-28T13:22:47"}, "end_time", None),
    ({"endTime": "bad-time"}, "end_time", None),
    ({"endTime": "9999-12-31T23:59:59-23:59"}, "end_time", None),
    ({"imageUrl": ""}, "image_url", None),
    ({"imageUrl": 4}, "image_url", None),
    ({"category": {"id": True, "name": "x"}}, "category", None),
    ({"category": {"id": 1, "name": " "}}, "category", None),
    ({"categoryPath": "bad"}, "category_path", ()),
    ({"categoryPath": [{"id": 1, "name": "ok"}, {"id": True, "name": "bad"}]}, "category_path", ()),
    ({"seller": "bad"}, "seller_id", None),
    ({"seller": {"userId": " ", "type": "AUC_STORE"}}, "seller_id", None),
    ({"watchCount": -1}, "watch_count", None),
    ({"watchCount": True}, "watch_count", None),
])
def test_rc24a_c11_malformed_optional_values_do_not_drop_listing(overrides, field, expected):
    listing = source().parse_record(make_record(**overrides))
    assert listing is not None
    assert getattr(listing, field) == expected
    if overrides.get("seller") == "bad":
        assert listing.seller_id is None and listing.seller_type is None
    if overrides.get("seller", {}).get("type") if isinstance(overrides.get("seller"), dict) else False:
        assert listing.seller_type == "AUC_STORE"


def test_rc24a_c12_record_title_is_trimmed():
    assert source().parse_record(make_record(title="  Rick Owens  ")).title == "Rick Owens"


@pytest.mark.parametrize("html,fragment,cause", [
    ("", "__NEXT_DATA__", None),
    ("<html></html>", "__NEXT_DATA__", None),
    ('<script id="__NEXT_DATA__">   </script>', "__NEXT_DATA__", None),
    ('<script id="__NEXT_DATA__">{"', "not valid JSON", json.JSONDecodeError),
    ('<script id="__NEXT_DATA__">[]</script>', "", None),
    (make_page([], total=5), "empty", None),
    (make_page([], is_fetching=True), "empty", None),
    (make_page(["text", None, []]), "0 of 3", None),
])
def test_rc24a_c13_page_parser_reports_malformed_or_drifted_pages(html, fragment, cause):
    error_type = source().YahooSourceError
    with pytest.raises(error_type) as error:
        source().parse_page(html)
    if fragment:
        assert fragment in str(error.value)
    if cause:
        assert isinstance(error.value.__cause__, cause)


def test_rc24a_c13_missing_path_key_reports_dotted_path_and_key():
    payload = {"props": {"pageProps": {"initialState": {"search": {"items": {"listing": {}}}}}}}
    html = '<script id="__NEXT_DATA__">' + json.dumps(payload) + "</script>"
    with pytest.raises(source().YahooSourceError) as error:
        source().parse_page(html)
    assert "items" in str(error.value)
    assert "props.pageProps.initialState.search.items.listing.items" in str(error.value)


def test_rc24a_c13_non_list_at_listing_path_is_rejected():
    payload = json.loads(re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', make_page([make_record()]), re.S).group(1))
    records_parent(payload)["items"] = {"not": "a list"}
    html = '<script id="__NEXT_DATA__">' + json.dumps(payload) + "</script>"
    with pytest.raises(source().YahooSourceError):
        source().parse_page(html)


def test_rc24a_c14_empty_zero_result_page_is_empty_without_warning(caplog):
    caplog.set_level(logging.WARNING, logger="watch.yahoo_source")
    parsed = source().parse_page(make_page([], total=0))
    assert (parsed.listings, parsed.record_count, parsed.invalid_count, parsed.duplicate_count) == ((), 0, 0, 0)
    assert parsed.invalid_fields == ()
    assert not [record for record in caplog.records if record.levelno >= logging.WARNING]


def test_rc24a_c13_empty_fetching_page_error_does_not_expose_total_results_value():
    total_sentinel = "SECRET-META-42"
    page = make_page([], total=total_sentinel, is_fetching=True)

    with pytest.raises(source().YahooSourceError) as error:
        source().parse_page(page)

    message = str(error.value)
    assert "reports results" in message
    assert "empty" in message
    assert total_sentinel not in message


def test_rc24a_c15_bid_order_is_checked_among_valid_records_only():
    parsed = source().parse_page(make_page([make_record(auctionId="a", bidCount=5), make_record(auctionId="b", bidCount=3), make_record(auctionId="c", bidCount=3), make_record(auctionId="d", bidCount=0)]))
    assert [item.bid_count for item in parsed.listings] == [5, 3, 3, 0]
    with pytest.raises(source().YahooSourceError, match="not sorted by bid count"):
        source().parse_page(make_page([make_record(auctionId="a", bidCount=3), make_record(bidCount="bad"), make_record(auctionId="b", bidCount=5)]))


def test_rc24a_c16_invalid_and_duplicate_records_count_once_with_exact_warning(caplog):
    caplog.set_level(logging.WARNING, logger="watch.yahoo_source")
    parsed = source().parse_page(make_page([
        make_record(auctionId="a1", bidCount=3), make_record(auctionId="a2", bidCount="3"),
        make_record(auctionId="a3", bidCount=2), make_record(auctionId="a1", bidCount=2),
    ]))
    assert [item.auction_id for item in parsed.listings] == ["a1", "a3"]
    assert (parsed.invalid_count, parsed.duplicate_count) == (1, 1)
    assert parsed.invalid_fields == (("bidCount", 1),)
    assert [r.getMessage() for r in caplog.records] == ["Skipped 2 of 4 Yahoo listing records: 1 invalid, 1 duplicate; invalid fields: bidCount=1"]


def test_rc24a_c17_metadata_sort_drift_warns_but_missing_metadata_does_not(caplog):
    caplog.set_level(logging.WARNING, logger="watch.yahoo_source")
    source().parse_page(make_page([make_record()], sort="-END_TIME"))
    assert len(caplog.records) == 1 and "sort" in caplog.records[0].getMessage().lower()
    caplog.clear()
    source().parse_page(make_page([make_record()], sort=None))
    assert caplog.records == []


def test_rc24a_c51_check_record_reports_sorted_failed_fields_and_parse_alias():
    yahoo = source()
    valid = yahoo.check_record(make_record())
    assert isinstance(valid.listing, yahoo.Listing)
    assert valid.failed_fields == ()
    invalid_records = [
        make_record(bidCount="3", title="   "),
        make_record(auctionId=None, price=0),
        make_record(auctionId="../x", title="", price=True, bidCount=-1,
                    buyNowPrice=0, isFixedPrice=1, isFleamarketItem=1,
                    endTime="bad", imageUrl="", category={"id": True, "name": ""},
                    categoryPath="bad", seller="bad", watchCount=-1),
        "text", None, [],
    ]
    expected = [("bidCount", "title"), ("auctionId", "price"),
                ("auctionId", "bidCount", "price", "title"),
                ("(record)",), ("(record)",), ("(record)",)]
    for record, fields in zip(invalid_records, expected):
        checked = yahoo.check_record(record)
        assert checked.listing is None
        assert checked.failed_fields == fields
        assert yahoo.parse_record(record) == checked.listing


def test_rc24a_c52_skipped_warning_reports_invalid_field_counts_exactly(caplog):
    caplog.set_level(logging.WARNING, logger="watch.yahoo_source")
    parsed = source().parse_page(make_page([
        make_record(auctionId="a1", bidCount=3), make_record(auctionId="a2", bidCount="3"),
        make_record(auctionId="a3", bidCount=-1, title="   "), make_record(auctionId="a4", price=0),
        make_record(auctionId="a1", bidCount=3), "text", make_record(auctionId="a5", bidCount=1),
    ]))
    assert [item.auction_id for item in parsed.listings] == ["a1", "a5"]
    assert (parsed.record_count, parsed.invalid_count, parsed.duplicate_count) == (7, 4, 1)
    assert parsed.invalid_fields == (("bidCount", 2), ("(record)", 1), ("price", 1), ("title", 1))
    assert [r.getMessage() for r in caplog.records] == ["Skipped 5 of 7 Yahoo listing records: 4 invalid, 1 duplicate; invalid fields: bidCount=2, (record)=1, price=1, title=1"]


def test_rc24a_c53_duplicate_only_warning_omits_invalid_fields(caplog):
    caplog.set_level(logging.WARNING, logger="watch.yahoo_source")
    parsed = source().parse_page(make_page([make_record(auctionId="a1", bidCount=2), make_record(auctionId="a2", bidCount=1), make_record(auctionId="a1", bidCount=1)]))
    assert parsed.invalid_fields == ()
    assert [r.getMessage() for r in caplog.records] == ["Skipped 1 of 3 Yahoo listing records: 0 invalid, 1 duplicate"]


def test_rc24a_c54_renamed_required_field_fails_page_with_field_count_and_no_warning(caplog):
    caplog.set_level(logging.WARNING, logger="watch.yahoo_source")
    records = []
    for index in range(3):
        record = make_record(auctionId=f"a{index}")
        record["bids"] = record.pop("bidCount")
        records.append(record)
    with pytest.raises(source().YahooSourceError) as error:
        source().parse_page(make_page(records))
    assert str(error.value) == "Yahoo listing records changed shape: 0 of 3 records were valid; invalid fields: bidCount=3"
    assert caplog.records == []


def test_rc24a_c55_warning_and_error_never_expose_record_values(caplog):
    caplog.set_level(logging.WARNING, logger="watch.yahoo_source")
    sentinel_values = ["secretid99", "secretid98", "SECRET-TITLE-7f3a", "SECRET-TITLE-8b2c", "123456789", "SECRET-STRING-5e1b", "SECRET-KEY-9c2d"]
    bad = make_record(auctionId="secretid99", title="SECRET-TITLE-7f3a", price="123456789")
    no_bid = make_record(auctionId="secretid98", title="SECRET-TITLE-8b2c")
    del no_bid["bidCount"]
    no_bid["SECRET-KEY-9c2d"] = "x"
    records = [make_record(auctionId="a1"), bad, "SECRET-STRING-5e1b", no_bid]
    parsed = source().parse_page(make_page(records))
    assert [r.getMessage() for r in caplog.records] == ["Skipped 3 of 4 Yahoo listing records: 3 invalid, 0 duplicate; invalid fields: (record)=1, bidCount=1, price=1"]
    assert all(value not in caplog.text for value in sentinel_values)
    caplog.clear()
    with pytest.raises(source().YahooSourceError) as error:
        source().parse_page(make_page(records[1:]))
    assert all(value not in str(error.value) for value in sentinel_values)


def test_rc24a_c56_failed_field_names_sanitizes_unknown_deduplicates_and_prefixes():
    import pydantic
    from watch.listing import Listing

    class Tiny(pydantic.BaseModel):
        value: int

    with pytest.raises(pydantic.ValidationError) as unknown:
        Tiny(value="secret-input")
    assert source().failed_field_names(unknown.value, frozenset()) == ("(other)",)
    with pytest.raises(pydantic.ValidationError) as listing_error:
        kwargs = valid_listing_kwargs_for_error()
        kwargs["bid_count"] = "3"
        Listing(**kwargs)
    names = frozenset(Listing.model_fields)
    assert source().failed_field_names(listing_error.value, names, prefix="Listing.") == ("Listing.bid_count",)
    duplicate_entries = pydantic.ValidationError.from_exception_data("Tiny", [
        {"type": "int_type", "loc": ("value",), "input": "x"},
        {"type": "int_type", "loc": ("value",), "input": "y"},
    ])
    assert source().failed_field_names(duplicate_entries, frozenset({"value"})) == ("value",)
