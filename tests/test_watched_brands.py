"""The brands in the committed config/watches.toml: each one's settings and what its gates keep."""
import pytest

from rc24b_html import category_path
from rc24b_html import make_listing as _make_listing

WOMENS_KAPITAL = 2084228066
WOMENS_UNDERCOVER = 2084050751
MENS_FASHION = (23176, "メンズファッション")


def make_listing(**record):
    # RC-30c: the committed config bans sellers, which also removes a listing whose seller is unknown.
    # Without a seller every "is dropped" assertion here would hold for that reason alone.
    return _make_listing(seller={"userId": "MadeUpSellerForTheseTests123"}, **record)


def _config():
    from watch.config import load_watch_config

    return load_watch_config().config


def _passes(brand_key, listing):
    from watch.pipeline import build_shared_gates, run_shared_stage

    config = _config()
    (verdict,) = run_shared_stage((listing,), build_shared_gates(config, config.brands[brand_key])).verdicts
    return verdict.passed


@pytest.mark.parametrize(
    "key, name, brand_id, womens_ids",
    [
        ("kapital", "Kapital", "106095", (WOMENS_KAPITAL,)),
        ("number_nine", "Number Nine", "115256", ()),
        ("visvim", "Visvim", "105731", ()),
        ("vetements", "Vetements", "164094", ()),
    ],
)
def test_added_brand_settings(key, name, brand_id, womens_ids):
    brand = _config().brands[key]
    assert (brand.name, brand.yahoo_brand_id, brand.womens_category_ids) == (name, brand_id, womens_ids)
    assert brand.negative_keywords == ()


def test_kapital_drops_its_womens_category_and_keeps_the_others():
    def listing(category_id, name):
        path = category_path((23000, "ファッション"), (2084228064, "キャピタル"), (category_id, name))
        return make_listing(title="KAPITAL キャピタル ジャケット", bidCount=2, categoryPath=path, category=path[-1])

    assert not _passes("kapital", listing(WOMENS_KAPITAL, "女性用"))
    assert _passes("kapital", listing(2084228065, "男性用"))
    assert _passes("kapital", listing(2084228067, "その他"))


@pytest.mark.parametrize("brand_key", ["kapital", "number_nine", "visvim", "vetements"])
def test_the_rick_owens_lookalike_word_does_not_apply_to_the_added_brands(brand_key):
    # 和風 ("Japanese-style") is an ordinary description, not a lookalike marker, for these brands
    assert _passes(brand_key, make_listing(title="和風 ジャケット", bidCount=1, brandId=int(_config().brands[brand_key].yahoo_brand_id)))


def test_visvim_keeps_the_categories_yahoo_has_under_it():
    # Yahoo has men's, bags, shoes, and other under visvim, and no women's category
    for category_id, name in [(2084237991, "男性用"), (2084237997, "かばん、バッグ"), (2084237998, "靴"), (2084237999, "その他")]:
        path = category_path((23000, "ファッション"), (2084227883, "visvim"), (category_id, name))
        assert _passes("visvim", make_listing(title="visvim", bidCount=1, categoryPath=path, category=path[-1])), name


@pytest.mark.parametrize(
    "section, womens",
    [
        (None, (23288, "レディースファッション")),
        ((2084012466, "靴下"), (42187, "女性用")),
        ((2, "帽子"), (42188, "女性用")),
        ((23140, "アクセサリー、時計"), (2084005359, "レディースアクセサリー")),
    ],
)
def test_a_general_womens_category_is_dropped_for_every_brand(section, womens):
    def passing(*tail):
        # RC-30c: Chrome Hearts keeps only its watched categories, so the path is in one of them
        path = category_path((23000, "ファッション"), MENS_FASHION, *tail)
        config = _config()
        # Tagged with each brand and priced above every minimum, so only the category can drop it.
        return [
            key
            for key, brand in config.brands.items()
            if _passes(
                key,
                make_listing(
                    title="Item", bidCount=1, price=50000, brandId=int(brand.yahoo_brand_id),
                    categoryPath=path, category=path[-1],
                ),
            )
        ]

    parents = (section,) if section else ()
    assert passing(*parents, womens) == []
    assert passing(*parents, (1, "男性用")) == list(_config().brands)


def test_undercover_settings():
    brand = _config().brands["undercover"]
    assert (brand.name, brand.yahoo_brand_id, brand.womens_category_ids) == ("Undercover", "103696", (WOMENS_UNDERCOVER,))
    assert brand.min_price_yen == 8000
    assert [rule.keyword for rule in brand.negative_keywords] == ["adidas", "アディダス", "gu", "ジーユー"]


def test_only_undercover_has_a_minimum_price():
    assert [key for key, brand in _config().brands.items() if brand.min_price_yen is not None] == ["undercover"]


@pytest.mark.parametrize(
    "title, price, passed",
    [
        ("【魔女期】UNDER COVERISM ウールトラッカージャケット", 10249, True),
        ("UNDERCOVER ワイヤー ツイード パンツ", 8000, True),
        ("アンダーカバー Tシャツ SIZE M USED", 7999, False),
        ("adidas MA-1 フライトジャケット", 50000, False),
        ("UNDERCOVER × アディダス ジャケット", 50000, False),
        ("GU×UNDERCOVER ダブル ライダース", 50000, False),
        ("ジーユー×アンダーカバー コラボ", 50000, False),
        # Nick keeps the Vans collabs; the minimum price still applies to them
        ("UNDERCOVER VANS アンダーカバー バンズ スリッポン", 8000, True),
        ("UNDERCOVER VANS アンダーカバー バンズ スリッポン", 21, False),
        # "gu" must match only as a whole word
        ("UNDERCOVER GUITAR Tシャツ", 9000, True),
    ],
)
def test_undercover_keeps_and_drops_the_right_listings(title, price, passed):
    assert _passes("undercover", make_listing(title=title, price=price, bidCount=2)) is passed


def test_undercover_drops_its_womens_category():
    path = category_path((23000, "ファッション"), (2084048655, "アンダーカバー"), (WOMENS_UNDERCOVER, "女性用"))
    assert not _passes("undercover", make_listing(title="UNDERCOVER", price=20000, bidCount=2, categoryPath=path, category=path[-1]))
