"""RC-38b criteria 14 to 24, 43, and 44: the `forgot password` pages on the real test server.

The server has a fake Gmail and a made-up clock; the sender runs as it really does.
What the specification leaves open is written in rc38_helpers.
"""
import re
import secrets
import sqlite3
import threading
import time
from datetime import timedelta
from html import unescape
from types import SimpleNamespace
from urllib.parse import urlencode

import pytest

import db
from rc34b_helpers import Clock, make_db, serving
from rc37a_helpers import (
    OTHER_EMAIL, PASSWORD, FakeScrypt, add_admin, command, cookies_set, everything_stored, login, logged_in, post,
    sessions_of, user, works,
)
from rc38_helpers import (
    ASKED_LINE, BAD_ADDRESS_LINE, CHANGED_LINE, CODE_COOKIE, DIFFER_LINE, LENGTH_LINE, NEW_PASSWORD, NO_EMAILS_LINE,
    NOW, OVER_LINE, SENDER, TOO_MANY_CODES_LINE, WRONG_CODE_LINE, FakeGmail, add_request_row, allow_email,
    another_code, ask_and_read, ask_code, code_cookie, code_mac, codes, cookie_of, emails_to, eventually, send_code,
    sha256, token,
)
from test_rc34b_server import broken_file, locked_database, missing_database

NORMAL = "user@example.com"
OTHER = OTHER_EMAIL
ADMIN = "boss@example.com"
WAITING = "waiting@example.com"
DECLINED = "declined@example.com"
UNKNOWN = "nobody@example.com"
FIVE_KINDS = (NORMAL, UNKNOWN, WAITING, DECLINED, ADMIN)


@pytest.fixture
def site(monkeypatch):
    allow_email(monkeypatch)
    gmail = FakeGmail(monkeypatch)
    database = make_db()
    with serving(monkeypatch, database, Clock(NOW)) as server:
        scrypt = FakeScrypt(monkeypatch)
        for address in (NORMAL, OTHER):
            assert command(monkeypatch, ["add", address], [PASSWORD, PASSWORD]).code == 0
        add_admin(monkeypatch, ADMIN)
        add_request_row(database, WAITING, NOW, number=1)
        add_request_row(database, DECLINED, NOW, declined_at=NOW, number=2)
        scrypt.calls.clear()
        try:
            yield SimpleNamespace(
                server=server, port=server.port, db=database, clock=server.clock, gmail=gmail, scrypt=scrypt,
                logged=server.logged,
            )
        finally:
            gmail.release()


class Recorder:
    """Stands for the server's sender, to see what a request hands over, without a second thread at work."""

    def __init__(self, site):
        site.server.server.mailer.stop()
        self.puts, self.token_hashes = [], []
        site.server.server.mailer = self

    def put(self, kind, email, code=None, token_hash=None):
        self.puts.append((kind, email, code))
        self.token_hashes.append(token_hash)

    def stop(self):
        pass


def page_text(answer):
    return answer.document.one("body").text


def fields_of(answer, action):
    """The page's one form: it posts to `action`, and no field holds anything."""
    (form,) = answer.document.all("form")
    assert form.attrs.get("method", "").lower() == "post" and form.attrs.get("action") == action
    typed = [node for node in form.all("input") if node.attrs.get("type") != "submit"]
    assert [node.attrs.get("value", "") for node in typed] == [""] * len(typed), "a field is not empty"
    return [node.attrs.get("name") for node in typed]


def button_of(answer):
    (button,) = answer.document.all("button")
    return button.text


def links_of(answer):
    return {node.text: node.attrs.get("href") for node in answer.document.all("a")}


def password_is(site, address, password):
    answer = login(site.port, address, password)
    assert answer.status in (303, 401), answer.status
    return answer.status == 303


def stored_hash(site, address):
    return user(site.db, address)["password_hash"]


def refused_with(answer, status, line):
    """One refusal of the table, on the code page."""
    assert answer.status == status, answer.status
    assert line in page_text(answer)
    assert fields_of(answer, "/forgot/code") == ["code", "password", "password_again"]
    assert cookies_set(answer) == [] or all(c.startswith(CODE_COOKIE) for c in cookies_set(answer))


def changed(answer):
    assert (answer.status, answer.header("location")) == (303, "/forgot/done"), answer.status
    assert not [c for c in cookies_set(answer) if c.startswith("raincheck_session")], "nobody is logged in by it"


