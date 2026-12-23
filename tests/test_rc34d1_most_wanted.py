"""RC-34d1 criteria 11 to 16: the Most wanted order (docs/specs/RC-34d-bids-order-sellers.md)."""
import pytest

from rc34b_helpers import DAY2, listings, price_of, served  # noqa: F401
from rc34d_helpers import MIXED, WANTED, choose, listing, moments, order


def rows(*listings_in_ending_order):
    """(name, price, bids) in the order of ending soonest."""
    return [{"auction_id": name, "price_yen": price, "bid_count": bids} for name, price, bids in listings_in_ending_order]


def wanted(*given):
    from watch import website

    return "".join(row["auction_id"] for row in website.most_wanted(rows(*given)))


def on_the_page(served, *stored):
    served.store(*stored)
    return order(moments(served.page().text, choose(WANTED))[-1])


# ---------------------------------------------------------------- criterion 11


def test_rc34d_c11_the_three_listings_of_the_example_come_in_the_order_shown():
    assert wanted(("x", 50000, 20), ("y", 90000, 5), ("z", 10000, 1)) == "xyz"
    assert wanted(("z", 10000, 1), ("x", 50000, 20), ("y", 90000, 5)) == "xyz"


def test_rc34d_c11_the_example_on_the_page(served):
    assert on_the_page(served, listing("z", 10000, 1, 1), listing("x", 50000, 20, 2), listing("y", 90000, 5, 3)) == "xyz"


def test_rc34d_c11_the_two_equal_scores_of_the_example_follow_ending_soonest():
    assert wanted(("y", 90000, 5), ("x", 50000, 20), ("z", 10000, 1)) == "yxz"


def test_rc34d_c11_the_given_rows_are_returned_and_the_given_list_is_not_changed():
    from watch import website

    given = rows(("z", 10000, 1), ("x", 50000, 20))
    before = list(given)
    result = website.most_wanted(given)
    assert given == before
    assert [id(row) for row in result] == [id(given[1]), id(given[0])]


# ---------------------------------------------------------------- criterion 12


def test_rc34d_c12_the_highest_price_with_the_most_bids_is_first():
    given = (("a", 100, 1), ("b", 500, 9), ("c", 900, 30), ("d", 300, 29), ("e", 800, 2))
    assert wanted(*given)[0] == "c"


def test_rc34d_c12_equal_listings_are_ordered_by_ending_soonest():
    assert wanted(("c", 100, 1), ("a", 500, 5), ("b", 500, 5)) == "abc"
    assert wanted(("c", 100, 1), ("b", 500, 5), ("a", 500, 5)) == "bac"


def test_rc34d_c12_equal_scores_are_exactly_equal_so_ending_soonest_decides():
    # a and d have the same product (price 3 x bids 3, and 9 x 1); square roots of floats would differ here
    given = (("a", 100, 3), ("b", 100, 4), ("c", 100, 4), ("d", 500, 1), ("e", 300, 5))
    result = wanted(*given)
    assert result.index("a") < result.index("d")


def test_rc34d_c12_a_listing_ties_with_itself_so_the_lowest_on_one_side_is_ranked_by_the_other():
    # a and b have the lowest price: without counting itself both would score 0 and keep their places
    assert wanted(("a", 100, 1), ("b", 100, 5), ("c", 200, 3)) == "cba"


def test_rc34d_c12_the_two_shares_are_multiplied_not_averaged():
    given = (("a", 500, 1), ("b", 300, 3), ("c", 100, 5), ("d", 200, 2), ("e", 400, 4))
    assert wanted(*given) == "ebacd"


# ---------------------------------------------------------------- criterion 13


def test_rc34d_c13_raising_only_the_top_price_tenfold_changes_no_place():
    given = [("a", 100000, 2), ("b", 40000, 30), ("c", 9000, 81), ("d", 70000, 12), ("e", 500, 1)]
    raised = [("a", 1000000, 2), *given[1:]]
    assert wanted(*given) == wanted(*raised)


# ---------------------------------------------------------------- criterion 14


@pytest.mark.parametrize(
    "given, expected",
    [
        ([], ""),
        ([("a", 100, 1)], "a"),
        ([("a", 100, 0)], "a"),
        ([("a", 100, None)], "a"),
        ([("c", 500, 2), ("a", 500, 2), ("b", 500, 2)], "cab"),
        ([("c", 1, None), ("a", 900, None), ("b", 5, None)], "cab"),
    ],
    ids=["none", "one", "one-without-bids", "one-unknown", "all-equal", "none-known"],
)
def test_rc34d_c14_the_small_cases_give_an_order_without_an_error(given, expected):
    assert wanted(*given) == expected


@pytest.mark.parametrize(
    "stored",
    [
        [listing("a", 100, 1, 1)],
        [listing("a", 500, 2, 1), listing("b", 500, 2, 2)],
        [listing("a", 100, None, 1), listing("b", 500, None, 2)],
    ],
    ids=["one", "all-equal", "none-known"],
)
def test_rc34d_c14_the_small_cases_on_the_page(served, stored):
    assert on_the_page(served, *stored) == "".join(row["auction_id"] for row in stored)


# ---------------------------------------------------------------- criterion 15


def test_rc34d_c15_listings_with_an_unknown_count_do_not_change_the_places_of_the_others():
    every = [(name, price, bids) for name, (price, bids, _) in MIXED.items()]
    known = [entry for entry in every if entry[2] is not None]
    assert wanted(*known) == "gdaec"
    assert wanted(*every) == "gdaecbf"  # the unknown ones are last, by ending soonest


def test_rc34d_c15_many_unknown_listings_with_extreme_prices_move_nobody():
    known = [("x", 50000, 20), ("y", 90000, 5), ("z", 10000, 1)]
    unknown = [(name, price, None) for name, price in zip("ghijk", (1, 2, 60000, 70000, 80000))]
    assert wanted(*unknown, *known) == "xyzghijk"


# ---------------------------------------------------------------- criterion 16


def test_rc34d_c16_an_uncertain_listing_is_placed_by_its_stored_price_and_bids(served):
    assert on_the_page(
        served, listing("a", 100, 1, 1), listing("b", 900, 40, 2, missing=1), listing("c", 500, 5, 3),
    ) == "bca"


def test_rc34d_c16_a_listing_found_by_two_brands_counts_once(served):
    # counting b twice would give c, b, a
    stored = [listing("a", 1000, 6, 1), listing("b", 2000, 3, 2), listing("c", 2000, 5, 3)]
    assert on_the_page(served, *stored, listing("b", 2000, 3, 2, brand="222")) == "cab"


def test_rc34d_c16_the_count_and_price_that_are_shown_are_the_ones_used(served):
    # the newer read of b, by the second brand, puts it first; its older read would not
    served.store(
        listing("a", 500, 5, 1), listing("b", 100, 1, 2), listing("b", 900, 40, 2, brand="222", read_at=_later()),
    )
    last = moments(served.page().text, choose(WANTED))[-1]
    assert order(last) == "ba"
    assert price_of(listings(last.document)[0]) == "¥900"


def _later():
    from datetime import timedelta

    from rc34b_helpers import NOW

    return NOW - timedelta(minutes=1)
