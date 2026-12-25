"""RC-34b: the page and its box rules (docs/specs/RC-34-website.md, criteria 10 to 16).

Most tests read the page as Nick sees it: served, then run through its own script in Node with a fake clock.
"""
from datetime import timedelta

import pytest

from rc34b_helpers import *  # noqa: F401,F403

HOURS = timedelta(hours=1)


def countdown(document, auction_id):
    return by_id(document, auction_id).one(cls="left").text


# ---------------------------------------------------------------- criterion 10


def test_rc34_c10_a_complete_listing_shows_photo_price_clock_countdown_and_seller_and_no_other_text(served):
    served.store(row("a1", price=34990, end=timedelta(days=4, hours=2, minutes=11, seconds=5), bid_count=37))
    document = shown(served.page())

    # RC-34d1: the bids have their own line, and the order menu's words are the only others
    assert page_words(document) == "¥34,99037bids4d02:11:05Seller99.8%"
    assert [node.text for node in document.all("option")] == [
        "most wanted", "ending soonest", "highest price", "lowest price", "most bids", "fewest bids",
    ]
    (item,) = listings(document)
    photo, price, left, seller = item.one("a", "photo"), item.one("p", "price"), item.one("span", "left"), seller_link(item)
    order = list(item.walk())
    assert order.index(photo) < order.index(price) < order.index(left) < order.index(seller)
    assert (price.text, left.text, seller.text) == ("¥34,990", "4d 02:11:05", "Seller 99.8%")

    assert photo.attrs["href"] == AUCTION + "a1"
    image = photo.one("span", "frame").one("img")
    assert image.attrs["src"] == PHOTO
    assert boxes(item) == []
    assert seller.attrs["href"] == SELLER_PAGE + SELLER_ID
    for link in (photo, seller):
        assert link.attrs["target"] == "_blank"
        assert "noopener" in link.attrs.get("rel", "") or "noreferrer" in link.attrs.get("rel", "")


def test_rc34_c10_the_gray_clock_of_the_spec_stands_before_the_countdown(served):
    served.store(row("a1"))
    time_line = by_id(shown(served.page()), "a1").one("p", "time")
    drawn = [node for node in time_line.walk() if node.tag in ("svg", "span")]
    assert [node.tag for node in drawn] == ["svg", "span"]
    wanted = parse(spec_block("html")).one("svg")
    assert drawn[0].attrs == wanted.attrs
    assert drawn[0].one("path").attrs["d"] == wanted.one("path").attrs["d"]


@pytest.mark.parametrize("yen, text", [(1, "¥1"), (980, "¥980"), (1000, "¥1,000"), (1234567, "¥1,234,567")])
def test_rc34_c10_prices_are_written_with_the_yen_sign_and_commas(served, yen, text):
    served.store(row("a1", price=yen))
    assert price_of(by_id(served.page().document, "a1")) == text


def test_rc34_c10_the_page_has_the_specs_style(served):
    served.store(row("a1"))
    got = css_rules(style_of(served.page().document))
    wanted = css_rules(spec_block("css"))
    for selector, declarations in wanted.items():
        assert declarations <= got.get(selector, set()), f"{selector} is missing {declarations - got.get(selector, set())}"


def test_rc34_c10_the_page_fits_a_phone_and_has_no_heading_button_or_update_line(served):
    served.store(row("a1"))
    answer = served.page()
    viewports = [node for node in answer.document.all("meta") if node.attrs.get("name") == "viewport"]
    assert viewports and "width=device-width" in viewports[0].attrs["content"]
    assert answer.header("content-type").replace(" ", "").lower() == "text/html;charset=utf-8"
    for tag in ("h1", "h2", "h3", "footer", "nav", "button", "form", "input"):
        assert controls(answer.document, tag) == [], tag
    assert len(logout_forms(answer.document)) == 1  # RC-37a: and `log out`
    assert len(answer.document.all("select")) == 1  # RC-34d1: the order menu, and no other control
    # RC-34c put the bar and its words in the page, hidden until an update runs
    document = shown(answer)
    assert document.all("progress") == []
    assert "updating prices" not in body_of(document).text


