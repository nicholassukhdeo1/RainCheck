"""RC-27: search a brand's name across all of Yahoo (docs/specs/RC-27-name-search.md, D91 to D93).

Yahoo's pages are fake and chosen by the requested address, the sender and the photos are fakes, and the
database is a fresh temporary file. Nothing touches the network.
"""
import contextlib
import io
import itertools
from datetime import timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
import requests

from rc24b_config import config_data, install_test_config, render_toml
from rc24c1_helpers import (
    NOW, PhotoFactory, Sender, db_rows, emailed, html_facts, patch_photos, patch_sender, with_bids_record,
)
from rc24_pages import make_page, make_record

RICK, VISVIM = "103538", "105731"
EMAIL = ["--all-brands", "--email"]


def rows(*items, zero=0, prefix="z"):
    """Records with bids, then `zero` records without."""
    records = [with_bids_record(*item, title=f"title {item[0]}") for item in items]
    return records + [make_record(auctionId=f"{prefix}{n}", title=f"zero {n}", bidCount=0) for n in range(zero)]


class Yahoo:
    """Pages by source ("tag" or "name") and start offset; an exception is raised instead of returned."""

    def __init__(self, tag, name):
        self.pages = {"tag": tag, "name": name}
        self.calls = []

    def __call__(self, url):
        query = parse_qs(urlsplit(url).query)
        source = "tag" if "brand_id" in query else "name"
        start = int(query["b"][0])
        self.calls.append((source, query["brand_id"][0] if source == "tag" else query["p"][0], start))
        answer = self.pages[source]
        if isinstance(answer, dict):
            answer = answer[start]
        if isinstance(answer, BaseException):
            raise answer
        return answer


def fetch(monkeypatch, tag, name, **kwargs):
    import watch.yahoo_source as source

    yahoo, sleeps = Yahoo(tag, name), []
    monkeypatch.setattr(source, "fetch_page", yahoo)
    kwargs.setdefault("name_searches", ("visvim",))
    return source.fetch_most_bid_listings(VISVIM, sleep=sleeps.append, **kwargs), yahoo, sleeps


def facts(result):
    return [(listing.auction_id, listing.bid_count) for listing in result.listings]


# ---------------------------------------------------------------- the address


def test_the_search_covers_every_section_and_sorts_by_most_bids():
    from watch.yahoo_source import build_name_search_url

    parts = urlsplit(build_name_search_url("visvim"))
    assert (parts.scheme, parts.netloc, parts.path) == ("https", "auctions.yahoo.co.jp", "/search/search")
    assert parse_qs(parts.query, keep_blank_values=True) == {
        "auccat": [""], "p": ["visvim"], "b": ["1"], "n": ["100"], "select": ["3"], "mode": ["3"],
    }
    assert parse_qs(urlsplit(build_name_search_url("visvim", 101)).query)["b"] == ["101"]


@pytest.mark.parametrize("text", ["NUMBER (N)INE", "a&brand_id=1#x", "ヴィズヴィム", "50% {start}"])
def test_the_search_text_cannot_change_the_rest_of_the_address(text):
    from watch.yahoo_source import build_name_search_url

    query = parse_qs(urlsplit(build_name_search_url(text)).query)
    assert query["p"] == [text]
    assert sorted(query) == ["b", "mode", "n", "p", "select"]


@pytest.mark.parametrize("text", ["", "  ", None, 5])
def test_an_empty_search_is_refused(text):
    from watch.yahoo_source import build_name_search_url

    with pytest.raises(ValueError):
        build_name_search_url(text)


@pytest.mark.parametrize("start", [0, True, 1.0])
def test_a_bad_start_is_refused(start):
    from watch.yahoo_source import build_name_search_url

    with pytest.raises(ValueError):
        build_name_search_url("visvim", start)


# ---------------------------------------------------------------- reading both sources


