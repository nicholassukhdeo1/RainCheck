"""RC-35b criteria 29 to 41, and 42 for the page (docs/specs/RC-35-sold-listings.md): the page of sold listings.

The server is real and listens on a free port, never 8734; the database is temporary and every sale is made up.
Scripts run in Node (tests/rc34b_dom.js). Criterion 41 needs a real browser, so only the style and structure
that it depends on are checked here.

Shapes the spec leaves open, fixed here:

- A listing is a `div` directly in `body`, holding `a.photo > span.frame > (img or span.none) + span.new.sold`,
  then `p.title`, the size `p`, `p.price`, the bids `p`, and the date `p`.
- The box has the classes `new sold`, as `uncertain` has `new uncertain`.
- The chosen brand of the filter is a `<b>` or `<strong>`.
- The words that only the sold page shows (the links, the date, the filter's `all`, the message) may be written
  in any case in the page, because the style shows them in lowercase (D124). The menu's words may not.
- The sold page has two `<script>` elements: the one for failed photos and the menu's own.
- The brands of the filter are in the order of their names, after `All`.
- The line `1-3 of 3` also shows when there is only one page.
- The menu's `<select>` has `autocomplete="off"`, so that a browser going back does not restore another choice.
- The arguments of `db.get_sold_page` are not fixed, so it is only tested through the server.
"""
import base64
import hashlib
import logging
import random
import re
import sqlite3
import subprocess
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import pytest
import requests

from rc34_helpers import DAY1, RICK, UNDERCOVER, item, page_of, query, site  # noqa: F401
from rc34b_helpers import (
    controls, logout_forms,
    AUCTION, NOW, PHOTO, Clock, auction_ids, body_of, by_id, css_rules, dump, listings, price_of,
    run_script, serving, spec_block, squeezed, style_of,
)
from rc34c_helpers import *  # noqa: F401,F403
from rc34d_helpers import CHOICES, KEY, choose, moments  # CHOICES: the normal page's
from rc34e_helpers import *  # noqa: F401,F403
from rc35a_helpers import BUYER, NAME, add_sold, closed, ending, execute, seller_id, sold, sold_page
from rc25_helpers import lr, settings  # noqa: F401
from rc34d2_helpers import Response, lookup  # noqa: F401
from rc34e2_helpers import nightly, page  # noqa: F401
from test_rc26_one_email import KAPITAL as KAPITAL_JOB
from test_rc31_runner import cfg, dec22, world  # noqa: F401  (cfg and world are fixtures)
from test_rc34b_server import broken_file, directives, locked_database, missing_database, older_version
from test_rc34d2_runner import Days, SELLERS, real_run  # noqa: F401  (real_run is a fixture)

JACKET = "VISVIM PURSER DECK ジャケット　サイズ5 ダメージ加工　チャコールグレー"
HOSTILE = '"><script>alert(35)</script>'
BASE = datetime(2026, 12, 24, 15, 0, tzinfo=timezone.utc)
GONE = "999999"
MINUTE = 60_000
SITE = "http://127.0.0.1:8734"
# the sold page's menu (D124): the word of `order` in the address -> the words of the choice, as the menu lists them
SOLD_MENU = {
    "wanted": "most wanted", "recent": "recently sold", "highest": "highest price", "lowest": "lowest price",
    "most": "most bids", "fewest": "fewest bids",
}
SOLD_CHOICES = list(SOLD_MENU.values())


@pytest.fixture
def zone():
    """Sets this Mac's time zone, which the server, in this process, reads."""
    with pytest.MonkeyPatch.context() as patch:
        def set_zone(name):
            patch.setenv("TZ", name)
            time.tzset()

        set_zone("America/New_York")
        yield set_zone
    time.tzset()


def stamp(moment):
    return moment.isoformat(timespec="seconds")


def sell(shop, auction_id="madeUpSold1", **changes):
    values = {"sold_at": "2026-12-24T19:07:28+00:00", "title": JACKET, "image_url": PHOTO, "price_yen": 100650,
              "bid_count": 2}
    values.update(changes)
    add_sold(shop.db, auction_id, **values)


def number(n):
    return f"madeUp{n:05d}"


def sell_rows(database, rows):
    """Sales as (auction ID, brand ID, brand name, price, bids, time sold)."""
    conn = sqlite3.connect(database)
    try:
        with conn:
            conn.executemany(
                "INSERT INTO website_sold (auction_id, yahoo_brand_id, brand_name, title, image_url, price_yen, "
                "bid_count, sold_at, planned_end_at, page_size, read_at) VALUES (?,?,?,?,?,?,?,?,NULL,NULL,?)",
                [(auction_id, brand, name, JACKET, PHOTO, price, bids, stamp(sold_at), stamp(BASE))
                 for auction_id, brand, name, price, bids, sold_at in rows],
            )
    finally:
        conn.close()


def sell_many(database, count, *, brand=VISVIM, name="Visvim", first=0):
    """`count` sales; the lower the number, the later it sold."""
    sell_rows(database, [
        (number(n), brand, name, 5000, 1, BASE - timedelta(minutes=n)) for n in range(first, first + count)
    ])


def mixed_sales(count, *, brand=VISVIM, name="Visvim", first=0, seed=35):
    """Sales with few prices, bid counts, and times, so that there are many ties; in a mixed order."""
    mix = random.Random(seed)
    rows = [
        (number(n), brand, name, 1000 * mix.randint(1, 12), mix.randint(1, 9), BASE - timedelta(hours=mix.randint(0, 30)))
        for n in range(first, first + count)
    ]
    mix.shuffle(rows)
    return rows


def in_order(rows, order):
    """The auction IDs as the sold page must show them: equal listings by the latest sale, then by auction ID."""
    from watch import website

    sales = [dict(auction_id=r[0], price_yen=r[3], bid_count=r[4], sold_at=r[5]) for r in rows]
    latest = sorted(sorted(sales, key=lambda sale: sale["auction_id"]), key=lambda sale: sale["sold_at"], reverse=True)
    if order == "wanted":
        ordered = website.most_wanted(latest)
    elif order == "recent":
        ordered = latest
    else:
        column = "price_yen" if order in ("highest", "lowest") else "bid_count"
        ordered = sorted(latest, key=lambda sale: sale[column], reverse=order in ("highest", "most"))
    return [sale["auction_id"] for sale in ordered]


def address(order="recent", brand=None, page=1):
    parts = [f"brand={brand}"] if brand else []
    parts += [] if order == "recent" else [f"order={order}"]
    parts += [f"page={page}"] if page > 1 else []
    return "/sold" + ("?" + "&".join(parts) if parts else "")


def walk_older(shop, path):
    """Every auction ID from this page on, following `older`."""
    seen = []
    for _ in range(100):
        document = view(shop, path)
        shown = auction_ids(document)
        assert len(shown) <= 100
        seen += shown
        path = link(document, "older")
        if path is None:
            return seen
    raise AssertionError("older never ends")


def sold_answer(shop, path="/sold"):
    answer = shop.get(path)
    assert answer.status == 200, f"{path}: {answer.status}"
    return answer


def view(shop, path="/sold"):
    return sold_answer(shop, path).document


def link(document, words):
    """The address of the link with these words, in any case, or None."""
    found = {node.attrs.get("href") for node in document.all("a") if node.text.casefold() == words.casefold()}
    assert len(found) <= 1, f"{words}: {found}"
    return found.pop() if found else None


def target(address):
    """(path, brand, page, order) of a link to the sold page."""
    parts = urlsplit(address)
    values = parse_qs(parts.query, strict_parsing=bool(parts.query))
    assert set(values) <= {"brand", "page", "order"} and all(len(found) == 1 for found in values.values()), address
    assert values.get("order") != ["recent"], f"the default is left out of the address: {address}"
    return (
        parts.path, values.get("brand", [None])[0], int(values.get("page", ["1"])[0]),
        values.get("order", ["recent"])[0],
    )


def range_line(document):
    """The words of the line "1-100 of 1,204", with its links, or None."""
    found = [node.text for node in document.all("p") if re.match(r"[\d,]+-[\d,]+ of [\d,]+", node.text)]
    assert len(found) <= 1, found
    return found[0] if found else None


def filter_entries(document):
    """The brand filter as (words, address or None for the chosen one), in page order."""
    found = []
    for node in document.walk():
        if node.tag in ("a", "b", "strong") and re.fullmatch(r".+ \([\d,]+\)", node.text):
            inner = node.all("a")
            if node.tag != "a" and inner:
                continue  # a bold link is listed as the link it is, and so is never the chosen one
            found.append((node.text.casefold(), node.attrs.get("href") if node.tag == "a" else None))
    return found


def says_no_sales(document):
    return any(node.text.casefold() == "no sold listings." for node in document.all("p"))


def classes_box(entry):
    return [node for node in entry.one("a", "photo").all("span") if "sold" in node.classes]


