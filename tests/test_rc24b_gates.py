"""RC-24b1 pre-filter, shared gates, gate errors, and the shared stage (criteria 11-20, 28-38)."""
import logging

import pytest

from rc24b_html import (
    KEYWORD_TITLE,
    build_stage,
    category_path,
    fixture_listings,
    make_listing,
    shared_gates,
)

GENERAL_IDS = (23288, 23312, 2084005069, 2084005204)


def gates_module():
    import watch.gates as gates

    return gates


def listing_in(*entries, leaf=None, **overrides):
    """A listing whose category path is the given (id, name) pairs; leaf is the last entry by default."""
    if leaf is None and entries:
        leaf = entries[-1]
    record = dict(overrides)
    if entries:
        record["categoryPath"] = category_path(*entries)
    if leaf is not None:
        record["category"] = {"id": leaf[0], "name": leaf[1]}
    return make_listing(**record)


def gate_warnings(caplog):
    return [r for r in caplog.records if r.name == "watch.gates" and r.levelno == logging.WARNING]


def fixture_with_bids():
    return [listing for listing in fixture_listings() if listing.bid_count > 0]


# ---------------------------------------------------------------- pre-filter (11, 12)

def test_rc24b_c11_prefilter_on_the_fixture_keeps_listings_with_bids_in_order():
    result = gates_module().apply_bids_prefilter(fixture_listings())
    assert len(result.with_bids) == 14
    assert result.with_bids[0].auction_id == "h1253314322"
    assert result.zero_bid_count == 86
    assert all(listing.bid_count > 0 for listing in result.with_bids)
    source_order = [l.auction_id for l in fixture_listings() if l.bid_count > 0]
    assert [l.auction_id for l in result.with_bids] == source_order


def test_rc24b_c12_prefilter_of_nothing_and_of_only_zero_bid_listings():
    gates = gates_module()
    assert gates.apply_bids_prefilter(()) == gates.PrefilterResult((), 0)
    zero = [make_listing(auctionId=f"z{i}", bidCount=0) for i in range(3)]
    result = gates.apply_bids_prefilter(zero)
    assert result.with_bids == () and result.zero_bid_count == 3


# ---------------------------------------------------------------- not women's gate (13-20)

def test_rc24b_c13_not_womens_gate_on_fixture_listings():
    gates = gates_module()
    gate = gates.NotWomensGate(frozenset({2084199089, 23312}))
    assert gate.name == "not_womens"
    by_id = {l.auction_id: l for l in fixture_listings()}
    assert gate.check(by_id["h1253314322"]) == gates.GateResult("not_womens", False, "women's category 2084199089")
    assert gate.check(by_id["q1253457050"]) == gates.GateResult("not_womens", True, "not a women's category")


def test_rc24b_c14_any_path_entry_counts_not_only_the_leaf():
    gates = gates_module()
    gate = gates.NotWomensGate(GENERAL_IDS)
    shoes = listing_in((0, "オークション"), (23000, "ファッション"), (23312, "レディースシューズ"), (1, "スニーカー"))
    assert gate.check(shoes) == gates.GateResult("not_womens", False, "women's category 23312")
    kimono = listing_in((0, "オークション"), (23000, "ファッション"), (2084005204, "女性和服、着物"), (2, "帯"))
    assert gate.check(kimono) == gates.GateResult("not_womens", False, "women's category 2084005204")


def test_rc24b_c15_the_id_nearest_the_root_is_reported():
    gates = gates_module()
    both = listing_in((0, "オークション"), (23000, "ファッション"), (23288, "レディースファッション"), (23312, "レディースシューズ"))
    assert gates.NotWomensGate((23312, 23288)).check(both).reason == "women's category 23288"
    assert gates.NotWomensGate(GENERAL_IDS).check(both).reason == "women's category 23288"


def test_rc24b_c16_no_category_data_passes():
    gates = gates_module()
    gate = gates.NotWomensGate(GENERAL_IDS)
    bare = make_listing()
    assert bare.category is None and bare.category_path == ()
    assert gate.check(bare) == gates.GateResult("not_womens", True, "no category data")


