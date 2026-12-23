"""RC-28: several name searches per brand (docs/specs/RC-28-several-searches.md, D94).

Yahoo's pages are fake and chosen by the requested address. A listing under two brands is tested in
tests/test_rc26_one_email.py, and the single-search rules in tests/test_rc27_name_search.py.
"""
import contextlib
import io
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
import requests

from rc24b_config import config_data, install_test_config, render_toml
from rc24c1_helpers import (
    NOW, PhotoFactory, Sender, db_rows, patch_photos, patch_sender, with_bids_record,
)
from rc24_pages import make_page

RICK = "103538"
SEARCHES = ("rick owens", "リックオウエンス", "DRKSHDW")


def page(*items):
    return make_page([with_bids_record(*item, title=f"Rick Owens {item[0]}") for item in items], total=len(items))


def fetch(monkeypatch, pages, searches=SEARCHES):
    """pages maps "tag" or a search text to a page, or to an exception to raise."""
    import watch.yahoo_source as source

    calls, sleeps = [], []

    def answer(url):
        query = parse_qs(urlsplit(url).query)
        key = "tag" if "brand_id" in query else query["p"][0]
        calls.append(key)
        if isinstance(pages[key], BaseException):
            raise pages[key]
        return pages[key]

    monkeypatch.setattr(source, "fetch_page", answer)
    return source.fetch_most_bid_listings(RICK, name_searches=searches, sleep=sleeps.append), calls, sleeps


PAGES = {
    "tag": page(("a", 5, 100), ("b", 1, 100)),
    "rick owens": page(("c", 9, 100), ("a", 5, 200)),
    "リックオウエンス": page(("c", 9, 200), ("a", 6, 300), ("d", 4, 100)),
    "DRKSHDW": page(("e", 5, 100), ("d", 4, 200)),
}


def test_every_search_is_read_in_order_and_each_listing_is_kept_once(monkeypatch):
    result, calls, sleeps = fetch(monkeypatch, PAGES)
    assert calls == ["tag", *SEARCHES]
    assert len(sleeps) == 3
    # the copy with more bids wins, and the earlier source wins a tie
    assert [(item.auction_id, item.bid_count, item.price_yen) for item in result.listings] == [
        ("c", 9, 100), ("a", 6, 300), ("e", 5, 100), ("d", 4, 100), ("b", 1, 100)
    ]
    assert (result.pages_fetched, result.record_count, result.duplicate_count, result.invalid_count) == (4, 9, 4, 0)
    assert result.empty_name_searches == ()


@pytest.mark.parametrize("failing", ["tag", *SEARCHES])
def test_any_source_that_fails_fails_them_all(monkeypatch, failing):
    with pytest.raises(requests.ConnectionError):
        fetch(monkeypatch, {**PAGES, failing: requests.ConnectionError("offline")})


def test_only_the_searches_that_returned_nothing_are_named(monkeypatch):
    result, _, _ = fetch(monkeypatch, {**PAGES, "rick owens": page(), "DRKSHDW": page()})
    assert result.empty_name_searches == ("rick owens", "DRKSHDW")


def test_a_bad_search_text_is_refused_before_anything_is_read(monkeypatch):
    with pytest.raises(ValueError):
        fetch(monkeypatch, {}, ("rick owens", " "))


# ---------------------------------------------------------------- the config


def _load(monkeypatch, tmp_path, searches):
    from watch.config import load_watch_config

    data = config_data()
    data["brands"]["rick_owens"]["name_searches"] = searches
    install_test_config(monkeypatch, tmp_path, render_toml(data))
    return load_watch_config().config.brands["rick_owens"].name_searches


def test_the_searches_keep_their_order(monkeypatch, tmp_path):
    assert _load(monkeypatch, tmp_path, list(SEARCHES)) == SEARCHES
    assert _load(monkeypatch, tmp_path, []) == ()


@pytest.mark.parametrize("repeat", ["rick owens", "RICK OWENS", "ｒｉｃｋ ｏｗｅｎｓ"])
def test_a_repeated_search_is_an_error(monkeypatch, tmp_path, repeat):
    from watch.config import WatchConfigError

    with pytest.raises(WatchConfigError, match=r"brands\.rick_owens\.name_searches\[1\]: name searches must not repeat"):
        _load(monkeypatch, tmp_path, ["rick owens", repeat])


