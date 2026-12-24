"""RC-35a criteria 19, 27, and 28, and two days of the real runner.

The watch job, the price update, and the lookup are the real commands; Yahoo, Gmail, the photos, and the clock
are fakes, and the database is temporary.
"""
import contextlib
import io
from datetime import timedelta

import pytest
import requests

from rc24c1_helpers import emailed
from rc25_helpers import lr, settings  # noqa: F401
from rc34_helpers import DAY1, DAY2, DAY3, RICK, UNDERCOVER, item, page_of, query, site  # noqa: F401
from rc34b_helpers import AUCTION
from rc34c_helpers import UPDATE
from rc34d2_helpers import Response, sale_fields
from rc35a_helpers import BUYER, add_sold, closed, execute, kept, kept_ids, no_buyer, page, sold, tries
from test_rc26_one_email import KAPITAL
from test_rc31_runner import cfg, dec22, world  # noqa: F401  (cfg and world are fixtures)
from test_rc34d2_runner import Days, SELLERS, real_run  # noqa: F401  (real_run is a fixture)

# an ended row of Rick Owens, an hour before the first check
ENDED = (
    "INSERT INTO website_listings (yahoo_brand_id, auction_id, url, title, price_yen, end_time, seller_id, read_at, "
    "missing, bid_count, page_tries) VALUES (?,?,?,?,5000,'2026-11-28T11:00:00+00:00','MadeUpEndedSeller1',"
    "'2026-11-28T10:00:00+00:00',1,2,0)"
)


def add_ended(database, auction_id="madeUpEnded1"):
    execute(database, ENDED, (RICK, auction_id, AUCTION + auction_id, "made-up ended title"))


# ---------------------------------------------------------------- criterion 19


def test_rc35a_c19_daily_checks_and_price_updates_never_change_or_delete_a_sale(site, monkeypatch):
    assert site.check(DAY1) == 0
    add_sold(site.db, "madeUpSold1")
    add_sold(site.db, "r1", yahoo_brand_id=RICK)  # still in Yahoo's lists for a moment
    add_sold(site.db, "madeUpSoldKapital", yahoo_brand_id=KAPITAL)  # its brand leaves the config below
    before = sold(site.db)

    monkeypatch.setenv("TZ", "America/New_York")
    site.clock.forward(hours=1)
    assert site.run(UPDATE) == 0
    assert sold(site.db) == before
    # the listing returns to the normal page, and its sale stays
    assert (RICK, "r1") in kept(site.db)

    site.clock.forward(days=1)
    site.config([RICK, UNDERCOVER])
    site.yahoo.pages[RICK] = page_of()
    assert site.check(DAY2) == 0
    site.clock.forward(days=40)
    assert site.check(DAY3) == 0
    assert sold(site.db) == before


# ---------------------------------------------------------------- criterion 27


def test_rc35a_c27_a_price_update_and_runs_by_hand_never_open_an_ended_listings_page(site, monkeypatch):
    asked = []

    def refuse(url, *args, **kwargs):
        asked.append(url)
        raise requests.ConnectionError("made-up")

    monkeypatch.setattr(requests, "get", refuse)
    monkeypatch.setenv("TZ", "America/New_York")
    assert site.check(DAY1) == 0
    add_ended(site.db)
    execute(site.db, "UPDATE website_listings SET missing = 1 WHERE auction_id = 'r2'")
    site.yahoo.pages[RICK] = page_of(item("r1"))  # r2 is now uncertain
    site.clock.forward(hours=1)
    assert site.run(UPDATE) == 0
    site.clock.forward(minutes=1)  # review pages are named by their run's start
    assert site.run(["--all-brands", "--email"]) == 0
    site.clock.forward(minutes=1)
    assert site.run(["--all-brands"]) == 0
    assert asked == []
    assert not [url for url in site.yahoo.calls if url.startswith(AUCTION)]
    assert "madeUpEnded1" in kept_ids(site.db) and sold(site.db) == {}
    assert tries(site.db)["madeUpEnded1"] == 0


# ---------------------------------------------------------------- criterion 28


