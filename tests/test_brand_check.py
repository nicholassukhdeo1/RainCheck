"""The brand check: which spellings to search for, and whether each needs quotation marks."""
from datetime import datetime
from urllib.parse import parse_qs, urlsplit

import pytest
import tomllib

from rc24_pages import make_page
from rc24b_html import category_path

KAPITAL = "106095"
FASHION = category_path((0, "オークション"), (23000, "ファッション"))
CARS = category_path((0, "オークション"), (26318, "自動車、オートバイ"))
MORNING = datetime(2026, 12, 23, 9, 0)


def record(auction_id, title, bids=0, path=FASHION, **fields):
    # a seller, because the committed config bans sellers and so also removes an unknown one (RC-30c)
    seller = {"userId": "MadeUpSellerForTheseTests123"}
    return {"auctionId": auction_id, "title": title, "price": 9000, "bidCount": bids, "categoryPath": path,
            "seller": seller, **fields}


BRAND_PAGE = [record("t1", "KAPITAL キャピタル shirt", 2, brandId=106095), record("t2", "KAPITAL KOUNTRY hat", brandId=106095),
              record("t3", "KAPITAL キャピタル pants", brandId=106095), record("t4", "KAPITAL oldname", brandId=106095)]
TIRES = [record(f"c{n}", "OPEN COUNTRY tire", 9, CARS) for n in range(9)]
PAGES = {
    "tag": make_page(BRAND_PAGE, total=4),
    "kapital": make_page([record("k1", "KAPITAL coat", 5), record("k2", "KAPITAL parts", 3, CARS)], total=40),
    '"kapital"': make_page([record("k1", "KAPITAL coat", 5)], total=30),
    "キャピタル": make_page([record("k1", "KAPITAL coat", 5)], total=40),
    '"キャピタル"': make_page([record("j1", "キャピタル shirt", 1)], total=20),
    "KOUNTRY": make_page(TIRES + [record("k3", "KOUNTRY tee", 1)], total=113393),
    '"KOUNTRY"': make_page([record("k3", "KOUNTRY tee", 1)], total=178),
}


@pytest.fixture
def run(monkeypatch, capsys):
    import brand_check

    def go(*args, pages=PAGES, now=MORNING):
        calls, sleeps = [], []

        class Response:
            def __init__(self, page):
                self.status_code = page if isinstance(page, int) else 200
                self.content = b"" if isinstance(page, int) else page.encode()

        def get(url, *, timeout):
            assert timeout > 0
            query = parse_qs(urlsplit(url).query)
            calls.append("tag" if "brand_id" in query else query["p"][0])
            return Response(pages[calls[-1]])

        monkeypatch.setattr(brand_check.requests, "get", get)
        monkeypatch.setattr(brand_check.time, "sleep", sleeps.append)
        monkeypatch.setattr(brand_check, "_now", lambda: now)
        code = brand_check.main(list(args))
        captured = capsys.readouterr()
        return code, captured.out, captured.err, calls, sleeps

    return go


SPELLINGS = ["--name", "Kapital", "--spelling", "KOUNTRY", "--spelling", "oldname", "--spelling", "キャピタル", "--spelling", "kapital"]


def test_without_spellings_it_lists_the_common_words_and_womens_categories(run):
    pages = {"tag": make_page(BRAND_PAGE + [record("w", "KAPITAL dress", path=category_path((77, "女性用")))], total=5)}
    code, out, _, calls, _ = run(KAPITAL, pages=pages)
    assert code == 0
    assert calls == ["tag"]
    words = [line.split() for line in out.splitlines() if line.startswith("  ")]
    assert words[0] == ["5", "100%", "kapital"]
    assert ["2", "40%", "キャピタル"] in words
    assert "77 女性用 (1 listing)" in out


def test_it_picks_the_three_most_common_spellings_and_quotes_only_where_needed(run):
    code, out, _, calls, _ = run(KAPITAL, *SPELLINGS)
    assert code == 0
    line = next(line for line in out.splitlines() if line.startswith("name_searches"))
    # KOUNTRY and oldname are in one title each, and a tie keeps the order given
    assert tomllib.loads(line)["name_searches"] == ["kapital", "キャピタル", '"KOUNTRY"']
    assert calls == ["tag", "kapital", '"kapital"', "キャピタル", '"キャピタル"', "KOUNTRY", '"KOUNTRY"']


