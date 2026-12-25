"""
RC-37c1: when a click comes back. docs/specs/RC-37-login-and-clicks.md, criteria 41 to 47.

The daily check and the price update save through the real database and rules, and the lookup runs with fake
auction pages. Every account, seller, and auction ID is made up.
"""
import sqlite3
from datetime import datetime, timedelta, timezone
from functools import partial

import pytest

from rc34b_helpers import NOW, served, serving  # noqa: F401
from rc35a_helpers import (  # noqa: F401
    VISVIM, closed, config_file, configured, ending, execute, kept_ids, listing_read, lookup, nightly, no_buyer,
    read_of, save, sold_page, uncertain,
)
from rc37a_helpers import query
from rc37c_helpers import (
    NO_CLICKS_LINE, NORMAL_EMAIL, NORMAL_TOKEN, SECOND_EMAIL, SECOND_TOKEN, Thing, add_click, clicks, make_user, open_thing,
    put, spent, stamp, status,
)

NOON = NOW
MINUTE, DAY = timedelta(minutes=1), timedelta(days=1)


@pytest.fixture
def user(served):
    return make_user(served.db)


def at(served, moment):
    served.clock.now = moment


def held(served):
    """The auction IDs whose click the normal user holds now, as the database counts."""
    import db

    (found,) = query(served.db, "SELECT id FROM website_users WHERE email = ?", (NORMAL_EMAIL,))
    user_id = found["id"]
    return set(db.get_clicks(user_id, served.clock.now))


def one_ending_at(served, end, number=1, **changes):
    thing = Thing(number, end=end, read_at=served.clock.now - MINUTE, **changes)
    return thing


# ---------------------------------------------------------------- criterion 41


def test_rc37c_c41_a_click_is_held_until_15_minutes_after_the_end(served, user, monkeypatch):
    one = one_ending_at(served, NOON)
    at(served, NOON - 30 * MINUTE)
    put(served, one)
    spent(served, one)
    at(served, NOON + 14 * MINUTE)
    assert status(served)["clicks"] == 2 and held(served) == {one.auction_id}
    with serving(monkeypatch, served.db, served.clock) as again:
        assert status(again)["clicks"] == 2
    at(served, NOON + 15 * MINUTE)
    assert status(served)["clicks"] == 3 and held(served) == set() and status(served)["opened"] == {}


def test_rc37c_c41_an_end_in_japanese_time_is_stored_as_utc_whole_seconds(served, user):
    end = (NOON + timedelta(days=2, microseconds=123456)).astimezone(timezone(timedelta(hours=9)))
    one = one_ending_at(served, end)
    put(served, one)
    spent(served, one)
    assert clicks(served.db, user)[one.auction_id]["returns_at"] == "2026-11-30T12:15:00+00:00"


@pytest.mark.parametrize("end, read_at, wanted", [
    (NOON, NOON - DAY, NOON + 15 * MINUTE),
    (None, NOON, NOON + 7 * DAY),
    (NOON + 30 * DAY, NOON, NOON + 30 * DAY + 15 * MINUTE),
    (NOON + 30 * DAY + MINUTE, NOON, NOON + 30 * DAY),
    (datetime(2099, 1, 1, tzinfo=timezone.utc), NOON, NOON + 30 * DAY),
])
def test_rc37c_c45_the_rule_for_when_a_click_returns(end, read_at, wanted):
    from watch import website

    assert website.click_returns_at(end, read_at) == wanted


# ---------------------------------------------------------------- criterion 45


@pytest.mark.parametrize("end, days", [(None, 7), (datetime(2099, 1, 1, tzinfo=timezone.utc), 30)])
def test_rc37c_c45_without_a_believable_end_the_click_counts_from_the_last_read(served, user, end, days):
    read_at = NOON - 2 * DAY
    one = Thing(1, end=end, read_at=read_at)
    put(served, one)
    spent(served, one)
    assert clicks(served.db, user)[one.auction_id]["returns_at"] == stamp(read_at + days * DAY)


def test_rc37c_c45_a_later_read_without_an_end_time_moves_it(served, user):
    one = Thing(1, end=None, brand=VISVIM)
    put(served, one)
    spent(served, one)
    at(served, NOON + 3 * DAY)
    save(served.clock.now, read_of(VISVIM, served.clock.now, passing=[listing_read(one.auction_id, end=None)]))
    assert clicks(served.db, user)[one.auction_id]["returns_at"] == stamp(NOON + 10 * DAY)


