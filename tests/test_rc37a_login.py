"""RC-37a criteria 9 to 23, 55, and 56: sessions, the login page, and `log out`
(docs/specs/RC-37-login-and-clicks.md).

The server is real and listens on a free port, never 8734; the database is temporary and every address, password,
token, and auction is made up. The server's clock is a fake one. Scripts run in Node (tests/rc34b_dom.js).
Criterion 18 needs a real browser, so only what the HTML and the CSS show is checked here.

`POST /open` is RC-37c's and is not tested here.
"""
import base64
import hashlib
import logging
import re
import secrets
import select
import socket
import sqlite3
import threading
import time
from datetime import timedelta

import pytest

from rc34_helpers import DAY1, RICK, item, page_of
from rc34c_helpers import *  # noqa: F401,F403
# after the star import, which brings the daily job's own SELLER_ID; `row` stores the page tests' one
from rc34b_helpers import (
    ADMIN_EMAIL, AUCTION, NOW, PHOTO, SELLER_ID, TOKEN, auction_ids, css_rules, dump, listings, logout_forms, row,
    served, style_of,  # noqa: F401
)
from rc34d_helpers import CHOICES, choose, moments
from rc37a_helpers import (
    EMAIL, FORM, OTHER_EMAIL, OTHER_PASSWORD, PASSWORD, THIRTY_DAYS, TOO_MANY_LINE, WRONG, WRONG_LINE,
    FakeScrypt, account_tables, add_admin, add_session, command, cookies_set, everything_stored, execute,
    is_login_page, logged_in, login, post, query, raw_post, read_to_end, redirects_home, sessions_of, stamp, token_hash, token_of, user,
    works,
)

ROOT_URL = "http://127.0.0.1:8734/"
AUCTION_ID = "madeUpSecretAuction1"
TITLE = "made-up secret jacket title"
SOLD_TITLE = "made-up sold coat title"
BRAND = "MadeUpBrand37"


@pytest.fixture
def scrypt(monkeypatch):
    return FakeScrypt(monkeypatch)


@pytest.fixture
def site_with_account(served, scrypt, monkeypatch):
    """The server, one made-up admin who can log in, one open listing, and one sold one."""
    add_admin(monkeypatch)
    fill(served)
    scrypt.calls.clear()
    return served


def fill(server):
    server.store(row(AUCTION_ID, price=4321, title=TITLE))
    execute(
        server.db,
        "INSERT INTO website_sold VALUES ('madeUpSoldSecret2','1',?,?,?,7654,3,'2026-11-27T10:00:00+00:00',NULL,NULL,'r')",
        (BRAND, SOLD_TITLE, PHOTO),
    )
    execute(server.db, "UPDATE website_state SET problem = 'some'")


# no title, price, photo address, brand, count, or update line
PRIVATE = (
    TITLE, "4,321", "4321", PHOTO, "i-img800x600", AUCTION_ID, SELLER_ID, SOLD_TITLE, BRAND, "7,654",
    "madeUpSoldSecret2", "of 1", "not updated", "updating", "data-price", "open listings", "sold listings",
)


def assert_nothing_private(answer):
    for value in PRIVATE:
        assert value not in answer.everything, value


# ---------------------------------------------------------------- criterion 9

SOLD_PATHS = (
    "/sold", "/sold?brand=1", "/sold?order=highest", "/sold?page=2", "/sold?brand=999999", "/sold?page=x",
    "/sold?nonsense", f"/sold?brand={AUCTION_ID[:4]}",
)
DATA_PATHS = ("/listings", "/listings?x=1", "/status", "/status?start=1")
OTHER_PATHS = (
    "/nothing-here", "/.env", "/../.env", "/src/db.py", "/raincheck.db", "/favicon.ico", f"/seller/{SELLER_ID}",
    "/logout", "/update",
)


def check_every_request_without_a_session(server, **who):
    for path in ("/", "/?update=1", f"/?seller={SELLER_ID}"):
        answer = server.get(path, **who)
        assert answer.status == 200 and is_login_page(answer), path
        assert_nothing_private(answer)
    for path in SOLD_PATHS + ("/login",):
        answer = server.get(path, **who)
        redirects_home(answer)
        assert_nothing_private(answer)
    for path in DATA_PATHS:
        answer = server.get(path, **who)
        assert answer.status == 401, path
        assert_nothing_private(answer)
    answer = post(server.port, "/update", cookie=who["cookie"])
    assert answer.status == 401
    assert_nothing_private(answer)
    answer = post(server.port, "/logout", cookie=who["cookie"])
    redirects_home(answer)
    assert_nothing_private(answer)
    for path in OTHER_PATHS:
        answer = server.get(path, **who)
        assert answer.status == 404, path
        assert_nothing_private(answer)
    answer = post(server.port, "/nothing-here", cookie=who["cookie"])
    assert answer.status == 404
    assert_nothing_private(answer)


BAD_TOKENS = {
    "none": None,
    "empty": "",
    "unknown": "madeUpUnknownToken-0123456789_abcdefghijklm",
    "short": "x",
    "with-spaces": "made up token",
    "very-long": "a" * 3000,
    "quotes": '"\' OR 1=1 --',
    "the-stored-hash": token_hash(TOKEN),
    "almost": TOKEN[:-1],
    "longer": TOKEN + "a",
}


@pytest.mark.parametrize("cookie", BAD_TOKENS.values(), ids=BAD_TOKENS.keys())
def test_rc37a_c09_without_a_session_every_request_gets_its_answer_and_nothing_private(site_with_account, cookie):
    before = account_tables(site_with_account.db)
    check_every_request_without_a_session(site_with_account, cookie=cookie)
    assert account_tables(site_with_account.db) == before


def test_rc37a_c09_an_expired_token_is_no_session(site_with_account):
    token = "madeUpExpiredToken-0123456789_abcdefghijklm"
    add_session(site_with_account.db, EMAIL, token, NOW - timedelta(seconds=1))
    check_every_request_without_a_session(site_with_account, cookie=token)


def test_rc37a_c09_a_token_under_another_cookie_name_is_no_session(site_with_account):
    for name in ("session", "other_raincheck_session", "RainCheck_Session"):
        answer = site_with_account.get("/listings", cookie=None, headers=[("Cookie", f"{name}={TOKEN}")])
        assert answer.status == 401, name


@pytest.mark.parametrize(
    "cookies",
    ["a=1; raincheck_session={}; b=2", 'prefs={{"a": 1, "b": "x y"}}; raincheck_session={}', "x y=1; raincheck_session={}"],
    ids=["ordinary", "json-of-another-program", "odd-name"],
)
def test_rc37a_c09_the_session_is_found_among_other_programs_cookies(site_with_account, cookies):
    """A cookie does not belong to one port, so this server is also sent the cookies of others on 127.0.0.1."""
    token = logged_in(site_with_account, None)
    answer = site_with_account.get("/listings", cookie=None, headers=[("Cookie", cookies.format(token))])
    assert answer.status == 200 and TITLE in answer.text


