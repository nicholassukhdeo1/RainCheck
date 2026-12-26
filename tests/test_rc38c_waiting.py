"""RC-38c criteria 30 to 33: the admin's waiting line, logging in while waiting, and the command.

The requests are put into the table directly, because `create account` belongs to RC-38d.
What the specification leaves open is written in rc38_helpers.
"""
import re
import sqlite3
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

import db
import website_accounts
from rc34b_helpers import NOW, Clock, make_db, row, serving
from rc34c_helpers import Tab
from rc37a_helpers import (
    PASSWORD, WRONG_LINE, FakeScrypt, add_admin, command, cookies_set, execute, logged_in, login, post, query,
)
from rc38_helpers import (
    DAY, MINUTE, MONTH, WAITING_LINE, accounts_of, add_code_row, add_declined, add_waiting, codes, key,
    requests_, users,
)
from test_rc37b_fades import LoginTab

ADMIN = "boss@example.com"
NORMAL = "user@example.com"
WAITING = "waiting@example.com"
DECLINED = "declined@example.com"
UNKNOWN = "nobody@example.com"
OLD = "old@example.com"
CHOSEN = "the-chosen-made-up-phrase"
NOT_CHOSEN = "not-the-chosen-made-up-phrase"


def accounts(monkeypatch, server):
    scrypt = FakeScrypt(monkeypatch)
    add_admin(monkeypatch, ADMIN)
    assert command(monkeypatch, ["add", NORMAL], [PASSWORD, PASSWORD]).code == 0
    admin = logged_in(server, monkeypatch, ADMIN)
    normal = logged_in(server, monkeypatch, NORMAL)
    server.logged.clear()
    scrypt.calls.clear()
    return scrypt, admin, normal


@pytest.fixture
def site(monkeypatch):
    """The server with the made-up clock of the listings."""
    database = make_db()
    with serving(monkeypatch, database, Clock(NOW)) as server:
        scrypt, admin, normal = accounts(monkeypatch, server)
        yield SimpleNamespace(server=server, port=server.port, db=database, scrypt=scrypt, admin=admin, normal=normal)


@pytest.fixture
def at_the_door(monkeypatch):
    """For the login: `check_login` takes no time, so the rows are relative to the real one."""
    database = make_db()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    with serving(monkeypatch, database, Clock(now)) as server:
        scrypt, admin, normal = accounts(monkeypatch, server)
        chosen = website_accounts.hash_password(CHOSEN)
        add_waiting(database, WAITING, 1, asked_at=now - DAY, password_hash=chosen)
        add_declined(database, DECLINED, 2, asked_at=now - 2 * DAY, declined_at=now - DAY)
        add_waiting(database, OLD, 3, asked_at=now - MONTH - MINUTE, password_hash=chosen)
        scrypt.calls.clear()
        yield SimpleNamespace(
            server=server, port=server.port, db=database, now=now, scrypt=scrypt, logged=server.logged,
            chosen=chosen, admin=admin,
        )


def without_date(answer):
    return answer.status, [(n, v) for n, v in answer.pairs if n != "date"], answer.body


def request_links(document):
    return [node for node in document.all("a") if node.attrs.get("href", "").startswith("/requests")]


def the_line(document):
    return [" ".join(node.text.split()) for node in request_links(document)]


def open_page(site, cookie=None):
    answer = site.server.get("/", cookie=cookie or site.admin)
    assert answer.status == 200
    return answer


# ---------------------------------------------------------------- criterion 30: the line


@pytest.mark.parametrize("count, words", [(1, "1 request"), (2, "2 requests"), (3, "3 requests"), (11, "11 requests")])
def test_rc38c_c30_the_admins_open_page_says_how_many_wait_and_leads_there(site, count, words):
    site.server.store(row("a1"))
    for number in range(count):
        add_waiting(site.db, f"asker{number}@example.com", number)
    answer = open_page(site)
    assert the_line(answer.document) == [words]
    (link,) = request_links(answer.document)
    assert link.attrs["href"] == "/requests" and "target" not in link.attrs and "hidden" not in link.attrs
    assert "asker0@example.com" not in answer.text and key(0) not in answer.text