def two_checks(site, *, with_ended):
    assert site.check(DAY1) == 0
    if with_ended:
        add_ended(site.db)
        execute(site.db, ENDED, (RICK, "r2ended", AUCTION + "r2ended", "made-up second ended title"))
        add_sold(site.db)
    site.clock.forward(days=1)
    site.yahoo.pages[RICK] = page_of(item("r1"), item("r9", bids=3))
    mark = len(site.sender.calls)
    code = site.check(DAY2)
    sent = [(message.subject, message.text, message.html) for message in site.sender.calls[mark:]]
    marks = {brand: emailed(site.db, brand) for brand in (RICK, KAPITAL, UNDERCOVER)}
    return code, sent, marks


def test_rc35a_c28_the_email_its_marks_and_the_exit_code_are_the_same_with_and_without_ended_listings(
    site, monkeypatch, tmp_path
):
    import db
    from watch import review_latch, review_page

    start = site.clock.now
    without = two_checks(site, with_ended=False)
    assert without[1], "no email was sent, so nothing was compared"

    other = tmp_path / "other" / "test.db"
    other.parent.mkdir()
    # review pages are named by their run, which starts over with the second database
    monkeypatch.setattr(review_page, "REVIEW_DIR", other.parent / "reviews")
    monkeypatch.setattr(review_latch, "MARKER_PATH", other.parent / "marker.json")
    monkeypatch.setenv("RAINCHECK_DB_PATH", str(other))
    with contextlib.redirect_stdout(io.StringIO()):
        db.init_db()
    site.db, site.clock.now = other, start
    site.yahoo.pages = type(site.yahoo)().pages
    with_them = two_checks(site, with_ended=True)

    assert with_them == without
    assert {"madeUpEnded1", "r2ended"} <= kept_ids(other), "the ended rows were not there during the check"


# ---------------------------------------------------------------- two days of the real runner


def test_rc35a_c07_two_days_one_bought_early_one_ends_normally_and_one_ends_without_bids(
    world, settings, monkeypatch, capsys
):
    days = Days(world, settings, monkeypatch)

    def listing(auction_id, brand, end):
        return item(auction_id, seller=SELLERS[brand], title=f"title {auction_id} サイズ2", end=end)

    far, tonight = "2026-12-30T22:00:00+09:00", "2026-12-23T12:00:00+09:00"  # 22:00 on the 22nd in New York
    world.yahoo.pages = {
        RICK: page_of(listing("early", RICK, far)),
        KAPITAL: page_of(listing("normal", KAPITAL, tonight)),
        UNDERCOVER: page_of(listing("nobids", UNDERCOVER, tonight)),
    }
    days.start(22, 19)
    assert len(days.auctions.calls) == 3 and sold(days.db) == {}  # the sellers, on open pages

    def answer(sale):
        def respond(url, **kwargs):
            return Response(200, page(None, auction_id=url.rsplit("/", 1)[-1], sale=sale))

        return respond

    sales = {
        "early": closed(endTime="2026-12-23T09:00:00+09:00"),
        "normal": closed(endTime=tonight, price=20000, taxinPrice=None, bids=9),
        "nobids": no_buyer(endTime=tonight),
    }
    asked = []

    def yahoo(url, **kwargs):
        asked.append(url.rsplit("/", 1)[-1])
        return answer(sales[asked[-1]])(url)

    monkeypatch.setattr(requests, "get", yahoo)
    world.yahoo.pages = {brand: page_of() for brand in (RICK, KAPITAL, UNDERCOVER)}
    days.start(23, 19)

    assert sorted(asked) == ["early", "nobids", "normal"]
    found = sold(days.db)
    assert {key: (row["price_yen"], row["bid_count"]) for key, row in found.items()} == {
        "early": (100650, 2), "normal": (20000, 9),
    }
    assert kept(days.db) == set()
    output = "".join(world.execute.lookup_output)
    assert "sold=2 result=ok" in output
    assert BUYER not in output + capsys.readouterr().out
    everything = [row["name"] for row in query(days.db, "SELECT name FROM sqlite_master WHERE type = 'table'")]
    assert BUYER not in "".join(repr(query(days.db, f'SELECT * FROM "{name}"')) for name in everything)
