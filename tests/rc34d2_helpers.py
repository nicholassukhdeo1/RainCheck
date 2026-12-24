"""Shared helpers for the RC-34d2 tests (the seller lookup), docs/specs/RC-34d-bids-order-sellers.md.

The seams the spec leaves open, all in one place.  The tests patch exactly these module attributes:

- `seller_lookup._utc_now()`: the lookup's one clock, a module-level function that returns an aware UTC time,
  like `watch_run._utc_now`.  Every "now" of the lookup comes from it: the 10 minutes, which sellers are due,
  `read_at`, the daily-check rule, and the next update's time.
- `seller_lookup.time.sleep(seconds)`: the pause, so the module does `import time` and calls `time.sleep`
  (not `from time import sleep`).  It is called with 5 between two pages.
- `requests.get(url, timeout=30, allow_redirects=False, ...)`: how `yahoo_source.fetch_auction_page` asks for a page
  (not `requests.request`, not a Session, not `http_retry`).  It reads `status_code` and `content` or `text`.
- The lookup finds the lock and the stamps as `local_runner.load_settings(os.environ, Path.home())` does:
  `RAINCHECK_STATE_DIR`, and the local zone of `TZ`.  It uses the database of `RAINCHECK_DB_PATH`.
- `db.save_website_seller(..., read_at)` takes an aware datetime, like `db.save_website_check`'s times,
  and stores it as ISO text.
- `seller_lookup.main()` is called without arguments and returns the exit code (or raises SystemExit).
- The runner starts the lookup through the same `execute(job)` as its other jobs: `Job` name `sellers`,
  argv `[sys.executable, <repo>/src/seller_lookup.py]`, cwd the repository, and `timeout_seconds`
  from the module attribute `local_runner.SELLER_LOOKUP_TIMEOUT_SECONDS` (900), read when the job is built.

Every seller, username, and review count here is made up: the repository is public.
"""
import json
import re
from datetime import timedelta
from types import SimpleNamespace

import pytest
import requests

from conftest import FakeResponse
from rc34_helpers import query
from rc34b_helpers import AUCTION, NOW, make_db, row, store

# 09:00 in New York, hours before the daily check is due, so no stamp is needed
START = NOW + timedelta(hours=2)
NAME = "example_user_01"
LAST_LINE = re.compile(r"sellers read=(\d+) skipped=(\d+) left=(\d+) sizes=(\d+) sold=(\d+) result=(\w+)")
# stands for the ID of whichever auction is asked for (RC-34e2: a page must say that it is about that auction)
ANY_AUCTION = "__ASKED_AUCTION__"


def seller_id(number=1):
    return f"MadeUpSeller{number:03d}Qx7Lm"


def listing(auction_id, seller=None, *, hours=96, **changes):
    """A website_listings row of one seller that ends `hours` after NOW; None means no end time."""
    end = None if hours is None else timedelta(hours=hours)
    return row(auction_id, end=end, seller_id=seller_id() if seller is None else seller, **changes)


def seller_data(seller, *, name=NAME, good=1240, bad=10, **changes):
    """The seller object of an auction page; `changes` replaces whole fields, and `...` removes one."""
    data = {
        "aucUserId": seller, "displayName": name,
        # summary and allPoint are good minus bad, which is not the number of reviews
        "rating": {"summary": 77, "ult": {"goodPoint": good, "badPoint": bad, "allPoint": 88}},
    }
    data.update(changes)
    return {key: value for key, value in data.items() if value is not ...}


def next_data_page(data):
    text = data if isinstance(data, str) else json.dumps(data)
    return f'<!DOCTYPE html><html><body><script id="__NEXT_DATA__" type="application/json">{text}</script></body></html>'


# a made-up buyer: a real page names its highest bidders, and no name of theirs may be kept (RC-35)
BUYER = "example_buyer_77"


def sale_fields(**changes):
    """The sale fields of an auction page, of an open auction unless `changes` says otherwise; `...` removes one."""
    data = {
        "status": "open", "price": 9000, "taxinPrice": 9900, "bids": 2, "endTime": "2026-12-02T23:00:00+09:00",
        "highestBidders": {
            "totalHighestBidders": 1, "isMore": False, "bidder": [{"displayName": BUYER, "ratingSummary": 10}],
        },
    }
    data.update(changes)
    return {key: value for key, value in data.items() if value is not ...}


def auction_page(seller, *, sale=None, **fields):
    """
    A made-up auction page with only the seller's fields, the auction's ID, and the sale fields.
    `sale` replaces the sale fields; by default the auction is open.
    """
    sale = sale_fields() if sale is None else sale
    item = {"auctionId": ANY_AUCTION, **sale, "seller": seller_data(seller, **fields)}
    return next_data_page({"props": {"pageProps": {"initialState": {"item": {"detail": {"item": item}}}}}})


