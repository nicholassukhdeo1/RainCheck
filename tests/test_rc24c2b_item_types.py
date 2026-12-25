"""RC-24c2b: every listing in the email shows its item type, and nothing is removed
(docs/specs/RC-24c2-types-and-skip-lists.md, criteria 6 to 17).

Test names carry the criterion they cover. Seller IDs are made up, Yahoo's pages, the sender, and the photos
are fakes, and the database is a fresh temporary file.
"""
import importlib.util
import inspect
import json
import re
from datetime import date
from pathlib import Path

import pytest

from rc24b_config import config_data, install_test_config, render_toml, write_config
from rc24b_html import category_path, fixture_listings, make_listing
from rc24c1_helpers import NOW, db_rows, emailed, html_rows, text_rows, with_bids_record
from rc24_pages import make_page
from test_rc26_one_email import (  # noqa: F401  (env is a fixture)
    ALL, EMAIL, KAPITAL, RICK, UNDERCOVER, env, three_brands,
)
from test_rc30a_sellers import TRUSTED, entry, results_of, run_stage
from test_rc30b_page_and_prices import CH, MEN_PATH, ch_data, gates_for, listing as ch_listing

ROOT = Path(__file__).resolve().parents[1]
LABELED = ROOT / "eval" / "sneaker_labeling"
TYPES = ("shoes", "bottoms", "tops", "bags", "accessories")
SOURCES = ("category", "title word", "title words conflict", "category disagrees with title", "no clue")
REASON = re.compile(rf"({'|'.join(TYPES)}|unsure) \(({'|'.join(SOURCES)})\)")

RICK_SHOES = (
    "ramones", "ラモーンズ", "geobasket", "ジオバス", "bumper", "バンパー", "dunk", "dunks", "ダンク", "strobe",
    "vintage sneaks", "vintage sneakers", "jumbolace", "ジャンボレース", "runner", "ランナー",
)
RICK_BOTTOMS = ("detroit", "デトロイト", "creatch", "クリーチ", "pods", "ポッズ", "bela", "ベラ")

RICK_PATH = "ブランド別 > り > リックオウエンス > 男性用"
SHOE_PATH = "メンズシューズ > スニーカー"
SELLER = "MadeUpSellerForTheseTests123"


def path_of(text):
    """A Yahoo category path written the way the labeled data writes it."""
    return category_path(*[(100 + index, name) for index, name in enumerate(text.split(" > "))]) if text else []


def item(title, category=RICK_PATH, **fields):
    path = path_of(category)
    return make_listing(title=title, categoryPath=path, category=path[-1] if path else None, **fields)


def committed():
    from watch.config import load_watch_config

    return load_watch_config().config


def rick_words():
    return committed().brands["rick_owens"].type_words


def answer(words, title, category=RICK_PATH):
    from watch.item_type import TypeRule

    found = TypeRule(words).classify(item(title, category))
    return found.item_type, found.source


def load(tmp_path, data):
    from watch.config import load_watch_config

    return load_watch_config(write_config(tmp_path / "rc24c2b.toml", render_toml(data))).config


# ---------------------------------------------------------------- the interface and the committed words


def test_c6_the_five_types_in_order():
    from watch.item_type import ITEM_TYPES

    assert ITEM_TYPES == TYPES


def test_c6_the_committed_type_words_are_rick_owens_only_and_exactly_the_spec_lists():
    words = {key: dict(brand.type_words) for key, brand in committed().brands.items()}
    assert words.pop("rick_owens") == {"shoes": RICK_SHOES, "bottoms": RICK_BOTTOMS}
    assert words == {key: {} for key in words}


def test_c6_loaded_type_words_cannot_be_changed(tmp_path):
    data = config_data()
    data["brands"]["rick_owens"]["type_words"] = {"shoes": ["ramones"]}
    brand = load(tmp_path, data).brands["rick_owens"]
    assert brand.type_words["shoes"] == ("ramones",)
    with pytest.raises((TypeError, AttributeError)):
        brand.type_words["bottoms"] = ("pods",)
    with pytest.raises((TypeError, AttributeError, KeyError)):
        del brand.type_words["shoes"]
    with pytest.raises(ValueError):
        brand.type_words = {}


