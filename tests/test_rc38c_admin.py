"""RC-38c criteria 25 to 29, 32, 34, 43, and 44: the admin's page `/requests`, `approve`, and `decline`.

The real test server with a fake Gmail and a made-up clock; the requests are put into the table directly, because
`create account` belongs to RC-38d.
What the specification leaves open is written in rc38_helpers.
"""
import contextlib
import secrets
import socket
import sqlite3
import threading
import time
from types import SimpleNamespace

import pytest

import db
import website_accounts
from rc34b_helpers import TOKEN, Clock, css_rules, make_db, row, serving, style_of
from rc37a_helpers import (
    PASSWORD, FakeScrypt, add_admin, add_session, command, execute, logged_in, login, post, query,
    raw_post,
)
from rc38_helpers import (
    APPROVED_SUBJECT, APPROVED_WORDS, DAY, DECLINED_SUBJECT, DECLINED_WORDS, GONE_REQUEST_LINE, MINUTE, MONTH,
    NOBODY_LINE, NOW, SECOND, SENDER, FakeGmail, FakeTime, accounts_of, add_declined, add_waiting, allow_email,
    ancestors, decide, declarations_for, emails_to, eventually, in_order, key, requests_, sent_by, stamp, users,
)
from watch import website
from test_rc34b_server import broken_file, locked_database, missing_database, older_version

# `serving` replaces it with nothing while a server runs
CLEANUP = db.clean_website_accounts

ADMIN = "boss@example.com"
SECOND_ADMIN = "deputy@example.com"
NORMAL = "user@example.com"
ASKER = "asker@example.com"
LATER = "later@example.com"
FOREIGN_ORIGINS = [
    None, "null", "http://localhost:8734", "https://127.0.0.1:8734", "http://127.0.0.1:8735", "http://evil.example",
]


@pytest.fixture
def site(monkeypatch):
    allow_email(monkeypatch)
    gmail = FakeGmail(monkeypatch)
    database = make_db()
    with serving(monkeypatch, database, Clock(NOW)) as server:
        scrypt = FakeScrypt(monkeypatch)
        add_admin(monkeypatch, ADMIN)
        assert command(monkeypatch, ["add", NORMAL], [PASSWORD, PASSWORD]).code == 0
        admin = logged_in(server, monkeypatch, ADMIN)
        normal = logged_in(server, monkeypatch, NORMAL)
        server.logged.clear()
        scrypt.calls.clear()
        try:
            yield SimpleNamespace(
                server=server, port=server.port, db=database, clock=server.clock, gmail=gmail, scrypt=scrypt,
                logged=server.logged, admin=admin, normal=normal,
            )
        finally:
            gmail.release()


class Recorder:
    """Stands for the server's sender: what a request hands over, and the database at that moment."""

    def __init__(self, site):
        site.server.server.mailer.stop()
        self.db, self.puts, self.rows_then = site.db, [], []
        site.server.server.mailer = self

    def put(self, kind, email, code=None):
        self.rows_then.append(requests_(self.db))
        self.puts.append((kind, email, code))

    def stop(self):
        pass


def get(site, path="/requests", cookie="admin", **options):
    cookie = {"admin": site.admin, "normal": site.normal}.get(cookie, cookie)
    return site.server.get(path, cookie=cookie, **options)


def press(site, action, value, cookie="admin", **options):
    cookie = {"admin": site.admin, "normal": site.normal}.get(cookie, cookie)
    return decide(site.port, action, value, cookie=cookie, **options)


def the_page(site):
    answer = get(site)
    assert answer.status == 200, answer.status
    return answer


def decided(answer):
    assert (answer.status, answer.header("location")) == (303, "/requests"), (answer.status, answer.text)


def gone(answer):
    assert answer.status == 404, answer.status
    assert GONE_REQUEST_LINE in " ".join(answer.document.one("body").text.split()), answer.text


def state(site):
    return users(site.db), requests_(site.db), query(site.db, "SELECT * FROM website_sessions ORDER BY token_hash")


def without_date(answer):
    return answer.status, [(n, v) for n, v in answer.pairs if n != "date"], answer.body


def shown(site):
    """The visible words and buttons of `/requests`, in the page's order."""
    return list(in_order(the_page(site).document.one("body")))


def buttons(document):
    return [(node.text.strip(), node) for node in document.all("button")]


def words_of(answer):
    return " ".join(answer.document.one("body").text.split())


def quiet(site, recorder):
    assert recorder.puts == [] and site.gmail.attempts == []


# ---------------------------------------------------------------- criterion 25 and the design: what the page shows


def test_rc38c_c25_the_admin_sees_who_is_waiting_the_oldest_first(site):
    newest = add_waiting(site.db, "a-newest@example.com", 1, asked_at=NOW - DAY)
    oldest = add_waiting(site.db, "c-oldest@example.com", 2, asked_at=NOW - 9 * DAY)
    middle = add_waiting(site.db, "b-middle@example.com", 3, asked_at=NOW - 4 * DAY)
    seen = shown(site)
    words = [item if isinstance(item, str) else (item.text.strip(), item.attrs.get("value")) for item in seen]
    wanted = [
        "open",
        "c-oldest@example.com", "asked 2026-11-19", ("approve", oldest), ("decline", oldest),
        "b-middle@example.com", "asked 2026-11-24", ("approve", middle), ("decline", middle),
        "a-newest@example.com", "asked 2026-11-27", ("approve", newest), ("decline", newest),
    ]
    assert words == wanted