def sends_nothing_more(site, expected):
    """The sender takes one email after the other, so once a later one is there the earlier ones are done."""
    marker = ask_and_read(site.port, site.gmail, OTHER)
    assert [m for m in site.gmail.attempts if m.receivers != [OTHER]] == expected
    return marker


# ---------------------------------------------------------------- the pages


@pytest.mark.parametrize("cookie", [{}, {"cookie": None}], ids=["logged-in", "no-session"])
def test_rc38b_c14_the_page_that_asks_has_one_field_a_button_and_a_way_back(site, cookie):
    answer = site.server.get("/forgot", **cookie)
    assert answer.status == 200
    assert fields_of(answer, "/forgot") == ["email"]
    assert button_of(answer) == "send code"
    assert links_of(answer) == {"log in": "/"}
    for tag in ("script", "header", "img", "select"):
        assert answer.document.all(tag) == [], tag


@pytest.mark.parametrize("headers", [[], code_cookie("made-up")], ids=["no-cookie", "a-cookie"])
def test_rc38b_c16_the_code_page_has_three_fields_and_the_specs_words(site, headers):
    answer = site.server.get("/forgot/code", cookie=None, headers=headers)
    assert answer.status == 200
    assert fields_of(answer, "/forgot/code") == ["code", "password", "password_again"]
    assert button_of(answer) == "change password"
    assert links_of(answer) == {"ask for a new code": "/forgot"}
    assert ASKED_LINE in page_text(answer)
    assert "no email? look in spam, or ask for a new code" in page_text(answer)
    for tag in ("script", "header", "img", "select"):
        assert answer.document.all(tag) == [], tag
    types = [node.attrs.get("type") for node in answer.document.all("input")]
    assert types[1:] == ["password", "password"]


def test_rc38b_c16_the_last_page_is_the_login_page_with_its_line(site):
    answer = site.server.get("/forgot/done", cookie=None)
    assert answer.status == 200
    assert fields_of(answer, "/login") == ["email", "password"]
    (line,) = answer.document.all("p")
    assert line.text == CHANGED_LINE
    (link,) = answer.document.all("a")
    assert link.attrs.get("href") == "/forgot" and "hidden" in link.attrs


@pytest.mark.parametrize("path", ["/create", "/create/code", "/create/done"])
def test_rc38b_c45_creating_an_account_is_not_there_yet(site, path):
    assert site.server.get(path, cookie=None).status == 404
    assert post(site.port, path, {"email": UNKNOWN}).status == 404
    assert codes(site.db) == []


# ---------------------------------------------------------------- an ask


def test_rc38b_c14_an_ask_answers_303_with_the_code_cookie_and_stores_only_hashes(site):
    answer = ask_code(site.port, "User@Example.com", cookie=None)
    value = cookie_of(answer)
    assert cookies_set(answer) == [f"{CODE_COOKIE}={value}; Path=/; Max-Age=900; HttpOnly; SameSite=Lax"]
    assert len(value) >= 43, "32 random bytes"
    eventually(lambda: emails_to(site.gmail, NORMAL), what="the email")
    code = re.search(r"your code is (\d{3}) (\d{3})\.", emails_to(site.gmail, NORMAL)[0].words)
    code = code[1] + code[2]
    (row,) = codes(site.db)
    assert (row["purpose"], row["email"], row["tries"]) == ("forgot", NORMAL, 0)
    assert (row["token_hash"], row["code_hash"]) == (sha256(value), code_mac(value, code))
    assert value not in everything_stored(site.db)


def test_rc38b_c14_every_ask_has_its_own_token_and_code(site):
    recorder = Recorder(site)
    values = [cookie_of(ask_code(site.port, NORMAL)) for _ in range(5)]
    assert len(set(values)) == 5
    assert len({code for _, _, code in recorder.puts}) > 1
    assert all(re.fullmatch(r"[0-9]{6}", code) for _, _, code in recorder.puts)
    # the sender gets the key of the row, to see whether the code is still open, and never the token
    assert recorder.token_hashes == [sha256(value) for value in values]


def test_rc38b_c14_the_code_comes_from_randbelow_and_keeps_its_zeros(site, monkeypatch):
    asked = []
    monkeypatch.setattr(secrets, "randbelow", lambda top: asked.append(top) or 42)
    recorder = Recorder(site)
    cookie_of(ask_code(site.port, NORMAL))
    assert asked == [10**6]
    assert recorder.puts == [("forgot", NORMAL, "000042")]