# ---------------------------------------------------------------- criterion 6: stuffed titles


@pytest.mark.parametrize(
    "title, item_type",
    [
        ("新品 42 リックオウエンス RICK OWENS クリーパー レザーブーツ デニム スニーカー Tシャツ", None),
        ("【正規品】リックオウエンス ゲスランナー 美品", "shoes"),
        ("RickOwens BY2932 ADIDAS LEVEL RUNNER HIGH アディダス レベルランナー スニーカー", "shoes"),
        ("VEJA × Rick Owens PERFORMANCE RUNNER 41 ニット スニーカー 26.5", None),
        ("★Rick Owens★adidas リックオウエンス SUPERSTAR ANKLE BOOT", "shoes"),
        ("Rick Owens DRKSHDW Mastdon Cut Pants サイズXS Black ☆Champion Adidas カーゴパンツ ブラック", "bottoms"),
    ],
    ids=["boots", "geth", "level-runner", "veja", "superstar", "champion-pants"],
)
def test_c6_stuffed_titles(title, item_type):
    assert answer(rick_words(), title)[0] == item_type


# ---------------------------------------------------------------- criterion 7: each step of the rule


@pytest.mark.parametrize(
    "category, title, item_type, source",
    [
        (SHOE_PATH, "Rick Owens 42", "shoes", "category"),
        (SHOE_PATH, "Rick Owens スニーカー", "shoes", "category"),
        (SHOE_PATH, "Rick Owens ジャケット", None, "category disagrees with title"),
        (SHOE_PATH, "Rick Owens スニーカー ジャケット", None, "category disagrees with title"),
        (RICK_PATH, "Rick Owens ジャケット", "tops", "title word"),
        (RICK_PATH, "Rick Owens ジャケット パンツ", None, "title words conflict"),
        (RICK_PATH, "Rick Owens 42", None, "no clue"),
        ("", "Rick Owens ジャケット", "tops", "title word"),
        ("", "Rick Owens 42", None, "no clue"),
        # a category naming two types names none, so the title decides
        ("パンツ > スニーカー", "Rick Owens ジャケット", "tops", "title word"),
    ],
)
def test_c7_each_step_of_the_rule_and_its_source(category, title, item_type, source):
    assert answer({}, title, category) == (item_type, source)


def test_c7_brand_words_count_only_for_the_rule_that_has_them():
    assert answer({"shoes": ("ramones",)}, "Rick Owens ramones") == ("shoes", "title word")
    assert answer({}, "Rick Owens ramones") == (None, "no clue")
    assert answer({"shoes": ("ramones",)}, "Rick Owens ramones パンツ") == (None, "title words conflict")


@pytest.mark.parametrize(
    "title, item_type",
    [
        ("Rick Owens ＲＡＭＯＮＥＳ", "shoes"),  # full-width, as the skip list matches
        ("Rick Owens Ramones", "shoes"),
        ("Rick Owens BELA", "bottoms"),
        ("Rick Owens belair", None),  # an English word needs edges, as in the skip list
        ("Rick Owens pods2", None),
        ("リックオウエンスラモーンズ", "shoes"),  # a Japanese word matches inside a longer run
    ],
)
def test_c7_brand_words_match_by_the_skip_list_rules(title, item_type):
    assert answer(rick_words(), title)[0] == item_type


# ---------------------------------------------------------------- criteria 8 and 9: the labeled listings


def labeled():
    """(auction ID, title, category path) of every labeled listing that can have a type."""
    items = {row["id"]: row for row in json.loads((LABELED / "sold_rick_owens.json").read_text(encoding="utf-8"))}
    lines = (LABELED / "labels_v2.jsonl").read_text(encoding="utf-8").splitlines()
    found = [row for row in map(json.loads, lines) if row["label"] not in ("replica", "unsure")]
    return [(row["auction_id"], items[row["auction_id"]]["t"], items[row["auction_id"]]["cat"]) for row in found]