def test_rc24b_c16_empty_path_with_a_womens_leaf_fails_with_the_leaf_id():
    gates = gates_module()
    leaf_only = make_listing(category={"id": 23312, "name": "レディースシューズ"})
    assert leaf_only.category_path == ()
    assert gates.NotWomensGate(GENERAL_IDS).check(leaf_only) == gates.GateResult(
        "not_womens", False, "women's category 23312"
    )


@pytest.mark.parametrize("ids", [(), frozenset(), set(), [True], (23312, True), ["23312"], ("23312", 1)])
def test_rc24b_c17_constructor_rejects_empty_bool_and_string_ids(ids):
    with pytest.raises(ValueError):
        gates_module().NotWomensGate(ids)


def test_rc24b_c18_unconfigured_womens_category_passes_but_warns_once(caplog):
    gates = gates_module()
    gate = gates.NotWomensGate(GENERAL_IDS)
    listings = fixture_with_bids()
    assert sum(1 for l in listings if l.category and l.category.id == 2084199089) == 2
    with caplog.at_level(logging.WARNING, logger="watch.gates"):
        results = [gate.check(listing) for listing in listings]
    assert all(result.passed for result in results) and len(results) == 14
    warnings = gate_warnings(caplog)
    assert [r.getMessage() for r in warnings] == [
        "Category 2084199089 looks like a women's category but is not in the watch config"
    ]


def test_rc24b_c18_configured_category_logs_no_warning(caplog):
    gate = gates_module().NotWomensGate(GENERAL_IDS + (2084199089,))
    with caplog.at_level(logging.WARNING, logger="watch.gates"):
        results = [gate.check(listing) for listing in fixture_with_bids()]
    assert sum(1 for result in results if not result.passed) == 2
    assert gate_warnings(caplog) == []


@pytest.mark.parametrize("name,warns", [
    ("女性用", True),
    ("女性和服、着物", True),
    ("レディース腕時計", True),
    ("ﾚﾃﾞｨｰｽ", True),
    ("男性用", False),
    ("メンズ", False),
    ("その他", False),
    ("ブランド別レディース", False),
])
def test_rc24b_c19_name_rules_warn_for_unconfigured_ids(caplog, name, warns):
    gate = gates_module().NotWomensGate(GENERAL_IDS)
    item = listing_in((0, "オークション"), (777, name))
    with caplog.at_level(logging.WARNING, logger="watch.gates"):
        result = gate.check(item)
    assert result.passed is True  # IDs decide, names only warn
    messages = [r.getMessage() for r in gate_warnings(caplog)]
    if warns:
        assert messages == ["Category 777 looks like a women's category but is not in the watch config"]
    else:
        assert messages == []


def test_rc24b_c19_womens_sounding_leaf_with_an_empty_path_warns(caplog):
    gate = gates_module().NotWomensGate(GENERAL_IDS)
    leaf_only = make_listing(category={"id": 888, "name": "女性用"})
    with caplog.at_level(logging.WARNING, logger="watch.gates"):
        assert gate.check(leaf_only).passed is True
    assert [r.getMessage() for r in gate_warnings(caplog)] == [
        "Category 888 looks like a women's category but is not in the watch config"
    ]


def test_rc24b_c19_each_unconfigured_id_warns_once_in_first_seen_order_without_private_data(caplog):
    gate = gates_module().NotWomensGate(GENERAL_IDS)
    first = listing_in((0, "オークション"), (701, "女性用"), auctionId="zz9", title="SECRET-TITLE ring")
    second = listing_in((0, "オークション"), (702, "レディース腕時計"), auctionId="zz8", title="SECRET-TITLE watch")
    with caplog.at_level(logging.WARNING, logger="watch.gates"):
        for item in (first, second, first, second):
            gate.check(item)
    messages = [r.getMessage() for r in gate_warnings(caplog)]
    assert messages == [
        "Category 701 looks like a women's category but is not in the watch config",
        "Category 702 looks like a women's category but is not in the watch config",
    ]
    for message in messages:
        for private in ("SECRET-TITLE", "zz9", "zz8", "女性用", "レディース腕時計"):
            assert private not in message


