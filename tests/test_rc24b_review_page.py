"""RC-24b1 photo review page (criteria 39-47)."""
import html
import importlib.util
import re
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from rc24b_html import (
    KEYWORD_TITLE,
    build_stage,
    card_part,
    cards_in,
    fixture_listings,
    make_listing,
    parse_review_page,
)

ROOT = Path(__file__).resolve().parents[1]
STARTED = datetime(2026, 11, 28, 13, 0, 0, tzinfo=timezone.utc)
KEYWORD_SECTION = "Removed by a negative keyword"
ERROR_SECTION = "Gate errors"
EMPTY_SENTENCE = "Nothing was removed by a negative keyword, and no gate raised an error."


def render(stage, brand="103538", started_at=STARTED):
    from watch.review_page import render_review_page

    return render_review_page(stage, yahoo_brand_id=brand, started_at=started_at)


def removed_and_kept(tmp_path, **a1):
    a1_record = {"auctionId": "a1", "title": KEYWORD_TITLE, "bidCount": 3, "imageUrl": "https://img.example.test/a1.jpg"}
    a1_record.update(a1)
    listings = [make_listing(**a1_record), make_listing(auctionId="a2", title="Rick Owens tee", bidCount=2,
                                                        imageUrl="https://img.example.test/a2.jpg")]
    return build_stage(tmp_path, listings)


def explode_not_womens_on_a1(monkeypatch):
    from watch.gates import NotWomensGate

    original = NotWomensGate.check

    def check(self, listing):
        if listing.auction_id == "a1":
            raise KeyError("boom")
        return original(self, listing)

    monkeypatch.setattr(NotWomensGate, "check", check)


def test_rc24b_c39_one_keyword_card_with_photo_reason_title_and_link(tmp_path):
    page = render(removed_and_kept(tmp_path))
    assert page.count('<article class="card"') == 1
    parsed = parse_review_page(page)
    assert len(parsed.cards) == 1
    card = parsed.cards[0]
    assert card["auction_id"] == "a1"
    assert card["section"].startswith(KEYWORD_SECTION)
    assert card_part(card, "img")["attrs"]["src"] == "https://img.example.test/a1.jpg"
    assert card_part(card, "p.reason")["text"] == "negative keyword 風"
    title = card_part(card, "p.title")
    assert title["text"] == KEYWORD_TITLE and title["attrs"].get("lang") == "ja"
    link = card_part(card, "a")
    assert link["attrs"]["href"] == "https://auctions.yahoo.co.jp/jp/auction/a1"
    assert link["attrs"]["rel"] == "noopener noreferrer"
    assert link["attrs"].get("target") == "_blank"
    assert link["text"] == "Open listing a1"
    assert 'data-auction-id="a2"' not in page and "/auction/a2" not in page
    assert "Rick Owens tee" not in page and "a2.jpg" not in page


def test_rc24b_c39_card_parts_come_in_the_documented_order(tmp_path):
    card = parse_review_page(render(removed_and_kept(tmp_path))).cards[0]
    assert [part["kind"] for part in card["parts"]] == ["img", "p.reason", "p.title", "a"]


def test_rc24b_c40_keyword_card_even_when_not_womens_also_failed(tmp_path):
    from rc24b_html import category_path

    both = make_listing(
        auctionId="a1", title=KEYWORD_TITLE, bidCount=3, categoryPath=category_path((0, "オークション"), (23312, "x")),
        category={"id": 23312, "name": "x"},
    )
    only_womens = make_listing(
        auctionId="a2", title="Rick Owens tee", bidCount=2, categoryPath=category_path((0, "オークション"), (23312, "x")),
        category={"id": 23312, "name": "x"},
    )
    stage = build_stage(tmp_path, [both, only_womens])
    parsed = parse_review_page(render(stage))
    assert [card["auction_id"] for card in parsed.cards] == ["a1"]