def lines(entry):
    # the date's first word may be written either way; the style shows it in lowercase
    return [re.sub(r"(?i)^sold (?=\d)", "Sold ", node.text) for node in entry.all("p")]


def scripts_of(document):
    return ["".join(child for child in script.children if isinstance(child, str)) for script in document.all("script")]


def sold_scripts(document):
    """(the script for failed photos, the menu's own script) of the sold page."""
    scripts = scripts_of(document)
    assert len(scripts) == 2, f"{len(scripts)} scripts"
    photo = [script for script in scripts if "Photo unavailable" in script]
    assert len(photo) == 1
    return photo[0], next(script for script in scripts if script != photo[0])


def matches(node, compound):
    for inner in re.findall(r":not\(([^)]*)\)", compound):
        if matches(node, inner):
            return False
    rest = re.sub(r":not\([^)]*\)", "", compound)
    for part in re.findall(r"\*|^[\w-]+|#[\w-]+|\.[\w-]+|\[[^\]]*\]|::?[\w-]+", rest):
        if part.startswith(":"):
            return False  # :hover and the like do not apply
        if part.startswith("#"):
            if node.attrs.get("id") != part[1:]:
                return False
        elif part.startswith("."):
            if part[1:] not in node.classes:
                return False
        elif part.startswith("["):
            if part[1:-1].split("=")[0] not in node.attrs:
                return False
        elif part != "*" and node.tag != part:
            return False
    return True


def selects(node, selector):
    tokens = re.sub(r"\s*>\s*", " > ", selector.strip()).split()

    def match(node, i):
        if node is None or not matches(node, tokens[i]):
            return False
        if i == 0:
            return True
        if tokens[i - 1] == ">":
            return match(node.parent, i - 2)
        up = node.parent
        while up is not None:
            if match(up, i - 1):
                return True
            up = up.parent
        return False

    return match(node, len(tokens) - 1)


def style_reaching(document, element):
    """property -> value of every rule of the page's style that selects the element, the stronger one winning."""
    css = re.sub(r"/\*.*?\*/", "", style_of(document), flags=re.S)
    found = []
    for place, (selectors, body) in enumerate(re.findall(r"([^{}]+)\{([^{}]*)\}", css)):
        for selector in selectors.split(","):
            if selects(element, selector):
                weight = (
                    selector.count("#"), len(re.findall(r"\.[\w-]+|\[", selector)),
                    len(re.findall(r"(?:^|[\s>])[a-z]", selector)),
                )
                found.append((weight, place, body))
    reached = {}
    for _, _, body in sorted(found, key=lambda entry: entry[:2]):
        for part in body.split(";"):
            if ":" in part:
                key, value = part.split(":", 1)
                reached[key.strip()] = value.strip()
    return reached


def hashed(text):
    return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode("ascii") + "'"


def declarations(document, element):
    """Every declaration of the page's style that reaches the element through its classes, later ones last."""
    css = re.sub(r"/\*.*?\*/", "", style_of(document), flags=re.S)
    names = {f".{name}" for name in element.classes}
    found = {}
    for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        if any(selector.strip() in names for selector in selectors.split(",")):
            for part in body.split(";"):
                if ":" in part:
                    key, value = part.split(":", 1)
                    found[key.strip()] = value.strip()
    return found


# ---------------------------------------------------------------- criterion 29: the normal page


def assert_link_at_the_right_end_of_the_menu_line(document, words, href):
    found = [node for node in document.all("a") if node.text.casefold() == words]
    assert len(found) == 1, f"{words}: {len(found)} links"
    (found,) = found
    assert found.attrs.get("href") == href
    assert "target" not in found.attrs, "it is a page of this website, so it opens in the same tab"
    line = found.parent
    while line.tag not in ("p", "body"):
        line = line.parent
    assert line.tag == "p" and line.parent.tag == "body" and line.all("select"), "not in the line of the order menu"
    walked = list(line.walk())
    assert walked.index(line.one("select")) < walked.index(found), "the menu stays at the left end"
    assert [node.text for node in document.all("a") if "listings" in node.text.casefold()] == [], "the old words"

    own, around = style_reaching(document, found), style_reaching(document, line)
    flex = around.get("display") in ("flex", "grid") and found.parent is line
    assert (
        own.get("float") == "right"
        or (own.get("position") == "absolute" and own.get("right") == "0")
        or (flex and (around.get("justify-content") == "space-between" or own.get("margin-left") == "auto"))
    ), f"nothing puts the link at the right end: link {own}, line {around}"
    assert around.get("text-align", "left") == "left"
    # the last column ends where the line ends, at every width
    assert around.get("grid-column") == "1/-1" and not {"width", "max-width", "margin-right"} & set(around)
    assert own.get("color") == "#0f55e8" and not {"background", "background-color"} & set(own), own


def assert_one_sold_link_in_the_menu_line(document):
    assert_link_at_the_right_end_of_the_menu_line(document, "sold", "/sold")


def test_rc35b_c29_the_normal_page_has_one_link_beside_the_menu_and_shows_no_sold_listing(shop):
    shop.store(listing("open1", VISVIM, JACKET, end=timedelta(days=1)))
    sell(shop, "madeUpSold1", price_yen=777_777)
    for answer in (shop.page(), shop.get("/listings")):
        assert auction_ids(answer.document) == ["open1"]
        for private in ("madeUpSold1", "777,777"):
            assert private not in answer.text
    assert_one_sold_link_in_the_menu_line(shop.page().document)
    # the answer of an update holds only the listings, or the link would be there twice
    assert link(shop.get("/listings").document, "sold") is None


def test_rc35b_c29_the_link_is_there_without_any_open_listing(shop):
    sell(shop)
    shop.store()
    document = shop.page().document
    assert listings(document) == []
    assert_one_sold_link_in_the_menu_line(document)


def test_rc35b_c29_the_link_works_in_every_order_and_after_the_last_listing_goes(shop):
    shop.store(
        listing("a", VISVIM, JACKET, end=timedelta(seconds=1)), listing("b", VISVIM, JACKET, end=timedelta(hours=1))
    )
    seen = moments(shop.page().text, *map(choose, CHOICES), {"advance": 80 * MINUTE})
    assert listings(seen[-1].document) == []
    for moment in seen:
        assert_one_sold_link_in_the_menu_line(moment.document)
        assert moment.errors == []


def test_rc35b_c29_the_link_stays_after_a_price_update(web, tabs):
    web.env.yahoo.pages[RICK] = page_of(item("r1"))
    assert web.env.check(DAY1) == 0
    add_sold(web.env.db)
    web.env.clock.forward(hours=1)
    pages = pages_of_four()
    pages[RICK] = page_of(item("r1"), item("n1"))
    child = web.child(pages, gated=True)
    tab = tabs()
    child.wait_at(1)
    assert_one_sold_link_in_the_menu_line(tab.document)
    child.release()
    tab.until(lambda t: "n1" in auction_ids(t.document) and t.bar is None, "the update is shown")
    assert "madeUpSold1" not in auction_ids(tab.document)
    assert_one_sold_link_in_the_menu_line(tab.document)
    assert tab.errors == []


# ---------------------------------------------------------------- criterion 30: one sold listing


def test_rc35b_c30_a_sold_listing_shows_box_title_size_price_bids_and_date_in_this_order(shop, zone):
    sell(shop)
    document = view(shop)
    (entry,) = listings(document)
    assert lines(entry) == ["Visvim Purser Deck Jacket", "Size 5", "¥100,650", "2 bids", "Sold 2026-12-24"]
    assert squeezed(entry).casefold() == "soldVisvimPurserDeckJacketSize5¥100,6502bidsSold2026-12-24".casefold()
    title, price = entry.all("p")[0], entry.one("p", "price")
    assert "title" in title.classes and title.attrs.get("title") == JACKET
    assert price.text == "¥100,650"
    walked = list(entry.walk())
    assert walked.index(entry.one("a", "photo")) < walked.index(title) < walked.index(price)
    photo = entry.one("a", "photo")
    assert photo.attrs["href"] == AUCTION + "madeUpSold1"
    assert photo.attrs["target"] == "_blank" and "noopener" in photo.attrs.get("rel", "")
    assert photo.one("span", "frame").one("img").attrs["src"] == PHOTO
    (box,) = classes_box(entry)
    assert box.text == "sold"


def test_rc35b_c30_there_is_no_countdown_clock_seller_menu_or_update_line(shop, zone):
    # an open listing with a seller is stored, and nothing of it may reach the sold page
    shop.store(listing("open1", VISVIM, JACKET, end=timedelta(days=1)))
    sell(shop)
    document = view(shop)
    (entry,) = listings(document)
    assert len(document.all("select")) == 1, "the order menu, and no other control"
    for tag in ("svg", "progress", "section", "input", "button", "form"):
        assert controls(document, tag) == [], tag
    assert len(logout_forms(document)) == 1  # RC-37a: and `log out`
    assert [node for node in document.walk() if "data-end" in node.attrs or "data-start" in node.attrs] == []
    assert document.all(cls="left") == [] and document.all(cls="seller") == [] and document.all(cls="time") == []
    assert len(entry.all("a")) == 1, "the photo is the only link of a listing"
    text = body_of(document).text
    for words in ("Seller", "ending soonest", "May have ended", "updating", "99.8%", "open1"):
        assert words not in text, words


