"""RC-34a criteria 3 to 6, 7 (the watch_run side), 8, and 9: the daily job filling the website tables.

The job is the real watch_run.main with the runner's arguments. Yahoo's pages, the sender, and the photos are
fakes, the clock is fixed, and the database is a fresh temporary file.
"""
import contextlib
import shutil
import sqlite3
from datetime import timedelta

import pytest
import requests

from rc24c1_helpers import NOW, emailed
from rc34_helpers import (  # noqa: F401  (site is a fixture)
    BRANDS, DAY1, DAY2, DAY3, DEFAULT_IDS, EMPTY, FAR_END, KAPITAL, RICK, SELLER_ID, TABLES, UNDERCOVER,
    WEBSITE_ERROR, break_table, default_pages, failed_ids, first_added, instant, item, listing_rows, page_of,
    raise_in_gate, repair, site, snapshot, state,
)
from test_rc26_one_email import EMAIL

OFFLINE = requests.ConnectionError("offline")
AUCTION = "https://auctions.yahoo.co.jp/jp/auction/"


def next_day(site, **delta):
    site.clock.forward(**(delta or {"days": 1}))


def offline(site, *brands):
    for brand in brands:
        site.yahoo.pages[brand] = OFFLINE


# ---------------------------------------------------------------- what the first check stores


def test_rc34_c3_the_first_check_stores_every_passing_listing_with_what_was_read(site):
    assert site.check(DAY1) == 0
    stored = listing_rows(site.db)
    assert set(stored) == DEFAULT_IDS
    row = stored[(RICK, "r1")]
    assert row["url"] == AUCTION + "r1"
    assert row["title"] == "title r1"
    assert row["price_yen"] == 23000
    assert row["image_url"] == "https://img.example.test/r1.jpg"
    assert instant(row["end_time"]) == instant(FAR_END)
    assert row["seller_id"] == SELLER_ID
    assert row["seller_rating"] == "99.8%"
    assert instant(row["read_at"]) == NOW
    assert row["missing"] == 0
    assert first_added(site.db) == {auction_id: DAY1 for _, auction_id in DEFAULT_IDS}
    written = state(site.db)
    assert (written["id"], written["first_check_day"], written["check_day"]) == (1, DAY1, DAY1)


def test_rc34_c3_the_next_update_is_allowed_30_minutes_after_the_finished_read(site):
    site.check(DAY1)
    assert instant(state(site.db)["next_update_at"]) == NOW + timedelta(minutes=30)
    next_day(site)
    site.check(DAY2)
    assert instant(state(site.db)["next_update_at"]) == NOW + timedelta(days=1, minutes=30)


def test_rc34_c3_what_yahoo_left_out_is_stored_as_null_and_a_flea_market_listing_keeps_its_address(site):
    site.yahoo.pages[RICK] = page_of(
        item("r1", end=None, seller=None, imageUrl=None),
        item("r2", rating="101%"),
        item("r3", isFleamarketItem=True),
    )
    assert site.check(DAY1) == 0
    stored = listing_rows(site.db)
    bare = stored[(RICK, "r1")]
    assert (bare["end_time"], bare["seller_id"], bare["seller_rating"], bare["image_url"]) == (None, None, None, None)
    assert (stored[(RICK, "r2")]["seller_id"], stored[(RICK, "r2")]["seller_rating"]) == (SELLER_ID, None)
    assert stored[(RICK, "r3")]["url"] == "https://paypayfleamarket.yahoo.co.jp/item/r3"


def test_rc34_c3_a_listing_without_bids_or_below_the_minimum_is_not_stored(site):
    site.yahoo.pages[UNDERCOVER] = page_of(item("u1", price=21000), item("u3", price=3300), item("u4", bids=0, price=30000))
    site.check(DAY1)
    assert {auction_id for brand, auction_id in listing_rows(site.db) if brand == UNDERCOVER} == {"u1"}
    assert "u3" not in first_added(site.db) and "u4" not in first_added(site.db)


