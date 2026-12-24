"""Shared helpers for the RC-34b (page and server) tests, docs/specs/RC-34-website.md.

Interface assumptions the spec leaves open, kept in one place:

- `website_server.PORT` is 8734.
- `website_server.make_server(port)` returns a server bound to 127.0.0.1 that has `server_address`,
  `serve_forever()`, `shutdown()`, and `server_close()`.
- `website_server.utc_now()` is the server's clock, a module-level function like `local_runner.utc_now`.
- Every request must carry `Host: 127.0.0.1:8734`, also when a test server listens on another port.
- `website_server.main(argv, *, settings=None, run_command=None)` with the commands `run [--port N]`,
  `install`, and `uninstall`; `settings` is a `local_runner.Settings`.
- `website_server.CODE_CHECK_SECONDS` is how often `run` looks for changed code.
- `listing_images.safe_image_url(value)` and `listing_images.safe_listing_url(value)` are the public address checks.

The page's markup follows the mockup: one element per listing holding `a.photo > span.frame > img + span.new`,
`p.price`, `p.time > svg + span.left`, and the seller link or text.
"""
import contextlib
import http.client
import json
import re
import shutil
import socket
import sqlite3
import subprocess
import threading
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SPEC = ROOT / "docs" / "specs" / "RC-34-website.md"
HOST = "127.0.0.1:8734"
NOW = datetime(2026, 11, 28, 12, 0, 0, tzinfo=timezone.utc)
DAY0, DAY1, DAY2 = "2026-11-26", "2026-11-27", "2026-11-28"
# made up, like every seller ID in the tests
SELLER_ID = "MadeUpPageSeller4Kd8Wn2Pq6Zt"
AUCTION = "https://auctions.yahoo.co.jp/jp/auction/"
FLEA = "https://paypayfleamarket.yahoo.co.jp/item/"
SELLER_PAGE = "https://auctions.yahoo.co.jp/seller/"
PHOTO = (
    "https://auc-pctr.c.yimg.jp/i/auctions.c.yimg.jp/images.auctions.yahoo.co.jp/image/"
    "dr000/auc0512/user/" + "ab" * 32 + "/i-img800x600-17340975274832abc.jpg"
)

# the real connect, saved before conftest's network block replaces it; used for 127.0.0.1 only
_REAL_CONNECT = socket.socket.connect

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "wbr"}


# ---------------------------------------------------------------- a small HTML tree


class Node:
    def __init__(self, tag, attrs=(), parent=None):
        self.tag, self.attrs, self.parent, self.children = tag, dict(attrs), parent, []

    def walk(self):
        yield self
        for child in self.children:
            if isinstance(child, Node):
                yield from child.walk()

    def all(self, tag=None, cls=None):
        return [
            node for node in self.walk()
            if (tag is None or node.tag == tag) and (cls is None or cls in node.classes)
        ]

    def one(self, tag=None, cls=None):
        found = self.all(tag, cls)
        assert len(found) == 1, f"expected one {tag or ''} .{cls or ''}, found {len(found)}"
        return found[0]

    @property
    def classes(self):
        return (self.attrs.get("class") or "").split()

    def raw_text(self):
        return "".join(
            child if isinstance(child, str) else child.raw_text()
            for child in self.children
            if isinstance(child, str) or child.tag not in ("script", "style", "title")
        )

    @property
    def text(self):
        return " ".join(self.raw_text().split())


