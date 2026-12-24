"""RC-34e2 criteria 30 to 40: the nightly lookup reads sizes and sellers from the same pages.

Every page, seller, title, and description is made up.  No request leaves the test.
"""
import sqlite3
from datetime import datetime, timedelta

import pytest
import requests

from rc34_helpers import break_table
from rc34b_helpers import AUCTION, FLEA
from rc34e2_helpers import *  # noqa: F401,F403
from rc34d2_helpers import Response, sellers_stored, state_of

ONE, TWO = seller_id(1), seller_id(2)


def url(auction_id):
    return AUCTION + auction_id


def counts(done):
    return (done.code, done.read, done.skipped, done.left, done.sizes, done.result)


# ---------------------------------------------------------------- one visit, two answers


def test_rc34e_c31_one_page_saves_both_the_size_and_the_seller(nightly):
    nightly.store(wanted("a1"))
    nightly.auctions.by_url[url("a1")] = page(ONE, description=["サイズは42です。"])
    done = nightly.run()
    assert asked(nightly) == ["a1"]
    assert counts(done) == (0, 1, 0, 0, 1, "ok")
    assert stored_sizes(nightly.db) == {"a1": "42"}
    assert sellers_stored(nightly.db)[ONE]["name"] == NAME
    conn = sqlite3.connect(nightly.db)
    (stamp,) = conn.execute("SELECT read_at FROM website_sizes").fetchone()
    conn.close()
    assert datetime.fromisoformat(stamp) == nightly.started[0]


@pytest.mark.parametrize(
    "title, fields, expected",
    [
        (NO_SIZE_TITLE, {"description": ["■サイズ2：約バスト116cm"], "size": "M", "category": "Mサイズ"}, "2"),
        (NO_SIZE_TITLE, {"description": ["made-up"], "size": "M", "category": "Lサイズ"}, "M"),
        ("VISVIM スニーカー", {"description": ["made-up"], "category": "28.5cm"}, "28.5 cm"),
        (NO_SIZE_TITLE, {"description": BAG_LINES, "category": "その他"}, None),
        (BAG_TITLE, {"description": BAG_LINES, "category": "その他"}, "58 x 32 x 20 cm"),
    ],
    ids=["description", "field", "category", "jacket-measurements", "bag-measurements"],
)
def test_rc34e_c26_the_lookup_stores_the_size_of_the_surest_source(nightly, title, fields, expected):
    brand = KAPITAL if title == BAG_TITLE else VISVIM
    nightly.store(wanted("a1", title=title, brand=brand))
    nightly.auctions.by_url[url("a1")] = page(ONE, **fields)
    done = nightly.run()
    assert stored_sizes(nightly.db) == {"a1": expected}
    assert (done.read, done.sizes) == (1, 0 if expected is None else 1)


def test_rc34e_c31_a_seller_covered_by_a_size_page_costs_no_second_request(nightly):
    nightly.store(wanted("needs", 1, hours=10), sized("later", 1, hours=300))
    nightly.auctions.by_url[url("needs")] = page(ONE, size="M")
    done = nightly.run()
    assert asked(nightly) == ["needs"]
    assert counts(done) == (0, 1, 0, 0, 1, "ok")
    assert sellers_stored(nightly.db)[ONE]["name"] == NAME


def test_rc34e_c31_a_size_page_also_refreshes_a_seller_who_is_not_due(nightly):
    nightly.store(wanted("a1"))
    nightly.known(ONE, ago=timedelta(days=1))
    nightly.auctions.by_url[url("a1")] = page(ONE, size="M", name="example_user_02")
    nightly.run()
    assert sellers_stored(nightly.db)[ONE]["name"] == "example_user_02"


def test_rc34e_c31_a_sellers_page_saves_the_size_it_gives(nightly):
    nightly.store(sized("a1"))
    nightly.auctions.by_url[url("a1")] = page(ONE, size="L")
    nightly.run()
    assert stored_sizes(nightly.db) == {"a1": "L"}
    assert ONE in sellers_stored(nightly.db)


def test_rc34e_c32_a_listing_with_a_size_in_its_title_is_never_opened_for_it(nightly):
    nightly.store(sized("a1"))
    nightly.known(ONE, ago=timedelta(days=1))
    done = nightly.run()
    assert asked(nightly) == []
    assert counts(done) == (0, 0, 0, 0, 0, "ok")