class Response(FakeResponse):
    def __init__(self, status=200, text="", headers=None):
        super().__init__(text=text, status=status, headers=headers)
        self.ok = status < 400
        self.is_redirect = status in (301, 302, 303, 307, 308)
        self.reason, self.encoding = "made-up", "utf-8"

    def close(self):
        pass


class Clock:
    def __init__(self, now=START):
        self.now = now

    def __call__(self):
        return self.now

    def forward(self, **delta):
        self.now += timedelta(**delta)


class Auctions:
    """A fake `requests.get` for auction pages.

    `script` answers by the order of the requests, then `by_url`, and otherwise the page of the seller
    who has that auction in the database.  An answer is a status number, page text, a Response, or an exception.
    """

    def __init__(self, database):
        self.db = database
        self.calls = []  # (url, keyword arguments)
        self.script, self.by_url = [], {}
        self.names = {}  # seller ID -> username
        self.on_request = None

    @property
    def urls(self):
        return [url for url, _ in self.calls]

    def seller_of(self, url):
        rows = query(self.db, "SELECT seller_id FROM website_listings WHERE url = ?", (url,))
        assert rows, f"asked for an address that is no stored listing: {url}"
        return rows[0]["seller_id"]

    def __call__(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if self.on_request:
            self.on_request(url)
        if self.script:
            answer = self.script.pop(0)
        elif url in self.by_url:
            answer = self.by_url[url]
        else:
            seller = self.seller_of(url)
            answer = auction_page(seller, name=self.names.get(seller, NAME))
        if callable(answer) and not isinstance(answer, BaseException):
            answer = answer(self.seller_of(url))
        if isinstance(answer, BaseException):
            raise answer
        if isinstance(answer, int):
            return Response(answer)
        if isinstance(answer, str):
            return Response(200, answer.replace(ANY_AUCTION, url.rsplit("/", 1)[-1]))
        return answer


def sellers_stored(database):
    return {found["seller_id"]: found for found in query(database, "SELECT * FROM website_sellers")}


def state_of(database):
    (found,) = query(database, "SELECT * FROM website_state")
    return found


class Lookup:
    def __init__(self, monkeypatch, capsys, caplog):
        import seller_lookup

        self.module, self.capsys, self.caplog, self.monkeypatch = seller_lookup, capsys, caplog, monkeypatch
        self.db = make_db()
        self.clock = Clock()
        self.pauses = []
        self.events = []  # "request" and ("pause", seconds), in order
        self.started = []  # the clock at each request
        self.on_pause = None
        self.auctions = Auctions(self.db)
        self.auctions.on_request = self._requested
        monkeypatch.setattr(requests, "get", self.auctions)
        monkeypatch.setattr(seller_lookup, "_utc_now", self.clock)
        monkeypatch.setattr(seller_lookup.time, "sleep", self._sleep)
        monkeypatch.setattr("sys.argv", ["seller_lookup.py"])
        monkeypatch.delenv("RAINCHECK_DRY_RUN", raising=False)
        monkeypatch.setenv("TZ", "America/New_York")

    def _requested(self, url):
        self.events.append("request")
        self.started.append(self.clock.now)

    def _sleep(self, seconds):
        self.pauses.append(seconds)
        self.events.append(("pause", seconds))
        self.clock.forward(seconds=seconds)
        if self.on_pause:
            self.on_pause(len(self.pauses))

    def store(self, *rows):
        store(self.db, *rows)

    def known(self, seller, *, ago, name="kept_name", review_count=5):
        import db

        db.save_website_seller(seller, name, review_count, self.clock.now - ago)

    def run(self):
        self.capsys.readouterr()
        try:
            code = self.module.main()
        except SystemExit as error:
            code = error.code
        captured = self.capsys.readouterr()
        lines = [line for line in captured.out.splitlines() if line.strip()]
        assert lines, "the lookup printed nothing"
        found = LAST_LINE.fullmatch(lines[-1].strip())
        assert found, f"the last line is {lines[-1]!r}"
        read, skipped, left, sizes, sold, result = found.groups()
        return SimpleNamespace(
            code=0 if code is None else code, read=int(read), skipped=int(skipped), left=int(left), sizes=int(sizes), sold=int(sold),
            result=result,
            output=captured.out + captured.err + self.caplog.text,
        )


@pytest.fixture
def lookup(monkeypatch, capsys, caplog):
    return Lookup(monkeypatch, capsys, caplog)
