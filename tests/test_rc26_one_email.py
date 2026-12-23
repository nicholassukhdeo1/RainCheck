"""RC-26: one daily email for every brand (docs/specs/RC-26-one-daily-email.md, D88 and D89).

Three brands are watched. Yahoo's pages are fake and chosen by the brand ID in the request, the sender and the
photos are fakes, and the database is a fresh temporary file. Nothing touches the network.
"""
import contextlib
import io
import itertools
import json
import re
from datetime import timedelta
from pathlib import Path

import pytest
import requests

from rc24b_config import config_data, install_test_config, render_toml
from rc24c1_helpers import (
    NOW, RUN_DATES, PhotoFactory, Sender, db_rows, emailed, html_facts, patch_photos, patch_sender, run_count,
    with_bids_record,
)
from rc24_pages import make_page, make_record

RICK, KAPITAL, UNDERCOVER = "103538", "106095", "103696"
ALL = ["--all-brands"]
EMAIL = ALL + ["--email"]
PAGES = {
    RICK: [("r1", 5, 23000), ("r2", 2, 12)],
    KAPITAL: [("k1", 14, 3630), ("k2", 5, 2860)],
    UNDERCOVER: [("u1", 20, 21000), ("u2", 16, 11000), ("u3", 14, 3300)],  # u3 is below Undercover's minimum
}
BY_BIDS = ["u1", "u2", "k1", "r1", "k2", "r2"]  # r1 and k2 tie at 5 bids: config order decides


def three_brands():
    data = config_data()
    data["brands"]["kapital"] = {"name": "Kapital", "yahoo_brand_id": KAPITAL}
    data["brands"]["undercover"] = {"name": "Undercover", "yahoo_brand_id": UNDERCOVER, "min_price_yen": 8000}
    return data


def page(rows, zero_bids=10):
    records = [with_bids_record(*row, title=f"title {row[0]}") for row in rows]
    records += [make_record(auctionId=f"z{n}", title=f"zero {n}", bidCount=0) for n in range(zero_bids)]
    return make_page(records)


class Yahoo:
    """A page per brand; an exception in `pages` is raised instead."""

    def __init__(self):
        self.pages = {brand: page(rows) for brand, rows in PAGES.items()}
        self.calls = []

    def __call__(self, url):
        brand = re.search(r"brand_id=(\d+)", url).group(1)
        self.calls.append(brand)
        answer = self.pages[brand]
        if isinstance(answer, BaseException):
            raise answer
        return answer


@pytest.fixture
def env(monkeypatch, tmp_path):
    import db
    import watch.yahoo_source as source
    import watch_run

    install_test_config(monkeypatch, tmp_path, render_toml(three_brands()))
    ticks = itertools.count()
    monkeypatch.setattr(watch_run, "_utc_now", lambda: NOW + timedelta(seconds=next(ticks)))
    monkeypatch.delenv("RAINCHECK_DRY_RUN", raising=False)
    yahoo = Yahoo()
    monkeypatch.setattr(source, "fetch_page", yahoo)
    with contextlib.redirect_stdout(io.StringIO()):
        db.init_db()
    return type("Env", (), {
        "yahoo": yahoo,
        "sender": patch_sender(monkeypatch, Sender()),
        "photos": patch_photos(monkeypatch, PhotoFactory()),
        "db": Path(db.get_db_path()),
        "run": staticmethod(watch_run.main),
    })


def ids_in(text):
    return re.findall(r"/jp/auction/(\w+)$", text, re.MULTILINE)


def marked(env):
    return {brand: [auction_id for auction_id, _ in emailed(env.db, brand)] for brand in PAGES}


NOTHING = {brand: [] for brand in PAGES}


# ---------------------------------------------------------------- one email