def test_rc38b_c14_every_kind_of_address_gets_the_same_answer_with_the_same_database_calls(site, monkeypatch):
    recorder = Recorder(site)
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
            answer = ask_code(site.port, address, cookie=None)
            value = cookie_of(answer)
            seen[address] = (
                answer.status,
                [(name, text.replace(value, "TOKEN")) for name, text in answer.pairs if name != "date"],
                answer.body,
                list(statements),
            )
    for address in FIVE_KINDS:
        assert seen[address] == seen[NORMAL], address
    calls = seen[NORMAL][3]
    assert any("website_codes" in sql for sql in calls)
    for private in ("website_users", "website_requests"):
        assert [sql for sql in calls if private in sql] == [], "the request must not look the address up"
    assert site.scrypt.calls == []
    assert recorder.puts == [("forgot", address, "123456") for address in FIVE_KINDS]


def test_rc38b_c14_only_a_normal_account_and_an_admin_get_an_email(site):
    for address in (UNKNOWN, WAITING, DECLINED):
        cookie_of(ask_code(site.port, address))
    sends_nothing_more(site, [])
    assert site.scrypt.calls == []


def test_rc38b_c15_the_answer_comes_before_the_email_also_when_gmail_hangs(site):
    site.gmail.hang()
    for address in (NORMAL, OTHER, UNKNOWN):
        started = time.monotonic()
        cookie_of(ask_code(site.port, address))
        assert time.monotonic() - started < 2
    assert site.gmail.delivered == []
    site.gmail.release()
    eventually(lambda: len(site.gmail.delivered) == 2, what="both emails")


@pytest.mark.parametrize(
    "typed", ["userexample.com", "user@localhost", "a@example.com,b@example.com", "user@example.com\nBcc: x@y.zz",
              '"user"@example.com', "us\u0435r@example.com", ""],
)
def test_rc38b_c20_what_is_not_an_address_gives_400_and_stores_nothing(site, typed):
    answer = ask_code(site.port, typed)
    assert answer.status == 400 and BAD_ADDRESS_LINE in page_text(answer)
    assert fields_of(answer, "/forgot") == ["email"]
    assert cookies_set(answer) == [] and codes(site.db) == []
    sends_nothing_more(site, [])


@pytest.mark.parametrize("address", [NORMAL, UNKNOWN])
def test_rc38b_c20_the_6th_ask_gives_429_and_its_line(site, address):
    values = [cookie_of(ask_code(site.port, address)) for _ in range(5)]
    before = codes(site.db)
    answer = ask_code(site.port, address, earlier=values[-1])
    assert answer.status == 429 and TOO_MANY_CODES_LINE in page_text(answer)
    assert fields_of(answer, "/forgot") == ["email"]
    assert address not in answer.text and cookies_set(answer) == []
    assert codes(site.db) == before
    assert "code refused" in site.logged
    # the emails of the first five asks go out in the background, so they may still be on their way
    if address == NORMAL:
        eventually(lambda: len(emails_to(site.gmail, NORMAL, "your raincheck code")) == 5, what="the 5 emails")
    sends_nothing_more(site, [m for m in site.gmail.attempts if m.receivers == [NORMAL]])


@pytest.mark.parametrize(
    "name, value", [("SENDER_PASSWORD", None), ("SENDER_EMAIL", None), ("RAINCHECK_DRY_RUN", "1")]
)
def test_rc38b_c22_without_email_every_address_gets_the_same_503_and_nothing_is_stored_or_printed(
    site, monkeypatch, capfd, caplog, name, value
):
    if value is None:
        monkeypatch.delenv(name)
    else:
        monkeypatch.setenv(name, value)
    answers = [ask_code(site.port, address, cookie=None) for address in (*FIVE_KINDS, "not an address")]
    for answer in answers:
        assert answer.status == 503 and NO_EMAILS_LINE in page_text(answer)
        assert answer.body == answers[0].body and cookies_set(answer) == []
    assert fields_of(answers[0], "/forgot") == ["email"]
    assert codes(site.db) == []
    time.sleep(0.2)
    assert site.gmail.attempts == []
    captured = capfd.readouterr()
    everything = captured.out + captured.err + caplog.text + "\n".join(site.logged)
    for address in FIVE_KINDS:
        assert address not in everything