def test_rc34_c10_holding_the_pointer_over_a_price_shows_when_it_was_read(served):
    served.store(
        row("a1", read_at=NOW - timedelta(minutes=23)),  # 11:37 UTC
        row("a2", read_at=NOW - timedelta(minutes=8)),  # 11:52 UTC
    )
    document = served.page().document
    first, second = (by_id(document, name).one(cls="price").attrs.get("title", "") for name in ("a1", "a2"))
    assert ":37" in first and ":52" in second  # the minutes agree in every whole-hour time zone


def test_rc34_c10_the_listings_answer_holds_the_listings_and_not_the_whole_page(served):
    served.store(row("a1", price=1500), row("a2", price=2500, end=timedelta(days=5)))
    answer = served.get("/listings")
    assert answer.status == 200
    assert answer.header("content-type").startswith("text/html")
    for tag in ("html", "head", "style", "script"):
        assert answer.document.all(tag) == [], tag
    assert auction_ids(answer.document) == ["a1", "a2"]
    assert [price_of(item) for item in listings(answer.document)] == ["¥1,500", "¥2,500"]


# ---------------------------------------------------------------- criterion 11


def test_rc34_c11_listings_are_ordered_by_end_time_then_auction_id_with_no_end_time_last(served):
    served.store(
        row("n2", end=None), row("late", end=timedelta(days=6)), row("tie2"), row("tie1", brand="222"),
        row("n1", end=None), row("soon", end=HOURS),
    )
    assert auction_ids(shown(served.page())) == ["soon", "tie1", "tie2", "late", "n1", "n2"]


@pytest.mark.parametrize(
    "first, second, price",
    [
        # a row that is not missing wins, even when the missing one was read later
        ({"read_at": NOW - 5 * HOURS}, {"read_at": NOW - HOURS, "missing": 1}, "¥1,111"),
        ({"read_at": NOW - HOURS, "missing": 1}, {"read_at": NOW - 5 * HOURS}, "¥2,222"),
        # otherwise the one read last
        ({"read_at": NOW - 5 * HOURS}, {"read_at": NOW - HOURS}, "¥2,222"),
        ({"read_at": NOW - HOURS}, {"read_at": NOW - 5 * HOURS}, "¥1,111"),
        ({"read_at": NOW - 5 * HOURS, "missing": 1}, {"read_at": NOW - HOURS, "missing": 1}, "¥2,222"),
    ],
)
def test_rc34_c11_a_listing_found_by_two_brands_appears_once(served, first, second, price):
    served.store(row("a1", price=1111, **first), row("a1", brand="222", price=2222, **second))
    (item,) = listings(served.page().document)
    assert price_of(item) == price


# ---------------------------------------------------------------- criterion 12


def test_rc34_c12_a_missing_photo_says_photo_unavailable_and_keeps_the_link_and_the_box(served):
    served.store(row("a1", image_url=None), first_added={"a1": DAY2})
    document = shown(served.page())
    item = by_id(document, "a1")
    photo = item.one("a", "photo")
    assert photo.attrs["href"] == AUCTION + "a1"
    assert item.all("img") == []
    assert boxes(item) == ["new"]
    assert photo.raw_text().count("Photo unavailable") == 1
    assert_normal_size(document, photo)


def test_rc34_c12_a_photo_that_does_not_load_says_photo_unavailable_and_keeps_the_link_and_the_box(served):
    served.store(row("a1", price=500, missing=1))
    (before, _), (after, _) = run_script(served.page().text, steps=[{"failImages": True}])
    assert len(by_id(before, "a1").all("img")) == 1
    assert "Photo unavailable" not in body_of(before).text
    item = by_id(after, "a1")
    photo = item.one("a", "photo")
    assert photo.attrs["href"] == AUCTION + "a1"
    assert item.all("img") == []
    assert boxes(item) == ["uncertain"]
    assert photo.raw_text().count("Photo unavailable") == 1
    assert_normal_size(after, photo)
    assert price_of(item) == "¥500"


def assert_normal_size(document, photo):
    """The words are not inside the frame's font size of 0 (the nearest element that sets a size decides)."""
    node = next(node for node in photo.walk() if any(isinstance(c, str) and "Photo unavailable" in c for c in node.children))
    rules = css_rules(style_of(document))
    while node is not None and node.tag != "body":
        names = [node.tag, *(f".{name}" for name in node.classes)]
        sizes = [
            declaration for selector, declarations in rules.items() if selector.split()[-1] in names
            for declaration in declarations if declaration.startswith(("font-size:", "font:"))
        ]
        if sizes:
            assert "font-size:0" not in sizes, f"Photo unavailable is drawn at size 0: {names}"
            return
        node = node.parent


