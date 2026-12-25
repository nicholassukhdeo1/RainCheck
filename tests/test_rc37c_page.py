"""
RC-37c1: the page's own script for a normal user. docs/specs/RC-37-login-and-clicks.md, criteria 33, 47, and 58,
and what RC-34 asks of the page, now with buttons in place of links.

The script runs in Node (tests/rc34b_dom.js) with a fake clock; its requests go to the test server. A click on a
button is recorded and leads nowhere, so the test itself sends what the new tab would send.
"""
import sys
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest

from rc34_helpers import DAY1
from rc34b_helpers import NOW, served  # noqa: F401  (served is a fixture)
from rc34c_helpers import *  # noqa: F401,F403
from rc34d_helpers import HIGHEST, LOWEST, choose, moments
from rc37a_helpers import execute
from rc37c_helpers import (
    NO_CLICKS_LINE, NORMAL_TOKEN, UNWATCHED, Thing, buttons, entries, entry, hover_title, make_user,
    open_, opened_lines, put, ref, seller_text, spent, stamp, things,
)

HOME = "http://127.0.0.1:8734/"
SOON = "2026-11-29T22:00:00+09:00"


@pytest.fixture
def user(served, monkeypatch):
    # no test here is about an update; if one were started, it would do nothing
    monkeypatch.setattr(served.module, "UPDATE_COMMAND", [sys.executable, "-c", "pass"])
    return make_user(served.db)


@pytest.fixture
def browser(served, user):
    opened = []

    def open_tab(cookie=NORMAL_TOKEN):
        opened.append(Tab(served.port, now=NOW, cookie=cookie))
        return opened[-1]

    yield open_tab
    for tab in opened:
        tab.close()


def asked_status(tab):
    return sum(urlsplit(request["url"]).path == "/status" for request in tab.requests)


def click(tab, thing, what="photo"):
    tab._send({"click": {"name": what, "value": ref(thing.auction_id)}})


def says_no_clicks(document):
    found = [p for p in document.all("p") if p.text == NO_CLICKS_LINE]
    if found:
        (line,) = found
        order = list(document.walk())
        assert order.index(line) < order.index(entries(document)[0]), "the line is above the listings"
    return bool(found)


def assert_opened(tab, thing):
    found = entry(tab.document, thing)
    assert len(opened_lines(found)) == 1
    assert seller_text(found).startswith(thing.name + "(")
    assert hover_title(found) == (thing.title, thing.title)


def assert_closed(tab, thing):
    found = entry(tab.document, thing)
    assert opened_lines(found) == []
    assert seller_text(found).startswith(thing.masked + "(")
    short = found.one("p", "title").text
    assert hover_title(found) == (short, short)


# ---------------------------------------------------------------- opening, without a reload


@pytest.mark.parametrize("what", ["photo", "seller"])
def test_rc37c_c58_a_button_sends_the_form_to_a_new_tab(served, browser, what):
    listed = things(2)
    put(served, *listed)
    tab = browser()
    click(tab, listed[1], what)
    (sent,) = tab.navigations
    assert (sent["url"], sent["how"], sent["target"]) == (HOME + "open", "form", "_blank")
    assert parse_qs(sent["body"]) == {what: [ref(listed[1].auction_id)]}
    assert tab.errors == []


@pytest.mark.parametrize("what", ["photo", "seller"])
def test_rc37c_c58_name_and_title_appear_a_second_after_an_opening(served, browser, what):
    one, same_seller = Thing(1), Thing(2)
    same_seller = Thing(2, seller_id=one.seller_id, name=one.name)
    other = Thing(3)
    put(served, one, same_seller, other)
    tab = browser()
    assert_closed(tab, one)
    before = asked_status(tab)
    click(tab, one, what)
    spent(served, one, what)
    tab.advance(800)
    assert asked_status(tab) == before, "it asked before the click could have been spent"
    tab.advance(700)
    assert asked_status(tab) == before + 1
    assert_opened(tab, one)
    assert_closed(tab, same_seller)
    assert_closed(tab, other)
    assert not says_no_clicks(tab.document)
    # the one POST is the price update that loading the page asks for
    assert [urlsplit(r["url"]).path for r in tab.methods("POST")] == ["/update"]
    assert tab.errors == []


def test_rc37c_c58_an_opening_that_the_page_did_not_see_appears_within_a_minute(served, browser):
    one, other = Thing(1), Thing(2)
    put(served, one, other)
    tab = browser()
    spent(served, one)
    before = asked_status(tab)
    tab.advance(55_000)
    assert asked_status(tab) == before
    tab.advance(10_000)
    assert asked_status(tab) == before + 1
    assert_opened(tab, one)
    tab.advance(180_000)
    assert asked_status(tab) == before + 4
    assert_opened(tab, one)
    assert_closed(tab, other)


def test_rc37c_c58_showing_the_tab_again_asks_at_once(served, browser):
    one = Thing(1)
    put(served, one)
    tab = browser()
    spent(served, one)
    before = asked_status(tab)
    tab.come_back()
    assert asked_status(tab) > before
    assert_opened(tab, one)
    assert len(tab.methods("POST")) == 1, "showing the tab again asked for a price update"