@pytest.mark.parametrize("fault", [missing_database, locked_database, broken_file])
def test_rc38b_c20_an_ask_with_a_database_that_cannot_be_used_gets_503_and_sends_nothing(site, monkeypatch, fault):
    recorder = Recorder(site)
    with fault(site.db, monkeypatch):
        answer = ask_code(site.port, NORMAL, cookie=None)
    assert answer.status == 503 and cookies_set(answer) == []
    assert answer.document.all("input") == []
    assert recorder.puts == []
    assert NORMAL not in "\n".join(site.logged) and str(site.db.parent) not in "\n".join(site.logged)


@pytest.mark.parametrize("path", ["/forgot", "/forgot/code"])
@pytest.mark.parametrize("origin", [None, "http://evil.example", "null"])
def test_rc38b_c44_a_form_from_somewhere_else_gets_403_and_does_nothing(site, path, origin):
    fields = {"email": NORMAL} if path == "/forgot" else {
        "code": "123456", "password": NEW_PASSWORD, "password_again": NEW_PASSWORD,
    }
    value, _ = ask_and_read(site.port, site.gmail, NORMAL)
    before = codes(site.db)
    answer = post(site.port, path, fields, origin=origin, headers=code_cookie(value))
    assert answer.status == 403
    assert codes(site.db) == before and site.scrypt.calls == []


@pytest.mark.parametrize(
    "body", ["", "mail=a%40b.cd", "email=a%40b.cd&email=a%40b.cd", "email=a%40b.cd&x=1", b"email=\xff"],
    ids=["empty", "wrong-name", "twice", "extra", "bytes"],
)
def test_rc38b_c20_a_malformed_ask_gets_400(site, body):
    answer = post(site.port, "/forgot", body)
    assert answer.status == 400 and codes(site.db) == []


def test_rc38b_c20_an_ask_of_more_than_4096_bytes_gets_413(site):
    assert post(site.port, "/forgot", "email=" + "a" * 4091).status == 413
    assert codes(site.db) == []


# ---------------------------------------------------------------- the new password


def test_rc38b_c16_the_right_code_and_a_good_password_change_the_password(site):
    mine = [logged_in(site.server, None, NORMAL), logged_in(site.server, None, NORMAL)]
    others = [logged_in(site.server, None, OTHER), logged_in(site.server, None, ADMIN)]
    untouched = [stored_hash(site, OTHER), stored_hash(site, ADMIN)]
    value, code = ask_and_read(site.port, site.gmail, NORMAL)

    changed(send_code(site.port, value, code, cookie=None))

    assert sessions_of(site.db, NORMAL) == []
    assert not password_is(site, NORMAL, PASSWORD)
    assert password_is(site, NORMAL, NEW_PASSWORD)
    assert not any(works(site.server, session) for session in mine)
    assert all(works(site.server, session) for session in others)
    assert [stored_hash(site, OTHER), stored_hash(site, ADMIN)] == untouched
    assert "password changed" in site.logged
    assert NEW_PASSWORD not in everything_stored(site.db)


def test_rc38b_c16_the_logged_in_browser_of_another_person_does_not_matter(site):
    admin = logged_in(site.server, None, ADMIN)
    value, code = ask_and_read(site.port, site.gmail, NORMAL)
    changed(send_code(site.port, value, code, cookie=admin))
    assert works(site.server, admin) and password_is(site, NORMAL, NEW_PASSWORD)


@pytest.mark.parametrize("written", ["{0} {1}", " {0}{1} ", "{0}  {1}"], ids=["as-in-the-email", "around", "two"])
def test_rc38b_c16_a_code_may_be_typed_with_spaces(site, written):
    value, code = ask_and_read(site.port, site.gmail, NORMAL)
    changed(send_code(site.port, value, written.format(code[:3], code[3:])))


@pytest.mark.parametrize(
    "password", ["x" * 12, "y" * 200, "\U0001f9e5" * 200, "  spaces kept  "],
    ids=["12", "200", "200-wide", "spaces"],
)
def test_rc38b_c20_passwords_of_12_to_200_characters_work_as_typed(site, password):
    value, code = ask_and_read(site.port, site.gmail, NORMAL)
    changed(send_code(site.port, value, code, password))
    assert password_is(site, NORMAL, password)