def test_rc34_c12_a_missing_end_time_says_end_time_unavailable(served):
    served.store(row("a1", end=None), row("a2"))
    (_, _), (document, _) = run_script(served.page().text, steps=[{"advance": 2000}])
    assert auction_ids(document) == ["a2", "a1"]
    item = by_id(document, "a1")
    assert squeezed(item) == "¥9,000BidsunavailableEndtimeunavailableSeller99.8%"


@pytest.mark.parametrize("rating", [None, "", "101%", "-1%", "good", "99.8", "NaN%", "<b>99%</b>"])
def test_rc34_c12_a_rating_that_is_not_a_percentage_from_0_to_100_shows_seller_as_a_link(served, rating):
    served.store(row("a1", seller_rating=rating))
    answer = served.page()
    link = seller_link(by_id(answer.document, "a1"))
    assert (link.text, link.attrs["href"]) == ("Seller", SELLER_PAGE + SELLER_ID)
    assert "<b>" not in answer.text


@pytest.mark.parametrize("rating", ["0%", "100%", "90.9%"])
def test_rc34_c12_a_good_rating_is_shown_as_it_is(served, rating):
    served.store(row("a1", seller_rating=rating))
    assert seller_link(by_id(served.page().document, "a1")).text == f"Seller {rating}"


@pytest.mark.parametrize("rating, text", [("99.8%", "Seller 99.8%"), (None, "Seller unknown")])
def test_rc34_c12_without_a_seller_id_there_is_no_link(served, rating, text):
    served.store(row("a1", seller_id=None, seller_rating=rating))
    item = by_id(served.page().document, "a1")
    assert seller_link(item) is None
    assert squeezed(item).endswith("".join(text.split()))


@pytest.mark.parametrize("rows", [(), (row("a1", end=-timedelta(hours=2)),)], ids=["none", "all ended"])
def test_rc34_c12_without_any_open_listing_the_page_says_no_open_listings(served, rows):
    served.store(*rows)
    assert page_words(shown(served.page())) == "Noopenlistings."


def test_rc34_c12_before_the_first_check_the_page_says_no_open_listings(served):
    # the database has the tables and nothing in them, not even website_state
    assert page_words(shown(served.page())) == "Noopenlistings."


def test_rc34_c12_a_flea_market_listing_links_to_the_item_and_has_no_seller_link(served):
    served.store(
        row("z1", url=FLEA + "z1", end=None),
        row("z2", url=FLEA + "z2", end=None, seller_id=None, seller_rating=None),
    )
    answer = served.page()
    first, second = (by_id(answer.document, name) for name in ("z1", "z2"))
    assert first.one("a", "photo").attrs["href"] == FLEA + "z1"
    assert seller_link(first) is None and seller_link(second) is None
    assert "Seller99.8%" in squeezed(first)
    assert "Sellerunknown" in squeezed(second)
    assert SELLER_PAGE not in answer.text


# ---------------------------------------------------------------- criteria 13 and 14: the boxes


def test_rc34_c13_a_listing_of_the_latest_check_day_is_new_and_older_or_first_day_ones_are_not(served):
    served.store(
        row("first"), row("older"), row("latest"),
        first_added={"first": DAY0, "older": DAY1, "latest": DAY2},
    )
    document = shown(served.page())
    assert {name: boxes(by_id(document, name)) for name in ("first", "older", "latest")} == {
        "first": [], "older": [], "latest": ["new"],
    }
    box = by_id(document, "latest").one("a", "photo").one("span", "frame").one("span", "new")
    assert box.classes == ["new"] and box.text == "new"


def test_rc34_c13_the_first_check_day_gives_no_labels(served):
    served.store(row("a1"), row("a2"), check_day=DAY0, first_added={"a1": DAY0, "a2": DAY0})
    document = shown(served.page())
    assert boxes(by_id(document, "a1")) == [] and boxes(by_id(document, "a2")) == []