def test_rc38c_c30_the_line_stands_below_the_menu_and_above_the_listings(site):
    site.server.store(row("a1"), row("a2"))
    add_waiting(site.db, WAITING)
    order = list(open_page(site).document.one("body").walk())
    (link,) = [n for n in order if n.tag == "a" and n.attrs.get("href") == "/requests"]
    (menu,) = [n for n in order if n.tag == "select"]
    first_listing = next(n for n in order if n.tag == "a" and "photo" in n.classes)
    assert order.index(menu) < order.index(link) < order.index(first_listing)


def test_rc38c_c30_the_line_is_there_also_without_listings(site):
    add_waiting(site.db, WAITING)
    assert the_line(open_page(site).document) == ["1 request"]


@pytest.mark.parametrize("rows", ["none", "declined", "old", "declined and old"])
def test_rc38c_c30_without_anybody_waiting_there_is_no_line(site, rows):
    site.server.store(row("a1"))
    before = open_page(site).body
    if "declined" in rows:
        add_declined(site.db, DECLINED, 1)
    if "old" in rows:
        add_waiting(site.db, OLD, 2, asked_at=NOW - MONTH)
    answer = open_page(site)
    assert the_line(answer.document) == [] and answer.body == before
    assert not re.search(r"\d+ requests?\b", answer.text)


def test_rc38c_c30_the_line_is_counted_each_time_the_page_is_loaded(site):
    site.server.store(row("a1"))
    value = add_waiting(site.db, WAITING)
    assert the_line(open_page(site).document) == ["1 request"]
    add_waiting(site.db, UNKNOWN, 2)
    assert the_line(open_page(site).document) == ["2 requests"]
    for number, action in ((1, "approve"), (2, "decline")):
        assert post(site.port, "/requests", {action: key(number)}, cookie=site.admin).status == 303
    assert the_line(open_page(site).document) == [] and value == key(1)


@pytest.mark.parametrize("path", ["/", "/listings", "/status", "/sold"])
def test_rc38c_c30_a_normal_users_pages_hold_nothing_about_requests(site, path):
    site.server.store(row("a1"))
    before = site.server.get(path, cookie=site.normal)
    add_waiting(site.db, WAITING)
    after = site.server.get(path, cookie=site.normal)
    assert (after.status, after.body) == (before.status, before.body)
    assert after.status == 200
    assert "/requests" not in after.text and WAITING not in after.text and key(1) not in after.text


def test_rc38c_c30_the_page_of_sold_listings_has_no_line(site):
    add_waiting(site.db, WAITING)
    answer = site.server.get("/sold", cookie=site.admin)
    assert answer.status == 200 and the_line(answer.document) == []


@pytest.mark.parametrize("path", ["/", "/login", "/forgot"])
def test_rc38c_c30_without_a_session_nothing_says_that_somebody_waits(site, path):
    before = site.server.get(path, cookie=None)
    add_waiting(site.db, WAITING)
    after = site.server.get(path, cookie=None)
    assert without_date(after) == without_date(before)


@pytest.fixture
def tabs():
    opened = []

    def open_tab(site, **given):
        opened.append(Tab(site.port, now=NOW, cookie=site.admin, **given))
        return opened[-1]

    yield open_tab
    for tab in opened:
        tab.close()


@pytest.mark.parametrize("count, words", [(1, ["1 request"]), (2, ["2 requests"]), (0, [])])
def test_rc38c_c30_the_line_stays_once_after_a_price_update(site, tabs, monkeypatch, count, words):
    """The update is played by the server's own two methods, so no child process runs."""
    updater = site.server.server.updater
    idle = {"running": False, "done": 0, "total": 0, "message": ""}
    monkeypatch.setattr(
        updater, "start", lambda: {"running": True, "done": 0, "total": 1, "message": "updating prices..."}
    )
    monkeypatch.setattr(updater, "status", lambda: idle)
    site.server.store(row("a1", price=9000))
    for number in range(count):
        add_waiting(site.db, f"asker{number}@example.com", number)
    tab = tabs(site)
    assert the_line(tab.document) == words
    site.server.store(row("a1", price=31000))
    for _ in range(10):
        tab.advance(1000)
        if "¥31,000" in "".join(n.raw_text() for n in tab.document.all("body")):
            break
    assert "¥31,000" in "".join(n.raw_text() for n in tab.document.all("body")), "the listings were not replaced"
    assert the_line(tab.document) == words
    assert tab.errors == []


