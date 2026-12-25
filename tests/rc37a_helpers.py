"""Shared helpers for the RC-37a (accounts, login, sessions) tests, docs/specs/RC-37-login-and-clicks.md.

Shapes the spec leaves open, fixed here:

- The database stores the SHA-256 of the token's text as 64 hex digits.
- The login form sends the fields `email` and `password` to `/login`; `log out` is a form that posts to `/logout`.
- `db.add_website_session` and `db.get_session_user` take aware UTC datetimes, and the database stores them as
  `isoformat(timespec="seconds")`, like its other times.
- `check_login` gives `{"id": ..., "password_hash": ...}` or None, and `db.add_website_session` takes that hash
  as `password_hash=` and gives False when the account no longer has it (decided after the code review).
- The server writes the log lines `login ok`, `login wrong`, and `login refused` exactly.
- Accounts are made only through the command (`website_accounts.main`), because the arguments of
  `db.add_website_user` are not fixed.
- The password prompt is `getpass.getpass`, and a terminal that cannot hide the typing shows as its
  `GetPassWarning`.
"""
import contextlib
import getpass
import hashlib
import io
import socket
import sqlite3
import sys
import threading
import time
from datetime import timedelta
from types import SimpleNamespace
from urllib.parse import urlencode

from rc34b_helpers import _REAL_CONNECT, HOST, ask

ORIGIN = f"http://{HOST}"
FORM = "application/x-www-form-urlencoded"
EMAIL = "user@example.com"
OTHER_EMAIL = "other@example.com"
PASSWORD = "made-up-Passw0rd-for-tests"
OTHER_PASSWORD = "another-made-up-passphrase"
WRONG = "not-the-made-up-password"
WRONG_LINE = "wrong email or password"
TOO_MANY_LINE = "too many tries. wait 15 minutes."
THIRTY_DAYS = timedelta(days=30)


def stamp(moment):
    return moment.isoformat(timespec="seconds")


def token_hash(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- the database


def query(path, sql, params=()):
    conn = sqlite3.connect(path, timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in conn.execute(sql, params)]
    finally:
        conn.close()


def execute(path, sql, params=()):
    conn = sqlite3.connect(path, timeout=5)
    try:
        with conn:
            conn.execute(sql, params)
    finally:
        conn.close()


def user(path, email=EMAIL):
    (found,) = query(path, "SELECT * FROM website_users WHERE email = ?", (email,))
    return found


def checked(path, email=EMAIL):
    """What check_login gives for a correct login."""
    found = user(path, email)
    return {"id": found["id"], "password_hash": found["password_hash"]}


def sessions_of(path, email=EMAIL):
    return query(
        path,
        "SELECT s.* FROM website_sessions s JOIN website_users u ON u.id = s.user_id WHERE u.email = ? "
        "ORDER BY s.token_hash",
        (email,),
    )


def add_session(path, email, token, expires_at):
    execute(
        path,
        "INSERT INTO website_sessions (token_hash, user_id, expires_at) VALUES (?,?,?)",
        (token_hash(token), user(path, email)["id"], stamp(expires_at)),
    )


def account_tables(path):
    return {
        table: query(path, f"SELECT * FROM {table} ORDER BY 1, 2")
        for table in ("website_users", "website_sessions", "website_clicks")
    }


def everything_stored(path):
    """Every row of every table as one text, to look for what must not be stored."""
    names = [row["name"] for row in query(path, "SELECT name FROM sqlite_master WHERE type = 'table'")]
    return "".join(repr(query(path, f'SELECT * FROM "{name}"')) for name in names)


# ---------------------------------------------------------------- scrypt


class FakeScrypt:
    """
    Stands for hashlib.scrypt: records how it was asked, and does the real work with a tiny n, so that a test
    does not wait 0.17 seconds for each password. `real=True` keeps the asked settings.
    """

    def __init__(self, monkeypatch, *, real=False, delay=0.0):
        self.calls, self.real, self.delay = [], real, delay
        self.during = None  # called once, while the next check runs
        self.error = None  # raised instead of doing the work
        self.active = self.most_at_once = 0
        self._lock = threading.Lock()
        self._scrypt = hashlib.scrypt
        monkeypatch.setattr(hashlib, "scrypt", self)
        import website_accounts

        if hasattr(website_accounts, "scrypt"):  # imported by name
            monkeypatch.setattr(website_accounts, "scrypt", self)

    def __call__(self, password, **settings):
        with self._lock:
            self.calls.append({"password": bytes(password), **settings})
            self.active += 1
            self.most_at_once = max(self.most_at_once, self.active)
        try:
            during, self.during = self.during, None
            if during:
                during()
            if self.error:
                raise self.error
            if self.delay:
                time.sleep(self.delay)  # widens the moment in which two checks could overlap
            return self._scrypt(password, **(settings if self.real else {**settings, "n": 16}))
        finally:
            with self._lock:
                self.active -= 1

    def settings(self):
        """Each call's settings without the password and the salt's value."""
        return [
            {**{k: v for k, v in call.items() if k not in ("password", "salt")}, "salt_bytes": len(call["salt"])}
            for call in self.calls
        ]


# ---------------------------------------------------------------- the command


class _Terminal(io.StringIO):
    def isatty(self):
        return True


def command(monkeypatch, argv, entries=(), *, cannot_hide=False):
    """Run website_accounts.main with these answers to the password prompts."""
    import warnings

    import website_accounts

    remaining, asked = list(entries), []

    def prompt(text="Password: ", stream=None):
        asked.append(text)
        if cannot_hide:  # what getpass does before it reads with the typing shown
            warnings.warn("Can not control echo on the terminal.", getpass.GetPassWarning, stacklevel=2)
        assert remaining, "the command asked for more passwords than the test typed"
        return remaining.pop(0)

    out, err = io.StringIO(), io.StringIO()
    with monkeypatch.context() as patch:
        patch.setattr(getpass, "getpass", prompt)
        if callable(getattr(website_accounts, "getpass", None)):  # imported by name
            patch.setattr(website_accounts, "getpass", prompt)
        patch.setattr(sys, "stdin", _Terminal())
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), warnings.catch_warnings():
            warnings.simplefilter("default")  # as in a real run: a warning is shown and the program goes on
            try:
                code = website_accounts.main(list(argv))
            except SystemExit as stop:
                code = stop.code
    return SimpleNamespace(code=code, out=out.getvalue(), err=err.getvalue(), text=out.getvalue() + err.getvalue(),
                           asked=asked)


