"""RC-35a criteria 7 to 12, 17, 18, 20 to 24, 26, and 42: the nightly lookup settles listings.

The command is the real src/seller_lookup.py over a temporary database, with a fake Yahoo and a fake clock.
Every test that expects nothing to be stored also checks that the page was asked for and counted.
"""
import logging
from datetime import datetime, timedelta, timezone

import pytest
import requests

from rc34_helpers import break_table, listing_rows, query
from rc34b_helpers import AUCTION, FLEA, PHOTO, Clock, serving
from rc34b_helpers import auction_ids, boxes, by_id
from rc35a_helpers import *  # noqa: F401,F403

HOUR = timedelta(hours=1)


def url(auction_id):
    return AUCTION + auction_id


def answer_with(nightly, auction_id, answer):
    nightly.auctions.by_url[url(auction_id)] = answer


def instant(text):
    parsed = datetime.fromisoformat(text)
    assert parsed.utcoffset() is not None, text
    return parsed


def server_page(nightly, monkeypatch):
    with serving(monkeypatch, nightly.db, Clock(nightly.clock.now)) as server:
        return server.page().document


# ---------------------------------------------------------------- criteria 7 to 9: a sale


def test_rc35a_c07_an_ended_listing_closed_with_2_bids_is_stored_as_sold(nightly):
    stored = ending("a1", after=-5 * HOUR, price=9000, image_url=PHOTO, title=NO_SIZE_TITLE)
    nightly.store(stored)
    answer_with(nightly, "a1", sold_page(description=["サイズは42です。"]))

    done = nightly.run()

    assert asked(nightly) == ["a1"]
    assert (done.code, done.read, done.skipped, done.left, done.sold, done.result) == (0, 1, 0, 0, 1, "ok")
    (found,) = sold(nightly.db).values()
    assert (found["auction_id"], found["yahoo_brand_id"], found["brand_name"]) == ("a1", VISVIM, brand_of(VISVIM).name)
    assert (found["title"], found["image_url"]) == (NO_SIZE_TITLE, PHOTO)
    assert (found["price_yen"], found["bid_count"], found["page_size"]) == (100650, 2, "42")
    assert instant(found["sold_at"]) == SOLD_AT
    assert instant(found["sold_at"]).utcoffset() == timedelta(0)
    assert instant(found["planned_end_at"]) == instant(stored["end_time"])
    assert instant(found["read_at"]) == nightly.started[0]
    assert kept(nightly.db) == set()
    assert stored_sizes(nightly.db) == {}


@pytest.mark.parametrize("end, stored", [
    ("2026-11-28T18:07:28.987654+09:00", "2026-11-28T09:07:28"),
    ("2026-11-28T04:07:28-05:00", "2026-11-28T09:07:28"),
    ("2026-11-28T09:07:28Z", "2026-11-28T09:07:28"),
], ids=["fraction", "new-york", "zulu"])
def test_rc35a_c07_the_time_it_sold_is_stored_in_utc_with_whole_seconds(nightly, end, stored):
    nightly.store(ending("a1"))
    answer_with(nightly, "a1", sold_page(sale=closed(endTime=end)))
    nightly.run()
    text = sold(nightly.db)["a1"]["sold_at"]
    assert text.startswith(stored) and "." not in text
    assert instant(text) == SOLD_AT


def test_rc35a_c07_a_listing_without_a_size_or_photo_stores_none(nightly):
    nightly.store(ending("a1", image_url=None))
    answer_with(nightly, "a1", sold_page())
    nightly.run()
    found = sold(nightly.db)["a1"]
    assert (found["image_url"], found["page_size"], found["price_yen"]) == (None, None, 100650)


def test_rc35a_c07_a_size_from_an_earlier_nights_page_goes_into_the_sale(nightly):
    import db

    nightly.store(ending("a1", title=NO_SIZE_TITLE))
    db.save_website_size("a1", "M", nightly.clock.now - timedelta(days=2))
    answer_with(nightly, "a1", sold_page())
    nightly.run()
    assert sold(nightly.db)["a1"]["page_size"] == "M"