@pytest.mark.parametrize("count, words", [(1, "1 bid"), (37, "37 bids"), (1204, "1,204 bids")])
def test_rc35b_c30_bids_and_prices_are_written_as_on_the_normal_page(shop, zone, count, words):
    sell(shop, bid_count=count, price_yen=1)
    (entry,) = listings(view(shop))
    assert lines(entry)[-3:] == ["¥1", words, "Sold 2026-12-24"]


def test_rc35b_c30_the_box_has_the_shape_of_the_other_boxes_in_white_on_dark_gray(shop, zone):
    sell(shop)
    document = view(shop)
    (entry,) = listings(document)
    (box,) = classes_box(entry)
    assert {"new", "sold"} <= set(box.classes)
    rules = css_rules(style_of(document))
    assert rules.get(".sold") == {"background:#2f2c2b", "color:#fff", "border:0"}
    reached = declarations(document, box)
    assert (reached["background"], reached["color"], reached["border"]) == ("#2f2c2b", "#fff", "0")
    for key, value in (("position", "absolute"), ("top", "0"), ("right", "0"), ("padding", "2.5px 4px")):
        assert reached.get(key) == value, key
    assert reached["font"].startswith('13px/1.2 "Courier New",')


def test_rc35b_c30_the_page_has_the_normal_pages_font(shop, zone):
    sell(shop)
    document = view(shop)
    normal = shop.page().document
    for selector in ("body", ".title", ".price"):
        assert css_rules(style_of(document))[selector] == css_rules(style_of(normal))[selector], selector
    assert any(rule.startswith('font:12px/1.5 "Courier New",') for rule in css_rules(style_of(document))["body"])


SIZE_CASES = {
    "from the title": (VISVIM, JACKET, None),
    "unknown": (VISVIM, "VISVIM ジャケット", None),
    "from the auction page": (VISVIM, "VISVIM ジャケット", "L"),
    "the title's size first": (VISVIM, "VISVIM ジャケット サイズ2", "L"),
    "a bag has none": (SUPREME, "SUPREME バッグ", None),
    "an accessory has none": (SUPREME, "SUPREME ネックレス", None),
    "shoes in centimeters": (SUPREME, "SUPREME スニーカー 27.5cm", None),
    "an unclear type": (SUPREME, "SUPREME", None),
    "with a partner": (SUPREME, "SUPREME シュプリーム NUMBER (N)INE ナンバーナイン ジャケット", None),
}


@pytest.mark.parametrize("case", SIZE_CASES)
def test_rc35b_c30_the_title_and_size_lines_are_those_of_the_normal_page(shop, zone, case):
    brand, title, page_size = SIZE_CASES[case]
    shop.store(listing("open1", brand, title, end=timedelta(days=1)))
    if page_size:
        execute(shop.db, "INSERT INTO website_sizes VALUES ('open1', ?, '2026-11-28T11:00:00+00:00')", (page_size,))
    sell(shop, yahoo_brand_id=brand, brand_name=brand_of(brand).name, title=title, page_size=page_size)
    (open_entry,) = listings(shop.page().document)
    (entry,) = listings(view(shop))
    assert head(entry) == head(open_entry) != []


def test_rc35b_c44_the_words_on_hover_that_are_ours_are_lowercase(shop, zone):
    shop.store(listing("open1", VISVIM, JACKET, end=timedelta(days=1)))
    price = by_id(shop.get("/").document, "open1").one("p", "price").attrs["title"]
    assert re.fullmatch(r"read \d{4}-\d\d-\d\d \d\d:\d\d", price)


def test_rc35b_c30_a_corrected_word_fixes_old_sales(shop, zone, monkeypatch):
    from watch import short_title

    sell(shop)
    assert head(listings(view(shop))[0])[0] == "Visvim Purser Deck Jacket"
    monkeypatch.setattr(short_title, "short_title", lambda title, brand, partners: "Visvim Corrected")
    (entry,) = listings(view(shop))
    assert head(entry) == ["Visvim Corrected", "Size 5"]


def test_rc35b_c30_a_rule_that_raises_for_one_title_leaves_the_others_normal(shop, zone, monkeypatch):
    from watch import short_title

    real = short_title.short_title

    def broken(title, *arguments):
        if "BROKEN" in title:
            raise KeyError("secret detail")
        return real(title, *arguments)

    monkeypatch.setattr(short_title, "short_title", broken)
    sell(shop, "madeUpSold1")
    sell(shop, "madeUpSold2", title="VISVIM BROKEN ジャケット サイズM")
    document = view(shop)
    assert head(by_id(document, "madeUpSold1")) == ["Visvim Purser Deck Jacket", "Size 5"]
    assert head(by_id(document, "madeUpSold2")) == ["Visvim"]
    logged = " ".join(shop.logged)
    assert "BROKEN" not in logged and "secret detail" not in logged


def test_rc35b_c30_a_sale_that_the_nightly_lookup_stored_shows_on_the_sold_page(nightly, monkeypatch, zone):
    nightly.store(ending("madeUpEnded1", title=JACKET))
    nightly.auctions.script = [sold_page(1)]
    nightly.run()
    assert set(sold(nightly.db)) == {"madeUpEnded1"}
    with serving(monkeypatch, nightly.db, Clock()) as server:
        document = view(server)
        assert listings(server.page().document) == []
    (entry,) = listings(document)
    assert lines(entry) == ["Visvim Purser Deck Jacket", "Size 5", "¥100,650", "2 bids", "Sold 2026-11-28"]
    assert entry.one("a", "photo").attrs["href"] == AUCTION + "madeUpEnded1"


def test_rc35b_c30_two_days_of_the_real_runner_put_each_listing_on_its_page(world, settings, monkeypatch, zone):
    days = Days(world, settings, monkeypatch)
    far, tonight = "2026-12-30T22:00:00+09:00", "2026-12-23T12:00:00+09:00"

    def listed(auction_id, brand, end):
        return item(auction_id, seller=SELLERS[brand], title=f"title {auction_id} サイズ2", end=end)

    world.yahoo.pages = {
        RICK: page_of(listed("early", RICK, far), listed("stays", RICK, far)),
        KAPITAL_JOB: page_of(listed("normal", KAPITAL_JOB, tonight)),
        UNDERCOVER: page_of(listed("nobids", UNDERCOVER, tonight)),
    }
    days.start(22, 19)
    sales = {
        "early": closed(endTime="2026-12-23T09:00:00+09:00"),
        "normal": closed(endTime=tonight, price=20000, taxinPrice=None, bids=9),
        "nobids": closed(endTime=tonight, bids=0, highestBidders={"bidder": []}),
    }

    def yahoo(url, **kwargs):
        auction_id = url.rsplit("/", 1)[-1]
        return Response(200, page(None, auction_id=auction_id, sale=sales[auction_id]))

    monkeypatch.setattr(requests, "get", yahoo)
    world.yahoo.pages = {RICK: page_of(listed("stays", RICK, far)), KAPITAL_JOB: page_of(), UNDERCOVER: page_of()}
    days.start(23, 19)
    assert set(sold(days.db)) == {"early", "normal"}

    clock = Clock(datetime(2026, 12, 24, 1, 0, tzinfo=timezone.utc))
    with serving(monkeypatch, days.db, clock) as server:
        assert auction_ids(server.page().document) == ["stays"]
        document = view(server)
    # "early" sold at 00:00 UTC, before "normal" at 03:00 UTC: the latest sale comes first
    assert auction_ids(document) == ["normal", "early"]
    assert [price_of(entry) for entry in listings(document)] == ["¥20,000", "¥100,650"]


# ---------------------------------------------------------------- criterion 31: the date is the Mac's


@pytest.mark.parametrize(
    "name, sold_at, date, clock_time",
    [
        ("America/New_York", "2026-12-24T03:00:00+00:00", "2026-12-23", "22:00"),
        ("Asia/Tokyo", "2026-12-24T03:00:00+00:00", "2026-12-24", "12:00"),
        ("America/New_York", "2026-12-24T04:59:59+00:00", "2026-12-23", "23:59"),
        ("America/New_York", "2026-12-24T05:00:00+00:00", "2026-12-24", "00:00"),
        ("America/New_York", "2026-07-02T03:59:59+00:00", "2026-07-01", "23:59"),  # summer time
        ("America/New_York", "2026-07-02T04:00:00+00:00", "2026-07-02", "00:00"),
        ("America/New_York", "2027-01-01T02:30:00+00:00", "2026-12-31", "21:30"),
    ],
)
def test_rc35b_c31_the_date_and_the_time_on_hover_are_the_macs(shop, zone, name, sold_at, date, clock_time):
    zone(name)
    sell(shop, sold_at=sold_at)
    (entry,) = listings(view(shop))
    (line,) = [node for node in entry.all("p") if node.text.casefold() == f"sold {date}"]
    hovers = [node.attrs["title"] for node in line.walk() if node.attrs.get("title")]
    assert len(hovers) == 1 and clock_time in hovers[0], hovers


