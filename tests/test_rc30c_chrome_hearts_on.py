"""RC-30c: Chrome Hearts is on in the committed config (docs/specs/RC-30-chrome-hearts.md, D97 to D99).

Test names carry the acceptance criterion they cover (c24 to c26).
Everything here reads the committed config/watches.toml.

No real seller ID appears here. Where a test needs a banned or trusted seller, it swaps the config's hash
for a made-up seller's hash in memory. Yahoo's pages, the sender, and the photos are fakes, and the database
is a fresh temporary file.
"""
import contextlib
import hashlib
import io
import itertools
import re
from datetime import timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from rc24_pages import make_page
from rc24b_html import category_path, make_listing
from rc24c1_helpers import (
    NOW, PhotoFactory, Sender, db_rows, html_facts, patch_photos, patch_sender, with_bids_record,
)

CH, RICK = "100710", "103538"
MEN, MENS_FASHION = 2084237910, 23176
SEARCHES = ("クロムハーツ", "chrome hearts", "matty boy")
NORMAL = "MadeUpNormalSellerForRc30cTests"
BANNED = "MadeUpBannedSellerForRc30cTests"
TRUSTED = "MadeUpTrustedSellerForRc30cTest"

ROOT_PATH = [(0, "オークション"), (23000, "ファッション")]
MEN_ENTRIES = ROOT_PATH + [(23172, "ブランド別"), (2084237909, "Chrome Hearts"), (MEN, "男性用")]
MEN_PATH = category_path(*MEN_ENTRIES)
CATEGORIES = {
    "men": (MEN_PATH, True),
    "men-other": (category_path(*MEN_ENTRIES, (2084237999, "その他")), True),
    "mens-fashion": (
        category_path(*ROOT_PATH, (MENS_FASHION, "メンズファッション"), (23196, "ジャケット、上着")), True,
    ),
    "mens-shoes": (category_path(*ROOT_PATH, (23200, "メンズシューズ")), False),
    "small-goods": (category_path(*ROOT_PATH, (23336, "ファッション小物")), False),
    "accessories": (category_path(*ROOT_PATH, (23140, "アクセサリー、時計")), False),
    "no-category-data": (None, False),
}


def config():
    from watch.config import load_watch_config

    return load_watch_config().config


def digest(seller_id):
    return hashlib.sha256(seller_id.encode("utf-8")).hexdigest()


def listing(*, tag=CH, path=MEN_PATH, seller_id=NORMAL, title="Chrome Hearts item", price=50000, bids=2):
    record = {"title": title, "price": price, "bidCount": bids}
    if tag is not None:
        record["brandId"] = int(tag)
    if path is not None:
        record["categoryPath"] = path
        record["category"] = path[-1]
    if seller_id is not None:
        record["seller"] = {"userId": seller_id}
    return make_listing(**record)


def judge(item, brand="chrome_hearts", loaded=None):
    """(passed, {gate name: result}) for one listing under one brand's committed gates."""
    from watch.pipeline import build_shared_gates, run_shared_stage

    loaded = config() if loaded is None else loaded
    (verdict,) = run_shared_stage((item,), build_shared_gates(loaded, loaded.brands[brand])).verdicts
    return verdict.passed, {result.gate: result for result in verdict.results}


def failed_gates(results):
    return sorted(name for name, result in results.items() if not result.passed)


# ---------------------------------------------------------------- criterion 24: the settings


def test_rc30c_c24_chrome_hearts_is_the_last_brand_with_these_settings():
    brands = config().brands
    assert list(brands)[-1] == "chrome_hearts"
    brand = brands["chrome_hearts"]
    assert (brand.name, brand.yahoo_brand_id) == ("Chrome Hearts", CH)
    assert brand.category_page_id == MEN
    assert brand.only_category_ids == (MEN, MENS_FASHION)
    assert brand.name_searches == SEARCHES
    assert brand.strict_everywhere is True
    assert [(rule.price_above_yen, rule.bids_above) for rule in brand.price_bid_rules] == [(35000, 0), (10000, 5)]
    assert [(rule.keyword, rule.unless) for rule in brand.negative_keywords] == [("風", ("風合い", "防風"))]
    assert brand.min_price_yen is None


