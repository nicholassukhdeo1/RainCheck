"""RC-35a criteria 13 to 17: how long an ended listing waits, the choice of pages, and the new database functions.

The saves run the real rules (`website.plan_changes`) through `db.save_website_check`.
"""
import contextlib
from datetime import timedelta

import pytest

from rc34b_helpers import FLEA, NOW, Clock, auction_ids, boxes, by_id, make_db, serving, store
from rc35a_helpers import *  # noqa: F401,F403

MINUTE = timedelta(minutes=1)


@pytest.fixture
def database():
    return make_db()


def at(auction_id, ago, **changes):
    """A stored listing that ended `ago` before NOW."""
    return ending(auction_id, after=NOW - ago - START, **changes)


# ---------------------------------------------------------------- criterion 13 and 16


@pytest.mark.parametrize("minutes", [14, 16, 60, 24 * 60])
def test_rc35a_c13_an_ended_auction_is_no_longer_deleted_after_15_minutes(database, minutes):
    store(database, at("a1", minutes * MINUTE))
    save(NOW)
    assert kept_ids(database) == {"a1"}
    assert tries(database) == {"a1": 0}


@pytest.mark.parametrize("ago, stays", [
    (timedelta(days=29, hours=23, minutes=59), True), (timedelta(days=30, minutes=1), False),
    (timedelta(days=45), False),
], ids=["30th-day", "after-30-days", "45-days"])
@pytest.mark.parametrize("failed", [0, 1, 2])
def test_rc35a_c13_an_ended_row_leaves_after_30_days_also_if_its_page_was_never_opened(database, ago, stays, failed):
    import db

    store(database, at("a1", ago), at("b1", ago, missing=1))
    for _ in range(failed):
        db.add_page_try("a1")
    db.save_website_size("a1", "M", NOW)
    save(NOW)
    assert kept_ids(database) == ({"a1", "b1"} if stays else set())
    assert stored_sizes(database) == ({"a1": "M"} if stays else {})
    assert sold(database) == {}


def test_rc35a_c12_after_the_third_failed_try_an_ended_row_is_deleted_at_the_next_save(database):
    import db

    store(database, at("two", timedelta(hours=5)), at("three", timedelta(hours=5)),
          uncertain("open3", after=timedelta(days=3)))
    for auction_id, count in (("two", 2), ("three", 3), ("open3", 3)):
        for _ in range(count):
            db.add_page_try(auction_id)
    assert tries(database) == {"two": 2, "three": 3, "open3": 3}
    save(NOW)
    assert kept_ids(database) == {"two", "open3"}
    # the uncertain one keeps its box until its end, and then goes
    with serving_page(database) as document:
        assert boxes(by_id(document, "open3")) == ["uncertain"]
    save(NOW + timedelta(days=4))
    assert kept_ids(database) == {"two"}


@pytest.mark.parametrize("minutes, stays", [(14, True), (16, False)])
def test_rc35a_c16_a_flea_market_row_is_still_deleted_15_minutes_after_its_end(database, minutes, stays):
    store(database, at("z1", minutes * MINUTE, url=FLEA + "z1"), at("a1", minutes * MINUTE))
    save(NOW)
    assert kept_ids(database) == ({"z1", "a1"} if stays else {"a1"})


def test_rc35a_c16_rows_of_a_removed_brand_and_rows_that_no_longer_pass_are_deleted_as_before(database):
    store(
        database, at("removed", 60 * MINUTE, brand="999000"), at("fails", 60 * MINUTE), at("unread", 60 * MINUTE),
        at("errored", 60 * MINUTE), at("gone", 60 * MINUTE),
    )
    save(NOW, read_of(VISVIM, NOW, found=("fails", "errored"), errored=("errored",)))
    assert kept_ids(database) == {"unread", "errored", "gone"}


# ---------------------------------------------------------------- criterion 14


