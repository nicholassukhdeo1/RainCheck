"""Skip words that apply to every brand: the [[negative_keywords]] list at the top of config/watches.toml (D104)."""
from datetime import date

import pytest

from rc24b_config import config_data, render_toml, write_config
from rc24b_html import make_listing
from test_rc26_one_email import three_brands
from test_rc30a_sellers import TRUSTED, results_of, run_stage
from test_rc30b_page_and_prices import CH, ch_data, listing as ch_listing


def committed():
    from watch.config import load_watch_config

    return load_watch_config().config


def load(tmp_path, data):
    from watch.config import load_watch_config

    return load_watch_config(write_config(tmp_path / "watches.toml", render_toml(data))).config


def rule(keyword, **more):
    return {"keyword": keyword, "reason": "r", "added": date(2026, 12, 23), **more}


def keyword_result(config, key, title):
    from watch.pipeline import build_shared_gates, run_shared_stage

    listing = make_listing(title=title, bidCount=1)
    (verdict,) = run_shared_stage((listing,), build_shared_gates(config, config.brands[key])).verdicts
    (result,) = [result for result in verdict.results if result.gate == "negative_keywords"]
    return result.reason


@pytest.mark.parametrize("key", list(committed().brands))
@pytest.mark.parametrize(
    "title, word",
    [
        # the two real listings seen on 2026-12-23
        ("CHROME HEARTS クロムハーツ ソックス 3足セット 靴下 新品", "靴下"),
        ("CHROME HEARTS Matty Boy リップソックス 2足セット クロムハーツ", "ソックス"),
        ("KAPITAL 靴下 スマイル", "靴下"),
        ("KAPITAL SMILE SOCKS", "socks"),
        ("ＳＯＣＫＳ", "socks"),
        ("ｿｯｸｽ 新品", "ソックス"),
        ("ソックススニーカーと ソックス 2点", "ソックス"),
        ("KAPITAL ホワイトソックス", "ソックス"),  # white socks, spelled like the White Sox
    ],
)
def test_socks_are_dropped_for_every_brand(key, title, word):
    assert keyword_result(committed(), key, title) == f"negative keyword {word}"


@pytest.mark.parametrize("key", list(committed().brands))
@pytest.mark.parametrize(
    "title",
    [
        "Rick Owens ソックススニーカー 42", "Rick Owens ソックスニーカー 42", "Rick Owens ソックスブーツ",
        "Rick Owens SOCKS SNEAKERS", "Rick Owens socks sneaker", "Rick Owens socks boots", "Rick Owens sock sneaker",
        "visvim ブーツ ソックス付き", "visvim ブーツ 靴下付き",
        "Rick Owens ソックス スニーカー 41", "Rick Owens ソックス ブーツ", "Rick Owens ソックスシューズ",
        "Rick Owens ソックスランナー", "Rick Owens SOCKS BOOT 41", "visvim ブーツ ソックス 付き", "visvim ブーツ 靴下 付き",
        "Rick Owens 靴 42",
    ],
)
def test_shoes_that_only_look_like_socks_or_come_with_a_pair_are_kept(key, title):
    assert keyword_result(committed(), key, title) == "no negative keyword"


def test_a_shared_word_applies_to_every_brand_next_to_the_brands_own_words(tmp_path):
    data = three_brands()
    data["negative_keywords"] = [rule("gizmo", unless=["gizmo box"])]
    data["brands"]["kapital"]["negative_keywords"] = [rule("widget")]
    config = load(tmp_path, data)
    for key in config.brands:
        assert keyword_result(config, key, "a gizmo") == "negative keyword gizmo"
        assert keyword_result(config, key, "a gizmo box") == "no negative keyword"
    assert keyword_result(config, "kapital", "a widget") == "negative keyword widget"
    assert keyword_result(config, "undercover", "a widget") == "no negative keyword"


def test_a_config_without_shared_words_still_loads(tmp_path):
    assert load(tmp_path, config_data()).negative_keywords == ()


def test_repeated_shared_words_are_rejected_also_when_a_brand_has_them(tmp_path):
    from watch.config import WatchConfigError

    data = config_data()
    data["negative_keywords"] = [rule("gizmo"), rule("ＧＩＺＭＯ"), rule("other")]
    data["brands"]["rick_owens"]["negative_keywords"] = [rule("widget"), rule("OTHER")]
    with pytest.raises(WatchConfigError) as caught:
        load(tmp_path, data)
    message = str(caught.value)
    assert "- negative_keywords[1].keyword: keywords must not repeat" in message
    assert "- brands.rick_owens.negative_keywords[1].keyword: keyword is already in the shared negative_keywords" in message


# ---------------------------------------------------------------- trusted sellers (D104)


def trusted_verdict(config, key, title):
    """The store's listing, filed as a Chrome Hearts item outside the watched categories, at 1,000 yen."""
    from watch.pipeline import build_shared_gates

    found = ch_listing(seller_id=TRUSTED, tag=CH, title=title, price=1000, bidCount=1)
    (verdict,) = run_stage(build_shared_gates(config, config.brands[key]), found).verdicts
    return verdict


def trusting_config(tmp_path):
    data = ch_data(trusted=True)
    data["negative_keywords"] = [rule("ソックス", unless=["ソックス付き"])]
    data["brands"]["chrome_hearts"]["negative_keywords"] = [rule("widget")]
    return load(tmp_path, data)


@pytest.mark.parametrize("title", ["クロムハーツ ソックス", "クロムハーツ widget ソックス"])
def test_a_trusted_sellers_socks_are_dropped_whichever_brand_finds_them(tmp_path, title):
    config = trusting_config(tmp_path)
    for key in ("chrome_hearts", "rick_owens"):
        verdict = trusted_verdict(config, key, title)
        assert not verdict.passed
        assert results_of(verdict)["negative_keywords"].reason == "negative keyword ソックス"


@pytest.mark.parametrize(
    "title, reason",
    [
        ("クロムハーツ widget", "trusted seller, skipped: negative keyword widget"),
        ("クロムハーツ widget ソックス付き", "trusted seller, skipped: negative keyword widget"),
        ("クロムハーツ リング", "no negative keyword"),
    ],
)
def test_a_trusted_seller_still_skips_the_brands_own_words_and_every_other_rule(tmp_path, title, reason):
    verdict = trusted_verdict(trusting_config(tmp_path), "chrome_hearts", title)
    assert verdict.passed
    assert results_of(verdict)["negative_keywords"].reason == reason
