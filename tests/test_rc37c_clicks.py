"""
RC-37c1: what a normal user is sent, and spending a click. docs/specs/RC-37-login-and-clicks.md,
criteria 31 to 40, 55, 57, and 59.

A real server on a free port and a fake clock. Every account, seller, title, and auction ID is made up.
"""
import json
import threading
import time
from datetime import timedelta

import pytest

from rc34b_helpers import AUCTION, FLEA, NOW, PHOTO, Clock, dump, served, serving  # noqa: F401
from rc35a_helpers import add_sold
from rc37a_helpers import execute, post, query
from rc37c_helpers import (
    FOREVER, GONE_LINE, NO_CLICKS_LINE, NORMAL_EMAIL, NORMAL_TOKEN, SECOND_EMAIL, SECOND_TOKEN, TWIN_TOKEN, UNWATCHED,
    Thing, assert_absent, buttons, clicks, entries, entry, forms_of_open, hover_title, locked, make_user, open_,
    open_thing, opened_lines, put, ref, seller_text, spent, stamp, status, things,
)
from rc37a_helpers import add_session

STATUS_KEYS = {"running", "done", "total", "message"}
# not the bare host: the address of a real photo has "images.auctions.yahoo.co.jp" in its path
ADDRESSES = ["auctions.yahoo.co.jp/jp/", "auctions.yahoo.co.jp/seller", "paypayfleamarket.yahoo.co.jp/"]


@pytest.fixture
def user(served):
    return make_user(served.db)


def page(served, path="/", token=NORMAL_TOKEN):
    answer = served.get(path, cookie=token)
    assert answer.status == 200
    return answer


def odd_listings():
    """Listings with everything that could slip through: no photo, no name, no end, odd words, odd addresses."""
    return [
        Thing(1),
        Thing(2, image_url=None),
        Thing(3, name=None),
        Thing(4, end=None),
        # the short title is this title, so there is nothing to hide in it
        Thing(5, title="Visvim Jacket"),
        Thing(6, title='"><script>alert(6)</script> & \'ジャケット\' <b>秘密六', name='"><b>Mallory & "six"'),
        Thing(7, title="made-up unwatched title 秘密七", brand=UNWATCHED),
        Thing(8, url=FLEA + "zq8madeUpAuction8k"),
        Thing(9, missing=1),
        Thing(10, seller_id=None),
        Thing(11, url="http://example.org/jp/auction/zq11madeUpAuction11k", image_url="http://example.org/x.jpg"),
        Thing(12, name="ab"),
        Thing(13, name="なかのひと商店"),
        Thing(14, name="q"),
        Thing(15, name="abc"),
    ]


def secrets_of(thing):
    """What no page may hold before the listing is opened."""
    found = [thing.auction_id]
    if thing.seller_id is not None:
        found.append(thing.seller_id)
        if thing.name is not None and len(thing.name) > 3:
            found.append(thing.name)
    if thing.title != "Visvim Jacket":
        found.append(thing.title)
    return found


def never_shown(listed):
    """What no page may hold at all, also after opening."""
    ids = [thing.auction_id for thing in listed] + [thing.seller_id for thing in listed if thing.seller_id]
    return ids + ADDRESSES


# ---------------------------------------------------------------- criteria 31 and 57: what is sent


def test_rc37c_c31_c57_nothing_private_is_in_any_answer_before_a_click(served, user):
    listed = odd_listings()
    put(served, *listed)
    hidden = [word for thing in listed for word in secrets_of(thing)] + ADDRESSES
    answers = {
        "/": page(served), "/listings": page(served, "/listings"), "/status": page(served, "/status"),
        "/update": post(served.port, "/update", cookie=NORMAL_TOKEN),
        "unknown reference": open_(served.port, "photo", "0" * 32),
        "no safe address": open_thing(served, listed[10]),
    }
    assert answers["unknown reference"].status == answers["no safe address"].status == 404
    assert len(entries(answers["/"].document)) == len(listed)
    for where, answer in answers.items():
        assert_absent(answer, hidden, where)