def test_rc24b_c19_a_new_gate_instance_warns_again(caplog):
    gates = gates_module()
    item = listing_in((0, "オークション"), (701, "女性用"))
    with caplog.at_level(logging.WARNING, logger="watch.gates"):
        gates.NotWomensGate(GENERAL_IDS).check(item)
        gates.NotWomensGate(GENERAL_IDS).check(item)
    assert len(gate_warnings(caplog)) == 2


def test_rc24b_c19_womens_sounding_category_seen_only_on_zero_bid_listings_does_not_warn(caplog, tmp_path):
    zero_bid = listing_in((0, "オークション"), (701, "女性用"), auctionId="z1", bidCount=0)
    with caplog.at_level(logging.WARNING, logger="watch.gates"):
        stage = build_stage(tmp_path, [zero_bid])
    assert stage.prefilter.zero_bid_count == 1
    assert gate_warnings(caplog) == []


def test_rc24b_c20_known_gap_brand_branch_without_a_gender_split_passes_silently(caplog):
    gates = gates_module()
    gate = gates.NotWomensGate(GENERAL_IDS + (2084027663,))
    dior_bag = listing_in(
        (0, "オークション"), (23000, "ファッション"), (23172, "ブランド別"),
        (2084027000, "ディオール"), (2084027700, "かばん、バッグ"),
    )
    with caplog.at_level(logging.WARNING, logger="watch.gates"):
        result = gate.check(dior_bag)
    assert result == gates.GateResult("not_womens", True, "not a women's category")
    assert gate_warnings(caplog) == []


# ---------------------------------------------------------------- negative keywords gate (28-33)

def keyword_gate(*rules):
    gates = gates_module()
    return gates.NegativeKeywordsGate(tuple(gates.KeywordRule(*rule) if isinstance(rule, tuple) else gates.KeywordRule(rule) for rule in rules))


def test_rc24b_c28_keyword_gate_fails_a_matching_title_and_passes_the_fixture_title():
    gates = gates_module()
    gate = keyword_gate("風")
    assert gate.name == "negative_keywords"
    bad = make_listing(title="Rick Owens GEOBASKET リックオウエンス ジオバスケット風 スニーカー ブラック")
    assert gate.check(bad) == gates.GateResult("negative_keywords", False, "negative keyword 風")
    clean = {l.auction_id: l for l in fixture_listings()}["q1253457050"]
    assert gate.check(clean) == gates.GateResult("negative_keywords", True, "no negative keyword")


def test_rc24b_c28_reason_shows_the_keyword_as_written_in_the_config():
    result = keyword_gate("HEXA").check(make_listing(title="mega lace hexa"))
    assert result.reason == "negative keyword HEXA"


def test_rc24b_c29_ascii_keyword_respects_word_boundaries_and_normalization():
    gate = keyword_gate("hexa")
    assert gate.check(make_listing(title="Rick Owens DRKSHDW風 mega lace hexa")).passed is False
    assert gate.check(make_listing(title="Rick Owens HEXAGON tee")).passed is True
    assert gate.check(make_listing(title="Rick Owens ＨＥＸＡ")).passed is False


def test_rc24b_c30_first_matching_rule_in_config_order_names_the_reason():
    item = make_listing(title="Rick Owens ジオバスケット風 mega lace hexa")
    assert keyword_gate("風", "hexa").check(item).reason == "negative keyword 風"
    assert keyword_gate("hexa", "風").check(item).reason == "negative keyword hexa"


def test_rc24b_c31_exceptions_excuse_matches_fully_inside_them():
    gate = keyword_gate(("風", ("風合い", "防風")))
    for title in ("Rick Owens 風合いの良いレザー", "Rick Owens 防風ジャケット"):
        result = gate.check(make_listing(title=title))
        assert (result.passed, result.reason) == (True, "no negative keyword"), title
    for title in ("Rick Owens 防風 ジオバスケット風", "ジオバスケット風"):
        result = gate.check(make_listing(title=title))
        assert (result.passed, result.reason) == (False, "negative keyword 風"), title


def test_rc24b_c32_exceptions_are_normalized_like_titles():
    gate = keyword_gate(("hexa", ("hexa-mid",)))
    assert gate.check(make_listing(title="Rick Owens ＨＥＸＡ-ＭＩＤ")).passed is True
    assert gate.check(make_listing(title="Rick Owens hexa-mid and hexa low")).passed is False


