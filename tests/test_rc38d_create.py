"""RC-38d criteria 36 to 41 and 43: asking on `/create`, the emails, and the request that a proven address makes.

The real test server with a fake Gmail. The server's clock and the sender's are fake, but stand at the real time
of the run, because `check_login` takes none. What the specification leaves open is written in rc38_helpers.
"""
from contextlib import closing
import re
import secrets
import sqlite3
import threading
import time
from datetime import datetime, timezone
from html import unescape
from types import SimpleNamespace

import pytest

import db
import website_accounts
from rc34b_helpers import Clock, make_db, serving
from rc37a_helpers import (
    PASSWORD, FakeScrypt, add_admin, command, cookies_set, execute, logged_in, login, post, query,
)
from rc38_helpers import (
    ASKS_SUBJECT, BAD_ADDRESS_LINE, CODE_COOKIE, CODE_SUBJECT, DAY, DECLINED_SUBJECT, DIFFER_LINE, HAS_ACCOUNT_SENTENCES,
    HAS_ACCOUNT_SUBJECT, LENGTH_LINE, MINUTE, MONTH, NEW_PASSWORD, NO_EMAILS_LINE, OVER_LINE, RECEIVER, SECOND,
    SENDER, TOO_MANY_CODES_LINE, WRONG_CODE_LINE, FakeGmail, FakeTime, add_declined, add_user_row,
    add_waiting, allow_email, another_code, ask_and_read, ask_code, ask_create, ask_create_and_read, asks_words,
    code_mac, codes, cookie_of, create_cookie_of, decide, emails_to, eventually, key, requests_, send_code,
    send_create, sha256, stamp, token, users,
)
from test_rc34b_server import broken_file, locked_database, missing_database

NORMAL = "user@example.com"
ADMIN = "boss@example.com"
NEW = "newcomer@example.com"
WAITING = "waiting@example.com"
DECLINED = "declined@example.com"
MARKER = "marker@example.com"
FIVE_KINDS = (NORMAL, NEW, WAITING, DECLINED, ADMIN)
OLD_PASSWORD = "the-first-made-up-phrase"


@pytest.fixture
def site(monkeypatch):
    allow_email(monkeypatch)
    gmail = FakeGmail(monkeypatch)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    mail_clock = FakeTime(now).install(monkeypatch)
    database = make_db()
    with serving(monkeypatch, database, Clock(now)) as server:
        scrypt = FakeScrypt(monkeypatch)
        add_admin(monkeypatch, ADMIN)
        assert command(monkeypatch, ["add", NORMAL], [PASSWORD, PASSWORD]).code == 0
        server.logged.clear()
        scrypt.calls.clear()
        try:
            yield SimpleNamespace(
                server=server, port=server.port, db=database, now=now, clock=server.clock, mail_clock=mail_clock,
                gmail=gmail, scrypt=scrypt, logged=server.logged,
            )
        finally:
            gmail.release()


class Recorder:
    """Stands for the server's sender: what a request hands over, and the requests at that moment."""

    def __init__(self, site, *, rows=True):
        site.server.server.mailer.stop()
        self.rows = rows  # off while a test traces the database calls, which this reading would be one of
        self.db, self.puts, self.rows_then = site.db, [], []
        site.server.server.mailer = self

    def put(self, kind, email, code=None, *rest, **more):
        self.rows_then.append(requests_(self.db) if self.rows else None)
        self.puts.append((kind, email, code))

    def stop(self):
        pass


def later(site, **step):
    """Both clocks move on."""
    site.clock.now += type(DAY)(**step)
    site.mail_clock.forward(**step)


def add_waiting_and_declined(site):
    add_waiting(site.db, WAITING, 1, asked_at=site.now - DAY, password_hash=website_accounts.hash_password(OLD_PASSWORD))
    add_declined(site.db, DECLINED, 2, asked_at=site.now - 2 * DAY, declined_at=site.now - DAY)
    site.scrypt.calls.clear()


def text_of(answer):
    return " ".join(answer.document.one("body").text.split())


def settled(site):
    """Once a later ask's email is there, the sender is done with all before it."""
    ask_create_and_read(site.port, site.gmail, MARKER)


def sent(site):
    """(receiver, subject) of every email, without the marker's."""
    settled(site)
    return [
        (m.receivers[0], m.header("Subject")) for m in list(site.gmail.delivered) if m.receivers != [MARKER]
    ]


def done(answer):
    assert (answer.status, answer.header("location")) == (303, "/create/done"), (answer.status, answer.text)
    assert not [c for c in cookies_set(answer) if c.startswith("raincheck_session")], "nobody is logged in by it"


def refused(answer, status, line):
    assert answer.status == status, (answer.status, answer.text)
    assert line in text_of(answer)
    (form,) = answer.document.all("form")
    assert form.attrs.get("action") == "/create/code"
    assert [n.attrs.get("name") for n in form.all("input")] == ["code", "password", "password_again"]
    assert [n.attrs.get("value", "") for n in form.all("input")] == ["", "", ""]
    assert [b.text for b in form.all("button")] == ["create account"]


def admin_emails(site):
    return emails_to(site.gmail, RECEIVER, ASKS_SUBJECT)


def the_request(site, address=NEW):
    (found,) = [r for r in requests_(site.db) if r["email"] == address]
    return found


def has_password(site, address, password):
    """Whether this is the password of the address's waiting request."""
    answer = login(site.port, address, password)
    assert answer.status in (401, 403), answer.status
    return answer.status == 403


def prove(site, address=NEW, password=NEW_PASSWORD, **options):
    value, code = ask_create_and_read(site.port, site.gmail, address)
    done(send_create(site.port, value, code, password, **options))
    return value, code


# ---------------------------------------------------------------- criterion 36: the ask tells nothing