def test_rc24b_c41_gate_error_card_and_second_keyword_card(tmp_path, monkeypatch):
    explode_not_womens_on_a1(monkeypatch)
    stage = removed_and_kept(tmp_path)
    parsed = parse_review_page(render(stage))
    assert f"{ERROR_SECTION} (1)" in parsed.h2 and f"{KEYWORD_SECTION} (1)" in parsed.h2
    assert len(parsed.cards) == 2
    (error_card,) = cards_in(parsed, ERROR_SECTION)
    assert error_card["auction_id"] == "a1"
    assert card_part(error_card, "p.gate")["text"] == "Gate: not_womens"
    assert card_part(error_card, "p.reason")["text"] == "error: KeyError"
    assert card_part(error_card, "img")["attrs"]["src"] == "https://img.example.test/a1.jpg"
    assert card_part(error_card, "a")["attrs"]["href"] == "https://auctions.yahoo.co.jp/jp/auction/a1"
    assert card_part(error_card, "p.title")["text"] == KEYWORD_TITLE
    assert [part["kind"] for part in error_card["parts"]] == ["img", "p.gate", "p.reason", "p.title", "a"]
    (keyword_card,) = cards_in(parsed, KEYWORD_SECTION)
    assert keyword_card["auction_id"] == "a1"


def test_rc24b_c41_error_card_without_a_keyword_match_is_the_only_card(tmp_path, monkeypatch):
    explode_not_womens_on_a1(monkeypatch)
    stage = removed_and_kept(tmp_path, title="Rick Owens tee")
    parsed = parse_review_page(render(stage))
    assert [(c["section"].split(" (")[0], c["auction_id"]) for c in parsed.cards] == [(ERROR_SECTION, "a1")]
    assert f"{KEYWORD_SECTION} (0)" in parsed.h2


def test_rc24b_c41_a_listing_that_errors_in_two_gates_gets_two_cards(tmp_path):
    class Exploding:
        def __init__(self, name):
            self.name = name

        def check(self, listing):
            raise KeyError("x")

    stage = build_stage(tmp_path, [make_listing(auctionId="a1")], gates=(Exploding("one"), Exploding("two")))
    parsed = parse_review_page(render(stage))
    cards = cards_in(parsed, ERROR_SECTION)
    assert [card_part(c, "p.gate")["text"] for c in cards] == ["Gate: one", "Gate: two"]


def test_rc24b_c42_hostile_text_is_escaped(tmp_path):
    title = '<script>alert("x")</script> & \'q\''
    image = 'https://img.example.test/a.jpg?x="><b>'
    stage = removed_and_kept(tmp_path, title=title + " 風", imageUrl=image)
    page = render(stage)
    assert html.escape(title + " 風", quote=True) in page
    assert '"><b>' not in page
    assert html.escape(image, quote=True) in page
    assert "<script" not in page.lower()
    assert re.search(r"\son[a-z]+\s*=", page, re.IGNORECASE) is None
    parsed = parse_review_page(page)
    assert parsed.script_tags == 0
    card = parsed.cards[0]
    assert card_part(card, "img")["attrs"]["src"] == image
    assert card_part(card, "p.title")["text"] == title + " 風"


@pytest.mark.parametrize("image", [
    "javascript:alert(1)",
    "data:image/png;base64,AAAA",
    "//img.example.test/a.jpg",
    "img/a.jpg",
    None,
])
def test_rc24b_c43_unusable_image_urls_give_no_img_and_say_no_photo(tmp_path, image):
    overrides = {"imageUrl": image} if image is not None else {}
    stage = build_stage(tmp_path, [make_listing(auctionId="a1", title=KEYWORD_TITLE, bidCount=3, **overrides)])
    page = render(stage)
    assert "<img" not in page
    card = parse_review_page(page).cards[0]
    assert card_part(card, "img") is None
    assert "No photo" in card_part(card, "p.no-photo")["text"]
    assert "No photo" in page


def test_rc24b_c43_uppercase_https_scheme_is_accepted(tmp_path):
    url = "HTTPS://img.example.test/a.jpg"
    card = parse_review_page(render(removed_and_kept(tmp_path, imageUrl=url))).cards[0]
    assert card_part(card, "img")["attrs"]["src"] == url


@pytest.mark.parametrize("url", ["javascript:alert(1)", "data:text/html,x", "//auctions.example.test/a1", "jp/auction/a1"])
def test_rc24b_c43_unusable_listing_urls_give_no_anchor_and_say_no_valid_link(tmp_path, url):
    listing = make_listing(auctionId="a1", title=KEYWORD_TITLE, bidCount=3).model_copy(update={"url": url})
    page = render(build_stage(tmp_path, [listing]))
    card = parse_review_page(page).cards[0]
    assert card_part(card, "a") is None
    assert "<a " not in page and "<a>" not in page
    assert "No valid link" in card_part(card, "p.no-link")["text"]


