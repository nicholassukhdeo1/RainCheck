"""RC-37a criteria 3 to 7: the account command and the passwords (docs/specs/RC-37-login-and-clicks.md).

Criteria 1, 2, and 8 are in test_rc37a_upgrade.py, and the server's criteria in test_rc37a_login.py.
The database is temporary, every address and password is made up, and nothing listens or connects.
"""
import logging
import os
import pty
import select
import subprocess
import sys
import time
from pathlib import Path

import pytest

from rc34b_helpers import make_db
from rc37a_helpers import (
    EMAIL, OTHER_EMAIL, OTHER_PASSWORD, PASSWORD, FakeScrypt, account_tables, add_admin, checked, command, error_lines,
    everything_stored, execute, query, sessions_of, user,
)

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "src" / "website_accounts.py"


@pytest.fixture
def database():
    return make_db()


@pytest.fixture
def scrypt(monkeypatch, database):
    return FakeScrypt(monkeypatch)


def assert_refused(result, database, before):
    """One `Error:` line, exit code 1, and nothing changed."""
    assert result.code == 1, result.text
    assert len(error_lines(result)) == 1, result.text
    assert "Traceback" not in result.text
    assert account_tables(database) == before


def assert_private(result, *values):
    for value in values:
        assert value not in result.text, "the command printed something private"


# ---------------------------------------------------------------- criterion 3


def test_rc37a_c03_add_admin_stores_the_email_a_scrypt_hash_and_an_admin(database, monkeypatch, caplog, capfd):
    caplog.set_level(logging.DEBUG)
    real = FakeScrypt(monkeypatch, real=True)

    result = command(monkeypatch, ["add", EMAIL, "--admin"], [PASSWORD, PASSWORD])

    assert result.code == 0, result.text
    assert len(result.asked) == 2, "the password is asked twice"
    (row,) = query(database, "SELECT * FROM website_users")
    assert row["email"] == EMAIL and row["is_admin"] == 1
    assert row["password_hash"].startswith("scrypt$")
    assert isinstance(row["link_key"], bytes) and len(row["link_key"]) == 32
    assert row["created_at"]
    captured = capfd.readouterr()
    for text in (result.text, caplog.text, captured.out, captured.err, everything_stored(database)):
        assert PASSWORD not in text
    assert PASSWORD.encode() not in database.read_bytes()
    assert_private(result, EMAIL, row["password_hash"])
    for settings in real.settings():
        assert (settings["n"], settings["r"], settings["p"], settings["salt_bytes"]) == (2**17, 8, 1, 16)
    assert real.calls


def test_rc37a_c03_the_stored_hash_accepts_its_password_and_no_other(database, scrypt, monkeypatch):
    import website_accounts

    add_admin(monkeypatch)
    stored = user(database)["password_hash"]
    assert website_accounts.verify_password(PASSWORD, stored) is True
    for wrong in (PASSWORD + " ", PASSWORD[:-1], PASSWORD.upper(), "", OTHER_PASSWORD):
        assert website_accounts.verify_password(wrong, stored) is False, repr(wrong)


def test_rc37a_c03_hash_password_salts_every_hash_and_uses_the_specs_settings(database, monkeypatch):
    import website_accounts

    real = FakeScrypt(monkeypatch, real=True)
    first, second = website_accounts.hash_password(PASSWORD), website_accounts.hash_password(PASSWORD)
    assert first != second and first.startswith("scrypt$") and PASSWORD not in first
    assert website_accounts.verify_password(PASSWORD, first)
    assert {(s["n"], s["r"], s["p"], s["salt_bytes"]) for s in real.settings()} == {(2**17, 8, 1, 16)}
    assert real.calls[0]["salt"] != real.calls[1]["salt"]


def test_rc37a_c03_check_login_gives_the_id_and_the_checked_hash_or_none(database, scrypt, monkeypatch):
    import website_accounts

    add_admin(monkeypatch)
    add_admin(monkeypatch, OTHER_EMAIL, OTHER_PASSWORD)
    assert website_accounts.check_login(EMAIL, PASSWORD) == checked(database)
    assert website_accounts.check_login(OTHER_EMAIL, OTHER_PASSWORD) == checked(database, OTHER_EMAIL)
    assert website_accounts.check_login("  User@Example.COM ", PASSWORD) == checked(database)
    assert website_accounts.check_login(EMAIL, OTHER_PASSWORD) is None
    assert website_accounts.check_login("nobody@example.com", PASSWORD) is None


