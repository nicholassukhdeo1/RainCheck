"""Shared helpers for the RC-34c (price update) tests, docs/specs/RC-34-website.md.

Interface assumptions the spec leaves open, kept in one place:

- `watch_run.main(["--all-brands", "--update-website"])` is the update.  It returns 0 when every brand worked.
  The command itself applies every waiting rule, and when it may not start it asks Yahoo for nothing.
- `watch_run._utc_now` is the one clock of an update, its 20-minute limit and the 18:30 rule included.
- The lock is an `fcntl.flock` on `yahoo.lock` in the runner's state folder (`RAINCHECK_STATE_DIR`).
- The stamps and the failed-brands file that the 18:30 rule reads are the runner's, in that same folder,
  and the local time zone is `local_runner.system_zone()`, which follows `TZ`.
- `local_runner.YAHOO_LOCK_WAIT_SECONDS` (600) is how long the runner waits for the lock.
- `website_server.UPDATE_COMMAND` is the list of arguments of the child process, read when an update starts.
- `GET /status` and `POST /update` answer 200 with JSON: `running` (bool), `done` (brands finished),
  `total` (brands), and `message` (the line at the top of the page, "" for none, and
  "updating prices..." while running).
- The page's bar is a `progress` element whose `value` and `max` are the brands done and in total.
"""
import contextlib
import fcntl
import json
import os
import select
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from rc24b_config import install_test_config, render_toml
from rc34_helpers import (
    DAY1, KAPITAL, RICK, SELLER_ID, UNDERCOVER, item, listing_rows, page_of, query, site, state,  # noqa: F401
)
from rc34b_helpers import HOST, TOKEN, ask, listings, logout_forms, menu_parts, parse, serving, sold_links
from test_rc26_one_email import three_brands

FOURTH = "104000"
FOUR = (RICK, KAPITAL, UNDERCOVER, FOURTH)
ROOT = Path(__file__).resolve().parent.parent
CHILD = ROOT / "tests" / "rc34c_child.py"
NY = ZoneInfo("America/New_York")
ORIGIN = f"http://{HOST}"
UPDATE = ["--all-brands", "--update-website"]
RUNNING = "updating prices..."
NONE_DONE = "prices not updated"
SOME = "some prices not updated"
NO_CONNECTION = "no connection"
WAITING = "waiting for the daily check"


@pytest.fixture(autouse=True)
def offline_children(monkeypatch):
    """A child process has no blocked sockets, so a wrong one must at least find no way out."""
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("TZ", "America/New_York")


def ny(month, day, hour, minute=0, second=0):
    return datetime(2026, month, day, hour, minute, second, tzinfo=NY).astimezone(timezone.utc)


def four_brand_data():
    data = three_brands()
    data["brands"]["fourth"] = {"name": "Fourth", "yahoo_brand_id": FOURTH}
    return data


def pages_of_four():
    return {
        RICK: page_of(item("r1", bids=5, price=23000), item("r2", bids=4, price=3000)),
        KAPITAL: page_of(item("k1", bids=3, price=4000)),
        UNDERCOVER: page_of(item("u1", bids=7, price=21000)),
        FOURTH: page_of(item("f1", bids=2, price=5000)),
    }


@pytest.fixture
def four(site):
    """Four brands, so that "stop at the third" has a brand left over.  The clock starts at 08:00 in New York."""
    path = install_test_config(site.monkeypatch, site.tmp_path, render_toml(four_brand_data()))
    site.config_path = path
    site.yahoo.pages = pages_of_four()
    site.state_dir = Path(os.environ["RAINCHECK_STATE_DIR"])
    return site


def update(env):
    return env.run(UPDATE)


def requested(env):
    """The brand IDs asked for, in order."""
    return [url.split("brand_id=")[1].split("&")[0] for url in env.yahoo.calls]


def first_check(env, *, then=timedelta(hours=1)):
    """The first daily check, and then long enough that an update may start."""
    assert env.check(DAY1) == 0
    env.clock.forward(seconds=then.total_seconds())
    env.yahoo.calls.clear()


def runs(env):
    """Whether an update started now would ask Yahoo for anything."""
    before = len(env.yahoo.calls)
    update(env)
    return len(env.yahoo.calls) > before