# ---------------------------------------------------------------- criterion 32: the order


def test_rc35b_c32_latest_first_and_equal_times_by_auction_id_over_all_pages(shop, zone):
    # three times, so that ties cross both page borders; stored in a mixed order
    numbers = list(range(250))
    random.Random(35).shuffle(numbers)
    for n in numbers:
        sell(shop, number(n), sold_at=stamp(BASE - timedelta(days=n % 3)))
    expected = [number(n) for n in sorted(range(250), key=lambda n: (n % 3, n))]

    seen, path = [], "/sold"
    for _ in range(3):
        document = view(shop, path)
        seen += auction_ids(document)
        path = link(document, "older")
    assert path is None
    assert seen == expected


def test_rc35b_c32_the_time_orders_the_sales_and_not_the_shown_date_or_the_id(shop, zone):
    sell(shop, "madeUpA", sold_at="2026-12-24T12:00:00+00:00")
    sell(shop, "madeUpB", sold_at="2026-12-24T12:00:01+00:00")
    sell(shop, "madeUpC", sold_at="2026-12-23T12:00:00+00:00")
    sell(shop, "madeUpD", sold_at="2027-01-01T00:00:00+00:00")
    assert auction_ids(view(shop)) == ["madeUpD", "madeUpB", "madeUpA", "madeUpC"]


@pytest.mark.parametrize("order", SOLD_MENU)
def test_rc35b_c32_each_order_sorts_all_sales_before_the_page_is_cut(shop, zone, order):
    rows = mixed_sales(250)
    sell_rows(shop.db, rows)
    expected = in_order(rows, order)
    assert len({tuple(in_order(rows, other)) for other in SOLD_MENU}) == 6, "the made-up sales do not tell them apart"
    assert walk_older(shop, address(order)) == expected


@pytest.mark.parametrize("order", SOLD_MENU)
def test_rc35b_c32_each_order_of_one_brand_sorts_only_that_brand(shop, zone, order):
    visvim = mixed_sales(150)
    kapital = mixed_sales(130, brand=KAPITAL, name="Kapital", first=1000, seed=7)
    # far dearer and more wanted, so that ranks among all sales would not be the brand's own
    kapital = [(r[0], r[1], r[2], r[3] * 3 if r[4] > 4 else r[3], r[4], r[5]) for r in kapital]
    sell_rows(shop.db, visvim + kapital)
    of_all = [auction_id for auction_id in in_order(visvim + kapital, "wanted") if auction_id < number(1000)]
    assert of_all != in_order(visvim, "wanted"), "the made-up sales do not tell the two apart"
    assert walk_older(shop, address(order, VISVIM)) == in_order(visvim, order)
    assert walk_older(shop, address(order)) == in_order(visvim + kapital, order)


@pytest.mark.parametrize(
    "order, expected",
    [("wanted", "dbcae"), ("recent", "dabec"), ("highest", "dbcae"), ("lowest", "aebcd"), ("most", "dbcae"),
     ("fewest", "aebcd")],
)
def test_rc35b_c32_equal_listings_are_ordered_by_the_latest_sale_then_by_auction_id(shop, zone, order, expected):
    day = timedelta(days=1)
    sell_rows(shop.db, [
        # name, price, bids, sold: b and c are equal in price and bids, and a and e
        ("madeUpa", VISVIM, "Visvim", 100, 1, BASE - day),
        ("madeUpe", VISVIM, "Visvim", 100, 1, BASE - 3 * day),
        ("madeUpc", VISVIM, "Visvim", 500, 5, BASE - 4 * day),
        ("madeUpb", VISVIM, "Visvim", 500, 5, BASE - 2 * day),
        ("madeUpd", VISVIM, "Visvim", 900, 9, BASE),
    ])
    assert auction_ids(view(shop, address(order))) == [f"madeUp{name}" for name in expected]


# ---------------------------------------------------------------- criterion 33: pages of 100


@pytest.mark.parametrize("count", [1, 100, 101, 250])
def test_rc35b_c33_pages_hold_100_with_the_links_that_exist(shop, zone, count):
    sell_many(shop.db, count)
    pages = (count + 99) // 100
    for page_number in range(1, pages + 1):
        document = view(shop, "/sold" if page_number == 1 else f"/sold?page={page_number}")
        first, last = (page_number - 1) * 100 + 1, min(page_number * 100, count)
        assert auction_ids(document) == [number(n) for n in range(first - 1, last)]
        line = range_line(document)
        assert line is not None and line.startswith(f"{first}-{last} of {count}"), line
        for words, other in (("newer", page_number - 1), ("older", page_number + 1)):
            address = link(document, words)
            if 1 <= other <= pages:
                assert address is not None and target(address) == ("/sold", None, other, "recent"), words
                assert words in line.casefold()
            else:
                assert address is None and words not in body_of(document).text.casefold(), words


def test_rc35b_c33_older_and_newer_keep_the_chosen_brand(shop, zone):
    sell_many(shop.db, 250)
    sell_many(shop.db, 150, brand=KAPITAL, name="Kapital", first=1000)
    document = view(shop, f"/sold?brand={KAPITAL}")
    assert auction_ids(document) == [number(n) for n in range(1000, 1100)]
    assert range_line(document).startswith("1-100 of 150")
    older = link(document, "older")
    assert target(older) == ("/sold", KAPITAL, 2, "recent")
    second = view(shop, older)
    assert auction_ids(second) == [number(n) for n in range(1100, 1150)]
    assert range_line(second).startswith("101-150 of 150")
    assert link(second, "older") is None
    newer = link(second, "newer")
    assert target(newer) == ("/sold", KAPITAL, 1, "recent")
    assert auction_ids(view(shop, newer)) == auction_ids(document)


def test_rc35b_c33_big_numbers_have_commas(shop, zone):
    sell_many(shop.db, 1204)
    document = view(shop, "/sold?page=13")
    assert range_line(document).startswith("1,201-1,204 of 1,204")
    assert [words for words, _ in filter_entries(document)] == ["all (1,204)", "visvim (1,204)"]


def test_rc35b_c33_the_menu_the_filter_and_the_range_stand_above_the_listings(shop, zone):
    sell_many(shop.db, 101)
    document = view(shop)
    everything = list(body_of(document).walk())
    (back,) = [node for node in document.all("a") if node.text.casefold() == "open"]
    header, first_line = [node for node in body_of(document).children if not isinstance(node, str)][:2]
    assert header.tag == "header"  # D140
    assert back in list(first_line.walk()) and first_line.all("select"), "the menu and `open` are the first line"
    every = next(node for node in everything if not isinstance(node, str) and node.text.casefold() == "all (101)")
    older = next(node for node in document.all("a") if node.text.casefold() == "older")
    photo = document.all("a", "photo")[0]
    assert everything.index(back) < everything.index(every) < everything.index(older) < everything.index(photo)


# ---------------------------------------------------------------- criterion 34: the brand filter


def sell_five_brands(shop):
    # stored in an order that is neither the names' nor the numbers'
    for brand, name, count in (
        (VISVIM, "Visvim", 2), (GONE, "Middle Gone Brand", 1), (SUPREME, "Supreme", 3), (CHROME, "Chrome Hearts", 1),
        (KAPITAL, "Kapital", 4),
    ):
        for n in range(count):
            sell(shop, f"madeUp{brand}n{n}", yahoo_brand_id=brand, brand_name=name)


def test_rc35b_c34_the_filter_lists_all_and_each_brand_with_a_sale_by_name(shop, zone):
    sell_five_brands(shop)
    document = view(shop)
    entries = filter_entries(document)
    assert [words for words, _ in entries] == [
        "all (11)", "chrome hearts (1)", "kapital (4)", "middle gone brand (1)", "supreme (3)", "visvim (2)",
    ]
    assert entries[0][1] is None, "All is the chosen one, so it is bold and not a link"
    assert [target(address) for _, address in entries[1:]] == [
        ("/sold", brand, 1, "recent") for brand in (CHROME, KAPITAL, GONE, SUPREME, VISVIM)
    ]
    assert len(listings(document)) == 11
    assert "rick owens" not in body_of(document).text.casefold(), "a brand without a sale is not listed"