def test_rc38c_c25_the_link_at_the_top_leads_to_the_open_listings(site):
    add_waiting(site.db, ASKER)
    document = the_page(site).document
    (link,) = document.all("a")
    assert (link.attrs.get("href"), link.text.strip()) == ("/", "open")
    assert "hidden" not in link.attrs


def test_rc38c_c25_each_button_sends_one_field_with_the_reference_to_requests(site):
    first = add_waiting(site.db, ASKER, 1, asked_at=NOW - DAY)
    second = add_waiting(site.db, LATER, 2)
    document = the_page(site).document
    got = [sent_by(document, button) for _, button in buttons(document)]
    assert got == [
        ("post", "/requests", [(action, value)])
        for value in (first, second) for action in ("approve", "decline")
    ]
    for form in document.all("form"):
        assert form.attrs.get("enctype", "application/x-www-form-urlencoded") == "application/x-www-form-urlencoded"


def test_rc38c_c25_without_requests_the_page_says_that_nobody_is_waiting(site):
    add_declined(site.db, ASKER)
    answer = the_page(site)
    assert NOBODY_LINE in words_of(answer)
    assert answer.document.all("button") == [] and ASKER not in answer.text
    (link,) = answer.document.all("a")
    assert (link.attrs.get("href"), link.text.strip()) == ("/", "open")


def test_rc38c_c25_with_requests_it_does_not_say_that_nobody_is_waiting(site):
    add_waiting(site.db, ASKER)
    assert NOBODY_LINE not in words_of(the_page(site))


def test_rc38c_c25_a_declined_request_is_not_listed(site):
    add_declined(site.db, ASKER, 1)
    add_waiting(site.db, LATER, 2)
    answer = the_page(site)
    assert LATER in answer.text and ASKER not in answer.text
    assert [button.attrs.get("value") for _, button in buttons(answer.document)] == [key(2), key(2)]


def test_rc38c_c25_the_page_is_plain_without_script_or_header_and_holds_no_password_hash(site):
    add_waiting(site.db, ASKER, password_hash="scrypt$very-recognisable-made-up-hash")
    answer = the_page(site)
    for tag in ("script", "header", "img", "input", "select", "progress"):
        found = [n for n in answer.document.all(tag) if n.attrs.get("type") != "hidden"]
        assert found == [], tag
    assert "recognisable" not in answer.text
    assert answer.document.one("title").raw_text().strip() == "RainCheck"
    assert answer.header("content-type").startswith("text/html")


def test_rc38c_c25_the_buttons_are_visible_and_blue_like_log_out(site):
    add_waiting(site.db, ASKER)
    document = the_page(site).document
    rules = css_rules(style_of(document))
    for _, button in buttons(document):
        assert all(node.attrs.get("id") != "login" for node in ancestors(button)), "the see-through button's rules"
        found = declarations_for(rules, button)
        assert "color:#0f55e8" in found and "opacity:0" not in found and "display:none" not in found, found
        assert all("hidden" not in node.attrs for node in ancestors(button))


def test_rc38c_c44_the_page_has_the_policy_of_every_page_and_contacts_nobody_else(site):
    add_waiting(site.db, ASKER)
    answer, other = the_page(site), site.server.get("/forgot", cookie=None)
    changing = ("date", "content-length")
    assert [p for p in answer.pairs if p[0] not in changing] == [p for p in other.pairs if p[0] not in changing]
    assert "form-action 'self'" in answer.header("content-security-policy")
    for node in answer.document.all():
        for name in ("href", "src", "action", "formaction"):
            address = node.attrs.get(name, "")
            assert address == "" or address.startswith(("data:", "/")) and not address.startswith("//"), address


def test_rc38c_c25_looking_at_the_page_writes_nothing(site):
    add_waiting(site.db, ASKER)
    add_waiting(site.db, "too-old@example.com", 2, asked_at=NOW - 40 * DAY)
    recorder = Recorder(site)
    before = site.db.read_bytes()
    for path in ("/requests", f"/requests?approve={key(1)}", f"/requests?decline={key(1)}", "/requests", "/"):
        assert get(site, path).status == 200, path
    assert site.db.read_bytes() == before
    quiet(site, recorder)


# ---------------------------------------------------------------- criterion 25: everybody else


@pytest.mark.parametrize("method", ["GET", "PUT", "DELETE"])
@pytest.mark.parametrize("waiting", [True, False])
def test_rc38c_c25_for_a_normal_user_the_page_does_not_exist_byte_for_byte(site, method, waiting):
    if waiting:
        add_waiting(site.db, ASKER)
    theirs = get(site, "/requests", "normal", method=method)
    unknown = get(site, "/no-such-page", "normal", method=method)
    assert without_date(theirs) == without_date(unknown)
    if method == "GET":
        assert theirs.status == 404


def test_rc38c_c25_a_normal_users_404_is_the_same_also_with_a_query(site):
    add_waiting(site.db, ASKER)
    assert without_date(get(site, "/requests?x=1", "normal")) == without_date(get(site, "/no-such-page", "normal"))


NOT_SESSIONS = ["none", "unknown", "expired", "logged-out", "removed", "empty"]