@pytest.mark.parametrize(
    "password, again, line",
    [
        ("x" * 11, None, LENGTH_LINE), ("x" * 201, None, LENGTH_LINE), ("", None, LENGTH_LINE),
        (NEW_PASSWORD, NEW_PASSWORD + "x", DIFFER_LINE),
    ],
    ids=["11", "201", "empty", "differ"],
)
def test_rc38b_c20_a_refused_password_uses_no_try_and_runs_no_scrypt(site, password, again, line):
    value, code = ask_and_read(site.port, site.gmail, NORMAL)
    old = stored_hash(site, NORMAL)
    for _ in range(6):
        answer = send_code(site.port, value, code, password, again)
        refused_with(answer, 400, line)
        assert code not in answer.text and (not password or password not in answer.text)
    assert codes(site.db)[0]["tries"] == 0
    assert site.scrypt.calls == [] and stored_hash(site, NORMAL) == old
    changed(send_code(site.port, value, code))


def test_rc38b_c20_a_wrong_code_gives_401_and_its_line(site):
    value, code = ask_and_read(site.port, site.gmail, NORMAL)
    old = stored_hash(site, NORMAL)
    wrong = another_code(code)
    answer = send_code(site.port, value, wrong)
    refused_with(answer, 401, WRONG_CODE_LINE)
    assert wrong not in answer.text and NEW_PASSWORD not in answer.text
    assert codes(site.db)[0]["tries"] == 1
    assert site.scrypt.calls == [] and stored_hash(site, NORMAL) == old
    assert "code wrong" in site.logged


@pytest.mark.parametrize(
    "typed", ["", "12345", "1234567", "abcdef", "12345x", "-12345", "\uff11\uff12\uff13\uff14\uff15\uff16"],
    ids=["empty", "five", "seven", "letters", "a-letter", "a-sign", "wide-digits"],
)
def test_rc38b_c20_what_is_not_6_digits_is_a_wrong_code_and_uses_no_try(site, typed):
    value, code = ask_and_read(site.port, site.gmail, NORMAL)
    for _ in range(6):
        refused_with(send_code(site.port, value, typed), 401, WRONG_CODE_LINE)
    assert codes(site.db)[0]["tries"] == 0 and site.scrypt.calls == []
    changed(send_code(site.port, value, code))


def test_rc38b_c19_the_5th_try_may_be_the_right_one(site):
    value, code = ask_and_read(site.port, site.gmail, NORMAL)
    for _ in range(4):
        refused_with(send_code(site.port, value, another_code(code)), 401, WRONG_CODE_LINE)
    changed(send_code(site.port, value, code))
    assert password_is(site, NORMAL, NEW_PASSWORD)


def test_rc38b_c20_after_5_wrong_tries_the_code_is_over(site):
    value, code = ask_and_read(site.port, site.gmail, NORMAL)
    for _ in range(5):
        refused_with(send_code(site.port, value, another_code(code)), 401, WRONG_CODE_LINE)
    refused_with(send_code(site.port, value, code), 401, OVER_LINE)
    assert password_is(site, NORMAL, PASSWORD)


def test_rc38b_c20_a_code_works_for_14_minutes_59_seconds(site):
    value, code = ask_and_read(site.port, site.gmail, NORMAL)
    site.clock.now = NOW + timedelta(minutes=14, seconds=59)
    changed(send_code(site.port, value, code))


def test_rc38b_c20_a_code_is_over_after_15_minutes(site):
    value, code = ask_and_read(site.port, site.gmail, NORMAL)
    site.clock.now = NOW + timedelta(minutes=15)
    refused_with(send_code(site.port, value, code), 401, OVER_LINE)
    assert site.scrypt.calls == []


@pytest.mark.parametrize("value", [None, "", "made-up-value", "a b;c"], ids=["none", "empty", "unknown", "malformed"])
def test_rc38b_c18_without_a_code_for_this_browser_the_code_is_over(site, value):
    _, code = ask_and_read(site.port, site.gmail, NORMAL)
    refused_with(send_code(site.port, value, code), 401, OVER_LINE)
    assert codes(site.db)[0]["tries"] == 0 and site.scrypt.calls == []
    assert password_is(site, NORMAL, PASSWORD)


def test_rc38b_c18_the_code_cookie_is_found_among_other_cookies(site):
    value, code = ask_and_read(site.port, site.gmail, NORMAL)
    cookies = [("Cookie", f"other=1; bad cookie; {CODE_COOKIE}={value}; last=2")]
    changed(post(
        site.port, "/forgot/code", {"code": code, "password": NEW_PASSWORD, "password_again": NEW_PASSWORD},
        headers=cookies,
    ))