def test_rc35a_c07_a_bags_measurements_are_its_size_in_the_sale_too(nightly):
    nightly.store(ending("a1", title=BAG_TITLE, brand=KAPITAL))
    answer_with(nightly, "a1", sold_page(description=BAG_LINES))
    nightly.run()
    assert sold(nightly.db)["a1"]["page_size"] == "58 x 32 x 20 cm"


def test_rc35a_c08_an_uncertain_listing_sold_early_is_stored_and_leaves_the_page(nightly, monkeypatch):
    stored = uncertain("a1", after=timedelta(days=2))
    nightly.store(stored, ending("b1", 2, after=timedelta(days=2)))
    answer_with(nightly, "a1", sold_page())
    answer_with(nightly, "b1", page(seller_id(2)))
    assert boxes(by_id(server_page(nightly, monkeypatch), "a1")) == ["uncertain"]

    done = nightly.run()

    assert done.sold == 1
    found = sold(nightly.db)["a1"]
    assert (found["price_yen"], found["bid_count"]) == (100650, 2)
    assert instant(found["sold_at"]) == SOLD_AT
    assert instant(found["planned_end_at"]) == instant(stored["end_time"])
    assert instant(found["planned_end_at"]) > instant(found["sold_at"])
    assert kept_ids(nightly.db) == {"b1"}
    assert auction_ids(server_page(nightly, monkeypatch)) == ["b1"]


def test_rc35a_c09_a_listing_with_a_buyer_that_closed_below_its_buy_it_now_price_is_sold(nightly):
    nightly.store(uncertain("a1", after=timedelta(days=2)))
    sale = closed(price=50000, taxinPrice=55000, bids=7, bidorbuy=91500)
    answer_with(nightly, "a1", sold_page(sale=sale))
    nightly.run()
    found = sold(nightly.db)["a1"]
    assert (found["price_yen"], found["bid_count"]) == (55000, 7)
    assert kept(nightly.db) == set()


# ---------------------------------------------------------------- criterion 10: not sold


NOT_SOLD = {
    "no-highest-bidder": no_buyer(),
    "no-highest-bidder-and-no-price": no_buyer(price=..., taxinPrice=..., bids=..., endTime=...),
    "cancelled-with-bidder": closed(status="cancelled"),
    "cancelled-without": no_buyer(status="cancelled"),
}


@pytest.mark.parametrize("how", ["ended", "uncertain", "size"])
@pytest.mark.parametrize("sale", NOT_SOLD.values(), ids=NOT_SOLD.keys())
def test_rc35a_c10_a_closed_page_without_a_sale_deletes_the_rows_and_stores_nothing(nightly, sale, how):
    import db

    # "size": an open listing whose page is opened only for its size, and is closed after all
    stored = {
        "ended": ending("a1", after=-5 * HOUR),
        "uncertain": uncertain("a1"),
        "size": ending("a1", after=timedelta(days=2), title=NO_SIZE_TITLE),
    }[how]
    nightly.store(stored, ending("b1", 2, after=timedelta(days=3)))
    nightly.known(seller_id(1), ago=timedelta(days=1))
    nightly.known(seller_id(2), ago=timedelta(days=1))
    if how != "size":
        db.save_website_size("a1", "M", nightly.clock.now)
    answer_with(nightly, "a1", sold_page(sale=sale))

    done = nightly.run()

    assert asked(nightly) == ["a1"]
    assert (done.sold, done.result) == (0, "ok")
    assert sold(nightly.db) == {}
    assert kept_ids(nightly.db) == {"b1"}
    assert stored_sizes(nightly.db) == {}
    assert set(sellers_stored(nightly.db)) == {seller_id(2)}


# ---------------------------------------------------------------- criterion 11: still open