def test_rc37a_c09_the_session_is_checked_before_anything_else_is_read(site_with_account, monkeypatch):
    import db
    from watch import config as watch_config

    read = []

    def recorder(name):
        def called(*args, **kwargs):
            read.append(name)
            raise AssertionError(f"{name} was read without a session")

        return called

    for name in ("get_website_rows", "get_sold_page", "get_website_state", "get_website_seller_rows"):
        monkeypatch.setattr(db, name, recorder(name))
    monkeypatch.setattr(watch_config, "load_watch_config", recorder("load_watch_config"))
    monkeypatch.setattr(site_with_account.server.updater, "start", recorder("start"))
    monkeypatch.setattr(site_with_account.server.updater, "status", recorder("status"))

    check_every_request_without_a_session(site_with_account, cookie=None)
    assert read == []


def test_rc37a_c09_with_a_session_the_login_address_leads_home(site_with_account):
    redirects_home(site_with_account.get("/login"))


def test_rc37a_c09_with_no_account_yet_the_login_page_shows_and_every_login_is_wrong(served, scrypt):
    execute(served.db, "DELETE FROM website_users")
    assert is_login_page(served.get("/", cookie=None))
    answer = login(served.port)
    assert answer.status == 401 and WRONG_LINE in answer.text


# ---------------------------------------------------------------- criterion 10

COOKIE = re.compile(r"raincheck_session=([A-Za-z0-9_-]{43}); Path=/; Max-Age=2592000; HttpOnly; SameSite=Lax")


def test_rc37a_c10_a_correct_login_redirects_with_the_cookies_exact_attributes(site_with_account):
    answer = login(site_with_account.port)
    redirects_home(answer)
    (cookie,) = cookies_set(answer)
    assert COOKIE.fullmatch(cookie), cookie
    assert_nothing_private(answer)
    page = site_with_account.get("/", cookie=COOKIE.fullmatch(cookie)[1])
    assert page.status == 200 and TITLE in page.text and AUCTION + AUCTION_ID in page.text


def test_rc37a_c10_the_token_is_nowhere_in_the_database_only_its_hash(site_with_account):
    db_file = site_with_account.db
    token = logged_in(site_with_account, None)
    (session,) = sessions_of(db_file)
    assert session == {
        "token_hash": token_hash(token), "user_id": user(db_file)["id"], "expires_at": stamp(NOW + THIRTY_DAYS),
    }
    assert token not in everything_stored(db_file)
    assert token.encode() not in db_file.read_bytes()


def test_rc37a_c10_every_login_makes_another_random_token(site_with_account, monkeypatch):
    made = []
    real = secrets.token_urlsafe
    monkeypatch.setattr(secrets, "token_urlsafe", lambda *args: made.append(args) or real(*args))
    first, second = logged_in(site_with_account, None), logged_in(site_with_account, None)
    assert first != second
    assert all(args in ((), (32,)) for args in made)
    assert works(site_with_account, first) and works(site_with_account, second), "two browsers"


def test_rc37a_c10_a_login_takes_the_email_in_any_case_and_the_password_as_typed(served, scrypt, monkeypatch):
    password = " パスワード made+up&=%20 ;pass "
    add_admin(monkeypatch, EMAIL, password)
    assert login(served.port, "  User@Example.COM ", password).status == 303
    assert login(served.port, EMAIL, password.strip()).status == 401


def test_rc37a_c10_a_login_replaces_the_browsers_session_and_deletes_the_ones_that_are_over(site_with_account):
    db_file = site_with_account.db
    over, open_elsewhere = "madeUpOverToken-0123456789_abcdefghijklmnop", "madeUpOtherBrowser-0123456789_abcdefghijklm"
    add_session(db_file, EMAIL, over, NOW - timedelta(days=1))
    add_session(db_file, EMAIL, open_elsewhere, NOW + timedelta(days=3))
    earlier = logged_in(site_with_account, None)

    later = token_of(login(site_with_account.port, cookie=earlier))

    assert {session["token_hash"] for session in sessions_of(db_file)} == {token_hash(later), token_hash(open_elsewhere)}
    assert not works(site_with_account, earlier)
    assert works(site_with_account, later) and works(site_with_account, open_elsewhere)


def test_rc37a_c10_the_last_login_in_a_browser_counts_also_for_another_account(site_with_account, monkeypatch):
    add_admin(monkeypatch, OTHER_EMAIL, OTHER_PASSWORD)
    first = logged_in(site_with_account, None)
    second = token_of(login(site_with_account.port, OTHER_EMAIL, OTHER_PASSWORD, cookie=first))
    assert sessions_of(site_with_account.db) == []
    assert not works(site_with_account, first) and works(site_with_account, second)


def test_rc37a_c10_a_wrong_login_sets_no_cookie_and_stores_no_session(site_with_account):
    before = account_tables(site_with_account.db)
    answer = login(site_with_account.port, password=WRONG)
    assert answer.status == 401 and cookies_set(answer) == []
    assert account_tables(site_with_account.db) == before


def test_rc37a_c10_the_session_functions_of_the_database(site_with_account, monkeypatch):
    import db

    database = site_with_account.db
    user_row = user(database)
    add_session(database, EMAIL, "madeUpOver-0123456789_abcdefghijklmnopqrstu", NOW - timedelta(seconds=1))
    hashed = token_hash("madeUpDirectToken")

    stored = db.add_website_session(
        hashed, user_row["id"], NOW, NOW + THIRTY_DAYS, password_hash=user_row["password_hash"]
    )
    assert stored is True
    assert [s["token_hash"] for s in sessions_of(database)] == [hashed], "sessions that are over are deleted"

    opened = []
    real_connect = sqlite3.connect

    class Tracked(sqlite3.Connection):
        closed = False

        def close(self):
            self.closed = True
            super().close()

    def connect(*args, **kwargs):
        opened.append(real_connect(*args, **{**kwargs, "factory": Tracked}))
        return opened[-1]

    def refuse():
        raise AssertionError("reading a session opened a writable connection")

    with monkeypatch.context() as patch:
        patch.setattr(sqlite3, "connect", connect)
        patch.setattr(db, "get_connection", refuse)
        found = db.get_session_user(hashed, NOW)
        assert found["id"] == user_row["id"] and found["is_admin"] and found["link_key"] == user_row["link_key"]
        assert db.get_session_user(token_hash("nobody"), NOW) is None
        assert db.get_session_user(hashed, NOW + THIRTY_DAYS - timedelta(seconds=1)) is not None
        assert db.get_session_user(hashed, NOW + THIRTY_DAYS) is None
    assert opened and all(conn.closed for conn in opened)

    db.delete_website_session(hashed)
    assert sessions_of(database) == [] and db.get_session_user(hashed, NOW) is None


# ---------------------------------------------------------------- criterion 11


