"""Synthetic __NEXT_DATA__ pages for RC-24a tests."""
import json


def make_record(**overrides):
    record = {
        "auctionId": "a1",
        "title": "Rick Owens test",
        "price": 1000,
        "bidCount": 1,
    }
    record.update(overrides)
    return record


def make_page(records, *, total=None, sort="-BID_COUNT", is_fetching=False):
    search_items = {"items": list(records), "setCookies": []}
    if total is not None:
        search_items["totalResultsAvailable"] = total
    if is_fetching:
        search_items["isFetching"] = True
    listing = search_items
    if sort is not None:
        listing["metadata"] = {"sort": sort}
    search = {"items": {"listing": listing}}
    payload = {
        "props": {"pageProps": {"initialState": {"search": search}}}
    }
    return (
        '<html><script id="__NEXT_DATA__" type="application/json">'
        + json.dumps(payload, ensure_ascii=True)
        + "</script></html>"
    )
