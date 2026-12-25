"""RC-38a criteria 8, 9, 43, and 44: the background sender, with a fake Gmail, clock, and wait.

What the sender can send in piece a, and how it gets its time, is written in rc38_helpers.
No test waits 30 seconds; the one that waits for the 5 seconds of a stop does so in real time.
"""
import threading
import time

import pytest

import db
from rc37a_helpers import query
from rc38_helpers import (
    ADDRESS, APP_PASSWORD, CODE, DAY, NOW, RECEIVER, SECOND, SENDER, FakeGmail, FakeTime, add_code_row,
    add_request_row, add_user_row, allow_email, code_in, codes, eventually, requests_, token,
)

OTHER = "second@example.com"
OTHER_CODE = "271828"


class Sending:
    def __init__(self, monkeypatch, path):
        allow_email(monkeypatch)
        self.db = path
        self.gmail = FakeGmail(monkeypatch)
        self.time = FakeTime().install(monkeypatch)
        self.logged = []
        self.mailers = []

    def start(self):
        import website_mail

        mailer = website_mail.Mailer(self.logged.append)
        self.mailers.append(mailer)
        return mailer

    def close(self):
        self.gmail.release()
        for mailer in self.mailers:
            mailer.stop()


@pytest.fixture
def sending(temp_db, monkeypatch):
    add_user_row(temp_db, ADDRESS)
    add_user_row(temp_db, OTHER)
    world = Sending(monkeypatch, temp_db)
    yield world
    world.close()


def settle():
    """A moment in which the sender would do what it should not."""
    time.sleep(0.2)


def timed(function):
    started = time.monotonic()
    function()
    return time.monotonic() - started


# ---------------------------------------------------------------- the email of a code


def test_rc38a_c08_a_code_is_sent_to_the_address_in_the_words_of_email_1(sending):
    mailer = sending.start()
    mailer.put("forgot", ADDRESS, CODE)
    eventually(lambda: sending.gmail.delivered, what="the email")
    (message,) = sending.gmail.delivered
    assert (message.sender, message.receivers) == (SENDER, [ADDRESS])
    assert message.header("To") == ADDRESS
    (sender,) = message.parsed["From"].addresses
    assert (sender.display_name, sender.addr_spec) == ("raincheck", SENDER)
    assert message.header("Subject") == "your raincheck code"
    sentences = (
        "your code is 483 920. it works for 15 minutes, in the browser where you asked for it.",
        "if you did not ask for it, ignore this email. never give the code to anybody.",
    )
    for sentence in sentences:
        assert sentence in message.words
        assert sentence in message.html_words
    assert code_in(message) == CODE
    eventually(lambda: "email sent" in sending.logged, what="the log line")
    assert RECEIVER not in message.parsed.as_string()


def test_rc38a_c08_a_code_that_starts_with_zeros_keeps_them(sending):
    sending.start().put("forgot", ADDRESS, "000042")
    eventually(lambda: sending.gmail.delivered, what="the email")
    assert "your code is 000 042." in sending.gmail.delivered[0].words


# ---------------------------------------------------------------- criterion 8


def test_rc38a_c08_put_returns_while_gmail_hangs(sending):
    mailer = sending.start()
    sending.gmail.hang()
    assert timed(lambda: mailer.put("forgot", ADDRESS, CODE)) < 1
    eventually(lambda: sending.gmail.attempts, what="the attempt")
    assert timed(lambda: mailer.put("forgot", OTHER, OTHER_CODE)) < 1
    assert sending.gmail.delivered == []
    sending.gmail.release()
    eventually(lambda: len(sending.gmail.delivered) == 2, what="both emails")
    assert sorted(m.receivers[0] for m in sending.gmail.delivered) == sorted([ADDRESS, OTHER])


def test_rc38a_c08_a_failed_email_is_tried_once_more_after_30_seconds(sending):
    sending.gmail.failures = 1
    sending.start().put("forgot", ADDRESS, CODE)
    sending.time.until_second_try_is_awaited()
    assert len(sending.gmail.attempts) == 1
    sending.time.forward(seconds=29)
    settle()
    assert len(sending.gmail.attempts) == 1, "tried again before 30 seconds"
    sending.time.forward(seconds=1)
    eventually(lambda: sending.gmail.delivered, what="the second try")
    assert len(sending.gmail.attempts) == 2
    assert code_in(sending.gmail.delivered[0]) == CODE
    eventually(lambda: "email sent" in sending.logged, what="the log line")