def test_rc35b_c34_a_brand_page_shows_only_that_brand_and_marks_it(shop, zone):
    sell_five_brands(shop)
    every = dict(filter_entries(view(shop)))
    document = view(shop, every["supreme (3)"])
    assert sorted(auction_ids(document)) == [f"madeUp{SUPREME}n{n}" for n in range(3)]
    entries = dict(filter_entries(document))
    assert list(entries) == list(every), "the numbers stay those of all sales"
    assert [words for words, address in entries.items() if address is None] == ["supreme (3)"]
    assert target(entries["all (11)"]) == ("/sold", None, 1, "recent")
    assert range_line(document).startswith("1-3 of 3")


def test_rc35b_c34_a_name_in_small_letters_stands_among_the_others(shop, zone):
    for brand, name in ((GONE, "zebra"), (KAPITAL, "kapital"), (SUPREME, "Supreme"), (CHROME, "Chrome Hearts")):
        sell(shop, f"madeUp{brand}", yahoo_brand_id=brand, brand_name=name)
    words = [words for words, _ in filter_entries(view(shop))]
    assert words == ["all (4)", "chrome hearts (1)", "kapital (1)", "supreme (1)", "zebra (1)"]


@pytest.mark.parametrize("newer_first", [True, False])
def test_rc35b_c34_a_brand_whose_name_changed_shows_its_latest_name(shop, zone, newer_first):
    sales = [("madeUpOld", "Old Name", "2026-11-01T00:00:00+00:00"), ("madeUpNew", "New Name", "2026-12-01T00:00:00+00:00")]
    for auction_id, name, sold_at in reversed(sales) if newer_first else sales:
        sell(shop, auction_id, yahoo_brand_id=GONE, brand_name=name, sold_at=sold_at)
    assert [words for words, _ in filter_entries(view(shop))] == ["all (2)", "new name (2)"]


def test_rc35b_c34_the_listings_and_the_numbers_come_from_the_same_moment(shop, zone, monkeypatch):
    from watch import website

    sell(shop, "madeUpSold1")
    real, tried = website.most_wanted, []

    def while_reading(rows):
        # the nightly lookup stores a sale between the two parts of the read; it may have to wait
        conn = sqlite3.connect(shop.db, timeout=0)
        try:
            with conn:
                conn.execute(
                    "INSERT INTO website_sold SELECT 'madeUpSold2', yahoo_brand_id, brand_name, title, image_url, "
                    "price_yen, bid_count, sold_at, planned_end_at, page_size, read_at FROM website_sold"
                )
        except sqlite3.OperationalError:
            pass
        finally:
            conn.close()
        tried.append(True)
        return real(rows)

    monkeypatch.setattr(website, "most_wanted", while_reading)
    document = view(shop, "/sold?order=wanted")
    assert tried
    assert (len(listings(document)), filter_entries(document)[0][0]) == (1, "all (1)")


def test_rc35b_c34_the_filter_needs_no_script(shop, zone):
    sell_five_brands(shop)
    document = view(shop)
    for node in document.walk():
        assert not [name for name in node.attrs if name.startswith("on")], node.tag
        if node.tag == "a" and re.fullmatch(r".+ \([\d,]+\)", node.text):
            assert set(node.attrs) <= {"href", "class"}, node.attrs


# ---------------------------------------------------------------- criterion 35: many sales


@pytest.mark.parametrize("order", SOLD_MENU)
def test_rc35b_c35_with_5000_sales_each_page_holds_at_most_100_and_answers_within_a_second(shop, zone, order):
    visvim = mixed_sales(3000)
    kapital = mixed_sales(1500, brand=KAPITAL, name="Kapital", first=3000, seed=7)
    supreme = mixed_sales(500, brand=SUPREME, name="Supreme", first=4500, seed=11)
    sell_rows(shop.db, visvim + kapital + supreme)
    every = in_order(visvim + kapital + supreme, order)
    for path, ids in (
        (address(order), every[:100]),
        (address(order, page=50), every[4900:]),
        (address(order, KAPITAL), in_order(kapital, order)[:100]),
        (address(order, SUPREME, page=5), in_order(supreme, order)[400:]),
    ):
        took = []
        for _ in range(3):  # the quickest of three, so that a busy machine does not decide
            start = time.perf_counter()
            answer = sold_answer(shop, path)
            took.append(time.perf_counter() - start)
            if took[-1] < 1:
                break
        assert min(took) < 1, f"{path}: {min(took):.2f} seconds"
        assert auction_ids(answer.document) == ids, path
        assert len(answer.body) < 300_000


# ---------------------------------------------------------------- criterion 36: a brand that left the config


def test_rc35b_c36_a_sale_of_a_brand_that_left_shows_the_stored_name(shop, zone):
    sell(shop, "madeUpGone1", yahoo_brand_id=GONE, brand_name="Gone Brand", title="made-up gone ジャケット サイズ2")
    sell(shop, "madeUpGone2", yahoo_brand_id=GONE, brand_name="Gone Brand", title="made-up gone ジャケット",
         page_size="L", sold_at="2026-12-01T00:00:00+00:00")
    for path in ("/sold", f"/sold?brand={GONE}"):
        document = view(shop, path)
        first, second = by_id(document, "madeUpGone1"), by_id(document, "madeUpGone2")
        assert head(first) == ["Gone Brand"], "only a size from the auction page"
        assert head(second) == ["Gone Brand", "Size L"]
        assert price_of(first) == "¥100,650"
        assert "gone brand (2)" in [words for words, _ in filter_entries(document)]


@pytest.mark.parametrize("damage", ["gone", "not TOML"])
def test_rc35b_c36_without_a_readable_config_the_sales_still_show(shop, zone, damage):
    sell(shop)
    view(shop)
    if damage == "gone":
        shop.config.unlink()
    else:
        shop.config.write_bytes(b"[[[")
    for path in ("/sold", f"/sold?brand={VISVIM}"):
        (entry,) = listings(view(shop, path))
        assert head(entry) == ["Visvim"]
        assert price_of(entry) == "¥100,650"
    assert "Purser" not in " ".join(shop.logged)


# ---------------------------------------------------------------- criterion 37: addresses


@pytest.mark.parametrize(
    "path",
    [
        "/sold?page=0", "/sold?page=x", "/sold?page=-1", "/sold?page=1.5", "/sold?page=1_0", "/sold?page=%201",
        "/sold?page=%C2%B2", "/sold?page=", "/sold?page=1&page=2", "/sold?page=1&page=1",
        "/sold?brand=abc", "/sold?brand=", "/sold?brand=105731x", "/sold?brand=123456",
        f"/sold?brand={VISVIM}&brand={VISVIM}", f"/sold?brand={VISVIM}&brand={KAPITAL}",
        "/sold?order=ending", "/sold?order=", "/sold?order=Highest", "/sold?order=price", "/sold?order=__proto__",
        "/sold?order=highest&order=highest", "/sold?order=highest&order=lowest", "/sold?order=recent&order=recent",
        "/sold?sort=price", "/sold?page=1&x=1", "/sold?Brand=105731", "/sold/", "/sold/1",
    ],
)
def test_rc35b_c37_a_malformed_repeated_or_unknown_address_gives_404(shop, zone, path):
    sell(shop)
    sold_answer(shop, "/sold")
    answer = shop.get(path)
    assert answer.status == 404
    assert listings(answer.document) == []
    assert "100,650" not in answer.text and "Purser" not in answer.text


@pytest.mark.parametrize(
    "path",
    ["/sold", "/sold?page=1", f"/sold?brand={VISVIM}&page=1", f"/sold?page=1&brand={VISVIM}", "/sold?order=recent",
     *(f"/sold?order={order}" for order in SOLD_MENU), f"/sold?page=1&order=most&brand={VISVIM}"],
)
def test_rc35b_c37_a_proper_address_is_answered(shop, zone, path):
    sell(shop)
    assert auction_ids(view(shop, path)) == ["madeUpSold1"]


@pytest.mark.parametrize("page_number", ["99999999999999999999", "1" * 5000], ids=["20 digits", "5000 digits"])
def test_rc35b_c37_a_huge_page_number_is_only_a_page_after_the_last(shop, zone, page_number):
    sell_many(shop.db, 101)
    document = view(shop, f"/sold?page={page_number}")
    assert listings(document) == [] and says_no_sales(document)
    assert link(document, "older") is None
    assert target(link(document, "newer")) == ("/sold", None, 2, "recent")


@pytest.mark.parametrize(
    "count, asked, last", [(1, 2, 1), (100, 2, 1), (101, 3, 2), (250, 99, 3)]
)
def test_rc35b_c37_a_page_after_the_last_says_so_and_newer_leads_to_the_last_page(shop, zone, count, asked, last):
    sell_many(shop.db, count)
    document = view(shop, f"/sold?page={asked}")
    assert listings(document) == [] and says_no_sales(document)
    assert link(document, "open") == "/"
    assert [words for words, _ in filter_entries(document)] == [f"all ({count})", f"visvim ({count})"]
    assert link(document, "older") is None
    newer = link(document, "newer")
    assert target(newer) == ("/sold", None, last, "recent")
    assert auction_ids(view(shop, newer)) == [number(n) for n in range((last - 1) * 100, count)]