def test_rc34_c14_a_listing_missing_in_all_its_brands_is_uncertain_also_when_it_is_new(served):
    served.store(
        row("old", missing=1), row("fresh", missing=1),
        row("both", missing=1), row("both", brand="222", missing=1),
        first_added={"fresh": DAY2},
    )
    document = shown(served.page())
    for name in ("old", "fresh", "both"):
        assert boxes(by_id(document, name)) == ["uncertain"], name
    box = by_id(document, "fresh").one("a", "photo").one("span", "uncertain")
    assert set(box.classes) == {"new", "uncertain"}  # the spec's two classes: one shape, red


def test_rc34_c14_a_listing_one_brand_still_finds_is_not_uncertain(served):
    served.store(row("a1", missing=1), row("a1", brand="222"))
    assert boxes(by_id(shown(served.page()), "a1")) == []


def test_rc34_c14_a_listing_without_an_end_time_that_is_missing_in_one_brand_only_is_not_uncertain(served):
    served.store(row("a1", end=None), row("a1", brand="222", end=None, missing=1, read_at=NOW))
    assert boxes(by_id(shown(served.page()), "a1")) == []


def test_rc34_c14_a_listing_whose_end_time_has_passed_is_not_uncertain(served):
    served.store(
        row("ended", missing=1, end=-timedelta(minutes=5)),
        row("endednew", missing=1, end=-timedelta(minutes=5)),
        first_added={"endednew": DAY2},
    )
    document = shown(served.page())
    assert boxes(by_id(document, "ended")) == []
    assert boxes(by_id(document, "endednew")) == ["new"]  # uncertain does not apply, so new still does


# ---------------------------------------------------------------- criterion 15: the countdown


def test_rc34_c15_the_countdown_ticks_every_second(served):
    served.store(row("a1", end=timedelta(days=4, hours=2, minutes=11, seconds=5)))
    moments = run_script(served.page().text, steps=[{"advance": 1000}, {"advance": 1000}])
    assert [countdown(document, "a1") for document, _ in moments] == ["4d 02:11:05", "4d 02:11:04", "4d 02:11:03"]


def test_rc34_c15_under_a_day_no_days_are_shown(served):
    served.store(row("a1", end=timedelta(days=1, seconds=1)), row("a2", end=timedelta(hours=2, minutes=11, seconds=5)))
    moments = run_script(served.page().text, steps=[{"advance": 1000}, {"advance": 1000}])
    assert [countdown(document, "a1") for document, _ in moments] == ["1d 00:00:01", "1d 00:00:00", "23:59:59"]
    assert countdown(moments[0][0], "a2") == "02:11:05"


def test_rc34_c15_at_zero_it_says_may_have_ended_and_15_minutes_later_the_listing_is_gone(served):
    served.store(row("a1", end=timedelta(seconds=2)), row("a2"))
    moments = run_script(
        served.page().text,
        steps=[
            {"advance": 1000},
            {"advance": 1000},  # zero
            {"advance": (15 * 60 - 1) * 1000},  # 14:59 after the end
            {"advance": 2000},  # 15:01 after the end
        ],
    )
    documents = [document for document, _ in moments]
    assert [countdown(document, "a1") for document in documents[:4]] == ["00:00:02", "00:00:01", "May have ended", "May have ended"]
    assert by_id(documents[3], "a1").one("a", "photo").attrs["href"] == AUCTION + "a1"  # still to be clicked
    assert auction_ids(documents[4]) == ["a2"]
    assert "Noopenlistings." not in squeezed(body_of(documents[4]))


def test_rc34_c15_after_the_last_listing_goes_the_page_says_no_open_listings(served):
    served.store(row("a1", end=timedelta(seconds=1)))
    (first, _), (last, requests) = run_script(served.page().text, steps=[{"advance": (15 * 60 + 2) * 1000}])
    assert "Noopenlistings." not in squeezed(body_of(first))
    assert page_words(last) == "Noopenlistings."
    # RC-34c: loading the page asks for an update once; a listing that ends asks for nothing
    assert len([request for request in requests if request["method"] == "POST"]) <= 1


def test_rc34_c15_the_countdown_follows_the_browsers_clock_not_the_time_the_page_was_made(served):
    served.store(row("a1", end=timedelta(hours=3)))
    assert countdown(shown(served.page(), now=NOW + timedelta(hours=1)), "a1") == "02:00:00"