def test_rc38d_c36_every_kind_of_address_gets_the_same_answer_with_the_same_database_calls(site, monkeypatch):
    add_waiting_and_declined(site)
    recorder = Recorder(site, rows=False)
    monkeypatch.setattr(secrets, "randbelow", lambda top: 123456)
    statements = []
    real = sqlite3.connect

    def traced(*args, **kwargs):
        conn = real(*args, **kwargs)
        conn.set_trace_callback(lambda sql: statements.append(re.sub(r"'[^']*'", "?", " ".join(sql.split()))))
        return conn

    seen = {}
    with monkeypatch.context() as patch:
        patch.setattr(sqlite3, "connect", traced)
        for address in FIVE_KINDS:
            statements.clear()
            site.logged.clear()
            answer = ask_create(site.port, address)
            value = create_cookie_of(answer)
            seen[address] = (
                answer.status,
                [(name, text.replace(value, "TOKEN")) for name, text in answer.pairs if name != "date"],
                answer.body,
                list(statements),
                list(site.logged),
            )
    for address in FIVE_KINDS:
        assert seen[address] == seen[NORMAL], address
    calls = seen[NORMAL][3]
    assert any("website_codes" in sql for sql in calls)
    for private in ("website_users", "website_requests"):
        assert [sql for sql in calls if private in sql] == [], "the request must not look the address up"
    assert seen[NORMAL][4] == ["code asked"]
    assert site.scrypt.calls == []
    assert recorder.puts == [("create", address, "123456") for address in FIVE_KINDS]


def test_rc38d_c36_the_cookie_is_as_for_forgot_password_and_only_hashes_are_stored(site, monkeypatch):
    monkeypatch.setattr(secrets, "randbelow", lambda top: 42)
    answer = ask_create(site.port, "NewComer@Example.com")
    value = create_cookie_of(answer)
    (cookie,) = cookies_set(answer)
    other = cookies_set(ask_code(site.port, NORMAL))[0]
    assert cookie.split(";")[1:] == other.split(";")[1:]
    (stored,) = [c for c in codes(site.db) if c["email"] == NEW]
    assert (stored["purpose"], stored["tries"], stored["token_hash"]) == ("create", 0, sha256(value))
    assert stored["code_hash"] == code_mac(value, "000042")
    assert requests_(site.db) == [], "no hash is kept for an address that nobody has proven"


def test_rc38d_c36_the_answer_comes_before_the_email_also_when_gmail_hangs(site):
    add_waiting_and_declined(site)
    site.gmail.hang()
    for address in FIVE_KINDS:
        started = time.monotonic()
        create_cookie_of(ask_create(site.port, address))
        assert time.monotonic() - started < 2
    assert site.gmail.delivered == []
    site.gmail.release()
    eventually(lambda: len(site.gmail.delivered) == 4, what="the four emails")


@pytest.mark.parametrize("typed", ["userexample.com", "user@localhost", "a@example.com,b@example.com", ""])
def test_rc38d_c36_what_is_not_an_address_gives_400_on_the_create_page(site, typed):
    answer = ask_create(site.port, typed)
    assert answer.status == 400 and BAD_ADDRESS_LINE in text_of(answer)
    assert [f.attrs.get("action") for f in answer.document.all("form")] == ["/create"]
    assert codes(site.db) == [] and cookies_set(answer) == []


@pytest.mark.parametrize("name, value", [
    ("SENDER_PASSWORD", None), ("SENDER_EMAIL", None), ("RAINCHECK_DRY_RUN", "1"),
])
def test_rc38d_c36_without_email_every_address_gets_the_same_503_and_nothing_is_stored(
    site, monkeypatch, capfd, name, value,
):
    add_waiting_and_declined(site)
    if value is None:
        monkeypatch.delenv(name)
    else:
        monkeypatch.setenv(name, value)
    before = requests_(site.db)
    answers = [ask_create(site.port, address) for address in (*FIVE_KINDS, "not an address")]
    for answer in answers:
        assert answer.status == 503 and NO_EMAILS_LINE in text_of(answer)
        assert answer.body == answers[0].body and cookies_set(answer) == []
    assert codes(site.db) == [] and requests_(site.db) == before
    time.sleep(0.2)
    assert site.gmail.attempts == []
    captured = capfd.readouterr()
    for address in FIVE_KINDS:
        assert address not in captured.out + captured.err + "\n".join(site.logged)


@pytest.mark.parametrize("fault", [missing_database, locked_database, broken_file])
def test_rc38d_c36_an_ask_with_a_database_that_cannot_be_used_gets_503_and_sends_nothing(site, monkeypatch, fault):
    recorder = Recorder(site)
    with fault(site.db, monkeypatch):
        answer = ask_create(site.port, NEW)
    assert answer.status == 503 and cookies_set(answer) == [] and recorder.puts == []
    assert NEW not in "\n".join(site.logged)


@pytest.mark.parametrize("body", [
    "", "mail=a%40b.cd", "email=a%40b.cd&email=a%40b.cd", "email=a%40b.cd&is_admin=1", b"email=\xff",
])
def test_rc38d_c36_a_malformed_ask_gets_400(site, body):
    assert post(site.port, "/create", body).status == 400
    assert codes(site.db) == []


def test_rc38d_c36_an_ask_of_more_than_4096_bytes_gets_413(site):
    assert post(site.port, "/create", "email=" + "a" * 4091).status == 413
    assert codes(site.db) == []


@pytest.mark.parametrize("path", ["/create", "/create/code"])
@pytest.mark.parametrize("origin", [None, "http://evil.example", "null"])
def test_rc38d_c44_a_form_from_somewhere_else_gets_403_and_does_nothing(site, path, origin):
    value, code = ask_create_and_read(site.port, site.gmail, NEW)
    before = codes(site.db)
    if path == "/create":
        answer = ask_create(site.port, NEW, origin=origin)
    else:
        answer = send_create(site.port, value, code, origin=origin)
    assert answer.status == 403
    assert codes(site.db) == before and requests_(site.db) == [] and site.scrypt.calls == []


