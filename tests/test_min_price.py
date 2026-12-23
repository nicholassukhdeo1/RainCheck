"""The optional per-brand minimum price (D87): the setting, the gate, the email footer, and a full run.

A brand without `min_price_yen` must behave exactly as before, so the gate exists only when it is set.
"""
import contextlib
import io
import itertools
from datetime import timedelta
from pathlib import Path

import pytest

from rc24b_config import Raw, config_data, install_test_config, render_toml, write_config
from rc24b_html import make_listing
from rc24c1_helpers import (
    ARGV, EMAIL_ARGV, NOW, SURVIVORS, PhotoFactory, Sender, db_rows, emailed, html_facts, page_html, patch_photos,
    patch_sender,
)

BASE_GATES = ["not_womens", "negative_keywords"]


def data_with(min_price):
    data = config_data()
    data["brands"]["rick_owens"]["min_price_yen"] = min_price
    return data


def load(tmp_path, data):
    from watch.config import load_watch_config

    return load_watch_config(write_config(tmp_path / "w.toml", render_toml(data))).config


def gates_for(config):
    from watch.pipeline import build_shared_gates

    return build_shared_gates(config, config.brands["rick_owens"])


# ---------------------------------------------------------------- the setting


def test_the_minimum_is_optional_and_off_by_default(tmp_path):
    config = load(tmp_path, config_data())
    assert config.brands["rick_owens"].min_price_yen is None
    assert [gate.name for gate in gates_for(config)] == BASE_GATES + ["item_type"]


def test_a_brand_with_a_minimum_gets_the_min_price_gate_before_item_type(tmp_path):
    config = load(tmp_path, data_with(8000))
    assert config.brands["rick_owens"].min_price_yen == 8000
    assert [gate.name for gate in gates_for(config)] == BASE_GATES + ["min_price", "item_type"]


@pytest.mark.parametrize("bad", [0, -1, "8000", 8000.0, True, Raw("8_000.5"), [8000]])
def test_a_minimum_that_is_not_a_positive_whole_number_is_rejected_with_its_place(tmp_path, bad):
    from watch.config import WatchConfigError

    with pytest.raises(WatchConfigError) as caught:
        load(tmp_path, data_with(bad))
    assert "- brands.rick_owens.min_price_yen:" in str(caught.value)


# ---------------------------------------------------------------- the gate


@pytest.mark.parametrize("price, passed", [(1, False), (7999, False), (8000, True), (8001, True)])
def test_the_gate_keeps_the_minimum_itself_and_everything_above(price, passed):
    from watch.gates import MinPriceGate

    result = MinPriceGate(8000).check(make_listing(price=price, bidCount=1))
    assert result.gate == "min_price"
    assert result.passed is passed
    assert result.error is False
    assert result.reason == (f"¥{price:,}, at or above the ¥8,000 minimum" if passed else f"¥{price:,}, below the ¥8,000 minimum")


@pytest.mark.parametrize("bad", [0, -5, None, "8000", 8000.0, True])
def test_the_gate_refuses_a_minimum_that_is_not_a_positive_whole_number(bad):
    from watch.gates import MinPriceGate

    with pytest.raises(ValueError):
        MinPriceGate(bad)


def test_the_longest_possible_reason_still_fits_the_limit_of_a_gate_result():
    from watch.gates import MinPriceGate

    result = MinPriceGate(10**12).check(make_listing(price=10**12 - 1, bidCount=1))
    assert len(result.reason) <= 80


# ---------------------------------------------------------------- the email footer


def _email(**overrides):
    from watch import bids_email

    summary = bids_email.PageSummary(**dict(
        dict(listings_read=100, zero_bid_count=92, with_bids_count=8, womens_removed=2, keyword_removed=1,
             gate_error_count=0, passed_count=0, already_emailed_count=0, invalid_count=0, page_cap_reached=False),
        **overrides,
    ))
    return bids_email.build_bids_email(
        [], {}, summary, brand_name="Rick Owens", run_date=NOW.date(), created_at=NOW, nag_subject=None, nag_line=None,
        item_types={},
    )


def test_the_footer_names_the_minimum_and_how_many_were_below_it():
    email = _email(min_price_yen=8000, price_removed=5)
    line = "Removed: 2 women's, 1 negative keyword, 5 below ¥8,000, 0 gate errors."
    assert line in email.text.splitlines()
    assert line in html_facts(email.html).text


def test_the_footer_shows_a_zero_when_the_minimum_removed_nothing():
    assert "0 below ¥8,000," in _email(min_price_yen=8000, price_removed=0).text


def test_the_footer_says_nothing_about_price_for_a_brand_without_a_minimum():
    email = _email()
    assert "Removed: 2 women's, 1 negative keyword, 0 gate errors." in email.text.splitlines()
    assert "below" not in email.text


# ---------------------------------------------------------------- a full run


@pytest.fixture
def run(monkeypatch, tmp_path):
    """Run --email against a given page with a ¥25,000 minimum; everything outside the process is fake."""
    import db
    import watch.yahoo_source as source
    import watch_run

    install_test_config(monkeypatch, tmp_path, render_toml(data_with(25000)))
    ticks = itertools.count()
    monkeypatch.setattr(watch_run, "_utc_now", lambda: NOW + timedelta(seconds=next(ticks)))
    monkeypatch.delenv("RAINCHECK_DRY_RUN", raising=False)
    sender = patch_sender(monkeypatch, Sender())
    patch_photos(monkeypatch, PhotoFactory())
    with contextlib.redirect_stdout(io.StringIO()):
        db.init_db()

    def go(html, argv=EMAIL_ARGV):
        monkeypatch.setattr(source, "fetch_page", lambda url: html)
        return watch_run.main(argv)

    go.sender = sender
    go.db = Path(db.get_db_path())
    return go


def test_only_listings_at_the_minimum_are_emailed_and_the_rest_are_counted_and_stored(run, capsys):
    assert run(page_html()) == 0
    out = capsys.readouterr().out
    assert " gate.min_price.pass=3 gate.min_price.fail=5 " in out
    assert " survivors=3 " in out
    assert [auction_id for auction_id, _ in emailed(run.db)] == ["k1256981338", "t1255454907", "u1256991502"]
    (sent,) = run.sender.calls
    assert sent.subject.startswith("RainCheck: 3 listings with bids - Rick Owens - ")
    # Each gate checks every listing, so the two women's listings (¥18,000 and ¥9,000) count here too.
    assert "Removed: 2 women's, 0 negative keyword, 5 below ¥25,000, 0 gate errors." in sent.text
    rows = db_rows(run.db, "SELECT reason FROM watch_gate_results WHERE gate = 'min_price' AND auction_id = 'w1249215095'")
    assert [tuple(row) for row in rows] == [("¥1,200, below the ¥25,000 minimum",)]


def test_a_preview_applies_and_reports_the_minimum_too(run, capsys):
    assert run(page_html(), ARGV + ["--preview"]) == 0
    out = capsys.readouterr().out
    assert "RainCheck PREVIEW: 3 listings with bids - Rick Owens - " in out
    assert "5 below ¥25,000, 0 gate errors." in out


def test_a_listing_below_the_minimum_is_emailed_on_a_later_day_once_its_price_gets_there(run):
    assert run(page_html()) == 0
    risen = tuple((a, bids + 9, 26000) if a == "w1249215095" else (a, bids, price) for a, bids, price in SURVIVORS)
    assert run(page_html(survivors=risen)) == 0
    first, second = run.sender.calls
    assert "w1249215095" not in first.text
    assert "w1249215095" in second.text
    assert second.subject.startswith("RainCheck: 1 listing with bids - ")