@pytest.mark.parametrize("path", ["/listings", "/status", "/sold"])
def test_rc37a_c11_a_session_works_until_the_last_second_and_not_at_30_days(site_with_account, path):
    token = logged_in(site_with_account, None)
    for still in (timedelta(days=29, hours=23), THIRTY_DAYS - timedelta(seconds=1)):
        site_with_account.clock.now = NOW + still
        assert site_with_account.get(path, cookie=token).status == 200, still
    site_with_account.clock.now = NOW + THIRTY_DAYS
    answer = site_with_account.get(path, cookie=token)
    assert answer.status == (303 if path == "/sold" else 401)


def test_rc37a_c11_using_a_session_every_day_does_not_make_it_last_longer(site_with_account):
    token = logged_in(site_with_account, None)
    stored = sessions_of(site_with_account.db)
    for day in range(1, 30):
        site_with_account.clock.now = NOW + timedelta(days=day)
        answer = site_with_account.get("/", cookie=token)
        assert answer.status == 200 and not is_login_page(answer), day
        assert cookies_set(answer) == [], "a visit does not renew the cookie"
    assert sessions_of(site_with_account.db) == stored
    site_with_account.clock.now = NOW + THIRTY_DAYS
    assert is_login_page(site_with_account.get("/", cookie=token))


# ---------------------------------------------------------------- criterion 12


def test_rc37a_c12_after_log_out_the_token_is_dead_and_another_browser_stays_logged_in(site_with_account):
    here, there = logged_in(site_with_account, None), logged_in(site_with_account, None)
    answer = post(site_with_account.port, "/logout", cookie=here)
    redirects_home(answer)
    assert_nothing_private(answer)
    assert not works(site_with_account, here)
    assert is_login_page(site_with_account.get("/", cookie=here))
    assert works(site_with_account, there)
    assert [s["token_hash"] for s in sessions_of(site_with_account.db)] == [token_hash(there)]


@pytest.mark.parametrize("path", ["/", "/sold"])
def test_rc37a_c12_the_pages_own_log_out_form_logs_out(site_with_account, path):
    token = logged_in(site_with_account, None)
    (form,) = logout_forms(site_with_account.get(path, cookie=token).document)
    fields = {
        node.attrs["name"]: node.attrs.get("value", "")
        for node in form.all("input") + form.all("button") if node.attrs.get("name")
    }
    redirects_home(post(site_with_account.port, form.attrs["action"], fields, cookie=token))
    assert not works(site_with_account, token)


# ---------------------------------------------------------------- criterion 13


def test_rc37a_c13_after_a_password_change_every_session_of_that_account_is_over(site_with_account, monkeypatch):
    add_admin(monkeypatch, OTHER_EMAIL, OTHER_PASSWORD)
    mine = [logged_in(site_with_account, None), logged_in(site_with_account, None)]
    other = logged_in(site_with_account, None, OTHER_EMAIL, OTHER_PASSWORD)

    changed = "a-changed-made-up-password"
    assert command(monkeypatch, ["password", EMAIL], [changed, changed]).code == 0

    assert sessions_of(site_with_account.db) == []
    assert not any(works(site_with_account, token) for token in mine)
    assert works(site_with_account, other)
    assert login(site_with_account.port).status == 401
    assert login(site_with_account.port, password=changed).status == 303


def test_rc37a_c13_after_remove_its_sessions_and_clicks_are_gone(site_with_account, monkeypatch):
    add_admin(monkeypatch, OTHER_EMAIL, OTHER_PASSWORD)
    mine = logged_in(site_with_account, None)
    other = logged_in(site_with_account, None, OTHER_EMAIL, OTHER_PASSWORD)
    database = site_with_account.db
    ids = user(database)["id"], user(database, OTHER_EMAIL)["id"]
    for user_id in ids:
        execute(database, "INSERT INTO website_clicks VALUES (?,'madeUpClicked','o','r')", (user_id,))

    assert command(monkeypatch, ["remove", EMAIL]).code == 0

    assert not query(database, "SELECT * FROM website_users WHERE email = ?", (EMAIL,))
    assert not query(database, "SELECT * FROM website_sessions WHERE user_id = ?", (ids[0],))
    assert [row_["user_id"] for row_ in query(database, "SELECT user_id FROM website_clicks")] == [ids[1]]
    assert not works(site_with_account, mine) and works(site_with_account, other)
    assert login(site_with_account.port).status == 401


@pytest.mark.parametrize("meanwhile", ["password", "remove"])
def test_rc37a_c13_a_login_whose_account_changes_during_the_check_stores_no_session(
    site_with_account, scrypt, monkeypatch, meanwhile
):
    import db

    add_admin(monkeypatch, OTHER_EMAIL, OTHER_PASSWORD)
    earlier = logged_in(site_with_account, None, OTHER_EMAIL, OTHER_PASSWORD)  # the browser's session before
    usual = login(site_with_account.port, password=WRONG)
    fail(site_with_account, 8)
    site_with_account.logged.clear()
    before = query(site_with_account.db, "SELECT * FROM website_sessions")

    # the command cannot run here, because it needs scrypt too, and the checks run one at a time
    scrypt.during = {
        "password": lambda: db.set_website_password(EMAIL, "scrypt$made-up-new-hash"),
        "remove": lambda: db.remove_website_user(EMAIL),
    }[meanwhile]
    answer = login(site_with_account.port, cookie=earlier)

    assert scrypt.during is None, "nothing happened during the check"
    assert answer.status == 401 and cookies_set(answer) == []
    assert without_date(answer) == without_date(usual)
    assert site_with_account.logged == ["login wrong"]
    assert query(site_with_account.db, "SELECT * FROM website_sessions") == before
    assert works(site_with_account, earlier)
    # it was the tenth wrong login
    assert login(site_with_account.port, OTHER_EMAIL, OTHER_PASSWORD).status == 429


@pytest.mark.parametrize("meanwhile", ["password", "remove", "another-hash"])
def test_rc37a_c13_add_website_session_stores_nothing_for_a_hash_that_is_no_longer_the_accounts(
    site_with_account, meanwhile
):
    import db

    database = site_with_account.db
    account = user(database)
    earlier = token_hash("madeUpEarlierToken")
    add_session(database, ADMIN_EMAIL, "madeUpEarlierToken", NOW + timedelta(days=1))
    old_hash = account["password_hash"]
    if meanwhile == "password":
        db.set_website_password(EMAIL, "scrypt$made-up-new-hash")
    elif meanwhile == "remove":
        db.remove_website_user(EMAIL)
    else:
        old_hash = "scrypt$made-up-other-hash"
    before = account_tables(database)

    stored = db.add_website_session(
        token_hash("madeUpNewToken"), account["id"], NOW, NOW + THIRTY_DAYS, password_hash=old_hash, replaces=earlier
    )

    assert stored is False
    assert account_tables(database) == before
    assert db.get_session_user(earlier, NOW) is not None


def test_rc37a_c13_add_website_session_needs_the_password_hash(site_with_account):
    import db

    with pytest.raises(TypeError):
        db.add_website_session(token_hash("made-up"), user(site_with_account.db)["id"], NOW, NOW + THIRTY_DAYS)
    assert sessions_of(site_with_account.db) == []