def test_every_brand_goes_out_in_one_email_most_bids_first_across_brands(env, capsys):
    assert env.run(EMAIL) == 0
    (sent,) = env.sender.calls
    assert re.fullmatch(r"RainCheck: 6 listings with bids - (\d{4}-\d{2}-\d{2})", sent.subject).group(1) in RUN_DATES
    assert ids_in(sent.text) == BY_BIDS
    html = html_facts(sent.html)
    assert [html.text.index(f"title {auction_id}") for auction_id in BY_BIDS] == sorted(
        html.text.index(f"title {auction_id}") for auction_id in BY_BIDS
    )
    assert len(html.imgs) == len(sent.inline_images) == 6
    assert "email brands=3 new=6 already_emailed=0 no_photo=0 failed_brands=0 result=sent" in capsys.readouterr().out


def test_every_row_names_its_brand_in_both_bodies(env):
    env.run(EMAIL)
    (sent,) = env.sender.calls
    names = {"r": "Rick Owens", "k": "Kapital", "u": "Undercover"}
    blocks = [block for block in sent.text.split("\n\n") if "/jp/auction/" in block]
    assert [names[auction_id[0]] in block.splitlines()[1] for auction_id, block in zip(BY_BIDS, blocks)] == [True] * 6
    text = html_facts(sent.html).text
    for auction_id in BY_BIDS:
        before_title = text[: text.index(f"title {auction_id}")]
        assert before_title.rstrip().endswith(names[auction_id[0]])


def test_the_footer_has_one_line_of_counts_per_brand(env):
    env.run(EMAIL)
    (sent,) = env.sender.calls
    lines = [
        "Rick Owens: 12 listings read, 2 with bids. Removed: 0 women's, 0 negative keyword. Passed: 2, 0 emailed before.",
        "Kapital: 12 listings read, 2 with bids. Removed: 0 women's, 0 negative keyword. Passed: 2, 0 emailed before.",
        "Undercover: 13 listings read, 3 with bids. Removed: 0 women's, 0 negative keyword, 1 below ¥8,000. "
        "Passed: 2, 0 emailed before.",
    ]
    assert sent.text.splitlines()[-3:] == lines
    assert all(line in html_facts(sent.html).text for line in lines)


def test_each_brand_keeps_its_own_stored_run_review_page_and_marks(env):
    import watch.review_page as review_page

    env.run(EMAIL)
    assert db_rows(env.db, "SELECT yahoo_brand_id FROM watch_runs ORDER BY id") == [(RICK,), (KAPITAL,), (UNDERCOVER,)]
    assert emailed(env.db, RICK) == [("r1", 1), ("r2", 1)]
    assert emailed(env.db, KAPITAL) == [("k1", 2), ("k2", 2)]
    assert emailed(env.db, UNDERCOVER) == [("u1", 3), ("u2", 3)]
    pages = sorted(path.name for path in Path(review_page.REVIEW_DIR).glob("*.html"))
    assert [name.rsplit("-", 1)[1] for name in pages] == [f"{RICK}.html", f"{KAPITAL}.html", f"{UNDERCOVER}.html"]


def test_a_second_run_sends_only_what_is_new(env):
    env.run(EMAIL)
    env.yahoo.pages[KAPITAL] = page([("k1", 15, 4000), ("k3", 1, 500)])
    assert env.run(EMAIL) == 0
    assert ids_in(env.sender.calls[1].text) == ["k3"]
    assert "RainCheck: 1 listing with bids - " in env.sender.calls[1].subject
    assert "Kapital: 12 listings read, 2 with bids. Removed: 0 women's, 0 negative keyword. Passed: 2, 1 emailed before." in (
        env.sender.calls[1].text
    )


def test_when_no_brand_has_anything_new_one_short_email_is_sent(env, capsys):
    env.run(EMAIL)
    assert env.run(EMAIL) == 0
    second = env.sender.calls[1]
    assert second.subject.startswith("RainCheck: nothing new with bids - ")
    assert "No new listing with bids passed the checks." in second.text
    assert second.inline_images == ()
    assert "result=nothing_new" in capsys.readouterr().out


# ---------------------------------------------------------------- failures