def test_rc30c_c24_there_are_five_banned_sellers_and_one_trusted_seller():
    loaded = config()
    trusted = loaded.brands["chrome_hearts"].trusted_sellers
    assert [seller.note for seller in loaded.banned_sellers] == [f"replica seller {n}" for n in range(1, 6)]
    assert [seller.note for seller in trusted] == ["trusted store 1"]
    hashes = [seller.id_sha256 for seller in (*loaded.banned_sellers, *trusted)]
    assert all(re.fullmatch(r"[0-9a-f]{64}", value) for value in hashes)
    assert len(set(hashes)) == 6
    assert [key for key, brand in loaded.brands.items() if brand.trusted_sellers] == ["chrome_hearts"]


@pytest.mark.parametrize("index", range(5))
def test_rc30c_c24_each_ban_removes_that_seller_from_every_brand(index):
    loaded = config()
    assert len(loaded.banned_sellers) == 5
    banned = list(loaded.banned_sellers)
    banned[index] = banned[index].model_copy(update={"id_sha256": digest(BANNED)})
    loaded = loaded.model_copy(update={"banned_sellers": tuple(banned)})
    for key, brand in loaded.brands.items():
        item = listing(tag=brand.yahoo_brand_id, path=CATEGORIES["mens-fashion"][0], seller_id=BANNED)
        passed, results = judge(item, key, loaded)
        assert (passed, failed_gates(results)) == (False, ["banned_seller"]), key
        assert results["banned_seller"].reason == f"banned seller: replica seller {index + 1}"


def test_rc30c_c24_a_listing_without_a_seller_fails_for_every_brand_and_a_normal_seller_passes():
    for key, brand in config().brands.items():
        fields = {"tag": brand.yahoo_brand_id, "path": CATEGORIES["mens-fashion"][0]}
        passed, results = judge(listing(seller_id=None, **fields), key)
        assert (passed, failed_gates(results)) == (False, ["banned_seller"]), key
        assert results["banned_seller"].reason == "seller unknown"
        assert judge(listing(**fields), key)[0], key


def test_rc30c_c24_the_trusted_seller_needs_only_a_bid_and_only_for_chrome_hearts():
    loaded = config()
    brand = loaded.brands["chrome_hearts"]
    (seller,) = brand.trusted_sellers
    brand = brand.model_copy(update={"trusted_sellers": (seller.model_copy(update={"id_sha256": digest(TRUSTED)}),)})
    loaded = loaded.model_copy(update={"brands": {**loaded.brands, "chrome_hearts": brand}})
    store = {
        "tag": None, "path": CATEGORIES["accessories"][0], "seller_id": TRUSTED, "title": "風 pendant",
        "price": 11273, "bids": 1,
    }
    passed, results = judge(listing(**store), loaded=loaded)
    assert passed
    for name in ("negative_keywords", "name_match", "category_match", "price_bids"):
        assert results[name].reason.startswith("trusted seller, skipped: "), name
    # the same store's listing in Rick Owens's results is held to Rick Owens's gates
    assert not judge(listing(**store), "rick_owens", loaded)[0]


@pytest.mark.parametrize("title, passed", [
    ("クロムハーツ 風 トラッカージャケット", False),
    ("クロムハーツ 風合い トラッカージャケット", True),
    ("クロムハーツ 防風 トラッカージャケット", True),
    ("クロムハーツ 風合い 風 ジャケット", False),
])
def test_rc30c_c24_the_skip_word_and_its_exceptions(title, passed):
    found, results = judge(listing(title=title))
    assert found is passed
    assert failed_gates(results) == ([] if passed else ["negative_keywords"])


@pytest.mark.parametrize("price, bids, passed", [
    (35000, 1, False),
    (35001, 1, True),
    (10000, 20, False),
    (10001, 5, False),
    (10001, 6, True),
])
def test_rc30c_c24_the_two_price_and_bid_rules_at_their_limits(price, bids, passed):
    found, results = judge(listing(price=price, bids=bids))
    assert found is passed
    assert failed_gates(results) == ([] if passed else ["price_bids"])