@pytest.mark.parametrize("password", ["a" * 12, "b" * 200, "  made-up spaces  ", "パスワードは作り物ですよね123"],
                         ids=["12", "200", "spaces", "japanese"])
def test_rc37a_c03_a_password_of_12_to_200_characters_is_stored_as_typed(database, scrypt, monkeypatch, password):
    import website_accounts

    add_admin(monkeypatch, EMAIL, password)
    assert website_accounts.check_login(EMAIL, password) == checked(database)
    if password != password.strip():
        assert website_accounts.check_login(EMAIL, password.strip()) is None


def test_rc37a_c03_the_email_is_trimmed_and_stored_in_lowercase(database, scrypt, monkeypatch):
    add_admin(monkeypatch, "  User@Example.COM  ")
    assert [row["email"] for row in query(database, "SELECT email FROM website_users")] == [EMAIL]


def test_rc37a_c03_the_real_command_hides_what_is_typed_in_a_terminal(database):
    """The script itself in a pseudo-terminal, with real scrypt: the typing is not shown and the account is made."""
    pid, terminal = pty.fork()
    if pid == 0:  # pragma: no cover - the child becomes the command
        try:
            os.execv(sys.executable, [sys.executable, str(SCRIPT), "add", EMAIL, "--admin"])
        finally:
            os._exit(127)
    shown, answered, asked_since, deadline = b"", 0, False, time.monotonic() + 60
    try:
        while time.monotonic() < deadline:
            if not select.select([terminal], [], [], 0.5)[0]:
                # quiet after new output: the command waits at a prompt, with the echo already off
                if asked_since and answered < 2:
                    os.write(terminal, PASSWORD.encode() + b"\n")
                    answered, asked_since = answered + 1, False
                continue
            try:
                chunk = os.read(terminal, 4096)
            except OSError:
                break
            if not chunk:
                break
            shown += chunk
            asked_since = asked_since or bool(chunk.strip())
        else:
            os.kill(pid, 9)
    finally:
        _, status = os.waitpid(pid, 0)
        os.close(terminal)
    assert os.waitstatus_to_exitcode(status) == 0, shown.decode(errors="replace")
    assert answered == 2
    assert PASSWORD.encode() not in shown and EMAIL.encode() not in shown
    assert [row["email"] for row in query(database, "SELECT email FROM website_users")] == [EMAIL]


@pytest.mark.parametrize("error", [ValueError("made-up"), MemoryError()], ids=["ValueError", "MemoryError"])
def test_rc37a_c03_a_failed_scrypt_is_not_a_wrong_password(database, scrypt, monkeypatch, error):
    import website_accounts

    add_admin(monkeypatch)
    stored = user(database)["password_hash"]
    scrypt.error = error
    with pytest.raises(type(error)):
        website_accounts.verify_password(PASSWORD, stored)


@pytest.mark.parametrize(
    "stored",
    ["", "made-up", "scrypt$", "scrypt$16$8$1$00", "scrypt$16$8$1$00$00$00", "bcrypt$16$8$1$00$00",
     "scrypt$many$8$1$00$00", "scrypt$16$8$1$zz$00", "scrypt$16$8$1$00$zz"],
)
def test_rc37a_c03_a_stored_hash_of_another_shape_matches_nothing(database, scrypt, stored):
    import website_accounts

    assert website_accounts.verify_password(PASSWORD, stored) is False


# ---------------------------------------------------------------- criterion 4


def test_rc37a_c04_without_a_terminal_the_real_command_stops_instead_of_showing_the_password(database):
    """No controlling terminal, so getpass cannot hide the typing."""
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "add", EMAIL, "--admin"],
        input=f"{PASSWORD}\n{PASSWORD}\n", capture_output=True, text=True, timeout=60, start_new_session=True,
    )
    assert result.returncode == 1, result.stderr
    said = result.stdout + result.stderr
    assert len([line for line in said.splitlines() if line.startswith("Error:")]) == 1, said
    assert PASSWORD not in said and EMAIL not in said and "Traceback" not in said
    assert query(database, "SELECT * FROM website_users") == []