# ---------------------------------------------------------------- the limits, shared by both purposes


@pytest.mark.parametrize("asks", [
    [ask_create] * 5, [ask_create, ask_code, ask_create, ask_code, ask_create], [ask_code] * 5,
], ids=["create", "mixed", "forgot"])
@pytest.mark.parametrize("then, page", [(ask_create, "/create"), (ask_code, "/forgot")], ids=["create", "forgot"])
def test_rc38d_c36_one_address_gets_5_codes_for_both_purposes_together(site, asks, then, page):
    Recorder(site)
    for ask in asks:
        assert ask(site.port, NEW).status == 303
    before = codes(site.db)
    answer = then(site.port, NEW)
    assert answer.status == 429 and TOO_MANY_CODES_LINE in text_of(answer)
    assert [f.attrs.get("action") for f in answer.document.all("form")] == [page]
    assert codes(site.db) == before and cookies_set(answer) == []


def test_rc38d_c36_everybody_together_gets_40_codes_for_both_purposes(site):
    recorder = Recorder(site)
    for number in range(40):
        ask = ask_create if number % 2 else ask_code
        assert ask(site.port, f"person{number}@example.com").status == 303
    for ask in (ask_create, ask_code):
        assert ask(site.port, "one-more@example.com").status == 429
    assert len(codes(site.db)) == 40 and len(recorder.puts) == 40


# ---------------------------------------------------------------- criterion 37: what is sent for an ask


def test_rc38d_c37_each_kind_of_address_gets_exactly_its_email(site):
    add_waiting_and_declined(site)
    for address in FIVE_KINDS:
        create_cookie_of(ask_create(site.port, address))
    assert sorted(sent(site)) == sorted([
        (NORMAL, HAS_ACCOUNT_SUBJECT), (ADMIN, HAS_ACCOUNT_SUBJECT), (NEW, CODE_SUBJECT), (WAITING, CODE_SUBJECT),
    ])


@pytest.mark.parametrize("address", [NORMAL, ADMIN])
def test_rc38d_c37_an_address_with_an_account_gets_email_2_without_a_code(site, address):
    create_cookie_of(ask_create(site.port, address))
    eventually(lambda: emails_to(site.gmail, address), what="email 2")
    (message,) = emails_to(site.gmail, address)
    assert message.header("Subject") == HAS_ACCOUNT_SUBJECT
    for sentence in HAS_ACCOUNT_SENTENCES:
        assert sentence in message.words and sentence in " ".join(unescape(message.html_words).split())
    assert not re.search(r"\d{3} ?\d{3}", message.words)
    (sender,) = message.parsed["From"].addresses
    assert (sender.display_name, sender.addr_spec) == ("raincheck", SENDER)


def test_rc38d_c37_the_code_email_is_the_one_of_forgot_password(site):
    value, code = ask_create_and_read(site.port, site.gmail, NEW)
    other, forgot_code = ask_and_read(site.port, site.gmail, NORMAL)
    first, second = emails_to(site.gmail, NEW)[0], emails_to(site.gmail, NORMAL)[0]
    assert first.header("Subject") == second.header("Subject") == CODE_SUBJECT
    assert first.words.replace(f"{code[:3]} {code[3:]}", "CODE") == second.words.replace(
        f"{forgot_code[:3]} {forgot_code[3:]}", "CODE"
    )


@pytest.mark.parametrize("address", [NORMAL, ADMIN, DECLINED])
def test_rc38d_c37_a_guessed_code_for_an_address_that_got_none_changes_nothing(site, monkeypatch, address):
    add_waiting_and_declined(site)
    monkeypatch.setattr(secrets, "randbelow", lambda top: 654321)
    before = users(site.db), requests_(site.db)
    value = create_cookie_of(ask_create(site.port, address))
    refused(send_create(site.port, value, "654321"), 401, OVER_LINE)
    assert (users(site.db), requests_(site.db)) == before
    assert login(site.port, address, NEW_PASSWORD).status == 401
    assert [subject for _, subject in sent(site) if subject == ASKS_SUBJECT] == []
    assert "account asked" not in site.logged


# ---------------------------------------------------------------- criterion 38: the request


def test_rc38d_c38_the_right_code_makes_one_request_and_no_account_and_no_session(site):
    accounts = users(site.db)
    sessions = query(site.db, "SELECT * FROM website_sessions")
    value, code = ask_create_and_read(site.port, site.gmail, NEW)
    done(send_create(site.port, value, code))
    (request,) = requests_(site.db)
    assert (request["email"], request["asked_at"], request["declined_at"]) == (NEW, stamp(site.now), None)
    assert re.fullmatch(r"[0-9a-f]{32}", request["request_key"])
    assert request["password_hash"].startswith("scrypt$") and NEW_PASSWORD not in request["password_hash"]
    assert users(site.db) == accounts
    assert query(site.db, "SELECT * FROM website_sessions") == sessions
    (stored,) = codes(site.db)
    assert stored["code_hash"] is None, "the code is used up"
    assert has_password(site, NEW, NEW_PASSWORD) and not has_password(site, NEW, PASSWORD)


def test_rc38d_c38_every_request_has_its_own_reference(site):
    recorder = Recorder(site)
    for number in range(4):
        value = create_cookie_of(ask_create(site.port, f"person{number}@example.com"))
        done(send_create(site.port, value, recorder.puts[-1][2]))
    assert len({r["request_key"] for r in requests_(site.db)}) == 4


