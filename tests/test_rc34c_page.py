"""RC-34c: the page's own script during an update (docs/specs/RC-34-website.md, criteria 20, 24, and 30).

The script runs in Node with a fake clock and a fake one-column layout (each listing 400 high), and its
requests really reach the server, whose updates are child processes with a fake Yahoo.
"""
import time

import pytest

from rc34_helpers import DAY1
from rc34b_helpers import auction_ids, by_id, boxes, price_of, ask, spec_block, css_rules, style_of
from rc34c_helpers import *  # noqa: F401,F403

SOON = "2026-11-29T22:00:00+09:00"  # before FAR_END, so it sorts first


def ready(web, *, first=None):
    if first:
        web.env.yahoo.pages[RICK] = first
    assert web.env.check(DAY1) == 0
    web.env.yahoo.pages = pages_of_four()
    web.env.clock.forward(hours=1)


def shown_times(tab):
    return {name: by_id(tab.document, name).one(cls="left").text for name in auction_ids(tab.document)}


def test_rc34_c24_the_page_asks_once_per_load_shows_the_bar_and_moves_it_per_brand(web, tabs):
    ready(web)
    child = web.child(gated=True)
    tab = tabs()
    child.wait_at(1)
    tab.until(lambda t: t.top == RUNNING, RUNNING)
    assert auction_ids(tab.document), "the stored listings appear at once"
    assert tab.bar == (0, 4)
    order = list(tab.document.one("body").walk())
    bar_at = order.index(tab.document.one("progress"))
    assert bar_at < order.index(by_id(tab.document, "r1")), "the bar is above the listings"
    for done in (1, 2, 3):
        child.release(done)
        child.wait_at(done + 1)
        tab.until(lambda t: t.bar == (done, 4), f"the bar at {done}")
    child.release(4)
    tab.until(lambda t: t.bar is None and t.top == "", "the bar goes away")
    tab.advance(10_000)
    assert len(tab.methods("POST")) == 1
    assert tab.methods("RELOAD") == []
    assert len(child.lines("starts")) == 1


def test_rc34_c24_the_bar_has_the_specs_look(web, tabs):
    got = css_rules(style_of(parse(ask(web.port, "/").text)))
    wanted = css_rules(spec_block("css"))
    for selector in ("#update", "#update[hidden]", "progress"):
        assert wanted[selector] <= got.get(selector, set()), selector


def test_rc34_c24_a_second_tab_or_a_reload_joins_the_running_update(web, tabs):
    ready(web)
    child = web.child(gated=True)
    first = tabs()
    child.wait_at(1)
    child.release(1)
    child.wait_at(2)
    first.until(lambda t: t.bar == (1, 4), "one brand done")
    second = tabs()
    second.until(lambda t: t.bar == (1, 4) and t.top == RUNNING, "the same progress")
    child.release()
    for tab in (first, second):
        tab.until(lambda t: t.bar is None and t.top == "", "both end")
    assert len(child.lines("starts")) == 1


def test_rc34_c24_coming_back_to_an_open_tab_asks_for_no_update(web, tabs):
    ready(web)
    child = web.child()
    tab = tabs()
    child.wait_exited()
    tab.until(lambda t: t.bar is None, "the update ends")
    web.env.clock.forward(hours=2)  # an update would be allowed again
    child.write(now=web.env.clock.now.isoformat())
    tab.advance(60 * 60 * 1000)
    tab.come_back()
    assert len(tab.methods("POST")) == 1
    assert len(child.lines("starts")) == 1


@pytest.mark.parametrize(
    "headers, asks",
    [
        ([("Sec-Fetch-Site", "cross-site")], False),
        ([("Sec-Fetch-Site", "same-site")], False),  # another port of 127.0.0.1
        ([("Sec-Fetch-Site", "none")], True),  # typed or bookmarked
        ([("Sec-Fetch-Site", "same-origin")], True),  # a reload
        ([], True),  # a browser that does not say
    ],
    ids=["cross-site", "same-site", "bookmark", "reload", "no-header"],
)
def test_rc34_c20_a_visit_from_another_site_shows_the_page_and_asks_for_no_update(web, tabs, headers, asks):
    ready(web)
    child = web.child()
    tab = tabs(headers=headers)
    tab.advance(5000)
    assert auction_ids(tab.document)
    assert len(tab.methods("POST")) == (1 if asks else 0)
    if asks:
        child.wait_exited()
    else:
        time.sleep(0.3)
        assert child.lines("starts") == []
        assert tab.bar is None