def test_both_sources_are_merged_with_most_bids_first(monkeypatch):
    result, yahoo, sleeps = fetch(
        monkeypatch,
        make_page(rows(("t1", 5, 100), ("t2", 1, 100), zero=2, prefix="tz")),
        make_page(rows(("n1", 9, 100), ("n2", 5, 100), ("n3", 1, 100), zero=1, prefix="nz")),
    )
    # ties keep the brand page's listings first
    assert facts(result) == [("n1", 9), ("t1", 5), ("n2", 5), ("t2", 1), ("n3", 1), ("tz0", 0), ("tz1", 0), ("nz0", 0)]
    assert yahoo.calls == [("tag", VISVIM, 1), ("name", "visvim", 1)]
    assert len(sleeps) == 1  # the same pause between the two sources as between two pages
    assert (result.pages_fetched, result.record_count, result.duplicate_count) == (2, 8, 0)


def test_a_listing_in_both_sources_is_kept_once_with_the_brand_pages_copy_on_a_tie(monkeypatch):
    result, _, _ = fetch(
        monkeypatch,
        make_page(rows(("t1", 5, 100), zero=1, prefix="both")),
        make_page(rows(("t1", 5, 200), ("n1", 2, 100), zero=1, prefix="both")),
    )
    assert result.listings[0].price_yen == 100
    assert facts(result) == [("t1", 5), ("n1", 2), ("both0", 0)]
    assert result.duplicate_count == 2
    assert result.record_count == len(result.listings) + result.invalid_count + result.duplicate_count == 5


def test_a_bid_placed_between_the_two_reads_is_not_lost(monkeypatch):
    result, _, _ = fetch(
        monkeypatch,
        make_page(rows(("t1", 5, 100), zero=2, prefix="both")),
        make_page(rows(("t1", 6, 200), ("both1", 1, 300), zero=1, prefix="both")),
    )
    assert [(item.auction_id, item.bid_count, item.price_yen) for item in result.listings] == [
        ("t1", 6, 200), ("both1", 1, 300), ("both0", 0, 1000)
    ]
    assert result.duplicate_count == 3


def test_records_that_cannot_be_read_are_counted_from_both_sources(monkeypatch):
    broken = {"auctionId": "x"}
    result, _, _ = fetch(
        monkeypatch, make_page(rows(("t1", 1, 100)) + [broken]), make_page(rows(("n1", 1, 100)) + [broken, broken])
    )
    assert result.invalid_count == 3
    assert result.record_count == 5


def test_the_name_search_reads_more_pages_only_while_they_can_hold_bids(monkeypatch):
    full = make_page(rows(*[(f"a{n}", 3, 100) for n in range(100)]), total=250)
    last = make_page(rows(("b1", 2, 100), zero=5), total=250)
    result, yahoo, sleeps = fetch(monkeypatch, make_page(rows(zero=1, prefix="tz")), {1: full, 101: last})
    assert yahoo.calls == [("tag", VISVIM, 1), ("name", "visvim", 1), ("name", "visvim", 101)]
    assert len(sleeps) == 2
    assert result.pages_fetched == 3
    assert not result.page_cap_reached


@pytest.mark.parametrize("limit", [{}, {"max_pages": 2}])
def test_each_source_has_its_own_page_limit(monkeypatch, limit):
    starts = [1, 101, 201, 301, 401][: limit.get("max_pages", 5)]

    def full_pages(prefix):
        return {
            start: make_page(rows(*[(f"{prefix}{start + n}", 3, 100) for n in range(100)]), total=9000)
            for start in starts
        }

    result, yahoo, _ = fetch(monkeypatch, full_pages("t"), full_pages("n"), **limit)
    assert yahoo.calls == [("tag", VISVIM, s) for s in starts] + [("name", "visvim", s) for s in starts]
    assert result.page_cap_reached


@pytest.mark.parametrize("capped", ["tag", "name"])
def test_a_page_limit_reached_in_either_source_is_reported(monkeypatch, capped):
    pages = {"tag": make_page(rows(zero=1, prefix="t")), "name": make_page(rows(zero=1, prefix="n"))}
    pages[capped] = make_page(rows(*[(f"a{n}", 3, 100) for n in range(100)]), total=900)
    result, _, _ = fetch(monkeypatch, pages["tag"], pages["name"], max_pages=1)
    assert result.page_cap_reached


def test_a_search_with_no_results_adds_nothing(monkeypatch):
    result, _, _ = fetch(monkeypatch, make_page(rows(("t1", 1, 100))), make_page([], total=0))
    assert facts(result) == [("t1", 1)]