@pytest.mark.parametrize("problem, reason", [
    (requests.ConnectionError("offline"), "Yahoo request failed (ConnectionError)"),
    (RuntimeError("a bug, with secret detail"), "unexpected RuntimeError"),
])
def test_one_broken_brand_does_not_stop_the_others_and_the_email_says_so_first(env, capsys, problem, reason):
    env.yahoo.pages[KAPITAL] = problem
    assert env.run(EMAIL) == 3
    (sent,) = env.sender.calls
    assert sent.text.splitlines()[0] == "Kapital could not be checked today."
    assert "Kapital could not be checked today." in html_facts(sent.html).text
    assert ids_in(sent.text) == ["u1", "u2", "r1", "r2"]
    assert "Kapital:" not in sent.text
    assert marked(env) == {RICK: ["r1", "r2"], KAPITAL: [], UNDERCOVER: ["u1", "u2"]}
    captured = capsys.readouterr()
    assert "failed_brands=1 result=sent" in captured.out
    # the reason is the last line, so the runner's notice, which shows the end of the output, always has it
    assert captured.err.splitlines()[-1] == f"Error: Kapital ({KAPITAL}) was not checked: {reason}"
    assert "secret detail" not in captured.out + captured.err


def test_the_broken_brands_listings_come_with_the_next_email(env):
    good = env.yahoo.pages[KAPITAL]
    env.yahoo.pages[KAPITAL] = requests.ConnectionError("offline")
    env.run(EMAIL)
    env.yahoo.pages[KAPITAL] = good
    assert env.run(EMAIL) == 0
    assert ids_in(env.sender.calls[1].text) == ["k1", "k2"]
    assert "could not be checked" not in env.sender.calls[1].text


def test_two_broken_brands_are_both_named(env):
    env.yahoo.pages[RICK] = env.yahoo.pages[KAPITAL] = requests.ConnectionError("offline")
    assert env.run(EMAIL) == 3
    assert env.sender.calls[0].text.splitlines()[0] == "Rick Owens and Kapital could not be checked today."


def test_when_every_brand_fails_nothing_is_sent_and_the_run_can_be_retried(env, capsys):
    for brand in PAGES:
        env.yahoo.pages[brand] = requests.ConnectionError("offline")
    assert env.run(EMAIL) == 1
    assert env.sender.calls == [] and run_count(env.db) == 0
    assert sum("was not checked: " in line for line in capsys.readouterr().err.splitlines()) == 3


@pytest.mark.parametrize("result", [False, RuntimeError("smtp")])
def test_a_refused_email_marks_nothing_for_any_brand_and_can_be_retried(env, result):
    env.sender.result = result
    assert env.run(EMAIL) == 1
    assert marked(env) == NOTHING
    env.sender.result = True
    assert env.run(EMAIL) == 0
    assert ids_in(env.sender.calls[-1].text) == BY_BIDS


def test_a_commit_that_fails_after_the_send_exits_4_and_marks_nothing(env, monkeypatch, capsys):
    import db

    real = db.recording_watch_emails

    @contextlib.contextmanager
    def failing(*args, **kwargs):
        with real(*args, **kwargs):
            yield
            raise OSError("disk full")

    monkeypatch.setattr(db, "recording_watch_emails", failing)
    assert env.run(EMAIL) == 4
    assert len(env.sender.calls) == 1
    assert marked(env) == NOTHING
    assert "result=sent_not_recorded" in capsys.readouterr().out


def test_all_marks_are_in_one_transaction(env):
    """While the email is being sent, another connection sees no brand marked yet."""
    seen = []
    env.sender.on_send = lambda: seen.append(marked(env))
    env.run(EMAIL)
    assert seen == [NOTHING]
    assert marked(env) == {RICK: ["r1", "r2"], KAPITAL: ["k1", "k2"], UNDERCOVER: ["u1", "u2"]}


def test_a_gate_error_in_one_brand_exits_3_and_shows_in_its_footer_line(env, monkeypatch, capsys):
    from watch.gates import MinPriceGate

    def broken(self, listing):
        raise KeyError("boom")

    monkeypatch.setattr(MinPriceGate, "check", broken)
    assert env.run(EMAIL) == 3
    assert "Undercover: 13 listings read, 3 with bids. Removed: 0 women's, 0 negative keyword, 0 below ¥8,000. 3 gate errors. " in (
        env.sender.calls[0].text
    )
    assert capsys.readouterr().err.splitlines()[-1] == f"Error: Undercover ({UNDERCOVER}) had 3 gate errors"