def test_rc38a_c08_after_two_failures_it_gives_up_says_so_and_sends_the_next_one(sending):
    sending.gmail.failures = 2
    mailer = sending.start()
    mailer.put("forgot", ADDRESS, CODE)
    sending.time.until_second_try_is_awaited()
    sending.time.forward(seconds=30)
    eventually(lambda: len(sending.gmail.attempts) == 2, what="the second try")
    eventually(lambda: "email not sent" in sending.logged, what="the log line")
    sending.time.forward(hours=2)
    settle()
    assert len(sending.gmail.attempts) == 2 and sending.gmail.delivered == []

    mailer.put("forgot", OTHER, OTHER_CODE)
    eventually(lambda: sending.gmail.delivered, what="the next email")
    assert sending.gmail.delivered[0].receivers == [OTHER]


def test_rc38a_c08_a_code_that_is_over_by_the_second_try_is_not_sent(sending):
    sending.gmail.failures = 1
    sending.start().put("forgot", ADDRESS, CODE)
    sending.time.until_second_try_is_awaited()
    sending.time.forward(minutes=15)
    settle()
    assert len(sending.gmail.attempts) == 1 and sending.gmail.delivered == []


def test_rc38a_c08_a_database_that_cannot_be_used_counts_as_a_failed_email(sending, monkeypatch, tmp_path):
    mailer = sending.start()
    with monkeypatch.context() as patch:
        patch.setenv("RAINCHECK_DB_PATH", str(tmp_path / "missing.db"))
        mailer.put("forgot", ADDRESS, CODE)
        sending.time.until_second_try_is_awaited()
    assert sending.gmail.attempts == []
    sending.time.forward(seconds=30)
    eventually(lambda: sending.gmail.delivered, what="the second try")
    assert sending.gmail.delivered[0].receivers == [ADDRESS]
    assert not (tmp_path / "missing.db").exists()
    logged = "\n".join(sending.logged)
    for private in (str(tmp_path), "missing.db", ADDRESS):
        assert private not in logged, private


@pytest.mark.parametrize(
    "name, value", [("SENDER_PASSWORD", None), ("SENDER_EMAIL", None), ("RAINCHECK_DRY_RUN", "1")]
)
def test_rc38a_c22_without_the_settings_or_in_a_dry_run_nothing_is_sent_or_printed(
    sending, monkeypatch, capfd, caplog, name, value
):
    with monkeypatch.context() as patch:
        if value is None:
            patch.delenv(name)
        else:
            patch.setenv(name, value)
        mailer = sending.start()
        mailer.put("forgot", ADDRESS, CODE)
        settle()
        sending.time.forward(seconds=30)
        settle()
    captured = capfd.readouterr()
    everything = captured.out + captured.err + caplog.text + "\n".join(sending.logged)
    for private in (ADDRESS, CODE, "483 920"):
        assert private not in everything
    assert sending.gmail.attempts == []
    # the sender is still alive
    sending.time.forward(seconds=30)
    mailer.put("forgot", OTHER, OTHER_CODE)
    eventually(lambda: sending.gmail.delivered, what="the next email")
    assert sending.gmail.delivered[-1].receivers == [OTHER]


def test_rc38a_c08_stop_ends_the_thread(sending):
    before = set(threading.enumerate())
    mailer = sending.start()
    assert set(threading.enumerate()) - before, "the sender has no thread of its own"
    assert timed(mailer.stop) < 1
    eventually(lambda: not set(threading.enumerate()) - before, what="the end of the thread")


def test_rc38a_c08_stop_does_not_wait_for_the_second_try(sending):
    before = set(threading.enumerate())
    sending.gmail.failures = 1
    mailer = sending.start()
    mailer.put("forgot", ADDRESS, CODE)
    sending.time.until_second_try_is_awaited()
    assert timed(mailer.stop) < 1
    eventually(lambda: not set(threading.enumerate()) - before, what="the end of the thread")


def test_rc38a_c08_stop_waits_for_the_email_that_is_being_sent(sending):
    sending.gmail.hang()
    mailer = sending.start()
    mailer.put("forgot", ADDRESS, CODE)
    eventually(lambda: sending.gmail.attempts, what="the attempt")
    release = threading.Timer(0.5, sending.gmail.release)
    release.start()
    try:
        assert 0.4 <= timed(mailer.stop) < 4
        assert len(sending.gmail.delivered) == 1
    finally:
        release.cancel()


def test_rc38a_c08_stop_waits_at_most_5_seconds_for_a_hanging_gmail(sending):
    sending.gmail.hang()
    mailer = sending.start()
    mailer.put("forgot", ADDRESS, CODE)
    eventually(lambda: sending.gmail.attempts, what="the attempt")
    assert 4 <= timed(mailer.stop) < 6.5


# ---------------------------------------------------------------- criterion 9


def old_rows(path, number, now):
    add_code_row(path, number, now - DAY - SECOND)
    add_request_row(path, f"old{number}@example.com", now - 31 * DAY, number=number)


