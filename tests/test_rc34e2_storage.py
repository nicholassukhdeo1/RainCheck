"""RC-34e2 criteria 25, 26, 32, 33, 37, 38: the database, the page's size line, and website.pages_to_read."""
import sqlite3
from datetime import datetime, timedelta

import pytest

from rc34_helpers import break_table, listing_rows
from rc34b_helpers import AUCTION, FLEA, NOW, listings, make_db, run_script, store
from rc34e2_helpers import *  # noqa: F401,F403
from rc34e_helpers import head_of, served, shop  # noqa: F401  (served and shop are fixtures)
from test_rc34d2_storage import HOW, change

ONE = seller_id(1)


@pytest.fixture
def database():
    return make_db()


# ---------------------------------------------------------------- the functions


def test_rc34e_c24_a_size_is_stored_replaced_and_returned_with_each_row(database):
    import db

    store(database, wanted("a1"), wanted("a1", brand=KAPITAL), wanted("b1"), wanted("c1"))
    db.save_website_size("a1", "L", NOW - timedelta(days=1))
    db.save_website_size("a1", "M", NOW)
    db.save_website_size("b1", None, NOW)
    assert stored_sizes(database) == {"a1": "M", "b1": None}
    found = sorted((row["auction_id"], row["page_size"]) for row in db.get_website_rows())
    assert found == [("a1", "M"), ("a1", "M"), ("b1", None), ("c1", None)]
    conn = sqlite3.connect(database)
    (stamp,) = conn.execute("SELECT read_at FROM website_sizes WHERE auction_id = 'a1'").fetchone()
    conn.close()
    assert datetime.fromisoformat(stamp) == NOW


@HOW
def test_rc34e_c25_a_size_goes_with_the_listings_last_row(database, how):
    import db

    store(database, wanted("a1"), wanted("a1", brand=KAPITAL), wanted("b1"))
    db.save_website_size("a1", "M", NOW)
    db.save_website_size("b1", None, NOW)
    change(how, delete=[(VISVIM, "a1"), (VISVIM, "b1")])
    assert stored_sizes(database) == {"a1": "M"}
    change(how, delete=[(KAPITAL, "a1")])
    assert stored_sizes(database) == {}


@HOW
def test_rc34e_c25_the_size_goes_in_the_same_transaction_as_the_listing(database, how):
    import db

    store(database, wanted("a1"))
    db.save_website_size("a1", "M", NOW)
    break_table(database, "website_sizes", operations=("DELETE",))
    before = listing_rows(database)
    with pytest.raises(sqlite3.IntegrityError):
        change(how, delete=[(VISVIM, "a1")])
    assert listing_rows(database) == before
    assert stored_sizes(database) == {"a1": "M"}


# ---------------------------------------------------------------- which pages


def chosen(now=NOW):
    import db
    from watch import website

    pages = website.pages_to_read(db.get_website_rows(), db.get_website_seller_rows(), now, brands=configured())
    return [tuple(found) for found in pages]


def ids(now=NOW):
    return [auction_id for _, auction_id, _ in chosen(now)]


def test_rc34e_c33_sizes_come_first_ending_soonest_then_the_due_sellers_in_todays_order(database):
    import db

    store(
        database,
        wanted("late", 1, hours=90), wanted("soon", 2, hours=2), wanted("never", 3, hours=None),
        wanted("middle", 4, hours=40),
        sized("new-early", 5, hours=10), sized("new-late", 6, hours=300), sized("old", 7, hours=500),
        sized("fresh", 8, hours=500),
    )
    db.save_website_seller(seller_id(7), NAME, 5, NOW - timedelta(days=9))
    db.save_website_seller(seller_id(8), NAME, 5, NOW - timedelta(days=1))
    assert ids() == ["soon", "middle", "late", "never", "new-late", "new-early", "old"]
    assert chosen()[0] == (AUCTION + "soon", "soon", seller_id(2))


def test_rc34e_c33_a_seller_covered_by_a_size_page_gets_no_page_of_their_own(database):
    store(database, wanted("needs", 1, hours=10), sized("later", 1, hours=300), sized("other", 2, hours=300))
    assert ids() == ["needs", "other"]


def test_rc34e_c31_every_listing_without_a_size_gets_a_page_also_of_one_seller(database):
    store(database, wanted("a1", 1, hours=10), wanted("a2", 1, hours=20))
    assert ids() == ["a1", "a2"]


def test_rc34e_c31_an_auction_of_two_brands_is_one_page(database):
    store(database, wanted("a1"), wanted("a1", brand=KAPITAL))
    assert ids() == ["a1"]


