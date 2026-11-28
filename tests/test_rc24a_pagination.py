"""RC-24a URL, HTTP boundary, and pagination contracts (criteria 3-4, 18-27)."""
import logging

import pytest
import requests

from rc24_pages import make_page, make_record


FIXTURE = "tests/fixtures/rc24/most_bid_rick_owens_2026-11-28.html"
EXPECTED = "https://auctions.yahoo.co.jp/category/list/23000?fixed=0&auccat=23000&b=1&is_postage_mode=1&n=100&select=3&mode=3&nockie=1&brand_id=103538"


def yahoo():
    import watch.yahoo_source as module

    return module


def test_rc24a_c3_url_builder_uses_exact_most_bid_url_and_start_offset():
    assert yahoo().build_most_bid_url("103538") == EXPECTED
    assert yahoo().build_most_bid_url("103538", 101) == EXPECTED.replace("b=1&", "b=101&", 1)


@pytest.mark.parametrize("brand_id", ["", "12a", "1&x=2", "１２", None, 103538])
def test_rc24a_c4_url_builder_rejects_unsafe_brand_ids(brand_id):
    with pytest.raises(ValueError):
        yahoo().build_most_bid_url(brand_id)


@pytest.mark.parametrize("start", [0, -1, True, 1.0])
def test_rc24a_c4_url_builder_rejects_invalid_start_offsets(start):
    with pytest.raises(ValueError):
        yahoo().build_most_bid_url("103538", start)


class Response:
    def __init__(self, body=b"ok", status=200):
        self.content = body
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")