def nothing_left(path):
    return codes(path) == [] and requests_(path) == []


def test_rc38a_c09_the_cleanup_runs_at_the_start(sending):
    old_rows(sending.db, 1, NOW)
    add_code_row(sending.db, 2, NOW)
    add_request_row(sending.db, "new@example.com", NOW, number=2)
    sending.start()
    eventually(lambda: len(codes(sending.db)) == 1 and len(requests_(sending.db)) == 1, what="the cleanup")
    assert requests_(sending.db)[0]["email"] == "new@example.com"


def test_rc38a_c09_the_cleanup_runs_again_every_hour(sending):
    old_rows(sending.db, 1, NOW)
    sending.start()
    eventually(lambda: nothing_left(sending.db), what="the first cleanup")
    eventually(lambda: sending.time.waiting is not None, what="the sender's wait")
    for number in (2, 3):
        old_rows(sending.db, number, sending.time.now)
        sending.time.forward(minutes=59, seconds=59)
        settle()
        assert not nothing_left(sending.db), "cleaned before an hour had passed"
        sending.time.forward(seconds=1)
        eventually(lambda: nothing_left(sending.db), what="the hourly cleanup")


def test_rc38a_c09_a_failed_cleanup_is_tried_again_the_next_hour_and_names_no_path(
    sending, monkeypatch, tmp_path
):
    old_rows(sending.db, 1, NOW)
    with monkeypatch.context() as patch:
        patch.setenv("RAINCHECK_DB_PATH", str(tmp_path / "missing.db"))
        sending.start()
        eventually(lambda: sending.time.waiting is not None, what="the sender's wait")
    assert str(tmp_path) not in "\n".join(sending.logged)
    sending.time.forward(hours=1)
    eventually(lambda: nothing_left(sending.db), what="the next cleanup")


# ---------------------------------------------------------------- criteria 43 and 44


def test_rc38a_c43_failures_leave_no_address_code_password_or_token_in_any_log_or_output(
    sending, capfd, caplog
):
    caplog.set_level("DEBUG")
    reference = "c0ffee" * 5 + "ab"
    add_request_row(sending.db, "waiting@example.com", NOW, number=1)
    add_code_row(sending.db, 1, NOW)
    sending.gmail.failures = 3
    mailer = sending.start()
    mailer.put("forgot", ADDRESS, CODE)
    sending.time.until_second_try_is_awaited()
    sending.time.forward(seconds=30)
    eventually(lambda: "email not sent" in sending.logged, what="the log line")
    mailer.put("forgot", OTHER, OTHER_CODE)
    eventually(lambda: len(sending.gmail.attempts) == 3, what="the third attempt")
    sending.time.until_second_try_is_awaited()
    sending.time.forward(seconds=30)
    eventually(lambda: sending.gmail.delivered, what="the second try")
    mailer.stop()

    captured = capfd.readouterr()
    everything = captured.out + captured.err + caplog.text + "\n".join(sending.logged)
    for private in (
        ADDRESS, OTHER, "waiting@example.com", SENDER, CODE, OTHER_CODE, "483 920", "271 828", APP_PASSWORD,
        token(1), reference,
    ):
        assert private not in everything, private


def test_rc38a_c44_the_only_outside_server_is_gmail(sending):
    sending.start().put("forgot", ADDRESS, CODE)
    eventually(lambda: sending.gmail.delivered, what="the email")
    assert sending.gmail.servers == [("smtp.gmail.com", 587, 30)]
    message = sending.gmail.delivered[0]
    assert "http" not in message.part("plain") and "http" not in message.part("html")
    assert query(sending.db, "SELECT COUNT(*) AS n FROM website_users")[0]["n"] == 2


# ---------------------------------------------------------------- who gets a code, and what cannot stop the thread


def test_rc38a_only_a_normal_account_that_forgot_gets_a_code(sending):
    add_user_row(sending.db, "admin@example.com", is_admin=True)
    mailer = sending.start()
    mailer.put("forgot", "admin@example.com", CODE)
    mailer.put("forgot", "nobody@example.com", CODE)
    mailer.put("create", OTHER, CODE)
    mailer.put("forgot", ADDRESS, OTHER_CODE)  # handed over last, so the others have been decided
    eventually(lambda: any(m.receivers == [ADDRESS] for m in sending.gmail.delivered), what="the last email")
    assert [m.receivers for m in sending.gmail.attempts if "your code is" in m.words] == [[ADDRESS]]


def test_rc38a_emails_go_out_in_the_order_they_were_handed_over(sending):
    mailer = sending.start()
    sending.gmail.hang()
    order = [ADDRESS, OTHER, ADDRESS, OTHER]
    for number, address in enumerate(order):
        mailer.put("forgot", address, f"00000{number}")
    sending.gmail.release()
    eventually(lambda: len(sending.gmail.delivered) == 4, what="the emails")
    assert [code_in(m) for m in sending.gmail.delivered] == ["000000", "000001", "000002", "000003"]