def auto_type_answers(rows):
    spec = importlib.util.spec_from_file_location("auto_type_for_tests", LABELED / "auto_type.py")
    auto_type = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(auto_type)  # main() does not run under this name, so nothing is written
    answers = {}
    for auction_id, title, category in rows:
        from_category = auto_type.category_type(category)
        from_title = auto_type.title_types(title)
        if from_category:
            # "category disagrees with title" is an unsure answer
            answers[auction_id] = from_category if not from_title or from_title == {from_category} else None
        else:
            answers[auction_id] = next(iter(from_title)) if len(from_title) == 1 else None
    return answers


def rule_answers(words, rows):
    from watch.item_type import TypeRule

    rule = TypeRule(words)
    return {auction_id: rule.classify(item(title, category)).item_type for auction_id, title, category in rows}


def test_c8_over_the_labeled_listings_only_the_named_answers_differ_from_auto_type():
    rows = labeled()
    assert len(rows) == 781
    ours, theirs = rule_answers(rick_words(), rows), auto_type_answers(rows)
    assert sum(found is not None for found in ours.values()) == 731
    differ = {key: (theirs[key], ours[key]) for key in ours if ours[key] != theirs[key]}
    assert differ == {
        "v1248228823": (None, "shoes"),
        "e1239866635": (None, "shoes"),
        "e1250677180": (None, "tops"),
        "q1243807744": (None, "tops"),
        "b1235994605": (None, "tops"),
        "1243879208": (None, "bottoms"),
        "t1241678428": (None, "bottoms"),
        "o1242166333": (None, "bottoms"),
        "q1240310662": ("tops", None),
    }


def test_c9_without_brand_words_the_rule_answers_714():
    assert sum(found is not None for found in rule_answers({}, labeled()).values()) == 714


# ---------------------------------------------------------------- criterion 10: words that need care


@pytest.mark.parametrize(
    "title, item_type",
    [
        ("Rick Owens ブーツカット", "bottoms"),
        ("Rick Owens boot cut", "bottoms"),
        ("Rick Owens bootcut", "bottoms"),
        ("Rick Owens ドローストリング", None),
        ("Rick Owens ﾊﾟﾝﾂ", "bottoms"),
        ("Rick Owens デニムシャツ", "tops"),
        ("Rick Owens denim shirt", "tops"),
        ("Rick Owens 68デニム", "bottoms"),
        ("Rick Owens denim", "bottoms"),
        ("Rick Owens デニム スニーカー", "shoes"),
        ("Rick Owens スウェット", "tops"),
        ("Rick Owens スウェットパンツ", "bottoms"),
        ("Rick Owens スウェットショーツ", "bottoms"),
        ("Rick Owens リュック", "bags"),
        ("リュックオーエン", None),
        ("リュックオーエン スニーカー", "shoes"),
    ],
)
def test_c10_words_that_need_care(title, item_type):
    assert answer({}, title)[0] == item_type


GENERAL_WORDS = {
    "shoes": "スニーカー ブーツ シューズ サンダル 靴 クリーパー sneaker sneakers boot boots sandal creeper",
    "bottoms": "パンツ ジーンズ カーゴ スカート ショーツ ショートパンツ トラウザ ボトム ブーツカット デニム pants jeans cargo "
               "trouser shorts denim bootcut",
    "tops": "ジャケット コート シャツ ニット セーター パーカ フーディ カーディガン ベスト ブルゾン ライダース カットソー "
            "タンクトップ ロンT スウェット トレーナー アウター ボンバー フライト tee t-shirt shirt jacket coat hoodie knit sweater "
            "cardigan vest blouson bomber tank flight jkt",
    "bags": "バッグ トート ポーチ リュック bag tote pouch backpack",
    "accessories": "キャップ 帽子 ハット ビーニー ネックレス ブレスレット イヤーカフ ベルト マフラー サングラス 手袋 ヘアバンド "
                   "ハンガー グローブ 財布 ウォレット cap hat beanie necklace bracelet belt scarf sunglass glove gloves wallet",
}
CATEGORY_NAMES = {
    "shoes": "シューズ スニーカー ブーツ サンダル",
    "bottoms": "パンツ ジーンズ スラックス ショートパンツ スカート",
    "tops": "ジャケット コート Tシャツ シャツ ニット セーター パーカ カーディガン ベスト トップス スウェット カットソー タンクトップ",
    "bags": "バッグ",
    "accessories": "ファッション小物 アクセサリー 帽子 ベルト 財布 マフラー 手袋",
}