class _Tree(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = self.current = Node("#root")

    def handle_starttag(self, tag, attrs):
        node = Node(tag, [(name, value or "") for name, value in attrs], self.current)
        self.current.children.append(node)
        if tag not in VOID:
            self.current = node

    def handle_startendtag(self, tag, attrs):
        self.current.children.append(Node(tag, [(name, value or "") for name, value in attrs], self.current))

    def handle_endtag(self, tag):
        node = self.current
        while node is not None and node.tag != tag:
            node = node.parent
        if node is not None and node.parent is not None:
            self.current = node.parent

    def handle_data(self, data):
        self.current.children.append(data)


def parse(html):
    tree = _Tree()
    tree.feed(html)
    tree.close()
    return tree.root


def squeezed(node):
    """The text without any white space, so that source formatting does not matter."""
    return "".join(node.raw_text().split())


def listings(document):
    """The visible listings in page order: for each photo link, the element that holds the whole listing."""
    photos = document.all("a", "photo")
    found = []
    for photo in photos:
        node = photo
        while node.parent is not None and len(node.parent.all("a", "photo")) == 1 and node.parent.tag not in ("body", "html", "#root"):
            node = node.parent
        found.append(node)
    return found


def auction_ids(document):
    return [item.one("a", "photo").attrs["href"].rsplit("/", 1)[-1] for item in listings(document)]


def by_id(document, auction_id):
    matches = [item for item in listings(document) if item.one("a", "photo").attrs.get("href", "").endswith("/" + auction_id)]
    assert len(matches) == 1, f"{auction_id}: found {len(matches)} times"
    return matches[0]


def boxes(item):
    """The words in the boxes on the photo."""
    return [node.text for node in item.one("a", "photo").all("span") if {"new", "uncertain"} & set(node.classes)]


def price_of(item):
    return item.one(cls="price").text


def seller_link(item):
    links = [node for node in item.all("a") if "photo" not in node.classes]
    assert len(links) <= 1
    return links[0] if links else None


# ---------------------------------------------------------------- the database


def make_db():
    import db

    with contextlib.redirect_stdout(None):
        db.init_db()
    return Path(db.get_db_path())


def row(auction_id, *, brand="111", price=9000, end=timedelta(days=4), read_at=NOW - timedelta(hours=1), **changes):
    """One website_listings row. `end` is a time from NOW, a datetime, or None."""
    if isinstance(end, timedelta):
        end = NOW + end
    values = {
        "yahoo_brand_id": brand, "auction_id": auction_id, "url": AUCTION + auction_id,
        "title": f"title {auction_id}", "price_yen": price, "image_url": PHOTO,
        "end_time": None if end is None else end.isoformat(), "seller_id": SELLER_ID,
        "seller_rating": "99.8%", "read_at": read_at.isoformat(), "missing": 0,
    }
    values.update(changes)
    return values


def store(path, *rows, first_added=None, first_check_day=DAY0, check_day=DAY2):
    """Replace what the website holds. Listings not named in `first_added` date from the first check."""
    first_added = first_added or {}
    conn = sqlite3.connect(path)
    try:
        with conn:
            for table in ("website_listings", "website_first_added", "website_state"):
                conn.execute(f"DELETE FROM {table}")
            for values in rows:
                conn.execute(
                    f"INSERT INTO website_listings ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})",
                    tuple(values.values()),
                )
                conn.execute(
                    "INSERT OR IGNORE INTO website_first_added VALUES (?, ?)",
                    (values["auction_id"], first_added.get(values["auction_id"], first_check_day)),
                )
            conn.execute(
                "INSERT INTO website_state (id, first_check_day, check_day, next_update_at) VALUES (1,?,?,?)",
                (first_check_day, check_day, (NOW + timedelta(minutes=30)).isoformat()),
            )
    finally:
        conn.close()


def dump(path):
    conn = sqlite3.connect(path)
    try:
        return list(conn.iterdump())
    finally:
        conn.close()


# ---------------------------------------------------------------- requests


class Answer:
    def __init__(self, status, headers, body):
        self.status, self.headers, self.body = status, headers, body
        self.text = body.decode("utf-8", "replace")
        self.document = parse(self.text)

    def header(self, name):
        return self.headers.get(name.lower(), "")

    @property
    def everything(self):
        return self.text + "\n" + "\n".join(f"{name}: {value}" for name, value in self.headers.items())


def ask(port, path="/", *, host=HOST, method="GET", headers=(), timeout=10):
    """One request over a plain socket, so the Host header is exactly what the test says (None sends none)."""
    lines = [f"{method} {path} HTTP/1.1"]
    if host is not None:
        lines.append(f"Host: {host}")
    lines += [f"{name}: {value}" for name, value in headers]
    lines += ["Connection: close", "Content-Length: 0", "", ""]
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.settimeout(timeout)
        _REAL_CONNECT(sock, ("127.0.0.1", port))
        sock.sendall("\r\n".join(lines).encode("utf-8"))
        response = http.client.HTTPResponse(sock)
        response.begin()
        body = response.read()
        return Answer(response.status, {name.lower(): value for name, value in response.getheaders()}, body)
    finally:
        sock.close()


class Served:
    def __init__(self, module, server, database, clock, logged):
        self.module, self.server, self.db, self.clock = module, server, database, clock
        self.logged = logged  # what the real command writes to website.log
        self.port = server.server_address[1]

    def get(self, path="/", **options):
        return ask(self.port, path, **options)

    def page(self):
        answer = self.get("/")
        assert answer.status == 200
        return answer

    def store(self, *rows, **options):
        store(self.db, *rows, **options)


class Clock:
    def __init__(self, now=NOW):
        self.now = now

    def __call__(self):
        return self.now


@contextlib.contextmanager
def serving(monkeypatch, database, clock):
    """A real server on a free port, never 8734, in a thread of this process."""
    import website_server

    monkeypatch.setattr(website_server, "utc_now", clock)
    logged = []
    server = website_server.make_server(0, logged.append)
    assert server.server_address[1] != 8734
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    thread.start()
    try:
        yield Served(website_server, server, database, clock, logged)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@pytest.fixture
def served(monkeypatch):
    database = make_db()
    with serving(monkeypatch, database, Clock()) as server:
        yield server


# ---------------------------------------------------------------- the page's script, in Node


def run_script(html, *, now=NOW, steps=(), broken_images=False):
    """Run the page's own script against a fake DOM and a fake clock.

    steps: {"advance": milliseconds} or {"failImages": True}.
    broken_images: every photo has already failed when the script starts.
    Returns one (visible document, requests the script made) per moment: after loading, then after each step.
    """
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is not installed, so the page's script cannot be run")
    result = subprocess.run(
        [node, str(ROOT / "tests" / "rc34b_dom.js")],
        input=json.dumps({"html": html, "now": int(now.timestamp() * 1000), "steps": list(steps), "brokenImages": broken_images}),
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, f"the page's script failed:\n{result.stderr}"
    return [(parse(moment["html"]), moment["requests"]) for moment in json.loads(result.stdout)]


def shown(served_page, **options):
    """The page as Nick sees it right after it loaded."""
    return run_script(served_page.text, now=options.pop("now", NOW), **options)[0][0]


def body_of(document):
    return document.one("body")


def menu_parts(document):
    """The order menu (RC-34d1) and a <label> that names it, if the page has them."""
    selects = document.all("select")
    ids = {select.attrs["id"] for select in selects if select.attrs.get("id")}
    labels = [
        node for node in document.all("label")
        if node.attrs.get("for") in ids or node.all("select")
    ]
    return selects + labels


def sold_links(document):
    """The link to the sold page beside the order menu (RC-35b)."""
    return [node for node in document.all("a") if node.attrs.get("href") == "/sold"]


def page_words(document):
    """Every word on the page without white space, leaving out the order menu's words and the link beside it."""
    skip = {id(node) for part in menu_parts(document) + sold_links(document) for node in part.walk()}

    def words(node):
        if id(node) in skip or node.tag in ("script", "style", "title"):
            return ""
        return "".join(child if isinstance(child, str) else words(child) for child in node.children)

    bodies = document.all("body")  # the /listings answer is a fragment without one
    return "".join(words(bodies[0] if bodies else document).split())


# ---------------------------------------------------------------- CSS


def css_rules(css):
    """selector -> set of declarations, without comments and white space differences."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    rules = {}
    for selectors, declarations in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        found = {
            re.sub(r"\s*([:,])\s*", r"\1", " ".join(part.split()))
            for part in declarations.split(";") if part.strip()
        }
        for selector in selectors.split(","):
            rules.setdefault(" ".join(selector.split()), set()).update(found)
    return rules


def spec_block(language):
    return re.search(rf"```{language}\n(.*?)```", SPEC.read_text(encoding="utf-8"), re.S).group(1)


def style_of(document):
    return "".join(child for node in document.all("style") for child in node.children if isinstance(child, str))
