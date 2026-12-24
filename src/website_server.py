"""The local website (RC-34b): serves the page of everything still open, and of what sold, on this Mac only.

launchd keeps it running (the second agent, com.raincheck.website).  It only reads the database.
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
import signal
import socket
import socketserver
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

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
from watch import config as watch_config  # noqa: E402
from watch import website  # noqa: E402

# Only this Mac can reach it: nothing here asks who you are.
ADDRESS = "127.0.0.1"
PORT = 8734
# Another website can point its own name at 127.0.0.1, but its requests then carry that name here.
HOST_HEADER = f"{ADDRESS}:{PORT}"
# Only the page's own script may start an update: a browser names the site a POST comes from.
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
        f"{_source_hash(website.SOLD_MENU_SCRIPT)}; "
        f"img-src https://{listing_images.IMAGE_HOST}; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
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

    def do_GET(self):
        path, _, query = self.path.partition("?")
        if path == "/sold":
            self._send_sold(query)
            return
        if path == "/status":
            self._send_status(self.server.updater.status)
            return
        if path not in ("/", "/listings"):
            self.send_error(404)
            return
        status = 200
        try:
            # get_website_rows has closed the database by the time it returns
            content = website.listings_html(
                db.get_website_rows(),
                now=utc_now(),
                brands=self._configured_brands(),
                safe_listing_url=listing_images.safe_listing_url,
                safe_image_url=listing_images.safe_image_url,
            )
        except Exception as error:
            # the class name only: a message can carry paths or stored values
            self.server.log(f"could not read the listings ({type(error).__name__})")
            status, content = 503, "<p>The listings could not be read.</p>"
        if path == "/":
            # another website can open this page; it is shown, but does not make this Mac ask Yahoo
            sites = self.headers.get_all("Sec-Fetch-Site") or []
            content = website.page_html(content, start_update=not {"cross-site", "same-site"} & set(sites))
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
            # the class name only: a message can carry paths or stored values
            self.server.log(f"could not read the sold listings ({type(error).__name__})")
            status, content = 503, website.sold_shell("<p>The sold listings could not be read.</p>", order)
        self._send(status, content)

    def do_POST(self):
        if self.headers.get_all("Origin") != [ORIGIN]:
            self.send_error(403)
        elif self.path != "/update":
            self.send_error(404)
        else:
            self._send_status(self.server.updater.start)

    def _send_status(self, read):
        try:
            state = read()
        except Exception as error:
            self.server.log(f"could not read the update's state ({type(error).__name__})")
            self.send_error(503)
            return
        self._send(200, json.dumps(state), "application/json")

    def send_error(self, code, message=None, explain=None):
        # the standard error page repeats parts of the request, so send only the code's own words
        self._send(code, f"<p>{self.responses[code][0]}</p>")

    def _send(self, status, text, content_type="text/html; charset=utf-8"):
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        for name, value in HEADERS:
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
        self.connections = set()
        super().__init__((ADDRESS, port), _Handler)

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
        # the server needs only the database's path from .env, and the log folder if one is set there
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