def no_session(site, kind, monkeypatch):
    if kind == "none":
        return None
    if kind == "unknown":
        return "made-up-token-that-nobody-has"
    if kind == "empty":
        return ""
    if kind == "expired":
        add_session(site.db, ADMIN, "expired-token", NOW - SECOND)
        return "expired-token"
    if kind == "logged-out":
        assert post(site.port, "/logout", cookie=site.admin).status == 303
        return site.admin
    execute(site.db, "PRAGMA foreign_keys = ON")
    assert command(monkeypatch, ["remove", ADMIN]).code == 0
    return site.admin


@pytest.mark.parametrize("kind", NOT_SESSIONS)
def test_rc38c_c25_without_a_session_a_get_leads_home_as_for_sold(site, monkeypatch, kind):
    add_waiting(site.db, ASKER)
    cookie = no_session(site, kind, monkeypatch)
    answer = get(site, "/requests", cookie)
    assert (answer.status, answer.header("location")) == (303, "/")
    assert without_date(answer) == without_date(get(site, "/sold", cookie))
    assert ASKER not in answer.everything


@pytest.mark.parametrize("kind", NOT_SESSIONS)
@pytest.mark.parametrize("action", ["approve", "decline"])
def test_rc38c_c25_without_a_session_a_post_leads_home_and_decides_nothing(site, monkeypatch, kind, action):
    value = add_waiting(site.db, ASKER)
    cookie = no_session(site, kind, monkeypatch)
    recorder = Recorder(site)
    before = state(site)
    answer = press(site, action, value, cookie)
    assert (answer.status, answer.header("location")) == (303, "/")
    assert state(site) == before
    quiet(site, recorder)


@pytest.mark.parametrize("body", [
    "approve={key}", "decline={key}", "", "approve={key}&decline={key}", "other={key}", "approve={gone}", "nonsense",
])
def test_rc38c_c25_a_normal_user_cannot_decide_and_gets_404_whatever_they_send(site, body):
    add_waiting(site.db, ASKER)
    recorder = Recorder(site)
    before = state(site)
    answer = post(site.port, "/requests", body.format(key=key(1), gone=key(9)), cookie=site.normal)
    assert answer.status == 404, answer.status
    assert without_date(answer) == without_date(post(site.port, "/no-such-page", cookie=site.normal))
    assert state(site) == before
    quiet(site, recorder)


def test_rc38c_c25_the_session_is_read_again_for_each_press(site):
    value = add_waiting(site.db, ASKER)
    assert the_page(site)
    execute(site.db, "UPDATE website_users SET is_admin = 0 WHERE email = ?", (ADMIN,))
    recorder = Recorder(site)
    before = state(site)
    assert press(site, "approve", value).status == 404
    assert get(site).status == 404
    assert state(site) == before
    quiet(site, recorder)


def test_rc38c_c25_an_admin_cookie_among_other_cookies_is_still_the_admin(site):
    add_waiting(site.db, ASKER)
    answer = site.server.get(
        "/requests", cookie=None, headers=[("Cookie", f'junk="a b"; raincheck_session={site.admin}; x=1')],
    )
    assert answer.status == 200 and ASKER in answer.text


# ---------------------------------------------------------------- criterion 26: Origin, Host, and the form


@pytest.mark.parametrize("action", ["approve", "decline"])
@pytest.mark.parametrize("origin", FOREIGN_ORIGINS)
def test_rc38c_c26_a_press_from_somewhere_else_gets_403_and_decides_nothing(site, action, origin):
    value = add_waiting(site.db, ASKER)
    recorder = Recorder(site)
    before = state(site)
    assert press(site, action, value, origin=origin).status == 403
    assert state(site) == before
    quiet(site, recorder)


def test_rc38c_c26_two_origin_headers_get_403(site):
    value = add_waiting(site.db, ASKER)
    before = state(site)
    answer = press(site, "approve", value, headers=[("Origin", "http://evil.example")])
    assert answer.status == 403 and state(site) == before


@pytest.mark.parametrize("host", [None, "localhost:8734", "127.0.0.1", "evil.example"])
def test_rc38c_c26_another_host_gets_403_and_neither_sees_nor_decides(site, host):
    value = add_waiting(site.db, ASKER)
    before = state(site)
    page = get(site, host=host)
    assert page.status == 403 and ASKER not in page.everything
    assert press(site, "approve", value, host=host).status == 403
    assert state(site) == before


@pytest.mark.parametrize("body", [
    "",
    "approve={a}&decline={a}",
    "approve={a}&approve={b}",
    "decline={a}&decline={b}",
    "approve={a}&x=1",
    "Approve={a}",
    "remove={a}",
    "request={a}",
    "approve",
    "{a}",
    "approve={a}&",
])
def test_rc38c_c26_no_field_two_fields_or_another_name_gets_400_and_decides_nothing(site, body):
    add_waiting(site.db, ASKER, 1)
    add_waiting(site.db, LATER, 2)
    recorder = Recorder(site)
    before = state(site)
    answer = post(site.port, "/requests", body.format(a=key(1), b=key(2)), cookie=site.admin)
    assert answer.status == 400, answer.status
    assert state(site) == before
    quiet(site, recorder)


@pytest.mark.parametrize("options", [
    {"content_type": None},
    {"content_type": "text/plain"},
    {"content_type": "multipart/form-data; boundary=x"},
])
def test_rc38c_c26_something_that_is_not_a_form_gets_400(site, options):
    value = add_waiting(site.db, ASKER)
    before = state(site)
    assert press(site, "approve", value, **options).status == 400
    assert state(site) == before