# ---------------------------------------------------------------- criterion 31: logging in while waiting


def assert_waiting(answer):
    assert answer.status == 403, answer.status
    assert cookies_set(answer) == []
    (form,) = [f for f in answer.document.all("form") if f.attrs.get("action") == "/login"]
    assert [" ".join(p.text.split()) for p in form.all("p")] == [WAITING_LINE]
    for node in form.all("input"):
        assert node.attrs.get("value", "") == ""


@pytest.mark.parametrize("typed", [WAITING, " Waiting@Example.COM "])
def test_rc38c_c31_the_right_password_of_a_waiting_request_gives_403_and_its_line(at_the_door, typed):
    before = query(at_the_door.db, "SELECT * FROM website_sessions ORDER BY token_hash")
    stored = users(at_the_door.db), requests_(at_the_door.db)
    answer = login(at_the_door.port, typed, CHOSEN)
    assert_waiting(answer)
    assert CHOSEN not in answer.text and "waiting@example.com" not in answer.text.lower()
    assert query(at_the_door.db, "SELECT * FROM website_sessions ORDER BY token_hash") == before
    assert (users(at_the_door.db), requests_(at_the_door.db)) == stored


def test_rc38c_c31_the_forgot_link_stays_hidden_for_a_waiting_person(at_the_door):
    """D144: it shows only after a wrong password, which this is not."""
    answer = login(at_the_door.port, WAITING, CHOSEN)
    (link,) = [a for a in answer.document.all("a") if a.attrs.get("href") == "/forgot"]
    assert "hidden" in link.attrs


def refusals(site):
    return {
        "waiting, wrong password": (WAITING, NOT_CHOSEN),
        "unknown address": (UNKNOWN, CHOSEN),
        "declined, the password it had": (DECLINED, CHOSEN),
        "older than 30 days": (OLD, CHOSEN),
        "account, wrong password": (NORMAL, CHOSEN),
    }


def test_rc38c_c31_every_other_case_gives_the_same_bytes(at_the_door):
    answers = {name: login(at_the_door.port, *typed) for name, typed in refusals(at_the_door).items()}
    wanted = without_date(answers["unknown address"])
    assert wanted[0] == 401 and WRONG_LINE.encode() in wanted[2]
    for name, answer in answers.items():
        assert without_date(answer) == wanted, name


def scrypt_of(site, typed):
    site.scrypt.calls.clear()
    login(site.port, *typed)
    return site.scrypt.settings()


def test_rc38c_c31_every_login_runs_scrypt_once_with_the_same_settings(at_the_door):
    cases = {
        **refusals(at_the_door), "waiting, right password": (WAITING, CHOSEN), "account": (NORMAL, PASSWORD),
    }
    got = {name: scrypt_of(at_the_door, typed) for name, typed in cases.items()}
    for name, calls in got.items():
        assert len(calls) == 1, (name, len(calls))
        assert calls == got["account"], name


def statements_of(site, monkeypatch, typed):
    """What the login asked the database, without the values."""
    seen = []
    real = sqlite3.connect

    def connect(*args, **kwargs):
        conn = real(*args, **kwargs)
        conn.set_trace_callback(lambda text: seen.append(re.sub(r"'(?:[^']|'')*'|\b\d+\b", "?", text)))
        return conn

    with monkeypatch.context() as patch:
        patch.setattr(sqlite3, "connect", connect)
        login(site.port, *typed)
    return seen


def test_rc38c_c31_every_login_reads_the_accounts_and_the_requests(at_the_door, monkeypatch):
    got = {name: statements_of(at_the_door, monkeypatch, typed) for name, typed in refusals(at_the_door).items()}
    wanted = got["unknown address"]
    assert any("website_users" in line for line in wanted)
    assert any("website_requests" in line for line in wanted), "the requests are read for every login"
    for name, statements in got.items():
        assert statements == wanted, name


def test_rc38c_c31_a_waiting_login_is_not_counted_as_a_wrong_one(at_the_door):
    for _ in range(9):
        assert login(at_the_door.port, UNKNOWN, CHOSEN).status == 401
    for _ in range(12):
        assert_waiting(login(at_the_door.port, WAITING, CHOSEN))
    assert login(at_the_door.port, UNKNOWN, CHOSEN).status == 401, "only the 10th wrong login"
    assert login(at_the_door.port, UNKNOWN, CHOSEN).status == 429


