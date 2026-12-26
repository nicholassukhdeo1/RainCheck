"""Shared helpers for the RC-38a tests, docs/specs/RC-38-create-account-and-forgot-password.md.

Shapes the spec leaves open, fixed here:

- The background sender takes its time only from two module-level functions of `website_mail`, so that no test waits:
  `website_mail.utc_now()` gives an aware UTC datetime, and `website_mail.wait(event, seconds) -> bool` is the only
  timed wait of the sender's thread, for the 30 seconds before the second try and for the hour between cleanups.
  It returns when `event` (a `threading.Event`) is set or `seconds` have passed, like `event.wait(seconds)`.
  `put` and `stop` set the event that the thread is waiting on.
  `stop` itself waits for the thread in real time, at most 5 seconds.
- `Mailer(log)` starts its thread itself; `log` is called with one text.
  The thread deletes what is too old when it starts.
- The server of `website_server.make_server` has `.mailer`, which `server_close()` stops.
- In piece a the sender can send one email: `put("forgot", email, code)` for an address with a normal account
  sends email 1, the code.
  The kinds are the two purposes of the table `website_codes`, `forgot` and `create`.
  What every other kind and account gets belongs to the later pieces.
- A code is over for the sender 15 minutes after `put`.
- With `to`, `send_email` sends from `raincheck <SENDER_EMAIL>`, because the spec wants that name and gives no other
  way to set it; without `to` the header `From` is the bare address, as today.
- The two hashes of a code come from `website_accounts.code_hashes(token, code) -> (token_hash, code_hash)`:
  the SHA-256 of the token's text and HMAC-SHA256 with the token's text as the key and the code's text as the
  message, both as 64 hex digits.
  `token` is the value of the code cookie, and `code` is the 6 digits without a space.
- A refused `db.add_website_code` changes nothing, also not the earlier code of the same browser.
- The cleanup is `db.clean_website_accounts`, looked up on the module when it runs.
  `rc34b_helpers.serving` replaces it with nothing unless `cleanup=True`, so that older tests that break the
  database do not race with the thread for the log.

Shapes of RC-38b (forgot password), also fixed here:

- The fields of the form that posts to `/forgot` are `email`; those of `/forgot/code` are `code`, `password`, and
  `password_again`.
- A GET of `/forgot`, `/forgot/code`, or `/forgot/done` shows its page to everybody, with or without a code cookie.
- The request hands the email over through the server's `.mailer.put`, which it reads for each request, and the code
  is `secrets.randbelow(10**6)`, called through the module `secrets`.
- What `put` is called with for email 6 is open: the tests see only the email.
- The log lines are `code asked` for an ask that was stored, `code refused` for one that a limit refused,
  `code wrong` for a wrong code, and `password changed`.

Shapes of RC-38c (the admin's page), also fixed here:

- `db.get_website_requests(now)` gives the waiting requests as a list; the tests only count it.
- A request is over at exactly 30 days, as `clean_website_accounts` deletes it then.
- The date after `asked` is the day of `asked_at`; the tests use times at which every time zone near UTC has the
  same day.
- The waiting line is the text of a link to `/requests`: `1 request`, `2 requests`, `3 requests`.
- A value that is not 32 hex digits gets 400 or 404, and decides nothing.
- `check_login` takes no time, so the tests of a request's age at the login use rows relative to the real time,
  a minute away from the 30 days.

Shapes of RC-38d (create account), also fixed here:

- The forms of `/create` and `/create/code` have the field names of `forgot password`.
- A request older than 30 days, waiting or declined, that was not cleaned up yet counts as not there: at exactly
  30 days from the decline a code is sent again, and proving the address makes a new request.
- Whether a second proof of a waiting address keeps its reference is open.
- The log line `account asked` is written for a new request; whether also for a replaced one is open.
- The d tests run the server's clock and the sender's at the real time of the run, because `check_login` takes none.
"""
import email
import email.policy
import hashlib
import hmac
import re
import smtplib
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone

from rc37a_helpers import cookies_set, execute, post, query

SENDER = "sender@example.com"
RECEIVER = "receiver@example.com"
APP_PASSWORD = "made-up-app-password"
ADDRESS = "asker@example.com"
CODE = "483920"
NOW = datetime(2026, 11, 28, 12, 0, 0, tzinfo=timezone.utc)
SECOND = timedelta(seconds=1)
MINUTE = timedelta(minutes=1)
HOUR = timedelta(hours=1)
DAY = timedelta(days=1)


def stamp(moment):
    return moment.isoformat(timespec="seconds")


def token(number=1):
    """A made-up value of the code cookie, of the length that 32 random bytes give."""
    return f"madeUpCodeToken{number:04d}".ljust(43, "x")


def sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def code_mac(token_text, code):
    return hmac.new(token_text.encode("utf-8"), code.encode("utf-8"), "sha256").hexdigest()


def eventually(condition, seconds=5.0, what="the expected thing"):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, f"{what} did not happen within {seconds} seconds"
        time.sleep(0.005)


# ---------------------------------------------------------------- the fake clock and wait


class FakeTime:
    """The sender's clock and its wait: time passes only when a test says so."""

    def __init__(self, now=NOW):
        self.now = now
        self.waiting = None  # the seconds of the wait that the sender is in

    def utc_now(self):
        return self.now

    def wait(self, event, seconds=None):
        end = None if seconds is None else self.now + timedelta(seconds=seconds)
        self.waiting = seconds
        try:
            while not event.is_set():
                if end is not None and self.now >= end:
                    return False
                time.sleep(0.002)
            return True
        finally:
            self.waiting = None

    def forward(self, **step):
        self.now += timedelta(**step)

    def install(self, monkeypatch):
        import website_mail

        monkeypatch.setattr(website_mail, "utc_now", self.utc_now)
        monkeypatch.setattr(website_mail, "wait", self.wait)
        return self

    def until_second_try_is_awaited(self):
        eventually(lambda: self.waiting is not None and self.waiting <= 30, what="the wait before the second try")


# ---------------------------------------------------------------- the fake Gmail


class Message:
    """One email that smtplib was asked to send."""

    def __init__(self, sender, receivers, text):
        self.sender = sender
        self.receivers = [receivers] if isinstance(receivers, str) else list(receivers)
        self.parsed = email.message_from_string(text, policy=email.policy.default)

    def header(self, name):
        return str(self.parsed.get(name, ""))

    def part(self, kind):
        (found,) = [part for part in self.parsed.walk() if part.get_content_type() == f"text/{kind}"]
        return found.get_content()

    @property
    def words(self):
        return " ".join(self.part("plain").split())

    @property
    def html_words(self):
        return " ".join(re.sub(r"<[^>]*>", " ", self.part("html")).split())


class FakeGmail:
    """
    Stands for smtplib.SMTP: records every attempt, and fails or hangs when told to.

    `failures` is how many of the next attempts fail; each error's text holds the address and the whole email,
    as a real one can hold the address, so that a test sees whether it reaches a log.
    `hang()` makes every later attempt wait until `release()`.
    """

    def __init__(self, monkeypatch):
        self.attempts, self.delivered, self.servers = [], [], []
        self.failures = 0
        self._go = threading.Event()
        self._go.set()
        fake = self

        class SMTP:
            def __init__(self, host, port, *args, **kwargs):
                fake.servers.append((host, port, kwargs.get("timeout")))
                self.esmtp_features = {}

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def starttls(self):
                pass

            def ehlo(self):
                pass

            def login(self, user, password):
                pass

            def sendmail(self, sender, receivers, text):
                message = Message(sender, receivers, text)
                fake.attempts.append(message)
                fake._go.wait(30)
                if fake.failures:
                    fake.failures -= 1
                    raise smtplib.SMTPRecipientsRefused({r: (550, text.encode()) for r in message.receivers})
                fake.delivered.append(message)

        monkeypatch.setattr(smtplib, "SMTP", SMTP)

    def hang(self):
        self._go.clear()

    def release(self):
        self._go.set()