def test_rc35a_c11_an_open_page_changes_no_listing_and_both_are_read_again_the_next_night(nightly, monkeypatch):
    nightly.store(uncertain("maybe", 1, after=timedelta(days=5)), ending("over", 2, after=-5 * HOUR))
    for attempt in range(5):
        before = listing_rows(nightly.db)
        done = nightly.run() if attempt == 0 else night(nightly)
        assert asked(nightly) == ["maybe", "over"]
        assert (done.read, done.skipped, done.sold, done.result) == (2, 0, 0, "ok")
        assert listing_rows(nightly.db) == before
        assert tries(nightly.db) == {"maybe": 0, "over": 0}
        assert sold(nightly.db) == {}
    nightly.clock.now -= timedelta(days=4)
    document = server_page(nightly, monkeypatch)
    assert auction_ids(document) == ["maybe"]
    assert boxes(by_id(document, "maybe")) == ["uncertain"]


def test_rc35a_c11_an_ended_listing_that_is_still_open_is_stored_when_it_closes(nightly):
    nightly.store(ending("a1"))
    answer_with(nightly, "a1", page(seller_id(1)))
    nightly.run()
    answer_with(nightly, "a1", sold_page())
    done = night(nightly)
    assert (asked(nightly), done.sold) == (["a1"], 1)
    assert set(sold(nightly.db)) == {"a1"}


# ---------------------------------------------------------------- criterion 12: failed tries


def another_auction(seller):
    return sold_page(seller, auction_id="made-up-other")


FAILING = {
    "404": 404,
    "410": 410,
    "another-auction": another_auction(seller_id(1)),
    "no-page-data": "<html></html>",
    "inspected": sold_page(sale=closed(status="inspected")),
    "no-status": sold_page(sale=closed(status=...)),
    "wrong-tax-price": sold_page(sale=closed(taxinPrice="100650")),
    "no-bids": sold_page(sale=closed(bids=0)),
    "no-end-zone": sold_page(sale=closed(endTime="2026-11-28T18:07:28")),
    "no-bidders-object": sold_page(sale=closed(highestBidders=None)),
    "bids-but-no-bidder": sold_page(sale=no_buyer(bids=3)),
}


@pytest.mark.parametrize("how", ["ended", "uncertain"])
@pytest.mark.parametrize("answer", FAILING.values(), ids=FAILING.keys())
def test_rc35a_c12_a_page_that_cannot_be_used_leaves_the_listing_and_counts_one_try(nightly, answer, how):
    nightly.store(ending("a1") if how == "ended" else uncertain("a1", after=timedelta(days=9)))
    answer_with(nightly, "a1", answer)
    before = listing_rows(nightly.db)

    done = nightly.run()

    assert asked(nightly) == ["a1"]
    assert (done.code, done.skipped, done.sold, done.result) == (0, 1, 0, "ok")
    assert sold(nightly.db) == {}
    after = listing_rows(nightly.db)
    assert tries(nightly.db) == {"a1": 1}
    assert {key: {**row, "page_tries": 0} for key, row in after.items()} == before


@pytest.mark.parametrize("how", ["ended", "uncertain"])
def test_rc35a_c12_after_the_third_failed_try_the_page_is_not_opened_again(nightly, how):
    nightly.store(ending("a1") if how == "ended" else uncertain("a1", after=timedelta(days=9)))
    answer_with(nightly, "a1", 404)
    nightly.run()
    for expected in (2, 3):
        night(nightly)
        assert (asked(nightly), tries(nightly.db)) == (["a1"], {"a1": expected})
    answer_with(nightly, "a1", sold_page())
    done = night(nightly)
    assert asked(nightly) == []
    assert (done.sold, done.left) == (0, 0)
    assert kept_ids(nightly.db) == {"a1"}
    save(nightly.clock.now)
    assert kept_ids(nightly.db) == (set() if how == "ended" else {"a1"})


def test_rc35a_c12_a_page_that_comes_back_on_the_third_night_is_still_stored(nightly):
    nightly.store(ending("a1"))
    answer_with(nightly, "a1", 404)
    nightly.run()
    night(nightly)
    assert tries(nightly.db) == {"a1": 2}
    answer_with(nightly, "a1", sold_page())
    done = night(nightly)
    assert (asked(nightly), done.sold) == (["a1"], 1)
    assert set(sold(nightly.db)) == {"a1"} and kept(nightly.db) == set()