def test_rc38c_c31_a_wrong_password_of_a_waiting_request_is_counted(at_the_door):
    for _ in range(10):
        assert login(at_the_door.port, WAITING, NOT_CHOSEN).status == 401
    assert login(at_the_door.port, WAITING, NOT_CHOSEN).status == 429
    assert login(at_the_door.port, WAITING, CHOSEN).status == 429


def test_rc38c_c31_nothing_private_is_logged_by_a_waiting_login(at_the_door, capfd):
    login(at_the_door.port, WAITING, CHOSEN)
    captured = capfd.readouterr()
    everything = captured.out + captured.err + "\n".join(at_the_door.logged)
    for private in (WAITING, CHOSEN, at_the_door.chosen, key(1)):
        assert private not in everything


def test_rc38c_c31_check_login_tells_the_four_cases_apart(at_the_door):
    waiting = website_accounts.WAITING
    assert website_accounts.check_login(WAITING, CHOSEN) == waiting
    assert website_accounts.check_login("WAITING@example.com", CHOSEN) == waiting
    for typed in refusals(at_the_door).values():
        assert website_accounts.check_login(*typed) is None, typed
    found = website_accounts.check_login(NORMAL, PASSWORD)
    assert found != waiting and found["id"] == query(
        at_the_door.db, "SELECT id FROM website_users WHERE email = ?", (NORMAL,)
    )[0]["id"]


def test_rc38c_c31_an_approval_between_the_two_reads_logs_in(at_the_door, monkeypatch):
    real = db.get_website_request_password

    def read_then_approve(email, now):
        found = real(email, now)
        for request in db.get_website_requests(now):
            db.approve_website_request(request["request_key"], bytes(32), now)
        return found

    monkeypatch.setattr(db, "get_website_request_password", read_then_approve)
    user = website_accounts.check_login(WAITING, CHOSEN)
    assert isinstance(user, dict)


def test_rc38c_c31_after_approve_the_same_password_logs_in(at_the_door):
    assert post(at_the_door.port, "/requests", {"approve": key(1)}, cookie=at_the_door.admin).status == 303
    assert login(at_the_door.port, WAITING, CHOSEN).status == 303


def test_rc38c_c31_the_login_pages_script_shows_the_waiting_line(monkeypatch):
    database = make_db()
    with serving(monkeypatch, database, Clock(NOW)) as server:
        FakeScrypt(monkeypatch)
        real = datetime.now(timezone.utc).replace(microsecond=0)
        add_waiting(database, WAITING, asked_at=real, password_hash=website_accounts.hash_password(CHOSEN))
        tab = LoginTab(server)
        try:
            tab.log_in({"email": WAITING, "password": CHOSEN})
            tab.wait(1000)
            (form,) = [f for f in tab.document.all("form") if f.attrs.get("action") == "/login"]
            assert [" ".join(p.text.split()) for p in form.all("p")] == [WAITING_LINE]
            # the harness leaves hidden elements out, so this says that the link stayed hidden
            assert [a for a in form.all("a") if a.attrs.get("href") == "/forgot"] == []
            assert tab.navigations == [] and tab.errors == []
        finally:
            tab.close()


# ---------------------------------------------------------------- criterion 32: older than 30 days, at the login


def test_rc38c_c32_a_request_a_minute_younger_than_30_days_is_still_waiting(at_the_door):
    add_waiting(
        at_the_door.db, "nearly@example.com", 4, asked_at=at_the_door.now - MONTH + 5 * MINUTE,
        password_hash=at_the_door.chosen,
    )
    assert_waiting(login(at_the_door.port, "nearly@example.com", CHOSEN))


def test_rc38c_c32_an_old_request_cannot_log_in_also_before_the_cleanup(at_the_door):
    answer = login(at_the_door.port, OLD, CHOSEN)
    assert answer.status == 401
    assert [r["email"] for r in requests_(at_the_door.db) if r["email"] == OLD] == [OLD]


# ---------------------------------------------------------------- criterion 33: the command


def add(monkeypatch, address, *extra, entries=(PASSWORD, PASSWORD)):
    return command(monkeypatch, ["add", address, *extra], list(entries))