# ---------------------------------------------------------------- the order and the cap


def test_rc34e_c33_the_requests_go_out_in_the_specs_order(nightly):
    nightly.store(
        sized("new", 5, hours=300), wanted("late", 1, hours=90), sized("old", 7, hours=500),
        wanted("never", 3, hours=None), wanted("soon", 2, hours=4),
    )
    nightly.known(seller_id(7), ago=timedelta(days=9))
    nightly.run()
    assert asked(nightly) == ["soon", "late", "never", "new", "old"]


def test_rc34e_c34_66_pages_take_two_nights_with_sizes_first(nightly):
    size_pages = [wanted(f"a{number}", number, hours=100 + number) for number in range(52)]
    seller_pages = [sized(f"b{number}", 100 + number, hours=600) for number in range(14)]
    nightly.store(*seller_pages, *size_pages)
    for number in range(52):
        nightly.auctions.by_url[url(f"a{number}")] = page(seller_id(number), size="M")

    first = nightly.run()

    assert counts(first) == (0, 60, 0, 6, 52, "stopped")
    assert asked(nightly)[:52] == [f"a{number}" for number in range(52)]
    assert len(asked(nightly)) == 60
    places = [i for i, event in enumerate(nightly.events) if event == "request"]
    assert all(nightly.events[a + 1:b] == [("pause", 5)] for a, b in zip(places, places[1:])), nightly.events

    seen = set(asked(nightly))
    nightly.auctions.calls.clear()
    nightly.clock.forward(days=1)
    second = nightly.run()
    assert counts(second) == (0, 6, 0, 0, 0, "ok")
    assert len(asked(nightly)) == 6 and not seen & set(asked(nightly))


def test_rc34e_c34_66_listings_without_a_size_take_60_and_then_6(nightly):
    nightly.store(*(wanted(f"a{number}", number, hours=100 + number) for number in range(66)))
    for number in range(66):
        nightly.auctions.by_url[url(f"a{number}")] = page(seller_id(number), size="M")
    assert counts(nightly.run()) == (0, 60, 0, 6, 60, "stopped")
    nightly.auctions.calls.clear()
    nightly.clock.forward(days=1)
    assert counts(nightly.run()) == (0, 6, 0, 0, 6, "ok")
    assert asked(nightly) == [f"a{number}" for number in range(60, 66)]
    assert len(stored_sizes(nightly.db)) == 66


def test_rc34e_c39_size_pages_stop_after_10_minutes(nightly):
    nightly.store(*(wanted(f"a{number}", number) for number in range(10)))
    record = nightly.auctions.on_request

    def slow(address):
        record(address)
        nightly.clock.forward(seconds=100)

    nightly.auctions.on_request = slow
    done = nightly.run()
    assert len(asked(nightly)) == 6
    assert (done.read, done.left, done.result) == (6, 4, "stopped")


# ---------------------------------------------------------------- pages without a size, gone, or about another


def test_rc34e_c35_a_page_without_a_size_is_stored_empty_and_not_opened_again(nightly):
    nightly.store(wanted("a1"))
    nightly.auctions.by_url[url("a1")] = page(ONE, description=["着丈約53cm", "身幅約44cm"])
    done = nightly.run()
    assert counts(done) == (0, 1, 0, 0, 0, "ok")
    assert stored_sizes(nightly.db) == {"a1": None}
    nightly.auctions.calls.clear()
    nightly.clock.forward(days=1)
    nightly.run()
    assert asked(nightly) == []


@pytest.mark.parametrize("status", [404, 410])
def test_rc34e_c35_a_gone_page_stores_nothing_and_is_tried_the_next_night(nightly, status):
    nightly.store(wanted("a1", hours=96))
    nightly.auctions.by_url[url("a1")] = status
    assert counts(nightly.run()) == (0, 0, 1, 0, 0, "ok")
    assert stored_sizes(nightly.db) == {}
    nightly.auctions.calls.clear()
    nightly.clock.forward(days=1)
    nightly.run()
    assert asked(nightly) == ["a1"]
    nightly.auctions.calls.clear()
    nightly.clock.forward(days=10)  # it has ended, so it is opened to learn whether it sold (RC-35a)
    nightly.run()
    assert asked(nightly) == ["a1"]