def test_rc37c_c31_c57_nothing_private_is_in_any_answer_with_no_click_left(served, user):
    listed = odd_listings()
    put(served, *listed)
    held = [listed[0], listed[5], listed[12]]
    for thing in held:
        spent(served, thing)
    others = [thing for thing in listed if thing not in held]
    hidden = [word for thing in others for word in secrets_of(thing)] + never_shown(listed)
    answers = {where: page(served, where) for where in ("/", "/listings", "/status")}
    for thing in others:
        if thing.url.startswith("http://example.org"):
            continue
        refused = open_thing(served, thing)
        assert refused.status == 403, (thing.number, refused.status)
        answers[f"403 for listing {thing.number}"] = refused
    for where, answer in answers.items():
        assert_absent(answer, hidden, where)


def test_rc37c_c57_names_show_as_3_characters_and_8_asterisks(served, user):
    listed = [
        Thing(1, name="exampleSeller"), Thing(2, name="ab"), Thing(3, name="q"), Thing(4, name="abc"),
        Thing(5, name="なかのひと商店"),
    ]
    put(served, *listed)
    for path in ("/", "/listings"):
        document = page(served, path).document
        for thing, shown in zip(listed, ("exa", "ab", "q", "abc", "なかの")):
            text = seller_text(entry(document, thing))
            assert text.startswith(shown + "*" * 8 + "("), text
            assert "*" * 9 not in text
            # the reviews and the rating stay, so that a seller can be judged before spending a click
            assert "(1,234)" in text and "99.8%" in text


def test_rc37c_c57_the_hover_text_and_alt_are_our_short_title(served, user):
    listed = [Thing(1), Thing(2), Thing(3, brand=UNWATCHED)]
    put(served, *listed)
    admin = served.page().document
    document = page(served).document
    for thing in listed[:2]:
        short = entry(admin, thing).one("p", "title").text
        assert short != thing.title and short
        assert hover_title(entry(document, thing)) == (short, short)
        assert entry(document, thing).one("p", "title").text == short
    # without a brand there is no short title; the seller's own must still not show
    title, alt = hover_title(entry(document, listed[2]))
    assert title is None and thing.title != alt


def test_rc37c_c57_a_title_that_the_rules_cannot_read_is_still_hidden(served, user, monkeypatch):
    from watch import short_title

    def broken(*args, **kwargs):
        raise ValueError("made up")

    listed = [Thing(1)]
    put(served, *listed)
    monkeypatch.setattr(short_title, "short_title", broken)
    for path in ("/", "/listings"):
        answer = page(served, path)
        assert_absent(answer, [listed[0].title], path)
        assert len(entries(answer.document)) == 1


def test_rc37c_c57_without_the_watch_config_titles_are_still_hidden(served, user, monkeypatch):
    from watch import config

    def broken(*args, **kwargs):
        raise config.WatchConfigError("made up")

    listed = [Thing(1)]
    put(served, *listed)
    monkeypatch.setattr(config, "load_watch_config", broken)
    for path in ("/", "/listings"):
        assert_absent(page(served, path), secrets_of(listed[0]), path)


def test_rc37c_c31_photos_and_sellers_are_buttons_of_one_form_for_a_new_tab(served, user):
    listed = things(3)
    put(served, *listed)
    document = page(served).document
    (form,) = forms_of_open(document)
    assert form.attrs.get("method", "").lower() == "post" and form.attrs.get("target") == "_blank"
    assert "noopener" in form.attrs.get("rel", "").split()
    for thing in listed:
        found = entry(document, thing)
        (photo,) = buttons(found, "photo")
        (seller,) = buttons(found, "seller")
        assert "photo" in photo.classes and photo.all("img")
        for button in (photo, seller):
            assert button.attrs.get("value") == ref(thing.auction_id)
            assert button.attrs.get("type", "submit") == "submit"
            owner = button.attrs.get("form")
            if owner is None:
                assert any(node is button for node in form.walk()), "a button that sends no form"
            else:
                assert form.attrs.get("id") == owner
        assert [a for a in found.all("a") if a.attrs.get("href")] == []