def test_rc38d_c38_the_admin_gets_email_4_at_the_daily_emails_address(site):
    value, code = prove(site)
    eventually(lambda: admin_emails(site), what="email 4")
    settled(site)
    (message,) = admin_emails(site)
    assert message.receivers == [RECEIVER]
    assert message.words == asks_words(NEW)
    assert " ".join(unescape(message.html_words).split()) == asks_words(NEW)
    (sender,) = message.parsed["From"].addresses
    assert (sender.display_name, sender.addr_spec) == ("raincheck", SENDER)
    (receiver,) = message.parsed["To"].addresses
    assert receiver.addr_spec == RECEIVER
    everything = message.parsed.as_string() + message.part("plain") + message.part("html")
    request = the_request(site)
    for private in (
        NEW_PASSWORD, request["password_hash"], request["password_hash"].rsplit("$", 1)[-1], request["request_key"],
        code, f"{code[:3]} {code[3:]}", value, sha256(value), "scrypt",
    ):
        assert private not in everything, private


def test_rc38d_c38_without_a_daily_address_email_4_goes_to_the_sender(site, monkeypatch):
    monkeypatch.delenv("RECEIVER_EMAIL")
    prove(site)
    eventually(lambda: emails_to(site.gmail, SENDER, ASKS_SUBJECT), what="email 4")


def test_rc38d_c38_the_address_is_in_no_header_but_to_in_any_email(site):
    prove(site)
    create_cookie_of(ask_create(site.port, NORMAL))
    eventually(lambda: admin_emails(site) and emails_to(site.gmail, NORMAL), what="the emails")
    for message in list(site.gmail.delivered):
        for name, value in message.parsed.items():
            if name.lower() != "to":
                assert NEW not in str(value) and NORMAL not in str(value), name


def test_rc38d_c38_an_address_with_signs_reaches_the_admin_as_text(site):
    address = "o'brien&co@example.com"
    prove(site, address)
    eventually(lambda: admin_emails(site), what="email 4")
    (message,) = admin_emails(site)
    assert message.words == asks_words(address)
    assert address not in message.part("html")
    assert " ".join(unescape(message.html_words).split()) == asks_words(address)


def test_rc38d_c38_email_4_is_handed_over_only_after_the_request_is_stored(site):
    recorder = Recorder(site)
    value = create_cookie_of(ask_create(site.port, NEW))
    done(send_create(site.port, value, recorder.puts[-1][2]))
    assert len(recorder.puts) == 2, "one email after the code"
    assert [r["email"] for r in recorder.rows_then[-1]] == [NEW]


def test_rc38d_c38_a_new_request_logs_its_line(site):
    value, code = ask_create_and_read(site.port, site.gmail, NEW)
    eventually(lambda: "email sent" in site.logged, what="the line")
    site.logged.clear()
    done(send_create(site.port, value, code))
    eventually(lambda: "email sent" in site.logged, what="the line of email 4")
    assert sorted(site.logged) == ["account asked", "email sent"]


@pytest.mark.parametrize("name, value", [("SENDER_PASSWORD", None), ("RAINCHECK_DRY_RUN", "1")])
def test_rc38d_c38_the_request_is_stored_also_when_emails_stopped_working(site, monkeypatch, capfd, name, value):
    cookie, code = ask_create_and_read(site.port, site.gmail, NEW)
    attempts = len(site.gmail.attempts)
    if value is None:
        monkeypatch.delenv(name)
    else:
        monkeypatch.setenv(name, value)
    done(send_create(site.port, cookie, code))
    time.sleep(0.2)
    assert the_request(site)["declined_at"] is None
    assert len(site.gmail.attempts) == attempts
    captured = capfd.readouterr()
    assert NEW not in captured.out + captured.err + "\n".join(site.logged)


def test_rc38d_c38_the_answer_does_not_wait_for_gmail(site):
    value, code = ask_create_and_read(site.port, site.gmail, NEW)
    site.gmail.hang()
    started = time.monotonic()
    done(send_create(site.port, value, code))
    assert time.monotonic() - started < 3
    site.gmail.release()


@pytest.mark.parametrize("password", ["x" * 12, "y" * 200, "\U0001f9e5" * 200, "  spaces kept  "],
                         ids=["12", "200", "200-wide", "spaces"])
def test_rc38d_c38_passwords_of_12_to_200_characters_work_as_typed(site, password):
    prove(site, password=password)
    assert has_password(site, NEW, password)


@pytest.mark.parametrize("password, again, line", [
    ("x" * 11, None, LENGTH_LINE), ("x" * 201, None, LENGTH_LINE), ("", None, LENGTH_LINE),
    (NEW_PASSWORD, NEW_PASSWORD + "x", DIFFER_LINE),
], ids=["11", "201", "empty", "differ"])
def test_rc38d_c38_a_refused_password_uses_no_try_and_runs_no_scrypt(site, password, again, line):
    value, code = ask_create_and_read(site.port, site.gmail, NEW)
    for _ in range(6):
        answer = send_create(site.port, value, code, password, again)
        refused(answer, 400, line)
        assert code not in answer.text and (not password or password not in answer.text)
    assert codes(site.db)[0]["tries"] == 0 and site.scrypt.calls == [] and requests_(site.db) == []
    done(send_create(site.port, value, code))


def test_rc38d_c38_a_wrong_code_gives_401_and_the_5th_try_may_be_right(site):
    value, code = ask_create_and_read(site.port, site.gmail, NEW)
    for _ in range(4):
        refused(send_create(site.port, value, another_code(code)), 401, WRONG_CODE_LINE)
    assert requests_(site.db) == [] and site.scrypt.calls == [] and "code wrong" in site.logged
    done(send_create(site.port, value, f" {code[:3]} {code[3:]} "))


def test_rc38d_c38_after_5_wrong_tries_the_code_is_over(site):
    value, code = ask_create_and_read(site.port, site.gmail, NEW)
    for _ in range(5):
        send_create(site.port, value, another_code(code))
    refused(send_create(site.port, value, code), 401, OVER_LINE)
    assert requests_(site.db) == []


@pytest.mark.parametrize("typed", ["", "12345", "1234567", "abcdef"])
def test_rc38d_c38_what_is_not_6_digits_is_a_wrong_code_and_uses_no_try(site, typed):
    value, _ = ask_create_and_read(site.port, site.gmail, NEW)
    refused(send_create(site.port, value, typed), 401, WRONG_CODE_LINE)
    assert codes(site.db)[0]["tries"] == 0 and requests_(site.db) == []