def test_rc35a_c12_three_unusable_sale_pages_in_a_row_end_the_lookup(nightly):
    nightly.store(*(ending(f"a{number}", number, after=-(20 - number) * HOUR) for number in range(5)))
    for number in range(5):
        answer_with(nightly, f"a{number}", sold_page(number, sale=closed(status="inspected")))
    done = nightly.run()
    assert asked(nightly) == ["a0", "a1", "a2"]
    assert (done.code, done.skipped, done.left, done.result) == (1, 3, 2, "yahoo_error")
    assert tries(nightly.db) == {"a0": 1, "a1": 1, "a2": 1, "a3": 0, "a4": 0}


# also a failed connection: Yahoo can drop it for one page only, which would hold up the others
@pytest.mark.parametrize("answer", [
    500, 429, 403, 302, requests.ReadTimeout("made-up"), requests.ConnectionError("made-up"),
    requests.ConnectTimeout("made-up"),
], ids=["500", "429", "403", "302", "read-timeout", "connection", "connect-timeout"])
def test_rc35a_c25_an_error_ends_the_lookup_and_keeps_earlier_sales(nightly, answer):
    nightly.store(*(ending(f"a{number}", number, after=-(20 - number) * HOUR) for number in range(3)))
    nightly.auctions.script = [sold_page(0), answer]
    done = nightly.run()
    assert asked(nightly) == ["a0", "a1"]
    assert (done.code, done.sold, done.result) == (1, 1, "yahoo_error")
    assert set(sold(nightly.db)) == {"a0"}
    assert tries(nightly.db) == {"a1": 1, "a2": 0}
    assert instant(state_of(nightly.db)["next_update_at"]) == nightly.clock.now + timedelta(hours=1)


@pytest.mark.parametrize("answer", [500, requests.ConnectionError("made-up")], ids=["500", "dropped"])
def test_rc35a_c25_a_page_that_always_errs_does_not_hold_up_the_sales_behind_it(nightly, answer):
    nightly.store(*(ending(f"a{number}", number, after=-(20 - number) * HOUR) for number in range(3)))
    answer_with(nightly, "a0", answer)
    for number in (1, 2):
        answer_with(nightly, f"a{number}", sold_page(number))
    assert nightly.run().sold == 0
    done = night(nightly)
    assert asked(nightly) == ["a1", "a2", "a0"], "the failing page goes last"
    assert done.sold == 2 and set(sold(nightly.db)) == {"a1", "a2"}
    night(nightly)
    assert tries(nightly.db) == {"a0": 3}
    night(nightly)
    assert asked(nightly) == [], "given up"


def test_rc35a_c25_an_error_of_a_page_opened_for_a_size_counts_no_try(nightly):
    nightly.store(ending("a1", after=timedelta(days=3), title=NO_SIZE_TITLE))
    answer_with(nightly, "a1", 500)
    assert nightly.run().result == "yahoo_error"
    assert tries(nightly.db) == {"a1": 0}


# ---------------------------------------------------------------- criteria 17 and 18


def test_rc35a_c17_a_listing_of_two_brands_costs_one_page_and_gives_one_sale(nightly):
    nightly.store(ending("a1"), ending("a1", brand=KAPITAL), ending("b1", 2, after=timedelta(days=3)))
    nightly.known(seller_id(2), ago=timedelta(days=1))
    answer_with(nightly, "a1", sold_page())
    done = nightly.run()
    assert asked(nightly) == ["a1"]
    assert done.sold == 1
    (found,) = sold(nightly.db).values()
    assert (found["yahoo_brand_id"], found["brand_name"]) in {
        (VISVIM, brand_of(VISVIM).name), (KAPITAL, brand_of(KAPITAL).name),
    }
    assert kept(nightly.db) == {(VISVIM, "b1")}