@pytest.mark.parametrize("action", ["login", "password"])
def test_rc37a_c13_a_failed_statement_leaves_nothing_of_its_transaction(site_with_account, action):
    """The statement that fails comes after another one of the same transaction has changed something."""
    import db

    database = site_with_account.db
    account = user(database)
    add_session(database, EMAIL, "madeUpEarlierToken", NOW + timedelta(days=1))
    add_session(database, EMAIL, "madeUpOverToken", NOW - timedelta(days=1))
    execute(
        database,
        "CREATE TRIGGER made_up_failure BEFORE DELETE ON website_sessions "
        "BEGIN SELECT RAISE(ABORT, 'made-up failure'); END",
    )
    before = account_tables(database)

    with pytest.raises(sqlite3.DatabaseError):
        if action == "login":  # the new session is stored before the old ones are deleted
            db.add_website_session(
                token_hash("madeUpNewToken"), account["id"], NOW, NOW + THIRTY_DAYS,
                password_hash=account["password_hash"], replaces=token_hash("madeUpEarlierToken"),
            )
        else:  # the new hash is written before the sessions are ended
            db.set_website_password(EMAIL, "scrypt$made-up-new-hash")

    assert account_tables(database) == before


# ---------------------------------------------------------------- criterion 14


def test_rc37a_c14_get_logout_changes_nothing(site_with_account):
    token = logged_in(site_with_account, None)
    before = dump(site_with_account.db)
    assert site_with_account.get("/logout", cookie=token).status == 404
    assert dump(site_with_account.db) == before
    assert works(site_with_account, token)


@pytest.mark.parametrize(
    "origin",
    [None, "", "null", "http://localhost:8734", "http://127.0.0.1:8735", "https://127.0.0.1:8734",
     "http://evil.example", "http://127.0.0.1:8734.evil.example"],
    ids=str,
)
def test_rc37a_c14_a_post_with_a_missing_or_foreign_origin_gets_403(site_with_account, scrypt, origin):
    token = logged_in(site_with_account, None)
    scrypt.calls.clear()
    before = dump(site_with_account.db)
    for answer in (
        login(site_with_account.port, origin=origin),
        login(site_with_account.port, origin=origin, cookie=token),
        post(site_with_account.port, "/logout", cookie=token, origin=origin),
    ):
        assert answer.status == 403 and cookies_set(answer) == []
    assert scrypt.calls == []
    assert dump(site_with_account.db) == before
    assert works(site_with_account, token)


def test_rc37a_c14_two_origins_or_another_host_get_403(site_with_account, scrypt):
    token = logged_in(site_with_account, None)
    before = dump(site_with_account.db)
    for path in ("/login", "/logout"):
        twice = post(site_with_account.port, path, cookie=token, headers=[("Origin", "http://evil.example")])
        assert twice.status == 403, path
        assert post(site_with_account.port, path, cookie=token, host="evil.example").status == 403, path
    assert dump(site_with_account.db) == before


# ---------------------------------------------------------------- criterion 15


@pytest.mark.parametrize("session", ["with", "without", "expired"])
def test_rc37a_c15_a_get_writes_nothing_to_the_database(site_with_account, monkeypatch, session):
    import db

    database = site_with_account.db
    expired = "madeUpExpiredToken-0123456789_abcdefghijklm"
    add_session(database, EMAIL, expired, NOW - timedelta(days=1))
    token = {"with": logged_in(site_with_account, None), "without": None, "expired": expired}[session]
    if session == "with":  # the login above deletes what is over, so put one back
        add_session(database, EMAIL, expired, NOW - timedelta(days=1))
    before, content = dump(database), database.read_bytes()

    def refuse():
        raise AssertionError("a GET opened a writable connection")

    with monkeypatch.context() as patch:
        patch.setattr(db, "get_connection", refuse)
        for path in ("/", "/listings", "/status", "/sold", "/login", "/logout", "/nothing-here"):
            answer = site_with_account.get(path, cookie=token)
            assert answer.status < 500, path
            assert cookies_set(answer) == []
    assert dump(database) == before and database.read_bytes() == content


# ---------------------------------------------------------------- criterion 16


def loads_root(tab):
    """Whether the page's script sent the browser to `/`, or loaded its page again."""
    return bool(tab.methods("RELOAD")) or any(went["url"] == ROOT_URL for went in tab.navigations)


@pytest.mark.parametrize(
    "headers", [[], [("Sec-Fetch-Site", "cross-site")]], ids=["at-its-update-request", "at-its-status-request"]
)
def test_rc37a_c16_an_open_tab_whose_session_ended_gets_401_and_loads_the_front_page(site_with_account, headers):
    token = logged_in(site_with_account, None)
    html = site_with_account.get("/", cookie=token, headers=headers).text
    alive_tab = Tab(site_with_account.port, now=NOW, cookie=token, html=html)
    try:
        assert not loads_root(alive_tab.advance(3000)), "with a session the page stays"
    finally:
        alive_tab.close()

    execute(site_with_account.db, "DELETE FROM website_sessions")
    tab = Tab(site_with_account.port, now=NOW, cookie=token, html=html)
    try:
        tab.advance(3000)
        assert loads_root(tab), (tab.requests, tab.navigations)
    finally:
        tab.close()


def ready(web):
    assert web.env.check(DAY1) == 0
    web.env.clock.forward(hours=1)


def test_rc37a_c16_a_session_that_ends_during_a_price_update_loads_the_front_page(web, tabs):
    ready(web)
    child = web.child(gated=True)
    tab = tabs()
    child.wait_at(1)
    tab.until(lambda t: t.top == RUNNING, RUNNING)
    assert not loads_root(tab)
    execute(web.db, "DELETE FROM website_sessions")
    tab.until(loads_root, "the front page is loaded")
    child.release()


def test_rc37a_c16_a_session_that_ends_just_before_the_new_listings_are_asked_for(web, tabs, monkeypatch):
    ready(web)
    child = web.child(gated=True)
    tab = tabs()
    child.wait_at(1)
    tab.until(lambda t: t.top == RUNNING, RUNNING)
    real = web.server.updater.status

    def status():
        state = real()
        if not state["running"]:  # this answer still goes out; the next request has no session
            execute(web.db, "DELETE FROM website_sessions")
        return state

    monkeypatch.setattr(web.server.updater, "status", status)
    child.release()
    tab.until(loads_root, "the front page is loaded")


# ---------------------------------------------------------------- criterion 17


def login_page(server, **options):
    answer = server.get("/", cookie=None, **options)
    assert answer.status == 200
    return answer


def login_form(document):
    (form,) = document.all("form")
    return form


def field(document, name):
    (node,) = [node for node in document.all("input") if node.attrs.get("name") == name]
    return node


def accessible_name(document, node):
    if node.attrs.get("aria-label"):
        return node.attrs["aria-label"]
    by_id_ = {n.attrs["id"]: n for n in document.walk() if n.attrs.get("id")}
    if node.attrs.get("aria-labelledby"):
        return " ".join(by_id_[i].text for i in node.attrs["aria-labelledby"].split() if i in by_id_)
    for label in document.all("label"):
        if (node.attrs.get("id") and label.attrs.get("for") == node.attrs["id"]) or node in list(label.walk()):
            return label.text
    return ""