def test_rc38b_c18_the_same_code_a_second_time_is_over_and_changes_nothing(site):
    value, code = ask_and_read(site.port, site.gmail, NORMAL)
    changed(send_code(site.port, value, code))
    stored = stored_hash(site, NORMAL)
    refused_with(send_code(site.port, value, code, "yet-another-passphrase"), 401, OVER_LINE)
    assert stored_hash(site, NORMAL) == stored


def test_rc38b_c18_a_code_for_a_new_account_changes_no_password(site):
    assert db.add_website_code(sha256(token()), "create", NORMAL, code_mac(token(), "123456"), NOW) is True
    answer = send_code(site.port, token(), "123456")
    assert answer.status == 401 and (OVER_LINE in page_text(answer) or WRONG_CODE_LINE in page_text(answer))
    assert password_is(site, NORMAL, PASSWORD)


def test_rc38b_c18_a_code_from_another_browser_changes_nothing(site):
    first, first_code = ask_and_read(site.port, site.gmail, NORMAL)
    second, second_code = ask_and_read(site.port, site.gmail, NORMAL)
    if first_code != second_code:
        refused_with(send_code(site.port, second, first_code), 401, WRONG_CODE_LINE)
    assert password_is(site, NORMAL, PASSWORD)


def test_rc38b_c18_a_replaced_code_is_over_and_the_new_one_works(site):
    first, first_code = ask_and_read(site.port, site.gmail, NORMAL)
    second, second_code = ask_and_read(site.port, site.gmail, NORMAL, earlier=first)
    assert second != first
    refused_with(send_code(site.port, first, first_code), 401, OVER_LINE)
    changed(send_code(site.port, second, second_code))


def test_rc38b_c19_another_browsers_code_and_its_wrong_tries_leave_the_first_one(site):
    first, first_code = ask_and_read(site.port, site.gmail, NORMAL)
    second, second_code = ask_and_read(site.port, site.gmail, NORMAL)
    for _ in range(6):
        send_code(site.port, second, another_code(second_code))
    refused_with(send_code(site.port, second, second_code), 401, OVER_LINE)
    changed(send_code(site.port, first, first_code))


def test_rc38b_c18_two_correct_uses_at_once_change_the_password_once(site):
    value, code = ask_and_read(site.port, site.gmail, NORMAL)
    site.scrypt.delay = 0.1
    passwords = ("the-first-made-up-passphrase", "the-second-made-up-passphrase")
    start, answers = threading.Barrier(2), {}

    def use(password):
        start.wait(10)
        answers[password] = send_code(site.port, value, code, password, timeout=30)

    threads = [threading.Thread(target=use, args=(password,)) for password in passwords]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    site.scrypt.delay = 0
    assert sorted(answer.status for answer in answers.values()) == [303, 401]
    winner, loser = sorted(passwords, key=lambda password: answers[password].status)
    refused_with(answers[loser], 401, OVER_LINE)
    assert password_is(site, NORMAL, winner) and not password_is(site, NORMAL, loser)
    ask_and_read(site.port, site.gmail, OTHER)
    assert len(emails_to(site.gmail, NORMAL, "your raincheck password was changed")) == 1


def test_rc38b_c18_a_code_that_is_replaced_while_the_password_is_hashed_changes_nothing(site):
    value, code = ask_and_read(site.port, site.gmail, NORMAL)
    old = stored_hash(site, NORMAL)
    site.scrypt.during = lambda: db.add_website_code(
        sha256(token()), "forgot", NORMAL, "a" * 64, NOW, replaces=sha256(value)
    )
    refused_with(send_code(site.port, value, code), 401, OVER_LINE)
    assert stored_hash(site, NORMAL) == old


def test_rc38b_c18_an_account_that_is_removed_while_the_password_is_hashed_stays_removed(site):
    value, code = ask_and_read(site.port, site.gmail, NORMAL)
    site.scrypt.during = lambda: db.remove_website_user(NORMAL)
    refused_with(send_code(site.port, value, code), 401, OVER_LINE)
    assert db.get_website_user(NORMAL) is None


def test_rc38b_c17_a_login_with_the_old_password_that_is_being_checked_gets_no_session(site, monkeypatch):
    import website_accounts

    value, code = ask_and_read(site.port, site.gmail, NORMAL)
    real, during = website_accounts.check_login, []

    def check(email, password):
        found = real(email, password)
        if not during:  # the change happens after the old password was checked, before the session is stored
            during.append(send_code(site.port, value, code))
        return found

    monkeypatch.setattr(website_accounts, "check_login", check)
    answer = login(site.port, NORMAL, PASSWORD)
    changed(during[0])
    assert answer.status == 401 and cookies_set(answer) == []
    assert sessions_of(site.db, NORMAL) == []