def test_rc34_c3_the_day_comes_from_the_flag_and_not_from_the_clock(site):
    site.check("2026-12-22")
    assert state(site.db)["check_day"] == "2026-12-22"
    assert set(first_added(site.db).values()) == {"2026-12-22"}


def test_rc34_c3_a_listing_emailed_on_an_earlier_day_has_todays_price_and_end_time(site):
    site.check(DAY1)
    assert ("r1", 1) in emailed(site.db, RICK)
    next_day(site)
    later = "2026-12-31T09:30:00+09:00"
    site.yahoo.pages[RICK] = page_of(item("r1", price=45000, end=later, rating="97%"), item("r2", price=3000))
    site.check(DAY2)
    assert "title r1" not in site.sender.calls[1].text  # it is not emailed again
    row = listing_rows(site.db)[(RICK, "r1")]
    assert (row["price_yen"], row["missing"], row["seller_rating"]) == (45000, 0, "97%")
    assert instant(row["end_time"]) == instant(later)
    assert instant(row["read_at"]) == NOW + timedelta(days=1)
    assert first_added(site.db)["r1"] == DAY1


def test_rc34_c3_a_listing_found_by_two_brands_has_a_row_for_each_and_one_first_day(site):
    site.yahoo.pages[KAPITAL] = page_of(item("r1", bids=5, price=23000))
    site.check(DAY1)
    stored = listing_rows(site.db)
    assert (RICK, "r1") in stored and (KAPITAL, "r1") in stored
    assert first_added(site.db)["r1"] == DAY1


# ---------------------------------------------------------------- criterion 4: brands that fail


def test_rc34_c4_a_failed_brands_rows_are_unchanged_and_the_other_brands_are_updated(site):
    site.check(DAY1)
    before = listing_rows(site.db)
    next_day(site)
    offline(site, KAPITAL)
    site.yahoo.pages[RICK] = page_of(item("r1", price=30000), item("r9"))
    assert site.check(DAY2) == 3
    after = listing_rows(site.db)
    assert {key: row for key, row in after.items() if key[0] == KAPITAL} == {
        key: row for key, row in before.items() if key[0] == KAPITAL
    }
    assert after[(RICK, "r1")]["price_yen"] == 30000
    assert after[(RICK, "r2")]["missing"] == 1
    assert after[(RICK, "r9")]["missing"] == 0
    assert state(site.db)["check_day"] == DAY2 and state(site.db)["first_check_day"] == DAY1
    assert first_added(site.db)["r9"] == DAY2


def test_rc34_c4_a_listing_of_two_brands_keeps_the_failed_brands_row(site):
    site.yahoo.pages[KAPITAL] = page_of(item("r1", price=23000))
    site.check(DAY1)
    next_day(site)
    offline(site, KAPITAL)
    site.yahoo.pages[RICK] = page_of()
    site.check(DAY2)
    stored = listing_rows(site.db)
    assert stored[(RICK, "r1")]["missing"] == 1
    assert stored[(KAPITAL, "r1")]["missing"] == 0


def test_rc34_c4_when_every_brand_fails_no_listing_row_first_day_or_check_day_changes(site):
    site.check(DAY1)
    before = snapshot(site.db)
    state_before = state(site.db)
    next_day(site)
    offline(site, *BRANDS)
    assert site.check(DAY2) == 1
    after = snapshot(site.db)
    assert after["website_listings"] == before["website_listings"]
    assert after["website_first_added"] == before["website_first_added"]
    assert state(site.db)["check_day"] == state_before["check_day"] == DAY1
    assert state(site.db)["first_check_day"] == DAY1