# ---------------------------------------------------------------- criterion 42: a read moves it


def check_save(served, *reads):
    save(served.clock.now, *reads)


def price_update_save(served, *reads):
    """The other way a read is saved: the price update's, brand by brand."""
    import db
    from watch import website

    ids = {brand.yahoo_brand_id for brand in configured().values()}
    for read in reads:
        db.save_website_brand(partial(
            website.plan_changes, reads=(read,), configured_brand_ids=ids, now=served.clock.now,
        ))


def two_opened_by_two(served, user, ends=NOON):
    second = make_user(served.db, SECOND_EMAIL, SECOND_TOKEN)
    one, other = one_ending_at(served, ends), one_ending_at(served, NOON + DAY, 2)
    put(served, one, other)
    spent(served, one)
    spent(served, other)
    spent(served, one, email=SECOND_EMAIL, token=SECOND_TOKEN)
    return second, one, other


@pytest.mark.parametrize("saved", [check_save, price_update_save])
@pytest.mark.parametrize("read_after, new_end", [(-10, 20), (16, 20), (-10, -30)], ids=["before", "after it came back", "earlier"])
def test_rc37c_c42_a_new_end_time_moves_every_click_on_that_auction(served, user, saved, read_after, new_end):
    at(served, NOON - 30 * MINUTE)
    second, one, other = two_opened_by_two(served, user)
    untouched = clicks(served.db, user)[other.auction_id]
    at(served, NOON + read_after * MINUTE)
    end = NOON + new_end * MINUTE
    saved(served, read_of(VISVIM, served.clock.now, passing=[listing_read(one.auction_id, end=end)]))
    for who in (user, second):
        assert clicks(served.db, who)[one.auction_id]["returns_at"] == stamp(end + 15 * MINUTE)
    assert clicks(served.db, user)[other.auction_id] == untouched
    if new_end == 20:
        at(served, NOON + 34 * MINUTE)
        assert one.auction_id in held(served)
        at(served, NOON + 35 * MINUTE)
        assert one.auction_id not in held(served)


FAIL = "CREATE TRIGGER made_up_{n} BEFORE {event} ON {table} BEGIN SELECT RAISE(ABORT, 'made up'); END"


def break_writes(database, table, *events):
    for number, event in enumerate(events):
        execute(database, FAIL.format(n=f"{table}_{number}", event=event, table=table))


def everything(database):
    conn = sqlite3.connect(database)
    try:
        return list(conn.iterdump())
    finally:
        conn.close()


@pytest.mark.parametrize("saved", [check_save, price_update_save])
@pytest.mark.parametrize("table, events", [
    ("website_clicks", ("INSERT", "UPDATE", "DELETE")),
    ("website_listings", ("INSERT", "UPDATE")),
])
def test_rc37c_c42_the_listing_and_its_clicks_are_saved_together_or_not_at_all(served, user, saved, table, events):
    one = one_ending_at(served, NOON + DAY)
    put(served, one)
    spent(served, one)
    break_writes(served.db, table, *events)
    before = everything(served.db)
    with pytest.raises(sqlite3.DatabaseError):
        saved(served, read_of(VISVIM, served.clock.now, passing=[listing_read(one.auction_id, end=NOON + 2 * DAY)]))
    assert everything(served.db) == before


# ---------------------------------------------------------------- criterion 43: nothing else moves it


@pytest.mark.parametrize("what", ["uncertain", "errored", "fails now", "brand left the config"])
def test_rc37c_c43_the_stored_time_stays_when_the_listing_is_doubted_or_leaves(served, user, what):
    from watch import website

    one = one_ending_at(served, NOON + DAY)
    put(served, one)
    spent(served, one)
    before = clicks(served.db, user)
    now = served.clock.now + MINUTE
    at(served, now)
    if what == "uncertain":
        save(now, read_of(VISVIM, now))
    elif what == "errored":
        save(now, read_of(VISVIM, now, errored=[one.auction_id]))
    elif what == "fails now":
        save(now, read_of(VISVIM, now, found=[one.auction_id]))
    else:
        save(now, configured_ids={"111"})
    assert (kept_ids(served.db) == set()) == (what in ("fails now", "brand left the config"))
    assert clicks(served.db, user) == before
    at(served, NOON + DAY + 14 * MINUTE)
    assert held(served) == {one.auction_id} and status(served)["clicks"] == 2
    at(served, NOON + DAY + 15 * MINUTE)
    assert held(served) == set()