@contextlib.contextmanager
def serving_page(database):
    """The page as the server draws it at NOW."""
    patch = pytest.MonkeyPatch()
    try:
        with serving(patch, database, Clock()) as server:
            yield server.page().document
    finally:
        patch.undo()


def test_rc35a_c14_an_ended_row_is_kept_but_is_on_no_page_and_in_no_lookup_of_sellers_or_sizes(database):
    import db
    from watch import website

    store(
        database,
        at("ended", 16 * MINUTE, title=NO_SIZE_TITLE),
        at("endedUncertain", 60 * MINUTE, missing=1, title=NO_SIZE_TITLE, seller=2),
        ending("open", 3, after=timedelta(days=2)),
    )
    save(NOW)
    assert kept_ids(database) == {"ended", "endedUncertain", "open"}
    with serving_page(database) as document:
        assert auction_ids(document) == ["open"]
    # all three sellers are new, yet only the open listing leads to one, and no ended title needs a size
    assert [seller for seller, _ in website.sellers_to_read(db.get_website_seller_rows(), NOW)] == [seller_id(3)]
    pages = website.pages_to_read(db.get_website_rows(), db.get_website_seller_rows(), START, brands=configured())
    assert [auction_id for _, auction_id, _ in pages] == ["endedUncertain", "ended", "open"]


# ---------------------------------------------------------------- criterion 15


def test_rc35a_c15_an_ended_listing_that_a_read_finds_again_is_open_with_0_tries(database):
    import db

    store(database, at("a1", 60 * MINUTE))
    db.add_page_try("a1")
    db.add_page_try("a1")
    assert tries(database) == {"a1": 2}
    later = NOW + timedelta(hours=3)
    save(NOW, read_of(VISVIM, NOW, passing=(listing_read("a1", end=later),)))
    assert tries(database) == {"a1": 0}
    (found,) = db.get_website_rows()
    assert (found["auction_id"], found["missing"]) == ("a1", 0)
    with serving_page(database) as document:
        assert auction_ids(document) == ["a1"]


# ---------------------------------------------------------------- the new functions


def test_rc35a_c10_delete_website_listing_removes_every_row_its_size_and_a_seller_without_others(database):
    import db

    store(database, at("a1", MINUTE), at("a1", MINUTE, brand=KAPITAL), at("b1", MINUTE, seller=2),
          ending("c1", 2, after=timedelta(days=1)), ending("d1", 3, after=timedelta(days=1)))
    for number in (1, 2, 3):
        db.save_website_seller(seller_id(number), f"made_up_{number}", 5, NOW)
    db.save_website_size("a1", "M", NOW)
    db.save_website_size("b1", "L", NOW)
    add_sold(database, "madeUpOld")

    db.delete_website_listing("a1")

    assert kept_ids(database) == {"b1", "c1", "d1"}
    assert stored_sizes(database) == {"b1": "L"}
    assert set(sellers_stored(database)) == {seller_id(2), seller_id(3)}
    db.delete_website_listing("b1")
    assert set(sellers_stored(database)) == {seller_id(2), seller_id(3)}
    assert set(sold(database)) == {"madeUpOld"}


@pytest.mark.parametrize("table", ["website_listings", "website_sizes", "website_sellers"])
def test_rc35a_c18_delete_website_listing_is_one_transaction(database, table):
    import sqlite3

    import db
    from rc34_helpers import break_table, listing_rows

    store(database, at("a1", MINUTE))
    db.save_website_seller(seller_id(1), "made_up_1", 5, NOW)
    db.save_website_size("a1", "M", NOW)
    before = listing_rows(database), stored_sizes(database), sellers_stored(database)
    break_table(database, table, operations=("DELETE",))
    with pytest.raises(sqlite3.IntegrityError):
        db.delete_website_listing("a1")
    assert (listing_rows(database), stored_sizes(database), sellers_stored(database)) == before


