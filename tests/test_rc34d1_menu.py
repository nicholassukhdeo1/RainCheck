"""RC-34d1 criteria 3, 5 to 10, 17, 38, and the edge cases: the bid line and the order menu.

The script runs in Node (tests/rc34b_dom.js) with a fake clock, a fake menu, and a fake localStorage.
"""
import base64
import hashlib
import json
import re
from datetime import timedelta
from types import SimpleNamespace

import pytest

from rc34_helpers import DAY1, FAR_END
from rc34b_helpers import (
    controls, logout_forms,  # noqa: F401
    DAY2, SELLER_ID, auction_ids, body_of, boxes, by_id, css_rules, listings, menu_parts, page_words, price_of,
    served, squeezed, style_of,
)
from rc34c_helpers import *  # noqa: F401,F403
from rc34d_helpers import (
    CHOICES, ENDING, FEWEST, HIGHEST, KEY, LOWEST, MOST, ORDERS, WANTED, choose, chosen, listing, mixed_rows,
    moments, order,
)

MINUTES = 60_000


def page(served, *stored, **options):
    served.store(*stored, **options)
    return served.page().text


def countdowns(moment):
    return {name: by_id(moment.document, name).one(cls="left").text
            for name in auction_ids(moment.document) if by_id(moment.document, name).all(cls="left")}


# ---------------------------------------------------------------- criterion 3


@pytest.mark.parametrize(
    "count, words", [(1, "1 bid"), (2, "2 bids"), (37, "37 bids"), (1204, "1,204 bids"), (None, "Bids unavailable")]
)
def test_rc34d_c3_a_listing_shows_its_bids_on_their_own_line_between_price_and_countdown(served, count, words):
    text = page(served, listing("a", 9000, count, 100))
    for document in (moments(text)[0].document, served.get("/listings").document):
        (item,) = listings(document)
        assert [line.text for line in item.all("p")][:2] == ["¥9,000", words]
        assert item.all("p")[2].classes == ["time"]


def test_rc34d_c3_a_listing_without_an_end_time_shows_its_bids_too(served):
    (item,) = listings(moments(page(served, listing("a", 9000, 7, None)))[0].document)
    assert squeezed(item) == "¥9,0007bidsEndtimeunavailableSeller99.8%"


def test_rc34d_c3_each_listing_carries_its_numbers_for_sorting(served):
    served.store(*mixed_rows())
    document = served.get("/listings").document
    items = {item.one("a", "photo").attrs["href"].rsplit("/", 1)[-1]: item for item in listings(document)}
    assert "".join(items) == ORDERS[ENDING]  # the server still sends them by ending soonest
    for stored in mixed_rows():
        attrs = items[stored["auction_id"]].attrs
        assert attrs["data-price"] == str(stored["price_yen"])
        assert attrs.get("data-bids") == (str(stored["bid_count"]) if "bid_count" in stored else None)
    for name, choice in (("data-ending", ENDING), ("data-wanted", WANTED)):
        assert "".join(sorted(items, key=lambda i: int(items[i].attrs[name]))) == ORDERS[choice], name


# ---------------------------------------------------------------- criterion 5


def test_rc34d_c5_the_page_has_one_menu_with_the_six_choices_and_no_other_form_control(served):
    first = moments(page(served, *mixed_rows()))[0]
    assert first.menus == [{"options": CHOICES, "chosen": ENDING}]
    assert len(first.document.all("select")) == 1
    for tag in ("input", "button", "form", "textarea", "datalist"):
        assert controls(first.document, tag) == [], tag
    assert len(logout_forms(first.document)) == 1  # RC-37a: and `log out`
    assert order(first) == ORDERS[ENDING]


def test_rc34d_c5_the_menu_is_named_order(served):
    document = moments(page(served, listing("a", 100, 1, 1)))[0].document
    (select,) = document.all("select")
    by_ids = {node.attrs["id"]: node for node in document.walk() if node.attrs.get("id")}
    names = [select.attrs.get("aria-label", "")]
    names += [by_ids[i].text for i in select.attrs.get("aria-labelledby", "").split() if i in by_ids]
    for label in menu_parts(document):
        if label.tag == "label":
            own = [c for c in label.children if isinstance(c, str)]
            names.append(" ".join(" ".join(own).split()))
    assert "order" in names  # lowercase since D124


