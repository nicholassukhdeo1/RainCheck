"""The local website (RC-34b): serves the page of everything still open, and of what sold, on this Mac only.

launchd keeps it running (the second agent, com.raincheck.website).
Every page needs a login (RC-37a), except the login page and the pages of `create account` and
`forgot password` (RC-38).
The server writes only the sessions of logins, the clicks that normal users spend (RC-37c), the codes of the
emails, new passwords, requests for an account, and the admin's answers to them at /requests (RC-38c);
a GET writes nothing.
A background thread (website_mail) sends the website's emails, and every hour deletes old codes and requests (RC-38).
An account is made by approving a request at /requests, or with website_accounts.py.
Opening the page of open listings asks it to update the prices (RC-34c): it runs watch_run.py as a child process, which does the writing.
After a pull changes a Python file under src/ it waits for a running update and exits, and launchd starts the new code.

Commands:
    python src/website_server.py run        serve http://127.0.0.1:8734/ until stopped
    python src/website_server.py install    install the launchd agent
    python src/website_server.py uninstall  remove the launchd agent
"""

import argparse
import base64
import contextlib
import datetime as dt
import hashlib
import json
import os
import re
import secrets
import signal
import socket
import socketserver
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl

def _code_snapshot():
    """Each Python file under src/ with its time and size, to see that a pull changed the code."""
    files = {}
    for path in Path(__file__).resolve().parent.rglob("*.py"):
        try:
            info = path.stat()
        except OSError:
            continue  # removed while we looked, so it is missing from the result and counts as a change
        files[path] = (info.st_mtime_ns, info.st_size)
    return files


# Taken before the imports below, so that a pull while they load still counts as a change.
CODE_AT_START = _code_snapshot()

from dotenv import load_dotenv  # noqa: E402

import db  # noqa: E402
import listing_images  # noqa: E402
import local_runner  # noqa: E402
import sendemail  # noqa: E402
import website_accounts  # noqa: E402
import website_mail  # noqa: E402
from watch import config as watch_config  # noqa: E402
from watch import hand, website  # noqa: E402

# Only this Mac can reach it. Who you are is asked by the login page (RC-37a).
ADDRESS = "127.0.0.1"
PORT = 8734
# Another website can point its own name at 127.0.0.1, but its requests then carry that name here.
HOST_HEADER = f"{ADDRESS}:{PORT}"
# Only our own pages may send a POST: a browser names the site it comes from.
ORIGIN = f"http://{HOST_HEADER}"
# The update is a child process, so that it always runs the current code and brands.
UPDATE_COMMAND = [
    sys.executable, str(Path(__file__).resolve().parent / "watch_run.py"), "--all-brands", "--update-website",
]
# launchd kills what is left about 20 seconds after it asks the server to stop.
UPDATE_STOP_SECONDS = 3
# The update stops itself between brands after 20 minutes. This ends one that hangs inside a brand,
# which would otherwise block every later update and make the daily check wait for yahoo.lock.
UPDATE_KILL_SECONDS = 30 * 60
# The only lines of the child that are read. Nothing else it prints reaches the page or the log.
PROGRESS_LINE = re.compile(rb"progress done=(\d{1,3}) total=(\d{1,3})\n")
RESULT_LINE = re.compile(rb"update result=([a-z_]{1,20})\n")
# A browser opens spare connections and may never use them.
REQUEST_TIMEOUT_SECONDS = 10
CODE_CHECK_SECONDS = 5

# A login lasts this long in its browser, used or not (D134).
SESSION_LIFETIME = dt.timedelta(days=30)
# No Secure: the page is plain http. A public version must use https and add it.
SESSION_COOKIE = "raincheck_session"
COOKIE_ATTRIBUTES = f"Path=/; Max-Age={int(SESSION_LIFETIME.total_seconds())}; HttpOnly; SameSite=Lax"
# After this many wrong logins within this time, every login is refused unchecked.
WRONG_LOGIN_LIMIT = 10
WRONG_LOGIN_WINDOW = dt.timedelta(minutes=15)
# How many listings a normal user can have open (RC-37c).
CLICK_LIMIT = website.CLICK_LIMIT
# The secret that makes a code of the email work only in the browser that asked for it (RC-38).
CODE_COOKIE = "raincheck_code"
# the two pages that ask for a code, each with the button of its code page
CODE_BUTTONS = {"/create": "create account", "/forgot": "change password"}
CODE_COOKIE_ATTRIBUTES = f"Path=/; Max-Age={int(db.CODE_LIFETIME.total_seconds())}; HttpOnly; SameSite=Lax"
# A form is tiny, and has this long to arrive as a whole.
FORM_MAX_BYTES = 4096
# Except the code page's: two long passwords in Japanese do not fit in 4096 bytes.
CODE_FORM_MAX_BYTES = 8192
FORM_SECONDS = 10
# what the buttons of /requests send: a request's random reference (RC-38c)
REQUEST_KEY = re.compile(r"[0-9a-f]{32}")
FORM_TYPE = "application/x-www-form-urlencoded"