def test_rc35a_c12_add_page_try_counts_every_row_of_one_auction_only(database):
    import db
    from rc34_helpers import query

    store(database, at("a1", MINUTE), at("a1", MINUTE, brand=KAPITAL), at("b1", MINUTE))
    db.add_page_try("a1")
    db.add_page_try("a1")
    found = sorted((one["auction_id"], one["page_tries"]) for one in query(database, "SELECT * FROM website_listings"))
    assert found == [("a1", 2), ("a1", 2), ("b1", 0)]


# ---------------------------------------------------------------- which pages (criteria 12, 17, 20)


def chosen():
    import db
    from watch import website

    rows = db.get_website_rows(), db.get_website_seller_rows()
    pages = website.pages_to_read(*rows, START, brands=configured())
    checked = website.sales_to_check(db.get_website_rows(), START, configured())
    return [auction_id for _, auction_id, _ in pages], set(checked)


HOURS = timedelta(hours=1)


def test_rc35a_c20_the_five_steps_in_order_and_which_of_them_are_sales_to_check(database):
    store(
        database,
        # 5: failed before, by the one that ended first
        uncertain("failUncertain", 11, after=30 * HOURS, page_tries=1),
        ending("failEnded", 12, after=-40 * HOURS, page_tries=2),
        # 4: a due seller that no other page covers
        ending("seller", 9, after=500 * HOURS),
        # 3: ended, the one that ended first
        ending("endedNew", 5, after=-2 * HOURS),
        ending("endedOld", 6, after=-20 * HOURS),
        # 2: open and without a size
        ending("size", 3, after=50 * HOURS, title=NO_SIZE_TITLE),
        # 1: uncertain, ending soonest first
        uncertain("lateUncertain", 2, after=60 * HOURS, title=NO_SIZE_TITLE),
        uncertain("soonUncertain", 1, after=3 * HOURS),
        # never opened
        ending("gaveUp", 4, after=-3 * HOURS, page_tries=3),
        uncertain("gaveUpUncertain", 8, after=4 * HOURS, page_tries=3),
        ending("flea", 7, after=-3 * HOURS, url=FLEA + "flea"),
        uncertain("fleaUncertain", 10, after=3 * HOURS, url=FLEA + "fleaUncertain"),
    )
    pages, checked = chosen()
    assert pages == [
        "soonUncertain", "lateUncertain", "size", "endedOld", "endedNew", "seller", "failEnded", "failUncertain",
    ]
    assert checked == {"soonUncertain", "lateUncertain", "endedOld", "endedNew", "failEnded", "failUncertain"}


@pytest.mark.parametrize("how", [ending, uncertain])
def test_rc35a_c20_a_listing_is_read_as_ended_only_15_minutes_after_its_end(database, how):
    store(
        database, how("at14", 1, after=timedelta(minutes=-14)), how("at16", 2, after=timedelta(minutes=-16)),
    )
    assert chosen() == (["at16"], {"at16"})


def test_rc35a_c20_a_page_that_failed_before_does_not_stand_in_for_its_seller(database):
    store(database, ending("failed", 1, after=-3 * HOURS, page_tries=1), ending("open", 1, after=50 * HOURS))
    assert chosen() == (["open", "failed"], {"failed"})


def test_rc35a_c21_pages_to_read_has_no_cap(database):
    store(database, *(ending(f"a{number}", number, after=-(100 - number) * HOURS) for number in range(70)))
    pages, checked = chosen()
    assert pages == [f"a{number}" for number in range(70)]
    assert checked == set(pages)


def test_rc35a_c17_a_listing_of_two_brands_is_one_page(database):
    store(database, ending("a1", 1), ending("a1", 1, brand=KAPITAL))
    assert chosen() == (["a1"], {"a1"})


def test_rc35a_c11_a_listing_that_one_brand_still_finds_is_not_uncertain(database):
    store(
        database, uncertain("a1", 1, after=timedelta(days=2)),
        ending("a1", 1, after=timedelta(days=2), brand=KAPITAL),
    )
    assert chosen()[1] == set()