ANOTHER = {
    "another-auction": page(ONE, auction_id="made-up-other", size="M"),
    "no-auction-id": page(ONE, auction_id=None, size="M"),
    "number-as-auction-id": page(ONE, auction_id=7, size="M"),
    "longer-auction-id": page(ONE, auction_id="a10", size="M"),
    "no-page-data": "<html></html>",
}


@pytest.mark.parametrize("answer", ANOTHER.values(), ids=ANOTHER.keys())
def test_rc34e_c36_a_page_about_another_auction_saves_nothing(nightly, answer):
    nightly.store(wanted("a1"))
    nightly.auctions.by_url[url("a1")] = answer
    done = nightly.run()
    assert counts(done) == (0, 0, 1, 0, 0, "ok")
    assert stored_sizes(nightly.db) == {}
    assert sellers_stored(nightly.db) == {}


@pytest.mark.parametrize("seller", [None, "bad/id"], ids=["none", "not-linkable"])
def test_rc34e_c37_a_listing_without_a_seller_id_gets_its_size(nightly, seller):
    nightly.store(wanted("a1", seller))
    nightly.auctions.by_url[url("a1")] = page(ONE, size="M")
    done = nightly.run()
    assert counts(done) == (0, 1, 0, 0, 1, "ok")
    assert stored_sizes(nightly.db) == {"a1": "M"}
    assert sellers_stored(nightly.db) == {}


def test_rc34e_c37_pages_without_a_seller_to_find_count_as_usable(nightly):
    nightly.store(*(wanted(f"a{number}", None, hours=10 + number) for number in range(5)))
    good = page(size="M")
    nightly.auctions.script = [404, 404, good, 404, 404]
    done = nightly.run()
    assert len(asked(nightly)) == 5
    assert (done.read, done.skipped, done.result) == (1, 4, "ok")


# ---------------------------------------------------------------- one answer usable, the other not


def test_rc34e_c30_a_usable_size_is_saved_when_the_seller_is_not(nightly):
    nightly.store(wanted("a1"))
    nightly.auctions.by_url[url("a1")] = page(ONE, size="M", good=-1)
    done = nightly.run()
    assert stored_sizes(nightly.db) == {"a1": "M"}
    assert sellers_stored(nightly.db) == {}
    assert counts(done) == (0, 0, 1, 0, 1, "ok")


WRONG_PARTS = {
    "nothing-there": {},
    "description-number": {"description": 7},
    "description-object": {"description": {"text": "サイズ：M"}},
    "description-mixed": {"description": [None, 7]},
    "size-number": {"size": 42},
    "size-list": {"size": ["M"]},
    "category-number": {"category": 7},
    "all-null": {"description": None, "size": None, "category": None},
}


def with_item_fields(seller, **fields):
    """A page whose itemSpec and category are not even objects."""
    import json

    html = page(seller)
    head, rest = html.split('type="application/json">', 1)
    data, tail = rest.split("</script>", 1)
    data = json.loads(data)
    data["props"]["pageProps"]["initialState"]["item"]["detail"]["item"].update(fields)
    return head + 'type="application/json">' + json.dumps(data) + "</script>" + tail


WRONG_PAGES = {name: page(ONE, **fields) for name, fields in WRONG_PARTS.items()}
WRONG_PAGES |= {
    "item-spec-text": with_item_fields(ONE, itemSpec="M"),
    "item-spec-null": with_item_fields(ONE, itemSpec=None),
    "category-text": with_item_fields(ONE, category="Mサイズ"),
    "category-without-path": with_item_fields(ONE, category={}),
    "path-empty": with_item_fields(ONE, category={"path": []}),
    "path-not-a-list": with_item_fields(ONE, category={"path": 3}),
    "path-of-texts": with_item_fields(ONE, category={"path": ["Mサイズ"]}),
    "path-without-name": with_item_fields(ONE, category={"path": [{}]}),
}


@pytest.mark.parametrize("answer", WRONG_PAGES.values(), ids=WRONG_PAGES.keys())
def test_rc34e_c30_a_missing_or_wrongly_typed_part_is_no_size_and_the_seller_is_still_saved(nightly, answer):
    nightly.store(wanted("a1"))
    nightly.auctions.by_url[url("a1")] = answer
    done = nightly.run()
    assert counts(done) == (0, 1, 0, 0, 0, "ok")
    if answer == WRONG_PAGES["nothing-there"]:
        # no description, itemSpec, or category at all: nothing is stored, so the page is opened again
        assert stored_sizes(nightly.db) == {}
    elif answer in (WRONG_PAGES["all-null"], WRONG_PAGES["item-spec-null"]):
        # all that is there is null: an empty row and none are both right
        assert stored_sizes(nightly.db) in ({}, {"a1": None})
    else:
        assert stored_sizes(nightly.db) == {"a1": None}
    assert sellers_stored(nightly.db)[ONE]["name"] == NAME


