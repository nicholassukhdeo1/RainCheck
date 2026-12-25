"""RC-37c2 with RC-37c1: the hand follows the real number of clicks. Criteria 33, 40, 47, and 48."""
from datetime import timedelta

from rc34_helpers import DAY1
from rc34b_helpers import NOW, served  # noqa: F401  (served is a fixture)
from rc34c_helpers import *  # noqa: F401,F403
from rc37a_helpers import execute
from rc37c_helpers import NORMAL_TOKEN, make_user, open_, put, ref, spent, stamp, things
from test_rc37c2_hand import NAMES, hands, shown_hand
from test_rc37c_page import browser, click, user  # noqa: F401  (browser and user are fixtures)


def test_rc37c2_c48_the_hand_drops_a_finger_a_second_after_each_opening(served, browser):
    listed = things(4)
    put(served, *listed)
    tab = browser()
    assert shown_hand(tab.document) == (NAMES[3], "/hand3.png")
    for left, thing in ((2, listed[0]), (1, listed[1]), (0, listed[2]), (0, listed[2])):
        click(tab, thing)
        spent(served, thing)
        tab.advance(1500)
        assert shown_hand(tab.document) == (NAMES[left], f"/hand{left}.png")
    assert tab.errors == []
    # a reload starts with the same number
    assert shown_hand(browser().document) == (NAMES[0], "/hand0.png")


def test_rc37c2_c48_the_hand_raises_a_finger_within_a_minute_after_a_click_came_back(served, browser):
    listed = things(2)
    put(served, *listed)
    for thing in listed:
        spent(served, thing)
    tab = browser()
    assert shown_hand(tab.document) == (NAMES[1], "/hand1.png")
    execute(
        served.db, "UPDATE website_clicks SET returns_at = ? WHERE auction_id = ?",
        (stamp(NOW - timedelta(minutes=1)), listed[0].auction_id),
    )
    tab.advance(61000)
    assert shown_hand(tab.document) == (NAMES[2], "/hand2.png")
    assert tab.errors == []


def test_rc37c2_c33_the_admin_and_the_sold_page_have_no_hand(served, user):
    put(served, *things(1))
    assert hands(served.get("/").document) == []
    assert hands(served.get("/sold", cookie=NORMAL_TOKEN).document) == []
    assert len(hands(served.get("/", cookie=NORMAL_TOKEN).document)) == 1


def test_rc37c2_c48_the_hand_is_right_at_the_end_of_a_price_update(web):
    make_user(web.db)
    assert web.env.check(DAY1) == 0
    web.env.clock.forward(hours=1)
    assert open_(web.port, "photo", ref("r1")).status == 303
    child = web.child(gated=True)
    tab = Tab(web.port, now=web.env.clock.now, cookie=NORMAL_TOKEN)
    try:
        child.wait_at(1)
        tab.until(lambda t: t.bar is not None, "the bar")
        assert shown_hand(tab.document) == (NAMES[2], "/hand2.png")
        assert open_(web.port, "photo", ref("k1")).status == 303
        child.release()
        tab.until(lambda t: t.bar is None, "the update is over")
        # long before the page's own question once a minute
        tab.advance(500)
        assert shown_hand(tab.document) == (NAMES[1], "/hand1.png")
        assert tab.errors == []
    finally:
        tab.close()