def submit_button(document):
    buttons = [n for n in document.all("button") if n.attrs.get("type", "submit") == "submit"]
    buttons += [n for n in document.all("input") if n.attrs.get("type") == "submit"]
    (button,) = buttons
    return button


def assert_is_the_login_page(document, line=None):
    form = login_form(document)
    assert form.attrs.get("method", "").lower() == "post" and form.attrs.get("action") == "/login"
    assert form.attrs.get("enctype", FORM) == FORM
    typed = [n for n in form.all("input") if n.attrs.get("type") != "submit"]
    assert [n.attrs.get("name") for n in typed] == ["email", "password"]
    email, password = typed
    assert password.attrs.get("type") == "password" and email.attrs.get("type", "text") in ("text", "email")
    assert (email.attrs.get("placeholder"), password.attrs.get("placeholder")) == ("email", "password")
    assert (email.attrs.get("autocomplete"), password.attrs.get("autocomplete")) == ("username", "current-password")
    for node in typed:
        assert accessible_name(document, node).casefold() == node.attrs["name"]
        assert node.attrs.get("value", "") == "", "nothing that was typed is written into a page"
    button = submit_button(form)
    name = button.attrs.get("aria-label") or button.attrs.get("value") or button.text
    assert name.casefold() == "log in"
    # RC-37b gave this page a script, for the fades
    for tag in ("select", "img", "svg", "progress", "table", "textarea"):
        assert document.all(tag) == [], tag
    # RC-38d: `create account` always shows. RC-38b: `forgot password` is hidden until a login was refused
    create, forgot = document.all("a")
    assert (create.attrs.get("href"), create.text) == ("/create", "create account")
    assert "hidden" not in create.attrs
    assert (forgot.attrs.get("href"), forgot.text) == ("/forgot", "forgot password")
    assert ("hidden" in forgot.attrs) == (line not in (WRONG_LINE, TOO_MANY_LINE))

    # every word that can be seen, besides the labels, the button, and the links, is the line of a refused login
    hidden = {id(n) for part in document.all("label") + [button, create, forgot] for n in part.walk()}

    def words(node):
        if id(node) in hidden or node.tag in ("script", "style", "title"):
            return ""
        return "".join(c if isinstance(c, str) else words(c) for c in node.children)

    assert " ".join(words(document.one("body")).split()) == (line or "")
    (title,) = document.all("title")
    assert "".join(title.children) == "RainCheck"


def test_rc37a_c17_the_page_shows_only_email_and_password_with_a_submit_button_and_no_script(site_with_account):
    answer = login_page(site_with_account)
    assert answer.header("content-type").startswith("text/html")
    assert_is_the_login_page(answer.document)
    assert_nothing_private(answer)
    assert WRONG_LINE not in answer.text and EMAIL not in answer.text and ADMIN_EMAIL not in answer.text
    viewports = [n for n in answer.document.all("meta") if n.attrs.get("name") == "viewport"]
    assert viewports and "width=device-width" in viewports[0].attrs["content"]


def test_rc37a_c17_the_page_after_a_wrong_login_is_the_same_page_with_one_line(site_with_account):
    answer = login(site_with_account.port, password=WRONG)
    assert_is_the_login_page(answer.document, line=WRONG_LINE)


def test_rc37a_c17_what_the_browser_sends_from_the_pages_form_logs_in(site_with_account):
    form = login_form(login_page(site_with_account).document)
    button = submit_button(form)
    fields = {field(form, "email").attrs["name"]: EMAIL, field(form, "password").attrs["name"]: PASSWORD}
    if button.attrs.get("name"):  # a named button is sent too
        fields[button.attrs["name"]] = button.attrs.get("value", "")
    assert post(site_with_account.port, form.attrs["action"], fields).status == 303


# ---------------------------------------------------------------- criterion 18: what HTML and CSS can show


def rules_for(document, node, *, focused=False):
    """The declarations of every rule whose last part matches the node."""
    found = set()
    for selector, declarations in css_rules(style_of(document)).items():
        last = re.split(r"\s*[>+~]\s*|\s+", selector.strip())[-1]
        states = re.findall(r":{1,2}[\w-]+", re.sub(r"\[[^\]]*\]", "", last))
        if any(state.startswith(":focus") for state in states) != focused or "::placeholder" in states:
            continue
        bare = re.sub(r":{1,2}[\w-]+(\([^)]*\))?", "", last)
        parts = re.findall(r"^[\w-]+|\*|#[\w-]+|\.[\w-]+|\[[^\]]*\]", bare)
        for part in parts:
            if part == "*":
                continue
            if part[0] == "#" and node.attrs.get("id") != part[1:]:
                break
            if part[0] == "." and part[1:] not in node.classes:
                break
            if part[0] == "[":
                name, _, value = part[1:-1].partition("=")
                if name not in node.attrs or (value and node.attrs[name] != value.strip("\"'")):
                    break
            if part[0] not in "#.[*" and node.tag != part:
                break
        else:
            found |= declarations
    return found


def test_rc37a_c18_the_fields_have_the_pages_font_and_a_thin_gray_border(site_with_account):
    from watch import website

    document = login_page(site_with_account).document
    body = document.one("body")
    (page_font,) = [d for d in css_rules(website.STYLE)["body"] if d.startswith("font:")]
    assert page_font.startswith("font:12px/") and page_font in rules_for(document, body)
    for name in ("email", "password"):
        declarations = rules_for(document, field(document, name))
        assert {"font:inherit"} & declarations or page_font in declarations, declarations
        assert "border:1px solid #ccc" in declarations, declarations


def test_rc37a_c18_the_button_is_invisible_until_the_tab_key_reaches_it(site_with_account):
    document = login_page(site_with_account).document
    button = submit_button(login_form(document))
    for attribute in ("hidden", "disabled", "tabindex"):
        assert attribute not in button.attrs, attribute
    resting, focused = rules_for(document, button), rules_for(document, button, focused=True)
    # these two would also take it away from the Tab key and from Enter
    assert not {"display:none", "visibility:hidden"} & resting
    assert focused, "no rule shows the button when the Tab key reaches it"
    assert resting - focused, "nothing hides the button before that"


# ---------------------------------------------------------------- criterion 19


def without_date(answer):
    return answer.status, [pair for pair in answer.pairs if pair[0] != "date"], answer.body


def test_rc37a_c19_a_wrong_password_and_an_unknown_email_get_the_same_answer_after_the_same_work(
    site_with_account, scrypt
):
    wrong = login(site_with_account.port, EMAIL, WRONG)
    assert len(scrypt.calls) == 1
    wrong_settings = scrypt.settings()
    scrypt.calls.clear()
    unknown = login(site_with_account.port, "nobody@example.com", WRONG)
    assert len(scrypt.calls) == 1
    assert scrypt.settings() == wrong_settings
    assert (wrong_settings[0]["n"], wrong_settings[0]["r"], wrong_settings[0]["p"]) == (2**17, 8, 1)

    assert without_date(wrong) == without_date(unknown)
    assert wrong.status == 401 and WRONG_LINE in wrong.text
    for value in (EMAIL, "nobody@example.com", WRONG):
        assert value not in wrong.everything + unknown.everything