def test_rc34_c4_when_every_brand_fails_on_the_first_day_nothing_is_written_and_the_next_day_is_the_first(site):
    offline(site, *BRANDS)
    assert site.check(DAY1) == 1
    assert snapshot(site.db) == EMPTY
    next_day(site)
    site.yahoo.pages = default_pages()
    site.check(DAY2)
    assert (state(site.db)["first_check_day"], state(site.db)["check_day"]) == (DAY2, DAY2)


def test_rc34_c4_a_retry_the_same_day_adds_the_brand_as_part_of_that_days_check(site):
    offline(site, KAPITAL)
    assert site.check(DAY1) == 3
    assert failed_ids(site.failed_file) == [KAPITAL]
    others = listing_rows(site.db)
    assert set(others) == {key for key in DEFAULT_IDS if key[0] != KAPITAL}
    site.clock.forward(hours=1)
    site.yahoo.pages[KAPITAL] = default_pages()[KAPITAL]
    assert site.retry(DAY1) == 0
    stored = listing_rows(site.db)
    assert set(stored) == DEFAULT_IDS
    # a brand the retry did not read is neither removed nor called missing
    assert {key: stored[key] for key in others} == others
    assert set(first_added(site.db).values()) == {DAY1}
    assert (state(site.db)["first_check_day"], state(site.db)["check_day"]) == (DAY1, DAY1)


# ---------------------------------------------------------------- criterion 5


def test_rc34_c5_a_listing_that_no_longer_passes_is_removed(site):
    site.check(DAY1)
    next_day(site)
    site.yahoo.pages[RICK] = page_of(item("r1"), item("r2", bids=0))  # no bids left
    site.yahoo.pages[UNDERCOVER] = page_of(item("u1", price=21000), item("u2", price=500))  # below the minimum
    assert site.check(DAY2) == 0
    stored = listing_rows(site.db)
    assert (RICK, "r2") not in stored and (UNDERCOVER, "u2") not in stored
    assert (RICK, "r1") in stored and (UNDERCOVER, "u1") in stored
    assert first_added(site.db)["r2"] == DAY1  # kept after the listing is gone


def test_rc34_c5_a_listing_whose_gate_raised_keeps_its_old_row(site):
    site.check(DAY1)
    old = listing_rows(site.db)[(RICK, "r1")]
    next_day(site)
    raise_in_gate(site.monkeypatch, "r1", "r9")
    site.yahoo.pages[RICK] = page_of(item("r1", price=99999), item("r2", price=3500), item("r9"))
    assert site.check(DAY2) == 3
    stored = listing_rows(site.db)
    assert stored[(RICK, "r1")] == old
    assert stored[(RICK, "r2")]["price_yen"] == 3500
    assert (RICK, "r9") not in stored and "r9" not in first_added(site.db)  # never passed, so never added


def test_rc34_c5_a_listing_not_found_is_marked_missing_and_one_found_again_is_not(site):
    site.check(DAY1)
    old = listing_rows(site.db)[(RICK, "r2")]
    next_day(site)
    site.yahoo.pages[RICK] = page_of(item("r1"))
    site.check(DAY2)
    assert listing_rows(site.db)[(RICK, "r2")] == {**old, "missing": 1}
    next_day(site)
    site.yahoo.pages[RICK] = page_of(item("r1"), item("r2", price=3100))
    site.check(DAY3)
    row = listing_rows(site.db)[(RICK, "r2")]
    assert (row["missing"], row["price_yen"]) == (0, 3100)


def test_rc34_c5_a_brand_page_with_no_results_marks_every_row_of_that_brand_missing(site):
    site.check(DAY1)
    next_day(site)
    site.yahoo.pages[RICK] = page_of(zero_bids=0)
    assert site.check(DAY2) == 0
    stored = listing_rows(site.db)
    assert {key: row["missing"] for key, row in stored.items()} == {key: int(key[0] == RICK) for key in DEFAULT_IDS}