def test_a_single_text_instead_of_a_list_is_an_error(monkeypatch, tmp_path):
    from watch.config import WatchConfigError

    with pytest.raises(WatchConfigError, match=r"brands\.rick_owens\.name_searches"):
        _load(monkeypatch, tmp_path, "rick owens")


# ---------------------------------------------------------------- the email's footer and the runner


def _emails(**overrides):
    from watch.bids_email import BrandListings, PageSummary, build_bids_email, build_daily_email

    summary = PageSummary(**dict(
        dict(listings_read=250, zero_bid_count=249, with_bids_count=1, womens_removed=0, keyword_removed=0,
             gate_error_count=0, passed_count=1, already_emailed_count=1, invalid_count=0, page_cap_reached=False),
        **overrides,
    ))
    common = dict(run_date=date(2026, 12, 22), created_at=NOW, nag_subject=None, nag_line=None, item_types={})
    return (
        build_daily_email([BrandListings("Rick Owens", (), summary)], {}, failed_brands=[], **common).text,
        build_bids_email([], {}, summary, brand_name="Rick Owens", **common).text,
    )


@pytest.mark.parametrize("count, daily, single", [
    (0, "Rick Owens: 250 listings read, 1 with bids.", "Yahoo page: 250 listings read,"),
    (1, "250 listings read from the brand page and a name search, 1 with bids.", "Yahoo brand page and name search: 250"),
    (3, "250 listings read from the brand page and 3 name searches, 1 with bids.", "Yahoo brand page and 3 name searches: 250"),
])
def test_the_footer_says_how_many_searches_it_counts(count, daily, single):
    texts = _emails(name_search_count=count)
    assert daily in texts[0]
    assert single in texts[1]


def test_the_footer_names_each_search_that_returned_nothing():
    for text in _emails(name_search_count=3, empty_name_searches=("rick owens", "DRKSHDW")):
        for name in ("rick owens", "DRKSHDW"):
            assert f'The name search "{name}" returned nothing at all, so Yahoo\'s search may have changed.' in text
        assert "リックオウエンス" not in text


def test_the_runner_counts_every_search(monkeypatch, tmp_path):
    import local_runner
    from watch.config import load_watch_config

    _load(monkeypatch, tmp_path, list(SEARCHES))
    assert local_runner._watch_timeout_seconds(load_watch_config().config.brands.values()) == 4 * 900


def test_a_real_run_stores_the_merged_counts_and_says_how_many_searches_it_used(monkeypatch, tmp_path):
    import db
    import watch.yahoo_source as source
    import watch_run

    _load(monkeypatch, tmp_path, list(SEARCHES))
    monkeypatch.setattr(watch_run, "_utc_now", lambda: NOW)
    monkeypatch.setattr(watch_run, "fetch_most_bid_listings", lambda brand_id, name_searches: (
        source.fetch_most_bid_listings(brand_id, name_searches=name_searches, sleep=lambda _: None)
    ))
    monkeypatch.setattr(source, "fetch_page", lambda url: (
        lambda query: PAGES["tag" if "brand_id" in query else query["p"][0]]
    )(parse_qs(urlsplit(url).query)))
    monkeypatch.delenv("RAINCHECK_DRY_RUN", raising=False)
    sender = patch_sender(monkeypatch, Sender())
    patch_photos(monkeypatch, PhotoFactory())
    with contextlib.redirect_stdout(io.StringIO()):
        db.init_db()

    assert watch_run.main(["--all-brands", "--email"]) == 0
    assert sender.calls[0].text.splitlines()[-1] == (
        "Rick Owens: 5 listings read from the brand page and 3 name searches, 5 with bids. "
        "Removed: 0 women's, 0 negative keyword, 0 unrelated. Passed: 5, 0 emailed before."
    )
    counts = "pages_fetched, record_count, parsed_count, duplicate_count, with_bids_count"
    assert db_rows(Path(db.get_db_path()), f"SELECT {counts} FROM watch_runs") == [(4, 9, 5, 4, 5)]


def test_the_footer_counts_unrelated_listings_only_for_a_brand_with_searches():
    for text in _emails(name_search_count=3, unrelated_removed=4):
        assert "0 negative keyword, 4 unrelated" in text
    for text in _emails():
        assert "unrelated" not in text