def test_rc38d_c38_a_code_works_for_14_minutes_59_seconds_and_not_for_15(site):
    first = ask_create_and_read(site.port, site.gmail, NEW)
    second = ask_create_and_read(site.port, site.gmail, "other@example.com")
    later(site, minutes=14, seconds=59)
    done(send_create(site.port, *first))
    later(site, seconds=1)
    refused(send_create(site.port, *second), 401, OVER_LINE)
    assert [r["email"] for r in requests_(site.db)] == [NEW]


@pytest.mark.parametrize("value", [None, "made-up-token", ""])
def test_rc38d_c38_without_the_code_cookie_of_the_ask_there_is_no_code(site, value):
    _, code = ask_create_and_read(site.port, site.gmail, NEW)
    refused(send_create(site.port, value, code), 401, OVER_LINE)
    assert requests_(site.db) == []


def test_rc38d_c38_the_same_code_a_second_time_is_over_and_changes_nothing(site):
    value, code = prove(site)
    before = requests_(site.db)
    refused(send_create(site.port, value, code, "yet-another-passphrase"), 401, OVER_LINE)
    assert requests_(site.db) == before


@pytest.mark.parametrize("body", [
    "", "code=123456&password=abcdefghijklm",
    "code=123456&password=abcdefghijklm&password_again=abcdefghijklm&code=123456", b"code=\xff",
])
def test_rc38d_c38_a_malformed_code_form_gets_400_and_uses_no_try(site, body):
    value, _ = ask_create_and_read(site.port, site.gmail, NEW)
    answer = post(site.port, "/create/code", body, headers=[("Cookie", f"{CODE_COOKIE}={value}")])
    assert answer.status == 400
    assert codes(site.db)[0]["tries"] == 0 and requests_(site.db) == []


def test_rc38d_c38_the_code_page_reads_8192_bytes_and_no_more(site):
    start = "code=123456&password=x&password_again="
    for size, status in ((8192, 400), (8193, 413)):
        assert post(site.port, "/create/code", start + "x" * (size - len(start))).status == status, size


@pytest.mark.parametrize("fault", [missing_database, locked_database, broken_file])
def test_rc38d_c38_a_code_with_a_database_that_cannot_be_used_gets_503(site, monkeypatch, fault):
    value, code = ask_create_and_read(site.port, site.gmail, NEW)
    with fault(site.db, monkeypatch):
        answer = send_create(site.port, value, code)
    assert answer.status == 503 and answer.document.all("input") == []
    logged = "\n".join(site.logged)
    for private in (NEW, code, value, NEW_PASSWORD, str(site.db.parent)):
        assert private not in logged
    assert requests_(site.db) == [] and admin_emails(site) == []
    done(send_create(site.port, value, code))


@pytest.mark.parametrize("trigger, waiting_before", [
    ("BEFORE INSERT ON website_requests", False), ("BEFORE UPDATE OF code_hash ON website_codes", False),
    ("BEFORE INSERT ON website_requests", True), ("BEFORE UPDATE ON website_requests", True),
    ("BEFORE UPDATE OF code_hash ON website_codes", True),
])
def test_rc38d_c38_ending_the_code_and_storing_the_request_happen_together(site, capfd, trigger, waiting_before):
    if waiting_before:
        add_waiting(site.db, NEW, 1, asked_at=site.now - DAY)
    value, code = ask_create_and_read(site.port, site.gmail, NEW)
    before = requests_(site.db)
    execute(site.db, f"CREATE TRIGGER made_up {trigger} BEGIN SELECT RAISE(ABORT, 'trouble with {NEW}'); END")
    answer = send_create(site.port, value, code)
    if answer.status == 303:
        # a replacement that never runs this statement is fine, if it did all of its work
        assert waiting_before and trigger != "BEFORE UPDATE OF code_hash ON website_codes"
        assert the_request(site)["asked_at"] == stamp(site.now) and codes(site.db)[0]["code_hash"] is None
        return
    assert answer.status == 503, answer.status
    assert requests_(site.db) == before and codes(site.db)[0]["code_hash"] is not None
    assert admin_emails(site) == []
    captured = capfd.readouterr()
    assert NEW not in captured.out + captured.err + "\n".join(site.logged) + answer.everything