def test_rc34_c5_a_listing_without_an_end_time_that_is_not_found_does_not_stay_as_found(site):
    # The "missing" table says it leaves; whether by deleting the row or by the page hiding it is not settled.
    site.yahoo.pages[RICK] = page_of(item("r1", end=None))
    site.check(DAY1)
    next_day(site, days=60)
    assert (RICK, "r1") in listing_rows(site.db)
    site.yahoo.pages[RICK] = page_of()
    site.check(DAY2)
    row = listing_rows(site.db).get((RICK, "r1"))
    assert row is None or row["missing"] == 1


def test_rc34_c5_a_listing_that_leaves_and_returns_keeps_its_first_day(site):
    site.check(DAY1)
    next_day(site)
    site.yahoo.pages[RICK] = page_of(item("r1"), item("r2", bids=0))
    site.check(DAY2)
    assert (RICK, "r2") not in listing_rows(site.db)
    next_day(site)
    site.yahoo.pages[RICK] = default_pages()[RICK]
    site.check(DAY3)
    assert (RICK, "r2") in listing_rows(site.db)
    assert first_added(site.db)["r2"] == DAY1


# ---------------------------------------------------------------- criterion 6

# noon UTC is 21:00 in Japan
ENDS = NOW + timedelta(hours=1)
ENDS_TEXT = "2026-11-28T23:00:00+09:00"


def ending_listing(site):
    """Day 1 stores r7, which ends one hour after NOW; later pages no longer have it.

    r7 is a flea market listing: since RC-35a an ended auction row waits for its page instead.
    """
    site.yahoo.pages[RICK] = page_of(item("r1"), item("r7", end=ENDS_TEXT, isFleamarketItem=True))
    site.check(DAY1)
    assert instant(listing_rows(site.db)[(RICK, "r7")]["end_time"]) == ENDS
    site.yahoo.pages[RICK] = page_of(item("r1"))


@pytest.mark.parametrize("past, kept", [
    (timedelta(minutes=14, seconds=59), True),
    (timedelta(minutes=15), True),
    (timedelta(minutes=15, seconds=1), False),
], ids=["14:59", "exactly-15:00", "15:01"])
def test_rc34_c6_a_row_is_deleted_only_more_than_15_minutes_after_its_end(site, past, kept):
    ending_listing(site)
    site.clock.now = ENDS + past
    site.check(DAY1)
    assert ((RICK, "r7") in listing_rows(site.db)) is kept
    assert (RICK, "r1") in listing_rows(site.db)
    assert first_added(site.db)["r7"] == DAY1


def test_rc34_c6_a_missing_row_of_another_brand_is_deleted_at_a_retry_once_its_end_has_passed(site):
    site.yahoo.pages[UNDERCOVER] = page_of(item("u7", price=9000, end=ENDS_TEXT, isFleamarketItem=True))
    site.check(DAY1)
    site.clock.forward(days=1)
    offline(site, KAPITAL)
    site.yahoo.pages[UNDERCOVER] = page_of()
    site.check(DAY2)
    assert (UNDERCOVER, "u7") not in listing_rows(site.db)
    assert {key for key in listing_rows(site.db) if key[0] == KAPITAL} == {(KAPITAL, "k1"), (KAPITAL, "k2")}


def test_rc34_c6_the_rows_of_a_brand_that_left_the_config_are_deleted_at_the_next_save(site):
    site.check(DAY1)
    next_day(site)
    site.config([RICK, UNDERCOVER])
    assert site.check(DAY2) == 0
    assert {brand for brand, _ in listing_rows(site.db)} == {RICK, UNDERCOVER}
    assert first_added(site.db)["k1"] == DAY1


def test_rc34_c6_a_retry_deletes_a_removed_brands_rows_but_not_the_brands_it_does_not_read(site):
    site.check(DAY1)
    offline(site, RICK)
    next_day(site)
    site.check(DAY2)
    site.config([RICK, UNDERCOVER])
    site.yahoo.pages[RICK] = default_pages()[RICK]
    site.clock.forward(hours=1)
    assert site.retry(DAY2) == 0
    stored = listing_rows(site.db)
    assert {brand for brand, _ in stored} == {RICK, UNDERCOVER}
    assert stored[(UNDERCOVER, "u1")]["missing"] == 0