def test_rc24b_c33_no_rules_passes_everything():
    gates = gates_module()
    gate = gates.NegativeKeywordsGate(())
    for item in fixture_listings():
        assert gate.check(item) == gates.GateResult("negative_keywords", True, "no negative keyword")


@pytest.mark.parametrize("args", [
    (1,), (None,), ("",), ("  ",), ("風", ("",)), ("風", ("  ",)), ("風", ("防水",)), ("風", ["風合い"]),
])
def test_rc24b_c33_keyword_rule_rejects_bad_values(args):
    with pytest.raises(ValueError):
        gates_module().KeywordRule(*args)


def test_rc24b_c33_keyword_rule_holds_keyword_and_exceptions():
    rule = gates_module().KeywordRule("風", ("風合い",))
    assert rule.keyword == "風" and rule.unless == ("風合い",)
    assert gates_module().KeywordRule("風").unless == ()


@pytest.mark.parametrize("rules", [("風",), (1,), (None,), "風"])
def test_rc24b_c33_keyword_gate_rejects_entries_that_are_not_keyword_rules(rules):
    with pytest.raises(ValueError):
        gates_module().NegativeKeywordsGate(rules)


# ---------------------------------------------------------------- gate errors (34, 35)

class _Gate:
    def __init__(self, name, explode_on=(), exception=RuntimeError("SECRET-TITLE-1")):
        self.name = name
        self._explode_on = explode_on
        self._exception = exception

    def check(self, listing):
        if listing.auction_id in self._explode_on:
            raise self._exception
        return gates_module().GateResult(self.name, True, "fine")


def test_rc24b_c34_a_raising_gate_becomes_an_error_result_and_the_run_continues(caplog):
    gates = gates_module()
    a1, a2 = make_listing(auctionId="a1"), make_listing(auctionId="a2")
    with caplog.at_level(logging.INFO):
        verdicts = gates.run_gates((a1, a2), (_Gate("boom", {"a1"}), _Gate("other")))
    assert [v.listing.auction_id for v in verdicts] == ["a1", "a2"]
    boom_a1, other_a1 = verdicts[0].results
    assert boom_a1 == gates.GateResult("boom", False, "error: RuntimeError", error=True)
    assert other_a1 == gates.GateResult("other", True, "fine")
    assert verdicts[1].results == (gates.GateResult("boom", True, "fine"), gates.GateResult("other", True, "fine"))
    assert verdicts[0].passed is False
    assert [r.getMessage() for r in gate_warnings(caplog)] == ["Gate boom raised RuntimeError on listing a1"]
    assert "SECRET-TITLE-1" not in caplog.text
    assert all(r.exc_info is None for r in caplog.records)
    assert all("SECRET-TITLE-1" not in r.getMessage() for r in caplog.records)


def test_rc24b_c34_a_long_exception_class_name_gives_a_reason_of_exactly_eighty_characters():
    gates = gates_module()
    error_class = type("E" * 80, (Exception,), {})
    verdict = gates.run_gates((make_listing(auctionId="a1"),), (_Gate("boom", {"a1"}, error_class("x")),))[0]
    result = verdict.results[0]
    assert result.error is True and result.passed is False
    assert len(result.reason) == 80 and result.reason.startswith("error: EEEE")


def test_rc24b_c34_programming_errors_and_base_exceptions_still_propagate():
    gates = gates_module()
    item = make_listing(auctionId="a1")
    with pytest.raises(ValueError):
        gates.run_gates((item,), (_Gate("same"), _Gate("same")))

    class Mismatch:
        name = "expected"

        def check(self, listing):
            return gates.GateResult("other", True, "okay")

    with pytest.raises(ValueError):
        gates.run_gates((item,), (Mismatch(),))
    with pytest.raises(KeyboardInterrupt):
        gates.run_gates((item,), (_Gate("boom", {"a1"}, KeyboardInterrupt()),))


def test_rc24b_c34_funnel_counts_treat_an_error_as_a_fail():
    gates = gates_module()
    items = (make_listing(auctionId="a1"), make_listing(auctionId="a2"))
    gate_list = (_Gate("boom", {"a1"}),)
    verdicts = gates.run_gates(items, gate_list)
    assert gates.funnel_counts(verdicts, gate_list) == (("boom", 1, 1),)