def test_rc37c_c47_the_0_clicks_line_comes_and_goes_without_a_reload(served, browser, user):
    listed = things(4)
    put(served, *listed)
    tab = browser()
    for thing in listed[:3]:
        assert not says_no_clicks(tab.document)
        click(tab, thing)
        spent(served, thing)
        tab.advance(1500)
    assert says_no_clicks(tab.document)
    tab.advance(120_000)
    assert says_no_clicks(tab.document)
    execute(served.db, "UPDATE website_clicks SET returns_at = ? WHERE auction_id = ?",
            (stamp(NOW - timedelta(minutes=1)), listed[0].auction_id))
    tab.advance(61_000)
    assert not says_no_clicks(tab.document)
    assert opened_lines(entry(tab.document, listed[0])) == []
    assert_opened(tab, listed[1])
    assert tab.navigations and all(n["how"] == "form" for n in tab.navigations)
    assert tab.methods("RELOAD") == [] and tab.errors == []


def test_rc37c_c58_a_strangers_words_appear_as_words(served, browser):
    hostile = Thing(1, name='<img src=x onerror=alert(1)>', title='VISVIM "><img src=y> 秘密')
    nameless, unwatched = Thing(2, name=None), Thing(3, brand=UNWATCHED)
    put(served, hostile, nameless, unwatched)
    tab = browser()
    images = len(tab.document.all("img"))
    for thing in (hostile, nameless, unwatched):
        spent(served, thing)
    tab.advance(61_000)
    assert len(tab.document.all("img")) == images
    assert_opened(tab, hostile)
    for thing in (nameless, unwatched):
        assert len(opened_lines(entry(tab.document, thing))) == 1
    assert tab.errors == []


def test_rc37c_c33_the_admins_open_tab_asks_no_more_than_before(served, browser):
    listed = things(2)
    put(served, *listed)
    tab = browser(cookie=TOKEN)
    before = len(tab.requests)
    tab.advance(300_000)
    tab.come_back()
    assert len(tab.requests) == before
    assert opened_lines(tab.document) == [] and not says_no_clicks(tab.document)


# ---------------------------------------------------------------- the page's script with buttons


def test_rc37c_c56_the_menu_orders_a_normal_users_listings_and_log_out_stays_below(served, user):
    listed = things(4)
    put(served, *listed)
    html = served.get("/", cookie=NORMAL_TOKEN).text

    def prices(moment):
        return [found.one("p", "price").text for found in entries(moment.document)]

    last = {"click": {"name": "photo", "value": ref(listed[0].auction_id)}}
    start, highest, lowest, clicked = moments(html, choose(HIGHEST), choose(LOWEST), last)
    # the form still sends after the listings have been moved around
    assert [parse_qs(n["body"]) for n in clicked.navigations] == [{"photo": [ref(listed[0].auction_id)]}]
    wanted = [f"¥{thing.price:,}" for thing in listed]
    assert prices(start) == wanted and prices(lowest) == wanted and prices(highest) == wanted[::-1]
    for moment in (start, highest, lowest):
        order = list(moment.document.walk())
        (log_out,) = [f for f in moment.document.all("form") if f.attrs.get("action") == "/logout"]
        assert all(order.index(found) < order.index(log_out) for found in entries(moment.document))
        assert moment.errors == []
    broken = moments(html, broken_images=True)[0]
    assert broken.errors == [] and broken.document.all("img") == []
    assert all("Photo unavailable" in found.text and buttons(found, "photo") for found in entries(broken.document))


def test_rc37c_c56_a_price_update_keeps_a_normal_users_place_buttons_and_lines(web, tabs):
    from rc34c_helpers import RICK

    make_user(web.db)
    web.env.yahoo.pages[RICK] = page_of(
        item("r1", end="2026-11-30T10:00:00+09:00"), item("r2"), item("r3"),
    )
    assert web.env.check(DAY1) == 0
    web.env.clock.forward(hours=1)
    pages = pages_of_four()
    pages[RICK] = page_of(item("r1", bids=0), item("r2"), item("r3"), item("n1", end=SOON), item("n2", end=SOON))
    for name in ("r2", "r3", "k1"):
        answer = open_(web.port, "photo", ref(name))
        assert answer.status == 303
    child = web.child(pages, gated=True)
    tab = tabs(cookie=NORMAL_TOKEN)
    child.wait_at(1)
    tab.until(lambda t: t.bar is not None, "the bar")

    def order(t):
        return [button.attrs["value"] for button in buttons(t.document, "photo")]

    before = order(tab)
    target = before[3]
    tab.scroll_to(tab.tops[target] + tab.scroll + 100)
    assert tab.tops[target] == -100
    child.release()
    tab.until(lambda t: ref("n1") in order(t) and t.bar is None, "the update is shown")
    assert order(tab).index(target) != before.index(target), "nothing moved above it"
    assert tab.tops[target] == -100
    assert [p.text for p in tab.document.all("p")].count(NO_CLICKS_LINE) == 1
    assert len(opened_lines(tab.document)) == len({ref("r2"), ref("r3"), ref("k1")} & set(order(tab)))
    assert [a.attrs["href"] for a in tab.document.all("a") if "yahoo" in a.attrs.get("href", "")] == []
    tab._send({"click": {"name": "photo", "value": ref("n1")}})
    assert [parse_qs(n["body"]) for n in tab.navigations] == [{"photo": [ref("n1")]}]
    assert tab.errors == []


def test_rc37c_an_old_tab_stays_as_it_is_after_the_admin_logged_in_in_the_same_browser(served, user):
    """The admin's /status names no clicks, which must not read as 0 left."""
    one, two = things(2)
    put(served, one, two)
    spent(served, one)
    page = served.get("/", cookie=NORMAL_TOKEN).text
    tab = Tab(served.port, now=NOW, html=page)  # its requests carry the admin's session
    try:
        before = asked_status(tab)
        tab.advance(61000)
        assert asked_status(tab) > before
        assert_opened(tab, one)
        assert_closed(tab, two)
        assert not says_no_clicks(tab.document) and tab.errors == []
    finally:
        tab.close()