def test_rc38c_c26_a_body_that_is_not_ascii_gets_400(site):
    add_waiting(site.db, ASKER)
    before = state(site)
    assert post(site.port, "/requests", "approve=é".encode("utf-8"), cookie=site.admin).status == 400
    assert state(site) == before


def test_rc38c_c26_a_body_of_more_than_4096_bytes_gets_413(site):
    value = add_waiting(site.db, ASKER)
    before = state(site)
    body = f"approve={value}" + "0" * 4100
    assert post(site.port, "/requests", body, cookie=site.admin).status == 413
    assert state(site) == before


def test_rc38c_c26_half_a_body_decides_nothing(site):
    value = add_waiting(site.db, ASKER)
    before = state(site)
    body = f"approve={value}".encode()
    sock = raw_post(site.port, "/requests", body, length=len(body) + 10)
    try:
        sock.shutdown(socket.SHUT_WR)
        with contextlib.suppress(OSError):
            sock.recv(4096)
    finally:
        sock.close()
    assert state(site) == before


@pytest.mark.parametrize("value", ["", "zz", "0" * 31, "g" * 32, "%27%20OR%201%3D1--", "%25", "0" * 64])
@pytest.mark.parametrize("action", ["approve", "decline"])
def test_rc38c_c26_a_value_that_is_no_reference_decides_nothing(site, action, value):
    add_waiting(site.db, ASKER)
    recorder = Recorder(site)
    before = state(site)
    answer = post(site.port, "/requests", f"{action}={value}", cookie=site.admin)
    assert answer.status in (400, 404), answer.status
    assert state(site) == before
    quiet(site, recorder)


def test_rc38c_c26_the_address_of_a_request_is_not_its_reference(site):
    add_waiting(site.db, ASKER)
    before = state(site)
    assert press(site, "approve", ASKER).status in (400, 404)
    assert state(site) == before


# ---------------------------------------------------------------- criterion 27: approve


def test_rc38c_c27_approve_makes_a_normal_account_from_the_request_and_removes_it(site):
    password_hash = website_accounts.hash_password("the-chosen-made-up-phrase")
    value = add_waiting(site.db, ASKER, 1, asked_at=NOW - 3 * DAY, password_hash=password_hash)
    add_waiting(site.db, LATER, 2)
    others = users(site.db)
    decided(press(site, "approve", value))
    (made,) = accounts_of(site.db, ASKER)
    assert (made["password_hash"], made["is_admin"], made["created_at"]) == (password_hash, 0, stamp(NOW))
    assert isinstance(made["link_key"], bytes) and len(made["link_key"]) == 32
    assert [r["email"] for r in requests_(site.db)] == [LATER]
    assert [u for u in users(site.db) if u["email"] != ASKER] == others


def test_rc38c_c27_every_approved_account_gets_its_own_link_key(site):
    for number, address in enumerate((ASKER, LATER), 1):
        decided(press(site, "approve", add_waiting(site.db, address, number)))
    keys = [u["link_key"] for u in users(site.db)]
    assert len(set(keys)) == len(keys)


def test_rc38c_c27_the_approved_person_logs_in_with_the_chosen_password_and_has_3_clicks(site):
    password = "the-chosen-made-up-phrase"
    value = add_waiting(site.db, ASKER, password_hash=website_accounts.hash_password(password))
    site.server.store(*[row(f"a{n}") for n in range(1, 6)])
    decided(press(site, "approve", value))
    assert login(site.port, ASKER, "another-made-up-phrase").status == 401
    token = logged_in(site.server, None, ASKER, password)
    page = get(site, "/", token)
    assert page.status == 200
    assert "page.auctions.yahoo" not in page.text and "/jp/auction/" not in page.text, "a normal user's page"
    references = [n.attrs["value"] for n in page.document.all("button") if n.attrs.get("name") == "photo"]
    assert len(references) == 5
    got = [post(site.port, "/open", {"photo": r}, cookie=token).status for r in references[:4]]
    assert got == [303, 303, 303, 403]


def test_rc38c_c27_the_admin_stays_logged_in_and_the_page_no_longer_lists_it(site):
    value = add_waiting(site.db, ASKER)
    answer = press(site, "approve", value)
    decided(answer)
    assert not any(name == "set-cookie" for name, _ in answer.pairs)
    assert NOBODY_LINE in words_of(the_page(site))


@pytest.mark.parametrize("action, subject, sentence", [
    ("approve", APPROVED_SUBJECT, APPROVED_WORDS),
    ("decline", DECLINED_SUBJECT, DECLINED_WORDS),
])
def test_rc38c_c27_c28_the_person_alone_gets_the_email_of_the_specs_words(site, action, subject, sentence):
    value = add_waiting(site.db, ASKER)
    decided(press(site, action, value))
    eventually(lambda: emails_to(site.gmail, ASKER), what="the email")
    time.sleep(0.2)
    (message,) = site.gmail.attempts
    assert message.receivers == [ASKER]
    assert message.header("Subject") == subject
    assert message.words == sentence and " ".join(message.html_words.split()) == sentence
    (sender,) = message.parsed["From"].addresses
    assert (sender.display_name, sender.addr_spec) == ("raincheck", SENDER)
    (receiver,) = message.parsed["To"].addresses
    assert receiver.addr_spec == ASKER
    assert message.header("Cc") == "" and message.header("Bcc") == ""
    everything = message.part("plain") + message.part("html")
    for unwanted in ("http", "127.0.0.1", "<a ", "href", value, "scrypt"):
        assert unwanted not in everything, unwanted