def test_rc24a_c18_fetch_page_uses_retry_boundary_timeout_and_decode_replacement(monkeypatch):
    calls = []
    response = Response(b"hello \xff world")
    def request_with_retry(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return response
    monkeypatch.setattr(yahoo().http_retry, "request_with_retry", request_with_retry)
    assert yahoo().fetch_page("https://example.test/page") == "hello \ufffd world"
    assert calls == [("GET", "https://example.test/page", {"timeout": 30})]


def test_rc24a_c19_fetch_page_raises_http_error_and_propagates_transport_errors(monkeypatch):
    monkeypatch.setattr(yahoo().http_retry, "request_with_retry", lambda *a, **k: Response(status=503))
    with pytest.raises(requests.HTTPError):
        yahoo().fetch_page("https://example.test/page")
    for failure in (requests.ConnectionError("offline"), requests.Timeout("slow")):
        def raise_failure(*args, error=failure, **kwargs):
            raise error
        monkeypatch.setattr(yahoo().http_retry, "request_with_retry", raise_failure)
        with pytest.raises(type(failure)) as raised:
            yahoo().fetch_page("https://example.test/page")
        assert raised.value is failure


def test_rc24a_c20_fixture_zero_bid_record_stops_after_first_page(monkeypatch):
    from pathlib import Path
    fixture = Path(__file__).resolve().parent / "fixtures/rc24/most_bid_rick_owens_2026-11-28.html"
    calls, sleeps = [], []
    monkeypatch.setattr(yahoo(), "fetch_page", lambda url: calls.append(url) or fixture.read_text())
    result = yahoo().fetch_most_bid_listings("103538", sleep=sleeps.append)
    assert len(calls) == 1
    assert len(result.listings) == 100 and result.pages_fetched == 1
    assert result.page_cap_reached is False
    assert sleeps == []


def test_rc24a_c21_full_pages_advance_offsets_and_pause_between_fetches(monkeypatch):
    pages = {
        EXPECTED: make_page([make_record(auctionId=f"p1a{i}", bidCount=1) for i in range(100)], total=300),
        EXPECTED.replace("b=1&", "b=101&", 1): make_page([make_record(auctionId=f"p2a{i}", bidCount=1) for i in range(100)], total=300),
        EXPECTED.replace("b=1&", "b=201&", 1): make_page([make_record(auctionId="last", bidCount=0)], total=300),
    }
    calls, sleeps = [], []
    def fetch(url):
        calls.append(url)
        return pages[url]
    monkeypatch.setattr(yahoo(), "fetch_page", fetch)
    result = yahoo().fetch_most_bid_listings("103538", sleep=sleeps.append)
    assert calls == list(pages)
    assert sleeps == [1.0, 1.0]
    assert result.pages_fetched == 3


def test_rc24a_c22_short_page_stops_even_if_all_listings_have_bids(monkeypatch):
    calls = []
    monkeypatch.setattr(yahoo(), "fetch_page", lambda url: calls.append(url) or make_page([make_record(auctionId=f"a{i}") for i in range(40)], total=300))
    result = yahoo().fetch_most_bid_listings("103538", sleep=lambda _: pytest.fail("unexpected pause"))
    assert len(calls) == 1 and result.pages_fetched == 1


def test_rc24a_c23_total_result_count_stops_after_requested_results(monkeypatch):
    calls = []
    monkeypatch.setattr(yahoo(), "fetch_page", lambda url: calls.append(url) or make_page([make_record(auctionId=f"a{i}") for i in range(100)], total=100))
    result = yahoo().fetch_most_bid_listings("103538", sleep=lambda _: pytest.fail("unexpected pause"))
    assert len(calls) == 1 and result.pages_fetched == 1


def test_rc24a_c24_page_cap_logs_warning_and_returns_successful_partial_result(monkeypatch, caplog):
    caplog.set_level(logging.WARNING, logger="watch.yahoo_source")
    page = make_page([make_record(auctionId=f"a{i}") for i in range(100)], total=1000)
    calls = []
    monkeypatch.setattr(yahoo(), "fetch_page", lambda url: calls.append(url) or page)
    result = yahoo().fetch_most_bid_listings("103538", max_pages=2, sleep=lambda _: None)
    assert len(calls) == 2 and result.pages_fetched == 2
    assert result.page_cap_reached is True
    warnings = [record.getMessage() for record in caplog.records if record.levelno >= logging.WARNING]
    assert len(warnings) == 1 and "Page cap of 2 reached" in warnings[0]


def test_rc24a_c25_cross_page_duplicate_keeps_first_occurrence(monkeypatch):
    first = [make_record(auctionId=f"a{i}", bidCount=5) for i in range(100)]
    second = [make_record(auctionId="a0", bidCount=5, title="Second page copy")] + [make_record(auctionId=f"b{i}", bidCount=4) for i in range(99)]
    pages = [make_page(first, total=300), make_page(second, total=300), make_page([make_record(auctionId="end", bidCount=0)], total=300)]
    calls = []
    def fetch(url):
        calls.append(url)
        return pages[len(calls) - 1]
    monkeypatch.setattr(yahoo(), "fetch_page", fetch)
    result = yahoo().fetch_most_bid_listings("103538", sleep=lambda _: None)
    assert result.duplicate_count == 1
    assert sum(item.auction_id == "a0" for item in result.listings) == 1
    assert next(item for item in result.listings if item.auction_id == "a0").title == "Rick Owens test"


def _one_bid_page_ending_in_zero_bid_duplicate():
    records = [
        make_record(auctionId=f"a{i}", title="First copy" if i == 0 else f"Listing {i}", bidCount=1)
        for i in range(99)
    ]
    records.append(make_record(auctionId="a0", title="Later zero-bid copy", bidCount=0))
    return make_page(records, total=500)


def test_rc24a_duplicate_zero_bid_record_still_stops_pagination_with_cap_one(monkeypatch):
    calls = []
    sleeps = []

    def fetch(url):
        calls.append(url)
        if len(calls) > 1:
            raise AssertionError("pagination should stop at the zero-bid record")
        return _one_bid_page_ending_in_zero_bid_duplicate()

    monkeypatch.setattr(yahoo(), "fetch_page", fetch)
    result = yahoo().fetch_most_bid_listings("103538", max_pages=1, sleep=sleeps.append)

    assert result.pages_fetched == 1
    assert result.record_count == 100
    assert result.invalid_count == 0
    assert result.duplicate_count == 1
    assert result.page_cap_reached is False
    assert len(result.listings) == 99
    first_copy = next(item for item in result.listings if item.auction_id == "a0")
    assert first_copy.title == "First copy" and first_copy.bid_count == 1
    assert len(calls) == 1
    assert sleeps == []


def test_rc24a_duplicate_zero_bid_record_prevents_default_cap_fetch(monkeypatch):
    calls = []

    def fetch(url):
        calls.append(url)
        if len(calls) > 1:
            raise AssertionError("default pagination must stop at the zero-bid record")
        return _one_bid_page_ending_in_zero_bid_duplicate()

    monkeypatch.setattr(yahoo(), "fetch_page", fetch)
    result = yahoo().fetch_most_bid_listings("103538", sleep=lambda _seconds: None)

    assert result.page_cap_reached is False
    assert result.pages_fetched == 1
    assert len(calls) == 1


@pytest.mark.parametrize("second_page", [
    requests.ConnectionError("offline"), "<html>no next data</html>",
])
def test_rc24a_c26_later_page_failure_propagates_without_partial_result(monkeypatch, second_page):
    first = make_page([make_record(auctionId=f"a{i}") for i in range(100)], total=300)
    calls = []
    def fetch(url):
        calls.append(url)
        if len(calls) == 1:
            return first
        if isinstance(second_page, BaseException):
            raise second_page
        return second_page
    monkeypatch.setattr(yahoo(), "fetch_page", fetch)
    with pytest.raises((requests.ConnectionError, yahoo().YahooSourceError)):
        yahoo().fetch_most_bid_listings("103538", sleep=lambda _: None)
    assert len(calls) == 2


@pytest.mark.parametrize("max_pages", [0, -1, True])
def test_rc24a_c27_invalid_page_limit_fails_before_fetch(monkeypatch, max_pages):
    calls = []
    monkeypatch.setattr(yahoo(), "fetch_page", lambda url: calls.append(url))
    with pytest.raises(ValueError):
        yahoo().fetch_most_bid_listings("103538", max_pages=max_pages)
    assert calls == []