def test_rc37c_c31_what_is_not_a_link_today_is_not_a_button(served, user):
    unsafe, flea, unknown = Thing(1, url="http://example.org/x"), Thing(2, url=FLEA + "zq2madeUp"), Thing(3, seller_id=None)
    put(served, unsafe, flea, unknown)
    document = page(served).document
    assert [b.attrs["name"] for b in buttons(entry(document, unsafe))] == ["seller"]
    assert [b.attrs["name"] for b in buttons(entry(document, flea))] == ["photo"]
    assert [b.attrs["name"] for b in buttons(entry(document, unknown))] == ["photo"]


def test_rc37c_c31_an_empty_page_says_so(served, user):
    put(served)
    assert "No open listings." in page(served).document.one("body").text


# ---------------------------------------------------------------- criterion 32: the reference


def test_rc37c_c32_a_reference_stays_through_reloads_updates_and_restarts(monkeypatch, served, user):
    import db

    one = Thing(1)
    put(served, one)

    def shown(server):
        (button,) = buttons(entry(page(server).document, one), "photo")
        return button.attrs["value"]

    first = shown(served)
    assert first == ref(one.auction_id) and shown(served) == first
    execute(served.db, "UPDATE website_listings SET price_yen = price_yen, read_at = ?", (stamp(NOW),))
    assert shown(served) == first
    with serving(monkeypatch, served.db, Clock()) as again:
        assert shown(again) == first


def test_rc37c_c32_another_account_gets_another_reference(served, user):
    make_user(served.db, SECOND_EMAIL, SECOND_TOKEN)
    one = Thing(1)
    put(served, one)
    (theirs,) = buttons(entry(page(served, token=SECOND_TOKEN).document, one), "photo")
    assert theirs.attrs["value"] == ref(one.auction_id, SECOND_EMAIL) != ref(one.auction_id)


# ---------------------------------------------------------------- criteria 33 and 59: the admin


def test_rc37c_c33_c59_the_admin_sees_everything_with_real_links_and_no_limit(served, user):
    listed = things(5)
    put(served, *listed)
    before = served.get("/listings").text
    for thing in listed[:3]:
        spent(served, thing)
    assert served.get("/listings").text == before, "another user's clicks changed the admin's page"
    document = served.page().document
    assert forms_of_open(document) == [] and buttons(document) == [] and opened_lines(document) == []
    assert NO_CLICKS_LINE not in served.page().text.split("<script>")[0]
    for thing in listed:
        found = entry(document, thing)
        hrefs = [a.attrs.get("href") for a in found.all("a")]
        assert hrefs == [thing.url, thing.seller_url]
        assert hover_title(found) == (thing.title, thing.title)
        assert seller_text(found).startswith(thing.name + "(")
    assert set(json.loads(served.get("/status").text)) == STATUS_KEYS


def test_rc37c_c33_the_admin_cannot_open_and_spends_nothing(served, user):
    one = Thing(1)
    put(served, one)
    (admin,) = query(served.db, "SELECT id, link_key FROM website_users WHERE is_admin = 1")
    import hashlib
    import hmac

    theirs = hmac.new(admin["link_key"], one.auction_id.encode(), hashlib.sha256).hexdigest()[:32]
    for reference in (theirs, ref(one.auction_id)):
        answer = post(served.port, "/open", {"photo": reference}, cookie=None,
                      headers=[("Cookie", "raincheck_session=madeUpTestSessionToken-0123456789_abcdefghi")])
        assert (answer.status, answer.header("location")) == (404, "")
    assert clicks(served.db) == {}


# ---------------------------------------------------------------- criterion 34: spending


