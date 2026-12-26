"""The website's accounts (RC-37a): password hashes, checking a login, and the command that makes accounts.

Run on the Mac, from the main checkout:
    python src/website_accounts.py add <email> --admin    make an account without a limit; asks for the password twice
    python src/website_accounts.py add <email>            make a normal account, with a limit of clicks (RC-37c)
    python src/website_accounts.py password <email>       change its password, which also logs it out everywhere
    python src/website_accounts.py remove <email>         delete it

Everything about passwords is in this file, so that a login service can later replace check_login
while sessions and clicks keep pointing to website_users.id.
No email or password is ever printed or logged, also not in an error.
"""

import argparse
import datetime as dt
import getpass
import hashlib
import hmac
import re
import secrets
import sys
import threading
import warnings
from pathlib import Path

from dotenv import load_dotenv

import db
from watch.website import CLICK_LIMIT

# about 0.17 seconds and 128 MB a check: unnoticed once a month, slow for someone who guesses.
# they are written into each hash, so they can be raised later without breaking old passwords
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**17, 8, 1
SALT_BYTES = 16
KEY_BYTES = 32
PASSWORD_LENGTHS = (12, 200)
EMAIL_LENGTHS = (3, 254)  # the same as the CHECK in schema.sql

# what a code can be sent to (RC-38): the usual signs before the @, and a domain with a dot. no spaces, line
# breaks, commas, quotes, or angle brackets, so that it cannot add a header or a second receiver to an email
_ASKED_EMAIL = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")

# what check_login gives for the right password of a request that the admin has not decided yet (RC-38c)
WAITING = "waiting"

# one check at a time, so that many logins at once cannot fill the memory
_SCRYPT_LOCK = threading.Lock()

# what an unknown email is checked against, so that it takes as long as a wrong password
_NOBODY = f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${'00' * SALT_BYTES}${'00' * KEY_BYTES}"


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    with _SCRYPT_LOCK:
        # OpenSSL refuses more than 32 MB unless it is allowed here
        return hashlib.scrypt(
            password.encode("utf-8"), salt=salt, n=n, r=r, p=p, maxmem=256 * n * r, dklen=KEY_BYTES
        )