# ---------------------------------------------------------------- criterion 44: the lookup finds it closed


def nightly_with_clicks(nightly, sale):
    first, other = make_user(nightly.db), make_user(nightly.db, SECOND_EMAIL, SECOND_TOKEN)
    nightly.store(uncertain("madeUpA1"), ending("madeUpB1", 2, after=timedelta(days=3)))
    nightly.known("MadeUpSeller001Qx7Lm", ago=DAY)
    nightly.known("MadeUpSeller002Qx7Lm", ago=DAY)
    for user_id in (first, other):
        add_click(nightly.db, user_id, "madeUpA1", NOW + 3 * DAY)
        add_click(nightly.db, user_id, "madeUpB1", NOW + 3 * DAY)
    if sale is not None:
        nightly.auctions.by_url["https://auctions.yahoo.co.jp/jp/auction/madeUpA1"] = sale
    return first, other


@pytest.mark.parametrize("sale", [
    closed(), no_buyer(), closed(status="cancelled"), no_buyer(status="cancelled"),
], ids=["sold", "not sold", "cancelled with a bidder", "cancelled"])
def test_rc37c_c44_a_closed_auction_gives_the_click_back_at_once(nightly, sale):
    first, other = nightly_with_clicks(nightly, sold_page(sale=sale))
    nightly.run()
    assert "madeUpA1" not in kept_ids(nightly.db)
    assert set(clicks(nightly.db)) == {(first, "madeUpB1"), (other, "madeUpB1")}


@pytest.mark.parametrize("answer", [None, 404, "<html>made up</html>"], ids=["open", "404", "unusable"])
def test_rc37c_c44_an_open_or_unusable_page_changes_no_click(nightly, answer):
    nightly_with_clicks(nightly, answer)
    before = clicks(nightly.db)
    nightly.run()
    assert clicks(nightly.db) == before


def sold_now():
    import db

    db.save_website_sold(
        auction_id="madeUpA1", yahoo_brand_id=VISVIM, brand_name="Visvim", title="a made-up title", image_url=None,
        price_yen=5000, bid_count=2, sold_at=NOW, planned_end_at=None, read_at=NOW,
    )


def closed_now():
    import db

    db.delete_website_listing("madeUpA1")


@pytest.mark.parametrize("settle", [sold_now, closed_now])
@pytest.mark.parametrize("table", ["website_clicks", "website_listings"])
def test_rc37c_c44_the_click_and_the_listing_go_together_or_not_at_all(served, user, settle, table):
    put(served, Thing(1))
    execute(served.db, "UPDATE website_listings SET auction_id = 'madeUpA1'")
    add_click(served.db, user, "madeUpA1", NOW + DAY)
    break_writes(served.db, table, "DELETE")
    before = everything(served.db)
    with pytest.raises(sqlite3.DatabaseError):
        settle()
    assert everything(served.db) == before


# ---------------------------------------------------------------- criterion 46, and old rows


@pytest.mark.parametrize("hours_ago, moves", [(23, True), (25, False), (24 * 30, False)])
def test_rc37c_c46_a_save_holds_a_click_again_only_within_a_day_of_its_return(served, user, hours_ago, moves):
    one = one_ending_at(served, NOON + DAY)
    put(served, one)
    returned = NOON - timedelta(hours=hours_ago)
    add_click(served.db, user, one.auction_id, returned, opened_at=returned - DAY)
    save(NOON, read_of(VISVIM, NOON, passing=[listing_read(one.auction_id, end=NOON + DAY)]))
    wanted = NOON + DAY + 15 * MINUTE if moves else returned
    assert clicks(served.db, user)[one.auction_id]["returns_at"] == stamp(wanted)
    assert held(served) == ({one.auction_id} if moves else set())


