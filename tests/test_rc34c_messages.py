"""RC-34c: the line at the top of the page (docs/specs/RC-34-website.md, criterion 27).

Each situation is made by real checks and updates, then read from the page in a tab, loaded twice, and from
/status.  The server's own updates run in a child process with a fake Yahoo.
"""
import pytest
import requests

from rc34_helpers import DAY1, DAY2
from rc34c_helpers import *  # noqa: F401,F403


def says(web, tabs, text):
    """The page shows exactly this line, also after a reload, and /status agrees."""
    for _ in range(2):
        tab = tabs()
        assert (tab.top, tab.bar) == (text, None)
        assert finished(web.port)["message"] == text


def daily_check(web, *failed, failure=None):
    env = web.env
    for brand in failed:
        env.yahoo.pages[brand] = failure or requests.HTTPError("made-up")
    env.check(DAY1)
    write_stamp(env.state_dir, DAY1)
    write_stamp(env.state_dir, DAY1, "watch-retry")
    env.yahoo.pages = pages_of_four()


def failed_update(web, brand, failure):
    env = web.env
    daily_check(web)
    env.clock.forward(hours=1)
    env.yahoo.pages[brand] = failure
    update(env)
    env.yahoo.pages = pages_of_four()


def test_rc34_c27_less_than_30_minutes_after_a_read_the_page_shows_nothing(web, tabs):
    daily_check(web)
    web.env.clock.forward(minutes=29)
    says(web, tabs, "")
    assert web.child().lines("starts") == []


def test_rc34_c27_a_running_update_says_updating_prices_with_the_bar(web, tabs):
    daily_check(web)
    web.env.clock.forward(hours=1)
    child = web.child(gated=True)
    tab = tabs()
    child.wait_at(1)
    tab.until(lambda t: t.top == RUNNING, RUNNING)
    assert tab.bar is not None and tab.bar[0] == 0
    assert status(web.port)["message"] == RUNNING


@pytest.mark.parametrize(
    "brand, failure, text",
    [
        (RICK, requests.HTTPError("made-up"), NONE_DONE),
        (UNDERCOVER, requests.HTTPError("made-up"), SOME),
        (RICK, requests.ConnectionError("offline"), NO_CONNECTION),
    ],
    ids=["yahoo-before-any-brand", "yahoo-after-two", "no-connection"],
)
def test_rc34_c27_the_line_after_a_failed_update(web, tabs, brand, failure, text):
    failed_update(web, brand, failure)
    web.child()
    # 30 seconds later even a lost connection is still waiting, so opening the page starts nothing
    web.env.clock.forward(seconds=30)
    says(web, tabs, text)
    assert web.child().lines("starts") == []


@pytest.mark.parametrize(
    "failed, failure, text",
    [
        ((KAPITAL,), None, SOME),
        (FOUR, None, NONE_DONE),
        (FOUR, requests.ConnectionError("offline"), NONE_DONE),
    ],
    ids=["one-brand", "no-brand", "no-brand-offline"],
)
def test_rc34_c27_a_daily_check_with_a_failed_brand_sets_the_same_lines(web, tabs, failed, failure, text):
    web.env.clock.now = ny(11, 27, 8, 0)
    daily_check(web)  # a check that worked, so there are listings to show
    web.env.clock.now = ny(11, 28, 8, 0)
    daily_check(web, *failed, failure=failure)
    web.env.clock.forward(minutes=5)
    says(web, tabs, text)


@pytest.mark.parametrize("moment", [ny(11, 28, 18, 30), ny(11, 28, 21, 0)], ids=["18:30", "late-wake"])
@pytest.mark.parametrize("problem", [None, "some"], ids=["no-problem", "over-a-failure-line"])
def test_rc34_c27_from_1830_until_the_check_is_done_it_says_waiting(web, tabs, moment, problem):
    env = web.env
    env.clock.now = ny(11, 27, 19, 30)
    assert env.check("2026-11-27") == 0
    set_state(env, problem=problem)
    env.clock.now = moment
    says(web, tabs, WAITING)
    assert web.child().lines("requests") == []
    write_stamp(env.state_dir, DAY1)
    web.child()
    tab = tabs()
    tab.until(lambda t: t.top == (problem or "") or t.top == "", "the waiting line goes away")
    assert WAITING not in tab.top


def test_rc34_c27_waiting_also_while_a_retry_waits(web, tabs):
    env = web.env
    env.clock.now = ny(11, 28, 19, 5)
    env.yahoo.pages[KAPITAL] = requests.HTTPError("made-up")
    assert env.check(DAY1) == 3
    write_stamp(env.state_dir, DAY1)
    write_waiting(env.state_dir, DAY1, KAPITAL)
    env.clock.forward(hours=2)
    says(web, tabs, WAITING)
    write_stamp(env.state_dir, DAY1, "watch-retry")
    web.child()
    tabs().until(lambda t: t.top == "", "the update after the retry clears every line")


def test_rc34_c27_a_full_update_takes_the_failure_line_away_also_after_a_reload(web, tabs):
    failed_update(web, UNDERCOVER, requests.HTTPError("made-up"))
    web.env.clock.forward(hours=1)
    child = web.child(gated=True)
    tab = tabs()
    child.wait_at(1)
    tab.until(lambda t: t.top == RUNNING, "a new update after the hour")
    child.release()
    tab.until(lambda t: t.top == "" and t.bar is None, "nothing")
    says(web, tabs, "")
    assert len(child.lines("starts")) == 1


def test_rc34_c27_a_failure_line_stays_after_the_wait_until_an_update_works(web, tabs):
    failed_update(web, RICK, requests.HTTPError("made-up"))
    web.env.clock.forward(hours=1)
    pages = pages_of_four()
    pages[KAPITAL] = "http"
    web.child(pages)
    tab = tabs()
    tab.until(lambda t: t.top == SOME and t.bar is None, SOME)


def test_rc34_c27_a_daily_check_that_works_takes_the_failure_line_away(web, tabs):
    web.env.clock.now = ny(11, 27, 8, 0)
    failed_update(web, RICK, requests.ConnectionError("offline"))
    web.env.clock.now = ny(11, 28, 8, 0)
    daily_check(web)
    web.env.clock.forward(minutes=1)
    says(web, tabs, "")