def test_a_brand_without_a_name_search_reads_only_its_page(monkeypatch):
    result, yahoo, sleeps = fetch(monkeypatch, make_page(rows(("t1", 1, 100))), AssertionError("not asked for"), name_searches=())
    assert facts(result) == [("t1", 1)]
    assert yahoo.calls == [("tag", VISVIM, 1)]
    assert sleeps == []


def test_the_result_names_a_search_that_returned_nothing(monkeypatch):
    tag = make_page(rows(("t1", 1, 100)))
    assert fetch(monkeypatch, tag, make_page(rows(("t1", 1, 100), zero=2)))[0].empty_name_searches == ()
    assert fetch(monkeypatch, tag, make_page([], total=0))[0].empty_name_searches == ("visvim",)
    assert fetch(monkeypatch, tag, None, name_searches=())[0].empty_name_searches == ()


# ---------------------------------------------------------------- the config


def _load(monkeypatch, tmp_path, **visvim):
    from watch.config import load_watch_config

    data = config_data()
    data["brands"]["visvim"] = {"name": "Visvim", "yahoo_brand_id": VISVIM, **visvim}
    install_test_config(monkeypatch, tmp_path, render_toml(data))
    return load_watch_config().config


def test_name_search_is_optional(monkeypatch, tmp_path):
    config = _load(monkeypatch, tmp_path, name_searches=["visvim"])
    assert config.brands["visvim"].name_searches == ("visvim",)
    assert config.brands["rick_owens"].name_searches == ()


@pytest.mark.parametrize("value", ["", "  ", " visvim", "vis\nvim", 5, True])
def test_a_bad_name_search_stops_the_run_and_names_the_setting(monkeypatch, tmp_path, value):
    from watch.config import WatchConfigError

    with pytest.raises(WatchConfigError, match=r"brands\.visvim\.name_searches\[0\]"):
        _load(monkeypatch, tmp_path, name_searches=[value])


def test_the_committed_name_searches():
    from watch.config import load_watch_config

    brands = load_watch_config().config.brands
    assert {key: brand.name_searches for key, brand in brands.items() if brand.name_searches} == {
        "rick_owens": ("rick owens", "リックオウエンス", "DRKSHDW"),
        "kapital": ("kapital", "キャピタル", '"KOUNTRY"'),
        "undercover": ("アンダーカバー", "undercover", "UNDERCOVERISM"),
        "number_nine": ("ナンバーナイン", "NUMBER (N)INE", "NUMBER NINE"),
        "visvim": ("visvim", "ビズビム", "ヴィズヴィム"),
        "vetements": ("ヴェトモン", "vetements", "ヴェットモン"),
        "chrome_hearts": ("クロムハーツ", "chrome hearts", "matty boy"),
        "supreme": ("supreme", "シュプリーム", "シュープリーム"),
    }


# ---------------------------------------------------------------- the daily email


@pytest.fixture
def env(monkeypatch, tmp_path):
    import db
    import watch.yahoo_source as source
    import watch_run

    data = config_data()
    data["brands"] = {
        "visvim": {
            "name": "Visvim", "yahoo_brand_id": VISVIM, "name_searches": ["visvim"],
            "negative_keywords": [{"keyword": "wrangler", "reason": "test", "added": NOW.date()}],
        }
    }
    install_test_config(monkeypatch, tmp_path, render_toml(data))
    ticks = itertools.count()
    monkeypatch.setattr(watch_run, "_utc_now", lambda: NOW + timedelta(seconds=next(ticks)))
    monkeypatch.setattr(source.time, "sleep", lambda _: None)
    monkeypatch.setattr(source, "PAGE_PAUSE_SECONDS", 0)
    monkeypatch.delenv("RAINCHECK_DRY_RUN", raising=False)
    yahoo = Yahoo(
        make_page(rows(("tag1", 1, 25000), zero=3, prefix="tz")),
        make_page(
            [with_bids_record("moncler", 2, 11, title="MONCLER V 2visvim"),
             with_bids_record("jeans", 2, 3410, title="Wrangler jeans"),
             with_bids_record("name1", 1, 40000, title="VISVIM SHIRT")]
            + rows(zero=4, prefix="nz")
        ),
    )
    monkeypatch.setattr(source, "fetch_page", yahoo)
    with contextlib.redirect_stdout(io.StringIO()):
        db.init_db()
    return type("Env", (), {
        "yahoo": yahoo, "sender": patch_sender(monkeypatch, Sender()), "photos": patch_photos(monkeypatch, PhotoFactory()),
        "db": Path(db.get_db_path()), "run": staticmethod(watch_run.main),
    })