def add_admin(monkeypatch, email=EMAIL, password=PASSWORD):
    result = command(monkeypatch, ["add", email, "--admin"], [password, password])
    assert result.code == 0, result.text
    return result


def error_lines(result):
    return [line for line in result.text.splitlines() if line.startswith("Error:")]


# ---------------------------------------------------------------- the forms


def post(port, path, body=b"", *, origin=ORIGIN, content_type=FORM, cookie=None, headers=(), **options):
    """A POST as a browser sends a form; without a session unless `cookie` is given."""
    if isinstance(body, dict):
        body = urlencode(body)
    if isinstance(body, str):
        body = body.encode("utf-8")
    sent = list(headers)
    if origin is not None:
        sent.append(("Origin", origin))
    if content_type is not None:
        sent.append(("Content-Type", content_type))
    return ask(port, path, method="POST", headers=sent, cookie=cookie, body=body, **options)


def raw_post(port, path, body, *, length):
    """The connected socket of a POST that claims `length` bytes and has sent only `body` of them."""
    head = "\r\n".join([
        f"POST {path} HTTP/1.1", f"Host: {HOST}", f"Origin: {ORIGIN}", f"Content-Type: {FORM}",
        f"Content-Length: {length}", "Connection: close", "", "",
    ])
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.settimeout(10)
        _REAL_CONNECT(sock, ("127.0.0.1", port))
        sock.sendall(head.encode("ascii") + body)
    except BaseException:
        sock.close()
        raise
    return sock


def read_to_end(sock):
    received = b""
    while True:
        part = sock.recv(4096)
        if not part:
            return received
        received += part


def login(port, email=EMAIL, password=PASSWORD, **options):
    return post(port, "/login", {"email": email, "password": password}, **options)


def cookies_set(answer):
    return [value for name, value in answer.pairs if name == "set-cookie"]


def token_of(answer):
    assert answer.status == 303, f"the login answered {answer.status}"
    (cookie,) = cookies_set(answer)
    name, _, value = cookie.split(";")[0].partition("=")
    assert name == "raincheck_session"
    return value


def logged_in(served, monkeypatch, email=EMAIL, password=PASSWORD):
    """The token of a new session of an account that exists."""
    return token_of(login(served.port, email, password))


def redirects_home(answer):
    assert (answer.status, answer.header("location")) == (303, "/"), (answer.status, answer.header("location"))


def works(served, token):
    """Whether this token still shows the listings."""
    status = served.get("/status", cookie=token).status
    assert status in (200, 401), status
    return status == 200


# ---------------------------------------------------------------- the page


def is_login_page(answer):
    names = {node.attrs.get("name") for node in answer.document.all("input")}
    return {"email", "password"} <= names