# The picture in the browser tab (D137), on every page.
TAB_PICTURE = Path(website.__file__).resolve().parent / "tab_picture.png"
# The hand-drawn letters of the header (D140), on the open and the sold page.
HEADER_DRAWING = TAB_PICTURE.with_name("header.png")
# These two are for everybody: the login page shows the first, and neither says anything about the listings.
OPEN_PICTURES = {website.TAB_PICTURE_ADDRESS: TAB_PICTURE, website.HEADER_DRAWING_ADDRESS: HEADER_DRAWING}

# What stands for the content of a page when the database cannot be read.
UNREADABLE = "<p>The listings could not be read.</p>"
SOLD_UNREADABLE = "<p>The sold listings could not be read.</p>"

AGENT = local_runner.Agent(
    label="com.raincheck.website",
    script="website_server.py",
    output_log="website-launchd.log",
    # launchd starts it again whenever it stops, also after the clean exit for new code.
    when={"KeepAlive": True},
    installed_note=f"The website starts now and at every login: http://{HOST_HEADER}/",
    uninstalled_note="Uninstalled. The website's logs were left in place.",
)


def _source_hash(text):
    """How the security policy names the one style and the scripts that the pages may use."""
    return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode("ascii") + "'"


HEADERS = (
    (
        "Content-Security-Policy",
        f"default-src 'none'; style-src {_source_hash(website.STYLE)}; "
        f"script-src {_source_hash(website.SCRIPT)} {_source_hash(website.PHOTO_SCRIPT)} "
        f"{_source_hash(website.SOLD_MENU_SCRIPT)} {_source_hash(website.LOGIN_SCRIPT)} "
        f"{_source_hash(website.ARRIVE_SCRIPT)} {_source_hash(hand.SCRIPT)}; "
        f"img-src 'self' https://{listing_images.IMAGE_HOST}; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
        # some browsers check a form's redirect too, and /open answers a form with one to Yahoo (RC-37c)
        "form-action 'self' https://auctions.yahoo.co.jp https://paypayfleamarket.yahoo.co.jp",
    ),
    # Yahoo is told nothing about where a click or a photo request came from
    ("Referrer-Policy", "same-origin"),
    ("X-Content-Type-Options", "nosniff"),
    # prices and countdowns go stale, so the browser must ask again
    ("Cache-Control", "no-store"),
)


def utc_now():
    """The real clock; a module-level function so tests can replace it."""
    return dt.datetime.now(dt.timezone.utc)


def _token_hash(token):
    """The database holds only this. A fast hash is enough, because a random token cannot be guessed."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class _LoginLimit:
    """
    The times of the wrong logins of the last 15 minutes, one count for everybody, in memory:
    every visitor here has the address 127.0.0.1. A restart clears it.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._times = []

    def take(self, now):
        """
        Reserve a place for a login before its password is checked, or return False.
        Reserving first is what stops many logins at the same moment from all being checked.
        """
        with self._lock:
            self._times = [time_ for time_ in self._times if now - time_ < WRONG_LOGIN_WINDOW]
            if len(self._times) >= WRONG_LOGIN_LIMIT:
                return False
            self._times.append(now)
            return True

    def give_back(self, now):
        """The login was not a wrong one, so it does not count."""
        with self._lock:
            if now in self._times:
                self._times.remove(now)