def code_in(message):
    """The 6 digits that the recorded email 1 shows as `123 456`."""
    found = re.search(r"your code is (\d{3}) (\d{3})\.", message.words)
    assert found, f"no code in {message.words!r}"
    return found[1] + found[2]


def allow_email(monkeypatch, *, receiver=RECEIVER):
    monkeypatch.delenv("RAINCHECK_DRY_RUN", raising=False)
    monkeypatch.setenv("SENDER_EMAIL", SENDER)
    monkeypatch.setenv("SENDER_PASSWORD", APP_PASSWORD)
    if receiver is not None:
        monkeypatch.setenv("RECEIVER_EMAIL", receiver)


# ---------------------------------------------------------------- the two new tables


def add_user_row(path, address=ADDRESS, *, is_admin=False):
    conn = sqlite3.connect(path, timeout=5)
    try:
        with conn:
            conn.execute(
                "INSERT INTO website_users (email, password_hash, is_admin, link_key, created_at) VALUES (?,?,?,?,?)",
                (address, "scrypt$made-up", int(is_admin), bytes(32), stamp(NOW)),
            )
    finally:
        conn.close()


def add_code_row(path, number, asked_at, *, address=ADDRESS, purpose="forgot"):
    conn = sqlite3.connect(path, timeout=5)
    try:
        with conn:
            conn.execute(
                "INSERT INTO website_codes (token_hash, purpose, email, code_hash, asked_at) VALUES (?,?,?,?,?)",
                (sha256(token(number)), purpose, address, code_mac(token(number), CODE), stamp(asked_at)),
            )
    finally:
        conn.close()


def add_request_row(path, address, asked_at, *, declined_at=None, number=1):
    conn = sqlite3.connect(path, timeout=5)
    try:
        with conn:
            conn.execute(
                "INSERT INTO website_requests (request_key, email, password_hash, asked_at, declined_at) "
                "VALUES (?,?,?,?,?)",
                (f"{number:032x}", address, None if declined_at else "scrypt$made-up", stamp(asked_at),
                 None if declined_at is None else stamp(declined_at)),
            )
    finally:
        conn.close()


def codes(path):
    return query(path, "SELECT * FROM website_codes ORDER BY token_hash")


def requests_(path):
    return query(path, "SELECT * FROM website_requests ORDER BY email")


# ---------------------------------------------------------------- the forgot password flow (RC-38b)

CODE_COOKIE = "raincheck_code"
NEW_PASSWORD = "a-new-made-up-passphrase"
ASKED_LINE = "look in your email for a code. it works for 15 minutes."
BAD_ADDRESS_LINE = "that is not an email address."
TOO_MANY_CODES_LINE = "too many codes. try again tomorrow."
NO_EMAILS_LINE = "emails cannot be sent right now. try later."
DIFFER_LINE = "the two passwords differ."
LENGTH_LINE = "a password has 12 to 200 characters."
WRONG_CODE_LINE = "wrong code."
OVER_LINE = "this code is over. ask for a new one."
CHANGED_LINE = "password changed. log in."


def code_cookie(value):
    return [("Cookie", f"{CODE_COOKIE}={value}")]


def ask_code(port, address, *, earlier=None, **options):
    """Press `send code` on `/forgot`; `earlier` is the code cookie that the browser already has."""
    headers = [] if earlier is None else code_cookie(earlier)
    return post(port, "/forgot", {"email": address}, headers=headers, **options)