def test_c10_no_general_title_word_or_category_name_is_lost():
    # one word at a time: the labeled listings alone would not notice many of these going missing
    for item_type in TYPES:
        for word in GENERAL_WORDS[item_type].split():
            assert answer({}, f"abc {word}") == (item_type, "title word"), word
        for name in CATEGORY_NAMES[item_type].split():
            assert answer({}, "abc", f"メンズ > {name}") == (item_type, "category"), name


def test_c7_a_category_without_its_path_still_counts():
    from watch.item_type import TypeRule

    leaf = category_path((1, "スニーカー"))[-1]
    found = TypeRule({}).classify(make_listing(title="abc", categoryPath=[], category=leaf))
    assert (found.item_type, found.source) == ("shoes", "category")


# ---------------------------------------------------------------- criteria 11 and 12: the config


def with_type_words(type_words):
    data = config_data()
    data["brands"]["rick_owens"]["type_words"] = type_words
    return data


def rejected(tmp_path, data):
    from watch.config import WatchConfigError

    with pytest.raises(WatchConfigError) as caught:
        load(tmp_path, data)
    return str(caught.value)


@pytest.mark.parametrize(
    "type_words",
    [
        {"hats": ["cap"]},
        {"other": ["thing"]},
        {"shoes": [""]},
        {"shoes": ["   "]},
        {"shoes": ["runner", "runner"]},
        {"shoes": ["runner", "ＲＵＮＮＥＲ"]},
        {"shoes": ["pods"], "bottoms": ["PODS"]},
        {"shoes": "ramones"},
        {"shoes": [1]},
    ],
    ids=["unknown", "other", "empty", "blank", "twice", "twice-normalized", "two-types", "not-a-list", "not-text"],
)
def test_c11_bad_type_words_are_rejected(tmp_path, type_words):
    message = rejected(tmp_path, with_type_words(type_words))
    assert "brands.rick_owens.type_words" in message
    # a config without the fault loads, so it is the fault that was refused
    load(tmp_path, with_type_words({"shoes": ["ramones"], "bottoms": ["pods"]}))


def test_c11_every_problem_is_reported_at_once(tmp_path):
    message = rejected(tmp_path, with_type_words({
        "other": ["thing"],
        "shoes": ["runner", "  ", "Runner", "pods"],
        "bags": ["pods"],
    }))
    problems = [line for line in message.splitlines() if line.startswith("- brands.rick_owens.type_words")]
    assert len(problems) >= 4, message  # the key, the blank word, the repeat, and the word under two types


def test_c12_a_brand_without_type_words_loads_and_runs(tmp_path):
    from watch.pipeline import build_shared_gates

    config = load(tmp_path, config_data())
    brand = config.brands["rick_owens"]
    assert dict(brand.type_words) == {}
    (verdict,) = run_stage(build_shared_gates(config, brand), item("Rick Owens ジャケット", bidCount=1)).verdicts
    assert results_of(verdict)["item_type"].reason == "tops (title word)"


# ---------------------------------------------------------------- criterion 13: the gate and its place


@pytest.mark.parametrize(
    "key, names",
    [
        *[
            (key, ["not_womens", "negative_keywords", "name_match", "item_type", "banned_seller", "strict_brand"])
            for key in ("rick_owens", "kapital", "number_nine", "visvim", "vetements")
        ],
        ("undercover", [
            "not_womens", "negative_keywords", "min_price", "name_match", "item_type", "banned_seller", "strict_brand",
        ]),
        ("supreme", [
            "not_womens", "negative_keywords", "name_match", "price_bids", "item_type", "banned_seller", "strict_brand",
        ]),
        ("chrome_hearts", [
            "not_womens", "negative_keywords", "name_match", "category_match", "price_bids", "item_type",
            "banned_seller",
        ]),
    ],
)
def test_c13_item_type_is_the_last_gate_before_the_seller_ban_for_every_brand(key, names):
    from watch.pipeline import build_shared_gates

    config = committed()
    assert [gate.name for gate in build_shared_gates(config, config.brands[key])] == names