def test_rc24b_c44_empty_state_for_the_fixture(tmp_path):
    page = render(build_stage(tmp_path, fixture_listings()))
    assert "<article" not in page
    parsed = parse_review_page(page)
    assert f"{KEYWORD_SECTION} (0)" in parsed.h2 and f"{ERROR_SECTION} (0)" in parsed.h2
    assert EMPTY_SENTENCE in page


def test_rc24b_c44_non_empty_page_does_not_show_the_empty_sentence(tmp_path):
    assert EMPTY_SENTENCE not in render(removed_and_kept(tmp_path))


def test_rc24b_c45_page_frame(tmp_path):
    plus_nine = timezone(timedelta(hours=9))
    page = render(build_stage(tmp_path, fixture_listings()), started_at=datetime(2026, 11, 28, 22, 0, 0, tzinfo=plus_nine))
    parsed = parse_review_page(page)
    assert page.startswith("<!DOCTYPE html>")
    assert '<html lang="ja">' in page
    assert '<meta charset="utf-8">' in page
    csp = [m for m in parsed.metas if (m.get("http-equiv") or "").lower() == "content-security-policy"]
    assert len(csp) == 1
    assert csp[0]["content"] == "default-src 'none'; img-src http: https:; style-src 'unsafe-inline'"
    assert parsed.h1 == ["RainCheck review: brand 103538"]
    assert parsed.title == ["RainCheck review: brand 103538"]
    assert "2026-11-28T13:00:00+00:00" in page


def test_rc24b_c46_write_creates_the_folder_and_the_named_file(tmp_path, monkeypatch):
    from watch import review_page

    folder = tmp_path / "fresh" / "watch_review"
    monkeypatch.setattr(review_page, "REVIEW_DIR", folder)
    started = datetime(2026, 11, 28, 22, 0, 0, tzinfo=timezone(timedelta(hours=9)))
    path = review_page.write_review_page("<p>héllo 風</p>", yahoo_brand_id="103538", started_at=started)
    assert path == folder / "20261128T130000000000Z-103538.html"
    assert path.read_bytes() == "<p>héllo 風</p>".encode("utf-8")


def test_rc24b_c46_file_name_carries_microseconds(tmp_path, monkeypatch):
    from watch import review_page

    monkeypatch.setattr(review_page, "REVIEW_DIR", tmp_path / "d")
    started = datetime(2026, 11, 28, 13, 0, 0, 123456, tzinfo=timezone.utc)
    path = review_page.write_review_page("x", yahoo_brand_id="103538", started_at=started)
    assert path.name == "20261128T130000123456Z-103538.html"


def test_rc24b_c46_second_write_never_overwrites(tmp_path, monkeypatch):
    from watch import review_page

    monkeypatch.setattr(review_page, "REVIEW_DIR", tmp_path / "d")
    path = review_page.write_review_page("first", yahoo_brand_id="103538", started_at=STARTED)
    with pytest.raises(FileExistsError):
        review_page.write_review_page("second", yahoo_brand_id="103538", started_at=STARTED)
    assert path.read_text(encoding="utf-8") == "first"


def _fresh_copy(module_file, name):
    """Execute a module file again under another name, so its default path constants are visible."""
    spec = importlib.util.spec_from_file_location(name, ROOT / "src" / "watch" / module_file)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(name, None)
    return module


def _git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=10)


def _need_git():
    if shutil.which("git") is None or _git("rev-parse", "--is-inside-work-tree").stdout.strip() != "true":
        pytest.skip("git is not available")


def test_rc24b_c47_default_review_dir_is_the_repository_watch_review_folder():
    assert _fresh_copy("review_page.py", "rc24b_fresh_review_page").REVIEW_DIR == ROOT / "watch_review"


def test_rc24b_c47_review_folder_is_git_ignored():
    _need_git()
    result = _git("check-ignore", "--no-index", "-q", "watch_review/20261128T130000000000Z-103538.html")
    assert result.returncode == 0


def test_rc24b_c47_conftest_redirects_review_dir_into_tmp_path(tmp_path):
    from watch import review_page

    assert Path(review_page.REVIEW_DIR).resolve().is_relative_to(tmp_path.resolve())
    assert Path(review_page.REVIEW_DIR) != ROOT / "watch_review"