# ---------------------------------------------------------------- criterion 16: nothing from Yahoo is trusted


@pytest.mark.parametrize("title", ['"><script>alert(1)</script>', "'><script>alert(1)</script>", "</style><script>x()</script>"])
def test_rc34_c16_a_hostile_title_appears_only_escaped(served, title):
    served.store(row("a1", title="plain"))
    scripts = len(served.page().document.all("script"))
    served.store(row("a1", title=title))
    for path in ("/", "/listings"):
        answer = served.get(path)
        assert answer.status == 200
        assert title not in answer.text and "<script>alert" not in answer.text and "<script>x()" not in answer.text
        assert len(answer.document.all("script")) == (scripts if path == "/" else 0)
        assert auction_ids(answer.document) == ["a1"]


BAD_LISTING_ADDRESSES = [
    "http://auctions.yahoo.co.jp/jp/auction/bad1",
    "javascript:alert('bad1')",
    "https://auctions.yahoo.co.jp.evil.example/jp/auction/bad1",
    "https://evilauctions.yahoo.co.jp/jp/auction/bad1",
    "https://evil.example/jp/auction/bad1",
    "https://user@auctions.yahoo.co.jp/jp/auction/bad1",
    "https://auctions.yahoo.co.jp@evil.example/jp/auction/bad1",
    "https://auctions.yahoo.co.jp:8443/jp/auction/bad1",
    "https://auctions.yahoo.co.jp/jp/auction/bad1#frag",
    "https://auctions.yahoo.co.jp/jp/auction/bad1?next=https://evil.example",
    'https://auctions.yahoo.co.jp/jp/auction/bad1"><script>',
    "https://paypayfleamarket.yahoo.co.jp.evil.example/item/bad1",
]


@pytest.mark.parametrize("address", BAD_LISTING_ADDRESSES)
def test_rc34_c16_a_listing_address_that_fails_the_rules_never_appears(served, address):
    served.store(row("bad1", url=address), row("good1"))
    for path in ("/", "/listings"):
        answer = served.get(path)
        assert answer.status == 200
        hrefs = [node.attrs.get("href") for node in answer.document.walk() if "href" in node.attrs]
        assert address not in hrefs and address not in answer.text
        assert "evil.example" not in " ".join(hrefs)
        assert AUCTION + "good1" in hrefs


@pytest.mark.parametrize(
    "address",
    [
        PHOTO.replace("https:", "http:"),
        PHOTO.replace("auc-pctr.c.yimg.jp", "auc-pctr.c.yimg.jp.evil.example"),
        PHOTO.replace("auc-pctr.c.yimg.jp", "evil.example"),
        PHOTO.replace("https://", "https://user@"),
        PHOTO.replace("auc-pctr.c.yimg.jp", "auc-pctr.c.yimg.jp:444"),
        PHOTO + "#frag",
        "data:image/png;base64,AAAA",
        "https://auc-pctr.c.yimg.jp/i/auctions.c.yimg.jp/noimage.png",
    ],
)
def test_rc34_c16_a_photo_address_that_fails_the_rules_never_appears(served, address):
    served.store(row("a1", image_url=address))
    answer = served.page()
    assert address not in answer.text
    assert answer.document.photos() == []
    assert "Photo unavailable" in by_id(answer.document, "a1").one("a", "photo").text


def test_rc34_c16_the_photo_address_goes_through_the_emails_rule(served):
    served.store(row("a1", image_url=PHOTO + "?pri=l&w=300&nf_src=sy&nf_path=images/na_170x170.png"))
    answer = served.page()
    (photo,) = answer.document.photos()
    assert photo.attrs["src"] == PHOTO + "?pri=l&w=300"
    assert "nf_src" not in answer.text


@pytest.mark.parametrize(
    "seller",
    ['bad"><script>', "bad/../x", "bad?x=1", "bad x", "bad#x", "ｆｕｌｌｗｉｄｔｈ", "badé"],
)
def test_rc34_c16_a_seller_id_with_other_characters_gives_no_link(served, seller):
    served.store(row("a1", seller_id=seller))
    answer = served.page()
    assert seller_link(by_id(answer.document, "a1")) is None
    assert SELLER_PAGE not in answer.text
    assert seller not in answer.text