def test_rc38b_c18_a_restart_of_the_server_loses_no_code(site, monkeypatch):
    value, code = ask_and_read(site.port, site.gmail, NORMAL)
    send_code(site.port, value, another_code(code))
    with serving(monkeypatch, site.db, site.clock) as restarted:
        changed(send_code(restarted.port, value, code))


@pytest.mark.parametrize("fault", [missing_database, locked_database, broken_file])
def test_rc38b_c20_a_code_with_a_database_that_cannot_be_used_gets_503(site, monkeypatch, fault):
    value, code = ask_and_read(site.port, site.gmail, NORMAL)
    with fault(site.db, monkeypatch):
        answer = send_code(site.port, value, code, cookie=None)
    assert answer.status == 503 and answer.document.all("input") == []
    assert site.scrypt.calls == []
    logged = "\n".join(site.logged)
    for private in (NORMAL, code, value, NEW_PASSWORD, str(site.db.parent)):
        assert private not in logged
    changed(send_code(site.port, value, code))


def good_body(password=NEW_PASSWORD):
    return urlencode({"code": "123456", "password": password, "password_again": password})


@pytest.mark.parametrize(
    "body",
    ["", "code=123456&password=abcdefghijklm", good_body() + "&x=1", good_body() + "&code=123456",
     good_body().replace("password_again", "again"), b"code=\xff&password=a&password_again=a"],
    ids=["empty", "missing", "extra", "twice", "wrong-name", "bytes"],
)
def test_rc38b_c20_a_malformed_code_form_gets_400_and_uses_no_try(site, body):
    value, _ = ask_and_read(site.port, site.gmail, NORMAL)
    answer = post(site.port, "/forgot/code", body, headers=code_cookie(value))
    assert answer.status == 400
    assert codes(site.db)[0]["tries"] == 0 and site.scrypt.calls == []


def test_rc38b_c20_the_code_page_reads_8192_bytes_and_no_more(site):
    start = "code=123456&password=x&password_again="
    for size, status in ((8192, 400), (8193, 413)):
        answer = post(site.port, "/forgot/code", start + "x" * (size - len(start)))
        assert answer.status == status, size


# ---------------------------------------------------------------- an admin's account


def test_rc38b_c21_an_admin_gets_email_3_and_no_code(site):
    cookie_of(ask_code(site.port, ADMIN))
    eventually(lambda: emails_to(site.gmail, ADMIN), what="the email")
    (message,) = emails_to(site.gmail, ADMIN)
    assert message.header("Subject") == "your raincheck password"
    (sender,) = message.parsed["From"].addresses
    assert (sender.display_name, sender.addr_spec) == ("raincheck", SENDER)
    sentences = (
        "somebody asked to change the password of this admin account. that works only on the mac, with: "
        ".venv/bin/python src/website_accounts.py password <email>",
        "if it was not you, ignore this email.",
    )
    for sentence in sentences:
        assert sentence in message.words
        assert sentence in " ".join(unescape(message.html_words).split())
    assert not re.search(r"\d{3} ?\d{3}", message.words + message.header("Subject"))


def test_rc38b_c21_no_code_changes_an_admins_password_also_when_it_is_guessed(site, monkeypatch):
    session = logged_in(site.server, None, ADMIN)
    old = stored_hash(site, ADMIN)
    monkeypatch.setattr(secrets, "randbelow", lambda top: 654321)
    value = cookie_of(ask_code(site.port, ADMIN))
    refused_with(send_code(site.port, value, "654321"), 401, OVER_LINE)
    assert stored_hash(site, ADMIN) == old and works(site.server, session)
    assert password_is(site, ADMIN, PASSWORD)
    eventually(lambda: emails_to(site.gmail, ADMIN, "your raincheck password"), what="email 3")
    sends_nothing_more(site, [m for m in site.gmail.attempts if m.receivers == [ADMIN]])
    assert [m.header("Subject") for m in emails_to(site.gmail, ADMIN)] == ["your raincheck password"]