def test_an_unacknowledged_review_page_failure_still_nags_and_exits_3(env):
    import watch.review_latch as latch

    failure = {"started_at": "2026-11-28T13:00:00+00:00", "yahoo_brand_id": RICK, "run_id": 1, "error": "PermissionError"}
    Path(latch.MARKER_PATH).write_text(json.dumps({"format": 1, "failures": [failure]}) + "\n", encoding="utf-8")
    assert env.run(EMAIL) == 3
    assert env.sender.calls[0].subject.startswith("RainCheck: REVIEW PAGE MISSING SINCE 2026-11-28 - 6 listings")


def test_a_review_page_that_cannot_be_written_for_an_early_brand_is_not_forgotten(env, monkeypatch):
    import watch.review_page as review_page

    real = review_page.write_review_page

    def write(page_html, *, yahoo_brand_id, started_at):
        if yahoo_brand_id == RICK:
            raise PermissionError("denied")
        return real(page_html, yahoo_brand_id=yahoo_brand_id, started_at=started_at)

    monkeypatch.setattr(review_page, "write_review_page", write)
    assert env.run(EMAIL) == 3
    assert "REVIEW PAGE MISSING SINCE" in env.sender.calls[0].subject


@pytest.mark.parametrize("marker_fails_for", [{RICK}, {RICK, KAPITAL}])
def test_page_failures_that_no_file_can_hold_still_count_for_the_whole_run(env, monkeypatch, capsys, marker_fails_for):
    import watch.review_latch as latch
    import watch.review_page as review_page

    real_add, real_write = latch.add_review_failure, review_page.write_review_page

    def write(page_html, *, yahoo_brand_id, started_at):
        if yahoo_brand_id != UNDERCOVER:
            raise PermissionError("denied")
        return real_write(page_html, yahoo_brand_id=yahoo_brand_id, started_at=started_at)

    def add(failure):
        if failure.yahoo_brand_id in marker_fails_for:
            raise PermissionError("denied")
        real_add(failure)

    monkeypatch.setattr(review_page, "write_review_page", write)
    monkeypatch.setattr(latch, "add_review_failure", add)
    assert env.run(EMAIL) == 3
    assert "REVIEW PAGE MISSING SINCE" in env.sender.calls[0].subject
    funnels = [line for line in capsys.readouterr().out.splitlines() if line.startswith("funnel ")]
    assert [re.search(r"unacked_review_failures=(\d)", line).group(1) for line in funnels] == ["1", "2", "2"]


def test_the_failed_brand_comes_before_the_review_page_nag(env):
    import watch.review_latch as latch

    failure = {"started_at": "2026-11-28T13:00:00+00:00", "yahoo_brand_id": RICK, "run_id": 1, "error": "PermissionError"}
    Path(latch.MARKER_PATH).write_text(json.dumps({"format": 1, "failures": [failure]}) + "\n", encoding="utf-8")
    env.yahoo.pages[KAPITAL] = requests.ConnectionError("offline")
    env.run(EMAIL)
    lines = env.sender.calls[0].text.splitlines()
    assert lines[0] == "Kapital could not be checked today."
    assert lines[2].startswith("REVIEW PAGE MISSING SINCE 2026-11-28")


# ---------------------------------------------------------------- unusual input


