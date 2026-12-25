"""RC-34e1 criteria 11 and 15 to 23: the two lines on the website.

Criteria 18 and 19 need a real browser and are checked in the trial; here only the style and structure.
The page's script runs in Node (tests/rc34b_dom.js); the server listens on a free port, never 8734.
"""
from datetime import timedelta

import pytest

from rc34_helpers import DAY1, item, page_of, site  # noqa: F401
from rc34b_helpers import (
    controls, logout_forms,
    NOW, PHOTO, Clock, ask, css_rules, listings, price_of, run_script, serving, style_of,
)
from rc34c_helpers import *  # noqa: F401,F403
from rc34d_helpers import CHOICES, choose, moments
from rc34e_helpers import *  # noqa: F401,F403

HOUR = timedelta(hours=1)

JACKET = "VISVIM PURSER DECK ジャケット　サイズ5 ダメージ加工　チャコールグレー"
JACKET_LINES = ["Visvim Purser Deck Jacket", "Size 5"]


def stored(shop, *titles, brand=VISVIM):
    """Listings a, b, c ... in this order of ending."""
    shop.store(*(listing(name, brand, title, end=(n + 1) * HOUR) for n, (name, title) in enumerate(zip("abcdefgh", titles))))


def both_answers(shop):
    return [shop.page().document, shop.get("/listings").document]


def title_line(entry):
    return entry.all("p")[0]


# ---------------------------------------------------------------- criterion 11


@pytest.mark.parametrize(
    "supreme, number_nine, expected",
    [
        ({"read_at": NOW - 5 * HOUR}, {"read_at": NOW - HOUR}, "Number Nine x Supreme Jacket"),
        ({"read_at": NOW - HOUR}, {"read_at": NOW - 5 * HOUR}, "Supreme x Number Nine Jacket"),
        ({"read_at": NOW - 5 * HOUR}, {"read_at": NOW - HOUR, "missing": 1}, "Supreme x Number Nine Jacket"),
    ],
)
def test_rc34e_c11_a_title_found_by_two_brands_uses_the_brand_of_the_shown_row(shop, supreme, number_nine, expected):
    title = "SUPREME シュプリーム NUMBER (N)INE ナンバーナイン ジャケット"
    shop.store(listing("a", SUPREME, title, **supreme), listing("a", NUMBER_NINE, title, **number_nine))
    for document in both_answers(shop):
        assert head_of(document, "a")[0] == expected


def test_rc34e_c11_the_database_gives_each_rows_brand(shop):
    import db

    stored(shop, JACKET)
    assert [row["yahoo_brand_id"] for row in db.get_website_rows()] == [VISVIM]


def test_rc34e_c11_the_page_takes_the_configured_brands(shop):
    import db
    import listing_images
    from watch import website

    stored(shop, JACKET)
    html = website.listings_html(
        db.get_website_rows(), now=NOW, brands=configured(),
        safe_listing_url=listing_images.safe_listing_url, safe_image_url=listing_images.safe_image_url,
    )
    assert head_of(parse(html), "a") == JACKET_LINES


# ---------------------------------------------------------------- criterion 15


def test_rc34e_c15_the_title_and_then_the_size_stand_between_the_photo_and_the_price(shop):
    stored(shop, JACKET)
    for document in both_answers(shop) + [run_script(shop.page().text)[0][0]]:
        (entry,) = listings(document)
        assert head(entry) == JACKET_LINES
        walked = list(entry.walk())
        photo, title, size_line = entry.one("a", "photo"), *entry.all("p")[:2]
        price = entry.one("p", "price")
        assert walked.index(photo) < walked.index(title) < walked.index(size_line) < walked.index(price)
        assert price_of(entry) == "¥9,000"


def test_rc34e_c15_the_two_lines_bring_no_control_button_link_or_div(shop):
    stored(shop, JACKET, "VISVIM バッグ")
    document = shop.page().document
    assert len(document.all("select")) == 1
    for tag in ("input", "button", "form", "textarea"):
        assert controls(document, tag) == [], tag
    assert len(logout_forms(document)) == 1  # RC-37a: and `log out`
    for entry in listings(document):
        assert [("photo" in link.classes) for link in entry.all("a")] == [True, False]  # the photo and the seller
        assert entry.all("div") in ([], [entry]), "the script takes every div for a listing"
        assert head(entry) in (JACKET_LINES, ["Visvim Bag"])
        for line in entry.all("p")[: len(head(entry))]:
            assert line.all("a") == []


# ---------------------------------------------------------------- criterion 16


def test_rc34e_c16_the_sellers_full_title_is_the_title_lines_title_attribute(shop):
    stored(shop, JACKET)
    for document in both_answers(shop):
        (entry,) = listings(document)
        assert title_line(entry).attrs.get("title") == JACKET