def set_state(env, **columns):
    import sqlite3

    conn = sqlite3.connect(env.db)
    with conn:
        for name, value in columns.items():
            conn.execute(f"UPDATE website_state SET {name} = ? WHERE id = 1", (value,))
    conn.close()


def price(env, brand, auction_id):
    return listing_rows(env.db)[(brand, auction_id)]["price_yen"]


# ---------------------------------------------------------------- the runner's files and the lock


def write_stamp(state_dir, day, job="watch"):
    folder = Path(state_dir) / "stamps"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{day}.{job}.json").write_text(json.dumps({"job": job, "day": day, "outcome": "ok"}))


def write_waiting(state_dir, day, *brands):
    folder = Path(state_dir) / "stamps"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{day}.watch-failed.json").write_text(json.dumps({"yahoo_brand_ids": list(brands)}))


def _lock_fd(state_dir):
    Path(state_dir).mkdir(parents=True, exist_ok=True)
    return os.open(Path(state_dir) / "yahoo.lock", os.O_CREAT | os.O_RDWR, 0o600)


def lock_is_free(state_dir):
    fd = _lock_fd(state_dir)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        return False
    finally:
        os.close(fd)


@contextlib.contextmanager
def held_lock(state_dir):
    """Holds yahoo.lock; calling the value releases it early, and may be done from another thread."""
    fd = _lock_fd(state_dir)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    released = threading.Event()

    def release():
        if not released.is_set():
            released.set()
            fcntl.flock(fd, fcntl.LOCK_UN)

    release.done = released
    try:
        yield release
    finally:
        release()
        os.close(fd)