@pytest.mark.parametrize("table", ["website_listings", "website_sizes", "website_sellers", "website_sold"])
def test_rc35a_c18_when_one_part_of_settling_fails_nothing_changes(nightly, table):
    import db

    nightly.store(ending("a1"))
    nightly.known(seller_id(1), ago=timedelta(days=1))
    db.save_website_size("a1", "M", nightly.clock.now)
    answer_with(nightly, "a1", sold_page())
    before = listing_rows(nightly.db), stored_sizes(nightly.db), set(sellers_stored(nightly.db))
    operations = ("INSERT",) if table == "website_sold" else ("DELETE",)
    break_table(nightly.db, table, operations=operations, message="made-up secret")

    done = nightly.run()

    assert asked(nightly) == ["a1"]
    assert (done.code, done.sold, done.result) == (1, 0, "failed")
    assert "IntegrityError" in done.output and "secret" not in done.output
    assert sold(nightly.db) == {}
    assert (listing_rows(nightly.db), stored_sizes(nightly.db), set(sellers_stored(nightly.db))) == before


def test_rc35a_c18_a_second_reading_of_the_same_auction_replaces_the_sale(nightly):
    nightly.store(ending("a1"))
    add_sold(nightly.db, "a1", price_yen=5000, page_size="M")
    add_sold(nightly.db, "madeUpOther")
    answer_with(nightly, "a1", sold_page())
    done = nightly.run()
    assert done.sold == 1
    found = sold(nightly.db)
    assert set(found) == {"a1", "madeUpOther"}
    assert (found["a1"]["price_yen"], found["madeUpOther"]["price_yen"]) == (100650, 5000)
    assert found["a1"]["page_size"] == "M", "tonight's page gave no size, so the known one stays"


# ---------------------------------------------------------------- criteria 20 to 22: order and cap


def test_rc35a_c20_the_requests_go_out_in_the_five_steps(nightly):
    nightly.store(
        uncertain("failUncertain", 11, after=30 * HOUR, page_tries=1),
        ending("failEnded", 12, after=-40 * HOUR, page_tries=2),
        ending("seller", 9, after=500 * HOUR),
        ending("endedNew", 5, after=-2 * HOUR),
        ending("endedOld", 6, after=-20 * HOUR),
        ending("size", 3, after=50 * HOUR, title=NO_SIZE_TITLE),
        uncertain("lateUncertain", 2, after=60 * HOUR),
        uncertain("soonUncertain", 1, after=3 * HOUR),
        ending("flea", 7, after=-3 * HOUR, url=FLEA + "flea"),
    )
    done = nightly.run()
    assert asked(nightly) == [
        "soonUncertain", "lateUncertain", "size", "endedOld", "endedNew", "seller", "failEnded", "failUncertain",
    ]
    assert done.result == "ok"


def test_rc35a_c21_61_pages_take_two_nights_at_60_a_night_with_5_seconds_between_them(nightly):
    nightly.store(*(ending(f"a{number}", number, after=-(100 - number) * HOUR) for number in range(61)))
    for number in range(61):
        answer_with(nightly, f"a{number}", sold_page(number))

    first = nightly.run()

    assert (first.code, first.read, first.left, first.sold, first.result) == (0, 60, 1, 60, "stopped")
    assert asked(nightly) == [f"a{number}" for number in range(60)]
    places = [i for i, event in enumerate(nightly.events) if event == "request"]
    assert all(nightly.events[a + 1:b] == [("pause", 5)] for a, b in zip(places, places[1:])), nightly.events
    second = night(nightly)
    assert asked(nightly) == ["a60"]
    assert (second.read, second.left, second.sold, second.result) == (1, 0, 1, "ok")
    assert len(sold(nightly.db)) == 61 and kept(nightly.db) == set()


def test_rc35a_c22_pages_that_failed_before_do_not_stop_the_other_pages(nightly):
    dead = [ending(f"dead{n}", 20 + n, after=-(200 - n) * HOUR, page_tries=1) for n in range(3)]
    nightly.store(
        *dead,
        uncertain("maybe", 1, after=timedelta(days=2)),
        ending("size", 2, after=timedelta(days=2), title=NO_SIZE_TITLE),
        ending("over", 3, after=-5 * HOUR),
        ending("seller", 4, after=timedelta(days=9)),
    )
    for n in range(3):
        answer_with(nightly, f"dead{n}", 404)
    answer_with(nightly, "over", sold_page(3))
    done = nightly.run()
    assert asked(nightly) == ["maybe", "size", "over", "seller", "dead0", "dead1", "dead2"]
    assert (done.sold, done.skipped, done.result) == (1, 3, "yahoo_error")
    assert tries(nightly.db)["dead0"] == 2