@pytest.mark.parametrize("action", ["approve", "decline"])
def test_rc38c_c27_c28_the_email_is_handed_over_only_after_the_decision_is_stored(site, action):
    value = add_waiting(site.db, ASKER)
    recorder = Recorder(site)
    decided(press(site, action, value))
    ((_, address, code),) = recorder.puts
    assert address == ASKER and code is None
    (then,) = recorder.rows_then
    assert [r for r in then if r["password_hash"] is not None] == []


@pytest.mark.parametrize("action", ["approve", "decline"])
def test_rc38c_c27_c28_the_answer_does_not_wait_for_gmail(site, action):
    value = add_waiting(site.db, ASKER)
    site.gmail.hang()
    started = time.monotonic()
    decided(press(site, action, value))
    assert time.monotonic() - started < 3
    assert bool(accounts_of(site.db, ASKER)) == (action == "approve")
    site.gmail.release()


@pytest.mark.parametrize("action", ["approve", "decline"])
@pytest.mark.parametrize("setting", ["RAINCHECK_DRY_RUN", "SENDER_PASSWORD", "SENDER_EMAIL"])
def test_rc38c_c27_c28_deciding_works_without_emails_and_prints_nothing(site, monkeypatch, capfd, action, setting):
    value = add_waiting(site.db, ASKER)
    if setting == "RAINCHECK_DRY_RUN":
        monkeypatch.setenv(setting, "1")
    else:
        monkeypatch.delenv(setting)
    decided(press(site, action, value))
    time.sleep(0.2)
    assert bool(accounts_of(site.db, ASKER)) == (action == "approve")
    assert [r["password_hash"] for r in requests_(site.db)] == ([] if action == "approve" else [None])
    captured = capfd.readouterr()
    assert ASKER not in captured.out + captured.err + "".join(site.logged)
    assert site.gmail.attempts == []


# ---------------------------------------------------------------- criterion 28: decline


def test_rc38c_c28_decline_drops_the_password_hash_and_keeps_the_address(site):
    value = add_waiting(site.db, ASKER, 1, asked_at=NOW - 20 * DAY)
    add_waiting(site.db, LATER, 2)
    accounts = users(site.db)
    later = [r for r in requests_(site.db) if r["email"] == LATER]
    site.clock.now = NOW + DAY
    decided(press(site, "decline", value))
    (kept,) = [r for r in requests_(site.db) if r["email"] == ASKER]
    assert kept["password_hash"] is None and kept["declined_at"] == stamp(NOW + DAY)
    assert [r for r in requests_(site.db) if r["email"] == LATER] == later
    assert users(site.db) == accounts
    assert ASKER not in the_page(site).text


def test_rc38c_c28_a_declined_address_is_kept_30_days_from_the_decline(site):
    value = add_waiting(site.db, ASKER, asked_at=NOW - 29 * DAY)
    decided(press(site, "decline", value))
    CLEANUP(NOW + MONTH - MINUTE)
    assert [r["email"] for r in requests_(site.db)] == [ASKER]
    CLEANUP(NOW + MONTH + MINUTE)
    assert requests_(site.db) == []


def test_rc38c_c28_a_declined_person_cannot_log_in(site):
    password = "the-chosen-made-up-phrase"
    value = add_waiting(site.db, ASKER, password_hash=website_accounts.hash_password(password))
    decided(press(site, "decline", value))
    answer = login(site.port, ASKER, password)
    assert answer.status == 401
    assert without_date(answer) == without_date(login(site.port, "nobody@example.com", password))


def files_of(path):
    return b"".join(p.read_bytes() for p in path.parent.glob(path.name + "*"))


def test_rc38c_c28_the_declined_password_hash_is_gone_from_the_files_bytes(site):
    # many, of different lengths: where SQLite puts a changed row decides whether the old bytes would stay
    secrets_ = {n: f"Declined{n:03d}Digest" + "x" * (n * 7 % 40) for n in range(60)}
    # stored like every write to these tables, with secure_delete: SQLite moves rows while others are added, and
    # without it their old places would keep the bytes before anybody is declined
    for number, secret in secrets_.items():
        with db._account_transaction() as conn:
            conn.execute(
                "INSERT INTO website_requests (request_key, email, password_hash, asked_at) VALUES (?,?,?,?)",
                (key(number), "a" * (number % 23) + f"{number}@example.com", "scrypt$" + secret, stamp(NOW)),
            )
    assert all(secret[:17].encode() in files_of(site.db) for secret in secrets_.values())
    for number in secrets_:
        assert db.decline_website_request(key(number), NOW)
    left = files_of(site.db)
    assert [n for n in secrets_ if f"Declined{n:03d}Digest".encode() in left] == []


@pytest.mark.parametrize("what", ["approve", "decline"])
def test_rc38c_c28_a_decision_does_not_show_in_a_code_that_a_stranger_asked_for(site, what):
    """If the code ended, `wrong code.` would turn into `this code is over`, and tell of the decision."""
    value = add_waiting(site.db, ASKER)
    assert db.add_website_code("a" * 64, "forgot", ASKER, "b" * 64, NOW)
    assert db.try_website_code("a" * 64, "forgot", "c" * 64, NOW) == "wrong"
    decided(press(site, what, value))
    assert db.try_website_code("a" * 64, "forgot", "c" * 64, NOW) == "wrong"