def hash_password(password: str) -> str:
    """scrypt$n$r$p$salt$key, with a new random salt."""
    salt = secrets.token_bytes(SALT_BYTES)
    key = _scrypt(password, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${key.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """Whether this password made this hash. A hash of another shape matches nothing."""
    # only reading the stored text may fail quietly. an error of scrypt itself, such as no memory, is not
    # a wrong password, so it goes on to the caller
    try:
        name, n, r, p, salt, key = stored.split("$")
        n, r, p, salt, key = int(n), int(r), int(p), bytes.fromhex(salt), bytes.fromhex(key)
    except ValueError:
        return False
    if name != "scrypt":
        return False
    # compare_digest takes the same time wherever the first difference is
    return hmac.compare_digest(_scrypt(password, salt, n, r, p), key)


def normal_email(email: str) -> str:
    """User@Example.com and user@example.com are one account."""
    return email.strip().lower()


def asked_email(text: str) -> str | None:
    """The lowercase address that somebody typed to get a code, or None when it is not accepted."""
    # checked before lower(), which turns some foreign letters, such as the Kelvin sign, into ASCII ones
    if len(text) > EMAIL_LENGTHS[1] or not _ASKED_EMAIL.fullmatch(text):
        return None
    return text.lower()


def code_hashes(token: str, code: str) -> tuple[str, str]:
    """
    (token_hash, code_hash), what the database stores of a code. A plain hash of 6 digits could be tried a
    million times in a second, so the key is the token, which only the browser that asked has.
    """
    key = token.encode("utf-8")
    return hashlib.sha256(key).hexdigest(), hmac.new(key, code.encode("utf-8"), "sha256").hexdigest()


def check_login(email: str, password: str) -> dict | str | None:
    """
    The account's id and the password_hash that was checked, WAITING, or None. It always reads both tables
    and runs one scrypt, so the time does not tell who has an account or a request. The hash is given back so
    that the session is only stored while it is still the account's: the password may change while scrypt runs.
    """
    address = normal_email(email)
    # the request first: if it is approved between the two reads, the account is found
    requested = db.get_website_request_password(address, dt.datetime.now(dt.timezone.utc))
    user = db.get_website_user(address)
    if user is not None:
        return user if verify_password(password, user["password_hash"]) else None
    correct = verify_password(password, _NOBODY if requested is None else requested)
    return WAITING if correct and requested is not None else None


# ---- The command -----------------------------------------------------------------------------------


class _Refused(Exception):
    """A reason to stop, in words that hold nothing private."""


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse's own message repeats the arguments, and one of them may be a password typed by mistake
        self.print_usage(sys.stderr)
        self.exit(2, "Error: wrong arguments. A password is never an argument; the command asks for it.\n")


def _new_password() -> str:
    """Ask twice, without showing the typing."""
    with warnings.catch_warnings():
        # getpass only warns when it cannot hide the typing, and then reads it in the open; stop instead
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            first = getpass.getpass("Password: ")
            second = getpass.getpass("Password again: ")
        except getpass.GetPassWarning:
            raise _Refused("this terminal cannot hide the typing, so nothing was changed.") from None
    if first != second:
        raise _Refused("the two passwords differ, so nothing was changed.")
    shortest, longest = PASSWORD_LENGTHS
    if not shortest <= len(first) <= longest:
        raise _Refused(f"a password has {shortest} to {longest} characters, so nothing was changed.")
    return first


def _run(args) -> str:
    """Do what was asked and return the line to print."""
    email = normal_email(args.email)
    shortest, longest = EMAIL_LENGTHS
    if not shortest <= len(email) <= longest:
        raise _Refused(f"an email has {shortest} to {longest} characters, so nothing was changed.")
    # catches a password typed where the email belongs, before anything is stored
    if "@" not in email:
        raise _Refused("an email has an @, so nothing was changed.")
    # asked before the password, so that nobody types one for nothing
    exists = db.get_website_user(email) is not None
    if args.command == "add":
        if exists:
            raise _Refused("there is already an account with that email.")
        db.add_website_user(
            email, hash_password(_new_password()), is_admin=args.admin, link_key=secrets.token_bytes(32),
            created_at=dt.datetime.now(dt.timezone.utc),
        )
        if args.admin:
            return "Added the admin account."
        return f"Added a normal account. It can have {CLICK_LIMIT} listings open at a time."
    unknown = "there is no account with that email."
    if not exists:
        raise _Refused(unknown)
    if args.command == "password":
        if not db.set_website_password(email, hash_password(_new_password())):
            raise _Refused(unknown)
        return "Changed the password. Every browser of this account is logged out."
    if not db.remove_website_user(email):
        raise _Refused(unknown)
    return "Removed the account."


def main(argv=None) -> int:
    parser = _Parser(description="Accounts of RainCheck's local website. The password is asked for, never given here.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, words in (("add", "make an account"), ("password", "change a password"), ("remove", "delete an account")):
        command = commands.add_parser(name, help=words)
        command.add_argument("email", help="the account's email")
        if name == "add":
            command.add_argument("--admin", action="store_true", help="an account without a limit")
    args = parser.parse_args(argv)

    # the same database as the server's, which may be set in .env
    load_dotenv(dotenv_path=Path(__file__).resolve().parent.parent / ".env", override=False)
    try:
        print(_run(args))
    except (_Refused, db.SchemaVersionError) as error:
        # both are written by us and name no email or password
        print(f"Error: {error}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("Error: stopped, so nothing was changed.", file=sys.stderr)
        return 1
    except Exception as error:
        # the class name only: a message can carry stored values
        print(f"Error: nothing was changed ({type(error).__name__}).", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
