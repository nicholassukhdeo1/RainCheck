"""
RC-37b: the fades of docs/specs/RC-37-login-and-clicks.md, criteria 24 to 29 (and 56 for this piece).

The page's scripts run in Node (tests/rc34b_dom.js) with a fake clock. There, "seen" is how much of a part can be
seen, from 0 to 1, worked out from the page's own stylesheet and whatever the scripts change, so these tests do
not depend on how a fade is made. The login page talks to the real test server. The listings page is run as the
server sent it, and its photos arrive only when a test says so. Criterion 30 needs a real browser.
Every account, password, and auction is made up.
"""
import base64
import hashlib
import json
import shutil
import subprocess
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from rc34b_helpers import NOW, ROOT, TOKEN, row, served  # noqa: F401  (served is a fixture)
from rc34c_helpers import Tab
from rc37a_helpers import (
    EMAIL, PASSWORD, TOO_MANY_LINE, WRONG, WRONG_LINE, FakeScrypt, add_admin, execute, login, sessions_of,
)

NO_ANSWER_LINE = "no answer. try again."
HOME = "http://127.0.0.1:8734/"
# the sampling step, and so how exactly a time can be told
STEP = 20
RIGHT = {"email": EMAIL, "password": PASSWORD}
BAD = {"email": EMAIL, "password": WRONG}


@pytest.fixture
def site(served, monkeypatch):
    """The test server with one account and five listings; two of their photos are inside the 800px window."""
    FakeScrypt(monkeypatch)
    add_admin(monkeypatch)
    served.store(*[row(f"a{n}", title=f"made up jacket {n}") for n in range(1, 6)])
    return served


# ---------------------------------------------------------------- the two pages in Node


def browse(html, *steps, **given):
    """One moment after the page loaded, then one after each step, with the fades followed."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is not installed, so the page's script cannot be run")
    result = subprocess.run(
        [node, str(ROOT / "tests" / "rc34b_dom.js")],
        input=json.dumps({"html": html, "now": int(NOW.timestamp() * 1000), "steps": list(steps), "fade": True, **given}),
        capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, f"the page's script failed:\n{result.stderr}"
    return [SimpleNamespace(**moment) for moment in json.loads(result.stdout)]


def watch(html, until=2500, at=None, **given):
    """A moment every STEP ms until `until`. at: {time: step} is what happens then, such as a photo arriving."""
    at = at or {}
    assert all(time % STEP == 0 and time <= until for time in at), "a step would be lost"
    steps = [{"advance": STEP, **at.get(time, {})} for time in range(STEP, until + STEP, STEP)]
    return browse(html, *steps, **given)


def at_time(moments, time):
    return next(moment for moment in moments if moment.t >= time)


def white(moment):
    return moment.seen["most"] == 0


def parts(moment):
    """The listings' photos, the order menu, and `log out`."""
    found = moment.seen["listings"] + moment.seen["menu"] + moment.seen["logout"]
    assert moment.seen["menu"] and moment.seen["logout"], "the page lost its menu or its log out"
    return found


def all_shown(moment):
    return set(parts(moment)) == {1}


def began(moments):
    """When the listings were first to be seen at all."""
    shown = [moment.t for moment in moments if not white(moment)]
    assert shown, "the screen stayed white"
    return shown[0]


def shown_at_once(moments):
    return all(all_shown(moment) for moment in moments)


def assert_fades_in(moments, start):
    """Over 1.2 s from start: partly there half way, not yet whole near the end, whole after it."""
    assert all(0 < part < 1 for part in parts(at_time(moments, start + 600)))
    assert all(part < 1 for part in parts(at_time(moments, start + 1080)))
    assert all_shown(at_time(moments, start + 1260))
    assert all_shown(moments[-1])
    levels = [moment.seen["most"] for moment in moments]
    assert levels == sorted(levels), "the screen went back towards white"