@pytest.mark.parametrize("name", list(CATEGORIES))
def test_rc30c_c24_only_mens_clothing_passes_even_with_the_brands_tag(name):
    path, passed = CATEGORIES[name]
    found, results = judge(listing(path=path))
    assert found is passed
    assert failed_gates(results) == ([] if passed else ["category_match"])


@pytest.mark.parametrize("brand", ["rick_owens", "undercover"])
@pytest.mark.parametrize("price, passed", [(20000, False), (36000, True)])
def test_rc30c_c24_another_brand_holds_a_chrome_hearts_listing_to_these_rules(brand, price, passed):
    title = "Rick Owens x UNDERCOVER x Chrome Hearts"  # so each brand's name gate passes
    item = listing(path=CATEGORIES["mens-fashion"][0], price=price, bids=1, title=title)
    found, results = judge(item, brand)
    assert found is passed
    assert results["strict_brand"].passed is passed
    assert failed_gates(results) == ([] if passed else ["strict_brand"])


# ---------------------------------------------------------------- criterion 25: no other brand changes its limits


def test_rc30c_c25_only_chrome_hearts_has_price_and_bid_rules():
    assert [key for key, brand in config().brands.items() if brand.price_bid_rules] == ["chrome_hearts"]


def test_rc30c_c25_undercover_is_still_the_only_brand_with_a_minimum_price():
    minimums = {key: brand.min_price_yen for key, brand in config().brands.items() if brand.min_price_yen is not None}
    assert minimums == {"undercover": 8000}


# ---------------------------------------------------------------- criterion 26: one run, one email


def test_rc30c_c26_one_email_includes_chrome_hearts_with_one_row_for_a_shared_listing(monkeypatch, tmp_path, capsys):
    import db
    import watch.yahoo_source as source
    import watch_run

    def record(auction_id, title, **fields):
        return with_bids_record(
            auction_id, 3, 90000, title=title, seller={"userId": NORMAL},
            categoryPath=MEN_PATH, category=MEN_PATH[-1], **fields,
        )

    # "both" is on the Chrome Hearts men's page and in a Rick Owens name search
    both = record("both1", "Rick Owens x Chrome Hearts jacket")
    pages = {"men": [both, record("chonly1", "Chrome Hearts hoodie")], "rick owens": [both]}
    requested = []

    def fetch_page(url):
        requested.append(url)
        parts = urlsplit(url)
        query = parse_qs(parts.query)
        if "p" in query:
            key = query["p"][0]
        else:
            key = "men" if parts.path == f"/category/list/{MEN}/{CH}" else None
        records = pages.get(key, [])
        return make_page(records[int(query["b"][0]) - 1:], total=len(records))

    ticks = itertools.count()
    monkeypatch.setattr(watch_run, "_utc_now", lambda: NOW + timedelta(seconds=next(ticks)))
    monkeypatch.setattr(source.time, "sleep", lambda _: None)
    monkeypatch.setattr(source, "PAGE_PAUSE_SECONDS", 0)
    monkeypatch.setattr(source, "fetch_page", fetch_page)
    monkeypatch.delenv("RAINCHECK_DRY_RUN", raising=False)
    sender = patch_sender(monkeypatch, Sender())
    patch_photos(monkeypatch, PhotoFactory())
    with contextlib.redirect_stdout(io.StringIO()):
        db.init_db()

    assert watch_run.main(["--all-brands", "--email"]) == 0, capsys.readouterr().err

    searched = {parse_qs(urlsplit(url).query).get("p", [None])[0] for url in requested}
    assert set(SEARCHES) <= searched
    (sent,) = sender.calls
    assert sent.text.count("/auction/both1") == 1
    assert sent.text.count("/auction/chonly1") == 1
    assert "Chrome Hearts" in sent.text
    footer = [line for line in sent.text.splitlines() if line.startswith("Chrome Hearts: ")]
    assert len(footer) == 1 and "Passed: 2" in footer[0]
    assert footer[0] in html_facts(sent.html).text
    path = Path(db.get_db_path())
    assert db_rows(
        path, "SELECT yahoo_brand_id FROM watch_emailed_listings WHERE auction_id = 'both1' ORDER BY yahoo_brand_id"
    ) == [(CH,), (RICK,)]
