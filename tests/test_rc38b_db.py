"""RC-38b criteria 16 to 18, 21, and 24: `db.finish_forgot`, and the command that ends open codes."""
import threading

import pytest

import db
from rc37a_helpers import account_tables, add_session, command, execute, sessions_of, user
from rc38_helpers import CODE, HOUR, MINUTE, NOW, SECOND, add_user_row, code_mac, sha256, token

ADDRESS = "asker@example.com"
OTHER = "somebody@example.com"
ADMIN = "boss@example.com"
NEW_HASH = "scrypt$made-up-new-hash"


@pytest.fixture
def accounts(temp_db):
    add_user_row(temp_db, ADDRESS)
    add_user_row(temp_db, OTHER)
    add_user_row(temp_db, ADMIN, is_admin=True)
    for number, address in enumerate((ADDRESS, ADDRESS, OTHER, ADMIN), start=1):
        add_session(temp_db, address, f"session{number}", NOW + HOUR)
    return temp_db


def add(number=1, *, email=ADDRESS, purpose="forgot"):
    assert db.add_website_code(sha256(token(number)), purpose, email, code_mac(token(number), CODE), NOW)


def finish(number=1, *, now=NOW, code=CODE):
    return db.finish_forgot(sha256(token(number)), code_mac(token(number), code), NEW_HASH, now)


def attempt(number=1, *, purpose="forgot", code=CODE):
    return db.try_website_code(sha256(token(number)), purpose, code_mac(token(number), code), NOW)


def test_rc38b_c16_it_stores_the_hash_and_logs_that_account_out_only(accounts):
    other, admin = user(accounts, OTHER), user(accounts, ADMIN)
    add()
    assert finish() == ADDRESS
    assert user(accounts, ADDRESS)["password_hash"] == NEW_HASH
    assert sessions_of(accounts, ADDRESS) == []
    assert len(sessions_of(accounts, OTHER)) == 1 and len(sessions_of(accounts, ADMIN)) == 1
    assert (user(accounts, OTHER), user(accounts, ADMIN)) == (other, admin)


def test_rc38b_c18_a_code_is_used_once(accounts):
    add()
    assert finish() == ADDRESS
    execute(accounts, "UPDATE website_users SET password_hash = 'kept' WHERE email = ?", (ADDRESS,))
    assert finish() is None
    assert attempt() == "over"
    assert user(accounts, ADDRESS)["password_hash"] == "kept"


def test_rc38b_c19_it_works_after_the_5th_try_was_the_right_one(accounts):
    add()
    assert [attempt(code="000111") for _ in range(4)] == ["wrong"] * 4
    assert attempt() == "right"
    assert finish() == ADDRESS


def test_rc38b_c16_it_ends_every_other_code_of_the_address_and_of_no_other(accounts):
    add(1)
    add(2)
    add(3, purpose="create")
    add(4, email=OTHER)
    assert finish(1) == ADDRESS
    assert attempt(2) == "over" and attempt(3, purpose="create") == "over"
    assert finish(2) is None
    assert attempt(4) == "right"


@pytest.mark.parametrize(
    "case", ["wrong-code", "unknown-token", "too-old", "an-hour-old", "another-purpose", "admin", "no-account"]
)
def test_rc38b_c18_a_code_that_is_over_changes_nothing(accounts, case):
    add(purpose="create" if case == "another-purpose" else "forgot",
        email={"admin": ADMIN, "no-account": "nobody@example.com"}.get(case, ADDRESS))
    before = account_tables(accounts)
    result = finish(
        9 if case == "unknown-token" else 1,
        now=NOW + {"too-old": 15 * MINUTE, "an-hour-old": HOUR}.get(case, 0 * MINUTE),
        code="000111" if case == "wrong-code" else CODE,
    )
    assert result is None
    assert account_tables(accounts) == before


def test_rc38b_c16_it_still_works_at_14_minutes_59_seconds(accounts):
    add()
    assert finish(now=NOW + 15 * MINUTE - SECOND) == ADDRESS


def test_rc38b_c18_of_twenty_uses_at_once_one_works(accounts):
    add()
    results, errors = [], []
    barrier = threading.Barrier(20)

    def use():
        try:
            barrier.wait(10)
            results.append(finish())
        except Exception as error:  # reported below
            errors.append(error)

    threads = [threading.Thread(target=use) for _ in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert errors == []
    assert results.count(ADDRESS) == 1 and results.count(None) == 19


def test_rc38b_c16_all_of_it_happens_or_none_of_it(accounts):
    add()
    execute(
        accounts,
        "CREATE TRIGGER no_logout BEFORE DELETE ON website_sessions BEGIN SELECT RAISE(ABORT, 'made up'); END",
    )
    before = account_tables(accounts)
    with pytest.raises(Exception):
        finish()
    assert account_tables(accounts) == before
    assert attempt() == "right", "the code was ended although nothing was changed"


# ---------------------------------------------------------------- criterion 24: the command


def open_codes(temp_db):
    add(1)
    add(2, purpose="create")
    add(3, email=OTHER)


@pytest.mark.parametrize(
    "argv, entries",
    [(["password", ADDRESS], ["another-made-up-passphrase"] * 2), (["remove", ADDRESS], [])],
    ids=["password", "remove"],
)
def test_rc38b_c24_the_commands_password_and_remove_end_every_open_code_of_the_address(
    accounts, monkeypatch, argv, entries
):
    open_codes(accounts)
    result = command(monkeypatch, argv, entries)
    assert result.code == 0, result.text
    assert attempt(1) == "over" and attempt(2, purpose="create") == "over"
    assert finish(1) is None
    assert attempt(3) == "right"


def test_rc38b_c24_the_command_that_changes_nothing_ends_no_code(accounts, monkeypatch):
    open_codes(accounts)
    assert command(monkeypatch, ["password", ADDRESS], ["a-made-up-passphrase", "a-different-one"]).code != 0
    assert attempt(1) == "right"