# ---------------------------------------------------------------- criterion 7 (watch_run's side)


def changed_pages(site):
    site.yahoo.pages[RICK] = page_of(item("r1", price=55000), item("r9"))


def test_rc34_c7_without_the_flag_no_website_row_is_written(site):
    assert site.run(EMAIL) == 0
    assert snapshot(site.db) == EMPTY


@pytest.mark.parametrize("argv", [
    EMAIL,
    ["--yahoo-brand-id", RICK, "--email"],
    ["--yahoo-brand-id", RICK],
    ["--all-brands"],
    ["--all-brands", "--preview"],
    ["--all-brands", "--send-preview"],
], ids=" ".join)
def test_rc34_c7_a_run_by_hand_changes_no_website_row(site, argv):
    site.check(DAY1)
    before = snapshot(site.db)
    assert before["website_listings"]
    next_day(site)
    changed_pages(site)
    site.run(argv)
    assert snapshot(site.db) == before


@pytest.mark.parametrize("flag", ["--preview", "--send-preview"])
def test_rc34_c7_a_preview_changes_no_website_row_even_with_the_day(site, flag):
    site.check(DAY1)
    before = snapshot(site.db)
    next_day(site)
    changed_pages(site)
    with contextlib.suppress(SystemExit):  # refusing the pair is as good as ignoring the day
        site.run(["--all-brands", flag, "--website-day", DAY2])
    assert snapshot(site.db) == before


@pytest.mark.parametrize("day", ["yesterday", "2026-13-40", "", "28/11/2026", "20261128"])
def test_rc34_c7_a_day_that_is_not_a_date_is_refused_before_any_fetch(site, capsys, day):
    with pytest.raises(SystemExit) as stopped:
        site.run(EMAIL + ["--website-day", day])
    assert stopped.value.code == 2
    assert "unrecognized arguments" not in capsys.readouterr().err
    assert site.yahoo.calls == [] and site.sender.calls == []


# ---------------------------------------------------------------- criterion 8


def what_left(site):
    return [
        (sent.subject, sent.html, sent.text, [photo.cid for photo in sent.inline_images]) for sent in site.sender.calls
    ], list(site.yahoo.calls)


def forget_the_run(site, pristine):
    import watch.review_page as review_page

    shutil.copyfile(pristine, site.db)
    shutil.rmtree(review_page.REVIEW_DIR, ignore_errors=True)
    site.sender.calls.clear()
    site.yahoo.calls.clear()


@pytest.mark.parametrize("broken", [False, True], ids=["step-works", "step-raises"])
def test_rc34_c8_the_email_and_the_yahoo_requests_are_the_same_with_and_without_the_flag(site, tmp_path, broken):
    site.yahoo.pages[KAPITAL] = OFFLINE
    if broken:
        break_table(site.db, "website_listings")
    pristine = tmp_path / "pristine.db"
    shutil.copyfile(site.db, pristine)
    assert site.run(EMAIL + ["--failed-file", str(site.failed_file)]) == 3
    without = what_left(site)
    site.failed_file.unlink()
    forget_the_run(site, pristine)
    assert site.check(DAY1) == 3
    assert what_left(site) == without
    assert bool(listing_rows(site.db)) is not broken


def test_rc34_c8_the_website_step_comes_after_the_email_and_the_failed_brands_file(site):
    offline(site, KAPITAL)
    seen = []
    site.sender.on_send = lambda: seen.append(snapshot(site.db))
    site.check(DAY1)
    assert seen == [EMPTY]
    assert listing_rows(site.db)