def test_rc34e_c30_only_the_last_name_of_the_category_path_is_read(nightly):
    nightly.store(wanted("a1"))
    nightly.auctions.by_url[url("a1")] = with_item_fields(
        ONE, category={"path": [{"name": "Lサイズ"}, {"name": "その他"}]}
    )
    nightly.run()
    assert stored_sizes(nightly.db) == {"a1": None}


def test_rc34e_c39_the_count_of_unusable_pages_follows_the_seller(nightly):
    nightly.store(*(wanted(f"a{number}", number, hours=10 + number) for number in range(5)))
    for number in range(5):
        nightly.auctions.by_url[url(f"a{number}")] = page(seller_id(number), size="M", good=-1)
    done = nightly.run()
    assert counts(done) == (1, 0, 3, 2, 3, "yahoo_error")
    assert stored_sizes(nightly.db) == {"a0": "M", "a1": "M", "a2": "M"}


def test_rc34e_c39_pages_without_a_size_but_with_a_seller_are_not_unusable(nightly):
    nightly.store(*(wanted(f"a{number}", number) for number in range(5)))
    done = nightly.run()
    assert (done.read, done.skipped, done.result) == (5, 0, "ok")


# ---------------------------------------------------------------- failures


@pytest.mark.parametrize(
    "answer",
    [500, 429, 403, Response(302, headers={"Location": "https://auctions.yahoo.co.jp/"}), requests.Timeout("made-up")],
    ids=["500", "429", "403", "302", "timeout"],
)
def test_rc34e_c39_an_unexpected_answer_ends_the_lookup_and_keeps_the_sizes_read(nightly, answer):
    nightly.store(*(wanted(f"a{number}", number, hours=10 + number) for number in range(4)))
    nightly.auctions.script = [lambda seller: page(seller, size="M"), answer]
    done = nightly.run()
    assert len(asked(nightly)) == 2
    assert (done.code, done.read, done.sizes, done.result) == (1, 1, 1, "yahoo_error")
    assert stored_sizes(nightly.db) == {"a0": "M"}
    state = state_of(nightly.db)
    assert datetime.fromisoformat(state["next_update_at"]) == nightly.clock.now + timedelta(hours=1)


def test_rc34e_c39_after_size_pages_the_next_price_update_waits_30_minutes(nightly):
    nightly.store(wanted("a1"))
    nightly.run()
    state = state_of(nightly.db)
    assert datetime.fromisoformat(state["next_update_at"]) == nightly.clock.now + timedelta(minutes=30)
    assert state["problem"] is None


def test_rc34e_c40_a_database_that_refuses_the_size_ends_with_failed_and_prints_the_class_only(nightly):
    nightly.store(*(wanted(f"a{number}", number) for number in range(3)))
    break_table(nightly.db, "website_sizes", operations=("INSERT", "UPDATE"), message=f"secret {ONE}")
    for number in range(3):
        nightly.auctions.by_url[url(f"a{number}")] = page(seller_id(number), size="M")
    done = nightly.run()
    assert len(asked(nightly)) == 1
    assert (done.code, done.sizes, done.result) == (1, 0, "failed")
    assert "IntegrityError" in done.output and "secret" not in done.output


def test_rc34e_c21_a_title_that_the_rules_cannot_read_does_not_fail_the_lookup(nightly, monkeypatch):
    from watch import short_title

    real = short_title.title_size

    def broken_for_one(title, brand):
        if "BROKEN" in title:
            raise ValueError("secret made-up title")
        return real(title, brand)

    monkeypatch.setattr(short_title, "title_size", broken_for_one)
    nightly.store(wanted("a1", 1, hours=10, title="VISVIM BROKEN"), wanted("a2", 2, hours=20))
    nightly.auctions.by_url[url("a2")] = page(TWO, size="M")
    done = nightly.run()
    assert (done.code, done.result) == (0, "ok")
    assert stored_sizes(nightly.db)["a2"] == "M"
    assert "secret" not in done.output