@pytest.mark.parametrize("kwargs", [
    {"passed": True, "reason": "error: KeyError", "error": True},
    {"passed": False, "reason": "broken", "error": True},
    {"passed": False, "reason": "error: KeyError", "error": False},
    {"passed": True, "reason": "error: KeyError", "error": False},
    {"passed": False, "reason": "error: KeyError", "error": 1},
    {"passed": False, "reason": "error: KeyError", "error": None},
])
def test_rc24b_c35_gate_result_rejects_inconsistent_error_values(kwargs):
    with pytest.raises(ValueError):
        gates_module().GateResult("g", **kwargs)


def test_rc24b_c35_three_argument_gate_result_still_works_and_error_defaults_to_false():
    result = gates_module().GateResult("g", True, "ok")
    assert result.error is False
    assert gates_module().GateResult("g", False, "error: KeyError", error=True).error is True


# ---------------------------------------------------------------- shared stage (36-38)

def test_rc24b_c36_build_shared_gates_returns_the_gates_in_fixed_order(tmp_path):
    from rc24b_config import load_test_config
    from watch.pipeline import build_shared_gates

    loaded = load_test_config(tmp_path)
    gate_list = build_shared_gates(loaded.config, loaded.config.brands["rick_owens"])
    assert [gate.name for gate in gate_list] == ["not_womens", "negative_keywords", "item_type"]
    for category_id in GENERAL_IDS + (2084199089,):
        item = listing_in((0, "オークション"), (category_id, "x"))
        assert gate_list[0].check(item).passed is False, category_id
        assert gate_list[0].check(item).reason == f"women's category {category_id}"


def test_rc24b_c36_built_keyword_gate_uses_the_brand_rules(tmp_path):
    gate_list = shared_gates(tmp_path)
    assert gate_list[1].check(make_listing(title=KEYWORD_TITLE)).reason == "negative keyword 風"
    assert gate_list[1].check(make_listing(title="Rick Owens 防風ジャケット")).passed is True


def test_rc24b_c37_shared_stage_on_the_fixture(tmp_path):
    stage = build_stage(tmp_path, fixture_listings())
    assert stage.prefilter.zero_bid_count == 86
    assert [v.listing.auction_id for v in stage.verdicts] == [
        l.auction_id for l in fixture_listings() if l.bid_count > 0
    ]
    assert len(stage.verdicts) == 14
    assert all([r.gate for r in v.results] == ["not_womens", "negative_keywords", "item_type"] for v in stage.verdicts)
    assert stage.counts == (("not_womens", 12, 2), ("negative_keywords", 14, 0), ("item_type", 14, 0))
    assert stage.error_count == 0


def test_rc24b_c37_error_count_counts_every_error_result(tmp_path):
    first = _Gate("one", {"a1", "a2"})
    second = _Gate("two", {"a1"})
    items = (make_listing(auctionId="a1"), make_listing(auctionId="a2"))
    stage = build_stage(tmp_path, items, gates=(first, second))
    assert stage.error_count == 3


def test_rc24b_c38_every_gate_runs_on_every_listing_with_bids(tmp_path):
    womens_and_keyword = listing_in((0, "オークション"), (23312, "x"), auctionId="a1", title=KEYWORD_TITLE)
    stage = build_stage(tmp_path, [womens_and_keyword])
    results = {r.gate: r for r in stage.verdicts[0].results}
    assert results["not_womens"].passed is False
    assert results["negative_keywords"].passed is False  # still evaluated after not_womens failed


def test_rc24b_c38_a_raised_not_womens_check_still_gets_a_keyword_result(tmp_path, monkeypatch):
    from watch.gates import NotWomensGate

    def explode(self, listing):
        raise KeyError("boom")

    monkeypatch.setattr(NotWomensGate, "check", explode)
    stage = build_stage(tmp_path, [make_listing(auctionId="a1", title=KEYWORD_TITLE)])
    results = {r.gate: r for r in stage.verdicts[0].results}
    assert results["not_womens"].error is True and results["not_womens"].reason == "error: KeyError"
    assert results["negative_keywords"].passed is False and results["negative_keywords"].error is False