class _Updater:
    """The one price update that the server runs, shared by every tab."""

    def __init__(self, log, settings=None):
        self._log = log
        self._settings = settings
        # one thread per request, so two posts at once must not start two updates
        self._mutex = threading.RLock()
        self._process = None
        self._reader = None
        self._closed = False
        self.running = False
        self._done = self._total = 0

    def _rules(self):
        """(stored state, is the daily check due): the same functions as the update command uses."""
        settings = self._settings or local_runner.load_settings(os.environ, Path.home())
        now = utc_now()
        return now, db.get_website_state(), local_runner.daily_check_is_due(now, settings)

    def status(self):
        with self._mutex:
            if self.running:
                return {"running": True, "done": self._done, "total": self._total, "message": website.RUNNING_LINE}
            _, state, due = self._rules()
            return {"running": False, "done": 0, "total": 0, "message": website.page_line(state, daily_check_due=due)}

    def start(self):
        """Start an update if the rules allow one, or join the running one. Returns the status."""
        with self._mutex:
            # the command refuses a dry run too; asking here spares the page a bar that leads nowhere
            if not self.running and not self._closed and not sendemail.is_dry_run():
                now, state, due = self._rules()
                if website.update_may_start(state, now, daily_check_due=due):
                    self._spawn()
            return self.status()

    def _spawn(self):
        total = len(watch_config.load_watch_config().config.brands)
        try:
            process = subprocess.Popen(
                UPDATE_COMMAND,
                cwd=local_runner.REPO_ROOT,
                env={**os.environ, "PYTHONUNBUFFERED": "1"},
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,  # one pipe, always read, so the child can never block on a full one
            )
        except OSError as error:
            self._log(f"update could not start ({type(error).__name__})")
            return
        self._process = process
        self.running, self._done, self._total = True, 0, total
        self._reader = threading.Thread(target=self._follow, args=(process,), daemon=True)
        self._log("update started")
        self._reader.start()

    def _follow(self, process):
        result = "none"
        limit = threading.Timer(UPDATE_KILL_SECONDS, process.kill)
        limit.daemon = True
        limit.start()
        try:
            with process.stdout:
                # a limit, so that output without line ends cannot fill the memory
                for line in iter(lambda: process.stdout.readline(200), b""):
                    if found := PROGRESS_LINE.fullmatch(line):
                        done, total = int(found[1]), int(found[2])
                        if done <= total:
                            self._done, self._total = done, total
                    elif found := RESULT_LINE.fullmatch(line):
                        result = found[1].decode("ascii")
            code = process.wait()
            self._log(f"update ended: result={result}, {self._done} of {self._total} brands, exit {code}")
        finally:
            limit.cancel()
            self.running = False

    def close(self):
        """Start no more updates; a running one goes on."""
        with self._mutex:
            self._closed = True

    def stop(self):
        """End a running update. Its saved brands stay, and yahoo.lock is freed with the process."""
        self.close()
        if not self.running:
            return
        self._log("stopping the running update")
        self._process.terminate()
        try:
            self._process.wait(timeout=UPDATE_STOP_SECONDS)
        except subprocess.TimeoutExpired:
            self._process.kill()
        self._reader.join(timeout=UPDATE_STOP_SECONDS)