def test_rc34_c8_the_failed_brands_file_is_written_even_when_the_website_step_raises(site):
    offline(site, KAPITAL)
    break_table(site.db, "website_listings")
    assert site.check(DAY1) == 3
    assert failed_ids(site.failed_file) == [KAPITAL]


# ---------------------------------------------------------------- criterion 9


def test_rc34_c9_after_a_sent_email_the_listings_stay_marked_and_the_exit_code_is_3(site, capsys):
    break_table(site.db, "website_listings")
    assert site.check(DAY1) == 3
    assert len(site.sender.calls) == 1
    assert [auction_id for auction_id, _ in emailed(site.db, RICK)] == ["r1", "r2"]
    captured = capsys.readouterr()
    assert WEBSITE_ERROR in captured.err.splitlines()
    assert "secret detail" not in captured.out + captured.err
    assert "Traceback" not in captured.err


def test_rc34_c9_when_the_email_fails_its_exit_code_is_kept_and_the_website_rows_are_saved(site):
    site.sender.result = False
    assert site.check(DAY1) == 1
    assert emailed(site.db, RICK) == []
    assert set(listing_rows(site.db)) == DEFAULT_IDS
    assert state(site.db)["check_day"] == DAY1


def test_rc34_c9_when_the_email_and_the_website_step_both_fail_the_email_exit_code_is_kept(site, capsys):
    break_table(site.db, "website_listings")
    site.sender.result = False
    assert site.check(DAY1) == 1
    assert WEBSITE_ERROR in capsys.readouterr().err.splitlines()
    assert snapshot(site.db) == EMPTY


def test_rc34_c9_a_sent_but_unrecorded_email_keeps_exit_4_and_the_website_rows_are_saved(site):
    import db

    real = db.recording_watch_emails

    @contextlib.contextmanager
    def commit_fails(marks, when):
        with real(marks, when):
            yield
            raise RuntimeError("commit failed")

    site.monkeypatch.setattr(db, "recording_watch_emails", commit_fails)
    assert site.check(DAY1) == 4
    assert set(listing_rows(site.db)) == DEFAULT_IDS
    break_table(site.db, "website_listings")
    next_day(site)
    assert site.check(DAY2) == 4


def test_rc34_c9_a_failed_website_step_does_not_turn_a_run_with_errors_into_another_code(site, capsys):
    offline(site, KAPITAL)
    break_table(site.db, "website_listings")
    assert site.check(DAY1) == 3
    assert WEBSITE_ERROR in capsys.readouterr().err.splitlines()


FAILURES = {
    "a-listing-of-the-last-brand": [("website_listings", ("INSERT", "UPDATE"), "NEW.auction_id = 'u9'")],
    "removing-a-listing": [("website_listings", ("DELETE",), None)],
    "first-added": [("website_first_added", ("INSERT",), None)],
    "state": [("website_state", ("INSERT", "UPDATE"), None)],
}


@pytest.mark.parametrize("failure", FAILURES)
def test_rc34_c9_a_failed_website_step_changes_nothing_at_all(site, capsys, failure):
    site.check(DAY1)
    before = snapshot(site.db)
    state_before = state(site.db)
    next_day(site)
    # every kind of change at once: a new price, a removal, a listing not found, and new listings
    site.yahoo.pages[RICK] = page_of(item("r1", price=44000), item("r2", bids=0), item("r8"))
    site.yahoo.pages[KAPITAL] = page_of(item("k1", price=4500))
    site.yahoo.pages[UNDERCOVER] = page_of(item("u1", price=25000), item("u2", price=12000), item("u9", price=9000))
    for table, operations, when in FAILURES[failure]:
        break_table(site.db, table, operations=operations, when=when)
    assert site.check(DAY2) == 3
    assert WEBSITE_ERROR in capsys.readouterr().err.splitlines()
    assert snapshot(site.db) == before
    assert state(site.db) == state_before

    repair(site.db)
    next_day(site, hours=1)
    assert site.check(DAY2) == 0
    stored = listing_rows(site.db)
    assert stored[(RICK, "r1")]["price_yen"] == 44000 and (RICK, "r2") not in stored
    assert stored[(KAPITAL, "k2")]["missing"] == 1 and (UNDERCOVER, "u9") in stored


