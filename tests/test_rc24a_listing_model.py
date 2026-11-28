"""RC-24a Listing and Category model contracts (criteria 9, 45-47)."""
from datetime import datetime, timedelta, timezone

import pytest


def valid_listing_kwargs():
    from watch.listing import Category

    return {
        "auction_id": "a1",
        "url": "https://auctions.yahoo.co.jp/jp/auction/a1",
        "title": "Rick Owens test",
        "bid_count": 3,
        "price_yen": 1000,
        "buy_now_price_yen": None,
        "is_fixed_price": None,
        "is_fleamarket": False,
        "end_time": None,
        "image_url": None,
        "category": Category(id=1, name="Shoes"),
        "category_path": (Category(id=0, name="Root"),),
        "seller_id": None,
        "seller_type": None,
        "watch_count": None,
    }


@pytest.mark.parametrize("field,value", [
    ("bid_count", "3"), ("bid_count", True), ("bid_count", 2.0),
    ("price_yen", "100"), ("is_fleamarket", 1),
    ("end_time", "2026-11-28T13:22:47+00:00"),
    ("category_path", []),
])
def test_rc24a_c45_listing_rejects_coercion_and_wrong_container_types(field, value):
    import pydantic
    from watch.listing import Listing

    kwargs = valid_listing_kwargs()
    kwargs[field] = value
    with pytest.raises(pydantic.ValidationError) as error:
        Listing(**kwargs)
    if field == "bid_count":
        assert error.value.errors()[0]["loc"] == ("bid_count",)


@pytest.mark.parametrize("field,value", [
    ("bid_count", -1), ("price_yen", 0), ("buy_now_price_yen", 0),
    ("watch_count", -1), ("auction_id", "../x"), ("auction_id", ""),
    ("title", "   "), ("title", "\ud800"), ("seller_id", " "),
    ("end_time", datetime(2026, 11, 28)),
])
def test_rc24a_c46_listing_rejects_invalid_constraints(field, value):
    import pydantic
    from watch.listing import Listing

    kwargs = valid_listing_kwargs()
    kwargs[field] = value
    with pytest.raises(pydantic.ValidationError):
        Listing(**kwargs)


def test_rc24a_c9_listing_and_nested_category_are_frozen():
    import pydantic
    from watch.listing import Category, Listing

    listing = Listing(**valid_listing_kwargs())
    old_bid_count = listing.bid_count
    with pytest.raises(pydantic.ValidationError):
        listing.bid_count = 5
    assert listing.bid_count == old_bid_count
    for field in Listing.model_fields:
        with pytest.raises(pydantic.ValidationError):
            setattr(listing, field, getattr(listing, field))
    with pytest.raises(pydantic.ValidationError):
        listing.category.name = "Changed"
    with pytest.raises(pydantic.ValidationError):
        Category(id=1, name="Shoes").name = "Changed"


def test_rc24a_c46_category_constraints_extra_fields_and_required_fields():
    import pydantic
    from watch.listing import Category, Listing

    for kwargs in ({"id": True, "name": "x"}, {"id": 1, "name": ""}):
        with pytest.raises(pydantic.ValidationError):
            Category(**kwargs)
    with pytest.raises(pydantic.ValidationError):
        Category(id=1, name="x", extra="forbidden")
    extra = valid_listing_kwargs()
    extra["display_name"] = "x"
    with pytest.raises(pydantic.ValidationError):
        Listing(**extra)
    missing = valid_listing_kwargs()
    del missing["seller_id"]
    with pytest.raises(pydantic.ValidationError):
        Listing(**missing)


def test_rc24a_c47_title_normalization_utc_conversion_and_hash_equality():
    from watch.listing import Listing

    kwargs = valid_listing_kwargs()
    kwargs["title"] = "  Rick Owens  "
    kwargs["end_time"] = datetime(2026, 11, 28, 22, 22, 47,
                                  tzinfo=timezone(timedelta(hours=9)))
    first = Listing(**kwargs)
    second = Listing(**kwargs)
    assert first.title == "Rick Owens"
    assert first.end_time == datetime(2026, 11, 28, 13, 22, 47, tzinfo=timezone.utc)
    assert first.end_time.tzinfo is timezone.utc
    assert first == second
    assert hash(first) == hash(second)