@pytest.mark.parametrize("first, then", [("photo", "seller"), ("seller", "photo")])
def test_rc37c_c34_one_click_opens_the_photo_and_the_seller_again_and_again(served, user, first, then):
    one = Thing(1)
    put(served, one)
    answer = spent(served, one, first)
    assert answer.header("set-cookie") == ""
    (made,) = clicks(served.db, user).values()
    assert made == {
        "user_id": user, "auction_id": one.auction_id, "opened_at": stamp(NOW),
        "returns_at": stamp(one.end + timedelta(minutes=15)),
    }
    served.clock.now += timedelta(hours=1)
    for what in (then, first, then):
        spent(served, one, what)
    assert clicks(served.db, user) == {one.auction_id: made}, "opening again spent or moved something"


def test_rc37c_c34_the_count_and_the_opened_lines_follow(served, user):
    listed = things(4)
    put(served, *listed)
    assert status(served)["clicks"] == 3 and status(served)["opened"] == {}
    for number, thing in enumerate(listed[:3], 1):
        spent(served, thing)
        assert status(served)["clicks"] == 3 - number
    for path in ("/", "/listings"):
        document = page(served, path).document
        for thing in listed:
            found = entry(document, thing)
            assert len(opened_lines(found)) == (1 if thing in listed[:3] else 0)
        found = entry(document, listed[0])
        order = list(found.walk())
        assert order.index(opened_lines(found)[0]) > order.index(found.one("p", "seller"))
        # an opened listing is still a button, not a link with an address
        assert buttons(found, "photo")
        assert_absent(page(served, path), ADDRESSES, path)


def test_rc37c_c34_the_two_brands_of_one_listing_are_one_click(served, user):
    one = Thing(1)
    other = Thing(1, brand=UNWATCHED, read_at=NOW - timedelta(hours=3))
    put(served, one, other)
    assert len(entries(page(served).document)) == 1
    spent(served, one)
    assert list(clicks(served.db, user)) == [one.auction_id] and status(served)["clicks"] == 2


# ---------------------------------------------------------------- criteria 35 and 36: the limit


def test_rc37c_c35_the_fourth_listing_is_refused_and_the_three_still_open(served, user):
    listed = things(4)
    put(served, *listed)
    for thing in listed[:3]:
        spent(served, thing)
    before = clicks(served.db)
    for what in ("photo", "seller"):
        refused = open_thing(served, listed[3], what)
        assert (refused.status, refused.header("location")) == (403, "")
        assert NO_CLICKS_LINE in refused.document.text
        assert "/" in [a.attrs.get("href") for a in refused.document.all("a")]
    for thing in listed[:3]:
        spent(served, thing)
        spent(served, thing, "seller")
    assert clicks(served.db) == before


def test_rc37c_c35_the_page_says_so_at_0_clicks_and_only_then(served, user):
    listed = things(4)
    put(served, *listed)

    def lines(path="/"):
        document = page(served, path).document
        found = [p for p in document.all("p") if p.text == NO_CLICKS_LINE]
        if found:
            (line,) = found
            assert "hidden" not in line.attrs
            order = list(document.walk())
            assert order.index(line) < order.index(entries(document)[0]), "the line is above the listings"
        return len(found)

    for thing in listed[:3]:
        assert lines() == 0
        spent(served, thing)
    assert lines() == 1


def test_rc37c_c35_another_account_has_its_own_3(served, user):
    second = make_user(served.db, SECOND_EMAIL, SECOND_TOKEN)
    listed = things(4)
    put(served, *listed)
    for thing in listed[:3]:
        spent(served, thing)
    spent(served, listed[3], email=SECOND_EMAIL, token=SECOND_TOKEN)
    assert len(clicks(served.db, user)) == 3 and list(clicks(served.db, second)) == [listed[3].auction_id]


def at_once(calls, while_locked=None):
    """Run the calls in threads that start together. With a database, they start while its write lock is held."""
    answers = [None] * len(calls)
    start = threading.Barrier(len(calls) + 1)

    def run(number):
        start.wait()
        answers[number] = calls[number]()

    threads = [threading.Thread(target=run, args=(number,)) for number in range(len(calls))]
    for thread in threads:
        thread.start()
    if while_locked is None:
        start.wait()
    else:
        # everybody has had time to look at what is held, and waits to write
        with locked(while_locked):
            start.wait()
            time.sleep(1)
    for thread in threads:
        thread.join(timeout=20)
    return answers