def test_rc34d_c5_the_menu_is_above_everything_else_and_is_not_inside_a_div(served):
    served.store(listing("a", 100, 1, 1), listing("b", 100, 1, 2))
    document = served.page().document  # as served, so that the hidden line for an update is there too
    everything = list(body_of(document).walk())
    (select,) = document.all("select")
    at = everything.index(select)
    assert at < min(everything.index(item) for item in listings(document))
    (update,) = [node for node in document.all() if node.attrs.get("id") == "update"]
    assert at < everything.index(update)
    node = select.parent
    while node.tag != "body":
        assert node.tag != "div", "the script takes every div for a listing"
        node = node.parent


def test_rc34d_c5_the_menu_has_a_row_of_its_own_above_the_columns(served):
    """The body is a grid of 122 pixel columns; without this the menu would sit in the first listing's place."""
    text = page(served, listing("a", 100, 1, 1))
    document = moments(text)[0].document
    (select,) = document.all("select")
    node = select
    while node.parent.tag != "body":
        node = node.parent
    names = {node.tag, f"body>{node.tag}", *(f".{name}" for name in node.classes)}
    if node.attrs.get("id"):
        names |= {f"#{node.attrs['id']}", f"{node.tag}#{node.attrs['id']}"}
    declarations = set()
    for selector, found in css_rules(style_of(document)).items():
        if selector.replace(" ", "") in names:
            declarations |= found
    assert "grid-column:1/-1" in {d.replace(" ", "") for d in declarations}


def test_rc34d_c5_without_listings_the_menu_stays_above_no_open_listings(served):
    text = page(served)
    first = moments(text)[0]
    assert first.menus == [{"options": CHOICES, "chosen": ENDING}]
    everything = list(body_of(first.document).walk())
    (line,) = [node for node in first.document.all("p") if node.text == "No open listings."]
    assert everything.index(first.document.one("select")) < everything.index(line)
    assert page_words(first.document) == "Noopenlistings."
    assert served.get("/listings").document.all("select") == [], "an update must not bring a second menu"


# ---------------------------------------------------------------- criterion 6


@pytest.mark.parametrize("choice", CHOICES)
def test_rc34d_c6_each_choice_gives_its_order(served, choice):
    text = page(served, *mixed_rows())
    other = HIGHEST if choice == ENDING else ENDING
    last = moments(text, choose(other), choose(choice))[-1]
    assert (chosen(last), order(last)) == (choice, ORDERS[choice])
    assert last.errors == []


def test_rc34d_c6_one_order_after_another_on_the_same_page(served):
    text = page(served, *mixed_rows())
    choices = [MOST, FEWEST, LOWEST, WANTED, HIGHEST, ENDING, MOST]
    seen = moments(text, *map(choose, choices))[1:]
    assert [order(moment) for moment in seen] == [ORDERS[choice] for choice in choices]
    for moment in seen:
        assert moment.menus == [{"options": CHOICES, "chosen": chosen(moment)}]


@pytest.mark.parametrize("choice", [HIGHEST, LOWEST, MOST, FEWEST, WANTED])
def test_rc34d_c6_equal_listings_are_ordered_by_ending_soonest(served, choice):
    # stored and named against the order in which they end
    text = page(served, listing("a", 500, 4, 9), listing("b", 500, 4, 8), listing("c", 500, 4, None), listing("d", 500, 4, 1))
    assert order(moments(text, choose(choice))[-1]) == "dbac"


def test_rc34d_c6_a_count_of_zero_is_a_known_count(served):
    text = page(served, listing("a", 500, None, 1), listing("b", 500, 2, 2), listing("c", 500, 0, 3))
    fewest, most = moments(text, choose(FEWEST), choose(MOST))[1:]
    assert (order(fewest), order(most)) == ("cba", "bca")


@pytest.mark.parametrize("choice", CHOICES)
def test_rc34d_c6_choosing_goes_to_the_top_of_the_window(served, choice):
    text = page(served, *mixed_rows())
    other = HIGHEST if choice == ENDING else ENDING
    scrolled, last = moments(text, choose(other), {"scrollTo": 1500}, choose(choice))[-2:]
    assert scrolled.scrollY == 1500
    assert last.scrollY == 0


# ---------------------------------------------------------------- criterion 7


def test_rc34d_c7_choosing_an_order_sends_no_request(served):
    text = page(served, *mixed_rows())
    seen = moments(text, *map(choose, CHOICES + [ENDING, WANTED]), {"advance": 60 * MINUTES})
    loaded = seen[0].requests
    assert [r for r in loaded if r["method"] != "GET"] in ([], [{"url": "/update", "method": "POST"}])
    for moment in seen[1:]:
        assert moment.requests == loaded