def test_rc38c_c25_the_date_is_this_macs(site):
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("TZ", "America/New_York")
        time.tzset()
        # 02:00 UTC is still the day before in New York
        add_waiting(site.db, ASKER, asked_at=NOW.replace(hour=2))
        try:
            page = website.requests_html(db.get_website_requests(NOW))
        finally:
            patch.undo()
            time.tzset()
    assert f"asked {NOW - DAY:%Y-%m-%d}" in page


def test_rc38c_c25_a_double_click_cannot_reach_the_next_person_and_the_buttons_stand_apart():
    """The list moves up after a press, so the next request's button is where the second click lands."""
    assert ".request button{animation:rest .8s}" in website.STYLE
    assert "@keyframes rest{from,to{pointer-events:none}}" in website.STYLE
    assert ".request button+button{margin-left:64px}" in website.STYLE


# ---------------------------------------------------------------- criterion 29: twice, two admins, gone


@pytest.mark.parametrize("first", ["approve", "decline"])
@pytest.mark.parametrize("then", ["approve", "decline"])
def test_rc38c_c29_a_second_press_from_an_old_tab_gets_404_and_changes_nothing(site, first, then):
    value = add_waiting(site.db, ASKER)
    decided(press(site, first, value))
    eventually(lambda: emails_to(site.gmail, ASKER), what="the email of the first press")
    recorder = Recorder(site)
    before = state(site)
    site.clock.now = NOW + DAY
    site.logged.clear()
    gone(press(site, then, value))
    assert state(site) == before
    assert recorder.puts == [] and len(site.gmail.attempts) == 1
    assert "account approved" not in site.logged and "account declined" not in site.logged


@pytest.mark.parametrize("action", ["approve", "decline"])
def test_rc38c_c29_a_reference_that_never_existed_gets_404_and_its_line(site, action):
    add_waiting(site.db, ASKER)
    recorder = Recorder(site)
    before = state(site)
    answer = press(site, action, secrets.token_hex(16))
    gone(answer)
    assert ASKER not in answer.text
    assert state(site) == before
    quiet(site, recorder)


@pytest.mark.parametrize("action", ["approve", "decline"])
def test_rc38c_c29_the_old_reference_does_not_decide_a_new_request_of_the_same_address(site, action):
    old = add_waiting(site.db, ASKER, 1)
    execute(site.db, "DELETE FROM website_requests WHERE request_key = ?", (old,))
    add_waiting(site.db, ASKER, 2)
    before = state(site)
    gone(press(site, action, old))
    assert state(site) == before


@pytest.mark.parametrize("action", ["approve", "decline"])
def test_rc38c_c29_an_address_that_got_an_account_meanwhile_is_left_as_it_is(site, monkeypatch, action):
    value = add_waiting(site.db, ASKER)
    assert the_page(site)
    assert command(monkeypatch, ["add", ASKER], [PASSWORD, PASSWORD]).code == 0
    recorder = Recorder(site)
    before = state(site)
    gone(press(site, action, value))
    assert state(site) == before
    quiet(site, recorder)


def test_rc38c_c29_approve_never_overwrites_an_account_that_is_there(site):
    """Not reachable by the spec's rules, but a mistake here would hand an account to another password."""
    value = add_waiting(site.db, ADMIN, password_hash="scrypt$the-strangers")
    before = users(site.db)
    press(site, "approve", value)
    assert users(site.db) == before