def test_rc34e_c30_a_description_that_the_rules_cannot_read_still_saves_the_seller(nightly, monkeypatch):
    from watch import short_title

    calls = []

    def broken(*args, **kwargs):
        calls.append(args)
        raise ValueError("secret made-up description")

    monkeypatch.setattr(short_title, "page_size", broken, raising=False)
    nightly.store(wanted("a1", 1, hours=10), wanted("a2", 2, hours=20))
    nightly.auctions.by_url[url("a1")] = page(ONE, description=["made-up"])
    nightly.auctions.by_url[url("a2")] = page(TWO, description=["made-up"])
    done = nightly.run()
    assert len(calls) == 2, "the rules were never asked, so nothing was tested"
    assert len(asked(nightly)) == 2
    assert set(sellers_stored(nightly.db)) == {ONE, TWO}
    assert "secret" not in done.output


def test_rc34e_c22_without_a_readable_config_the_sellers_are_still_read(nightly):
    nightly.config.write_text("this is not toml [", encoding="utf-8")
    nightly.store(sized("a1"))
    done = nightly.run()
    assert (done.code, done.read, done.result) == (0, 1, "ok")
    assert ONE in sellers_stored(nightly.db)


# ---------------------------------------------------------------- when it asks for nothing


def test_rc34e_c38_an_ended_or_missing_listing_gets_no_page_for_a_size_and_a_flea_market_one_none(nightly):
    nightly.store(
        wanted("e1", 1, hours=-1), wanted("m1", 2, missing=1), wanted("f1", 3, url=FLEA + "f1"),
    )
    done = nightly.run()
    # since RC-35a the ended and the uncertain one are opened, to learn whether they sold
    assert asked(nightly) == ["m1", "e1"]
    assert counts(done) == (0, 2, 0, 0, 0, "ok")


@pytest.mark.parametrize("problem", ["some", "all", "connection"])
def test_rc34e_c39_after_a_brand_failed_no_size_page_is_asked_for(nightly, problem):
    nightly.store(wanted("a1"))
    conn = sqlite3.connect(nightly.db)
    with conn:
        conn.execute("UPDATE website_state SET problem = ? WHERE id = 1", (problem,))
    conn.close()
    done = nightly.run()
    assert asked(nightly) == []
    assert counts(done) == (0, 0, 0, 0, 0, "not_ready")


# ---------------------------------------------------------------- privacy


DESCRIPTION = "made-up-secret-description-Zq81"
TITLE = "VISVIM madeupsecrettitleKw42"
AUCTION_ID = "madeUpSecretAuction57"


def test_rc34e_c40_no_description_title_address_or_size_is_printed_or_logged(nightly):
    import logging

    nightly.caplog.set_level(logging.DEBUG)
    lines = [DESCRIPTION, "サイズ：XXXL"]
    everything = []

    def run():
        done = nightly.run()
        everything.append(done.output)
        nightly.clock.forward(days=1)
        return done

    nightly.store(
        wanted(AUCTION_ID, 1, hours=200, title=TITLE),
        wanted("madeUpSecretAuction58", 2, hours=201, title=TITLE),
    )
    nightly.auctions.script = [
        page(ONE, description=lines),
        requests.ConnectionError(f"{DESCRIPTION} {TITLE} {url(AUCTION_ID)} {ONE}"),
    ]
    assert run().result == "yahoo_error"
    break_table(
        nightly.db, "website_sizes", operations=("INSERT", "UPDATE"),
        message=f"{DESCRIPTION} {TITLE} {url(AUCTION_ID)} XXXL",
    )
    nightly.auctions.script = [page(TWO, description=lines)]
    assert run().result == "failed"

    shown = "".join(everything) + nightly.caplog.text  # each output is its stdout, stderr, and logs
    for forbidden in (DESCRIPTION, "madeupsecrettitle", AUCTION_ID, "madeUpSecretAuction58", "XXXL", ONE, NAME):
        assert forbidden not in shown, forbidden

    conn = sqlite3.connect(nightly.db)
    dumped = "".join(conn.iterdump())
    conn.close()
    assert "XXXL" in dumped, "the test stored no size"
    # the description is never stored; the only mention left is the trigger the test itself added
    stored = "".join(line for line in dumped.splitlines() if line.startswith("INSERT INTO"))
    assert DESCRIPTION not in stored