@pytest.mark.parametrize("email, password", [("", WRONG), (EMAIL, ""), ("", "")], ids=["email", "password", "both"])
def test_rc37a_c19_an_empty_field_gets_the_same_line(site_with_account, email, password):
    answer = login(site_with_account.port, email, password)
    assert answer.status == 401
    assert without_date(answer) == without_date(login(site_with_account.port, "nobody@example.com", WRONG))


@pytest.mark.parametrize(
    "email, password",
    [(EMAIL, PASSWORD), (EMAIL, WRONG), ("nobody@example.com", WRONG), ("", ""), (EMAIL, "x" * 3000),
     ("not an address", WRONG)],
    ids=["correct", "wrong", "unknown", "empty", "very-long", "no-address"],
)
def test_rc37a_c19_check_login_always_runs_one_scrypt(site_with_account, scrypt, email, password):
    import website_accounts

    website_accounts.check_login(email, password)
    assert len(scrypt.calls) == 1
    assert (scrypt.calls[0]["n"], scrypt.calls[0]["r"], scrypt.calls[0]["p"]) == (2**17, 8, 1)


# ---------------------------------------------------------------- criterion 20


def wrong_login(server, email=EMAIL):
    return login(server.port, email, WRONG)


def fail(server, times, *, apart=timedelta(seconds=1)):
    for number in range(times):
        server.clock.now = NOW + apart * number
        assert wrong_login(server).status == 401, number


def test_rc37a_c20_the_11th_login_gets_429_without_a_check_also_with_the_correct_password(site_with_account, scrypt):
    fail(site_with_account, 10)
    scrypt.calls.clear()
    for email, password in ((EMAIL, PASSWORD), (EMAIL, WRONG), ("nobody@example.com", WRONG)):
        answer = login(site_with_account.port, email, password)
        assert answer.status == 429 and cookies_set(answer) == []
        assert_is_the_login_page(answer.document, line=TOO_MANY_LINE)
    assert scrypt.calls == []
    assert sessions_of(site_with_account.db) == []


def test_rc37a_c20_it_works_again_once_the_first_wrong_login_is_15_minutes_old(site_with_account):
    fail(site_with_account, 10, apart=timedelta(minutes=1))
    site_with_account.clock.now = NOW + timedelta(minutes=15, seconds=-1)
    # refused tries are not wrong logins, so they do not push the end away
    for _ in range(12):
        assert login(site_with_account.port).status == 429
    site_with_account.clock.now = NOW + timedelta(minutes=15)
    assert login(site_with_account.port).status == 303
    # nine are still young: one more wrong one, and it is full again
    assert wrong_login(site_with_account).status == 401
    assert login(site_with_account.port).status == 429
    site_with_account.clock.now = NOW + timedelta(minutes=16)
    assert login(site_with_account.port).status == 303


def test_rc37a_c20_a_correct_login_in_between_does_not_clear_the_count(site_with_account):
    fail(site_with_account, 9)
    assert login(site_with_account.port).status == 303
    assert wrong_login(site_with_account).status == 401
    assert login(site_with_account.port).status == 429


def test_rc37a_c20_the_count_is_one_for_everybody_and_logged_in_browsers_go_on(site_with_account):
    token = logged_in(site_with_account, None)
    for number in range(10):
        assert wrong_login(site_with_account, f"nobody{number}@example.com").status == 401
    assert login(site_with_account.port).status == 429
    assert works(site_with_account, token)
    redirects_home(post(site_with_account.port, "/logout", cookie=token))


def test_rc37a_c20_a_restart_clears_the_count(site_with_account, monkeypatch):
    fail(site_with_account, 10)
    assert login(site_with_account.port).status == 429
    with serving(monkeypatch, site_with_account.db, site_with_account.clock) as restarted:
        assert login(restarted.port).status == 303