def test_a_listing_under_two_brands_has_one_row_that_names_both(env, capsys):
    # RC-28: one row, one photo, one in the subject's count
    env.yahoo.pages[KAPITAL] = page([("r1", 5, 23000)])
    assert env.run(EMAIL) == 0
    (sent,) = env.sender.calls
    assert ids_in(sent.text) == ["u1", "u2", "r1", "r2"]
    assert sent.subject.startswith("RainCheck: 4 listings with bids - ")
    assert "   Rick Owens, Kapital" in sent.text.splitlines()
    assert "Rick Owens, Kapital" in html_facts(sent.html).text
    assert len(env.photos.calls) == 4
    assert sorted(photo.cid for photo in sent.inline_images) == ["photo-r1", "photo-r2", "photo-u1", "photo-u2"]
    assert "Photo unavailable" not in sent.text
    assert " new=4 already_emailed=0 no_photo=0 " in capsys.readouterr().out
    # both brands still say what they found, and both remember it was emailed
    assert "Kapital: 11 listings read, 1 with bids. Removed: 0 women's, 0 negative keyword. Passed: 1, 0 emailed before." in sent.text
    assert marked(env) == {RICK: ["r1", "r2"], KAPITAL: ["r1"], UNDERCOVER: ["u1", "u2"]}


def test_a_shared_row_shows_what_the_first_brand_read(env):
    env.yahoo.pages[KAPITAL] = page([("r1", 99, 77777)])
    assert env.run(EMAIL) == 0
    (sent,) = env.sender.calls
    assert ids_in(sent.text) == ["u1", "u2", "r1", "r2"]  # still sorted by Rick Owens' 5 bids
    assert "   5 bids\n   Current price ¥23,000" in sent.text
    assert "77,777" not in sent.text and "99 bids" not in sent.text


def test_the_log_counts_a_shared_listing_once_on_both_days(env, capsys):
    env.yahoo.pages[KAPITAL] = page([("r1", 5, 23000)])
    env.run(EMAIL)
    assert " new=4 already_emailed=0 " in capsys.readouterr().out
    env.run(EMAIL)
    assert " new=0 already_emailed=4 " in capsys.readouterr().out


def test_a_listing_under_two_brands_without_a_photo_is_counted_once(env, capsys):
    env.yahoo.pages[KAPITAL] = page([("r1", 5, 23000)])
    env.photos.missing = ("r1",)
    assert env.run(EMAIL) == 0
    assert env.sender.calls[0].text.count("Photo unavailable") == 1
    assert " new=4 already_emailed=0 no_photo=1 " in capsys.readouterr().out


def test_a_listing_emailed_for_one_brand_is_not_emailed_again_for_another(env):
    assert env.run(EMAIL) == 0
    # the next day a second brand finds a listing that went out under Rick Owens
    env.yahoo.pages[KAPITAL] = page([("r1", 6, 24000), ("k9", 1, 500)])
    assert env.run(EMAIL) == 0
    assert ids_in(env.sender.calls[1].text) == ["k9"]
    assert "Kapital: 12 listings read, 2 with bids. Removed: 0 women's, 0 negative keyword. Passed: 2, 1 emailed before." in (
        env.sender.calls[1].text
    )
    # the same rule for one brand's own email
    env.yahoo.pages[KAPITAL] = page([("r2", 6, 24000)])
    assert env.run(["--yahoo-brand-id", KAPITAL, "--email"]) == 0
    assert ids_in(env.sender.calls[2].text) == []


def test_a_preview_also_shows_a_listing_under_two_brands_once(env, capsys):
    env.yahoo.pages[KAPITAL] = page([("r1", 5, 23000)])
    assert env.run(ALL + ["--preview"]) == 0
    assert ids_in(capsys.readouterr().out).count("r1") == 1


def test_a_brand_name_cannot_break_the_email():
    from datetime import date

    from watch.bids_email import BrandListings, PageSummary, build_daily_email
    from watch.yahoo_source import parse_page

    summary = PageSummary(
        listings_read=100, zero_bid_count=99, with_bids_count=1, womens_removed=0, keyword_removed=0,
        gate_error_count=0, passed_count=1, already_emailed_count=0, invalid_count=2, page_cap_reached=True,
    )
    listings = tuple(parse_page(page([("x1", 3, 100)], zero_bids=0)).listings)
    email = build_daily_email(
        [BrandListings("A&B <x>\nSubject: y", listings, summary)], {}, failed_brands=["C&D <z>"],
        run_date=date(2026, 12, 22), created_at=NOW, nag_subject=None, nag_line=None,
        item_types={},
    )
    assert "<x>" not in email.html and "<z>" not in email.html
    assert email.html.count("A&amp;B &lt;x&gt; Subject: y") == 2  # the row and the footer
    assert "   A&B <x> Subject: y" in email.text.splitlines()
    assert email.text.splitlines()[-1] == (
        "A&B <x> Subject: y: 100 listings read, 1 with bids. Removed: 0 women's, 0 negative keyword. "
        "Passed: 1, 0 emailed before. 2 records could not be read and were skipped. "
        "The page limit was reached, so listings past it were not read."
    )


