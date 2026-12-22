"""The brands in the committed config/watches.toml: each one's settings, and one watch job per brand."""
import pytest

from rc24b_html import category_path, make_listing

WOMENS_KAPITAL = 2084228066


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


@pytest.mark.parametrize("brand_key", ["kapital", "number_nine"])
def test_the_rick_owens_lookalike_word_does_not_apply_to_the_added_brands(brand_key):
    # 和風 ("Japanese-style") is an ordinary description, not a lookalike marker, for these brands
    assert _passes(brand_key, make_listing(title="和風 ジャケット", bidCount=1))


def test_a_general_womens_category_is_dropped_for_every_brand():
    path = category_path((23000, "ファッション"), (23288, "レディースファッション"))
    item = make_listing(title="Jacket", bidCount=1, categoryPath=path, category=path[-1])
    assert not any(_passes(key, item) for key in _config().brands)
