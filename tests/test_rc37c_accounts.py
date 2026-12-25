"""
RC-37c1: the command makes normal accounts. docs/specs/RC-37-login-and-clicks.md, criteria 6, 7, and 13.

Every account here is made up.
"""
from datetime import timedelta

from rc34b_helpers import NOW, served  # noqa: F401  (served is a fixture)
from rc37a_helpers import (
    EMAIL, OTHER_EMAIL, OTHER_PASSWORD, PASSWORD, FakeScrypt, add_admin, command, login, query, token_of,
)
from rc37c_helpers import Thing, add_click, buttons, clicks, entry, open_, put


def add_normal(monkeypatch, email=EMAIL, password=PASSWORD):
    result = command(monkeypatch, ["add", email], [password, password])
    assert result.code == 0, result.text
    assert password not in result.text
    return result


def account(database, email):
    (found,) = query(database, "SELECT * FROM website_users WHERE email = ?", (email,))
    return found


def test_rc37c_c6_add_without_admin_makes_a_normal_account(served, monkeypatch):
    FakeScrypt(monkeypatch)
    add_normal(monkeypatch)
    add_normal(monkeypatch, OTHER_EMAIL, OTHER_PASSWORD)
    add_admin(monkeypatch, "boss@example.com")
    one, two = account(served.db, EMAIL), account(served.db, OTHER_EMAIL)
    assert one["is_admin"] == two["is_admin"] == 0 and account(served.db, "boss@example.com")["is_admin"] == 1
    assert one["password_hash"].startswith("scrypt$") and PASSWORD not in one["password_hash"]
    assert len(one["link_key"]) == 32 and one["link_key"] != two["link_key"]


def test_rc37c_c6_a_normal_account_logs_in_and_is_limited(served, monkeypatch):
    FakeScrypt(monkeypatch)
    add_normal(monkeypatch)
    listed = [Thing(number) for number in range(1, 5)]
    put(served, *listed)
    answer = login(served.port)
    assert answer.status == 303
    token = token_of(answer)
    page = served.get("/", cookie=token)
    assert "/jp/auction/" not in page.text and "/seller/" not in page.text
    references = [buttons(entry(page.document, thing), "photo")[0].attrs["value"] for thing in listed]
    assert [open_(served.port, "photo", ref, token).status for ref in references] == [303, 303, 303, 403]


def test_rc37c_c13_a_new_password_keeps_the_clicks_and_removing_takes_them(served, monkeypatch):
    FakeScrypt(monkeypatch)
    add_normal(monkeypatch)
    add_normal(monkeypatch, OTHER_EMAIL, OTHER_PASSWORD)
    mine, theirs = account(served.db, EMAIL)["id"], account(served.db, OTHER_EMAIL)["id"]
    for user_id in (mine, theirs):
        add_click(served.db, user_id, "madeUpA1", NOW + timedelta(days=1))
    token = token_of(login(served.port))
    result = command(monkeypatch, ["password", EMAIL], [OTHER_PASSWORD, OTHER_PASSWORD])
    assert result.code == 0, result.text
    assert served.get("/status", cookie=token).status == 401
    assert set(clicks(served.db)) == {(mine, "madeUpA1"), (theirs, "madeUpA1")}
    result = command(monkeypatch, ["remove", EMAIL], [])
    assert result.code == 0, result.text
    assert set(clicks(served.db)) == {(theirs, "madeUpA1")}
    assert account(served.db, OTHER_EMAIL)["id"] == theirs