@pytest.mark.parametrize("title", ['"><script>alert(1)</script>', "'><script>alert(1)</script> ジャケット & <b>"])
def test_rc34e_c16_a_hostile_title_appears_only_escaped_in_both_places(shop, title):
    stored(shop, title)
    for path in ("/", "/listings"):
        answer = shop.get(path)
        assert "<script>alert" not in answer.text and "<b>" not in answer.text
        assert len(answer.document.all("script")) == (2 if path == "/" else 0)  # RC-37b added one in the head
        (entry,) = listings(answer.document)
        assert title_line(entry).attrs.get("title") == title
        assert head(entry)[0].startswith("Visvim")


def test_rc34e_c16_the_short_title_is_escaped_too(shop, monkeypatch):
    from watch import short_title

    hostile = '"><script>alert(2)</script>'
    monkeypatch.setattr(short_title, "short_title", lambda title, brand, partners: hostile)
    stored(shop, JACKET)
    for path in ("/", "/listings"):
        answer = shop.get(path)
        assert "<script>alert" not in answer.text
        (entry,) = listings(answer.document)
        assert head(entry)[0] == hostile


# ---------------------------------------------------------------- criterion 17


@pytest.mark.parametrize(
    "brand_id, title, size_lines",
    [
        (VISVIM, "VISVIM ジャケット サイズM", ["Size M"]),
        (SUPREME, "SUPREME スニーカー US9.5", ["Size US 9.5"]),
        (SUPREME, "SUPREME スニーカー 27.5cm", ["Size 27.5 cm"]),
        (SUPREME, "SUPREME バッグ サイズM", ["Size M"]),
        (SUPREME, "SUPREME ネックレス 21号", ["Size 21"]),
        (VISVIM, "VISVIM ジャケット", ["Size unknown"]),
        (VISVIM, "VISVIM パンツ", ["Size unknown"]),
        (VISVIM, "VISVIM スニーカー", ["Size unknown"]),
        (RICK, "Rick Owens ramones", ["Size unknown"]),  # the brand's own type word
        (SUPREME, "SUPREME ジャケット スニーカー", ["Size unknown"]),  # unclear
        (SUPREME, "SUPREME", ["Size unknown"]),  # unclear
        (SUPREME, "SUPREME バッグ", []),
        (SUPREME, "SUPREME ネックレス", []),
        (SUPREME, "SUPREME スケートボードデッキ", []),
        (SUPREME, "SUPREME チャッキードール ぬいぐるみ", []),
    ],
)
def test_rc34e_c17_the_size_line(shop, brand_id, title, size_lines):
    stored(shop, title, brand=brand_id)
    (entry,) = listings(shop.page().document)
    assert head(entry), "the title line is there"
    assert head(entry)[0].startswith(brand_of(brand_id).name)
    assert head(entry)[1:] == size_lines


# ---------------------------------------------------------------- criteria 18 and 19: style and structure only


def title_style(shop):
    """Every declaration of the style that reaches the title line."""
    stored(shop, JACKET)
    document = shop.page().document
    (entry,) = listings(document)
    assert head(entry) == JACKET_LINES
    line = title_line(entry)
    names = {"p", *(f".{name}" for name in line.classes), *(f"p.{name}" for name in line.classes)}
    found = set()
    for selector, declarations in css_rules(style_of(document)).items():
        if selector.split()[-1].split(">")[-1] in names:
            found |= {declaration.replace(" ", "") for declaration in declarations}
    return found


def test_rc34e_c18_the_title_takes_at_most_4_lines_and_a_long_word_breaks(shop):
    style = title_style(shop)
    assert {"display:-webkit-box", "-webkit-box-orient:vertical", "-webkit-line-clamp:4", "overflow:hidden"} <= style
    assert style & {"overflow-wrap:anywhere", "overflow-wrap:break-word", "word-break:break-word"}
    assert "line-height:1.35" in style or any(d.startswith("font:") and "/1.35" in d for d in style)
    assert not [d for d in style if d.startswith(("height:", "min-height:", "white-space:nowrap", "font-size:"))]


def test_rc34e_c19_the_columns_stay_seven_of_122_pixels(shop):
    stored(shop, JACKET)
    document = shop.page().document
    assert head_of(document, "a") == JACKET_LINES
    body = {d.replace(" ", "") for d in css_rules(style_of(document))["body"]}
    assert {"grid-template-columns:repeat(auto-fill,122px)", "max-width:920px", "gap:24px11px"} <= body


# ---------------------------------------------------------------- criterion 20


def pairs(document):
    return {entry.one("a", "photo").attrs["href"].rsplit("/", 1)[-1]: head(entry) for entry in listings(document)}


def test_rc34e_c20_every_order_keeps_each_listings_lines(shop):
    stored(shop, JACKET, "VISVIM バッグ", "VISVIM レザー ジャケット サイズ2")
    wanted = {"a": JACKET_LINES, "b": ["Visvim Bag"], "c": ["Visvim Leather Jacket", "Size 2"]}
    for moment in moments(shop.page().text, *map(choose, CHOICES)):
        assert pairs(moment.document) == wanted
        assert moment.errors == []


