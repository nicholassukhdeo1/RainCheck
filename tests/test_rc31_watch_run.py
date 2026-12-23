"""RC-31: watch_run.py's --failed-file and --retry, and the retry email (docs/specs/RC-31-retry-failed-brand.md).

The three brands of the RC-26 tests are watched. Yahoo's pages, the sender, and the photos are fakes,
and the database is a fresh temporary file. Nothing touches the network.
"""
import json
import os
from datetime import date
from pathlib import Path

import pytest
import requests

from rc24c1_helpers import NOW, html_facts, run_count
from test_rc26_one_email import (  # noqa: F401  (env is a fixture)
    EMAIL, KAPITAL, PAGES, RICK, UNDERCOVER, NOTHING, env, ids_in, marked, page,
)

OFFLINE = requests.ConnectionError("offline")


def by_bids(rows):
    """Yahoo's page is sorted by bids, and a page in another order is refused."""
    return sorted(rows, key=lambda row: -row[1])


@pytest.fixture
def failed_file(tmp_path):
    folder = tmp_path / "state" / "stamps"
    folder.mkdir(parents=True)
    return folder / "2026-12-22.watch-failed.json"


def first_args(path):
    return EMAIL + ["--failed-file", str(path)]


def retry_args(path):
    return EMAIL + ["--retry", "--failed-file", str(path)]


