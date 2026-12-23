"""RC-34a criterion 1: Yahoo's goodRating is read as the listing's seller rating (docs/specs/RC-34-website.md)."""
import pytest

from rc24_pages import make_page, make_record
from watch.yahoo_source import check_record, parse_page

SELLER = "MadeUpRatingSeller5Kd8"


def record(**seller):
    return make_record(seller={"userId": SELLER, **seller})


@pytest.mark.parametrize("rating", ["99.8%", "100%", "0%", "98%"])
def test_rc34_c1_a_percentage_is_read_as_the_rating(rating):
    listing = check_record(record(goodRating=rating)).listing
    assert listing.seller_rating == rating
    assert listing.seller_id == SELLER


@pytest.mark.parametrize(
    "rating",
    ["101%", "100.1%", "-1%", "good", "99.8", "%", "", "nan%", "inf%", "99.8%%", "９９.８%", "99.8 %", "99.123%", "100.00000000001%", 99.8, 100, None, True, ["99%"], {"a": 1}],
    ids=repr,
)
def test_rc34_c1_a_rating_of_another_shape_is_none_and_the_listing_is_still_read(rating):
    checked = check_record(record(goodRating=rating))
    assert checked.listing is not None, checked.failed_fields
    assert checked.listing.seller_rating is None
    assert checked.listing.seller_id == SELLER


@pytest.mark.parametrize(
    "overrides",
    [{"seller": {"userId": SELLER}}, {"seller": {}}, {"seller": None}, {"seller": "nobody"}, {}],
    ids=["no-goodRating", "empty-seller", "null-seller", "text-seller", "no-seller"],
)
def test_rc34_c1_a_missing_rating_is_none_and_the_listing_is_still_read(overrides):
    listing = check_record(make_record(**overrides)).listing
    assert listing is not None
    assert listing.seller_rating is None


def test_rc34_c1_a_rating_is_read_even_without_a_seller_id():
    listing = check_record(make_record(seller={"goodRating": "97.5%"})).listing
    assert (listing.seller_id, listing.seller_rating) == (None, "97.5%")


def test_rc34_c1_a_bad_rating_never_drops_a_listing_from_a_page():
    page = parse_page(make_page([
        record(goodRating="99.8%") | {"auctionId": "a1"},
        record(goodRating=12) | {"auctionId": "a2"},
    ]))
    assert [(listing.auction_id, listing.seller_rating) for listing in page.listings] == [("a1", "99.8%"), ("a2", None)]
    assert page.invalid_count == 0


def test_rc34_c1_the_listing_model_defaults_the_rating_to_none():
    from watch.listing import Listing

    assert "seller_rating" in Listing.model_fields
    assert Listing.model_fields["seller_rating"].default is None