FOOTER = (
    "Visvim: 11 listings read from the brand page and a name search, 4 with bids. "
    "Removed: 0 women's, 1 negative keyword, 1 unrelated. Passed: 3, 0 emailed before."
)


def test_listings_from_both_sources_go_through_the_gates_into_one_email(env, capsys):
    assert env.run(EMAIL) == 0
    (sent,) = env.sender.calls
    positions = [sent.text.index(f"/auction/{auction_id}") for auction_id in ("moncler", "tag1", "name1")]
    assert positions == sorted(positions)
    assert "jeans" not in sent.text
    assert sent.text.splitlines()[-1] == FOOTER
    assert FOOTER in html_facts(sent.html).text
    assert "pages=2 records=11 parsed=11 invalid=0 duplicate=0 zero_bids=7 with_bids=4" in capsys.readouterr().out
    assert db_rows(env.db, "SELECT pages_fetched, record_count, with_bids_count, survivor_count FROM watch_runs") == [
        (2, 11, 4, 3)
    ]


def test_a_listing_found_by_either_source_is_emailed_only_once(env):
    env.run(EMAIL)
    # the seller adds the tag, so the same listing now shows up on the brand page
    env.yahoo.pages = {"tag": make_page(rows(("name1", 3, 41000))), "name": make_page([with_bids_record("new1", 1, 500, title="visvim tee")])}
    assert env.run(EMAIL) == 0
    assert "/auction/new1" in env.sender.calls[1].text
    assert "/auction/name1" not in env.sender.calls[1].text
    assert [auction_id for auction_id, _ in emailed(env.db, VISVIM)] == ["moncler", "name1", "new1", "tag1"]


@pytest.mark.parametrize("source", ["tag", "name"])
def test_a_source_that_fails_fails_the_brand_and_marks_nothing(env, source, capsys):
    env.yahoo.pages[source] = requests.ConnectionError("offline")
    assert env.run(EMAIL) == 1  # the only brand failed, so nothing is sent and the runner tries again
    assert env.sender.calls == []
    assert emailed(env.db, VISVIM) == []
    assert "Visvim (105731) was not checked" in capsys.readouterr().err


def test_the_one_brand_email_says_a_name_search_was_included(env):
    assert env.run(["--yahoo-brand-id", VISVIM, "--email"]) == 0
    lines = env.sender.calls[0].text.splitlines()
    assert "Yahoo brand page and name search: 11 listings read, 7 with no bids, 4 with bids." in lines


EMPTY_SEARCH = 'The name search "visvim" returned nothing at all, so Yahoo\'s search may have changed.'


@pytest.mark.parametrize("args", [EMAIL, ["--yahoo-brand-id", VISVIM, "--email"]])
def test_a_name_search_that_returns_nothing_is_said_out_loud(env, args):
    assert env.run(args) == 0
    env.yahoo.pages["name"] = make_page([], total=0)
    assert env.run(args) == 0
    first, second = env.sender.calls
    assert EMPTY_SEARCH not in first.text
    assert EMPTY_SEARCH in second.text
    assert EMPTY_SEARCH in html_facts(second.html).text


# ---------------------------------------------------------------- the runner


@pytest.mark.parametrize("searches, seconds", [(0, 2700), (1, 3600), (3, 5400)])
def test_the_watch_jobs_time_limit_grows_with_each_name_search(monkeypatch, tmp_path, searches, seconds):
    import local_runner

    data = config_data()
    data["brands"] = {
        f"b{n}": {"name": f"B{n}", "yahoo_brand_id": str(n + 1), **({"name_searches": ["b"]} if n < searches else {})}
        for n in range(3)
    }
    install_test_config(monkeypatch, tmp_path, render_toml(data))
    assert local_runner._watch_timeout_seconds(_brands()) == seconds


def _brands():
    from watch.config import load_watch_config

    return load_watch_config().config.brands.values()
