"""RC-35a criteria 3 to 6: the sale facts of an auction page, and the one rule for the outcome.

Every page is made up, and `requests.get` is a fake.
"""
from datetime import datetime, timezone

import pytest
import requests

from rc34b_helpers import AUCTION
from rc34d2_helpers import Response
from rc35a_helpers import SOLD_AT, closed, no_buyer, page, sale_fields, seller_id, sold_page

ONE = seller_id(1)


def read(monkeypatch, sale, **fields):
    """The page of an auction with these sale fields, as fetch_auction_page returns it."""
    from watch.yahoo_source import fetch_auction_page

    answer = page(ONE, auction_id="a1", sale=sale, **fields)
    asked = []
    monkeypatch.setattr(requests, "get", lambda url, **kwargs: asked.append(url) or Response(200, answer))
    found = fetch_auction_page(AUCTION + "a1", "a1", ONE)
    assert asked == [AUCTION + "a1"]
    return found


def facts(monkeypatch, sale):
    found = read(monkeypatch, sale)
    assert found.sale is not None, "the sale facts were refused"
    return found.sale


def outcome(monkeypatch, sale):
    from watch import website

    return website.sale_outcome(facts(monkeypatch, sale))


# ---------------------------------------------------------------- criterion 3


@pytest.mark.parametrize("changes, price", [
    ({}, 100650), ({"taxinPrice": None}, 91500), ({"taxinPrice": ...}, 91500), ({"taxinPrice": 91500}, 91500),
    ({"price": 1, "taxinPrice": None}, 1),
], ids=["with-tax", "null", "missing", "equal", "one-yen"])
def test_rc35a_c03_the_price_is_the_one_with_tax_when_the_page_has_one(monkeypatch, changes, price):
    sale = facts(monkeypatch, closed(**changes))
    assert (sale.is_open, sale.has_buyer, sale.price_yen, sale.bid_count) == (False, True, price, 2)
    assert sale.end_time == SOLD_AT
    assert sale.end_time.utcoffset() is not None


# ---------------------------------------------------------------- criteria 4 to 6: unusable pages


def refused(monkeypatch, sale):
    found = read(monkeypatch, sale)
    assert found.sale is None
    # the page itself was read: its seller is still there, so it is the sale facts that were refused
    assert found.seller is not None


@pytest.mark.parametrize("taxin", ["100650", 0, True, 90000, -100650, 100650.5, []],
                         ids=["text", "zero", "true", "below-price", "negative", "fraction", "list"])
def test_rc35a_c04_a_wrong_price_with_tax_makes_the_page_unusable(monkeypatch, taxin):
    refused(monkeypatch, closed(taxinPrice=taxin))


WRONG_STATUS = {
    "missing": ..., "null": None, "inspected": "inspected", "capital": "Closed", "upper": "CLOSED",
    "space": "closed ", "number": 1, "list": ["closed"], "object": {"name": "closed"}, "true": True,
}


@pytest.mark.parametrize("status", WRONG_STATUS.values(), ids=WRONG_STATUS.keys())
def test_rc35a_c05_a_status_that_is_missing_or_unknown_makes_the_page_unusable(monkeypatch, status):
    refused(monkeypatch, closed(status=status))


WRONG_BIDDERS = {
    "missing": ..., "null": None, "text": "example", "list": [], "number": 1, "empty-object": {},
    "no-list": {"totalHighestBidders": 1}, "bidder-null": {"bidder": None}, "bidder-object": {"bidder": {}},
    "bidder-text": {"bidder": "example"}, "bidder-number": {"bidder": 1},
    "null-entry": {"bidder": [None]}, "text-entry": {"bidder": ["example"]},
    "one-entry-wrong": {"bidder": [{"displayName": "made-up"}, None]},
}


@pytest.mark.parametrize("bidders", WRONG_BIDDERS.values(), ids=WRONG_BIDDERS.keys())
def test_rc35a_c05_a_closed_page_without_a_list_of_bidders_is_unusable(monkeypatch, bidders):
    refused(monkeypatch, closed(highestBidders=bidders))


@pytest.mark.parametrize("bids", [1, 2])
def test_rc35a_c05_bids_without_a_listed_bidder_contradict_each_other_and_are_unusable(monkeypatch, bids):
    refused(monkeypatch, no_buyer(bids=bids))


@pytest.mark.parametrize("bids", [..., None, 0, -1, 1.5, "2", True],
                         ids=["missing", "null", "zero", "negative", "fraction", "text", "true"])
def test_rc35a_c05_a_buyer_without_a_proper_bid_count_makes_the_page_unusable(monkeypatch, bids):
    refused(monkeypatch, closed(bids=bids))


@pytest.mark.parametrize("price", [..., None, 0, -1, 91500.5, "91500", True],
                         ids=["missing", "null", "zero", "negative", "fraction", "text", "true"])
def test_rc35a_c06_a_buyer_without_a_proper_price_makes_the_page_unusable(monkeypatch, price):
    refused(monkeypatch, closed(price=price, taxinPrice=None))


WRONG_END = {
    "missing": ..., "null": None, "no-zone": "2026-11-28T18:07:28", "date": "2026-11-28", "words": "tomorrow",
    "empty": "", "number": 1795856848,
}


@pytest.mark.parametrize("end", WRONG_END.values(), ids=WRONG_END.keys())
def test_rc35a_c06_a_buyer_without_an_end_time_with_a_zone_makes_the_page_unusable(monkeypatch, end):
    refused(monkeypatch, closed(endTime=end))


BARE = {"price": ..., "taxinPrice": ..., "bids": ..., "endTime": ...}


@pytest.mark.parametrize("sale, is_open", [
    (no_buyer(**BARE), False),
    (sale_fields(status="open", highestBidders=..., **BARE), True),
    (sale_fields(status="cancelled", highestBidders=..., **BARE), False),
    (no_buyer(price="x", taxinPrice="y", bids=0, endTime="z"), False),
], ids=["closed-no-buyer", "open-bare", "cancelled-bare", "closed-no-buyer-wrong-values"])
def test_rc35a_c06_without_a_buyer_a_page_needs_only_its_status(monkeypatch, sale, is_open):
    found = facts(monkeypatch, sale)
    assert (found.is_open, found.has_buyer) == (is_open, False)


# ---------------------------------------------------------------- the rule (criteria 7 to 11)


@pytest.mark.parametrize("sale, expected", [
    (closed(), "sold"),
    (closed(bids=1, taxinPrice=None), "sold"),
    (no_buyer(), "not_sold"),
    (sale_fields(status="cancelled"), "not_sold"),
    (closed(status="cancelled"), "not_sold"),
    (no_buyer(status="cancelled"), "not_sold"),
    (sale_fields(), "open"),  # an open auction has a highest bidder too
    (no_buyer(status="open"), "open"),
], ids=["sold", "one-bid", "no-buyer", "cancelled", "cancelled-with-bidder", "cancelled-no-bidder", "open-with-bidder",
        "open-no-bidder"])
def test_rc35a_c10_only_a_closed_page_with_a_highest_bidder_is_a_sale(monkeypatch, sale, expected):
    assert outcome(monkeypatch, sale) == expected


def test_rc35a_c12_a_page_about_another_auction_is_refused(monkeypatch):
    from watch.yahoo_source import SellerPageError, fetch_auction_page

    answer = sold_page(1, auction_id="made-up-other")
    monkeypatch.setattr(requests, "get", lambda url, **kwargs: Response(200, answer))
    with pytest.raises(SellerPageError):
        fetch_auction_page(AUCTION + "a1", "a1", ONE)