def test_rc37a_c20_twenty_wrong_logins_at_the_same_time_run_scrypt_10_times(site_with_account, scrypt):
    scrypt.delay = 0.02  # so that the requests overlap while the first ones are checked
    start, answers = threading.Barrier(20), []

    def attempt():
        start.wait(timeout=30)
        answers.append(login(site_with_account.port, EMAIL, WRONG, timeout=30).status)

    threads = [threading.Thread(target=attempt) for _ in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert sorted(answers) == [401] * 10 + [429] * 10
    assert len(scrypt.calls) == 10
    assert scrypt.most_at_once == 1


@pytest.mark.parametrize("fault", ["locked", "MemoryError", "ValueError"])
def test_rc37a_c20_logins_whose_check_fails_get_503_and_are_never_counted(
    site_with_account, scrypt, monkeypatch, fault
):
    from test_rc34b_server import locked_database

    def twelve():
        for number in range(12):
            answer = login(site_with_account.port)
            assert answer.status == 503 and cookies_set(answer) == [], (number, answer.status)

    if fault == "locked":
        with locked_database(site_with_account.db, monkeypatch):
            twelve()
    else:
        scrypt.error = {"MemoryError": MemoryError(), "ValueError": ValueError("made-up")}[fault]
        twelve()
        scrypt.error = None
    assert "login wrong" not in site_with_account.logged and "login refused" not in site_with_account.logged
    assert login(site_with_account.port).status == 303


# ---------------------------------------------------------------- criterion 21


def padded(size):
    start = f"email=user%40example.com&password={PASSWORD}"
    return (start + "x" * (size - len(start))).encode()


def assert_refused_unread(server, scrypt, answer, status):
    assert answer.status == status, answer.status
    assert cookies_set(answer) == []
    assert scrypt.calls == []
    for value in (EMAIL, "user%40example.com", PASSWORD):
        assert value not in answer.everything + "".join(server.logged)


def test_rc37a_c21_a_body_of_4096_bytes_is_read_and_4097_gives_413(site_with_account, scrypt, capfd):
    assert post(site_with_account.port, "/login", padded(4096)).status == 401
    scrypt.calls.clear()
    assert_refused_unread(site_with_account, scrypt, post(site_with_account.port, "/login", padded(4097)), 413)
    captured = capfd.readouterr()
    assert PASSWORD not in captured.out + captured.err


@pytest.mark.parametrize("length", [4097, 10**12])
def test_rc37a_c21_a_length_that_is_too_long_is_answered_without_waiting_for_the_body(
    site_with_account, scrypt, length
):
    answer = post(site_with_account.port, "/login", b"", length=length, timeout=5)
    assert_refused_unread(site_with_account, scrypt, answer, 413)


GOOD = f"email=user%40example.com&password={PASSWORD}"


@pytest.mark.parametrize(
    "content_type",
    [None, "text/plain", "application/json", "multipart/form-data; boundary=x", "application/x-www-form-urlencodedx"],
    ids=str,
)
def test_rc37a_c21_another_content_type_gives_400(site_with_account, scrypt, content_type):
    answer = post(site_with_account.port, "/login", GOOD, content_type=content_type)
    assert_refused_unread(site_with_account, scrypt, answer, 400)


@pytest.mark.parametrize(
    "body",
    [
        "", "email=user%40example.com", f"password={PASSWORD}", f"{GOOD}&email=user%40example.com",
        f"{GOOD}&password={PASSWORD}", f"{GOOD}&remember=1", f"mail=user%40example.com&password={PASSWORD}",
        b"email=\xff\xfe&password=\x00", "{}",
    ],
    ids=["empty", "no-password", "no-email", "email-twice", "password-twice", "extra", "wrong-name", "bytes", "json"],
)
def test_rc37a_c21_a_missing_repeated_or_unknown_field_gives_400(site_with_account, scrypt, body):
    answer = post(site_with_account.port, "/login", body)
    if isinstance(body, bytes):  # not text at all: refused, or taken as a wrong login
        assert answer.status in (400, 401) and cookies_set(answer) == []
    else:
        assert_refused_unread(site_with_account, scrypt, answer, 400)


def test_rc37a_c21_a_length_that_is_not_a_number_gives_400(site_with_account, scrypt):
    answer = post(site_with_account.port, "/login", b"", length="made-up")
    assert_refused_unread(site_with_account, scrypt, answer, 400)


def test_rc37a_c21_refused_forms_are_not_counted_as_wrong_logins(site_with_account):
    for _ in range(12):
        assert post(site_with_account.port, "/login", "email=x").status == 400
    assert login(site_with_account.port).status == 303


def test_rc37a_c21_a_body_that_comes_one_byte_at_a_time_is_cut_off(site_with_account, scrypt, monkeypatch):
    """Every byte starts the socket's own timeout again, so the limit has to be one for the whole body."""
    monkeypatch.setattr(site_with_account.module, "FORM_SECONDS", 0.5)
    sock = raw_post(site_with_account.port, "/login", b"", length=4000)
    cut_off, received = False, b""
    try:
        # far shorter than the 10 seconds of the socket's timeout, and than the 200 that the body would take
        give_up = time.monotonic() + 8
        while not cut_off and time.monotonic() < give_up:
            try:
                if select.select([sock], [], [], 0.05)[0]:
                    part = sock.recv(4096)
                    received, cut_off = received + part, not part
                else:
                    sock.sendall(b"a")
            except OSError:
                cut_off = True
    finally:
        sock.close()
    assert cut_off, "the server still waits for the rest of the body"
    assert b"303" not in received and b"set-cookie" not in received.lower()
    assert [line for line in site_with_account.logged if line.startswith("login")] == []
    assert scrypt.calls == []
    assert login(site_with_account.port).status == 303


def test_rc37a_c21_a_body_shorter_than_its_length_gives_400_and_is_no_try(site_with_account, scrypt):
    # also when what did arrive is a complete form with the correct password
    for number in range(11):
        with raw_post(site_with_account.port, "/login", GOOD.encode(), length=len(GOOD) + 10) as sock:
            sock.shutdown(socket.SHUT_WR)
            received = read_to_end(sock)
        assert received.split()[1] == b"400", (number, received[:40])
        assert b"set-cookie" not in received.lower()
    assert scrypt.calls == []
    assert sessions_of(site_with_account.db) == []
    assert [line for line in site_with_account.logged if line.startswith("login")] == []
    assert login(site_with_account.port).status == 303


# ---------------------------------------------------------------- criterion 22


def test_rc37a_c22_the_login_page_starts_no_update_and_the_first_page_after_the_login_does(web, monkeypatch):
    FakeScrypt(monkeypatch)
    add_admin(monkeypatch)
    ready(web)
    child = web.child()
    started_updates = []
    with monkeypatch.context() as patch:
        patch.setattr(web.server.updater, "start", lambda: started_updates.append("start"))
        page = web.get("/", cookie=None)
        assert is_login_page(page)
        assert page.document.all("progress") == []
        assert web.get("/status", cookie=None).status == 401
        assert post(web.port, "/update").status == 401
        assert login(web.port, password=WRONG).status == 401
    assert started_updates == [] and child.lines("starts") == []

    token = token_of(login(web.port))
    tab = Tab(web.port, now=web.env.clock.now, cookie=token)
    try:
        child.wait_exited()
    finally:
        tab.close()
    assert len(child.lines("starts")) == 1


# ---------------------------------------------------------------- criterion 23


def assert_log_out_is_below(document):
    """One `log out` form, after the last listing and every other word, and not taken for a listing."""
    (form,) = logout_forms(document)
    assert form.attrs.get("method", "").lower() == "post"
    (button,) = form.all("button")
    assert button.text.casefold() == "log out"
    assert button.attrs.get("type", "submit") == "submit"
    assert form.all("div") == [] and form.tag != "div"
    node = form.parent
    while node is not None:
        assert node.tag != "div", "the script takes every div for a listing"
        node = node.parent
    order = [n for n in document.one("body").walk()]
    at = order.index(form)
    inside = set(map(id, form.walk()))
    after = [n for n in order[at:] if id(n) not in inside and n.tag not in ("script", "style")]
    assert after == [], [n.tag for n in after]
    for entry in listings(document):
        assert order.index(entry) < at
    return form


def several(server):
    server.store(
        row("madeUpA", price=100, bid_count=2, end=timedelta(hours=3)),
        row("madeUpB", price=300, bid_count=9, end=timedelta(hours=1)),
        row("madeUpC", price=200, bid_count=1, end=timedelta(hours=2)),
    )


@pytest.mark.parametrize("words", CHOICES)
def test_rc37a_c23_log_out_stands_below_the_last_listing_in_every_order(served, words):
    several(served)
    html = served.page().text
    for moment in moments(html, choose(words)):
        assert len(listings(moment.document)) == 3
        assert_log_out_is_below(moment.document)


@pytest.mark.parametrize("stored", ["wanted", "ending", "highest", "lowest", "most", "fewest"])
def test_rc37a_c23_log_out_stays_below_when_a_stored_order_is_used(served, stored):
    several(served)
    (moment,) = moments(served.page().text, storage={"raincheck-order": stored})
    assert_log_out_is_below(moment.document)


def test_rc37a_c23_log_out_is_there_without_listings_and_after_the_last_one_has_gone(served):
    several(served)
    text = served.page().text
    last = moments(text, {"advance": 5 * 3600 * 1000})[-1]
    assert listings(last.document) == [] and "No open listings." in last.document.one("body").text
    assert_log_out_is_below(last.document)
    served.store()
    (moment,) = moments(served.page().text)
    assert_log_out_is_below(moment.document)


@pytest.mark.parametrize("path", ["/sold", "/sold?order=highest", "/sold?page=2"])
def test_rc37a_c23_log_out_stands_below_the_last_sale(site_with_account, path):
    token = logged_in(site_with_account, None)
    document = site_with_account.get(path, cookie=token).document
    form = assert_log_out_is_below(document)
    assert "log out" not in "".join(n.text for n in document.all("p") if n not in list(form.walk()))


def test_rc37a_c23_log_out_is_still_below_after_a_price_update(web, tabs):
    ready(web)
    pages = pages_of_four()
    pages[RICK] = page_of(item("r1", bids=6, price=24000), item("r7", bids=2, price=100))
    child = web.child(pages, gated=True)
    tab = tabs()
    child.wait_at(1)
    assert_log_out_is_below(tab.document)
    child.release()
    tab.until(lambda t: "r7" in auction_ids(t.document) and t.bar is None, "the new listings")
    assert_log_out_is_below(tab.document)
    for words in CHOICES:
        tab.choose(words)
        assert_log_out_is_below(tab.document)


@pytest.mark.parametrize("path", ["/", "/sold"])
def test_rc37a_c23_log_out_is_in_the_blue_of_the_links(served, path):
    document = served.get(path).document
    (form,) = logout_forms(document)
    (button,) = form.all("button")
    assert "color:#0f55e8" in rules_for(document, button)


# ---------------------------------------------------------------- criterion 55


def test_rc37a_c55_no_email_password_token_or_auction_id_reaches_an_output_or_a_log(
    served, scrypt, monkeypatch, capfd, caplog, tmp_path
):
    from test_rc34b_server import broken_file, locked_database

    caplog.set_level(logging.DEBUG)
    printed = [
        add_admin(monkeypatch),
        command(monkeypatch, ["add", EMAIL, "--admin"], [OTHER_PASSWORD, OTHER_PASSWORD]),
        command(monkeypatch, ["add", OTHER_EMAIL, "--admin"], [OTHER_PASSWORD, WRONG]),
        command(monkeypatch, ["add", OTHER_EMAIL], [OTHER_PASSWORD, OTHER_PASSWORD]),
        command(monkeypatch, ["remove", OTHER_EMAIL]),
        command(monkeypatch, ["password", EMAIL], [PASSWORD, PASSWORD], cannot_hide=True),
    ]
    fill(served)
    served.logged.clear()

    token = token_of(login(served.port))
    served.get("/", cookie=token)
    assert login(served.port, password=WRONG).status == 401
    assert served.logged == ["login ok", "login wrong"]
    for _ in range(9):
        assert login(served.port, password=WRONG).status == 401
    served.logged.clear()
    assert login(served.port).status == 429
    assert served.logged == ["login refused"]

    post(served.port, "/login", f"email={EMAIL}&password={PASSWORD}&extra={token}")
    post(served.port, "/login", padded(5000))
    login(served.port, origin="http://evil.example")
    served.get(f"/{token}", cookie=token)
    served.get(f"/?t={token}&e={EMAIL}&a={AUCTION_ID}", cookie=None)
    for fault in (broken_file, locked_database):
        with fault(served.db, monkeypatch):
            for answer in (served.get("/", cookie=token), served.get("/status", cookie=token), login(served.port),
                           post(served.port, "/logout", cookie=token)):
                assert answer.status in (429, 503)

    real = sqlite3.connect

    def failing(*args, **kwargs):
        raise sqlite3.OperationalError(f"made-up failure about {EMAIL} {PASSWORD} {token} {AUCTION_ID}")

    with monkeypatch.context() as patch:
        patch.setattr(sqlite3, "connect", failing)
        assert served.get("/listings", cookie=token).status == 503
        assert served.get("/sold", cookie=token).status == 503
        printed.append(command(patch, ["remove", EMAIL]))
    assert sqlite3.connect is real

    post(served.port, "/logout", cookie=token)

    captured = capfd.readouterr()
    shown = "".join(served.logged) + caplog.text + captured.out + captured.err
    shown += "".join(result.text for result in printed)
    for private in (EMAIL, OTHER_EMAIL, PASSWORD, OTHER_PASSWORD, WRONG, token, token_hash(token), AUCTION_ID, TITLE):
        assert private not in shown, private


def test_rc37a_c55_a_command_that_the_database_fails_prints_nothing_private(served, scrypt, monkeypatch, capfd):
    def failing(*args, **kwargs):
        raise sqlite3.OperationalError(f"made-up failure about {EMAIL} {PASSWORD}")

    add_admin(monkeypatch, OTHER_EMAIL)
    with monkeypatch.context() as patch:
        patch.setattr(sqlite3, "connect", failing)
        result = command(patch, ["add", EMAIL, "--admin"], [PASSWORD, PASSWORD])
    captured = capfd.readouterr()
    assert result.code not in (0, None)
    for private in (EMAIL, PASSWORD):
        assert private not in result.text + captured.out + captured.err


# ---------------------------------------------------------------- criterion 56


def test_rc37a_c56_a_logged_in_admin_sees_the_pages_as_before_with_real_links(site_with_account):
    token = logged_in(site_with_account, None)
    page = site_with_account.get("/", cookie=token)
    (entry,) = listings(page.document)
    assert entry.one("a", "photo").attrs["href"] == AUCTION + AUCTION_ID
    assert [a.attrs["href"] for a in entry.all("a")][1].endswith("/seller/" + SELLER_ID)
    listed = site_with_account.get("/listings", cookie=token)
    assert listed.status == 200 and "log out" not in listed.text, "the answer of /listings is only the listings"
    assert page.text.count('action="/logout"') == 1


def test_rc37a_c56_the_security_policy_differs_only_in_form_action(site_with_account):
    from watch import website

    def hashed(text):
        return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode("ascii") + "'"

    token = logged_in(site_with_account, None)
    answers = [
        site_with_account.get("/", cookie=None), site_with_account.get("/", cookie=token),
        site_with_account.get("/sold", cookie=token), login(site_with_account.port, password=WRONG),
        login(site_with_account.port), site_with_account.get("/listings", cookie=None),
    ]
    for answer in answers:
        policy = dict(part.strip().split(" ", 1) for part in answer.header("content-security-policy").split(";"))
        assert set(policy) == {
            "default-src", "style-src", "script-src", "img-src", "connect-src", "frame-ancestors", "base-uri",
            "form-action",
        }
        # RC-37c: a normal user's form is answered by a redirect to Yahoo
        assert policy["form-action"] == "'self' https://auctions.yahoo.co.jp https://paypayfleamarket.yahoo.co.jp"
        assert policy["default-src"] == "'none'" and policy["connect-src"] == "'self'"
        assert policy["frame-ancestors"] == "'none'" and policy["base-uri"] == "'none'"
        assert sorted(policy["img-src"].split()) == ["'self'", "https://auc-pctr.c.yimg.jp"]  # D137
        assert "unsafe" not in policy["style-src"] + policy["script-src"]
        assert answer.header("referrer-policy") == "same-origin"
        assert answer.header("x-content-type-options") == "nosniff"
        assert answer.header("cache-control") == "no-store"
        for tag, name in (("style", "style-src"), ("script", "script-src")):
            for block in answer.document.all(tag):
                assert hashed("".join(block.children)) in policy[name], f"the policy blocks a {tag} of the page"
        for node in answer.document.walk():
            assert not [a for a in node.attrs if a == "style" or a.startswith("on")], (node.tag, node.attrs)