@pytest.mark.parametrize("extra", [(), ("--admin",)])
@pytest.mark.parametrize("address, typed", [
    (WAITING, WAITING), (WAITING, " Waiting@Example.com "), (DECLINED, DECLINED), (OLD, OLD),
])
def test_rc38c_c33_the_commands_add_makes_the_account_and_deletes_the_request(
    at_the_door, monkeypatch, extra, address, typed,
):
    others = [r for r in requests_(at_the_door.db) if r["email"] != address]
    result = add(monkeypatch, typed, *extra)
    assert result.code == 0, result.text
    (made,) = accounts_of(at_the_door.db, address)
    assert made["is_admin"] == bool(extra)
    assert requests_(at_the_door.db) == others
    assert login(at_the_door.port, address, PASSWORD).status == 303
    if address == WAITING:
        assert login(at_the_door.port, address, CHOSEN).status == 401


def test_rc38c_c33_add_leaves_nothing_of_the_requests_password_hash_in_the_file(at_the_door, monkeypatch):
    # a hash of its own, because other rows of the fixture hold the chosen one too
    add_waiting(
        at_the_door.db, "own@example.com", 5, asked_at=at_the_door.now,
        password_hash="scrypt$16384$8$1$OwnSaltQ7w8e9$OwnDigestZ1x2c3v4b5n6m7",
    )
    digest = b"OwnDigestZ1x2c3v4b5n6m7"
    assert digest in at_the_door.db.read_bytes()
    assert add(monkeypatch, "own@example.com").code == 0
    assert digest not in at_the_door.db.read_bytes()


def test_rc38c_c33_add_ends_an_open_code_of_that_address_and_keeps_others(at_the_door, monkeypatch):
    add_code_row(at_the_door.db, 1, at_the_door.now, address=WAITING, purpose="create")
    add_code_row(at_the_door.db, 2, at_the_door.now, address=UNKNOWN, purpose="create")
    assert add(monkeypatch, WAITING).code == 0
    left = {c["email"]: c["code_hash"] is not None for c in codes(at_the_door.db)}
    assert left == {WAITING: False, UNKNOWN: True}


@pytest.mark.parametrize("entries", [(PASSWORD, NOT_CHOSEN), ("short", "short")])
def test_rc38c_c33_a_refused_add_keeps_the_request(at_the_door, monkeypatch, entries):
    before = users(at_the_door.db), requests_(at_the_door.db)
    assert add(monkeypatch, WAITING, entries=entries).code == 1
    assert (users(at_the_door.db), requests_(at_the_door.db)) == before


@pytest.mark.parametrize("when, table", [("DELETE", "website_requests"), ("INSERT", "website_users")])
def test_rc38c_c33_an_add_that_fails_half_way_changes_nothing_and_names_nobody(
    at_the_door, monkeypatch, when, table,
):
    execute(
        at_the_door.db,
        f"CREATE TRIGGER made_up BEFORE {when} ON {table} BEGIN SELECT RAISE(ABORT, 'trouble with {WAITING}'); END",
    )
    before = users(at_the_door.db), requests_(at_the_door.db)
    result = add(monkeypatch, WAITING)
    assert result.code == 1
    assert (users(at_the_door.db), requests_(at_the_door.db)) == before
    assert WAITING not in result.text


@pytest.mark.parametrize("name", ["password", "remove"])
def test_rc38c_c33_password_and_remove_know_no_account_for_a_request(at_the_door, monkeypatch, name):
    before = users(at_the_door.db), requests_(at_the_door.db)
    result = command(monkeypatch, [name, WAITING], [PASSWORD, PASSWORD])
    assert result.code == 1 and "there is no account with that email." in result.text
    assert (users(at_the_door.db), requests_(at_the_door.db)) == before


def test_rc38c_c33_after_add_an_old_tab_of_the_requests_page_gets_404(at_the_door, monkeypatch):
    assert add(monkeypatch, WAITING).code == 0
    before = users(at_the_door.db), requests_(at_the_door.db)
    for action in ("approve", "decline"):
        assert post(at_the_door.port, "/requests", {action: key(1)}, cookie=at_the_door.admin).status == 404
    assert (users(at_the_door.db), requests_(at_the_door.db)) == before