def cookie_of(answer):
    """The code cookie's value of an ask that worked."""
    assert (answer.status, answer.header("location")) == (303, "/forgot/code"), answer.status
    (cookie,) = cookies_set(answer)
    name, _, value = cookie.split(";")[0].partition("=")
    assert name == CODE_COOKIE
    return value


def send_code(port, value, code, password=NEW_PASSWORD, again=None, **options):
    """Press `change password` on `/forgot/code`, in the browser with this code cookie (None for none)."""
    fields = {"code": code, "password": password, "password_again": password if again is None else again}
    headers = [] if value is None else code_cookie(value)
    return post(port, "/forgot/code", fields, headers=headers, **options)


def emails_to(gmail, address, subject=None):
    return [
        message for message in list(gmail.delivered)
        if message.receivers == [address] and subject in (None, message.header("Subject"))
    ]


def ask_and_read(port, gmail, address, *, earlier=None):
    """(code cookie, code) of a whole ask: the page, then the code from the email."""
    before = len(emails_to(gmail, address, "your raincheck code"))
    value = cookie_of(ask_code(port, address, earlier=earlier))
    eventually(lambda: len(emails_to(gmail, address, "your raincheck code")) > before, what="the email with the code")
    return value, code_in(emails_to(gmail, address, "your raincheck code")[-1])


def another_code(code):
    """Six digits that are not this code."""
    return f"{(int(code) + 1) % 10**6:06d}"


# ---------------------------------------------------------------- the admin's page (RC-38c)

GONE_REQUEST_LINE = "this request is no longer here."
NOBODY_LINE = "nobody is waiting."
WAITING_LINE = "your account is waiting for approval."
APPROVED_SUBJECT = "your raincheck account is approved"
APPROVED_WORDS = "your account is approved. you can log in now."
DECLINED_SUBJECT = "your raincheck request"
DECLINED_WORDS = "your request for a raincheck account was declined."
MONTH = timedelta(days=30)


def key(number):
    """A made-up reference of a request: 32 hex digits, in no order that follows the number."""
    return hashlib.sha256(f"made-up request {number}".encode()).hexdigest()[:32]


def add_waiting(path, address, number=1, *, asked_at=NOW, password_hash="scrypt$made-up"):
    execute(
        path,
        "INSERT INTO website_requests (request_key, email, password_hash, asked_at, declined_at) VALUES (?,?,?,?,NULL)",
        (key(number), address, password_hash, stamp(asked_at)),
    )
    return key(number)


def add_declined(path, address, number=1, *, asked_at=NOW, declined_at=NOW):
    execute(
        path,
        "INSERT INTO website_requests (request_key, email, password_hash, asked_at, declined_at) VALUES (?,?,NULL,?,?)",
        (key(number), address, stamp(asked_at), stamp(declined_at)),
    )
    return key(number)


def decide(port, action, value, *, cookie, **options):
    """Press `approve` or `decline` on `/requests`."""
    return post(port, "/requests", {action: value}, cookie=cookie, **options)


def users(path):
    return query(path, "SELECT * FROM website_users ORDER BY email")


def accounts_of(path, address):
    return query(path, "SELECT * FROM website_users WHERE email = ?", (address,))


def in_order(node):
    """Every visible string and every button below this node, in the order of the page."""
    for child in node.children:
        if isinstance(child, str):
            if child.strip():
                yield " ".join(child.split())
        elif child.tag == "button":
            yield child
        elif child.tag not in ("script", "style", "title"):
            yield from in_order(child)


def ancestors(node):
    while node is not None:
        yield node
        node = node.parent


def form_of(document, button):
    """The form that a press of this button sends."""
    wanted = button.attrs.get("form")
    if wanted is not None:
        (form,) = [f for f in document.all("form") if f.attrs.get("id") == wanted]
        return form
    (form,) = [n for n in ancestors(button) if n.tag == "form"]
    return form