def wait_for(condition, what, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        found = condition()
        if found:
            return found
        time.sleep(0.01)
    pytest.fail(f"never happened: {what}")


# ---------------------------------------------------------------- the child process


class Child:
    """The scenario of the update processes that the server (or a test) starts."""

    def __init__(self, folder, config_path, *, pages, now, gated):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.scenario = {"pages": pages, "now": now.isoformat(), "gated": gated, "config": str(config_path)}
        self.write()
        self.command = [sys.executable, str(CHILD), str(self.folder)]

    def write(self, **changes):
        self.scenario.update(changes)
        (self.folder / "scenario.json").write_text(json.dumps(self.scenario), encoding="utf-8")

    def lines(self, name):
        path = self.folder / name
        return path.read_text(encoding="utf-8").split() if path.exists() else []

    def release(self, number="all"):
        (self.folder / f"go-{number}").write_text("go")

    def wait_at(self, number):
        def reached():
            if self.lines(f"at-{number}"):
                return True
            ended = len(self.lines("exited")) >= max(1, len(self.lines("starts")))
            # looked at again, because a quick update can reach the brand and end between the two looks
            if self.lines(f"at-{number}"):
                return True
            assert not ended, (
                f"the update ended before brand {number}; requests: {self.lines('requests')}"
            )
            return False

        wait_for(reached, f"the update reaches brand {number}")

    def wait_exited(self, count=1):
        wait_for(lambda: len(self.lines("exited")) >= count, "the update ends")


def status(port):
    answer = ask(port, "/status")
    assert answer.status == 200, f"/status answered {answer.status}"
    return json.loads(answer.text)


def post(port, *, origin=ORIGIN, host=HOST):
    headers = [] if origin is None else [("Origin", origin)]
    return ask(port, "/update", method="POST", host=host, headers=headers)


def started(port):
    answer = post(port)
    assert answer.status == 200, f"POST /update answered {answer.status}"
    return json.loads(answer.text)


def finished(port):
    return wait_for(lambda: (lambda now: now if not now["running"] else None)(status(port)), "the update ends")


@pytest.fixture
def web(four, monkeypatch):
    """A real server on a free port over the four brands.  web.child(...) sets what its updates will find."""
    import website_server

    children = []
    with serving(monkeypatch, four.db, four.clock) as server:

        def child(pages=None, *, gated=False):
            made = Child(
                four.tmp_path / f"child{len(children)}", four.config_path,
                pages=pages_of_four() if pages is None else pages, now=four.clock.now, gated=gated,
            )
            monkeypatch.setattr(website_server, "UPDATE_COMMAND", made.command + UPDATE, raising=False)
            children.append(made)
            return made

        server.env, server.child = four, child
        child()  # no test ever starts the real command
        try:
            yield server
        finally:
            for made in children:
                made.release()
            # let every started process finish before the temporary folder goes away
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline and any(
                len(made.lines("exited")) < len(made.lines("starts")) for made in children
            ):
                time.sleep(0.02)


# ---------------------------------------------------------------- the page in a live tab


class Tab:
    """The page's own script in Node with a fake clock; its requests go to the test server."""

    def __init__(self, port, *, now, headers=(), storage=None, cookie=TOKEN, html=None, **extra):
        node = shutil.which("node")
        if node is None:
            pytest.skip("Node is not installed, so the page's script cannot be run")
        if html is None:  # given when a test changes the session between the page and its script
            page = ask(port, "/", headers=list(headers), cookie=cookie)
            assert page.status == 200
            html = page.text
        self.process = subprocess.Popen(
            [node, str(ROOT / "tests" / "rc34b_dom.js"), "live"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        self.buffer = b""
        self._send({
            "html": html, "now": int(now.timestamp() * 1000), "steps": [], "brokenImages": False,
            "live": {"port": port, "host": HOST, "cookie": cookie}, "storage": {} if storage is None else storage, **extra,
        })

    def _send(self, command):
        self.process.stdin.write((json.dumps(command) + "\n").encode("utf-8"))
        self.process.stdin.flush()
        deadline = time.monotonic() + 30
        while b"\n" not in self.buffer:
            ready, _, _ = select.select([self.process.stdout], [], [], max(0, deadline - time.monotonic()))
            chunk = os.read(self.process.stdout.fileno(), 1 << 16) if ready else b""
            if not chunk:
                self.process.kill()
                pytest.fail(f"the page's script stopped:\n{self.process.stderr.read().decode('utf-8', 'replace')}")
            self.buffer += chunk
        line, self.buffer = self.buffer.split(b"\n", 1)
        moment = json.loads(line)
        self.document = parse(moment["html"])
        self.requests = moment["requests"]
        self.navigations = moment["navigations"]
        self.scroll = moment["scrollY"]
        self.moment = moment  # everything the harness said, such as seen and session (RC-37b)
        self.tops = dict(moment["tops"])
        self.menus, self.storage, self.errors = moment["menus"], moment["storage"], moment["errors"]
        return self

    def advance(self, milliseconds=2500):
        return self._send({"advance": milliseconds})

    def scroll_to(self, y):
        return self._send({"scrollTo": y})

    def come_back(self):
        return self._send({"comeBack": True})

    def choose(self, words):
        return self._send({"choose": words})

    def other_tab_stored(self, values):
        return self._send({"storage": values})

    def fail_images(self):
        return self._send({"failImages": True})

    def until(self, condition, what):
        # real time, because a busy machine starts the update's process slowly
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            self.advance(1000)
            if condition(self):
                return self
            time.sleep(0.02)
        pytest.fail(f"the page never showed: {what}; it says {self.top!r}")

    def methods(self, method):
        return [request for request in self.requests if request["method"] == method]

    @property
    def top(self):
        """Every visible word that is not part of a listing, the order menu, the link beside it, or `log out`."""
        body = self.document.one("body")
        parts = listings(self.document) + menu_parts(self.document) + sold_links(self.document)
        parts += logout_forms(self.document)
        inside = {id(node) for part in parts for node in part.walk()}

        def words(node):
            if id(node) in inside or node.tag in ("script", "style"):
                return ""
            return "".join(child if isinstance(child, str) else words(child) for child in node.children)

        return " ".join(words(body).split()).replace("No open listings.", "").strip()

    @property
    def bar(self):
        bars = self.document.all("progress")
        assert len(bars) <= 1
        return None if not bars else (int(float(bars[0].attrs.get("value", 0))), int(float(bars[0].attrs.get("max", 1))))

    def close(self):
        self.process.kill()
        self.process.communicate(timeout=5)  # also closes the pipes


@pytest.fixture
def tabs(web):
    opened = []

    def open_tab(**options):
        tab = Tab(web.port, now=web.env.clock.now, **options)
        opened.append(tab)
        return tab.advance(1000)

    yield open_tab
    for tab in opened:
        tab.close()


def alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except ProcessLookupError:
        return False