@pytest.mark.parametrize("hours_ago", [1, 48])
def test_rc37c_c46_opening_again_after_the_click_came_back_spends_one_again(served, user, hours_ago):
    one = one_ending_at(served, NOON + DAY)
    put(served, one)
    add_click(served.db, user, one.auction_id, NOON - timedelta(hours=hours_ago))
    assert status(served)["clicks"] == 3
    spent(served, one)
    assert status(served)["clicks"] == 2
    assert clicks(served.db, user)[one.auction_id]["returns_at"] == stamp(NOON + DAY + 15 * MINUTE)


def test_rc37c_c46_a_row_that_came_back_more_than_a_day_ago_goes_at_the_next_opening(served, user):
    second = make_user(served.db, SECOND_EMAIL, SECOND_TOKEN)
    one = one_ending_at(served, NOON + DAY)
    put(served, one)
    add_click(served.db, user, "madeUpOld", NOON - 25 * timedelta(hours=1))
    add_click(served.db, user, "madeUpFresh", NOON - 23 * timedelta(hours=1))
    add_click(served.db, second, "madeUpTheirs", NOON - 2 * DAY)
    spent(served, one)
    assert set(clicks(served.db, user)) == {"madeUpFresh", one.auction_id}
    assert list(clicks(served.db, second)) == ["madeUpTheirs"], "another user's rows are theirs"


# ---------------------------------------------------------------- criterion 47: a late extension makes 4


def test_rc37c_c47_four_held_clicks_show_as_0_and_lose_nothing(served, user):
    at(served, NOON - 30 * MINUTE)
    first = one_ending_at(served, NOON)
    others = [one_ending_at(served, NOON + DAY, number) for number in (2, 3, 4, 5)]
    put(served, first, *others)
    spent(served, first)
    at(served, NOON + 16 * MINUTE)
    for thing in others[:3]:
        spent(served, thing)
    check_save(served, read_of(VISVIM, served.clock.now, passing=[
        listing_read(first.auction_id, end=NOON + 2 * timedelta(hours=1)),
    ], found=[thing.auction_id for thing in others], errored=[thing.auction_id for thing in others]))
    assert held(served) == {first.auction_id, *(thing.auction_id for thing in others[:3])}
    state = status(served)
    assert state["clicks"] == 0 and len(state["opened"]) == 4
    assert NO_CLICKS_LINE in served.get("/", cookie=NORMAL_TOKEN).document.text
    assert open_thing(served, others[3]).status == 403
    for thing in others[:3]:
        spent(served, thing)


# ---------------------------------------------------------------- added after the review: counting from the opening


@pytest.mark.parametrize("end, read_ago, days", [
    (None, 8, 7), (datetime(2099, 1, 1, tzinfo=timezone.utc), 31, 30),
], ids=["no end time", "an end in 2099"])
def test_rc37c_c45_a_listing_not_read_for_long_counts_from_the_opening(served, user, end, read_ago, days):
    listed = [Thing(number, end=end, read_at=NOON - read_ago * DAY) for number in (1, 2, 3, 4)]
    put(served, *listed)
    wanted = stamp(NOON + days * DAY)
    for left, thing in zip((2, 1, 0), listed):
        spent(served, thing)
        assert clicks(served.db, user)[thing.auction_id]["returns_at"] == wanted
        assert status(served)["clicks"] == left
    refused = open_thing(served, listed[3])
    assert (refused.status, refused.header("location")) == (403, "")
    assert len(status(served)["opened"]) == 3
    # opening again is free, and moves nothing
    at(served, NOON + DAY)
    spent(served, listed[0])
    assert {found["returns_at"] for found in clicks(served.db, user).values()} == {wanted}
    at(served, NOON + days * DAY - timedelta(seconds=1))
    assert status(served)["clicks"] == 0
    at(served, NOON + days * DAY)
    assert status(served)["clicks"] == 3 and status(served)["opened"] == {}


def moved_just_before_spending(served, monkeypatch, thing, end):
    """A check saves a new end time after the server has looked at the listing and before it spends the click."""
    import db

    real, saves = db.spend_click, []

    def spend(*args, **kwargs):
        if not saves:
            saves.append(end)
            check_save(served, read_of(VISVIM, served.clock.now, passing=[listing_read(thing.auction_id, end=end)]))
        return real(*args, **kwargs)

    monkeypatch.setattr(db, "spend_click", spend)
    return saves