def sent_by(document, button):
    """(method, action, the fields) of a press of this button, as a browser sends them."""
    form = form_of(document, button)
    fields = []
    for node in document.all():
        if node.tag not in ("input", "select", "textarea", "button") or form_of_or_none(document, node) is not form:
            continue
        if node.tag == "button" and node is not button:
            continue
        if node.attrs.get("name") is not None and "disabled" not in node.attrs:
            fields.append((node.attrs["name"], node.attrs.get("value", "")))
    assert button.attrs.get("type", "submit") == "submit", "the button does not send its form"
    method = button.attrs.get("formmethod", form.attrs.get("method", "get")).lower()
    return method, button.attrs.get("formaction", form.attrs.get("action")), fields


def form_of_or_none(document, node):
    if "form" in node.attrs:
        return next((f for f in document.all("form") if f.attrs.get("id") == node.attrs["form"]), None)
    return next((n for n in ancestors(node) if n.tag == "form"), None)


def declarations_for(css_rules_of_page, node):
    """The declarations of every plain rule (tags, classes, ids, descendants) that matches this node."""
    def fits(part, candidate):
        found = re.fullmatch(r"([a-z0-9]*)((?:[.#][\w-]+)*)", part)
        if not found:
            return False
        tag, rest = found.groups()
        if tag and candidate.tag != tag:
            return False
        for kind, name in re.findall(r"([.#])([\w-]+)", rest):
            if kind == "#" and candidate.attrs.get("id") != name:
                return False
            if kind == "." and name not in candidate.attrs.get("class", "").split():
                return False
        return True

    matched = set()
    for selectors, declarations in css_rules_of_page.items():
        for selector in selectors.split(","):
            parts = selector.split()
            if not parts or not fits(parts[-1], node):
                continue
            above, left = list(ancestors(node.parent)), parts[:-1]
            for candidate in above:
                if left and fits(left[-1], candidate):
                    left = left[:-1]
            if not left:
                matched |= set(declarations)
    return matched


# ---------------------------------------------------------------- create account (RC-38d)

DONE_LINE = "your request is waiting for approval. you get an email with the answer."
CODE_SUBJECT = "your raincheck code"
HAS_ACCOUNT_SUBJECT = "your raincheck account"
HAS_ACCOUNT_SENTENCES = (
    "somebody asked for an account with this address, but it already has one. log in, or use forgot password "
    "after a wrong password.",
    "if it was not you, ignore this email.",
)
ASKS_SUBJECT = "raincheck: somebody asks for an account"


def asks_words(address):
    return f"{address} asks for an account. approve or decline on the mac: http://127.0.0.1:8734/requests"


def ask_create(port, address, *, earlier=None, **options):
    """Press `send code` on `/create`."""
    headers = [] if earlier is None else code_cookie(earlier)
    return post(port, "/create", {"email": address}, headers=headers, **options)


def create_cookie_of(answer):
    assert (answer.status, answer.header("location")) == (303, "/create/code"), answer.status
    (cookie,) = cookies_set(answer)
    name, _, value = cookie.split(";")[0].partition("=")
    assert name == CODE_COOKIE
    return value


def send_create(port, value, code, password=NEW_PASSWORD, again=None, *, extra=None, **options):
    """Press `create account` on `/create/code`."""
    fields = {"code": code, "password": password, "password_again": password if again is None else again}
    fields.update(extra or {})
    headers = [] if value is None else code_cookie(value)
    return post(port, "/create/code", fields, headers=headers, **options)


def ask_create_and_read(port, gmail, address, *, earlier=None):
    """(code cookie, code) of a whole ask on `/create`, for an address that gets a code."""
    before = len(emails_to(gmail, address, CODE_SUBJECT))
    value = create_cookie_of(ask_create(port, address, earlier=earlier))
    eventually(lambda: len(emails_to(gmail, address, CODE_SUBJECT)) > before, what="the email with the code")
    return value, code_in(emails_to(gmail, address, CODE_SUBJECT)[-1])
