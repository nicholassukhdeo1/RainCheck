"""Supreme under Nick's two price and bid buckets (D105, D106)."""
import pytest

from rc24b_html import category_path, make_listing as _make_listing

SUPREME = 106605
FASHION = category_path((23000, "ファッション"), (23176, "メンズファッション"))
SNEAKERS = category_path((23000, "ファッション"), (2084005062, "メンズシューズ"), (23230, "スニーカー"))
DRINKS = category_path((23976, "食品、飲料"), (1, "ブランデー"))
SELLER = "MadeUpSellerForTheseTests123"


def config():
    from watch.config import load_watch_config

    return load_watch_config().config


def verdict(price, bids, title="Supreme ジャケット", path=FASHION, seller=SELLER, brand="supreme", **fields):
    from watch.pipeline import build_shared_gates, run_shared_stage

    loaded = config()
    listing = _make_listing(
        title=title, price=price, bidCount=bids, categoryPath=path, category=path[-1],
        seller={"userId": seller} if seller else None, **fields,
    )
    return run_shared_stage((listing,), build_shared_gates(loaded, loaded.brands[brand])).verdicts


def passes(*args, **kwargs):
    (found,) = verdict(*args, **kwargs)
    return found.passed


def test_supremes_settings():
    brand = config().brands["supreme"]
    assert (brand.name, brand.yahoo_brand_id) == ("Supreme", str(SUPREME))
    assert brand.name_searches == ("supreme", "シュプリーム", "シュープリーム")
    assert brand.min_price_yen is None and brand.negative_keywords == () and brand.trusted_sellers == ()
    assert not brand.strict_everywhere


@pytest.mark.parametrize(
    "price, bids, kept",
    [
        (25250, 1, True),  # the first bucket includes its limit
        (25249, 1, False),
        (25249, 20, False),
        (75000, 1, True),
        (20001, 21, True),  # the second bucket is over 20,000 yen with more than 20 bids
        (20000, 21, False),
        (20001, 20, False),
        (22005, 36, True),  # the down parka seen on 2026-12-23
        (3060, 90, False),
    ],
)
def test_a_listing_needs_one_of_the_two_buckets(price, bids, kept):
    assert passes(price, bids, brandId=SUPREME) is kept


def test_a_listing_without_bids_is_never_kept():
    assert verdict(90000, 0, brandId=SUPREME) == ()


@pytest.mark.parametrize(
    "title", ["Supreme × Nike SB Dunk High", "シュプリーム ダンク", "シュープリーム スニーカー"]
)
def test_an_untagged_listing_is_kept_only_in_a_clothing_section_and_with_the_name(title):
    assert passes(37500, 22, title=title, path=SNEAKERS, brandId=None)
    assert not passes(37500, 22, title=title, path=DRINKS, brandId=None)
    assert not passes(37500, 22, title="NIKE SB Dunk High", path=SNEAKERS, brandId=None)


def test_the_shared_rules_still_apply():
    assert not passes(30000, 30, title="Supreme ソックス", brandId=SUPREME)
    assert not passes(30000, 30, seller=None, brandId=SUPREME)
    womens = category_path((23000, "ファッション"), (23288, "レディースファッション"))
    assert not passes(30000, 30, path=womens, brandId=SUPREME)


def test_supremes_buckets_do_not_reach_other_brands():
    # Kapital has no price rule, also for a cheap collab that Supreme's own rules drop
    title = "Supreme × KAPITAL ジャケット"
    assert passes(5000, 1, title=title, brand="kapital", brandId=106095)
    assert not passes(5000, 1, title=title, brandId=SUPREME)