def test_c13_the_table_above_covers_every_committed_brand():
    assert set(committed().brands) == {
        "rick_owens", "kapital", "number_nine", "undercover", "visvim", "vetements", "chrome_hearts", "supreme",
    }


@pytest.mark.parametrize(
    "title, category, reason",
    [
        ("Rick Owens スニーカー", RICK_PATH, "shoes (title word)"),
        ("Rick Owens 42", SHOE_PATH, "shoes (category)"),
        ("Rick Owens 42", RICK_PATH, "unsure (no clue)"),
        ("Rick Owens パンツ ジャケット", RICK_PATH, "unsure (title words conflict)"),
        ("Rick Owens ジャケット", SHOE_PATH, "unsure (category disagrees with title)"),
    ],
)
def test_c13_the_gate_passes_and_says_the_type_and_why(title, category, reason):
    from watch.gates import ItemTypeGate
    from watch.item_type import TypeRule

    gate = ItemTypeGate(TypeRule({}))
    result = gate.check(item(title, category))
    assert (gate.name, result.gate, result.passed, result.reason, result.error) == (
        "item_type", "item_type", True, reason, False,
    )


def test_c13_each_brand_is_judged_with_its_own_words(tmp_path):
    from watch.pipeline import build_shared_gates

    data = three_brands()
    data["brands"]["kapital"]["type_words"] = {"shoes": ["gizmo"]}
    config = load(tmp_path, data)
    reasons = {}
    for key in ("rick_owens", "kapital"):
        (verdict,) = run_stage(build_shared_gates(config, config.brands[key]), item("gizmo", bidCount=1)).verdicts
        reasons[key] = results_of(verdict)["item_type"].reason
    assert reasons == {"rick_owens": "unsure (no clue)", "kapital": "shoes (title word)"}


def test_c13_item_type_is_inside_the_trusted_sellers_bypass(tmp_path, monkeypatch):
    from watch.gates import GateResult, ItemTypeGate

    # RC-24c2c makes this gate fail, and a trusted seller's type must not hold a listing back
    monkeypatch.setattr(ItemTypeGate, "check", lambda self, found: GateResult("item_type", False, "made-up fail"))
    gates = gates_for(tmp_path, ch_data(rick={"trusted_sellers": [entry(TRUSTED)]}), "rick_owens")
    reasons = {}
    for seller in (TRUSTED, SELLER):
        (verdict,) = run_stage(gates, ch_listing(seller_id=seller, title="Rick Owens", bidCount=1)).verdicts
        found = results_of(verdict)["item_type"]
        reasons[seller] = (found.passed, found.reason)
    assert reasons == {TRUSTED: (True, "trusted seller, skipped: made-up fail"), SELLER: (False, "made-up fail")}


def test_c13_the_strict_brands_type_rule_is_not_run_for_another_brands_find(tmp_path, monkeypatch):
    from watch.item_type import TypeRule

    judged = []
    real = TypeRule.classify

    def counting(self, found):
        judged.append(found.auction_id)
        return real(self, found)

    monkeypatch.setattr(TypeRule, "classify", counting)
    gates = gates_for(tmp_path, ch_data(), "rick_owens")
    found = ch_listing(tag=CH, path=MEN_PATH, price=40000, bidCount=1)
    (verdict,) = run_stage(gates, found).verdicts
    assert results_of(verdict)["strict_brand"].passed
    assert judged == [found.auction_id]


def test_c13_c15_a_raising_rule_is_one_error_not_also_a_strict_brand_error(tmp_path, monkeypatch):
    from watch.item_type import TypeRule

    def broken(self, found):
        raise KeyError("boom")

    monkeypatch.setattr(TypeRule, "classify", broken)
    gates = gates_for(tmp_path, ch_data(), "rick_owens")
    stage = run_stage(gates, ch_listing(tag=CH, path=MEN_PATH, price=40000, bidCount=1))
    (verdict,) = stage.verdicts
    assert [name for name, found in results_of(verdict).items() if found.error] == ["item_type"]
    assert stage.error_count == 1


# ---------------------------------------------------------------- criterion 14: nothing is removed