def read_ids(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_ids(path, ids):
    path.write_text(json.dumps({"yahoo_brand_ids": ids}), encoding="utf-8")


def lose(env, *brands):
    for brand in brands:
        env.yahoo.pages[brand] = OFFLINE


def recover(env, *brands):
    for brand in brands:
        env.yahoo.pages[brand] = page(PAGES[brand])


# ---------------------------------------------------------------- the file


def test_rc31_c1_a_failed_brand_is_written_to_the_file_after_the_email_is_sent(env, failed_file):
    lose(env, RICK)
    existed_at_send = []
    env.sender.on_send = lambda: existed_at_send.append(failed_file.exists())
    assert env.run(first_args(failed_file)) == 3
    (sent,) = env.sender.calls
    assert sent.subject.startswith("RainCheck: 4 listings with bids - ")
    assert existed_at_send == [False]
    assert read_ids(failed_file) == {"yahoo_brand_ids": [RICK]}
    assert sorted(path.name for path in failed_file.parent.iterdir()) == [failed_file.name]


def test_rc31_c1_two_failed_brands_are_written_in_config_order(env, failed_file):
    lose(env, KAPITAL, RICK)
    assert env.run(first_args(failed_file)) == 3
    assert read_ids(failed_file) == {"yahoo_brand_ids": [RICK, KAPITAL]}


def test_rc31_c1_the_file_is_written_by_renaming_a_temporary_file_into_place(env, failed_file, monkeypatch):
    renamed = []
    real = os.replace

    def spy(src, dst, *args, **kwargs):
        renamed.append((str(src), str(dst)))
        return real(src, dst, *args, **kwargs)

    monkeypatch.setattr(os, "replace", spy)
    lose(env, RICK)
    env.run(first_args(failed_file))
    assert [dst for src, dst in renamed if dst == str(failed_file) and src != dst] == [str(failed_file)]


def test_rc31_c2_no_file_when_every_brand_works(env, failed_file):
    assert env.run(first_args(failed_file)) == 0
    assert not failed_file.exists()


def test_rc31_c2_no_file_when_no_brand_works(env, failed_file):
    lose(env, *PAGES)
    assert env.run(first_args(failed_file)) == 1
    assert env.sender.calls == [] and not failed_file.exists()


@pytest.mark.parametrize("result", [False, RuntimeError("smtp")])
def test_rc31_c2_no_file_when_the_email_is_not_sent(env, failed_file, result):
    lose(env, RICK)
    env.sender.result = result
    assert env.run(first_args(failed_file)) == 1
    assert not failed_file.exists()


def test_rc31_c2_no_file_in_a_dry_run(env, failed_file, monkeypatch):
    monkeypatch.setenv("RAINCHECK_DRY_RUN", "1")
    lose(env, RICK)
    assert env.run(first_args(failed_file)) == 3
    assert not failed_file.exists()
    assert "will try again" not in env.sender.calls[-1].text


def test_rc31_c13_a_file_that_cannot_be_written_keeps_exit_3_and_is_said_in_the_output(env, tmp_path, capsys):
    blocker = tmp_path / "not-a-folder"
    blocker.write_text("", encoding="utf-8")
    lose(env, RICK)
    assert env.run(first_args(blocker / "failed.json")) == 3
    assert len(env.sender.calls) == 1
    captured = capsys.readouterr()
    output = captured.out + captured.err
    assert "not be retried" in output or "not be tried again" in output, output


# ---------------------------------------------------------------- the words in the first email


def test_rc31_c14_the_first_email_promises_a_retry(env, failed_file):
    lose(env, RICK)
    env.run(first_args(failed_file))
    (sent,) = env.sender.calls
    line = "Rick Owens could not be checked today. RainCheck will try again within the next hours."
    assert sent.text.splitlines()[0] == line
    assert line in html_facts(sent.html).text


def test_rc31_c17_without_failed_file_the_email_reads_as_before(env):
    lose(env, RICK)
    assert env.run(EMAIL) == 3
    assert env.sender.calls[0].text.splitlines()[0] == "Rick Owens could not be checked today."
    assert "try again" not in env.sender.calls[0].text


def test_rc31_c17_a_run_without_failures_is_the_same_with_the_option(env, failed_file):
    assert env.run(first_args(failed_file)) == 0
    (sent,) = env.sender.calls
    assert sent.subject.startswith("RainCheck: 6 listings with bids - ")
    assert "try again" not in sent.text and "RETRY" not in sent.subject
    assert env.yahoo.calls == [RICK, KAPITAL, UNDERCOVER]


# ---------------------------------------------------------------- --retry


def test_rc31_c3_c4_a_retry_checks_only_the_listed_brand_and_removes_the_file(env, failed_file):
    lose(env, RICK)
    env.run(first_args(failed_file))
    recover(env, RICK)
    env.yahoo.calls.clear()
    assert env.run(retry_args(failed_file)) == 0
    assert env.yahoo.calls == [RICK]
    retry = env.sender.calls[1]
    assert retry.subject.startswith("RainCheck RETRY: 2 listings with bids - Rick Owens - ")
    assert retry.text.splitlines()[0] == "These brands could not be checked in today's first run: Rick Owens."
    assert ids_in(retry.text) == ["r1", "r2"]
    assert "Kapital" not in retry.text and "Undercover" not in retry.text
    assert not failed_file.exists()


def test_rc31_c5_a_retry_never_repeats_an_emailed_listing(env, failed_file):
    env.yahoo.pages[KAPITAL] = page(by_bids(PAGES[KAPITAL] + [("shared", 30, 5000)]))
    lose(env, RICK)
    env.run(first_args(failed_file))
    env.yahoo.pages[RICK] = page(by_bids(PAGES[RICK] + [("shared", 30, 5000)]))
    env.run(retry_args(failed_file))
    assert ids_in(env.sender.calls[1].text) == ["r1", "r2"]


def test_rc31_c7_a_retry_writes_back_only_the_brands_that_still_fail(env, failed_file):
    lose(env, RICK, KAPITAL)
    env.run(first_args(failed_file))
    recover(env, RICK)
    assert env.run(retry_args(failed_file)) == 3
    assert read_ids(failed_file) == {"yahoo_brand_ids": [KAPITAL]}
    retry = env.sender.calls[1]
    assert retry.subject.startswith("RainCheck RETRY: 2 listings with bids - Rick Owens - ")
    assert "Kapital still could not be checked." in retry.text
    assert "will try again" not in retry.text


def test_rc31_c8_a_retry_in_which_every_brand_fails_sends_nothing_and_keeps_the_file(env, failed_file):
    lose(env, RICK, KAPITAL)
    write_ids(failed_file, [RICK, KAPITAL])
    assert env.run(retry_args(failed_file)) == 1
    assert env.yahoo.calls == [RICK, KAPITAL]
    assert env.sender.calls == [] and marked(env) == NOTHING
    assert read_ids(failed_file) == {"yahoo_brand_ids": [RICK, KAPITAL]}


def test_rc31_c8_a_retry_whose_email_is_not_sent_keeps_the_file(env, failed_file):
    write_ids(failed_file, [RICK])
    env.sender.result = False
    assert env.run(retry_args(failed_file)) == 1
    assert len(env.sender.calls) == 1
    assert read_ids(failed_file) == {"yahoo_brand_ids": [RICK]}
    assert marked(env) == NOTHING


def test_rc31_c10_a_retry_that_finds_nothing_new_sends_the_short_email(env, failed_file):
    write_ids(failed_file, [RICK])
    env.yahoo.pages[RICK] = page([])
    assert env.run(retry_args(failed_file)) == 0
    (sent,) = env.sender.calls
    assert sent.subject.startswith("RainCheck RETRY: nothing new with bids - Rick Owens - ")
    assert sent.text.splitlines()[0] == "These brands could not be checked in today's first run: Rick Owens."
    assert not failed_file.exists()


def test_rc31_c11_a_retry_sent_but_not_recorded_exits_4_and_updates_the_file(env, failed_file, monkeypatch):
    import contextlib

    import db

    real = db.recording_watch_emails

    @contextlib.contextmanager
    def commit_fails(marks, when):
        with real(marks, when):
            yield
            raise RuntimeError("commit failed")

    monkeypatch.setattr(db, "recording_watch_emails", commit_fails)
    write_ids(failed_file, [RICK, KAPITAL])
    lose(env, KAPITAL)
    assert env.run(retry_args(failed_file)) == 4
    assert len(env.sender.calls) == 1
    assert read_ids(failed_file) == {"yahoo_brand_ids": [KAPITAL]}


def test_rc31_c12_a_brand_that_left_the_config_is_ignored(env, failed_file):
    write_ids(failed_file, ["999999", RICK])
    assert env.run(retry_args(failed_file)) == 0
    assert env.yahoo.calls == [RICK]
    assert not failed_file.exists()


@pytest.mark.parametrize("content", [None, "", '{"yahoo_brand_ids": []}'], ids=["missing", "zero-bytes", "empty-list"])
def test_rc31_c12_a_retry_with_nothing_listed_fetches_and_sends_nothing(env, failed_file, content):
    if content is not None:
        failed_file.write_text(content, encoding="utf-8")
    env.run(retry_args(failed_file))  # the exit code is not pinned
    assert env.yahoo.calls == [] and env.sender.calls == []


@pytest.mark.parametrize("content", ["not json {", "[]", '{"yahoo_brand_ids": "103538"}', '{"yahoo_brand_ids": [103538]}'])
def test_rc31_c12_a_retry_with_a_damaged_file_fails_without_a_fetch(env, failed_file, capsys, content):
    failed_file.write_text(content, encoding="utf-8")
    assert env.run(retry_args(failed_file)) == 1
    assert env.yahoo.calls == [] and env.sender.calls == [] and run_count(env.db) == 0
    captured = capsys.readouterr()
    assert "Error" in captured.err and "Traceback" not in captured.err


# ---------------------------------------------------------------- refused arguments


@pytest.mark.parametrize(
    "argv, named",
    [
        (["--retry"], "--retry"),
        (["--all-brands", "--retry", "--failed-file", "f.json"], "--retry"),
        (["--all-brands", "--email", "--retry"], "--retry"),
        (["--yahoo-brand-id", RICK, "--email", "--retry", "--failed-file", "f.json"], "--"),
        (["--all-brands", "--preview", "--retry", "--failed-file", "f.json"], "--"),
        (["--all-brands", "--send-preview", "--retry", "--failed-file", "f.json"], "--"),
        (["--ack", "--retry", "--failed-file", "f.json"], "--"),
        (["--all-brands", "--failed-file", "f.json"], "--failed-file"),
        (["--all-brands", "--preview", "--failed-file", "f.json"], "--failed-file"),
        (["--yahoo-brand-id", RICK, "--email", "--failed-file", "f.json"], "--failed-file"),
        (["--ack", "--failed-file", "f.json"], "--failed-file"),
    ],
)
def test_rc31_c16_the_new_options_are_refused_without_their_partners_before_any_fetch(env, capsys, argv, named):
    with pytest.raises(SystemExit) as stopped:
        env.run(argv)
    assert stopped.value.code == 2
    assert env.yahoo.calls == [] and env.sender.calls == []
    error = capsys.readouterr().err
    # refused because of the rule, not because the parser has never heard of the option
    assert "unrecognized arguments" not in error
    assert named in error


# ---------------------------------------------------------------- the email builder


def build(**kwargs):
    from watch import bids_email

    summary = bids_email.PageSummary(
        listings_read=0, zero_bid_count=0, with_bids_count=0, womens_removed=0, keyword_removed=0,
        gate_error_count=0, passed_count=0, already_emailed_count=0, invalid_count=0, page_cap_reached=False,
    )
    options = {
        "failed_brands": [], "run_date": date(2026, 12, 22), "created_at": NOW, "nag_subject": None,
        "nag_line": None, "item_types": {},
    }
    options.update(kwargs)
    return bids_email.build_daily_email([bids_email.BrandListings("Rick Owens", (), summary)], {}, **options)


@pytest.mark.parametrize("retried, names", [(["Rick Owens"], "Rick Owens"), (["Rick Owens", "Kapital"], "Rick Owens, Kapital")])
def test_rc31_c4_the_builder_names_the_retried_brands_in_the_subject(retried, names):
    assert build(retried_brands=retried).subject == f"RainCheck RETRY: nothing new with bids - {names} - 2026-12-22"


def test_rc31_c4_the_review_page_reminder_still_comes_first_after_retry():
    email = build(retried_brands=["Rick Owens"], nag_subject="REVIEW PAGE MISSING SINCE 2026-11-30")
    assert email.subject == (
        "RainCheck RETRY: REVIEW PAGE MISSING SINCE 2026-11-30 - nothing new with bids - Rick Owens - 2026-12-22"
    )


def test_rc31_c14_the_builder_adds_the_promise_only_with_will_retry():
    plain = build(failed_brands=["Rick Owens"])
    promised = build(failed_brands=["Rick Owens"], will_retry=True)
    assert plain.text.splitlines()[0] == "Rick Owens could not be checked today."
    assert promised.text.splitlines()[0] == (
        "Rick Owens could not be checked today. RainCheck will try again within the next hours."
    )
    assert plain.subject == promised.subject == "RainCheck: nothing new with bids - 2026-12-22"