def test_rc35a_c25_ended_pages_stop_after_10_minutes_and_wait_without_a_try(nightly):
    nightly.store(*(ending(f"a{number}", number, after=-(20 - number) * HOUR) for number in range(10)))
    record = nightly.auctions.on_request

    def slow(address):
        record(address)
        nightly.clock.forward(seconds=100)

    nightly.auctions.on_request = slow
    done = nightly.run()
    assert len(asked(nightly)) == 6
    assert (done.read, done.left, done.result) == (6, 4, "stopped")
    assert tries(nightly.db) == {f"a{number}": 0 for number in range(10)}


@pytest.mark.parametrize("problem", ["some", "all", "connection"])
def test_rc35a_c25_after_a_brand_failed_no_ended_page_is_opened_and_it_waits(nightly, problem):
    nightly.store(ending("a1"))
    execute(nightly.db, "UPDATE website_state SET problem = ? WHERE id = 1", (problem,))
    before = listing_rows(nightly.db)
    done = nightly.run()
    assert asked(nightly) == []
    assert (done.sold, done.result) == (0, "not_ready")
    assert listing_rows(nightly.db) == before


def test_rc35a_c25_after_sales_the_next_price_update_waits_30_minutes(nightly):
    nightly.store(ending("a1"))
    answer_with(nightly, "a1", sold_page())
    assert nightly.run().sold == 1
    state = state_of(nightly.db)
    assert instant(state["next_update_at"]) == nightly.clock.now + timedelta(minutes=30)
    assert state["problem"] is None


def test_rc35a_c25_without_a_readable_config_nothing_is_settled(nightly):
    nightly.config.write_text("this is not toml [", encoding="utf-8")
    nightly.store(ending("a1", 1), uncertain("b1", 2), ending("c1", 3, after=timedelta(days=3)))
    nightly.auctions.script = [sold_page(3)]
    before = kept(nightly.db)
    done = nightly.run()
    assert asked(nightly) == ["c1"], "only sellers are looked up"
    assert done.sold == 0 and sold(nightly.db) == {}
    assert kept(nightly.db) == before
    assert set(tries(nightly.db).values()) == {0}


# ---------------------------------------------------------------- criteria 23 and 24: one page, every answer


def test_rc35a_c23_a_sales_page_also_saves_the_seller_who_has_another_listing(nightly):
    nightly.store(
        ending("a1", 1, title=NO_SIZE_TITLE), ending("other", 1, after=timedelta(days=3)),
    )
    answer_with(nightly, "a1", sold_page(1, size="M"))
    done = nightly.run()
    assert asked(nightly) == ["a1"], "the seller cost a second request"
    assert done.sold == 1
    assert sellers_stored(nightly.db)[seller_id(1)]["name"] == NAME
    assert sold(nightly.db)["a1"]["page_size"] == "M"


def test_rc35a_c23_a_seller_without_another_listing_is_not_kept(nightly):
    nightly.store(ending("a1", 1))
    answer_with(nightly, "a1", sold_page(1))
    assert nightly.run().sold == 1
    assert sellers_stored(nightly.db) == {}


def test_rc35a_c07_a_sale_is_stored_also_when_the_pages_seller_cannot_be_used(nightly):
    nightly.store(ending("a1", 1))
    answer_with(nightly, "a1", sold_page(1, good=-1))
    done = nightly.run()
    assert done.sold == 1 and set(sold(nightly.db)) == {"a1"} and kept(nightly.db) == set()


@pytest.mark.parametrize("title", [NO_SIZE_TITLE, SIZED_TITLE], ids=["opened-for-a-size", "opened-for-a-seller"])
def test_rc35a_c24_a_page_opened_for_a_size_or_a_seller_that_is_closed_stores_the_sale(nightly, title):
    nightly.store(ending("a1", 1, after=timedelta(days=2), title=title))
    answer_with(nightly, "a1", sold_page(1, size="M"))
    done = nightly.run()
    assert (asked(nightly), done.sold) == (["a1"], 1)
    assert sold(nightly.db)["a1"]["page_size"] == "M"
    assert kept(nightly.db) == set()


