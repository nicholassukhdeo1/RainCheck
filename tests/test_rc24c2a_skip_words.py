"""RC-24c2a: the lines nobody wants from Rick Owens (docs/specs/RC-24c2-types-and-skip-lists.md, criteria 1 to 5)."""
import json
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from rc24b_html import make_listing

ROOT = Path(__file__).resolve().parents[1]
SAVED_PAGE = ROOT / "tests" / "fixtures" / "rc24" / "most_bid_rick_owens_2026-11-28.html"
LABELED = ROOT / "eval" / "sneaker_labeling"
WORDS = ["hexa", "adidas", "アディダス", "veja", "ヴェジャ", "converse", "コンバース"]
PASSES = "no negative keyword"


def _config():
    from watch.config import load_watch_config

    return load_watch_config().config


def _stage(listings):
    from watch.pipeline import build_shared_gates, run_shared_stage

    config = _config()
    return run_shared_stage(listings, build_shared_gates(config, config.brands["rick_owens"]))


def _keyword_results(stage):
    return {
        verdict.listing.auction_id: result.reason
        for verdict in stage.verdicts
        for result in verdict.results
        if result.gate == "negative_keywords"
    }


def _reason(title):
    (reason,) = _keyword_results(_stage((make_listing(title=title, bidCount=1),))).values()
    return reason


def test_c1_the_seven_words_follow_the_lookalike_word_and_each_says_why_and_since_when():
    rules = _config().brands["rick_owens"].negative_keywords
    assert [rule.keyword for rule in rules] == ["風", *WORDS]
    for rule in rules[1:]:
        assert rule.reason.strip() and rule.added == date(2026, 12, 23) and rule.unless == ()


def test_c1_no_other_brand_gets_them():
    words = {key: [rule.keyword for rule in brand.negative_keywords] for key, brand in _config().brands.items()}
    del words["rick_owens"]
    assert {key: found for key, found in words.items() if found} == {
        "undercover": ["adidas", "アディダス", "gu", "ジーユー"],
        "chrome_hearts": ["風"],
    }


@pytest.mark.parametrize(
    "title, reason",
    [
        ("RickOwens BY2932 ADIDAS LEVEL RUNNER HIGH アディダス レベルランナー スニーカー", "negative keyword adidas"),
        ("VEJA × Rick Owens PERFORMANCE RUNNER 41 ニット スニーカー 26.5", "negative keyword veja"),
        ("★Rick Owens★adidas リックオウエンス SUPERSTAR ANKLE BOOT", "negative keyword adidas"),
        # The whole brand is blocked, so the pants that only name adidas go too (D80).
        ("Rick Owens DRKSHDW Mastdon Cut Pants ☆Champion Adidas カーゴパンツ", "negative keyword adidas"),
        ("リックオウエンス アディダス ランナー", "negative keyword アディダス"),
        ("リックオウエンス ヴェジャ ランナー", "negative keyword ヴェジャ"),
        ("Rick Owens DRKSHDW CONVERSE TURBODRK", "negative keyword converse"),
        ("リックオウエンス コンバース ターボダーク", "negative keyword コンバース"),
        ("Rick Owens ＨＥＸＡ", "negative keyword hexa"),
        ("新品 42 リックオウエンス RICK OWENS クリーパー レザーブーツ デニム スニーカー Tシャツ", PASSES),
        ("【正規品】リックオウエンス ゲスランナー 美品 Rick Owens", PASSES),
        ("Rick Owens HEXAGON tee", PASSES),
        ("Rick Owens ヘキサゴン", PASSES),
    ],
)
def test_c2_c4_titles(title, reason):
    assert _reason(title) == reason


def test_c3_on_the_saved_page_only_the_adidas_runner_is_newly_removed_and_the_review_page_shows_it():
    from watch.review_page import render_review_page
    from watch.yahoo_source import parse_page

    stage = _stage(parse_page(SAVED_PAGE.read_text(encoding="utf-8")).listings)
    removed = {key: reason for key, reason in _keyword_results(stage).items() if reason != PASSES}
    assert len(stage.verdicts) == 14
    assert removed.pop("g1253587518") == "negative keyword adidas"
    assert set(removed.values()) <= {"negative keyword 風"}
    page = render_review_page(
        stage, yahoo_brand_id="103538", started_at=datetime(2026, 12, 23, tzinfo=timezone.utc)
    )
    assert 'data-auction-id="g1253587518"' in page and "negative keyword adidas" in page


def test_c5_over_the_labeled_titles_the_words_match_24_and_almost_all_are_unwanted():
    from watch import keywords

    titles = {row["id"]: row["t"] for row in json.loads((LABELED / "sold_rick_owens.json").read_text(encoding="utf-8"))}
    labels = [json.loads(line) for line in (LABELED / "labels_v2.jsonl").read_text(encoding="utf-8").splitlines()]
    words = [rule.keyword for rule in _config().brands["rick_owens"].negative_keywords if rule.keyword != "風"]
    matched = Counter(
        row["label"]
        for row in labels
        if any(keywords.keyword_spans(keywords.normalize_text(titles[row["auction_id"]]), word) for word in words)
    )
    assert matched == {"undesirable": 21, "replica": 1, "yes": 1, "yes_ugly_color": 1}