@pytest.mark.parametrize("subcommand", ["add", "password"])
def test_rc37a_c04_typing_that_cannot_be_hidden_changes_nothing(database, scrypt, monkeypatch, subcommand):
    if subcommand == "password":
        add_admin(monkeypatch)
    before = account_tables(database)
    argv = ["add", EMAIL, "--admin"] if subcommand == "add" else ["password", EMAIL]
    result = command(monkeypatch, argv, [OTHER_PASSWORD, OTHER_PASSWORD], cannot_hide=True)
    assert_refused(result, database, before)
    assert_private(result, EMAIL, OTHER_PASSWORD)


@pytest.mark.parametrize("subcommand", ["add", "password"])
@pytest.mark.parametrize(
    "entries",
    [(OTHER_PASSWORD, OTHER_PASSWORD + "x"), ("a" * 11, "a" * 11), ("b" * 201, "b" * 201), ("", "")],
    ids=["differ", "11", "201", "empty"],
)
def test_rc37a_c04_a_refused_password_changes_nothing(database, scrypt, monkeypatch, subcommand, entries):
    add_admin(monkeypatch, OTHER_EMAIL)
    if subcommand == "password":
        add_admin(monkeypatch)
    before = account_tables(database)
    argv = ["add", EMAIL, "--admin"] if subcommand == "add" else ["password", EMAIL]
    result = command(monkeypatch, argv, entries)
    assert_refused(result, database, before)
    assert_private(result, EMAIL, *(entry for entry in entries if entry))


@pytest.mark.parametrize(
    "extra", [["--password", PASSWORD], [PASSWORD], [f"--password={PASSWORD}"], ["-p", PASSWORD]],
    ids=["option", "argument", "equals", "short"],
)
@pytest.mark.parametrize("subcommand", ["add", "password"])
def test_rc37a_c04_the_command_has_no_argument_for_a_password(database, scrypt, monkeypatch, subcommand, extra):
    add_admin(monkeypatch, OTHER_EMAIL)
    if subcommand == "password":
        add_admin(monkeypatch, EMAIL, OTHER_PASSWORD)
    before = account_tables(database)
    argv = ["add", EMAIL, "--admin"] if subcommand == "add" else ["password", EMAIL]
    result = command(monkeypatch, argv + extra, [])
    assert result.code not in (0, None)
    assert result.asked == []
    assert account_tables(database) == before


def test_rc37a_c04_the_help_offers_no_password_option(database, monkeypatch):
    for subcommand in ("add", "password"):
        result = command(monkeypatch, [subcommand, "--help"])
        assert result.code == 0
        assert "email" in result.text.lower()
        assert "--password" not in result.text


# ---------------------------------------------------------------- criterion 5


@pytest.mark.parametrize("again", [EMAIL, "User@Example.com", "  USER@EXAMPLE.COM "], ids=["same", "case", "spaces"])
def test_rc37a_c05_adding_a_used_email_is_refused(database, scrypt, monkeypatch, again):
    add_admin(monkeypatch)
    before = account_tables(database)
    result = command(monkeypatch, ["add", again, "--admin"], [OTHER_PASSWORD, OTHER_PASSWORD])
    assert_refused(result, database, before)
    assert_private(result, EMAIL, again.strip(), OTHER_PASSWORD)


@pytest.mark.parametrize("subcommand", ["password", "remove"])
def test_rc37a_c05_changing_or_removing_an_unknown_email_is_refused(database, scrypt, monkeypatch, subcommand):
    add_admin(monkeypatch)
    before = account_tables(database)
    result = command(monkeypatch, [subcommand, OTHER_EMAIL], [OTHER_PASSWORD, OTHER_PASSWORD])
    assert_refused(result, database, before)
    assert_private(result, OTHER_EMAIL, OTHER_PASSWORD)


@pytest.mark.parametrize(
    "email", ["", "   ", "ab", "a" * 250 + "@example.com"], ids=["empty", "spaces", "2", "262"]
)
def test_rc37a_c05_an_email_that_cannot_be_stored_is_refused_without_a_traceback(database, scrypt, monkeypatch, email):
    before = account_tables(database)
    result = command(monkeypatch, ["add", email, "--admin"], [PASSWORD, PASSWORD])
    assert_refused(result, database, before)