def test_rc34_c16_the_address_checks_of_the_email_are_public_with_the_same_rules():
    from listing_images import safe_image_url, safe_listing_url

    assert safe_image_url(PHOTO + "?w=300&nf_st=200") == PHOTO + "?w=300"
    assert safe_listing_url(AUCTION + "a1") == AUCTION + "a1"
    assert safe_listing_url(FLEA + "z1") == FLEA + "z1"
    for bad in (None, 7, "", *BAD_LISTING_ADDRESSES):
        assert safe_listing_url(bad) is None, bad
        assert safe_image_url(bad) is None, bad


# ---------------------------------------------------------------- criterion 13 through the real daily job

from rc34_helpers import DAY1 as CHECK1, DAY2 as CHECK2, DAY3 as CHECK3, RICK, KAPITAL, UNDERCOVER  # noqa: E402
from rc34_helpers import default_pages, item, page_of, site  # noqa: E402,F401

CHECK4 = "2026-12-01"


@pytest.fixture
def daily(site, monkeypatch):
    with serving(monkeypatch, site.db, site.clock) as server:
        def labels():
            document = server.page().document
            return {
                name: boxes(by_id(document, name)) for name in auction_ids(document) if boxes(by_id(document, name))
            }

        site.labels = labels
        site.names = lambda: set(auction_ids(server.page().document))
        yield site


def rick(*extra, without=()):
    base = [item("r1", bids=5, price=23000), item("r2", bids=4, price=3000)]
    return page_of(*[record for record in base if record["auctionId"] not in without], *extra)


def test_rc34_c13_labels_last_until_the_next_check_that_works_and_a_retry_only_adds(daily):
    daily.check(CHECK1)
    assert daily.names() == {"r1", "r2", "k1", "k2", "u1", "u2"} and daily.labels() == {}

    # the second day: r3 is new; Kapital fails and its retry finds k3 that evening
    daily.clock.forward(days=1)
    daily.yahoo.pages[RICK] = rick(item("r3", bids=3))
    daily.yahoo.pages[KAPITAL] = RuntimeError("made-up outage")
    daily.check(CHECK2)
    assert daily.labels() == {"r3": ["new"]}

    daily.clock.forward(hours=1)
    daily.yahoo.pages[KAPITAL] = page_of(item("k1", bids=3), item("k2", bids=2), item("k3", bids=2))
    daily.retry(CHECK2)
    assert daily.labels() == {"r3": ["new"], "k3": ["new"]}

    # a day on which no brand can be checked changes no label
    daily.clock.forward(hours=23)
    pages = dict(daily.yahoo.pages)
    daily.yahoo.pages = {brand: RuntimeError("made-up outage") for brand in pages}
    daily.check(CHECK3)
    assert daily.labels() == {"r3": ["new"], "k3": ["new"]}

    # the next check that works takes the older labels away
    daily.clock.forward(days=1)
    daily.yahoo.pages = pages
    daily.check(CHECK4)
    assert daily.labels() == {}


def test_rc34_c13_a_partly_failed_check_counts_and_takes_older_labels_of_every_brand(daily):
    daily.check(CHECK1)
    daily.clock.forward(days=1)
    daily.yahoo.pages[KAPITAL] = page_of(item("k1", bids=3), item("k2", bids=2), item("k3", bids=2))
    daily.check(CHECK2)
    assert daily.labels() == {"k3": ["new"]}
    daily.clock.forward(days=1)
    daily.yahoo.pages[KAPITAL] = RuntimeError("made-up outage")
    daily.yahoo.pages[UNDERCOVER] = page_of(item("u1", bids=7), item("u2", bids=6), item("u3", bids=2))
    daily.check(CHECK3)
    assert daily.labels() == {"u3": ["new"]}
    assert "k3" in daily.names()


def test_rc34_c13_a_listing_that_returns_on_a_later_day_is_not_new(daily):
    daily.check(CHECK1)
    daily.clock.forward(days=1)
    daily.yahoo.pages[RICK] = rick(item("r3", bids=3))
    daily.check(CHECK2)
    assert daily.labels() == {"r3": ["new"]}
    daily.clock.forward(days=1)
    daily.yahoo.pages[RICK] = rick(item("r3", bids=0))  # read, and it no longer passes: it leaves
    daily.check(CHECK3)
    assert "r3" not in daily.names()
    daily.clock.forward(days=1)
    daily.yahoo.pages[RICK] = rick(item("r3", bids=3))
    daily.check(CHECK4)
    assert "r3" in daily.names() and daily.labels() == {}