@pytest.mark.parametrize("held_back", [False, True], ids=["as-fast-as-they-come", "all-waiting-to-write"])
def test_rc37c_c36_ten_at_once_from_two_browsers_spend_exactly_3(served, user, held_back):
    add_session(served.db, NORMAL_EMAIL, TWIN_TOKEN, FOREVER)
    listed = things(10)
    put(served, *listed)
    calls = [
        lambda thing=thing, token=(NORMAL_TOKEN, TWIN_TOKEN)[n % 2]: open_thing(served, thing, token=token)
        for n, thing in enumerate(listed)
    ]
    answers = at_once(calls, served.db if held_back else None)
    assert sorted(answer.status for answer in answers) == [303] * 3 + [403] * 7
    led_to = {answer.header("location") for answer in answers if answer.status == 303}
    assert led_to == {thing.url for thing in listed if thing.auction_id in clicks(served.db, user)}
    assert len(clicks(served.db, user)) == 3


def test_rc37c_c36_a_double_click_ten_times_over_spends_one(served, user):
    one = Thing(1)
    put(served, one)
    answers = at_once([lambda: open_thing(served, one)] * 10, served.db)
    assert [answer.status for answer in answers] == [303] * 10
    assert len(clicks(served.db, user)) == 1


def test_rc37c_c36_the_database_counts_and_writes_in_one_step(served, user):
    import db

    listed = things(4)
    put(served, *listed)
    until = NOW + timedelta(days=1)

    def spend(auction_id, now=NOW):
        return db.spend_click(user, auction_id, now, 3, returns_at=lambda end_time, read_at, moment: until)

    assert [spend(thing.auction_id) for thing in listed] == ["opened"] * 3 + ["none_left"]
    assert set(clicks(served.db, user)) == {thing.auction_id for thing in listed[:3]}
    assert spend("zq99madeUpNotOnThePage", until) == "gone"
    assert sorted(db.get_clicks(user, NOW)) == sorted(thing.auction_id for thing in listed[:3])
    assert db.get_clicks(user, until) == []


def test_rc37c_c36_a_click_spent_in_a_listings_last_moment_still_counts(served, user):
    """Times are stored in whole seconds, so one that comes back within this second would open for free."""
    import db

    one = Thing(1)
    put(served, one)
    soon = NOW + timedelta(milliseconds=300)
    assert db.spend_click(user, one.auction_id, NOW, 3, returns_at=lambda end_time, read_at, now: soon) == "opened"
    assert db.get_clicks(user, NOW) == [one.auction_id]


def test_rc37c_c36_the_limit_is_3(served):
    import website_server

    assert website_server.CLICK_LIMIT == 3


# ---------------------------------------------------------------- criterion 37: only a POST of our own page


def test_rc37c_c37_no_get_spends_anything(served, user):
    one = Thing(1)
    put(served, one)
    reference = ref(one.auction_id)
    before = dump(served.db)
    for path in ("/open", f"/open?photo={reference}", f"/open?seller={reference}", f"/open/{reference}"):
        for token in (NORMAL_TOKEN, None):
            answer = served.get(path, cookie=token)
            assert (answer.status, answer.header("location")) == (404, ""), path
    assert dump(served.db) == before


@pytest.mark.parametrize("origin", [None, "http://example.org", "null", "http://127.0.0.1:9999"])
def test_rc37c_c37_a_post_from_elsewhere_spends_nothing(served, user, origin):
    one = Thing(1)
    put(served, one)
    answer = open_thing_from(served, one, origin)
    assert (answer.status, answer.header("location")) == (403, "")
    assert clicks(served.db) == {}
    spent(served, one)


def open_thing_from(served, thing, origin):
    return open_(served.port, "photo", ref(thing.auction_id), origin=origin)


