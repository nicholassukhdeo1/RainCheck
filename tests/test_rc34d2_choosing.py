"""RC-34d2 criteria 19, 20, and 22: website.sellers_to_read(db.get_website_seller_rows(), now)."""
from datetime import timedelta

import pytest

from rc34b_helpers import AUCTION, FLEA, NOW, make_db, store
from rc34d2_helpers import listing, seller_id

ONE = seller_id(1)
SIX_AND_A_HALF = timedelta(days=6, hours=12)


@pytest.fixture
def database():
    return make_db()


def chosen(now=NOW):
    import db
    from watch import website

    return [tuple(pair) for pair in website.sellers_to_read(db.get_website_seller_rows(), now)]


def test_rc34d_c19_a_seller_with_listings_under_two_brands_is_read_once_at_the_listing_that_ends_last(database):
    store(database, listing("a1", hours=10), listing("a2", hours=30, brand="222"), listing("a3", hours=20))
    assert chosen() == [(ONE, AUCTION + "a2")]


def test_rc34d_c19_a_listing_without_an_end_time_is_used_only_when_the_seller_has_no_other(database):
    store(database, listing("a1", hours=None), listing("a2", hours=2), listing("b1", seller_id(2), hours=None))
    assert sorted(chosen()) == [(ONE, AUCTION + "a2"), (seller_id(2), AUCTION + "b1")]


@pytest.mark.parametrize("unusable", [
    {"url": FLEA + "x1"},
    {"hours": -5},
    {"missing": 1},
], ids=["flea-market", "ended", "missing"])
def test_rc34d_c20_a_seller_with_only_such_a_listing_is_not_read(database, unusable):
    store(database, listing("x1", **unusable))
    assert chosen() == []


@pytest.mark.parametrize("unusable", [
    {"url": FLEA + "x1"},
    {"hours": -5},
    {"missing": 1},
], ids=["flea-market", "ended", "missing"])
def test_rc34d_c20_such_a_listing_is_never_the_page_opened(database, unusable):
    hours = unusable.pop("hours", 500)  # otherwise it would end last
    store(database, listing("x1", hours=hours, **unusable), listing("a1", hours=2))
    assert chosen() == [(ONE, AUCTION + "a1")]


@pytest.mark.parametrize("bad", [None, "", "bad/id", "ab-cd", "id?x=1", "made up", "abc\n", "ビズ123", "ａｂｃ１２３"])
def test_rc34d_c20_a_seller_id_that_is_not_ascii_letters_and_digits_is_not_read(database, bad):
    store(database, {**listing("x1", hours=500), "seller_id": bad}, listing("a1"))
    assert chosen() == [(ONE, AUCTION + "a1")]


def test_rc34d_c22_new_sellers_come_first_then_those_due_oldest_first(database):
    import db

    ages = {
        1: timedelta(days=6),
        2: timedelta(days=7),
        3: timedelta(days=30),
        4: None,
        5: SIX_AND_A_HALF,
        6: SIX_AND_A_HALF - timedelta(minutes=1),
        7: None,
    }
    store(database, *[listing(f"a{number}", seller_id(number), hours=1000) for number in ages])
    for number, age in ages.items():
        if age is not None:
            db.save_website_seller(seller_id(number), "kept_name", 5, NOW - age)
    ids = [found for found, _ in chosen()]
    assert set(ids[:2]) == {seller_id(4), seller_id(7)}
    assert ids[2:] == [seller_id(3), seller_id(2), seller_id(5)]


def test_rc34d_c22_among_new_sellers_the_one_whose_listing_ends_last_comes_first(database):
    hours = {1: 20, 2: 90, 3: None, 4: 50}
    store(database, *[listing(f"a{number}", seller_id(number), hours=end) for number, end in hours.items()])
    assert [found for found, _ in chosen()] == [seller_id(2), seller_id(4), seller_id(1), seller_id(3)]


def test_rc34d_c21_the_cap_of_40_is_not_part_of_the_choice(database):
    store(database, *[listing(f"a{number}", seller_id(number)) for number in range(61)])
    assert len(chosen()) == 61


def test_rc34d_c20_without_listings_there_is_no_seller_to_read(database):
    assert chosen() == []