def test_rc34d_c7_choosing_after_an_update_starts_nothing(web, tabs):
    assert web.env.check(DAY1) == 0
    web.env.clock.forward(hours=1)
    child = web.child()
    tab = tabs()
    child.wait_exited()
    tab.until(lambda t: t.bar is None and t.top == "", "the update ends")
    web.env.clock.forward(hours=2)  # another update would be allowed
    sent = list(tab.requests)
    for choice in CHOICES:
        tab.choose(choice)
    tab.advance(10 * MINUTES)
    assert tab.requests == sent
    assert len(child.lines("starts")) == 1


# ---------------------------------------------------------------- criterion 8


@pytest.mark.parametrize("choice", CHOICES)
def test_rc34d_c8_after_a_reload_the_last_choice_is_used(served, choice):
    text = page(served, *mixed_rows())
    other = HIGHEST if choice == ENDING else ENDING
    left = moments(text, choose(other), choose(choice))[-1].storage
    assert list(left) == [KEY], "only the name of the order is stored"
    for private in (SELLER_ID, "title ", "auctions.yahoo"):
        assert private not in json.dumps(left)
    again = moments(served.page().text, storage=left)[0]
    assert (chosen(again), order(again), again.errors) == (choice, ORDERS[choice], [])


def test_rc34d_c8_a_first_visit_stores_nothing_else_and_starts_with_ending_soonest(served):
    first = moments(page(served, *mixed_rows()))[0]
    assert set(first.storage) <= {KEY}
    assert (chosen(first), order(first), first.errors) == (ENDING, ORDERS[ENDING], [])


@pytest.mark.parametrize(
    "storage", ["blocked", "full", {KEY: "nonsense"}, {KEY: ""}, {KEY: "__proto__"}, {KEY: '"}]'}],
    ids=["blocked", "full", "nonsense", "empty", "proto", "quotes"],
)
def test_rc34d_c8_with_unusable_storage_the_page_works_and_starts_with_ending_soonest(served, storage):
    text = page(served, *mixed_rows())
    first, ticked, last = moments(text, {"advance": 2000}, choose(MOST), storage=storage)
    assert (chosen(first), order(first)) == (ENDING, ORDERS[ENDING])
    assert countdowns(ticked)["a"] != countdowns(first)["a"], "the countdowns run"
    assert (chosen(last), order(last)) == (MOST, ORDERS[MOST])
    assert first.errors == ticked.errors == last.errors == []


# ---------------------------------------------------------------- criterion 9 (in a live tab)


def ready(web, first=None):
    if first:
        web.env.yahoo.pages[RICK] = first
    assert web.env.check(DAY1) == 0
    web.env.yahoo.pages = pages_of_four()
    web.env.clock.forward(hours=1)


def updated(web, tabs, pages, choice, *, storage=None, scroll_at=None, meanwhile=None):
    """A tab with `choice`; then, if asked, scrolled so that `scroll_at` is 100 above the top; then the update."""
    child = web.child(pages, gated=True)
    tab = tabs(storage=storage)
    child.wait_at(1)
    tab.until(lambda t: t.bar is not None, "the bar")
    tab.choose(choice)
    if scroll_at:
        tab.scroll_to(tab.scroll + tab.tops[scroll_at] + 100)
        assert tab.tops[scroll_at] == -100
    before = auction_ids(tab.document)
    if meanwhile:
        meanwhile(tab)
    child.release()
    tab.until(lambda t: "n1" in auction_ids(t.document) and t.bar is None, "the update is shown")
    return tab, before


def new_pages():
    """r2 and k1 get new prices and bids, and n1 is new."""
    pages = pages_of_four()
    pages[RICK] = page_of(item("r1", bids=5, price=23000), item("r2", bids=60, price=50000), item("n1", bids=9, price=6000))
    pages[KAPITAL] = page_of(item("k1", bids=1, price=4000))
    return pages


AFTER = {
    ENDING: ["f1", "k1", "n1", "r1", "r2", "u1"],
    HIGHEST: ["r2", "r1", "u1", "n1", "f1", "k1"],
    LOWEST: ["k1", "f1", "n1", "u1", "r1", "r2"],
    MOST: ["r2", "n1", "u1", "r1", "f1", "k1"],
    FEWEST: ["k1", "f1", "r1", "u1", "n1", "r2"],
}