# ---------------------------------------------------------------- settled after the first tests were written


def test_rc34_an_expired_row_of_a_failed_brand_is_deleted_when_another_brand_was_read(site):
    site.yahoo.pages[KAPITAL] = page_of(
        # a flea market row: since RC-35a an ended auction row waits for its page instead
        item("k1", end=(site.clock.now + timedelta(hours=2)).isoformat(), isFleamarketItem=True), item("k2"),
    )
    site.check(DAY1)
    next_day(site)
    offline(site, KAPITAL)
    assert site.check(DAY2) == 3
    kapital = {auction for brand, auction in listing_rows(site.db) if brand == KAPITAL}
    assert kapital == {"k2"}


def test_rc34_a_listing_without_an_end_time_that_is_not_found_is_deleted(site):
    site.yahoo.pages[RICK] = page_of(item("r1", end=None), item("r2"))
    site.check(DAY1)
    next_day(site)
    site.yahoo.pages[RICK] = page_of()
    site.check(DAY2)
    rick = {auction: row["missing"] for (brand, auction), row in listing_rows(site.db).items() if brand == RICK}
    assert rick == {"r2": 1}


def test_rc34_a_dry_run_changes_no_website_row_even_with_the_day(site, monkeypatch):
    monkeypatch.setenv("RAINCHECK_DRY_RUN", "1")
    site.check(DAY1)
    assert snapshot(site.db) == EMPTY


def test_rc34_a_check_with_a_failed_brand_allows_an_update_after_one_hour(site):
    offline(site, KAPITAL)
    assert site.check(DAY1) == 3
    assert instant(state(site.db)["next_update_at"]) == site.clock.now + timedelta(hours=1)


def test_rc34_a_check_in_which_every_brand_failed_moves_the_next_update_and_no_day(site):
    site.check(DAY1)
    next_day(site)
    offline(site, *BRANDS)
    assert site.check(DAY2) == 1
    assert instant(state(site.db)["next_update_at"]) == site.clock.now + timedelta(hours=1)
    assert state(site.db)["check_day"] == DAY1


def test_rc34_an_extended_auction_stays_with_its_new_end_time(site):
    old_end = site.clock.now + timedelta(hours=2)
    site.yahoo.pages[RICK] = page_of(item("r1", end=old_end.isoformat()))
    site.check(DAY1)
    next_day(site)
    new_end = site.clock.now + timedelta(hours=1)
    site.yahoo.pages[RICK] = page_of(item("r1", end=new_end.isoformat()))
    site.check(DAY2)
    assert instant(listing_rows(site.db)[(RICK, "r1")]["end_time"]) == new_end


def test_rc34_read_at_is_when_the_read_finished(site, monkeypatch):
    import watch.yahoo_source as source

    def slow_page(url):
        site.clock.forward(minutes=1)
        return site.yahoo(url)

    monkeypatch.setattr(source, "fetch_page", slow_page)
    site.check(DAY1)
    assert min(instant(row["read_at"]) for row in listing_rows(site.db).values()) > NOW


def test_rc34_an_update_problem_stays_until_a_check_in_which_every_brand_worked(site):
    site.check(DAY1)
    with contextlib.closing(sqlite3.connect(site.db)) as conn:
        conn.execute("UPDATE website_state SET problem = 'some' WHERE id = 1")
        conn.commit()
    next_day(site)
    offline(site, KAPITAL)
    site.check(DAY2)
    assert state(site.db)["problem"] == "some"
    site.yahoo.pages = default_pages()
    site.retry(DAY2)
    assert state(site.db)["problem"] is None
