"""RC-34d2 criterion 18 and the database functions: docs/specs/RC-34d-bids-order-sellers.md."""
import sqlite3
from datetime import datetime, timedelta

import pytest

from rc34_helpers import break_table, listing_rows
from rc34b_helpers import NOW, make_db, store
from rc34d2_helpers import NAME, listing, seller_id, sellers_stored

ONE, TWO = seller_id(1), seller_id(2)


@pytest.fixture
def database():
    path = make_db()
    store(path, listing("a1", ONE), listing("a2", ONE, brand="222"), listing("b1", TWO))
    return path


def save_both_sellers():
    import db

    db.save_website_seller(ONE, NAME, 1250, NOW)
    db.save_website_seller(TWO, "example_user_02", 0, NOW)


def change(how, *, save=(), delete=()):
    """One daily check or one brand of a price update that saves and deletes these rows."""
    import db
    from watch import website

    def plan(stored):
        return website.RowChanges(save=tuple(save), missing=(), delete=tuple(delete))

    if how == "check":
        db.save_website_check("2026-11-29", NOW + timedelta(minutes=30), None, plan)
    else:
        db.save_website_brand(plan)


HOW = pytest.mark.parametrize("how", ["check", "update"])


@HOW
def test_rc34d_c18_deleting_a_sellers_last_listing_deletes_the_seller_and_one_left_keeps_it(database, how):
    # store replaces every row; the listing without a seller ID must not stop the cleanup
    store(
        database, listing("a1", ONE), listing("a2", ONE, brand="222"), listing("b1", TWO),
        {**listing("c1"), "seller_id": None},
    )
    save_both_sellers()
    change(how, delete=[("111", "a1"), ("111", "b1")])
    assert set(sellers_stored(database)) == {ONE}
    change(how, delete=[("222", "a2")])
    assert sellers_stored(database) == {}


@HOW
def test_rc34d_c18_a_listing_that_now_has_another_seller_removes_the_old_one(database, how):
    from watch import website

    save_both_sellers()
    moved = website.WebsiteRow(
        yahoo_brand_id="111", auction_id="b1", url="https://auctions.yahoo.co.jp/jp/auction/b1", title="t",
        price_yen=1, image_url=None, end_time=None, seller_id=ONE, seller_rating=None, read_at=NOW.isoformat(),
        bid_count=1,
    )
    change(how, save=[moved])
    assert set(sellers_stored(database)) == {ONE}


@HOW
def test_rc34d_c18_the_seller_goes_in_the_same_transaction_as_the_listing(database, how):
    save_both_sellers()
    break_table(database, "website_sellers", operations=("DELETE",))
    before = listing_rows(database)
    with pytest.raises(sqlite3.IntegrityError):
        change(how, delete=[("111", "b1")])
    assert listing_rows(database) == before
    assert set(sellers_stored(database)) == {ONE, TWO}


def test_rc34d_c18_saving_a_seller_again_replaces_the_row(database):
    import db

    db.save_website_seller(ONE, "old_name", 3, NOW - timedelta(days=9))
    db.save_website_seller(ONE, NAME, 1250, NOW)
    (only,) = sellers_stored(database).values()
    assert (only["seller_id"], only["name"], only["review_count"]) == (ONE, NAME, 1250)
    assert datetime.fromisoformat(only["read_at"]) == NOW


def test_rc34d_c34_the_website_rows_carry_the_name_and_review_count_or_none(database):
    import db

    db.save_website_seller(ONE, NAME, 1250, NOW)
    rows = {row["auction_id"]: row for row in db.get_website_rows() if row["auction_id"] != "a2"}
    assert (rows["a1"]["seller_name"], rows["a1"]["review_count"]) == (NAME, 1250)
    assert (rows["b1"]["seller_name"], rows["b1"]["review_count"]) == (None, None)
    assert len(db.get_website_rows()) == 3