def test_rc38a_a_log_that_fails_sends_no_email_twice_and_does_not_end_the_thread(sending):
    import website_mail

    def broken(line):
        raise OSError("the disk is full")

    mailer = website_mail.Mailer(broken)
    sending.mailers.append(mailer)
    mailer.put("forgot", ADDRESS, CODE)
    mailer.put("forgot", OTHER, OTHER_CODE)
    eventually(lambda: len(sending.gmail.delivered) == 2, what="both emails")
    settle()
    assert [m.receivers for m in sending.gmail.attempts] == [[ADDRESS], [OTHER]]


def test_rc38a_a_failed_email_does_not_hold_up_others_and_still_waits_30_seconds(sending):
    mailer = sending.start()
    sending.gmail.failures = 1
    mailer.put("forgot", ADDRESS, CODE)
    sending.time.until_second_try_is_awaited()
    sending.time.forward(seconds=10)
    mailer.put("forgot", OTHER, OTHER_CODE)
    eventually(lambda: sending.gmail.delivered, what="the other person's email")
    assert [m.receivers for m in sending.gmail.delivered] == [[OTHER]]
    sending.time.forward(seconds=19)
    settle()
    assert len(sending.gmail.attempts) == 2, "tried again before 30 seconds"
    sending.time.forward(seconds=1)
    eventually(lambda: len(sending.gmail.delivered) == 2, what="the second try")
    assert sending.gmail.delivered[1].receivers == [ADDRESS]


def replace_code(path, number):
    """The code of this ask was used or replaced."""
    import sqlite3

    from rc38_helpers import sha256

    conn = sqlite3.connect(path, timeout=5)
    with conn:
        conn.execute("UPDATE website_codes SET code_hash = NULL WHERE token_hash = ?", (sha256(token(number)),))
    conn.close()
    return sha256(token(number))


def test_rc38b_a_code_that_was_used_or_replaced_is_not_sent_by_the_second_try(sending):
    from rc38_helpers import sha256

    add_code_row(sending.db, 1, NOW)
    add_code_row(sending.db, 2, NOW)
    mailer = sending.start()
    sending.gmail.failures = 1
    mailer.put("forgot", ADDRESS, "111111", sha256(token(1)))
    sending.time.until_second_try_is_awaited()
    replace_code(sending.db, 1)
    mailer.put("forgot", ADDRESS, "222222", sha256(token(2)))
    eventually(lambda: sending.gmail.delivered, what="the newer code")
    sending.time.forward(seconds=30)
    eventually(lambda: "email not sent" in sending.logged, what="the end of the older code")
    settle()
    assert [code_in(m) for m in sending.gmail.delivered] == ["222222"]
    assert len(sending.gmail.attempts) == 2


def test_rc38b_an_open_code_gets_its_second_try(sending):
    from rc38_helpers import sha256

    add_code_row(sending.db, 1, NOW)
    sending.gmail.failures = 1
    sending.start().put("forgot", ADDRESS, CODE, sha256(token(1)))
    sending.time.until_second_try_is_awaited()
    sending.time.forward(seconds=30)
    eventually(lambda: sending.gmail.delivered, what="the second try")
    assert code_in(sending.gmail.delivered[0]) == CODE


def test_rc38b_a_clock_that_is_set_back_loses_no_second_try(sending):
    mailer = sending.start()
    sending.gmail.failures = 1
    mailer.put("forgot", ADDRESS, CODE)
    sending.time.until_second_try_is_awaited()
    sending.time.forward(hours=-1)
    mailer.put("forgot", OTHER, OTHER_CODE)
    eventually(lambda: len(sending.gmail.delivered) == 2, what="both emails")


def test_rc38b_the_sender_sleeps_while_nothing_is_due(sending, monkeypatch):
    import website_mail

    waits = []
    real = sending.time.wait
    monkeypatch.setattr(website_mail, "wait", lambda event, seconds: waits.append(seconds) or real(event, seconds))
    sending.gmail.failures = 1
    sending.start().put("forgot", ADDRESS, CODE)
    sending.time.until_second_try_is_awaited()
    settle()
    assert len(waits) <= 4 and min(waits) > 0


def test_rc38a_a_failed_cleanup_is_logged(sending, monkeypatch):
    def broken(now):
        raise OSError("made up")

    monkeypatch.setattr(db, "clean_website_accounts", broken)
    sending.start()
    eventually(lambda: sending.logged, what="the log line")
    assert sending.logged == ["cleanup failed"]