def test_rc34e_c32_a_title_with_a_size_needs_no_page_for_it(database):
    import db

    store(database, sized("a1"))
    db.save_website_seller(ONE, NAME, 5, NOW)
    assert chosen() == []


@pytest.mark.parametrize("size", ["M", None])
def test_rc34e_c35_a_page_that_was_read_is_not_opened_again_for_its_size(database, size):
    import db

    store(database, wanted("a1"))
    db.save_website_seller(ONE, NAME, 5, NOW)
    db.save_website_size("a1", size, NOW - timedelta(days=30))
    assert chosen() == []


@pytest.mark.parametrize("seller", [None, "bad/id", ""], ids=["none", "not-linkable", "empty"])
def test_rc34e_c37_a_listing_without_a_usable_seller_id_gets_a_page_for_its_size(database, seller):
    store(database, wanted("a1", seller))
    assert chosen() == [(AUCTION + "a1", "a1", None)]


def test_rc34e_c38_no_page_for_a_flea_market_listing(database):
    store(database, wanted("x1", url=FLEA + "x1"))
    assert chosen() == []


@pytest.mark.parametrize("over", [{"hours": -1}, {"missing": 1}], ids=["ended", "missing"])
def test_rc34e_c38_an_ended_or_missing_listing_is_one_page_to_learn_its_sale_not_its_size(database, over):
    import db
    from watch import website

    store(database, wanted("x1", **over))
    assert chosen() == [(AUCTION + "x1", "x1", seller_id(1))]
    assert website.sales_to_check(db.get_website_rows(), NOW, configured()) == {"x1"}


def test_rc34e_c34_the_cap_is_not_part_of_the_choice(database):
    store(database, *[wanted(f"a{number}", number) for number in range(61)])
    assert len(chosen()) == 61


def test_rc34e_c31_accessories_without_a_size_are_looked_up_too(database):
    store(database, wanted("a1", title="VISVIM リング"))
    assert ids() == ["a1"]


def test_rc34e_c22_a_brand_that_is_not_configured_gets_no_page_for_a_size(database):
    import db

    store(database, wanted("a1", brand="111"))
    db.save_website_seller(ONE, NAME, 5, NOW)
    assert chosen() == []


def test_rc34e_c39_without_listings_there_is_no_page(database):
    assert chosen() == []


# ---------------------------------------------------------------- the page


JACKET = "Visvim Jacket"


def lines_on_page(shop, title=NO_SIZE_TITLE, size=...):
    import db

    shop.store(wanted("a", title=title))
    if size is not ...:
        db.save_website_size("a", size, NOW)
    first = head_of(shop.page().document, "a")
    assert head_of(shop.get("/listings").document, "a") == first
    return first


def test_rc34e_c26_a_size_from_the_page_shows_on_the_size_line(shop):
    assert lines_on_page(shop, size="M") == [JACKET, "Size M"]


def test_rc34e_c26_the_titles_size_wins_over_the_pages(shop):
    assert lines_on_page(shop, title=SIZED_TITLE, size="M") == [JACKET, "Size 2"]


@pytest.mark.parametrize("size", [..., None], ids=["not-read", "read-without-size"])
def test_rc34e_c17_without_any_size_the_line_says_unknown(shop, size):
    assert lines_on_page(shop, size=size) == [JACKET, "Size unknown"]


def test_rc34e_c17_an_accessory_with_a_size_from_its_page_shows_it(shop):
    assert lines_on_page(shop, title="VISVIM リング", size="21")[1:] == ["Size 21"]


def test_rc34e_c29_a_bags_measurements_show(shop):
    assert lines_on_page(shop, title="VISVIM バッグ", size="58 x 32 x 20 cm")[1:] == ["Size 58 x 32 x 20 cm"]


def test_rc34e_c16_a_stored_size_is_escaped(shop):
    lines_on_page(shop, size='"><script>x</script>')
    text = shop.page().text
    assert "<script>x" not in text and "&lt;script&gt;x" in text


def test_rc34e_c21_when_the_rules_fail_a_stored_size_is_not_shown(shop, monkeypatch):
    from watch import short_title

    def broken(*args, **kwargs):
        raise ValueError("made-up")

    monkeypatch.setattr(short_title, "short_title", broken)
    assert lines_on_page(shop, size="M") == ["Visvim"]


def test_rc34e_c20_the_pages_script_keeps_a_size_from_the_page(shop):
    lines_on_page(shop, size="M")
    document = run_script(shop.page().text)[0][0]
    assert head_of(document, "a") == [JACKET, "Size M"]
