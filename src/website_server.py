"""The local website (RC-34b): serves the page of everything still open, on this Mac only.

launchd keeps it running (the second agent, com.raincheck.website).  It only reads the database.
After a pull changes a Python file under src/ it exits, and launchd starts the new code.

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
import os
import signal
import socket
import socketserver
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
from watch import website  # noqa: E402

# Only this Mac can reach it: nothing here asks who you are.
ADDRESS = "127.0.0.1"
PORT = 8734
# Another website can point its own name at 127.0.0.1, but its requests then carry that name here.
HOST_HEADER = f"{ADDRESS}:{PORT}"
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
    """How the security policy names the one style and the one script the page may use."""
    return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode("ascii") + "'"


HEADERS = (
    ("Content-Type", "text/html; charset=utf-8"),
    (
        "Content-Security-Policy",
        f"default-src 'none'; style-src {_source_hash(website.STYLE)}; script-src {_source_hash(website.SCRIPT)}; "
        f"img-src https://{listing_images.IMAGE_HOST}; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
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

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path not in ("/", "/listings"):
            self.send_error(404)
            return
        status = 200
        try:
            # get_website_rows has closed the database by the time it returns
            content = website.listings_html(
                db.get_website_rows(),
                now=utc_now(),
                safe_listing_url=listing_images.safe_listing_url,
                safe_image_url=listing_images.safe_image_url,
            )
        except Exception as error:
            # the class name only: a message can carry paths or stored values
            self.server.log(f"could not read the listings ({type(error).__name__})")
            status, content = 503, "<p>The listings could not be read.</p>"
        self._send(status, website.page_html(content) if path == "/" else content)

    def send_error(self, code, message=None, explain=None):
        # the standard error page repeats parts of the request, so send only the code's own words
        self._send(code, f"<p>{self.responses[code][0]}</p>")

    def _send(self, status, text):
        body = text.encode("utf-8")
        self.send_response(status)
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

    def __init__(self, port, log):
        self.log = log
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


def make_server(port, log=lambda message: None):
    """A server bound to 127.0.0.1, with one thread per connection so that an idle one blocks nothing."""
    return _Server(port, log)


def _wait_for_a_reason_to_stop(stop):
    """Return why the server should stop: a signal, or new code."""
    next_check = time.monotonic() + CODE_CHECK_SECONDS
    while not stop.requested:
        # short sleeps, so a stop signal is noticed at once
        time.sleep(min(local_runner.POLL_SECONDS, CODE_CHECK_SECONDS))
        if time.monotonic() >= next_check:
            if _code_snapshot() != CODE_AT_START:
                return "the code changed"
            next_check = time.monotonic() + CODE_CHECK_SECONDS
    return f"by {signal.Signals(stop.signum).name}"


def _run(settings, port):
    log_path = Path(settings.log_dir) / "website.log"

    def log(message):
        local_runner.append_log_line(log_path, message)

    try:
        server = make_server(port, log)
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
            reason = _wait_for_a_reason_to_stop(stop)
        finally:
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