@pytest.mark.parametrize("email", ["user.example.com", "madeupname", "  Made.Up.Name  "])
def test_rc37a_c05_add_refuses_an_email_without_an_at_before_asking_for_a_password(database, scrypt, monkeypatch, email):
    add_admin(monkeypatch, OTHER_EMAIL)
    before = account_tables(database)
    result = command(monkeypatch, ["add", email, "--admin"], [PASSWORD, PASSWORD])
    assert_refused(result, database, before)
    assert result.asked == []
    assert email.strip().lower() not in result.text.lower()


@pytest.mark.parametrize("subcommand", ["add", "password", "remove"])
def test_rc37a_c05_a_database_at_another_version_is_refused(database, scrypt, monkeypatch, subcommand):
    add_admin(monkeypatch, OTHER_EMAIL)
    execute(database, "PRAGMA user_version = 11")
    before = database.read_bytes()
    argv = {"add": ["add", EMAIL, "--admin"], "password": ["password", OTHER_EMAIL], "remove": ["remove", OTHER_EMAIL]}
    result = command(monkeypatch, argv[subcommand], [PASSWORD, PASSWORD])
    assert result.code == 1, result.text
    assert len(error_lines(result)) == 1, result.text
    assert database.read_bytes() == before
    assert_private(result, EMAIL, OTHER_EMAIL, PASSWORD)


def test_rc37a_c05_a_missing_database_is_refused_and_not_created(database, monkeypatch):
    database.unlink()
    result = command(monkeypatch, ["add", EMAIL, "--admin"], [PASSWORD, PASSWORD])
    assert result.code == 1, result.text
    assert len(error_lines(result)) == 1, result.text
    assert not database.exists()


def test_rc37a_c05_password_and_remove_find_the_account_whatever_the_case(database, scrypt, monkeypatch):
    import website_accounts

    add_admin(monkeypatch)
    changed = command(monkeypatch, ["password", " User@Example.com"], [OTHER_PASSWORD, OTHER_PASSWORD])
    assert changed.code == 0, changed.text
    assert len(changed.asked) == 2
    assert website_accounts.check_login(EMAIL, OTHER_PASSWORD) == checked(database)
    assert website_accounts.check_login(EMAIL, PASSWORD) is None
    assert_private(changed, EMAIL, OTHER_PASSWORD)

    removed = command(monkeypatch, ["remove", "USER@EXAMPLE.COM"])
    assert removed.code == 0, removed.text
    assert removed.asked == []
    assert query(database, "SELECT * FROM website_users") == []
    assert_private(removed, EMAIL)


# ---------------------------------------------------------------- criterion 6


def test_rc37a_c06_add_without_admin_is_refused_and_makes_no_account(database, scrypt, monkeypatch):
    add_admin(monkeypatch, OTHER_EMAIL)  # so the command exists and works
    before = account_tables(database)
    result = command(monkeypatch, ["add", EMAIL], [PASSWORD, PASSWORD])
    assert result.code not in (0, None), result.text
    assert result.text.strip(), "it says why"
    assert "Traceback" not in result.text
    assert account_tables(database) == before
    assert_private(result, EMAIL, PASSWORD)


# ---------------------------------------------------------------- criterion 7


def test_rc37a_c07_two_accounts_with_one_password_have_different_hashes_and_keys(database, scrypt, monkeypatch):
    add_admin(monkeypatch, EMAIL, PASSWORD)
    add_admin(monkeypatch, OTHER_EMAIL, PASSWORD)
    first, second = user(database, EMAIL), user(database, OTHER_EMAIL)
    assert first["password_hash"] != second["password_hash"]
    assert first["link_key"] != second["link_key"]
    assert len(first["link_key"]) == len(second["link_key"]) == 32
    assert first["link_key"] != bytes(32) and sessions_of(database) == []


def test_rc37a_c07_the_hash_checks_of_check_login_run_one_at_a_time(database, monkeypatch):
    import threading

    import website_accounts

    fake = FakeScrypt(monkeypatch, delay=0.02)
    add_admin(monkeypatch)
    fake.calls.clear()
    fake.most_at_once = 0
    threads = [threading.Thread(target=website_accounts.check_login, args=(EMAIL, "wrong-made-up-one"))
               for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert len(fake.calls) == 6
    assert fake.most_at_once == 1, "two checks ran at the same time, so many requests could fill the memory"