@pytest.mark.parametrize("sale", [
    closed(status="inspected"), closed(taxinPrice=0), closed(endTime=...), sale_fields(status=...),
], ids=["inspected", "wrong-tax-price", "no-end", "no-status"])
def test_rc35a_c24_with_unusable_sale_facts_its_size_and_seller_are_saved_as_before(nightly, sale):
    nightly.store(ending("a1", 1, after=timedelta(days=2), title=NO_SIZE_TITLE))
    answer_with(nightly, "a1", sold_page(1, sale=sale, size="M"))
    done = nightly.run()
    assert (done.read, done.skipped, done.sold, done.result) == (1, 0, 0, "ok")
    assert stored_sizes(nightly.db) == {"a1": "M"}
    assert sellers_stored(nightly.db)[seller_id(1)]["name"] == NAME
    assert kept_ids(nightly.db) == {"a1"} and sold(nightly.db) == {}


# ---------------------------------------------------------------- criterion 26


def test_rc35a_c26_the_last_line_counts_the_sales(nightly):
    nightly.store(*(ending(f"a{number}", number, after=-(20 - number) * HOUR) for number in range(5)))
    for number in (0, 1, 2):
        answer_with(nightly, f"a{number}", sold_page(number))
    answer_with(nightly, "a3", sold_page(3, sale=no_buyer()))
    done = nightly.run()
    assert (done.read, done.sold, done.result) == (5, 3, "ok")
    last = [line for line in done.output.splitlines() if line.startswith("sellers ")][-1]
    assert last == "sellers read=5 skipped=0 left=0 sizes=0 sold=3 result=ok"


# ---------------------------------------------------------------- criterion 42: what is never kept or printed


TITLE = "VISVIM madeupsecrettitleKw42 サイズ2"


def test_rc35a_c42_no_buyer_seller_title_auction_or_price_is_printed_logged_or_kept_wrongly(nightly):
    nightly.caplog.set_level(logging.DEBUG)
    ids = [f"madeUpSecretAuction{number}" for number in range(5)]
    nightly.store(*(
        ending(auction_id, number + 1, after=-(20 - number) * HOUR, title=TITLE, price=7654321)
        for number, auction_id in enumerate(ids)
    ))
    buyer = {"highestBidders": {"bidder": [{"displayName": BUYER, "ratingSummary": 10}]}}
    sale = closed(price=1234567, taxinPrice=1358023, **buyer)
    leak = f"{BUYER} {TITLE} {url(ids[1])} {seller_id(2)} 1358023"
    outputs = []

    # night 1: a sale, a gone page, an unusable page, and a network error that names everything
    nightly.auctions.script = [
        sold_page(1, sale=sale), 404, sold_page(3, sale=closed(status="inspected", **buyer)),
        requests.ConnectionError(leak),
    ]
    outputs.append(nightly.run())
    # night 2: the database refuses the sale with an error that names them
    nightly.clock.forward(days=1)
    nightly.auctions.script = [sold_page(4, sale=sale)]
    break_table(nightly.db, "website_sold", operations=("INSERT",), message=leak)
    outputs.append(nightly.run())

    assert [done.result for done in outputs] == ["yahoo_error", "failed"]
    assert [done.sold for done in outputs] == [1, 0], "the test stored no sale"
    (found,) = sold(nightly.db).values()
    assert found["price_yen"] == 1358023

    shown = "".join(done.output for done in outputs) + nightly.caplog.text
    for forbidden in (BUYER, NAME, "madeupsecrettitle", "madeUpSecretAuction", "1358023", "1234567", "7654321"):
        assert forbidden not in shown, forbidden
    assert "MadeUpSeller" not in shown

    kept_row = repr(found)
    for forbidden in (BUYER, NAME, "MadeUpSeller"):
        assert forbidden not in kept_row, forbidden
    conn_tables = [row["name"] for row in query(nightly.db, "SELECT name FROM sqlite_master WHERE type = 'table'")]
    everything = "".join(repr(query(nightly.db, f'SELECT * FROM "{name}"')) for name in conn_tables)
    assert BUYER not in everything