def varied_listings():
    seller = {"seller": {"userId": SELLER}}
    titles = [
        "Rick Owens 42", "Rick Owens パンツ ジャケット", "Rick Owens スニーカー", "Rick Owens 風 スニーカー",
        "Kapital キャピタル デニム", "UNDERCOVER アンダーカバー LOSER Tシャツ ジャケット", "visvim",
        "クロムハーツ リング", "adidas Rick Owens",
    ]
    made = [
        item(title, auctionId=f"v{index}", bidCount=7, price=price, brandId=brand_id, **seller)
        for index, (title, price, brand_id) in enumerate(
            (title, price, brand_id)
            for title in titles
            for price, brand_id in ((40000, 103538), (900, 100710), (12000, None))
        )
    ]
    return (*fixture_listings(), *made)


@pytest.mark.parametrize(
    "key", ["rick_owens", "kapital", "number_nine", "undercover", "visvim", "vetements", "chrome_hearts", "supreme"]
)
def test_c14_every_listing_passes_item_type_and_every_brand_keeps_the_same_survivors(key):
    from watch.pipeline import build_shared_gates, run_shared_stage

    config = committed()
    gates = build_shared_gates(config, config.brands[key])
    assert "item_type" in [gate.name for gate in gates]
    others = tuple(gate for gate in gates if gate.name != "item_type")
    listings = varied_listings()
    with_type = run_shared_stage(listings, gates)
    without = run_shared_stage(listings, others)
    assert [v.listing.auction_id for v in with_type.verdicts if v.passed] == [
        v.listing.auction_id for v in without.verdicts if v.passed
    ]
    assert all(results_of(verdict)["item_type"].passed for verdict in with_type.verdicts)
    assert with_type.error_count == without.error_count == 0


# ---------------------------------------------------------------- criterion 15: a rule that raises


def test_c15_the_gate_lets_the_rules_exception_out():
    from watch.gates import ItemTypeGate

    class Broken:
        def classify(self, found):
            raise KeyError("boom")

    with pytest.raises(KeyError):
        ItemTypeGate(Broken()).check(item("Rick Owens"))


# ---------------------------------------------------------------- the real entry point


def record(auction_id, bids, title, *, price=20000, seller=SELLER):
    return with_bids_record(auction_id, bids, price, title=title, seller={"userId": seller})


def typed_config():
    data = three_brands()
    data["brands"]["rick_owens"]["type_words"] = {"bottoms": ["widget"]}
    data["brands"]["rick_owens"]["trusted_sellers"] = [entry(TRUSTED, "trusted store 1")]
    data["brands"]["kapital"]["type_words"] = {"shoes": ["gizmo"], "tops": ["widget"]}
    return data


SHARED = [record("s2", 8, "gizmo"), record("s3", 7, "widget")]
TYPED_PAGES = {
    RICK: [
        record("s1", 9, "スニーカー"), *SHARED, record("s4", 6, "plain"),
        record("t1", 5, "風 ジャケット", seller=TRUSTED), record("x1", 1, "風 スニーカー"),
    ],
    KAPITAL: [*SHARED, record("k1", 4, "バッグ"), record("k2", 3, "plain two")],
    UNDERCOVER: [record("u1", 20, "ネックレス")],
}
ALL_TYPES = {
    "u1": "accessories", "s1": "shoes",
    "s2": "shoes",  # the first brand is unsure, which does not hide the second brand's answer
    "s3": "bottoms",  # both answer, so config order decides
    "s4": "unsure",
    "t1": "tops",  # a trusted seller's listing shows its real type
    "k1": "bags", "k2": "unsure",
}


@pytest.fixture
def typed(env, monkeypatch, tmp_path):
    install_test_config(monkeypatch, tmp_path, render_toml(typed_config()))
    env.yahoo.pages = {brand: make_page(records) for brand, records in TYPED_PAGES.items()}
    return env


def type_lines(rows):
    found = {}
    for auction_id, lines in rows.items():
        (line,) = [line for line in lines if line.startswith("Type:")]
        found[auction_id] = line
    return found


def assert_types(sent_text, sent_html, expected):
    wanted = {auction_id: f"Type: {item_type}" for auction_id, item_type in expected.items()}
    assert type_lines(text_rows(sent_text)) == wanted
    assert sent_text.count("Type:") == len(expected)
    if sent_html is not None:
        assert type_lines(html_rows(sent_html)) == wanted
        assert sent_html.count("Type:") == len(expected)