def together(*calls):
    barrier, answers = threading.Barrier(len(calls)), [None] * len(calls)

    def run(number, call):
        barrier.wait(10)
        answers[number] = call()

    threads = [threading.Thread(target=run, args=pair) for pair in enumerate(calls)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(40)
    return answers


def test_rc38d_c38_two_correct_uses_at_once_make_one_request(site):
    value, code = ask_create_and_read(site.port, site.gmail, NEW)
    site.scrypt.delay = 0.1
    passwords = ("the-first-made-up-passphrase", "the-second-made-up-passphrase")
    answers = together(*[lambda p=p: send_create(site.port, value, code, p, timeout=30) for p in passwords])
    site.scrypt.delay = 0
    assert sorted(a.status for a in answers) == [303, 401]
    (winner,) = [p for p, a in zip(passwords, answers) if a.status == 303]
    (loser,) = [p for p in passwords if p != winner]
    assert len(requests_(site.db)) == 1
    assert has_password(site, NEW, winner) and not has_password(site, NEW, loser)
    settled(site)
    assert len(admin_emails(site)) == 1


def test_rc38d_c39_two_browsers_proving_one_address_at_once_make_one_request_and_one_email(site):
    recorder = Recorder(site)
    for number in range(8):
        address = f"person{number}@example.com"
        browsers = []
        for _ in range(2):
            value = create_cookie_of(ask_create(site.port, address))
            browsers.append((value, recorder.puts[-1][2]))
        before = len(recorder.puts)
        answers = together(*[lambda b=b: send_create(site.port, *b, timeout=30) for b in browsers])
        assert [a.status for a in answers] == [303, 303], [a.status for a in answers]
        assert len([r for r in requests_(site.db) if r["email"] == address]) == 1
        assert len(recorder.puts) == before + 1, "one email 4"


# ---------------------------------------------------------------- criterion 39: proven again


def test_rc38d_c39_a_second_proof_replaces_the_password_and_keeps_one_request_and_sends_nothing(site):
    prove(site, password=OLD_PASSWORD)
    eventually(lambda: admin_emails(site), what="email 4")
    later(site, days=20)
    prove(site, password=NEW_PASSWORD)
    request = the_request(site)
    assert len(requests_(site.db)) == 1
    assert (request["asked_at"], request["declined_at"]) == (stamp(site.now + 20 * DAY), None)
    assert has_password(site, NEW, NEW_PASSWORD) and not has_password(site, NEW, OLD_PASSWORD)
    settled(site)
    assert len(admin_emails(site)) == 1


@pytest.mark.parametrize("kind, age", [
    ("waiting", MONTH), ("waiting", MONTH + DAY), ("declined", MONTH), ("declined", MONTH + DAY),
])
def test_rc38d_c39_a_request_older_than_30_days_counts_as_none_also_before_the_cleanup(site, kind, age):
    if kind == "waiting":
        add_waiting(site.db, NEW, 1, asked_at=site.now - age)
    else:
        add_declined(site.db, NEW, 1, asked_at=site.now - age - DAY, declined_at=site.now - age)
    prove(site)
    request = the_request(site)
    assert len(requests_(site.db)) == 1
    assert (request["asked_at"], request["declined_at"]) == (stamp(site.now), None)
    assert request["request_key"] != key(1), "an old tab could decide the new request"
    assert db.approve_website_request(key(1), bytes(32), site.now) is None
    assert db.decline_website_request(key(1), site.now) is None
    assert the_request(site) == request
    eventually(lambda: admin_emails(site), what="email 4, because this request is new")


# ---------------------------------------------------------------- criterion 40: declined


@pytest.mark.parametrize("age", [SECOND, DAY, MONTH - MINUTE, MONTH - SECOND])
def test_rc38d_c40_an_address_declined_less_than_30_days_ago_gets_no_email(site, age):
    add_declined(site.db, DECLINED, 1, asked_at=site.now - age - 20 * DAY, declined_at=site.now - age)
    before = requests_(site.db)
    create_cookie_of(ask_create(site.port, DECLINED))
    assert sent(site) == []
    assert requests_(site.db) == before


@pytest.mark.parametrize("age", [MONTH, MONTH + DAY])
def test_rc38d_c40_after_30_days_it_gets_a_code_again(site, age):
    add_declined(site.db, DECLINED, 1, asked_at=site.now - age, declined_at=site.now - age)
    prove(site, DECLINED)
    assert the_request(site, DECLINED)["declined_at"] is None


def test_rc38d_c40_the_30_days_run_from_the_decline_by_the_admin(site):
    prove(site)
    later(site, days=20)
    admin = logged_in(site.server, None, ADMIN)
    assert decide(site.port, "decline", the_request(site)["request_key"], cookie=admin).status == 303
    eventually(lambda: emails_to(site.gmail, NEW, DECLINED_SUBJECT), what="the decline")
    declined = requests_(site.db)
    later(site, days=29)
    site.gmail.delivered.clear()
    create_cookie_of(ask_create(site.port, NEW))
    assert [e for e in sent(site) if e[0] == NEW] == []
    assert requests_(site.db) == declined
    later(site, days=1)
    ask_create_and_read(site.port, site.gmail, NEW)


# ---------------------------------------------------------------- nobody chooses another person's password


def test_rc38d_c38_a_code_works_only_in_the_browser_that_asked(site):
    owner = ask_create_and_read(site.port, site.gmail, NEW)
    stranger = ask_create_and_read(site.port, site.gmail, NEW)
    if owner[1] != stranger[1]:
        refused(send_create(site.port, stranger[0], owner[1], "the-strangers-passphrase"), 401, WRONG_CODE_LINE)
    for _ in range(6):
        send_create(site.port, stranger[0], another_code(stranger[1]), "the-strangers-passphrase")
    assert requests_(site.db) == []
    done(send_create(site.port, *owner))
    assert has_password(site, NEW, NEW_PASSWORD)


def test_rc38d_c39_a_stranger_cannot_change_the_password_of_a_waiting_request(site, monkeypatch):
    prove(site)
    before = requests_(site.db)
    recorder = Recorder(site)
    monkeypatch.setattr(secrets, "randbelow", lambda top: 222222)
    value = create_cookie_of(ask_create(site.port, NEW))
    for guess in ("111111", "333333"):
        refused(send_create(site.port, value, guess, "the-strangers-passphrase"), 401, WRONG_CODE_LINE)
    refused(send_create(site.port, None, "222222", "the-strangers-passphrase"), 401, OVER_LINE)
    assert requests_(site.db) == before
    assert [kind for kind, _, _ in recorder.puts] == ["create"], "no email 4"


@pytest.mark.parametrize("extra", [
    {"email": ADMIN}, {"email": "victim@example.com"}, {"is_admin": "1"}, {"admin": "on"}, {"request_key": "0" * 32},
])
def test_rc38d_c41_extra_fields_make_no_admin_and_name_no_other_address(site, extra):
    accounts = users(site.db)
    value, code = ask_create_and_read(site.port, site.gmail, NEW)
    answer = send_create(site.port, value, code, extra=extra)
    assert answer.status in (303, 400), answer.status
    assert [r["email"] for r in requests_(site.db)] == ([NEW] if answer.status == 303 else [])
    assert users(site.db) == accounts
    for request in requests_(site.db):
        admin = logged_in(site.server, None, ADMIN)
        assert decide(site.port, "approve", request["request_key"], cookie=admin).status == 303
        (made,) = [u for u in users(site.db) if u["email"] == NEW]
        assert made["is_admin"] == 0


def test_rc38d_c41_an_approved_account_is_never_an_admins(site):
    prove(site)
    admin = logged_in(site.server, None, ADMIN)
    assert decide(site.port, "approve", the_request(site)["request_key"], cookie=admin).status == 303
    (made,) = [u for u in users(site.db) if u["email"] == NEW]
    assert made["is_admin"] == 0
    session = logged_in(site.server, None, NEW, NEW_PASSWORD)
    assert site.server.get("/requests", cookie=session).status == 404


# ---------------------------------------------------------------- an account or a decline between ask and code


def test_rc38d_c38_an_account_made_by_the_command_meanwhile_leaves_the_code_over(site, monkeypatch):
    value, code = ask_create_and_read(site.port, site.gmail, NEW)
    assert command(monkeypatch, ["add", NEW], [PASSWORD, PASSWORD]).code == 0
    accounts = users(site.db)
    refused(send_create(site.port, value, code), 401, OVER_LINE)
    assert users(site.db) == accounts and requests_(site.db) == []
    assert login(site.port, NEW, PASSWORD).status == 303
    assert admin_emails(site) == []


@pytest.mark.parametrize("decision", ["approve", "decline"])
def test_rc38d_c38_a_code_asked_before_the_admin_answered_is_over(site, decision):
    second = ask_create_and_read(site.port, site.gmail, NEW)
    prove(site)
    eventually(lambda: admin_emails(site), what="email 4")
    admin = logged_in(site.server, None, ADMIN)
    assert decide(site.port, decision, the_request(site)["request_key"], cookie=admin).status == 303
    before = users(site.db), requests_(site.db)
    refused(send_create(site.port, *second, "the-second-made-up-passphrase"), 401, OVER_LINE)
    assert (users(site.db), requests_(site.db)) == before
    settled(site)
    assert len(admin_emails(site)) == 1


def declined_directly(site):
    add_declined(site.db, NEW, 1, asked_at=site.now, declined_at=site.now)


@pytest.mark.parametrize("meanwhile", [lambda site: add_user_row(site.db, NEW), declined_directly],
                         ids=["account", "declined"])
@pytest.mark.parametrize("when", ["before", "during-scrypt"])
def test_rc38d_c38_the_last_step_looks_at_the_address_again(site, meanwhile, when):
    """The row is put in directly, so the code is still open and only the last transaction can notice."""
    value, code = ask_create_and_read(site.port, site.gmail, NEW)
    after = {}

    def happen():
        meanwhile(site)
        after["rows"] = users(site.db), requests_(site.db)

    if when == "before":
        happen()
    else:
        site.scrypt.during = happen
    refused(send_create(site.port, value, code), 401, OVER_LINE)
    assert (users(site.db), requests_(site.db)) == after["rows"]
    settled(site)
    assert admin_emails(site) == []
    assert "account asked" not in site.logged


# ---------------------------------------------------------------- the two purposes


def test_rc38d_c38_a_code_for_forgot_password_makes_no_request(site):
    value, code = ask_and_read(site.port, site.gmail, NORMAL)
    before = users(site.db)
    answer = send_create(site.port, value, code)
    assert answer.status == 401 and (OVER_LINE in text_of(answer) or WRONG_CODE_LINE in text_of(answer))
    assert requests_(site.db) == [] and users(site.db) == before
    assert send_code(site.port, value, code).status == 303, "and it still works where it belongs"


def test_rc38d_c38_a_guessed_forgot_code_of_an_unknown_address_makes_no_request(site, monkeypatch):
    monkeypatch.setattr(secrets, "randbelow", lambda top: 654321)
    value = cookie_of(ask_code(site.port, NEW))
    answer = send_create(site.port, value, "654321")
    assert answer.status == 401 and requests_(site.db) == []


def test_rc38d_c38_a_code_for_a_new_account_changes_no_password(site):
    value, code = ask_create_and_read(site.port, site.gmail, NEW)
    add_user_row(site.db, "unrelated@example.com")
    before = users(site.db)
    answer = send_code(site.port, value, code)
    assert answer.status == 401 and users(site.db) == before and requests_(site.db) == []
    done(send_create(site.port, value, code))


def test_rc38d_c38_one_browser_has_one_code_for_both_purposes(site):
    first = ask_create_and_read(site.port, site.gmail, NEW)
    ask_and_read(site.port, site.gmail, NORMAL, earlier=first[0])
    refused(send_create(site.port, *first), 401, OVER_LINE)
    assert requests_(site.db) == []


# ---------------------------------------------------------------- the database function


def db_code(site, number, address=NEW, purpose="create"):
    assert db.add_website_code(sha256(token(number)), purpose, address, code_mac(token(number), "123456"), site.now)
    return sha256(token(number)), code_mac(token(number), "123456")


def test_rc38d_c38_finish_create_gives_the_address_and_whether_the_request_is_new(site):
    first, second = db_code(site, 1), db_code(site, 2)
    assert tuple(db.finish_create(*first, "scrypt$one", key(1), site.now)) == (NEW, True)
    assert tuple(db.finish_create(*second, "scrypt$two", key(2), site.now)) == (NEW, False)
    assert [r["password_hash"] for r in requests_(site.db)] == ["scrypt$two"]
    assert db.finish_create(*second, "scrypt$three", key(3), site.now) is None


@pytest.mark.parametrize("kind", ["waiting", "declined"])
def test_rc38d_c39_finish_create_replaces_an_old_row_by_a_new_request_with_the_given_reference(site, kind):
    if kind == "waiting":
        add_waiting(site.db, NEW, 1, asked_at=site.now - MONTH)
    else:
        add_declined(site.db, NEW, 1, asked_at=site.now - MONTH - DAY, declined_at=site.now - MONTH)
    assert tuple(db.finish_create(*db_code(site, 1), "scrypt$new", key(2), site.now)) == (NEW, True)
    (request,) = requests_(site.db)
    assert (request["request_key"], request["password_hash"], request["asked_at"], request["declined_at"]) == (
        key(2), "scrypt$new", stamp(site.now), None,
    )


def test_rc38d_c43_after_decline_no_password_hash_of_any_request_is_in_the_files_bytes(site):
    """
    Many requests of different lengths, all made by the real function, some proven twice and some again after
    30 days: where SQLite moves a row, the old place must not keep the hash.
    """
    marks = []

    def propose(number, round_, when):
        address = "a" * (number % 23) + f"{number}@example.com"
        token_hash, code_hash = sha256(f"token {number} {round_}"), sha256(f"code {number} {round_}")
        assert db.add_website_code(token_hash, "create", address, code_hash, when)
        mark = f"Mark{number:03d}r{round_}Digest"
        marks.append(mark)
        password_hash = "scrypt$" + mark + "x" * ((number * 7 + round_ * 11) % 60)
        assert db.finish_create(token_hash, code_hash, password_hash, key(1000 * round_ + number), when)

    # days apart, so that the limits on asks do not count them together, and the oldest first, because a limit also
    # counts the asks that are later than the one in hand
    asks = [
        (site.now - (MONTH + 10 * DAY if n % 5 == 0 else 8 * DAY - 2 * (n // 30) * DAY), 0, n) for n in range(90)
    ]
    asks += [(site.now - (0 if n < 45 else 2) * DAY, 1, n) for n in range(0, 90, 3)]
    asks += [(site.now, 2, n) for n in range(0, 90, 5) if n % 3]
    for when, round_, number in sorted(asks):
        propose(number, round_, when)
    waiting = db.get_website_requests(site.now)
    assert len(waiting) == 90
    for request in waiting:
        assert db.decline_website_request(request["request_key"], site.now)
    left = b"".join(path.read_bytes() for path in site.db.parent.glob(site.db.name + "*"))
    assert [mark for mark in marks if mark.encode() in left] == []


@pytest.mark.parametrize("decision", ["approve", "decline"])
def test_rc38d_c36_a_wrong_code_does_not_tell_that_the_admin_has_answered(site, decision):
    stranger, code = ask_create_and_read(site.port, site.gmail, NEW)
    add_waiting(site.db, NEW, 1, asked_at=site.now)
    refused(send_create(site.port, stranger, another_code(code)), 401, WRONG_CODE_LINE)
    admin = logged_in(site.server, None, ADMIN)
    assert decide(site.port, decision, key(1), cookie=admin).status == 303
    refused(send_create(site.port, stranger, another_code(code)), 401, WRONG_CODE_LINE)


@pytest.mark.parametrize("case", ["wrong-code", "forgot", "too-old", "account", "declined", "asked-long-ago"])
def test_rc38d_c38_finish_create_gives_none_and_changes_nothing(site, case):
    token_hash, code_hash = db_code(site, 1, purpose="forgot" if case == "forgot" else "create")
    now = site.now + 15 * MINUTE if case == "too-old" else site.now
    if case == "wrong-code":
        code_hash = "0" * 64
    elif case == "account":
        add_user_row(site.db, NEW)
    elif case == "declined":
        declined_directly(site)
    elif case == "asked-long-ago":
        # the 30 days count from the decline, not from the request
        declined_directly(site)
        long_ago = (site.now - MONTH - 10 * DAY).isoformat(timespec="seconds")
        with closing(sqlite3.connect(site.db)) as conn, conn:
            conn.execute("UPDATE website_requests SET asked_at = ? WHERE email = ?", (long_ago, NEW))
    before = users(site.db), requests_(site.db), codes(site.db)
    assert db.finish_create(token_hash, code_hash, "scrypt$one", key(1), now) is None
    assert (users(site.db), requests_(site.db), codes(site.db)) == before


# ---------------------------------------------------------------- criterion 43


def test_rc38d_c43_after_runs_with_failures_nothing_private_is_in_a_log_or_the_output(site, capfd, caplog):
    caplog.set_level("DEBUG")
    add_waiting_and_declined(site)
    for address in FIVE_KINDS:
        create_cookie_of(ask_create(site.port, address))
    value, code = ask_create_and_read(site.port, site.gmail, "other@example.com")
    send_create(site.port, value, another_code(code))
    send_create(site.port, value, code, "short")
    send_create(site.port, value, code, NEW_PASSWORD, "different-passphrase")
    send_create(site.port, None, code)
    send_create(site.port, value, code, origin="http://evil.example")
    done(send_create(site.port, value, code))
    send_create(site.port, value, code)
    ask_create(site.port, "not-an-address")
    for _ in range(5):
        ask_create(site.port, "often@example.com")
    ask_create(site.port, "often@example.com")
    eventually(lambda: admin_emails(site), what="email 4")
    settled(site)
    failing, failing_code = ask_create_and_read(site.port, site.gmail, "last@example.com")
    attempts = len(site.gmail.attempts)
    site.gmail.failures = 2
    done(send_create(site.port, failing, failing_code))
    eventually(lambda: len(site.gmail.attempts) > attempts, what="the failed email 4")
    site.mail_clock.until_second_try_is_awaited()
    later(site, seconds=31)
    eventually(lambda: "email not sent" in site.logged, what="the line of the failed email")

    captured = capfd.readouterr()
    everything = captured.out + captured.err + caplog.text + "\n".join(site.logged)
    for private in (
        NORMAL, ADMIN, NEW, WAITING, DECLINED, "other@example.com", "often@example.com", "last@example.com",
        "not-an-address", SENDER, RECEIVER, value, failing, code, f"{code[:3]} {code[3:]}", NEW_PASSWORD,
        "different-passphrase", *[r["request_key"] for r in requests_(site.db)],
    ):
        assert private not in everything, private
    for line in ("code asked", "code wrong", "code refused", "account asked", "email sent", "email not sent"):
        assert line in site.logged, line