def test_rc35b_c37_a_brands_page_after_its_last_leads_back_within_the_brand_and_order(shop, zone):
    sell_many(shop.db, 250)
    sell_many(shop.db, 101, brand=KAPITAL, name="Kapital", first=1000)
    document = view(shop, f"/sold?brand={KAPITAL}&order=lowest&page=9")
    assert listings(document) == [] and says_no_sales(document)
    assert target(link(document, "newer")) == ("/sold", KAPITAL, 2, "lowest")


@pytest.mark.parametrize("damage", ["gone", "not TOML"])
def test_rc35b_c37_without_a_readable_config_a_brand_without_a_sale_is_unknown(shop, zone, damage):
    sell(shop)
    view(shop, f"/sold?brand={KAPITAL}")  # configured, so it is known while the config can be read
    if damage == "gone":
        shop.config.unlink()
    else:
        shop.config.write_bytes(b"[[[")
    assert shop.get(f"/sold?brand={KAPITAL}").status == 404
    assert auction_ids(view(shop, f"/sold?brand={VISVIM}")) == ["madeUpSold1"]


def test_rc35b_c37_without_any_sale_the_page_says_so(shop, zone):
    shop.store(listing("open1", VISVIM, JACKET, end=timedelta(days=1)))
    for path in ("/sold", "/sold?page=2", f"/sold?brand={VISVIM}"):  # a configured brand without a sale is not 404
        document = view(shop, path)
        assert listings(document) == [] and says_no_sales(document), path
        assert link(document, "open") == "/"
        assert link(document, "older") is None and link(document, "newer") is None
        assert range_line(document) is None


def test_rc35b_c37_with_sales_the_page_does_not_say_there_are_none(shop, zone):
    sell(shop)
    assert not says_no_sales(view(shop))


# ---------------------------------------------------------------- criterion 38: photos


@pytest.mark.parametrize(
    "image_url",
    [None, "", "javascript:alert(1)", "http://evil.example/i/photo.jpg", "https://auc-pctr.c.yimg.jp/i/noimage.png"],
    ids=str,
)
def test_rc35b_c38_a_missing_or_unsafe_photo_shows_photo_unavailable(shop, zone, image_url):
    sell(shop, image_url=image_url)
    answer = sold_answer(shop)
    (entry,) = listings(answer.document)
    assert entry.all("img") == []
    frame = entry.one("a", "photo").one("span", "frame")
    assert frame.one("span", "none").text == "Photo unavailable"
    assert [node.text for node in classes_box(entry)] == ["sold"]
    assert lines(entry) == ["Visvim Purser Deck Jacket", "Size 5", "¥100,650", "2 bids", "Sold 2026-12-24"]
    assert "javascript:" not in answer.text and "evil.example" not in answer.text


@pytest.mark.parametrize("how", ["before the script", "after it"])
def test_rc35b_c38_a_photo_that_does_not_load_shows_photo_unavailable(shop, zone, how):
    sell(shop, "madeUpSold1")
    sell(shop, "madeUpSold2")
    text = sold_answer(shop).text
    if how == "before the script":
        ((document, requests_made),) = run_script(text, broken_images=True)
    else:
        (before, _), (document, requests_made) = run_script(text, steps=[{"failImages": True}])
        assert len(before.photos()) == 2
    assert document.photos() == []
    for entry in listings(document):
        assert entry.one("a", "photo").one("span", "none").text == "Photo unavailable"
        assert [node.text for node in classes_box(entry)] == ["sold"]
        assert lines(entry) == ["Visvim Purser Deck Jacket", "Size 5", "¥100,650", "2 bids", "Sold 2026-12-24"]
    assert len(listings(document)) == 2 and requests_made == []


def test_rc35b_c38_both_pages_use_the_one_script_for_photos_and_the_policy_names_each_script(shop, zone):
    from watch import hand

    shop.store(listing("open1", VISVIM, JACKET, end=timedelta(days=1)))
    sell(shop)
    sold_view, normal = sold_answer(shop), shop.page()
    photo, menu = sold_scripts(sold_view.document)
    # RC-37b: the first of the two is the fade's, in the head, and the login page has a third
    fade, whole = scripts_of(normal.document)
    (login,) = scripts_of(shop.get("/", cookie=None).document)
    assert photo.strip() in whole, "the normal page does not use the same code"
    for words in ("fetch", "setInterval", "setTimeout", "localStorage", "/update", "/status"):
        assert words not in photo and words not in menu, words
    # RC-37c2: the hand's script, which only a normal user's page has
    every = sorted(map(hashed, [photo, menu, whole, fade, login, hand.SCRIPT]))
    for answer in (sold_view, normal):
        assert sorted(directives(answer)["script-src"]) == every


# ---------------------------------------------------------------- criterion 39: it only reads


def test_rc35b_c39_opening_the_sold_page_starts_no_update_and_writes_nothing(shop, zone, monkeypatch):
    # rows that an update or a save would change: long ended, uncertain, and due
    shop.store(
        listing("old", VISVIM, JACKET, end=-timedelta(days=40)),
        listing("unsure", VISVIM, JACKET, end=timedelta(days=1), missing=1),
    )
    execute(shop.db, "UPDATE website_state SET next_update_at = '2026-11-28T00:00:00+00:00'")
    sell(shop)
    before, content = dump(shop.db), shop.db.read_bytes()
    asked = []
    with monkeypatch.context() as patch:  # undone before Node runs, which needs a real Popen
        patch.setattr(shop.server.updater, "start", lambda: asked.append("start"))
        patch.setattr(shop.server.updater, "status", lambda: asked.append("status"))
        patch.setattr(subprocess, "Popen", lambda *args, **kwargs: asked.append("process"))
        answers = [sold_answer(shop, path) for path in ("/sold", f"/sold?brand={VISVIM}", "/sold?page=2")]
    assert asked == []
    for answer in answers:
        ((_, requests_made),) = run_script(answer.text)
        assert requests_made == []
    assert dump(shop.db) == before and shop.db.read_bytes() == content


@pytest.mark.parametrize(
    "host", ["localhost:8734", "127.0.0.1", "127.0.0.1:80", "evil.example:8734", "127.0.0.1:8734.evil.example", "", None],
    ids=str,
)
def test_rc35b_c39_another_host_gets_403_and_no_sales(shop, zone, host):
    sell(shop)
    sold_answer(shop)
    for path in ("/sold", f"/sold?brand={VISVIM}"):
        answer = shop.get(path, host=host)
        assert answer.status == 403
        for private in ("100,650", "Purser", "madeUpSold1", "Visvim"):
            assert private not in answer.everything


def test_rc35b_c39_only_get_is_allowed(shop, zone):
    from rc34b_helpers import HOST

    sell(shop)
    sold_answer(shop)
    before = dump(shop.db)
    for method in ("POST", "PUT", "DELETE", "PATCH"):
        answer = shop.get("/sold", method=method, headers=[("Origin", f"http://{HOST}")])
        assert answer.status >= 400, method
        assert "100,650" not in answer.text
    assert dump(shop.db) == before


@pytest.mark.parametrize("fault", [missing_database, locked_database, broken_file, older_version])
def test_rc35b_c39_an_unreadable_database_gives_503(shop, zone, monkeypatch, tmp_path, capfd, fault):
    sell(shop)
    sold_answer(shop)
    with fault(shop.db, monkeypatch):
        answers = [shop.get("/sold"), shop.get(f"/sold?brand={VISVIM}&order=highest")]
    chosen = [
        [node.attrs["value"] for node in answer.document.all("option") if "selected" in node.attrs] for answer in answers
    ]
    assert chosen == [["recent"], ["highest"]], "the menu shows the order that was asked for"
    for answer in answers:
        assert answer.status == 503
        assert answer.header("content-type").startswith("text/html")
        assert listings(answer.document) == []
        for private in ("Traceback", str(tmp_path), "100,650", "Purser", "madeUpSold1", "sqlite3."):
            assert private not in answer.everything
    sold_answer(shop)
    captured = capfd.readouterr()
    assert len(shop.logged) == 2
    for private in (str(tmp_path), "Purser", "madeUpSold1", "100650"):
        assert private not in captured.out + captured.err + "".join(shop.logged)