@pytest.mark.parametrize("choice", AFTER)
def test_rc34d_c9_after_an_update_the_order_and_menu_stay_and_new_listings_are_in_their_place(web, tabs, choice):
    ready(web)
    tab, _ = updated(web, tabs, new_pages(), choice)
    assert auction_ids(tab.document) == AFTER[choice]
    assert tab.menus == [{"options": CHOICES, "chosen": choice}]
    r2 = by_id(tab.document, "r2")
    lines = r2.all("p")  # RC-34e1: the title and the size stand above the price, so the bids are found from it
    assert lines[lines.index(r2.one("p", "price")) + 1].text == "60 bids"
    assert tab.scroll == 0, "a window that is not scrolled stays at the top"
    assert tab.errors == []
    assert tab.methods("RELOAD") == []


def test_rc34d_c9_after_an_update_most_wanted_is_worked_out_again(web, tabs):
    ready(web)
    tab, before = updated(web, tabs, new_pages(), WANTED)
    assert before == ["r1", "u1", "k1", "f1", "r2"]
    assert auction_ids(tab.document) == ["r2", "u1", "n1", "r1", "f1", "k1"]
    assert tab.menus == [{"options": CHOICES, "chosen": WANTED}]


@pytest.mark.parametrize("target", ["k1", "r2"])
def test_rc34d_c9_the_listing_at_the_top_of_a_scrolled_window_stays_where_it_is(web, tabs, target):
    ready(web)
    pages = new_pages()
    # under Highest price the target climbs to the first place, over everything that was above it
    pages[KAPITAL if target == "k1" else RICK] = (
        page_of(item("k1", price=90000)) if target == "k1"
        else page_of(item("r1", bids=5, price=23000), item("r2", price=90000), item("n1", price=6000))
    )
    if target == "k1":
        pages[RICK] = page_of(item("r1", price=23000), item("r2", price=3000), item("n1", price=6000))
    tab, before = updated(web, tabs, pages, HIGHEST, scroll_at=target)
    assert auction_ids(tab.document)[0] == target != before[0]
    assert tab.tops[target] == -100
    assert tab.menus == [{"options": CHOICES, "chosen": HIGHEST}]


@pytest.mark.parametrize("storage", ["blocked", "full"])
def test_rc34d_c9_the_chosen_order_survives_an_update_when_it_cannot_be_stored(web, tabs, storage):
    ready(web)
    tab, _ = updated(web, tabs, new_pages(), MOST, storage=storage)
    assert auction_ids(tab.document) == AFTER[MOST]
    assert tab.menus == [{"options": CHOICES, "chosen": MOST}]
    assert tab.errors == []


def test_rc34d_c9_a_tab_keeps_its_own_order_when_another_tab_picks_one(web, tabs):
    """The edge case "two open tabs": only a reload takes over what the other tab stored."""
    ready(web)
    # what another tab's choice leaves in the storage that both share
    theirs = moments(ask(web.port, "/").text, choose(FEWEST))[-1].storage
    tab, _ = updated(web, tabs, new_pages(), HIGHEST, meanwhile=lambda t: t.other_tab_stored(theirs))
    assert auction_ids(tab.document) == AFTER[HIGHEST]
    assert tab.menus == [{"options": CHOICES, "chosen": HIGHEST}]


# ---------------------------------------------------------------- criterion 10


def timed():
    """a ends in 2 seconds; its price and bids put it in the middle of most orders."""
    return [
        listing("a", 500, 5, 2 / 3600, missing=1), listing("b", 900, 9, 1),
        listing("c", 100, 1, 2), listing("d", 700, None, 3),
    ]


def test_rc34d_c10_the_timed_listings_are_in_these_orders(served):
    text = page(served, *timed(), first_added={"a": DAY2})
    seen = moments(text, *map(choose, CHOICES))[1:]
    assert [order(moment) for moment in seen] == ["bacd", "abcd", "bdac", "cadb", "bacd", "cabd"]


@pytest.mark.parametrize("choice", CHOICES)
def test_rc34d_c10_countdowns_endings_and_removal_work_in_every_order(served, choice):
    text = page(served, *timed(), first_added={"a": DAY2})
    stored = moments(text, choose(choice))[-1].storage
    loaded, ticked, ended, gone = moments(
        served.page().text,
        {"advance": 1000}, {"advance": 2000}, {"advance": 15 * MINUTES},
        storage=stored or {},
    )
    start = order(loaded)
    assert chosen(loaded) == choice
    assert countdowns(loaded)["b"] == "01:00:00" and countdowns(ticked)["b"] == "00:59:59"
    assert boxes(by_id(loaded.document, "a")) == ["uncertain"]
    assert countdowns(ended)["a"] == "May have ended"
    assert boxes(by_id(ended.document, "a")) == ["new"]
    assert order(ticked) == order(ended) == start, "nothing moves by itself"
    assert order(gone) == start.replace("a", ""), "the others keep their order"
    assert gone.errors == []