@pytest.mark.parametrize("token", [None, "madeUpUnknownToken"])
def test_rc37c_c37_without_a_session_it_goes_to_the_login_page(served, user, token):
    one = Thing(1)
    put(served, one)
    answer = open_(served.port, "photo", ref(one.auction_id), token)
    assert (answer.status, answer.header("location")) == (303, "/")
    assert clicks(served.db) == {}


@pytest.mark.parametrize("body, content_type, wanted", [
    ("", ..., 400),
    ("photo={ref}&seller={ref}", ..., 400),
    ("photo={ref}&photo={ref}", ..., 400),
    ("photo={ref}&other=1", ..., 400),
    ("other={ref}", ..., 400),
    ("photo={ref}", "text/plain", 400),
    ("photo={ref}", None, 400),
    ("photo=" + "a" * 4091, ..., 413),
])
def test_rc37c_c37_a_form_of_another_shape_spends_nothing(served, user, body, content_type, wanted):
    one = Thing(1)
    put(served, one)
    options = {} if content_type is ... else {"content_type": content_type}
    answer = post(served.port, "/open", body.format(ref=ref(one.auction_id)), cookie=NORMAL_TOKEN, **options)
    assert (answer.status, answer.header("location")) == (wanted, "")
    assert clicks(served.db) == {}


# ---------------------------------------------------------------- criterion 38: what cannot be opened


def refused_as_gone(served, what, reference, token=NORMAL_TOKEN):
    before = clicks(served.db)
    answer = open_(served.port, what, reference, token)
    assert (answer.status, answer.header("location")) == (404, ""), (what, reference, answer.status)
    assert GONE_LINE in answer.document.text
    assert clicks(served.db) == before


@pytest.mark.parametrize("reference", ["0" * 32, "", "zz", "a" * 31, "a" * 33, "é" * 32, "'; --"])
def test_rc37c_c38_an_unknown_or_malformed_reference_gives_no_redirect(served, user, reference):
    put(served, Thing(1))
    refused_as_gone(served, "photo", reference)


def test_rc37c_c38_an_auction_id_is_not_a_reference(served, user):
    one = Thing(1)
    put(served, one)
    refused_as_gone(served, "photo", one.auction_id)


def test_rc37c_c38_another_accounts_reference_gives_no_redirect(served, user):
    make_user(served.db, SECOND_EMAIL, SECOND_TOKEN)
    one = Thing(1)
    put(served, one)
    refused_as_gone(served, "photo", ref(one.auction_id, SECOND_EMAIL))
    refused_as_gone(served, "photo", ref(one.auction_id), SECOND_TOKEN)


def test_rc37c_c38_a_listing_that_left_or_has_ended_gives_no_redirect(served, user):
    gone, ended = Thing(1), Thing(2, end=timedelta(minutes=-16))
    put(served, ended)
    for thing in (gone, ended):
        refused_as_gone(served, "photo", ref(thing.auction_id))
        refused_as_gone(served, "seller", ref(thing.auction_id))


def test_rc37c_c38_a_listing_still_on_the_page_just_after_its_end_opens(served, user):
    one = Thing(1, end=timedelta(minutes=-10))
    put(served, one)
    spent(served, one)


def test_rc37c_c38_without_a_safe_address_nothing_is_spent(served, user):
    unsafe = Thing(1, url="http://example.org/x")
    flea = Thing(2, url=FLEA + "zq2madeUpAuction2k")
    unknown = Thing(3, seller_id=None)
    odd = Thing(4, seller_id="../zq?x=1")
    put(served, unsafe, flea, unknown, odd)
    refused_as_gone(served, "photo", ref(unsafe.auction_id))
    for thing in (flea, unknown, odd):
        refused_as_gone(served, "seller", ref(thing.auction_id))
    spent(served, flea)


def test_rc37c_c38_a_listing_without_a_safe_address_is_refused_also_with_no_click_left(served, user):
    listed = things(3)
    unsafe = Thing(9, url="http://example.org/x")
    put(served, *listed, unsafe)
    for thing in listed:
        spent(served, thing)
    refused_as_gone(served, "photo", ref(unsafe.auction_id))
    refused_as_gone(served, "photo", "0" * 32)