class _Handler(BaseHTTPRequestHandler):
    timeout = REQUEST_TIMEOUT_SECONDS

    def parse_request(self):
        if not super().parse_request():
            return False
        # checked here, so it holds for every method
        if self.headers.get_all("Host") != [HOST_HEADER]:
            self.send_error(403)
            return False
        return True

    def _configured_brands(self):
        """The watched brands, read for every request so that a changed config shows at once."""
        try:
            return watch_config.load_watch_config().config.brands
        except watch_config.WatchConfigError as error:
            # the listings still show, without their titles and sizes
            self.server.log(f"could not read the watch config ({type(error).__name__})")
            return {}

    def _cookie(self, wanted):
        """
        The value of this cookie that the browser sent, or None. Read by hand: a cookie does not belong to one
        port, so other programs' cookies arrive too, and SimpleCookie gives up at one that it does not like.
        """
        for header in self.headers.get_all("Cookie") or []:
            for part in header.split(";"):
                name, _, value = part.partition("=")
                if name.strip() == wanted:
                    return value.strip()
        return None

    def _token(self):
        """The session token that the browser sent, or None."""
        return self._cookie(SESSION_COOKIE)

    def _session_user(self):
        """
        Who asks, or None. It reads the database also without a cookie, so that a database that
        cannot be used answers the same to everybody: it raises then.
        """
        return db.get_session_user(_token_hash(self._token() or ""), utc_now())

    def _log_failure(self, what, error):
        # the class name only: a message can carry paths or stored values
        self.server.log(f"{what} ({type(error).__name__})")

    def do_GET(self):
        path, _, query = self.path.partition("?")
        if path == "/login":
            self._redirect("/")
            return
        if path in OPEN_PICTURES:
            self._send_picture(OPEN_PICTURES[path])
            return
        # for everybody, and they read nothing, so whose browser it is does not matter (RC-38)
        if path in CODE_BUTTONS:
            self._send(200, website.ask_html(path))
            return
        page = path.removesuffix("/code")
        if page != path and page in CODE_BUTTONS:
            self._send(200, website.code_html(page, CODE_BUTTONS[page]))
            return
        if path == "/create/done":
            self._send(200, website.account_asked_html())
            return
        if path == "/forgot/done":
            self._send(200, website.login_html("password changed. log in."))
            return
        if path not in ("/", "/listings", "/status", "/sold", "/requests", *hand.PICTURES):
            self.send_error(404)
            return
        # before anything else is read or looked at
        try:
            user = self._session_user()
        except Exception as error:
            self._send_unreadable(path, query, error)
            return
        if user is None:
            if path == "/":
                # no update starts for someone who has not logged in
                self._send(200, website.login_html())
            elif path in ("/sold", "/requests"):
                self._redirect("/")
            else:
                self.send_error(401)
        elif path == "/sold":
            self._send_sold(query)
        elif path == "/requests":
            self._send_requests(user)
        elif path == "/status":
            self._send_status(self.server.updater.status, user)
        elif path in hand.PICTURES:
            self._send_picture(hand.PICTURES[path])
        else:
            self._send_listings(path, user)

    def _send_picture(self, file):
        try:
            picture = file.read_bytes()
        except OSError:
            self.send_error(404)  # the page works as before, without that picture
            return
        # another website could load it to see that RainCheck runs on this Mac
        self._send(200, picture, "image/png", (("Cross-Origin-Resource-Policy", "same-origin"),))

    def _send_unreadable(self, path, query, error):
        """It is not known who asks, so no login page and no `log out`: only the line, as for any failed read."""
        if path == "/sold":
            self._log_failure("could not read the sold listings", error)
            address = website.sold_address(query)
            order = website.DEFAULT_SOLD_ORDER if address is None else address[1]
            self._send(503, website.sold_shell(SOLD_UNREADABLE, order, log_out=False))
        elif path == "/status":
            self._log_failure("could not read the update's state", error)
            self.send_error(503)
        elif path == "/requests" or path in hand.PICTURES:
            self._log_failure("could not check the session", error)
            self.send_error(503)
        else:
            self._log_failure("could not read the listings", error)
            page = website.page_html(UNREADABLE, start_update=False, log_out=False)
            self._send(503, page if path == "/" else UNREADABLE)

    def _viewer(self, user, now):
        """None for the admin, who sees everything; otherwise what a normal user may see (RC-37c)."""
        if user["is_admin"]:
            return None
        return website.Viewer(user["link_key"], frozenset(db.get_clicks(user["id"], now)))

    def _send_listings(self, path, user):
        status, viewer, waiting = 200, None, 0
        try:
            now = utc_now()
            viewer = self._viewer(user, now)
            # get_website_rows has closed the database by the time it returns
            content = website.listings_html(
                db.get_website_rows(),
                now=now,
                brands=self._configured_brands(),
                safe_listing_url=listing_images.safe_listing_url,
                safe_image_url=listing_images.safe_image_url,
                viewer=viewer,
            )
            # only the admin's page says that somebody waits for an answer (RC-38c)
            if path == "/" and user["is_admin"]:
                waiting = len(db.get_website_requests(now))
        except Exception as error:
            self._log_failure("could not read the listings", error)
            status, content = 503, UNREADABLE
        if path == "/":
            # another website can open this page; it is shown, but does not make this Mac ask Yahoo
            sites = self.headers.get_all("Sec-Fetch-Site") or []
            content = website.page_html(
                content, start_update=not {"cross-site", "same-site"} & set(sites), viewer=viewer, waiting=waiting
            )
        self._send(status, content)

    def _send_sold(self, query):
        """The page of sold listings (RC-35b). It only reads: no update starts, and Yahoo is asked for nothing."""
        address = website.sold_address(query)
        if address is None:
            self.send_error(404)
            return
        brand_id, order, page = address
        try:
            # get_sold_page has closed the database by the time it returns
            rows, counts = db.get_sold_page(
                brand_id, order, (page - 1) * website.SOLD_PER_PAGE, website.SOLD_PER_PAGE,
                most_wanted=website.most_wanted,
            )
            brands = self._configured_brands()
            watched = {brand.yahoo_brand_id for brand in brands.values()}
            if brand_id is not None and brand_id not in counts and brand_id not in watched:
                self.send_error(404)
                return
            status, content = 200, website.sold_page_html(
                rows,
                counts,
                brand_id=brand_id,
                order=order,
                page=page,
                brands=brands,
                safe_listing_url=listing_images.safe_listing_url,
                safe_image_url=listing_images.safe_image_url,
            )
        except Exception as error:
            self._log_failure("could not read the sold listings", error)
            status, content = 503, website.sold_shell(SOLD_UNREADABLE, order)
        self._send(status, content)

    def _send_requests(self, user):
        """The admin's page of requests (RC-38c). For everybody else it does not exist."""
        if not user["is_admin"]:
            self.send_error(404)
            return
        try:
            content = website.requests_html(db.get_website_requests(utc_now()))
        except Exception as error:
            self._log_failure("could not read the requests", error)
            self.send_error(503)
            return
        self._send(200, content)

    def do_POST(self):
        # for every POST, so another website can neither log anybody in or out nor start an update
        if self.headers.get_all("Origin") != [ORIGIN]:
            self.send_error(403)
        elif self.path == "/login":
            self._log_in()
        elif self.path in CODE_BUTTONS:
            # the page's address is its code's purpose with a slash
            self._ask_for_code(self.path.removeprefix("/"), self.path)
        elif self.path == "/forgot/code":
            self._change_password()
        elif self.path == "/create/code":
            self._request_account()
        elif self.path not in ("/logout", "/update", "/open", "/requests"):
            self.send_error(404)
        else:
            try:
                user = self._session_user()
            except Exception as error:
                self._log_failure("could not check the session", error)
                self.send_error(503)
                return
            if self.path == "/logout":
                self._log_out(user)
            elif self.path == "/open":
                self._open(user)
            elif self.path == "/requests":
                self._decide(user)
            elif user is None:
                self.send_error(401)
            else:
                self._send_status(self.server.updater.start, user)

    def _open(self, user):
        """Spend a click and lead on to Yahoo (RC-37c). Nothing about who opened what is logged."""
        if user is None:
            self._redirect("/")
            return
        if user["is_admin"]:
            self.send_error(404)  # the admin's page has real links and no such buttons
            return
        fields = self._read_form(1)
        if fields is None:
            return
        # an empty body parses to no field at all
        if len(fields) != 1 or fields[0][0] not in ("photo", "seller"):
            self.send_error(400)
            return
        what, wanted = fields[0]
        try:
            now = utc_now()
            found = website.find_listing(db.get_website_rows(), now=now, link_key=user["link_key"], wanted=wanted)
            address = None
            if found is not None:
                _, row = found
                # only an address that passes the checks that the admin's links pass
                address = (
                    listing_images.safe_listing_url(row["url"]) if what == "photo" else website.seller_address(row)
                )
            outcome = "gone" if address is None else db.spend_click(
                user["id"], row["auction_id"], now, CLICK_LIMIT, returns_at=website.opening_returns_at,
            )
        except Exception as error:
            self._log_failure("could not open a listing", error)
            self.send_error(503)
            return
        if outcome == "opened":
            self._redirect(address)
        elif outcome == "none_left":
            self._send(403, website.refusal_html(website.NO_CLICKS_LINE))
        else:
            self._send(404, website.refusal_html(website.GONE_LINE))

    def _decide(self, user):
        """
        `approve` or `decline` on /requests (RC-38c). The one field names the button, and its value is the
        request's random reference, so an old tab can never decide about another person.
        """
        if user is None:
            self._redirect("/")
            return
        if not user["is_admin"]:
            self.send_error(404)  # as for an address that does not exist
            return
        fields = self._read_form(1)
        if fields is None:
            return
        if len(fields) != 1 or fields[0][0] not in ("approve", "decline") or not REQUEST_KEY.fullmatch(fields[0][1]):
            self.send_error(400)
            return
        what, request_key = fields[0]
        try:
            if what == "approve":
                address = db.approve_website_request(request_key, secrets.token_bytes(32), utc_now())
            else:
                address = db.decline_website_request(request_key, utc_now())
        except Exception as error:
            self._log_failure("could not decide a request", error)
            self.send_error(503)
            return
        if address is None:
            self._send(404, website.refusal_html(website.NO_REQUEST_LINE, "/requests", "requests"))
            return
        done = "approved" if what == "approve" else "declined"
        # handed over only now that the answer is stored
        self.server.mailer.put(done, address)
        self.server.log(f"account {done}")
        self._redirect("/requests")

    def _ask_for_code(self, purpose, page):
        """
        `send code` (RC-38): store a new code and hand it to the sender. It does the same for every address and
        never looks one up, so neither the answer nor its time tells who has an account. page is the page with
        the form.
        """
        fields = self._read_form(1)
        if fields is None:
            return
        if [name for name, _ in fields] != ["email"]:
            self.send_error(400)
            return
        # before the address, so that a Mac that cannot send says the same about every one
        if not website_mail.emails_work():
            self._send(503, website.ask_html(page, "emails cannot be sent right now. try later."))
            return
        address = website_accounts.asked_email(fields[0][1])
        if address is None:
            self._send(400, website.ask_html(page, "that is not an email address."))
            return
        token = secrets.token_urlsafe(32)
        code = f"{secrets.randbelow(10**6):06d}"
        token_hash, code_hash = website_accounts.code_hashes(token, code)
        earlier = self._cookie(CODE_COOKIE)
        try:
            stored = db.add_website_code(
                token_hash, purpose, address, code_hash, utc_now(),
                replaces=None if earlier is None else _token_hash(earlier),
            )
        except Exception as error:
            self._log_failure("could not store a code", error)
            self.send_error(503)
            return
        if not stored:
            self.server.log("code refused")
            self._send(429, website.ask_html(page, "too many codes. try again tomorrow."))
            return
        self.server.mailer.put(purpose, address, code, token_hash)
        self.server.log("code asked")
        self._redirect(f"{page}/code", cookie=f"{CODE_COOKIE}={token}; {CODE_COOKIE_ATTRIBUTES}")

    def _change_password(self):
        """`change password` (RC-38b): the code from the email and the new password, on one form."""
        address = self._use_code("forgot", db.finish_forgot, "could not change a password")
        if address is None:
            return
        self.server.mailer.put("changed", address)
        self.server.log("password changed")
        # not logged in: a session starts in one place only, and the new password is tried at once
        self._redirect("/forgot/done")

    def _request_account(self):
        """`create account` (RC-38d): the right code proves the address, and the request waits for the admin."""

        def finish(token_hash, code_hash, password_hash, now):
            # a new random reference; a request that only replaces a waiting one keeps the one it has
            return db.finish_create(token_hash, code_hash, password_hash, secrets.token_hex(16), now)

        stored = self._use_code("create", finish, "could not store a request")
        if stored is None:
            return
        address, is_new = stored
        # the admin hears of each request once, also when its address is proven again
        if is_new:
            # handed over only now that the request is stored
            self.server.mailer.put("asks", address)
            self.server.log("account asked")
        self._redirect("/create/done")

    def _use_code(self, purpose, finish, failed):
        """
        The form that takes the code and the password, for both purposes. finish(token_hash, code_hash,
        password_hash, now) stores the result, and its value is given back. None means that the answer, a
        refusal, has been sent. failed is the log's line for a database that cannot be used.
        """
        fields = self._read_form(3, CODE_FORM_MAX_BYTES)
        if fields is None:
            return None
        # only these three names, so no extra field can name another address or make an admin
        if sorted(name for name, _ in fields) != ["code", "password", "password_again"]:
            self.send_error(400)
            return None
        typed = dict(fields)
        password = typed["password"]
        page = f"/{purpose}"

        def refuse(status, line):
            self._send(status, website.code_html(page, CODE_BUTTONS[page], line))

        # the passwords first, so that a short one does not use up a try of the code
        if password != typed["password_again"]:
            refuse(400, "the two passwords differ.")
            return None
        shortest, longest = website_accounts.PASSWORD_LENGTHS
        if not shortest <= len(password) <= longest:
            refuse(400, f"a password has {shortest} to {longest} characters.")
            return None
        # the email shows the code as "123 456"
        code = typed["code"].replace(" ", "")
        outcome, result = "wrong", None
        # anything but 6 digits cannot be the code, so it does not use up a try either
        if re.fullmatch(r"[0-9]{6}", code):
            # without the cookie there is no code of this browser, and the empty text finds none
            token_hash, code_hash = website_accounts.code_hashes(self._cookie(CODE_COOKIE) or "", code)
            try:
                outcome = db.try_website_code(token_hash, purpose, code_hash, utc_now())
                if outcome == "right":
                    # scrypt only after a right code, so this page cannot be used to keep the Mac busy
                    result = finish(token_hash, code_hash, website_accounts.hash_password(password), utc_now())
            except Exception as error:
                self._log_failure(failed, error)
                self.send_error(503)
                return None
        if outcome == "wrong":
            self.server.log("code wrong")
            refuse(401, "wrong code.")
        elif result is None:
            refuse(401, "this code is over. ask for a new one.")
        return result

    def _read_form(self, fields, max_bytes=FORM_MAX_BYTES):
        """
        The (name, value) pairs of the body, which has at most this many fields, or None after the refusal
        has been sent. Nothing of it is logged.
        """
        content_type = self.headers.get("Content-Type", "").split(";")[0].strip().lower()
        length = self.headers.get_all("Content-Length") or []
        if content_type != FORM_TYPE or len(length) != 1 or not re.fullmatch(r"[0-9]+", length[0]):
            self.send_error(400)
            return None
        # the digits are counted first, because int() refuses a number with thousands of them
        if len(length[0]) > 20 or int(length[0]) > max_bytes:
            self.send_error(413)  # without waiting for the body
            return None
        try:
            body = self._read_body(int(length[0]))
            if len(body) < int(length[0]):
                raise ValueError("the body ended early")  # half a password is not a try
            # strict: anything that is not exactly a form is refused
            return parse_qsl(
                body.decode("ascii"),
                keep_blank_values=True, strict_parsing=True, errors="strict", max_num_fields=fields,
            )
        except ValueError:
            self.send_error(400)
            return None

    def _read_login_form(self):
        """(email, password), or None after the refusal has been sent."""
        pairs = self._read_form(2)
        if pairs is None:
            return None
        if sorted(name for name, _ in pairs) != ["email", "password"]:
            self.send_error(400)
            return None
        typed = dict(pairs)
        return typed["email"], typed["password"]

    def _read_body(self, length):
        """
        Up to length bytes. The limit is for the whole body: the socket's own timeout starts again with
        every byte, so a slow sender could hold a thread for hours. A TimeoutError closes the connection.
        """
        deadline = time.monotonic() + FORM_SECONDS
        body = b""
        while len(body) < length:
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError
            self.connection.settimeout(left)
            part = self.rfile.read1(length - len(body))
            if not part:
                break
            body += part
        self.connection.settimeout(self.timeout)
        return body

    def _log_in(self):
        fields = self._read_login_form()
        if fields is None:
            return
        now = utc_now()
        if not self.server.login_limit.take(now):
            self.server.log("login refused")
            self._send(429, website.login_html("too many tries. wait 15 minutes.", offer_reset=True))
            return
        wrong = waiting = False
        try:
            user = website_accounts.check_login(*fields)
            wrong = user is None
            waiting = user == website_accounts.WAITING
            if not wrong and not waiting:
                token = secrets.token_urlsafe(32)
                earlier = self._token()
                # False: the password changed while it was checked, so what was typed is wrong by now
                wrong = not db.add_website_session(
                    _token_hash(token), user["id"], now, now + SESSION_LIFETIME,
                    password_hash=user["password_hash"],
                    replaces=None if earlier is None else _token_hash(earlier),
                )
        except Exception as error:
            self._log_failure("could not check the login", error)
            self.send_error(503)
            return
        finally:
            # only a wrong login stays counted, not a correct one or one that the database failed
            if not wrong:
                self.server.login_limit.give_back(now)
        if waiting:
            # only somebody who chose this request's password comes here (RC-38c)
            self._send(403, website.login_html("your account is waiting for approval."))
        elif wrong:
            self.server.log("login wrong")
            self._send(401, website.login_html("wrong email or password", offer_reset=True))
        else:
            self.server.log("login ok")
            self._redirect("/", cookie=f"{SESSION_COOKIE}={token}; {COOKIE_ATTRIBUTES}")

    def _log_out(self, user):
        if user is not None:
            try:
                db.delete_website_session(_token_hash(self._token()))
            except Exception as error:
                self._log_failure("could not log out", error)
                self.send_error(503)
                return
        self._redirect("/")

    def _redirect(self, location, cookie=None):
        extra = [("Location", location)] + ([] if cookie is None else [("Set-Cookie", cookie)])
        self._send(303, "", headers=extra)

    def _send_status(self, read, user):
        try:
            state = read()
            if not user["is_admin"]:
                # a normal user's page also learns here how many clicks are left and what it has opened
                now = utc_now()
                viewer = self._viewer(user, now)
                opened = website.opened_details(db.get_website_rows(), now=now, viewer=viewer)
                state = {**state, "clicks": viewer.clicks_left, "opened": opened}
        except Exception as error:
            self.server.log(f"could not read the update's state ({type(error).__name__})")
            self.send_error(503)
            return
        self._send(200, json.dumps(state), "application/json")

    def send_error(self, code, message=None, explain=None):
        # the standard error page repeats parts of the request, so send only the code's own words
        self._send(code, f"<p>{self.responses[code][0]}</p>")

    def _send(self, status, content, content_type="text/html; charset=utf-8", headers=()):
        body = content if isinstance(content, bytes) else content.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        for name, value in (*HEADERS, *headers):
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def version_string(self):
        return "RainCheck"

    def log_message(self, format, *args):
        pass  # the default prints every request's address to stderr