def test_rc34e_c20_countdowns_and_removal_work_with_the_lines(shop):
    shop.store(listing("a", VISVIM, JACKET, end=timedelta(seconds=1)), listing("b", VISVIM, "VISVIM バッグ"))
    first, last = moments(shop.page().text, {"advance": 16 * 60_000})
    assert set(pairs(first.document)) == {"a", "b"}
    assert pairs(last.document) == {"b": ["Visvim Bag"]}
    assert last.errors == []


def test_rc34e_c20_new_listings_of_an_update_get_both_lines(web, tabs):
    web.env.yahoo.pages[RICK] = page_of(item("r1", title="Rick Owens UMBO ジャケット サイズ48"))
    assert web.env.check(DAY1) == 0
    web.env.clock.forward(hours=1)
    pages = pages_of_four()
    pages[RICK] = page_of(
        item("r1", title="Rick Owens UMBO ジャケット サイズ48"), item("n1", title="Rick Owens パンツ サイズ2")
    )
    child = web.child(pages, gated=True)
    tab = tabs()
    child.wait_at(1)
    child.release()
    tab.until(lambda t: "n1" in pairs(t.document) and t.bar is None, "the update is shown")
    assert pairs(tab.document)["r1"] == ["Rick Owens Umbo Jacket", "Size 48"]
    assert pairs(tab.document)["n1"] == ["Rick Owens Pants", "Size 2"]
    assert tab.errors == []


# ---------------------------------------------------------------- criterion 21


@pytest.mark.parametrize("rule", ["short_title", "title_size"])
def test_rc34e_c21_a_rule_that_raises_for_one_title_leaves_the_others_normal(shop, monkeypatch, rule):
    from watch import short_title

    real = getattr(short_title, rule)

    def broken(title, *arguments):
        if "BROKEN" in title:
            raise KeyError("secret detail")
        return real(title, *arguments)

    monkeypatch.setattr(short_title, rule, broken)
    stored(shop, JACKET, "VISVIM BROKEN ジャケット サイズM", "VISVIM バッグ")
    for path in ("/", "/listings"):
        answer = shop.get(path)
        assert answer.status == 200
        assert pairs(answer.document) == {"a": JACKET_LINES, "b": ["Visvim"], "c": ["Visvim Bag"]}
    logged = " ".join(shop.logged)
    for private in ("BROKEN", "secret detail", "ジャケット"):
        assert private not in logged


# ---------------------------------------------------------------- criterion 22


def lineless(shop):
    """The listings are all there, each with the price as its first line."""
    for path in ("/", "/listings"):
        answer = shop.get(path)
        assert answer.status == 200
        assert pairs(answer.document) == {"a": [], "b": []}
        assert [price_of(entry) for entry in listings(answer.document)] == ["¥9,000", "¥9,000"]
    for private in ("PURSER", "Visvim", "ジャケット"):
        assert private not in " ".join(shop.logged)


@pytest.mark.parametrize("damage", ["gone", "not TOML", "invalid", "not text"])
def test_rc34e_c22_without_a_readable_config_the_listings_show_without_the_lines(shop, damage):
    stored(shop, JACKET, "VISVIM バッグ")
    assert pairs(shop.page().document)["a"] == JACKET_LINES  # read for every request, so the damage is seen
    if damage == "gone":
        shop.config.unlink()
    else:
        shop.config.write_bytes({"not TOML": b"[[[", "invalid": b"[brands.x]\nname = 1\n", "not text": b"\xff\xfe"}[damage])
    lineless(shop)


def test_rc34e_c22_a_listing_of_a_brand_no_longer_in_the_config_shows_without_the_lines(shop):
    shop.store(listing("a", "999999", JACKET, end=HOUR), listing("b", VISVIM, JACKET, end=2 * HOUR))
    for path in ("/", "/listings"):
        assert pairs(shop.get(path).document) == {"a": [], "b": JACKET_LINES}


# ---------------------------------------------------------------- criterion 23


def test_rc34e_c23_the_same_listings_pass_and_are_emailed_with_their_full_titles(site):
    titles = {
        "r1": "新品 Rick Owens UMBO ジャケット サイズ48",
        "r2": "helmut lang rick owens raf simons archive ジャケット",  # a fallback title is not a reason to drop
        "r3": "Rick Owens ジャケット 風",  # dropped by the brand's skip word, as before
    }
    site.config((RICK,))
    site.yahoo.pages[RICK] = page_of(*(item(name, title=title) for name, title in titles.items()))
    assert site.check(DAY1) == 0
    (email,) = site.sender.calls
    assert titles["r1"] in email.text and titles["r2"] in email.text
    assert titles["r3"] not in email.text
    assert "Size 48" not in email.text
    with serving(site.monkeypatch, site.db, Clock()) as server:
        document = server.page().document
    assert pairs(document) == {"r1": ["Rick Owens Umbo Jacket", "Size 48"], "r2": ["Rick Owens Jacket", "Size unknown"]}