@pytest.mark.parametrize("choice", CHOICES)
def test_rc34d_c10_photo_unavailable_works_in_every_order(served, choice):
    text = page(served, *timed())
    before, after = moments(text, choose(choice), {"failImages": True})[-2:]
    assert len(after.document.all("img")) == 0
    assert all("Photo unavailable" in item.text for item in listings(after.document))
    assert order(after) == order(before)


@pytest.mark.parametrize("choice", CHOICES)
def test_rc34d_c10_when_the_last_listing_goes_the_page_says_so_under_the_menu(served, choice):
    text = page(served, listing("a", 500, 5, 1 / 3600), listing("b", 900, 9, 2 / 3600))
    last = moments(text, choose(choice), {"advance": 16 * MINUTES})[-1]
    assert listings(last.document) == []
    assert page_words(last.document) == "Noopenlistings."
    assert last.menus == [{"options": CHOICES, "chosen": choice}]
    everything = list(body_of(last.document).walk())
    (line,) = [node for node in last.document.all("p") if node.text == "No open listings."]
    assert everything.index(last.document.one("select")) < everything.index(line)


# ---------------------------------------------------------------- criterion 17


@pytest.mark.parametrize("choice", CHOICES)
def test_rc34d_c17_the_score_appears_nowhere_in_the_visible_text(served, choice):
    text = page(served, listing("x", 50000, 20, 1), listing("y", 90000, 5, 2), listing("z", 10000, 1, 3))
    last = moments(text, choose(choice))[-1]
    words = {
        "x": "¥50,00020bids01:00:00Seller99.8%",
        "y": "¥90,0005bids02:00:00Seller99.8%",
        "z": "¥10,0001bid03:00:00Seller99.8%",
    }
    assert page_words(last.document) == "".join(words[name] for name in order(last))


# ---------------------------------------------------------------- criterion 38

POLICY = (
    "default-src 'none'; style-src {style}; script-src {script}; img-src https://auc-pctr.c.yimg.jp 'self'; "
    "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
    # RC-37c: a normal user's form is answered by a redirect to Yahoo
    "form-action 'self' https://auctions.yahoo.co.jp https://paypayfleamarket.yahoo.co.jp"
)


def test_rc34d_c38_apart_from_the_two_hashes_the_security_policy_is_unchanged(served):
    from watch import hand

    def hashed(block):
        content = "".join(c for c in block.children if isinstance(c, str))
        return "'sha256-" + base64.b64encode(hashlib.sha256(content.encode("utf-8")).digest()).decode() + "'"

    served.store(*mixed_rows())
    answer = served.page()
    policy = answer.header("content-security-policy")
    # RC-35b: the sold page's two scripts, for failed photos and for its menu, are named too, in any order
    # RC-37b: the listings page has a second script, in its head, and the login page has one
    (style,) = answer.document.all("style")
    pages = (answer, served.get("/sold"), served.get("/", cookie=None))
    scripts = {hashed(script) for page in pages for script in page.document.all("script")}
    assert len(scripts) == 5
    scripts.add(hashed(SimpleNamespace(children=[hand.SCRIPT])))  # RC-37c2: only on a normal user's page
    (named,) = re.findall(r"script-src ([^;]+);", policy)
    assert sorted(named.split()) == sorted(scripts)
    # D137 added 'self' to img-src; the two sources may stand in either order
    policy = policy.replace("img-src 'self' https://auc-pctr.c.yimg.jp;", "img-src https://auc-pctr.c.yimg.jp 'self';")
    assert policy == POLICY.format(style=hashed(style), script=named)


def test_rc34d_c38_nothing_the_policy_would_block_is_on_the_page_in_any_order(served):
    """A style attribute or an inline handler is a violation; the browser check itself is the verifier's."""
    served.store(*mixed_rows())
    served_page = served.page()
    seen = moments(served_page.text, *map(choose, CHOICES))
    for document in [served_page.document] + [moment.document for moment in seen]:
        assert len(document.all("select")) == 1
        for node in document.walk():
            assert not [a for a in node.attrs if a == "style" or a.startswith("on")], (node.tag, node.attrs)