def together(*calls):
    barrier, answers = threading.Barrier(len(calls)), [None] * len(calls)

    def run(number, call):
        barrier.wait(10)
        answers[number] = call()

    threads = [threading.Thread(target=run, args=pair) for pair in enumerate(calls)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(20)
    return answers


@pytest.mark.parametrize("actions", [("approve", "approve"), ("decline", "decline"), ("approve", "decline")])
def test_rc38c_c29_two_admins_pressing_at_once_decide_each_request_once(site, monkeypatch, actions):
    add_admin(monkeypatch, SECOND_ADMIN)
    second = logged_in(site.server, None, SECOND_ADMIN)
    recorder = Recorder(site)
    for number in range(12):
        address = f"asker{number}@example.com"
        value = add_waiting(site.db, address, number)
        puts = len(recorder.puts)
        answers = together(
            lambda: press(site, actions[0], value, site.admin), lambda: press(site, actions[1], value, second),
        )
        assert sorted(a.status for a in answers) == [303, 404], [a.status for a in answers]
        (won,) = [action for action, answer in zip(actions, answers) if answer.status == 303]
        assert len(accounts_of(site.db, address)) == (won == "approve")
        left = [r for r in requests_(site.db) if r["email"] == address]
        assert [r["password_hash"] for r in left] == ([] if won == "approve" else [None])
        assert [put[1] for put in recorder.puts[puts:]] == [address]


def test_rc38c_c29_the_database_functions_give_the_address_once_however_many_ask(site):
    for number in range(25):
        address = f"asker{number}@example.com"
        value = add_waiting(site.db, address, number)
        got = together(
            lambda: db.approve_website_request(value, bytes(32), NOW),
            lambda: db.approve_website_request(value, bytes(32), NOW),
            lambda: db.decline_website_request(value, NOW),
            lambda: db.decline_website_request(value, NOW),
        )
        assert sorted(got, key=str) == sorted([address, None, None, None], key=str), got
        approved = address in got[:2]
        assert len(accounts_of(site.db, address)) == approved
        assert len([r for r in requests_(site.db) if r["email"] == address]) == (not approved)


def test_rc38c_c29_the_database_functions_give_none_for_what_is_not_there(site):
    add_declined(site.db, ASKER, 1)
    before = state(site)
    for value in (key(1), key(2), "", "x"):
        assert db.approve_website_request(value, bytes(32), NOW) is None
        assert db.decline_website_request(value, NOW) is None
    assert state(site) == before


def test_rc38c_c27_the_database_function_uses_the_given_key_and_time(site):
    value = add_waiting(site.db, ASKER)
    assert db.approve_website_request(value, b"k" * 32, NOW + DAY) == ASKER
    (made,) = accounts_of(site.db, ASKER)
    assert (made["link_key"], made["created_at"], made["is_admin"]) == (b"k" * 32, stamp(NOW + DAY), 0)
    assert requests_(site.db) == []


def test_rc38c_c25_the_database_function_counts_only_who_waits_now(site):
    assert len(db.get_website_requests(NOW)) == 0
    add_waiting(site.db, ASKER, 1)
    add_waiting(site.db, LATER, 2, asked_at=NOW - MONTH)
    add_declined(site.db, "no@example.com", 3)
    assert len(db.get_website_requests(NOW)) == 1


# ---------------------------------------------------------------- criterion 32: older than 30 days


def test_rc38c_c32_a_request_is_listed_until_30_days_and_not_after(site):
    add_waiting(site.db, ASKER, asked_at=NOW - MONTH + SECOND)
    assert ASKER in the_page(site).text
    site.clock.now = NOW + SECOND
    answer = the_page(site)
    assert ASKER not in answer.text and NOBODY_LINE in words_of(answer)
    assert [r["email"] for r in requests_(site.db)] == [ASKER], "nothing was cleaned up, the page only reads"


@pytest.mark.parametrize("age", [MONTH, MONTH + DAY, 400 * DAY])
@pytest.mark.parametrize("action", ["approve", "decline"])
def test_rc38c_c32_an_old_request_cannot_be_decided_also_before_the_cleanup(site, action, age):
    value = add_waiting(site.db, ASKER, asked_at=NOW - age)
    recorder = Recorder(site)
    before = state(site)
    gone(press(site, action, value))
    assert state(site) == before
    quiet(site, recorder)


@pytest.mark.parametrize("action", ["approve", "decline"])
def test_rc38c_c32_a_request_can_be_decided_one_second_before_30_days(site, action):
    value = add_waiting(site.db, ASKER, asked_at=NOW - MONTH + SECOND)
    decided(press(site, action, value))


# ---------------------------------------------------------------- criterion 34: a stranger's text


@pytest.mark.parametrize("address", [
    "a&b'c@example.com",
    "a&amp;b@example.com",
    "&lt;i&gt;@example.com",
    '"><img/src=x/onerror=alert(1)>@example.com',
    "</form><button>x</button>@example.com",
    "<script>alert(1)</script>@example.com",
])
def test_rc38c_c34_an_address_is_shown_as_text(site, address):
    address = address.lower()
    add_waiting(site.db, address)
    answer = the_page(site)
    assert address in [item for item in in_order(answer.document.one("body")) if isinstance(item, str)]
    for tag in ("img", "script", "i"):
        assert answer.document.all(tag) == [], tag
    assert [label for label, _ in buttons(answer.document)] == ["approve", "decline"]


def test_rc38c_c34_an_apostrophe_and_an_ampersand_are_escaped_in_the_source(site):
    add_waiting(site.db, "a&b'c@example.com")
    text = the_page(site).text
    assert "a&amp;b" in text and "a&b'c" not in text


def longest_address():
    address = "a" * 64 + "@" + "b" * 63 + "." + "c" * 63 + "." + "d" * 57 + ".com"
    assert len(address) == 254
    return address


def test_rc38c_c34_an_address_of_254_characters_is_shown_whole_and_may_break(site):
    add_waiting(site.db, longest_address())
    document = the_page(site).document
    (node,) = [n for n in document.all() if any(isinstance(c, str) and longest_address() in c for c in n.children)]
    rules = css_rules(style_of(document))
    found = set().union(*(declarations_for(rules, n) for n in ancestors(node) if n.tag != "#root"))
    assert found & {"overflow-wrap:anywhere", "word-break:break-all", "word-wrap:anywhere"}, found


# ---------------------------------------------------------------- a database that cannot be used


@pytest.mark.parametrize("fault", [missing_database, locked_database, broken_file, older_version])
def test_rc38c_c45_an_unreadable_database_gives_503_and_names_nobody(site, monkeypatch, capfd, fault):
    value = add_waiting(site.db, ASKER)
    recorder = Recorder(site)
    before = state(site)
    with fault(site.db, monkeypatch):
        page, answer = get(site), press(site, "approve", value)
    assert (page.status, answer.status) == (503, 503)
    assert ASKER not in page.everything + answer.everything
    assert state(site) == before
    quiet(site, recorder)
    captured = capfd.readouterr()
    for private in (ASKER, value, site.admin):
        assert private not in captured.out + captured.err + "\n".join(site.logged)


def failing(*args, **kwargs):
    raise sqlite3.OperationalError(f"made-up trouble with {ASKER} and {key(1)}")


@pytest.mark.parametrize("function, request_of", [
    ("get_website_requests", lambda site: get(site)),
    ("approve_website_request", lambda site: press(site, "approve", key(1))),
    ("decline_website_request", lambda site: press(site, "decline", key(1))),
])
def test_rc38c_c43_a_failed_read_or_write_gives_503_and_logs_no_address(site, monkeypatch, capfd, function, request_of):
    add_waiting(site.db, ASKER)
    recorder = Recorder(site)
    monkeypatch.setattr(db, function, failing)
    answer = request_of(site)
    assert answer.status == 503, answer.status
    assert ASKER not in answer.everything
    captured = capfd.readouterr()
    everything = captured.out + captured.err + "\n".join(site.logged)
    assert ASKER not in everything and key(1) not in everything
    quiet(site, recorder)


@pytest.mark.parametrize("action", ["approve", "decline"])
def test_rc38c_c43_while_another_program_writes_a_press_gets_503_and_no_email(site, monkeypatch, action):
    value = add_waiting(site.db, ASKER)
    recorder = Recorder(site)
    before = state(site)
    real = sqlite3.connect
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: real(*a, **{**k, "timeout": 0.2}))
    holder = real(site.db, isolation_level=None)
    holder.execute("BEGIN IMMEDIATE")
    try:
        answer = press(site, action, value)
    finally:
        holder.execute("ROLLBACK")
        holder.close()
    assert answer.status == 503, answer.status
    assert state(site) == before
    quiet(site, recorder)