# ---------------------------------------------------------------- photos


def test_each_brand_gets_its_own_photo_budget(env, monkeypatch):
    import listing_images

    budgets = []
    real = listing_images.image_budget

    @contextlib.contextmanager
    def counting():
        budgets.append(len(env.photos.calls))
        with real() as budget:
            yield budget

    monkeypatch.setattr(listing_images, "image_budget", counting)
    env.run(EMAIL)
    assert budgets == [0, 2, 4]


def test_the_photo_size_limit_covers_the_whole_email(env, monkeypatch):
    import watch_run

    monkeypatch.setattr(watch_run, "MAX_PHOTO_BYTES", 40)  # each fake photo is 12 bytes: three fit
    env.run(EMAIL)
    (sent,) = env.sender.calls
    assert len(sent.inline_images) == 3
    assert sent.text.count("Photo unavailable") == 3


# ---------------------------------------------------------------- previews, dry run, and flags


def test_a_preview_shows_every_brand_and_stores_and_sends_nothing(env, capsys):
    assert env.run(ALL + ["--preview"]) == 0
    out = capsys.readouterr().out
    assert "Subject: RainCheck PREVIEW: 6 listings with bids - " in out
    assert ids_in(out) == BY_BIDS
    assert env.sender.calls == [] and run_count(env.db) == 0


def test_a_preview_names_a_brand_that_could_not_be_checked(env, capsys):
    env.yahoo.pages[KAPITAL] = requests.ConnectionError("offline")
    assert env.run(ALL + ["--preview"]) == 3
    assert "Kapital could not be checked today." in capsys.readouterr().out.splitlines()


def test_a_sent_preview_is_labeled_and_marks_nothing(env):
    assert env.run(ALL + ["--send-preview"]) == 0
    (sent,) = env.sender.calls
    assert sent.subject.startswith("RainCheck PREVIEW: 6 listings with bids - ")
    assert run_count(env.db) == 0 and marked(env) == NOTHING


def test_a_dry_run_prints_the_email_and_marks_nothing(env, monkeypatch, capsys):
    monkeypatch.setenv("RAINCHECK_DRY_RUN", "1")
    assert env.run(EMAIL) == 0
    assert marked(env) == NOTHING
    assert "result=dry_run" in capsys.readouterr().out


def test_without_an_email_flag_every_brand_is_stored_and_nothing_is_sent(env, capsys):
    assert env.run(ALL) == 0
    assert run_count(env.db) == 3 and env.sender.calls == []
    assert [line.split()[1] for line in capsys.readouterr().out.splitlines() if line.startswith("funnel ")] == [
        f"brand={RICK}", f"brand={KAPITAL}", f"brand={UNDERCOVER}",
    ]


@pytest.mark.parametrize("argv", [ALL + ["--ack"], ALL + ["--yahoo-brand-id", RICK], EMAIL + ["--preview"]])
def test_all_brands_cannot_be_combined_with_another_mode(env, argv):
    with pytest.raises(SystemExit) as error:
        env.run(argv)
    assert error.value.code == 2
    assert env.yahoo.calls == []


def test_one_brand_can_still_be_run_alone_with_its_own_email(env):
    assert env.run(["--yahoo-brand-id", KAPITAL, "--email"]) == 0
    assert " - Kapital - " in env.sender.calls[0].subject
    assert env.yahoo.calls == [KAPITAL]