def test_a_word_yahoo_reads_as_another_word_is_quoted(run):
    code, out, *_ = run(KAPITAL, "--name", "Kapital", "--spelling", "KOUNTRY", "--spelling", "kapital")
    line = next(line for line in out.splitlines() if line.startswith("name_searches"))
    assert tomllib.loads(line)["name_searches"] == ["kapital", '"KOUNTRY"']
    assert "KOUNTRY: quotation marks NEEDED" in out
    assert "113,393 results, 10% of the first page names the brand" in out
    assert "178 results, 100% of the first page names the brand" in out
    assert "kapital: quotation marks not needed" in out


def test_it_shows_what_the_real_filter_keeps_and_drops(run):
    _, out, *_ = run(KAPITAL, "--name", "Kapital", "--spelling", "kapital")
    kept, dropped = out.split("Dropped by the filters")
    assert "KAPITAL coat" in kept
    assert "KAPITAL parts" in dropped and "outside the clothing sections" in dropped
    assert "KAPITAL キャピタル shirt" not in out.split("Extra listings with bids")[1]  # already on the brand page


def test_a_brand_that_is_not_in_the_config_yet_can_be_checked(run):
    code, out, *_ = run("999", "--name", "New Brand", "--spelling", "kapital")
    assert code == 0
    assert 'name_searches = ["kapital"]' in out


def test_a_spelling_with_no_results_is_said_out_loud(run):
    pages = PAGES | {"kapital": make_page([], total=0), '"kapital"': make_page([], total=0)}
    code, out, *_ = run(KAPITAL, "--name", "Kapital", "--spelling", "kapital", pages=pages)
    assert code == 0
    assert "kapital: no results" in out
    assert "name_searches = []" in out


def test_it_reads_one_page_at_a_time_with_a_pause(run):
    *_, calls, sleeps = run(KAPITAL, "--name", "Kapital", "--spelling", "kapital")
    assert len(calls) == 3
    assert sleeps == [2.5, 2.5]


@pytest.mark.parametrize("failing", ["tag", "kapital", '"kapital"'])
def test_it_stops_at_the_first_error_and_never_retries(run, failing):
    code, out, err, calls, _ = run(KAPITAL, "--name", "Kapital", "--spelling", "kapital", pages=PAGES | {failing: 500})
    assert code == 1
    assert calls[-1] == failing and calls.count(failing) == 1
    assert "HTTP 500" in err and "do not retry" in err
    assert "name_searches =" not in out


@pytest.mark.parametrize("hour, allowed", [(17, True), (18, False), (23, False), (0, True)])
def test_it_stays_away_from_the_daily_run(run, hour, allowed):
    code, _, err, calls, _ = run(KAPITAL, now=datetime(2026, 12, 23, hour, 30))
    assert (code == 0) is allowed
    assert bool(calls) is allowed
    assert allowed or "daily run" in err


def test_spellings_need_a_name(run):
    with pytest.raises(SystemExit):
        run(KAPITAL, "--spelling", "kapital")


def test_a_config_mistake_is_one_line_without_the_pasted_text(monkeypatch, capsys, tmp_path):
    from datetime import datetime

    import brand_check
    import watch.config

    pasted = "Zq7PastedMadeUpSellerId123456"
    path = tmp_path / "watches.toml"
    already_banned = len(watch.config.load_watch_config().config.banned_sellers)  # the pasted entry comes after these
    path.write_text(
        watch.config.CONFIG_PATH.read_text(encoding="utf-8")
        + f'\n[[banned_sellers]]\nid_sha256 = "{pasted}"\nnote = "made up"\nadded = 2026-12-23\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(watch.config, "CONFIG_PATH", path)
    monkeypatch.setattr(brand_check, "_now", lambda: datetime(2026, 12, 23, 10))
    assert brand_check.main(["106095"]) == 1
    captured = capsys.readouterr()
    assert captured.err.startswith("Error: ") and f"banned_sellers[{already_banned}].id_sha256" in captured.err
    assert pasted not in captured.out + captured.err
