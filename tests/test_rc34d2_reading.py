"""RC-34d2 criteria 23 to 25 and 27: yahoo_source.fetch_auction_page(url, auction_id, seller_id) (RC-34e2).

The seller's facts are under `.seller`, which is None for a page of this auction without usable ones.
"""
import pytest
import requests

from rc34b_helpers import AUCTION
from rc34d2_helpers import ANY_AUCTION, NAME, Response, auction_page, next_data_page, seller_id

ONE = seller_id(1)
URL = AUCTION + "a1"


@pytest.fixture
def yahoo(monkeypatch):
    """What requests.get answers; `calls` holds (url, keyword arguments)."""

    class Fake:
        answer = auction_page(ONE)
        calls = []

        def __call__(self, url, **kwargs):
            self.calls.append((url, kwargs))
            if isinstance(self.answer, BaseException):
                raise self.answer
            if isinstance(self.answer, str):
                return Response(200, self.answer.replace(ANY_AUCTION, "a1"))
            return self.answer

    fake = Fake()
    fake.calls = []
    monkeypatch.setattr(requests, "get", fake)
    return fake


def fetch_page():
    from watch.yahoo_source import fetch_auction_page

    return fetch_auction_page(URL, "a1", ONE)


def fetch():
    """The seller's details of a page that has them."""
    return fetch_page().seller


def page_error():
    from watch.yahoo_source import SellerPageError

    return SellerPageError


def test_rc34d_c23_the_review_count_is_good_plus_bad_whatever_summary_and_all_point_say(yahoo):
    details = fetch()
    assert (details.name, details.review_count) == (NAME, 1250)


def test_rc34d_c23_a_seller_with_no_reviews_has_a_count_of_0(yahoo):
    yahoo.answer = auction_page(ONE, good=0, bad=0)
    assert fetch().review_count == 0


def test_rc34d_c25_one_request_with_a_30_second_timeout_and_no_redirects(yahoo):
    fetch()
    ((url, kwargs),) = yahoo.calls
    assert url == URL
    assert kwargs["timeout"] == 30 and kwargs["allow_redirects"] is False


def item_page(item):
    return next_data_page({"props": {"pageProps": {"initialState": {"item": {"detail": {"item": item}}}}}})


# pages that cannot be tied to this auction: nothing on them may be used
NOT_THIS_AUCTION = {
    "no-script": "<html><body>made-up</body></html>",
    "empty-page": "",
    "not-json": next_data_page("{broken"),
    "a-list": next_data_page([1]),
    "no-item-path": next_data_page({"props": {"pageProps": {}}}),
    "item-not-an-object": item_page("text"),
    "no-auction-id": item_page({}),
}
# pages of this auction without usable details of the seller
UNUSABLE_SELLER = {
    "seller-not-an-object": item_page({"auctionId": "a1", "seller": "text"}),
    "no-seller": item_page({"auctionId": "a1"}),
    "other-seller": auction_page(seller_id(2)),
    "no-seller-id": auction_page(ONE, aucUserId=...),
    "no-rating": auction_page(ONE, rating=...),
    "rating-is-text": auction_page(ONE, rating="good"),
    "no-ult": auction_page(ONE, rating={"summary": 5}),
    "no-good-point": auction_page(ONE, rating={"ult": {"badPoint": 1}}),
    "no-bad-point": auction_page(ONE, rating={"ult": {"goodPoint": 1}}),
    "negative-good": auction_page(ONE, good=-1),
    "negative-bad": auction_page(ONE, bad=-1),
    "text-point": auction_page(ONE, good="12"),
    "fraction": auction_page(ONE, good=1.5),
    "boolean": auction_page(ONE, bad=True),
    "null-point": auction_page(ONE, good=None),
    "no-name": auction_page(ONE, displayName=...),
    "null-name": auction_page(ONE, name=None),
    "number-name": auction_page(ONE, name=7),
    "empty-name": auction_page(ONE, name=""),
    "only-invisible-name": auction_page(ONE, name=" \u200b\n\u202e \t"),
}


@pytest.mark.parametrize("page", NOT_THIS_AUCTION.values(), ids=NOT_THIS_AUCTION.keys())
def test_rc34d_c24_a_page_that_is_not_this_auctions_is_a_page_to_skip(yahoo, page):
    yahoo.answer = page
    with pytest.raises(page_error()):
        fetch_page()


@pytest.mark.parametrize("page", UNUSABLE_SELLER.values(), ids=UNUSABLE_SELLER.keys())
def test_rc34d_c24_a_page_without_usable_seller_data_gives_no_seller(yahoo, page):
    yahoo.answer = page
    assert fetch() is None


@pytest.mark.parametrize("status", [404, 410])
def test_rc34d_c24_a_gone_page_is_a_page_to_skip(yahoo, status):
    yahoo.answer = Response(status, auction_page(ONE))
    with pytest.raises(page_error()):
        fetch_page()
    assert len(yahoo.calls) == 1


@pytest.mark.parametrize("status", [500, 503, 429, 403, 302, 301, 204])
def test_rc34d_c25_any_other_status_ends_the_lookup_after_one_request(yahoo, status):
    skip = page_error()
    # even with a good page in the body
    yahoo.answer = Response(status, auction_page(ONE), headers={"Location": URL + "x", "Retry-After": "1"})
    with pytest.raises(Exception) as raised:
        fetch()
    assert not isinstance(raised.value, skip)
    assert len(yahoo.calls) == 1


@pytest.mark.parametrize("error", [requests.Timeout("made-up"), requests.ConnectionError("made-up")],
                         ids=["timeout", "connection"])
def test_rc34d_c25_a_timeout_or_lost_connection_passes_through_after_one_request(yahoo, error):
    skip = page_error()
    yahoo.answer = error
    with pytest.raises(type(error)) as raised:
        fetch()
    assert not isinstance(raised.value, skip)
    assert len(yahoo.calls) == 1


@pytest.mark.parametrize("raw, stored", [
    ("example\nuser", "example user"),
    ("example\r\n\tuser", "example user"),
    ("example\u2028\u2029user", "example user"),
    ("a\x00b", "a b"),
    ("exam\u202eple\u200b_user\u200d\ufeff\u200f", "example_user"),
    ("example\ud800_\ue000user\u0378", "example_user"),
    ("   example    user   ", "example user"),
    (" \u200b example_user_01 \n", NAME),
    ("古着の店", "古着の店"),
    ("x" * 500, "x" * 100),
    ("y" * 100, "y" * 100),
], ids=["line-break", "crlf-tab", "separators", "nul", "direction-and-zero-width", "surrogate-private-unassigned",
        "spaces", "trimmed", "japanese", "500-characters", "100-characters"])
def test_rc34d_c27_the_username_is_cleaned(yahoo, raw, stored):
    yahoo.answer = auction_page(ONE, name=raw)
    assert fetch().name == stored