@pytest.mark.parametrize("address", [UNKNOWN, WAITING, DECLINED])
def test_rc38b_c21_a_guessed_code_without_an_account_changes_nothing(site, monkeypatch, address):
    monkeypatch.setattr(secrets, "randbelow", lambda top: 654321)
    value = cookie_of(ask_code(site.port, address))
    before = [db.get_website_user(a) for a in (NORMAL, OTHER, ADMIN, address)]
    refused_with(send_code(site.port, value, "654321"), 401, OVER_LINE)
    assert [db.get_website_user(a) for a in (NORMAL, OTHER, ADMIN, address)] == before


# ---------------------------------------------------------------- reload, and email 6


def test_rc38b_c23_no_get_writes_to_the_database_or_sends_anything(site):
    value, code = ask_and_read(site.port, site.gmail, NORMAL)
    changed(send_code(site.port, value, code))
    eventually(lambda: emails_to(site.gmail, NORMAL, "your raincheck password was changed"), what="email 6")
    before, sent = site.db.read_bytes(), len(site.gmail.attempts)
    for path in ("/forgot", "/forgot/code", "/forgot/done", "/forgot/done", "/"):
        answer = site.server.get(path, cookie=None, headers=code_cookie(value))
        assert answer.status == 200 and cookies_set(answer) == [], path
    time.sleep(0.2)
    assert site.db.read_bytes() == before and len(site.gmail.attempts) == sent


def test_rc38b_c24_after_the_change_the_owner_gets_email_6(site):
    value, code = ask_and_read(site.port, site.gmail, NORMAL)
    changed(send_code(site.port, value, code))
    eventually(lambda: emails_to(site.gmail, NORMAL, "your raincheck password was changed"), what="email 6")
    (message,) = emails_to(site.gmail, NORMAL, "your raincheck password was changed")
    sentence = (
        "the password of your account was changed, and every browser was logged out. "
        "if it was not you, tell the person who runs raincheck."
    )
    assert sentence in message.words and sentence in message.html_words
    (sender,) = message.parsed["From"].addresses
    assert (sender.display_name, sender.addr_spec) == ("raincheck", SENDER)
    for private in (code, NEW_PASSWORD):
        assert private not in message.parsed.as_string()


def test_rc38b_c24_a_password_changes_also_when_emails_do_not_work(site, monkeypatch, capfd):
    value, code = ask_and_read(site.port, site.gmail, NORMAL)
    monkeypatch.setenv("RAINCHECK_DRY_RUN", "1")
    changed(send_code(site.port, value, code))
    time.sleep(0.2)
    captured = capfd.readouterr()
    assert NORMAL not in captured.out + captured.err
    assert emails_to(site.gmail, NORMAL, "your raincheck password was changed") == []
    assert password_is(site, NORMAL, NEW_PASSWORD)


# ---------------------------------------------------------------- criterion 43


def test_rc38b_c43_after_runs_with_failures_nothing_private_is_in_a_log_or_the_output(site, capfd, caplog):
    caplog.set_level("DEBUG")
    value = cookie_of(ask_code(site.port, NORMAL))
    second, code = ask_and_read(site.port, site.gmail, OTHER)
    send_code(site.port, second, another_code(code))
    send_code(site.port, second, code, "short")
    send_code(site.port, second, code, NEW_PASSWORD, "different-passphrase")
    send_code(site.port, None, code)
    changed(send_code(site.port, second, code))
    send_code(site.port, second, code)
    for _ in range(5):
        ask_code(site.port, UNKNOWN)
    ask_code(site.port, UNKNOWN)
    ask_code(site.port, "not-an-address")
    # last, because this email gets its second try only after 30 seconds
    eventually(lambda: emails_to(site.gmail, OTHER, "your raincheck password was changed"), what="email 6")
    attempts = len(site.gmail.attempts)
    site.gmail.failures = 1
    cookie_of(ask_code(site.port, NORMAL))
    eventually(lambda: len(site.gmail.attempts) > attempts, what="the failed attempt")
    time.sleep(0.2)

    captured = capfd.readouterr()
    logged = "\n".join(site.logged)
    everything = captured.out + captured.err + caplog.text + logged
    for private in (
        NORMAL, OTHER, UNKNOWN, SENDER, "not-an-address", value, second, code, f"{code[:3]} {code[3:]}",
        NEW_PASSWORD, PASSWORD, "different-passphrase",
    ):
        assert private not in everything, private
    for line in ("code asked", "code wrong", "code refused", "password changed"):
        assert line in site.logged, line