def test_rc34_c30_after_the_update_prices_boxes_and_listings_change_without_a_reload(web, tabs):
    ready(web)
    pages = pages_of_four()
    pages[RICK] = page_of(item("r1", bids=5, price=31000), item("r9", bids=4, price=1234, end=SOON))  # r2 is gone
    pages[KAPITAL] = page_of(item("k1", bids=0))
    child = web.child(pages, gated=True)
    tab = tabs()
    child.wait_at(1)
    before = shown_times(tab)
    assert "r9" not in before and "k1" in before and price_of(by_id(tab.document, "r1")) == "¥23,000"
    child.release()
    tab.until(lambda t: "r9" in auction_ids(t.document), "the new listing")
    assert auction_ids(tab.document)[0] == "r9"
    assert "k1" not in auction_ids(tab.document)
    assert price_of(by_id(tab.document, "r1")) == "¥31,000"
    assert price_of(by_id(tab.document, "r9")) == "¥1,234"
    assert boxes(by_id(tab.document, "r2")) == ["uncertain"]
    assert tab.methods("RELOAD") == []
    assert tab.top == ""

    # the countdowns of the new and the kept listings still run
    one = shown_times(tab)
    assert all(one.values()), one
    tab.advance(3000)
    two = shown_times(tab)
    assert all(one[name] != two[name] for name in one), (one, two)
    # and the photo handling still works
    tab.fail_images()
    assert tab.document.all("img") == []
    assert all("Photo unavailable" in by_id(tab.document, name).text for name in auction_ids(tab.document))


def test_rc34_c30_the_listing_at_the_top_of_the_window_stays_where_it_is(web, tabs):
    ready(web, first=page_of(item("r1", end="2026-11-30T10:00:00+09:00"), item("r2"), item("r3")))
    pages = pages_of_four()
    # two new listings end before everything on the page, and the one that was first leaves
    pages[RICK] = page_of(
        item("r1", bids=0), item("r2"), item("r3"), item("n1", end=SOON), item("n2", end=SOON),
    )
    child = web.child(pages, gated=True)
    tab = tabs()
    child.wait_at(1)
    tab.until(lambda t: t.bar is not None, "the bar")
    order = auction_ids(tab.document)
    assert order[0] == "r1"
    target = order[3]
    tab.scroll_to(tab.tops[order[0]] + 3 * 400 + 100)  # 100 into the fourth listing, whatever is above
    tab.scroll_to(tab.scroll + tab.tops[target] + 100)
    assert tab.tops[target] == -100
    child.release()
    tab.until(lambda t: "n1" in auction_ids(t.document) and t.bar is None, "the update is shown")
    assert auction_ids(tab.document).index(target) != order.index(target), "nothing moved above it"
    assert tab.tops[target] == -100


def test_rc34_c30_an_update_that_changes_nothing_leaves_the_page_at_the_top(web, tabs):
    ready(web)
    child = web.child(gated=True)
    tab = tabs()
    child.wait_at(1)
    assert tab.scroll == 0
    child.release()
    tab.until(lambda t: t.bar is None and len(t.methods("GET")) > 0, "the update is over")
    assert tab.scroll == 0


def test_rc34_c30_a_window_that_is_not_scrolled_shows_new_listings_that_end_soonest(web, tabs):
    ready(web)
    pages = pages_of_four()
    pages[RICK] = page_of(item("r1"), item("r2"), item("r9", end=SOON))
    child = web.child(pages, gated=True)
    tab = tabs()
    child.wait_at(1)
    child.release()
    tab.until(lambda t: "r9" in auction_ids(t.document) and t.bar is None, "the new listing")
    assert auction_ids(tab.document)[0] == "r9"
    assert tab.scroll == 0


# ---------------------------------------------------------------- after the review: the server does not answer for a moment


def failing_at_first(monkeypatch, owner, name, times):
    real, calls = getattr(owner, name), []

    def call(*args, **kwargs):
        calls.append(name)
        if len(calls) <= times:
            raise OSError("made-up")
        return real(*args, **kwargs)

    monkeypatch.setattr(owner, name, call)
    return calls


def test_rc34_the_page_keeps_following_the_update_after_failed_answers(web, tabs, monkeypatch):
    ready(web)
    pages = pages_of_four()
    pages[RICK] = page_of(item("r1", price=31000), item("r2"))
    child = web.child(pages, gated=True)
    tab = tabs()
    child.wait_at(1)
    calls = failing_at_first(monkeypatch, web.server.updater, "status", 3)
    tab.until(lambda t: len(calls) > 3, "it asked again")
    assert tab.top == RUNNING
    child.release()
    tab.until(lambda t: price_of(by_id(t.document, "r1")) == "¥31,000" and t.bar is None, "the new price")


def test_rc34_the_page_asks_again_for_listings_that_could_not_be_read(web, tabs, monkeypatch):
    import db

    ready(web)
    pages = pages_of_four()
    pages[RICK] = page_of(item("r1", price=31000), item("r2"))
    child = web.child(pages, gated=True)
    tab = tabs()
    child.wait_at(1)
    calls = failing_at_first(monkeypatch, db, "get_website_rows", 3)
    child.release()
    tab.until(lambda t: len(calls) >= 1, "it asked for the listings")
    assert "could not be read" not in tab.top and auction_ids(tab.document)
    tab.until(lambda t: price_of(by_id(t.document, "r1")) == "¥31,000" and t.bar is None, "the new price")
    assert len(calls) == 4