@pytest.mark.parametrize("action, when, table", [
    ("approve", "DELETE", "website_requests"),
    ("approve", "INSERT", "website_users"),
    ("decline", "UPDATE", "website_requests"),
])
def test_rc38c_c27_c28_a_decision_that_fails_half_way_changes_nothing(site, capfd, action, when, table):
    value = add_waiting(site.db, ASKER)
    execute(
        site.db,
        f"CREATE TRIGGER made_up BEFORE {when} ON {table} BEGIN SELECT RAISE(ABORT, 'trouble with {ASKER}'); END",
    )
    recorder = Recorder(site)
    before = state(site)
    answer = press(site, action, value)
    assert answer.status == 503, answer.status
    assert state(site) == before
    quiet(site, recorder)
    captured = capfd.readouterr()
    assert ASKER not in captured.out + captured.err + "\n".join(site.logged) + answer.everything


# ---------------------------------------------------------------- the log, criterion 43


@pytest.mark.parametrize("action, line", [("approve", "account approved"), ("decline", "account declined")])
def test_rc38c_c43_a_decision_logs_its_line_and_the_email_and_nothing_else(site, action, line):
    decided(press(site, action, add_waiting(site.db, ASKER)))
    eventually(lambda: "email sent" in site.logged, what="the line of the email")
    assert sorted(site.logged) == sorted([line, "email sent"])


@pytest.mark.parametrize("action, line", [("approve", "account approved"), ("decline", "account declined")])
def test_rc38c_c43_when_gmail_fails_the_decision_stands_and_no_address_is_logged(
    monkeypatch, capfd, caplog, action, line,
):
    caplog.set_level("DEBUG")
    allow_email(monkeypatch)
    gmail = FakeGmail(monkeypatch)
    clock = FakeTime().install(monkeypatch)
    database = make_db()
    with serving(monkeypatch, database, Clock(NOW)) as server:
        value = add_waiting(database, ASKER)
        gmail.failures = 2
        decided(decide(server.port, action, value, cookie=TOKEN))
        clock.until_second_try_is_awaited()
        clock.forward(seconds=31)
        eventually(lambda: "email not sent" in server.logged, what="the line of the failed email")
        assert bool(accounts_of(database, ASKER)) == (action == "approve")
        assert sorted(server.logged) == sorted([line, "email not sent"])
    captured = capfd.readouterr()
    everything = captured.out + captured.err + caplog.text + "\n".join(server.logged)
    for private in (ASKER, value, TOKEN, "scrypt$made-up"):
        assert private not in everything


def test_rc38c_c43_after_refused_presses_nothing_private_is_in_a_log_or_the_output(site, capfd, caplog):
    caplog.set_level("DEBUG")
    value = add_waiting(site.db, ASKER)
    press(site, "approve", value, origin="http://evil.example")
    press(site, "approve", value, "normal")
    press(site, "approve", value, None)
    post(site.port, "/requests", f"approve={value}&decline={value}", cookie=site.admin)
    post(site.port, "/requests", f"approve={value}" + "0" * 5000, cookie=site.admin)
    press(site, "approve", ASKER)
    get(site, f"/requests?approve={value}&email={ASKER}")
    decided(press(site, "approve", value))
    gone(press(site, "decline", value))
    eventually(lambda: "email sent" in site.logged, what="the line of the email")
    captured = capfd.readouterr()
    everything = captured.out + captured.err + caplog.text + "\n".join(site.logged)
    for private in (ASKER, value, site.admin, site.normal, "scrypt$made-up", ADMIN, NORMAL):
        assert private not in everything, private
    assert site.logged.count("account approved") == 1
    assert set(site.logged) <= {"account approved", "email sent"}