def test_rc34_c14_a_check_that_does_not_find_a_listing_makes_it_uncertain_and_the_next_find_clears_it(daily):
    daily.check(CHECK1)
    daily.clock.forward(days=1)
    daily.yahoo.pages[RICK] = rick(without=("r2",))
    daily.check(CHECK2)
    assert daily.labels() == {"r2": ["uncertain"]}
    daily.clock.forward(days=1)
    daily.yahoo.pages[RICK] = default_pages()[RICK]
    daily.check(CHECK3)
    assert daily.labels() == {}


# ---------------------------------------------------------------- settled after the first tests were written


def test_rc34_a_listing_with_a_bad_address_is_shown_without_a_link(served):
    served.store(row("a1", price=500, url="https://example.com/jp/auction/a1"))
    (item,) = listings(served.page().document)
    assert price_of(item) == "¥500"
    assert item.one("a", "photo").attrs.get("href") is None


@pytest.mark.parametrize("changes", [{"url": FLEA + "z1"}, {"seller_id": "bad/id"}], ids=["flea-market", "bad-id"])
def test_rc34_a_seller_without_a_usable_link_or_rating_is_unknown(served, changes):
    served.store(row("z1", seller_rating=None, **changes))
    (item,) = listings(served.page().document)
    assert seller_link(item) is None
    assert squeezed(item).endswith("Sellerunknown")


def test_rc34_an_uncertain_box_goes_away_when_the_countdown_reaches_zero(served):
    served.store(row("a1", end=timedelta(seconds=2), missing=1))
    (before, _), (after, _) = run_script(served.page().text, steps=[{"advance": 2000}])
    assert boxes(by_id(before, "a1")) == ["uncertain"]
    assert boxes(by_id(after, "a1")) == []
    assert countdown(after, "a1") == "May have ended"


# ---------------------------------------------------------------- after the review


def test_rc34_the_server_itself_leaves_out_listings_that_ended_over_15_minutes_ago(served):
    served.store(row("gone", end=-timedelta(minutes=16)), row("just", end=-timedelta(minutes=14)), row("a1"))
    assert auction_ids(served.get("/listings").document) == ["just", "a1"]


def test_rc34_a_new_and_uncertain_listing_is_new_again_at_zero_as_after_a_reload(served):
    served.store(row("a1", end=timedelta(seconds=2), missing=1), first_added={"a1": DAY2})
    (before, _), (after, _) = run_script(served.page().text, steps=[{"advance": 2000}])
    assert boxes(by_id(before, "a1")) == ["uncertain"]
    served.clock.now = NOW + timedelta(seconds=2)
    for document in (after, served.page().document):
        assert boxes(by_id(document, "a1")) == ["new"]


def test_rc34_a_missing_listing_without_an_end_time_is_uncertain(served):
    served.store(row("a1", end=None, missing=1))
    assert boxes(by_id(served.page().document, "a1")) == ["uncertain"]


def test_rc34_a_photo_that_failed_before_the_script_ran_says_photo_unavailable(served):
    served.store(row("a1"))
    ((document, _),) = run_script(served.page().text, broken_images=True)
    assert by_id(document, "a1").one("a", "photo").text == "Photo unavailable"


def test_the_page_uses_supremes_font_and_only_the_countdown_keeps_yahoos():
    from watch import website

    rules = css_rules(website.STYLE)
    font_of = lambda selector: next(rule for rule in rules[selector] if rule.startswith("font:"))
    assert font_of("body").startswith('font:12px/1.5 "Courier New",')
    assert font_of(".left").startswith('font:14px/1.5 "Hiragino Kaku Gothic ProN",')
    # a font of its own anywhere else would break "everything except the countdown"
    others = [s for s, found in rules.items() if s not in ("body", ".left", ".new") and any(f.startswith(("font:", "font-family:")) for f in found)]
    # RC-37a: the fields and the buttons of the login page and `log out` take the page's font too
    assert "select" in others and all(font_of(selector) == "font:inherit" for selector in others), others