def test_c16_every_row_of_the_daily_email_shows_its_type(typed):
    assert typed.run(EMAIL) == 0
    (sent,) = typed.sender.calls
    assert_types(sent.text, sent.html, ALL_TYPES)


def test_c16_every_row_of_the_retry_email_shows_its_type(typed, tmp_path):
    failed = tmp_path / "failed.json"
    failed.write_text(json.dumps({"yahoo_brand_ids": [KAPITAL]}), encoding="utf-8")
    assert typed.run(EMAIL + ["--retry", "--failed-file", str(failed)]) == 0
    (sent,) = typed.sender.calls
    assert sent.subject.startswith("RainCheck RETRY: ")
    assert_types(sent.text, sent.html, {"s2": "shoes", "s3": "tops", "k1": "bags", "k2": "unsure"})


def test_c16_every_row_of_the_one_brand_email_shows_its_type_by_that_brands_words(typed):
    assert typed.run(["--yahoo-brand-id", RICK, "--email"]) == 0
    (sent,) = typed.sender.calls
    assert_types(sent.text, sent.html, {"s1": "shoes", "s2": "unsure", "s3": "bottoms", "s4": "unsure", "t1": "tops"})


def test_c16_the_printed_preview_shows_the_types(typed, capsys):
    assert typed.run(ALL + ["--preview"]) == 0
    out = capsys.readouterr().out
    assert_types(out[out.index("Subject: "):], None, ALL_TYPES)


@pytest.mark.parametrize(
    "argv, expected",
    [
        (ALL, ALL_TYPES),
        (["--yahoo-brand-id", UNDERCOVER], {"u1": "accessories"}),
    ],
    ids=["all-brands", "one-brand"],
)
def test_c16_the_sent_preview_shows_the_types(typed, argv, expected):
    assert typed.run(argv + ["--send-preview"]) == 0
    (sent,) = typed.sender.calls
    assert_types(sent.text, sent.html, expected)


def test_c16_the_type_comes_from_the_rule_not_from_the_stored_reason(typed, monkeypatch):
    from watch.gates import GateResult, ItemTypeGate

    reason = "trusted seller, skipped: unsure (no clue)"
    monkeypatch.setattr(ItemTypeGate, "check", lambda self, found: GateResult("item_type", True, reason))
    assert typed.run(EMAIL) == 0
    (sent,) = typed.sender.calls
    assert_types(sent.text, sent.html, ALL_TYPES)


def test_c13_c14_every_listing_with_bids_has_a_stored_type_row_and_the_funnel_counts_it(typed, capsys):
    assert typed.run(EMAIL) == 0
    rows = db_rows(
        typed.db,
        "SELECT l.auction_id, g.passed, g.error, g.reason FROM watch_run_listings l "
        "JOIN watch_runs r ON r.id = l.run_id LEFT JOIN watch_gate_results g "
        "ON g.run_id = l.run_id AND g.auction_id = l.auction_id AND g.gate = 'item_type' "
        "WHERE r.yahoo_brand_id = ? ORDER BY l.auction_id",
        (RICK,),
    )
    assert rows == [
        ("s1", 1, 0, "shoes (title word)"),
        ("s2", 1, 0, "unsure (no clue)"),
        ("s3", 1, 0, "bottoms (title word)"),
        ("s4", 1, 0, "unsure (no clue)"),
        ("t1", 1, 0, "tops (title word)"),
        ("x1", 1, 0, "shoes (title word)"),  # removed by another gate, and still typed
    ]
    reasons = db_rows(typed.db, "SELECT reason FROM watch_gate_results WHERE gate = 'item_type'")
    assert len(reasons) == 11 and all(REASON.fullmatch(reason) for (reason,) in reasons)
    funnel = next(line for line in capsys.readouterr().out.splitlines() if line.startswith(f"funnel brand={RICK} "))
    assert " gate.item_type.pass=6 gate.item_type.fail=0 " in funnel
    assert " survivors=5 " in funnel