class _Server(ThreadingHTTPServer):
    # a stop waits for the answers being sent
    daemon_threads = False

    def __init__(self, port, log, settings):
        self.log = log
        self.updater = _Updater(log, settings)
        self.login_limit = _LoginLimit()
        self.connections = set()
        # set first, because the next line calls server_close() itself when the port is taken
        self.mailer = None
        super().__init__((ADDRESS, port), _Handler)
        self.mailer = website_mail.Mailer(log)

    def server_bind(self):
        # HTTPServer's own version also looks up the machine's name, which nothing here needs
        socketserver.TCPServer.server_bind(self)

    def process_request(self, request, client_address):
        self.connections.add(request)
        super().process_request(request, client_address)

    def shutdown_request(self, request):
        self.connections.discard(request)
        super().shutdown_request(request)

    def server_close(self):
        # Stop listening to browsers, so that an idle connection ends now instead of at its timeout.
        # Answers being sent still go out.
        for connection in tuple(self.connections):
            with contextlib.suppress(OSError):
                connection.shutdown(socket.SHUT_RD)
        super().server_close()
        # after the answers, which may still hand it an email
        if self.mailer is not None:
            self.mailer.stop()

    def handle_error(self, request, client_address):
        # A browser that hangs up is normal. The default would print a traceback with the values in it.
        error = sys.exc_info()[1]
        if not isinstance(error, ConnectionError):
            self.log(f"a request failed ({type(error).__name__})")