def test_rc35b_c39_the_database_is_closed_before_the_answer_is_sent(shop, zone, monkeypatch):
    sell_many(shop.db, 120)
    events = []
    real_connect = sqlite3.connect

    class Tracked(sqlite3.Connection):
        def close(self):
            events.append(("closed", id(self)))
            super().close()

    def connect(*args, **kwargs):
        conn = real_connect(*args, **{**kwargs, "factory": Tracked})
        events.append(("opened", id(conn)))
        return conn

    real_send = shop.server.RequestHandlerClass._send

    def sending(handler, *args, **kwargs):
        events.append(("sent", None))
        return real_send(handler, *args, **kwargs)

    monkeypatch.setattr(shop.server.RequestHandlerClass, "_send", sending)
    monkeypatch.setattr(sqlite3, "connect", connect)
    sold_answer(shop)
    kinds = [kind for kind, _ in events]
    assert "opened" in kinds and "sent" in kinds
    opened = {name for kind, name in events[: kinds.index("sent")] if kind == "opened"}
    closed_before = {name for kind, name in events[: kinds.index("sent")] if kind == "closed"}
    assert opened and opened <= closed_before, "the answer was sent while the database was open"
    assert "opened" not in kinds[kinds.index("sent") :]


# ---------------------------------------------------------------- criterion 40: hostile text


def assert_nothing_the_policy_would_block(answer):
    policy = directives(answer)
    assert policy["default-src"] == ["'none'"]
    assert sorted(policy["img-src"]) == ["'self'", "https://auc-pctr.c.yimg.jp"]  # D137
    for tag, name in (("script", "script-src"), ("style", "style-src")):
        assert "'unsafe-inline'" not in policy[name] and "'unsafe-eval'" not in policy[name]
        for block in answer.document.all(tag):
            assert "src" not in block.attrs
            assert hashed("".join(c for c in block.children if isinstance(c, str))) in policy[name], tag
    for node in answer.document.walk():
        assert not [a for a in node.attrs if a == "style" or a.startswith("on")], (node.tag, node.attrs)
    assert [n.attrs.get("href") for n in answer.document.all("link")] == ["/tab-picture.png"]  # D137


def test_rc35b_c40_hostile_titles_names_ids_and_photos_appear_only_escaped(shop, zone):
    shop.store(listing("open1", VISVIM, HOSTILE, end=timedelta(days=1)))
    sell(shop, "madeUpSold1", title=HOSTILE)
    sell(shop, "madeUpSold2", title=HOSTILE, yahoo_brand_id=GONE, brand_name=HOSTILE + " <b>", image_url=PHOTO + '"><b>')
    sell(shop, HOSTILE, title="'><img src=x onerror=alert(1)>", page_size='"><b>')
    answer = sold_answer(shop)
    for text in ("<script>alert", "<b> (", "<img src=x", '"><script', '"><b>'):
        assert text not in answer.text, text
    assert len(answer.document.all("script")) == 2
    assert len(listings(answer.document)) == 3
    assert f"{HOSTILE} <b> (1)".casefold() in [words for words, _ in filter_entries(answer.document)]
    assert by_id(answer.document, "madeUpSold1").all("p")[0].attrs.get("title") == HOSTILE
    assert head(by_id(answer.document, "madeUpSold2")) == [HOSTILE + " <b>"]
    for one in (answer, shop.page(), sold_answer(shop, f"/sold?brand={GONE}")):
        assert_nothing_the_policy_would_block(one)


def test_rc35b_c40_the_security_policy_keeps_its_rules_and_the_headers_are_those_of_the_normal_page(shop, zone):
    sell(shop)
    answer, normal = sold_answer(shop), shop.page()
    assert_nothing_the_policy_would_block(answer)
    policy, usual = directives(answer), directives(normal)
    assert set(policy) == set(usual)
    for name in set(policy) - {"script-src", "style-src"}:
        assert policy[name] == usual[name], name
    for name in ("referrer-policy", "x-content-type-options", "cache-control", "content-type"):
        assert answer.header(name) == normal.header(name), name


# ---------------------------------------------------------------- criterion 41: what a browser needs


def test_rc35b_c41_the_columns_are_the_normal_pages_and_every_other_line_has_a_row_of_its_own(shop, zone):
    sell_five_brands(shop)
    sell_many(shop.db, 100, first=5000)
    answer = sold_answer(shop)
    document = answer.document
    viewports = [node for node in document.all("meta") if node.attrs.get("name") == "viewport"]
    assert viewports and "width=device-width" in viewports[0].attrs["content"]
    rules = css_rules(style_of(document))
    body = {declaration.replace(" ", "") for declaration in rules["body"]}
    assert {"grid-template-columns:repeat(auto-fill,122px)", "max-width:920px", "gap:24px11px"} <= body
    cells = listings(document)
    assert len(cells) == 100 and all(cell.tag == "div" and cell.parent.tag == "body" for cell in cells)
    whole_row = {selector for selector, found in rules.items() if "grid-column:1/-1" in found}
    for node in body_of(document).children:
        if isinstance(node, str) or node in cells or node.tag == "script":
            continue
        names = {f"body>{node.tag}", node.tag, *(f".{name}" for name in node.classes), f"#{node.attrs.get('id')}"}
        assert names & whole_row, f"<{node.tag}> would take the place of one listing"


def test_rc35b_c41_the_title_is_clamped_and_the_box_and_date_can_stay_within_a_column(shop, zone):
    sell(shop, title="VISVIM " + "LongMadeUpWord" * 12)
    shop.store(listing("open1", VISVIM, JACKET, end=timedelta(days=1)))
    document = view(shop)
    (entry,) = listings(document)
    title = entry.all("p")[0]
    assert "title" in title.classes
    assert css_rules(style_of(document))[".title"] == css_rules(style_of(shop.page().document))[".title"]
    (line,) = [node for node in entry.all("p") if node.text.casefold() == "sold 2026-12-24"]
    (box,) = classes_box(entry)
    for element in (line, box):
        reached = declarations(document, element)
        assert not {"width", "min-width", "margin-left", "left"} & set(reached), reached
    # the date is in the normal text: 15 letters of 12px Courier New are about 108 pixels, a larger font is too wide
    assert not {"font", "font-size", "color", "white-space"} & set(declarations(document, line))
    assert box.parent.classes == ["frame"]


def test_rc35b_c41_the_filter_and_the_range_can_wrap_on_a_narrow_screen(shop, zone):
    sell_five_brands(shop)
    document = view(shop)
    every = next(node for node in document.walk() if node.tag in ("b", "strong") and node.text.casefold() == "all (11)")
    line = every.parent
    while line.tag not in ("p", "body"):
        line = line.parent
    assert line.tag == "p"
    words = line.raw_text().casefold()
    # white space between the brands, so that they neither touch nor run out of the window
    for before, after in (("(11)", "chrome"), ("(1)", "kapital"), ("(4)", "middle"), ("(3)", "visvim")):
        assert re.search(re.escape(before) + r"[ \t\n]+" + after, words), words
    assert "white-space" not in declarations(document, line)


# ---------------------------------------------------------------- criterion 42: privacy on the page


def test_rc35b_c42_after_failures_no_seller_or_buyer_is_on_the_page_and_nothing_private_is_logged(
    nightly, monkeypatch, zone, capsys, caplog
):
    from watch import short_title

    caplog.set_level(logging.DEBUG)
    title = "VISVIM madeupsecrettitleKw42 サイズ2"
    ids = [f"madeUpSecretAuction{n}" for n in range(3)]
    nightly.store(
        *(ending(auction_id, n + 1, after=-timedelta(hours=9 - n), title=title, price=7654321)
          for n, auction_id in enumerate(ids)),
        ending("madeUpStillOpen", 1, after=timedelta(days=3), title=title),
    )
    nightly.auctions.script = [
        sold_page(1, sale=closed(price=1234567, taxinPrice=1358023)), 404,
        requests.ConnectionError(f"{BUYER} {title} {ids[2]} {seller_id(3)} 1358023"),
    ]
    nightly.run()
    assert set(sold(nightly.db)) == {ids[0]}, "the test stored no sale"
    assert query(nightly.db, "SELECT 1 FROM website_sellers WHERE seller_id = ?", (seller_id(1),)), "no seller to hide"
    capsys.readouterr()
    caplog.clear()

    with serving(monkeypatch, nightly.db, Clock()) as server:
        answer = sold_answer(server)
        for path in (f"/sold?brand={VISVIM}", "/sold?page=2", f"/sold?page={ids[0]}", f"/sold?brand={ids[0]}",
                     "/sold?order=wanted", f"/sold?order={ids[0]}"):
            server.get(path)

        def broken(*arguments):
            raise KeyError(f"{title} {ids[0]}")

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(short_title, "short_title", broken)
            sold_answer(server)

        def failing(*args, **kwargs):
            raise sqlite3.OperationalError(f"made-up failure about {title} {ids[0]} 1358023")

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(sqlite3, "connect", failing)
            assert server.get("/sold").status == 503
        logged = "".join(server.logged)

    (found,) = sold(nightly.db).values()
    for forbidden in (BUYER, NAME, "MadeUpSeller"):
        assert forbidden not in repr(found), forbidden
        assert forbidden not in answer.everything, forbidden
    captured = capsys.readouterr()
    shown = logged + caplog.text + captured.out + captured.err
    for forbidden in (BUYER, NAME, "MadeUpSeller", "madeupsecrettitle", "madeUpSecretAuction", "1358023", "1,358,023"):
        assert forbidden not in shown, forbidden


