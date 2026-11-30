"""RC-24a gate contracts (criteria 28-32)."""
import pytest


def gates_module():
    import watch.gates as gates

    return gates


def listing(bids):
    from watch.listing import Listing

    return Listing(**{
        "auction_id": "a1", "url": "https://auctions.yahoo.co.jp/jp/auction/a1",
        "title": "Rick Owens", "bid_count": bids, "price_yen": 1000,
        "buy_now_price_yen": None, "is_fixed_price": None, "is_fleamarket": False,
        "end_time": None, "image_url": None, "category": None,
        "category_path": (), "seller_id": None, "seller_type": None, "watch_count": None,
    })


@pytest.mark.parametrize("bids,passed,reason", [(1, True, "1 bid"), (46, True, "46 bids"), (0, False, "0 bids")])
def test_rc24a_c28_bids_gate_reports_pass_and_singular_plural_reason(bids, passed, reason):
    gates = gates_module()
    assert gates.BidsAboveZeroGate().check(listing(bids)) == gates.GateResult("bids_above_zero", passed, reason)


@pytest.mark.parametrize("gate", ["", "Bids", "1gate", "has space", "g" * 41])
def test_rc24a_c29_gate_result_rejects_invalid_names(gate):
    with pytest.raises(ValueError):
        gates_module().GateResult(gate, True, "okay")


@pytest.mark.parametrize("passed", [1, None])
def test_rc24a_c29_gate_result_requires_real_boolean(passed):
    with pytest.raises(ValueError):
        gates_module().GateResult("valid", passed, "okay")


@pytest.mark.parametrize("reason", ["", "  ", "r" * 81])
def test_rc24a_c29_gate_result_rejects_blank_or_overlong_reason(reason):
    with pytest.raises(ValueError):
        gates_module().GateResult("valid", True, reason)


def test_rc24a_c29_gate_result_accepts_eighty_character_reason():
    result = gates_module().GateResult("valid", True, "r" * 80)
    assert result.reason == "r" * 80


def test_rc24a_c30_run_gates_preserves_order_and_runs_all_gates():
    gates = gates_module()
    from watch.listing import Listing
    calls = []
    class First:
        name = "first"
        def check(self, item):
            calls.append((self.name, item.auction_id))
            return gates.GateResult(self.name, item.bid_count > 0, "first result")
    class Second:
        name = "second"
        def check(self, item):
            calls.append((self.name, item.auction_id))
            return gates.GateResult(self.name, item.auction_id == "a2", "second result")
    first, second = listing(0), listing(1)
    # Distinguish IDs without mutating the frozen values.
    first = Listing(**{**first.model_dump(), "auction_id": "a1", "url": "https://auctions.yahoo.co.jp/jp/auction/a1"})
    second = Listing(**{**second.model_dump(), "auction_id": "a2", "url": "https://auctions.yahoo.co.jp/jp/auction/a2"})
    verdicts = gates.run_gates((first, second), (First(), Second()))
    assert [verdict.listing.auction_id for verdict in verdicts] == ["a1", "a2"]
    assert [[result.gate for result in verdict.results] for verdict in verdicts] == [["first", "second"], ["first", "second"]]
    assert [verdict.passed for verdict in verdicts] == [False, True]
    assert calls == [("first", "a1"), ("second", "a1"), ("first", "a2"), ("second", "a2")]


def test_rc24a_c31_run_gates_rejects_duplicate_gate_names_and_mismatched_results():
    gates = gates_module()
    class Gate:
        name = "same"
        def check(self, item):
            return gates.GateResult(self.name, True, "okay")
    with pytest.raises(ValueError):
        gates.run_gates((listing(1),), (Gate(), Gate()))
    class Mismatch:
        name = "expected"
        def check(self, item):
            return gates.GateResult("other", True, "okay")
    with pytest.raises(ValueError):
        gates.run_gates((listing(1),), (Mismatch(),))


def test_rc24a_c32_empty_gates_and_fixture_funnel_counts():
    from pathlib import Path
    import watch.yahoo_source as source
    gates = gates_module()
    assert gates.run_gates((), (gates.BidsAboveZeroGate(),)) == ()
    fixture = Path(__file__).resolve().parent / "fixtures/rc24/most_bid_rick_owens_2026-11-28.html"
    listings = source.parse_page(fixture.read_text()).listings
    verdicts = gates.run_gates(listings, (gates.BidsAboveZeroGate(),))
    assert gates.funnel_counts(verdicts, (gates.BidsAboveZeroGate(),)) == (("bids_above_zero", 14, 86),)


def test_rc24a_c30_no_gates_passes_and_gate_errors_become_error_results():
    # RC-24b criterion 34 supersedes the RC-24a half that expected the exception to propagate.
    gates = gates_module()
    verdict = gates.run_gates((listing(0),), ())[0]
    assert verdict.results == () and verdict.passed is True

    class BrokenGate:
        name = "broken"
        def check(self, item):
            raise RuntimeError("gate failure")

    verdict = gates.run_gates((listing(1),), (BrokenGate(),))[0]
    assert verdict.results == (gates.GateResult("broken", False, "error: RuntimeError", error=True),)
    assert verdict.passed is False