def make_server(port, log=lambda message: None, settings=None):
    """A server bound to 127.0.0.1, with one thread per connection so that an idle one blocks nothing."""
    return _Server(port, log, settings)


def _wait_for_a_reason_to_stop(stop, updater):
    """Return why the server should stop: a signal, or new code. New code waits for a running update."""
    next_check = time.monotonic() + CODE_CHECK_SECONDS
    while not stop.requested:
        # short sleeps, so a stop signal is noticed at once
        time.sleep(min(local_runner.POLL_SECONDS, CODE_CHECK_SECONDS))
        if time.monotonic() >= next_check:
            if _code_snapshot() != CODE_AT_START:
                # no further update, or a busy page could keep the old code serving for good
                updater.close()
                while updater.running and not stop.requested:
                    time.sleep(local_runner.POLL_SECONDS)
                if not stop.requested:
                    return "the code changed"
            next_check = time.monotonic() + CODE_CHECK_SECONDS
    return f"by {signal.Signals(stop.signum).name}"


def _run(settings, port):
    log_path = Path(settings.log_dir) / "website.log"

    def log(message):
        local_runner.append_log_line(log_path, message)

    try:
        server = make_server(port, log, settings)
    except OSError as error:
        log(f"could not listen on {ADDRESS}:{port} ({type(error).__name__}, errno {error.errno})")
        return 1

    stop = local_runner.StopRequest()
    previous = {number: signal.signal(number, stop.handler) for number in local_runner.STOP_SIGNALS}
    thread = threading.Thread(target=server.serve_forever)
    try:
        thread.start()
        try:
            log(f"started on {ADDRESS}:{port}")
            reason = _wait_for_a_reason_to_stop(stop, server.updater)
        finally:
            # first, so that no update survives the server, for example into a database upgrade
            server.updater.stop()
            # also after an unexpected error: the serving thread would keep the process alive, deaf to new code
            server.shutdown()
            thread.join()
            server.server_close()
        log(f"stopped: {reason}")
        return 0
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler if handler is not None else signal.SIG_DFL)


def main(argv=None, *, settings=None, run_command=None):
    parser = argparse.ArgumentParser(description="RainCheck's website of everything still open, on this Mac only.")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="serve the page until stopped")
    run.add_argument("--port", type=int, default=PORT, help="for tests; requests must still name port 8734")
    commands.add_parser("install", help="install the launchd agent")
    commands.add_parser("uninstall", help="remove the launchd agent")
    args = parser.parse_args(argv)

    if settings is None:
        # from .env: the database's path, the log folder if one is set there, and the settings for emails
        load_dotenv(dotenv_path=local_runner.REPO_ROOT / ".env", override=False)
        settings = local_runner.load_settings(os.environ, Path.home())
    run_command = run_command or local_runner.default_run_command

    if args.command == "install":
        return local_runner.command_install(settings, run_command, AGENT)
    if args.command == "uninstall":
        return local_runner.command_uninstall(settings, run_command, AGENT)
    return _run(settings, args.port)


if __name__ == "__main__":
    raise SystemExit(main())