class LoginTab(Tab):
    """The login page in a tab of a browser that holds no cookie; its requests go to the test server."""

    def __init__(self, site, *, session=None, **given):
        page = site.get("/", cookie=None)
        assert page.status == 200
        super().__init__(
            site.port, now=NOW, cookie=None, html=page.text, fade=True,
            session={} if session is None else session, **given,
        )

    def log_in(self, typed=RIGHT):
        self._send({"type": typed})
        self._send({"press": True})
        return self

    def wait(self, until):
        """The moments from now, every STEP ms."""
        moments = [self.moment]
        for _ in range(until // STEP):
            self._send({"advance": STEP})
            moments.append(self.moment)
        return moments

    @property
    def seen(self):
        return self.moment["seen"]


@pytest.fixture
def tabs():
    opened = []

    def open_tab(site, **given):
        opened.append(LoginTab(site, **given))
        return opened[-1]

    yield open_tab
    for tab in opened:
        tab.close()


def left_for_home(navigations):
    assert [(n["url"], n["how"]) for n in navigations] == [(HOME, "replace")], navigations


def paths(requests):
    return [(request["method"], urlsplit(request["url"]).path) for request in requests]


@pytest.fixture
def note(site, tabs):
    """What a login leaves in the tab for the listings page that follows it."""
    tab = tabs(site)
    tab.log_in()
    tab.wait(1000)
    left_for_home(tab.navigations)
    return tab.moment["session"]


def listings_page(site):
    return site.page().text


# ---------------------------------------------------------------- criterion 24: the fields fade out, then `/`


def test_rc37b_c24_the_login_page_itself_does_not_fade_in_and_asks_for_nothing(site, tabs):
    tab = tabs(site)
    assert tab.seen["fields"] == {"email": 1, "password": 1}
    for moment in tab.wait(1000):
        assert moment["seen"]["fields"] == {"email": 1, "password": 1}
    assert tab.requests == [] and tab.navigations == []


def test_rc37b_c24_after_a_correct_login_the_fields_fade_out_and_then_the_page_is_replaced(site, tabs):
    tab = tabs(site)
    tab.log_in()
    assert paths(tab.requests) == [("POST", "/login")], "the script sends the form itself, and follows nothing"
    assert len(sessions_of(site.db)) == 1
    assert tab.moment["cookie"]
    moments = tab.wait(1200)
    start = moments[0]["t"]
    level = {moment["t"] - start: moment["seen"]["fields"] for moment in moments}
    for name in ("email", "password"):
        assert 0 < level[300][name] < 1, f"{name} is not fading half way"
        assert level[540][name] < level[300][name]
    left = next(moment for moment in moments if moment["navigations"])
    assert 560 <= left["t"] - start <= 700, "the page is left when the 0.6 s fade is over"
    assert left["seen"]["most"] == 0, "the screen is white when the page is left"
    assert moments[-1]["seen"]["most"] == 0
    left_for_home(tab.navigations)
    assert paths(tab.requests) == [("POST", "/login")]


def test_rc37b_c24_nothing_that_was_typed_and_no_token_is_kept_in_the_tab(site, tabs):
    tab = tabs(site)
    tab.log_in()
    tab.wait(1000)
    left_for_home(tab.navigations)
    kept = json.dumps([tab.moment["session"], tab.storage, tab.navigations, tab.errors])
    for private in (EMAIL, PASSWORD, tab.moment["cookie"], TOKEN):
        assert private not in kept


# ---------------------------------------------------------------- criterion 25: white, then the listings


def test_rc37b_c25_after_a_login_the_listings_page_is_white_before_anything_is_drawn(site, note):
    first = browse(listings_page(site), session=note)[0]
    assert white(first) and set(parts(first)) == {0}
    assert len(first.seen["listings"]) == 5


def test_rc37b_c25_with_every_photo_there_it_stays_white_for_0_4_s_and_fades_in_over_1_2_s(site, note):
    moments = watch(listings_page(site), session=note, cachedImages=True)
    start = began(moments)
    assert 400 <= start <= 520, start
    assert_fades_in(moments, start)


def test_rc37b_c25_photos_that_arrive_early_do_not_shorten_the_0_4_s(site, note):
    moments = watch(listings_page(site), session=note, at={100: {"load": [0, 1, 2, 3, 4]}})
    assert 400 <= began(moments) <= 520


@pytest.mark.parametrize("first, last", [(0, 1), (1, 0)])
def test_rc37b_c25_it_waits_for_every_photo_in_the_window_and_for_no_other(site, note, first, last):
    page = listings_page(site)
    moments = watch(page, until=3000, session=note, at={600: {"load": [first]}, 1500: {"load": [last]}})
    assert [top < 800 for _, top in moments[0].tops] == [True, True, False, False, False]
    start = began(moments)
    # the photos below the window never arrive
    assert 1500 <= start <= 1600, start
    assert_fades_in(moments, start)


def test_rc37b_c25_a_photo_that_failed_counts_as_done(site, note):
    moments = watch(listings_page(site), session=note, at={600: {"load": [0]}, 1400: {"fail": [1]}})
    assert 1400 <= began(moments) <= 1500
    assert moments[-1].seen["most"] > 0


def test_rc37b_c25_photos_that_had_already_failed_do_not_hold_it(site, note):
    moments = watch(listings_page(site), session=note, brokenImages=True)
    start = began(moments)
    assert 400 <= start <= 520, start
    assert_fades_in(moments, start)


def test_rc37b_c25_a_page_without_listings_fades_in_too(site, note):
    execute(site.db, "DELETE FROM website_listings WHERE auction_id LIKE ?", ("a%",))
    moments = watch(listings_page(site), session=note)
    assert white(moments[0]) and moments[0].seen["listings"] == []
    assert 400 <= began(moments) <= 520
    assert moments[-1].seen["logout"] == [1]


# ---------------------------------------------------------------- criterion 26: never white for more than 3 s


def test_rc37b_c26_a_photo_that_never_answers_holds_it_for_3_s_and_no_longer(site, note):
    moments = watch(listings_page(site), until=4500, session=note, at={600: {"load": [0]}})
    start = began(moments)
    assert 2900 <= start <= 3040, start
    assert_fades_in(moments, start)


@pytest.mark.parametrize("cached", [False, True])
def test_rc37b_c26_the_listings_appear_also_when_the_pages_main_script_fails(site, note, cached):
    moments = watch(listings_page(site), until=4500, session=note, brokenScripts=True, cachedImages=cached)
    assert moments[0].errors, "the main script was not made to fail"
    assert white(moments[0])
    start = began(moments)
    assert 400 <= start <= 3040, start
    assert_fades_in(moments, start)


# ---------------------------------------------------------------- criterion 27: a wrong login fades nothing


def assert_refused(tab, line):
    moments = tab.wait(1500)
    for moment in moments:
        assert moment["seen"]["fields"] == {"email": 1, "password": 1}, "a refused login faded"
        assert moment["navigations"] == []
    assert tab.seen["lines"] == [[line, 1]]
    assert tab.seen["values"] == {"email": "", "password": ""}
    assert "RELOAD" not in [request["method"] for request in tab.requests]
    assert not tab.moment["cookie"]


def assert_logs_in(tab):
    tab.log_in()
    tab.wait(1000)
    left_for_home(tab.navigations)


@pytest.mark.parametrize("typed", [BAD, {"email": "nobody@example.com", "password": PASSWORD}])
def test_rc37b_c27_a_wrong_login_shows_its_line_and_the_next_correct_one_works(site, tabs, typed):
    tab = tabs(site)
    tab.log_in(typed)
    assert_refused(tab, WRONG_LINE)
    assert paths(tab.requests) == [("POST", "/login")]
    # a second refusal still shows one line
    tab.log_in(typed)
    assert_refused(tab, WRONG_LINE)
    assert_logs_in(tab)


def test_rc37b_c27_too_many_tries_shows_its_line_without_a_fade(site, tabs):
    for _ in range(30):
        if login(site.port, password=WRONG).status == 429:
            break
    else:
        pytest.fail("the server never said there were too many tries")
    tab = tabs(site)
    tab.log_in(BAD)
    assert_refused(tab, TOO_MANY_LINE)


def test_rc37b_c27_without_an_answer_the_line_says_so_and_the_next_login_works(site, tabs):
    tab = tabs(site)
    tab.log_in(BAD)
    assert_refused(tab, WRONG_LINE)
    tab._send({"offline": True})
    tab.log_in()
    assert_refused(tab, NO_ANSWER_LINE)
    tab._send({"offline": False})
    assert_logs_in(tab)


def test_rc37b_c27_a_refused_login_leaves_nothing_that_would_fade_the_next_page(site, tabs):
    tab = tabs(site)
    tab.log_in(BAD)
    tab.wait(1000)
    assert shown_at_once(watch(listings_page(site), session=tab.moment["session"]))


# ---------------------------------------------------------------- criterion 28: only a login fades


def test_rc37b_c28_an_ordinary_open_or_a_new_tab_shows_the_listings_at_once(site, tabs):
    tab = tabs(site)
    tab.log_in()
    tab.wait(1000)
    # a new tab has its own empty sessionStorage and the same localStorage
    assert shown_at_once(watch(listings_page(site), session={}, storage=tab.storage))


def test_rc37b_c28_a_reload_after_the_fade_shows_the_listings_at_once(site, note):
    page = listings_page(site)
    after = watch(page, session=note, cachedImages=True)
    assert white(after[0])
    assert shown_at_once(watch(page, session=after[-1].session))


def test_rc37b_c28_a_reload_while_the_screen_is_still_white_does_not_fade_again(site, note):
    page = listings_page(site)
    left_at_once = browse(page, session=note)[0]
    assert white(left_at_once)
    assert shown_at_once(watch(page, session=left_at_once.session))


def test_rc37b_c28_open_on_the_sold_page_and_coming_back_show_the_listings_at_once(site, note):
    page = listings_page(site)
    after = watch(page, session=note, cachedImages=True, at={2200: {"back": True}})
    assert all_shown(after[-1]), "showing the page again hid it"
    sold = site.get("/sold")
    assert sold.status == 200
    there = browse(sold.text, session=after[-1].session)[0]
    assert there.seen["most"] == 1
    assert shown_at_once(watch(page, session=there.session))


# ---------------------------------------------------------------- criterion 29: without script, storage, or motion


def test_rc37b_c29_without_javascript_the_form_goes_as_before_and_the_listings_show_at_once(site):
    steps = ({"type": RIGHT}, {"press": True})
    after = browse(site.get("/", cookie=None).text, *steps, noScripts=True)[-1]
    assert after.seen["fields"] == {"email": 1, "password": 1}
    ((sent),) = after.navigations
    assert (sent["url"], sent["how"]) == (HOME + "login", "form")
    assert parse_qs(sent["body"]) == {"email": [EMAIL], "password": [PASSWORD]}
    assert shown_at_once(watch(listings_page(site), noScripts=True))


def test_rc37b_c29_with_blocked_storage_the_login_works_and_the_listings_show_at_once(site, tabs):
    tab = tabs(site, session="blocked")
    tab.log_in()
    tab.wait(1000)
    left_for_home(tab.navigations)
    assert tab.moment["cookie"]
    moments = watch(listings_page(site), session="blocked", storage="blocked")
    assert shown_at_once(moments) and moments[-1].errors == []


def test_rc37b_c29_with_reduced_motion_the_login_works_and_nothing_fades(site, tabs):
    tab = tabs(site, reducedMotion=True)
    tab.log_in()
    moments = tab.wait(1000)
    assert next(m["t"] - moments[0]["t"] for m in moments if m["navigations"]) <= STEP, "it did not leave at once"
    for moment in moments:
        for level in moment["seen"]["fields"].values():
            assert level in (0, 1), "a field faded"
    left_for_home(tab.navigations)
    assert shown_at_once(watch(listings_page(site), session=tab.moment["session"], reducedMotion=True))


def test_rc37b_c29_reduced_motion_turned_on_after_the_login_still_means_no_fade(site, note):
    assert shown_at_once(watch(listings_page(site), session=note, reducedMotion=True))


# ---------------------------------------------------------------- criterion 56: how the scripts are sent


def scripts_of(answer):
    return ["".join(node.children) for node in answer.document.all("script")]


def test_rc37b_c56_a_script_in_the_head_runs_before_the_page_is_drawn(site):
    for answer in (site.page(), site.get("/", cookie=TOKEN)):
        (early,) = answer.document.one("head").all("script")
        assert not {"src", "defer", "async"} & set(early.attrs) and early.attrs.get("type") != "module"


def test_rc37b_c56_the_security_policy_names_the_two_new_scripts_and_still_nothing_else(site):
    from watch import hand, website

    def hashed(text):
        return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode("ascii") + "'"

    outside, listings, sold = site.get("/", cookie=None), site.page(), site.get("/sold")
    (at_login,) = scripts_of(outside)
    (early,) = ["".join(node.children) for node in listings.document.one("head").all("script")]
    assert early != at_login and website.SCRIPT in scripts_of(listings)
    every = {hashed(text) for answer in (outside, listings, sold) for text in scripts_of(answer)}
    assert len(every) == 5
    every.add(hashed(hand.SCRIPT))  # RC-37c2: only on a normal user's page
    for answer in (outside, listings, sold, login(site.port, password=WRONG), login(site.port)):
        policy = dict(part.strip().split(" ", 1) for part in answer.header("content-security-policy").split(";"))
        assert sorted(policy["script-src"].split()) == sorted(every)
        # RC-37c added Yahoo's two hosts, where a normal user's form is redirected
        assert policy["connect-src"] == "'self'"
        assert policy["form-action"] == "'self' https://auctions.yahoo.co.jp https://paypayfleamarket.yahoo.co.jp"


# ---------------------------------------------------------------- added after the review


def posts(tab):
    return paths(tab.requests).count(("POST", "/login"))


def advance(tab, milliseconds):
    tab._send({"advance": milliseconds})
    return tab


def assert_ready(tab, line):
    """The fields can be seen and are empty, the line says `line`, or there is none when it is None."""
    assert tab.seen["fields"] == {"email": 1, "password": 1}
    assert tab.seen["values"] == {"email": "", "password": ""}
    assert tab.seen["lines"] == ([] if line is None else [[line, 1]])


def test_rc37b_c24_a_second_submit_while_the_first_is_awaited_sends_nothing(site, tabs):
    tab = tabs(site)
    tab._send({"hold": True})
    tab._send({"type": RIGHT})
    tab._send({"press": 2})
    tab._send({"press": True})
    assert posts(tab) == 1 and tab.navigations == []
    tab._send({"answer": True})
    advance(tab, 1000)
    left_for_home(tab.navigations)
    assert posts(tab) == 1 and len(sessions_of(site.db)) == 1


@pytest.mark.parametrize("reduced", [False, True])
def test_rc37b_c24_a_second_submit_after_the_answer_and_before_the_page_is_left_sends_nothing(site, tabs, reduced):
    tab = tabs(site, reducedMotion=reduced)
    tab.log_in()
    for _ in range(3):
        advance(tab, 100)
        tab._send({"type": RIGHT})
        tab._send({"press": True})
    advance(tab, 1000)
    assert posts(tab) == 1 and len(sessions_of(site.db)) == 1
    left_for_home(tab.navigations)


def test_rc37b_c28_coming_back_from_the_page_cache_shows_empty_fields_that_can_be_sent_again(site, tabs):
    tab = tabs(site)
    tab.log_in()
    advance(tab, 1000)
    left_for_home(tab.navigations)
    tab._send({"back": True})
    assert_ready(tab, None)
    # nothing that was waiting for the listings to load may speak up on the page that came back
    advance(tab, 11000)
    assert_ready(tab, None)
    tab.log_in()
    assert posts(tab) == 2, "the form could not be sent again"
    advance(tab, 1000)
    assert [(n["url"], n["how"]) for n in tab.navigations] == [(HOME, "replace")] * 2


def test_rc37b_c27_a_login_without_an_answer_is_given_up_after_20_s(site, tabs):
    tab = tabs(site)
    tab._send({"hold": True})
    tab.log_in()
    advance(tab, 19500)
    assert tab.seen["lines"] == [] and posts(tab) == 1, "it was given up too early"
    assert tab.seen["fields"] == {"email": 1, "password": 1}
    advance(tab, 1000)
    assert_ready(tab, NO_ANSWER_LINE)
    assert tab.navigations == []
    tab._send({"hold": False})
    assert_logs_in(tab)
    assert posts(tab) == 2


def assert_no_answer_then_works(tab):
    advance(tab, 1000)
    assert_ready(tab, NO_ANSWER_LINE)
    assert tab.navigations == []
    assert_logs_in(tab)


def test_rc37b_c27_a_503_shows_no_answer(site, tabs):
    tab = tabs(site)
    away = site.db.with_suffix(".away")
    site.db.rename(away)
    try:
        assert login(site.port).status == 503
        tab.log_in()
        advance(tab, 1000)
    finally:
        away.replace(site.db)
    assert_no_answer_then_works(tab)


# the second is shaped like the server's own error page, which has lines of its own
@pytest.mark.parametrize("body", ["", "<!doctype html><html><body><h1>Error</h1><p>Error code: 500</p></body></html>"])
def test_rc37b_c27_a_500_shows_no_answer_and_never_an_empty_line(site, tabs, body):
    tab = tabs(site)
    tab._send({"instead": {"status": 500, "body": body}})
    tab.log_in()
    assert_no_answer_then_works(tab)


@pytest.mark.parametrize("reduced", [False, True])
def test_rc37b_c26_if_the_listings_have_not_come_10_s_after_the_fade_the_fields_come_back(site, tabs, reduced):
    tab = tabs(site, reducedMotion=reduced)
    tab.log_in()
    if not reduced:
        advance(tab, 300)
        assert tab.seen["values"] == RIGHT, "the words are gone before they have faded out"
    for _ in range(100):
        if tab.navigations:
            break
        advance(tab, STEP)
    left_for_home(tab.navigations)
    assert tab.seen["values"] == {"email": "", "password": ""}, "the form is emptied when the fade is over"
    note = tab.moment["session"]
    assert note
    advance(tab, 9500)
    assert tab.seen["lines"] == [] and tab.moment["session"] == note, "given up too early"
    assert set(tab.seen["fields"].values()) == ({1} if reduced else {0})
    advance(tab, 1000)
    assert_ready(tab, NO_ANSWER_LINE)
    assert tab.moment["session"] == {}, "the next page opened in this tab would fade"
    tab.log_in()
    advance(tab, 1000)
    assert posts(tab) == 2
    assert [(n["url"], n["how"]) for n in tab.navigations] == [(HOME, "replace")] * 2


# ---------------------------------------------------------------- the line is read out


def alerts(document):
    return [node.text for node in document.walk() if node.attrs.get("role") == "alert"]


def test_rc37b_c27_the_servers_line_is_an_alert_and_a_page_without_a_line_has_none(site):
    assert alerts(site.get("/", cookie=None).document) == []
    refused = login(site.port, password=WRONG)
    assert refused.status == 401 and alerts(refused.document) == [WRONG_LINE]
    for _ in range(30):
        refused = login(site.port, password=WRONG)
        if refused.status == 429:
            break
    assert refused.status == 429 and alerts(refused.document) == [TOO_MANY_LINE]


@pytest.mark.parametrize("how, line", [({"offline": True}, NO_ANSWER_LINE), ({}, WRONG_LINE)])
def test_rc37b_c27_the_scripts_line_is_an_alert(site, tabs, how, line):
    tab = tabs(site)
    assert alerts(tab.document) == []
    tab._send(how)
    tab.log_in(BAD)
    advance(tab, 500)
    assert alerts(tab.document) == [line]