def test_rc37c_c42_an_end_moved_while_the_click_is_spent_is_not_missed(served, user, monkeypatch):
    at(served, NOON - 30 * MINUTE)
    one = one_ending_at(served, NOON)
    put(served, one)
    saves = moved_just_before_spending(served, monkeypatch, one, NOON + 20 * MINUTE)
    spent(served, one)
    assert saves, "the save did not happen between the two"
    assert clicks(served.db, user)[one.auction_id]["returns_at"] == stamp(NOON + 35 * MINUTE)
    at(served, NOON + 34 * MINUTE)
    assert held(served) == {one.auction_id}


def test_rc37c_c38_a_listing_found_to_have_ended_while_the_click_is_spent_costs_nothing(served, user, monkeypatch):
    one = one_ending_at(served, NOON + DAY)
    put(served, one)
    saves = moved_just_before_spending(served, monkeypatch, one, NOON - 60 * MINUTE)
    answer = open_thing(served, one)
    assert saves and (answer.status, answer.header("location")) == (404, "")
    assert clicks(served.db) == {}


# ---------------------------------------------------------------- opening_returns_at


SECOND = timedelta(seconds=1)
FAR = datetime(2099, 1, 1, tzinfo=timezone.utc)


@pytest.mark.parametrize("end, read_at, wanted", [
    # as long as the saves' rule gives a later moment, that is the one
    (NOON + DAY, NOON - DAY, NOON + DAY + 15 * MINUTE),
    (None, NOON - DAY, NOON + 6 * DAY),
    (None, NOON - 7 * DAY + SECOND, NOON + SECOND),
    (FAR, NOON - DAY, NOON + 29 * DAY),
    (FAR, NOON - 30 * DAY + SECOND, NOON + SECOND),
    # it has passed, also when it is this very moment: count from the opening
    (None, NOON - 7 * DAY, NOON + 7 * DAY),
    (None, NOON - 400 * DAY, NOON + 7 * DAY),
    (FAR, NOON - 30 * DAY, NOON + 30 * DAY),
    (FAR, NOON - 400 * DAY, NOON + 30 * DAY),
    # the end only looked wrong from the old read; from now it is believable
    (NOON + 2 * DAY, NOON - 40 * DAY, NOON + 2 * DAY + 15 * MINUTE),
    # within the 15 minutes after the end, the listing is still on the page
    (NOON - 10 * MINUTE, NOON - DAY, NOON + 5 * MINUTE),
    (NOON - 15 * MINUTE + SECOND, NOON - DAY, NOON + SECOND),
    # and after them it has left
    (NOON - 15 * MINUTE, NOON - DAY, None),
    (NOON - DAY, NOON - 2 * DAY, None),
    (NOON - 60 * MINUTE, NOON - 40 * DAY, None),
])
def test_rc37c_c45_the_rule_for_an_opening(end, read_at, wanted):
    from watch import website

    assert website.opening_returns_at(end, read_at, NOON) == wanted


def test_rc37c_c42_spending_works_the_moment_out_from_the_row_the_page_shows(served, user):
    import db

    # found by two brands: the one that found it beats the one that did not, though that one was read later
    found = Thing(1, end=NOON + DAY, read_at=NOON - 3 * MINUTE)
    lost = Thing(1, brand="999999", end=NOON + 2 * DAY, read_at=NOON - MINUTE, missing=1)
    put(served, found, lost)
    asked = []

    def rule(end_time, read_at, now):
        asked.append((end_time, read_at, now))
        return NOON + 3 * DAY

    assert db.spend_click(user, found.auction_id, NOON, 3, returns_at=rule) == "opened"
    assert asked == [(NOON + DAY, NOON - 3 * MINUTE, NOON)]
    assert all(moment.utcoffset() is not None for moment in asked[0])
    assert clicks(served.db, user)[found.auction_id]["returns_at"] == stamp(NOON + 3 * DAY)


def test_rc37c_c38_spending_on_a_listing_that_the_rule_says_has_left_writes_nothing(served, user):
    import db

    one = Thing(1, end=None)
    put(served, one)
    before = everything(served.db)
    outcome = db.spend_click(user, one.auction_id, NOON, 3, returns_at=lambda end_time, read_at, now: None)
    assert outcome == "gone" and everything(served.db) == before