def test_c15_a_listing_whose_rule_raises_is_held_back_and_the_others_still_go(typed, monkeypatch, capsys):
    from watch.item_type import TypeRule

    real = TypeRule.classify

    def broken_on_one(self, found):
        if found.auction_id == "s1":
            raise KeyError("secret title detail")
        return real(self, found)

    monkeypatch.setattr(TypeRule, "classify", broken_on_one)
    assert typed.run(EMAIL) == 3
    (sent,) = typed.sender.calls
    assert_types(sent.text, sent.html, {key: value for key, value in ALL_TYPES.items() if key != "s1"})
    assert db_rows(
        typed.db, "SELECT passed, error, reason FROM watch_gate_results WHERE gate = 'item_type' AND auction_id = 's1'"
    ) == [(0, 1, "error: KeyError")]
    assert [auction_id for auction_id, _ in emailed(typed.db, RICK)] == ["s2", "s3", "s4", "t1"]
    captured = capsys.readouterr()
    assert "gate.item_type.pass=5 gate.item_type.fail=1" in captured.out
    assert f"Error: Rick Owens ({RICK}) had 1 gate errors" in captured.err
    assert "secret title detail" not in captured.out + captured.err


def test_c15_c16_only_the_brands_that_passed_a_shared_listing_decide_its_type(typed, monkeypatch):
    from watch.item_type import TypeRule

    # Rick Owens removes r1 for its skip word, and its rule raises on s3; Kapital passes both
    shared = record("r1", 1, "風 widget")  # last on both pages, which must stay sorted by bids
    typed.yahoo.pages = {
        brand: make_page([*TYPED_PAGES[brand], *([shared] if brand in (RICK, KAPITAL) else [])]) for brand in TYPED_PAGES
    }
    real = TypeRule.classify
    calls = []

    def broken_once(self, found):
        if found.auction_id == "s3":
            calls.append(self)
            if self is calls[0]:  # Rick Owens is first in the config
                raise KeyError("boom")
        return real(self, found)

    monkeypatch.setattr(TypeRule, "classify", broken_once)
    assert typed.run(EMAIL) == 3
    (sent,) = typed.sender.calls
    assert_types(sent.text, sent.html, {**ALL_TYPES, "r1": "tops", "s3": "tops"})


# ---------------------------------------------------------------- the builders


def summary():
    from watch.bids_email import PageSummary

    return PageSummary(
        listings_read=3, zero_bid_count=0, with_bids_count=3, womens_removed=0, keyword_removed=0,
        gate_error_count=0, passed_count=3, already_emailed_count=0, invalid_count=0, page_cap_reached=False,
    )


LISTINGS = tuple(make_listing(auctionId=auction_id, bidCount=1) for auction_id in ("a1", "a2", "a3"))
BUILDER_TYPES = {"a1": "bags", "a2": None, "a3": "bottoms"}
COMMON = {"run_date": date(2026, 12, 23), "created_at": NOW, "nag_subject": None, "nag_line": None}


@pytest.mark.parametrize("kind", ["one-brand", "daily"])
def test_c16_both_builders_show_each_rows_type_from_the_mapping(kind):
    from watch import bids_email

    if kind == "daily":
        brands = [bids_email.BrandListings("Rick Owens", LISTINGS, summary())]
        email = bids_email.build_daily_email(brands, {}, failed_brands=[], item_types=BUILDER_TYPES, **COMMON)
    else:
        email = bids_email.build_bids_email(
            LISTINGS, {}, summary(), brand_name="Rick Owens", item_types=BUILDER_TYPES, **COMMON
        )
    assert_types(email.text, email.html, {"a1": "bags", "a2": "unsure", "a3": "bottoms"})


@pytest.mark.parametrize("name", ["build_bids_email", "build_daily_email"])
def test_c16_item_types_is_a_required_keyword_of_both_builders(name):
    from watch import bids_email

    parameter = inspect.signature(getattr(bids_email, name)).parameters["item_types"]
    assert (parameter.kind, parameter.default) == (inspect.Parameter.KEYWORD_ONLY, inspect.Parameter.empty)


# ---------------------------------------------------------------- criterion 17


def test_c17_item_types_added_no_version_and_the_current_one_is_rc34s_10():
    import db

    assert db.SCHEMA_VERSION == 13