def test_rc35b_c42_a_stored_seller_and_username_are_nowhere_on_the_sold_page(shop, zone):
    import db

    seller = seller_id(1)
    shop.store(listing("open1", VISVIM, JACKET, end=timedelta(days=1), seller_id=seller))
    db.save_website_seller(seller, "made_up_name_42", 1250, NOW)
    sell(shop, "open1")  # the same auction, still in the lists for a moment
    assert "made_up_name_42" in shop.page().text
    for path in ("/sold", f"/sold?brand={VISVIM}"):
        answer = sold_answer(shop, path)
        for forbidden in (seller, "made_up_name_42", "1,250", "99.8%"):
            assert forbidden not in answer.everything, forbidden


# ---------------------------------------------------------------- criterion 43: the order menu


def sold_moments(shop, path, *steps, **options):
    return moments(sold_answer(shop, path).text, *steps, url=SITE + path, **options)


def gone_to(moment):
    """Where the page sent the browser: one new entry of the history, so that `back` returns."""
    (navigation,) = moment.navigations
    assert navigation["how"] != "replace", "going back would skip this page"
    assert navigation["url"].startswith(SITE + "/")
    return navigation["url"].removeprefix(SITE)


@pytest.mark.parametrize("order", SOLD_MENU)
def test_rc35b_c43_the_menu_has_the_six_choices_and_shows_the_pages_order(shop, zone, order):
    sell_rows(shop.db, mixed_sales(5))
    document = view(shop, address(order))
    (select,) = document.all("select")
    assert [option.text for option in select.all("option")] == SOLD_CHOICES
    assert [option.text for option in select.all("option") if "selected" in option.attrs] == [SOLD_MENU[order]]
    assert select.attrs.get("autocomplete") == "off"
    (label,) = [node for node in document.all("label") if node.all("select")]
    assert " ".join("".join(c for c in label.children if isinstance(c, str)).split()) == "order"
    (first,) = sold_moments(shop, address(order))
    assert first.menus == [{"options": SOLD_CHOICES, "chosen": SOLD_MENU[order]}]
    assert first.navigations == [] and first.requests == [] and first.errors == []


def test_rc35b_c43_without_any_sale_the_menu_and_the_link_are_there(shop, zone):
    document = view(shop)
    assert len(document.all("select")) == 1
    assert_link_at_the_right_end_of_the_menu_line(document, "open", "/")


def test_rc35b_c43_the_open_link_stands_where_the_sold_link_stands(shop, zone):
    sell_many(shop.db, 101)
    for path in ("/sold", address("most", VISVIM, page=2)):
        assert_link_at_the_right_end_of_the_menu_line(view(shop, path), "open", "/")


@pytest.mark.parametrize("brand", [None, VISVIM], ids=["all", "one brand"])
@pytest.mark.parametrize("order", SOLD_MENU)
def test_rc35b_c43_choosing_an_order_loads_its_first_page_with_the_same_brand(shop, zone, order, brand):
    sell_rows(shop.db, mixed_sales(250) + mixed_sales(20, brand=KAPITAL, name="Kapital", first=1000))
    start = "lowest" if order != "lowest" else "highest"
    last = sold_moments(shop, address(start, brand, page=2), choose(SOLD_MENU[order]))[-1]
    path = gone_to(last)
    assert target(path) == ("/sold", brand, 1, order)
    assert last.requests == [] and last.errors == [] and last.storage == {}
    (menu,) = view(shop, path).all("select")
    assert [option.text for option in menu.all("option") if "selected" in option.attrs] == [SOLD_MENU[order]]


def test_rc35b_c43_the_menu_works_for_a_brand_that_left_the_config_and_on_an_empty_page(shop, zone):
    sell(shop, "madeUpGone1", yahoo_brand_id=GONE, brand_name="Gone Brand")
    last = sold_moments(shop, f"/sold?brand={GONE}&page=7", choose("fewest bids"))[-1]
    assert target(gone_to(last)) == ("/sold", GONE, 1, "fewest")


@pytest.mark.parametrize("order", SOLD_MENU)
def test_rc35b_c43_every_link_keeps_the_order(shop, zone, order):
    sell_five_brands(shop)
    sell_many(shop.db, 250, first=5000)
    for brand in (None, VISVIM):
        document = view(shop, address(order, brand, page=2))
        assert target(link(document, "newer")) == ("/sold", brand, 1, order)
        assert target(link(document, "older")) == ("/sold", brand, 3, order)
        links = [href for _, href in filter_entries(document) if href is not None]
        assert len(links) == 5
        for href in links:
            path, _, page, kept_order = target(href)
            assert (path, page, kept_order) == ("/sold", 1, order), href
        assert link(document, "open") == "/"


@pytest.mark.parametrize("order", SOLD_MENU)
def test_rc35b_c43_after_going_back_the_menu_shows_the_order_of_the_page(shop, zone, order):
    sell_rows(shop.db, mixed_sales(5))
    other = "highest price" if order != "highest" else "lowest price"
    last = sold_moments(shop, address(order), choose(other), {"back": True})[-1]
    assert last.menus == [{"options": SOLD_CHOICES, "chosen": SOLD_MENU[order]}]
    assert len(last.navigations) == 1 and last.errors == []


@pytest.mark.parametrize(
    "storage", [{KEY: "highest"}, {KEY: "ending"}, "blocked"], ids=["highest", "ending", "blocked"]
)
def test_rc35b_c43_the_normal_pages_remembered_order_is_neither_used_nor_changed(shop, zone, storage):
    sell_rows(shop.db, mixed_sales(5))
    first, last = sold_moments(shop, address("most"), choose("lowest price"), storage=storage)
    assert first.menus == [{"options": SOLD_CHOICES, "chosen": "most bids"}]
    assert auction_ids(first.document) == in_order(mixed_sales(5), "most"), "the script must not sort again"
    assert target(gone_to(last)) == ("/sold", None, 1, "lowest")
    assert last.storage == ({} if storage == "blocked" else storage)
    assert last.errors == []


# ---------------------------------------------------------------- criterion 44: lowercase


def assert_the_style_makes_every_word_lowercase(answer):
    rules = css_rules(style_of(answer.document))
    for selector in ("body", "select"):  # a menu does not inherit it
        assert "text-transform:lowercase" in rules.get(selector, set()), selector
    for selector, found in rules.items():
        for declaration in found:
            key, _, value = declaration.partition(":")
            if key.strip() == "text-transform":
                assert value.strip() == "lowercase", f"{selector} overrides it"
            assert not (key.startswith("font-variant") and "caps" in value) and key != "all", (selector, declaration)
    assert "uppercase" not in style_of(answer.document)
    for node in answer.document.walk():
        assert "style" not in node.attrs
    for script in scripts_of(answer.document):
        assert "textTransform" not in script and "toUpperCase" not in script
    (select,) = answer.document.all("select")
    for option in select.all("option"):
        assert option.text == option.text.lower()
    assert [node.text for node in answer.document.all("title")] in ([""], ["RainCheck"])
    assert "<title>RainCheck</title>" in answer.text


@pytest.mark.parametrize("path", ["/", "/sold", "/sold?page=9"])
def test_rc35b_c44_the_style_lowercases_both_pages_and_nothing_overrides_it(shop, zone, path):
    shop.store(listing("open1", VISVIM, JACKET, end=timedelta(days=1)))
    sell(shop)
    assert_the_style_makes_every_word_lowercase(shop.get(path))


def test_rc35b_c44_the_menus_words_are_lowercase_in_the_page_itself(shop, zone):
    for answer in (shop.page(), sold_answer(shop)):
        (label,) = [node for node in answer.document.all("label") if node.all("select")]
        words = "".join(label.raw_text().split())
        assert words.startswith("order") and words == words.lower()


def test_rc35b_c44_the_title_on_hover_keeps_the_sellers_own_letters(shop, zone):
    shop.store(listing("open1", VISVIM, JACKET, end=timedelta(days=1)))
    sell(shop)
    for answer in (shop.page(), sold_answer(shop)):
        assert_the_style_makes_every_word_lowercase(answer)
        (entry,) = listings(answer.document)
        assert entry.all("p")[0].attrs.get("title") == JACKET != JACKET.lower()


# ---------------------------------------------------------------- the spec of the website's style


def test_rc35b_c30_the_css_block_of_rc34_describes_the_sold_box_too():
    assert css_rules(spec_block("css")).get(".sold") == {"background:#2f2c2b", "color:#fff", "border:0"}