# ---------------------------------------------------------------- criterion 39: the database cannot be used


def test_rc37c_c39_a_locked_database_gives_503_without_a_redirect(served, user):
    one = Thing(1)
    put(served, one)
    with locked(served.db):
        answer = open_thing(served, one)
    assert (answer.status, answer.header("location")) == (503, "")
    assert clicks(served.db) == {}
    assert_absent(answer, [one.auction_id, one.seller_id, one.title, *ADDRESSES])


def test_rc37c_c39_a_missing_database_gives_503_without_a_redirect(served, user):
    one = Thing(1)
    put(served, one)
    away = served.db.with_suffix(".away")
    served.db.rename(away)
    try:
        answer = open_thing(served, one)
    finally:
        away.replace(served.db)
    assert (answer.status, answer.header("location")) == (503, "")
    assert clicks(served.db) == {}


# ---------------------------------------------------------------- criterion 40: everything else is free


def test_rc37c_c40_looking_spends_nothing_and_the_sold_page_keeps_its_links(served, user):
    listed = things(3)
    put(served, *listed)
    add_sold(served.db, "zq50madeUpSold")
    before = dump(served.db)
    for path in ("/", "/listings", "/status", "/sold", "/sold?order=highest", "/tab-picture.png", "/login"):
        served.get(path, cookie=NORMAL_TOKEN)
    assert dump(served.db) == before
    sold = page(served, "/sold")
    assert AUCTION + "zq50madeUpSold" in [a.attrs.get("href") for a in sold.document.all("a")]
    assert forms_of_open(sold.document) == [] and sold.text == served.get("/sold").text


# ---------------------------------------------------------------- the security policy


def test_rc37c_c54_the_policy_lets_a_form_go_on_to_yahoos_two_hosts_and_nowhere_else(served, user):
    one = Thing(1)
    put(served, one)
    answers = [served.get("/", cookie=None), page(served), served.page(), page(served, "/sold"), spent(served, one)]
    for answer in answers:
        policy = dict(part.strip().split(" ", 1) for part in answer.header("content-security-policy").split(";"))
        assert sorted(policy["form-action"].split()) == [
            "'self'", "https://auctions.yahoo.co.jp", "https://paypayfleamarket.yahoo.co.jp",
        ]
        assert policy["default-src"] == "'none'" and policy["connect-src"] == "'self'"
        assert answer.header("referrer-policy") == "same-origin"


def test_rc37c_c31_nothing_on_a_normal_users_page_is_blocked_by_the_policy(served, user):
    import base64
    import hashlib

    listed = things(4)
    put(served, *listed)
    for thing in listed[:3]:
        spent(served, thing)
    for answer in (page(served), open_thing(served, listed[3])):
        policy = answer.header("content-security-policy")
        for node in answer.document.walk():
            assert not [a for a in node.attrs if a == "style" or a.startswith("on")], (node.tag, node.attrs)
        for tag in ("script", "style"):
            for block in answer.document.all(tag):
                digest = hashlib.sha256("".join(block.children).encode("utf-8")).digest()
                assert "'sha256-" + base64.b64encode(digest).decode() + "'" in policy


# ---------------------------------------------------------------- criterion 55: the log


def test_rc37c_c55_no_log_or_output_names_what_was_opened_or_by_whom(served, user, capsys, caplog):
    listed = things(4)
    put(served, *listed)
    for thing in listed:
        open_thing(served, thing)
    open_(served.port, "photo", "0" * 32)
    post(served.port, "/open", "photo=" + listed[0].auction_id + "&x=1", cookie=NORMAL_TOKEN)
    with locked(served.db):
        open_thing(served, listed[0])
    output = capsys.readouterr()
    said = "\n".join([*served.logged, output.out, output.err, caplog.text])
    private = [NORMAL_EMAIL, NORMAL_TOKEN, "0" * 32]
    for thing in listed:
        private += [thing.auction_id, thing.seller_id, thing.name, thing.title, ref(thing.auction_id)]
    for word in private:
        assert word not in said, word
