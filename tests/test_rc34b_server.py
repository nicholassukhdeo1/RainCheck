"""RC-34b: the server and its safety (docs/specs/RC-34-website.md, criteria 17, 18, and 31)."""
import ast
import base64
import contextlib
import hashlib
import http.client
import logging
import socket
import sqlite3
import sys
import threading
import time
from datetime import timedelta
from pathlib import Path

import pytest

from rc34b_helpers import *  # noqa: F401,F403
from rc34b_helpers import _REAL_CONNECT

SECRET = SELLER_ID  # made up; it must never reach a log, an output, or an error answer


def directives(answer):
    found = {}
    for part in answer.header("content-security-policy").split(";"):
        words = part.split()
        if words:
            found[words[0].lower()] = words[1:]
    return found


# ---------------------------------------------------------------- criterion 17: who may ask


def test_rc34_c17_the_port_is_8734_and_the_server_listens_only_on_127_0_0_1(served):
    assert served.module.PORT == 8734
    assert served.server.server_address[0] == "127.0.0.1"


@pytest.mark.parametrize("path", ["/", "/listings", "/nothing-here"])
@pytest.mark.parametrize(
    "host",
    ["localhost:8734", "127.0.0.1", "127.0.0.1:80", "0.0.0.0:8734", "evil.example", "evil.example:8734",
     "127.0.0.1:8734.evil.example", "", None],
    ids=str,
)
def test_rc34_c17_another_host_gets_403_and_no_listings(served, path, host):
    served.store(row("a1", price=4321))
    answer = served.get(path, host=host)
    assert answer.status == 403
    for private in (SECRET, "4,321", "title a1", AUCTION):
        assert private not in answer.everything


def test_rc34_c17_the_right_host_is_answered(served):
    served.store(row("a1"))
    assert served.get("/", host=HOST).status == 200
    assert served.get("/listings", host=HOST).status == 200


@pytest.mark.parametrize("path", ["/nothing-here", "/.env", "/../.env", "/src/db.py", "/raincheck.db", "/favicon.ico"])
def test_rc34_c17_nothing_but_the_page_and_the_listings_is_served(served, path):
    served.store(row("a1"))
    answer = served.get(path)
    assert answer.status == 404
    assert SECRET not in answer.everything and "SCHEMA" not in answer.text


@pytest.mark.parametrize("path", ["/", "/listings"])
def test_rc34_c17_the_page_cannot_be_framed_and_tells_yahoo_nothing(served, path):
    served.store(row("a1"))
    answer = served.get(path)
    assert directives(answer).get("frame-ancestors") == ["'none'"] or answer.header("x-frame-options").upper() == "DENY"
    assert answer.header("referrer-policy") == "same-origin"
    referrers = [n.attrs.get("content") for n in answer.document.all("meta") if n.attrs.get("name") == "referrer"]
    assert set(referrers) <= {"same-origin"}
    assert "access-control-allow-origin" not in answer.headers


def test_rc34_c17_the_security_policy_allows_only_its_own_style_script_requests_and_yahoos_photo_host(served):
    served.store(row("a1"))
    answer = served.page()
    policy = directives(answer)
    assert policy.get("default-src") in (["'none'"], ["'self'"])
    # D137: 'self' too, for the picture in the browser tab
    assert sorted(policy.get("img-src")) == ["'self'", "https://auc-pctr.c.yimg.jp"]
    for name in ("connect-src",):
        assert set(policy.get(name, ["'none'"])) <= {"'self'", "'none'"}
    for name, tag in (("script-src", "script"), ("style-src", "style")):
        sources = policy.get(name, [])
        assert "'unsafe-inline'" not in sources and "'unsafe-eval'" not in sources, name
        blocks = answer.document.all(tag)
        assert blocks, f"the page has no {tag}"
        for block in blocks:
            assert "src" not in block.attrs
            content = "".join(c for c in block.children if isinstance(c, str))
            digest = "'sha256-" + base64.b64encode(hashlib.sha256(content.encode("utf-8")).digest()).decode() + "'"
            nonce = f"'nonce-{block.attrs.get('nonce')}'"
            assert digest in sources or ("nonce" in block.attrs and nonce in sources), f"the policy blocks the page's own {tag}"
    # a style attribute or an inline handler would be blocked by this policy
    for node in answer.document.walk():
        assert not [a for a in node.attrs if a == "style" or a.startswith("on")], (node.tag, node.attrs)
    assert [n.attrs.get("href") for n in answer.document.all("link")] == ["/tab-picture.png"]  # D137


def test_rc34_c17_reading_the_page_changes_nothing(served):
    served.store(row("a1", end=-timedelta(days=3)), row("a2", missing=1))
    before = dump(served.db)
    for path in ("/", "/listings", "/?update=1", "/nothing-here"):
        served.get(path)
    assert dump(served.db) == before


# ---------------------------------------------------------------- criterion 17: a database that cannot be read


@contextlib.contextmanager
def missing_database(path, monkeypatch):
    moved = path.with_suffix(".away")
    path.rename(moved)
    try:
        yield
        assert not path.exists(), "the server created a database"
    finally:
        path.unlink(missing_ok=True)
        moved.rename(path)


@contextlib.contextmanager
def locked_database(path, monkeypatch):
    real = sqlite3.connect
    monkeypatch.setattr(sqlite3, "connect", lambda *args, **kwargs: real(*args, **{**kwargs, "timeout": 0.1}))
    holder = real(path, isolation_level=None)
    holder.execute("BEGIN EXCLUSIVE")
    try:
        yield
    finally:
        holder.execute("ROLLBACK")
        holder.close()


@contextlib.contextmanager
def broken_file(path, monkeypatch):
    good = path.read_bytes()
    path.write_bytes(b"this is not a database " * 200)
    try:
        yield
    finally:
        path.write_bytes(good)


@contextlib.contextmanager
def older_version(path, monkeypatch):
    import db

    def set_version(number):
        conn = sqlite3.connect(path)
        conn.execute(f"PRAGMA user_version = {number}")
        conn.close()

    set_version(db.SCHEMA_VERSION - 1)
    try:
        yield
    finally:
        set_version(db.SCHEMA_VERSION)


@pytest.mark.parametrize("fault", [missing_database, locked_database, broken_file, older_version])
def test_rc34_c17_an_unreadable_database_gives_an_error_line_and_the_server_goes_on(served, monkeypatch, tmp_path, capfd, fault):
    served.store(row("a1", price=4321))
    with fault(served.db, monkeypatch):
        answers = [served.get("/"), served.get("/listings"), served.get("/")]
    for answer in answers:
        assert answer.status == 503
        assert answer.header("content-type").startswith("text/html")
        # RC-34d1: the whole page keeps its order menu around the line
        assert page_words(answer.document) == "Thelistingscouldnotberead."
        assert listings(answer.document) == []
        for private in ("Traceback", str(tmp_path), SECRET, "4,321", "sqlite3."):
            assert private not in answer.everything
    again = served.page()
    assert price_of(by_id(again.document, "a1")) == "¥4,321"
    captured = capfd.readouterr()
    assert len(served.logged) == 3 and all("could not read the listings (" in line for line in served.logged)
    for private in (SECRET, str(tmp_path)):
        assert private not in captured.out + captured.err + "".join(served.logged)


# ---------------------------------------------------------------- criterion 18


def test_rc34_c18_the_database_is_closed_before_the_answer_is_sent(served, monkeypatch):
    served.store(*[row(f"a{n}") for n in range(30)])
    events = []
    real_connect = sqlite3.connect

    class Tracked(sqlite3.Connection):
        def close(self):
            events.append(("closed", id(self)))
            super().close()

    def connect(*args, **kwargs):
        conn = real_connect(*args, **{**kwargs, "factory": Tracked})
        events.append(("opened", id(conn)))
        return conn

    def watch(name):
        real = getattr(socket.socket, name)

        def sending(sock, *args, **kwargs):
            if sock.getsockname()[1] == served.port:
                events.append(("sent", None))
            return real(sock, *args, **kwargs)

        monkeypatch.setattr(socket.socket, name, sending)

    watch("send")
    watch("sendall")
    monkeypatch.setattr(sqlite3, "connect", connect)
    for path in ("/", "/listings"):
        events.clear()
        assert served.get(path).status == 200
        kinds = [kind for kind, _ in events]
        assert "opened" in kinds and "sent" in kinds
        before_answer = events[: kinds.index("sent")]
        opened = {name for kind, name in before_answer if kind == "opened"}
        closed = {name for kind, name in before_answer if kind == "closed"}
        assert opened and opened <= closed, "an answer was sent while the database was open"
        assert "opened" not in kinds[kinds.index("sent"):]


# ---------------------------------------------------------------- criterion 31: the seller ID


def test_rc34_c31_requests_and_failures_never_put_the_seller_id_in_a_log_or_an_error_answer(
    served, monkeypatch, tmp_path, capfd, caplog
):
    caplog.set_level(logging.DEBUG)
    served.store(row("a1"))
    assert SECRET in served.page().text  # the one place where it belongs, next to the listings
    assert SECRET in served.get("/listings").text

    errors = [
        served.get(f"/seller/{SECRET}"),
        served.get(f"/?seller={SECRET}", host="evil.example"),
        served.get("/", host=f"{SECRET}.example"),
        served.get(f"/{SECRET}", method="DELETE"),
        served.get("/", method=SECRET),
    ]
    served.get(f"/?seller={SECRET}")
    served.get("/", headers=[("Referer", SELLER_PAGE + SECRET)])

    real = sqlite3.connect

    def failing(*args, **kwargs):
        raise sqlite3.OperationalError(f"made-up failure about {SECRET}")

    monkeypatch.setattr(sqlite3, "connect", failing)
    errors += [served.get("/"), served.get("/listings")]
    monkeypatch.setattr(sqlite3, "connect", real)

    for answer in errors:
        assert SECRET not in answer.everything, answer.status
    captured = capfd.readouterr()
    assert served.logged == ["could not read the listings (OperationalError)"] * 2
    logged = "".join(served.logged) + caplog.text
    for text in (captured.out, captured.err, logged):
        for private in (SECRET, "title a1", AUCTION, PHOTO):
            assert private not in text


from rc34_helpers import SELLER_ID as JOB_SELLER_ID, DAY1 as CHECK1, DAY2 as CHECK2, KAPITAL  # noqa: E402
from rc34_helpers import break_table, default_pages, query, repair, site  # noqa: E402,F401


def test_rc34_c31_after_checks_with_failures_the_seller_id_is_only_in_website_listings_and_the_page(
    site, monkeypatch, tmp_path, capfd, caplog
):
    caplog.set_level(logging.DEBUG)
    site.yahoo.pages[KAPITAL] = RuntimeError("made-up outage")
    site.check(CHECK1)
    site.yahoo.pages = default_pages()
    site.retry(CHECK1)
    site.clock.forward(days=1)
    break_table(site.db, "website_state", message=f"about {JOB_SELLER_ID}")
    site.check(CHECK2)
    repair(site.db)

    with serving(monkeypatch, site.db, site.clock) as server:
        assert JOB_SELLER_ID in server.page().text
        assert JOB_SELLER_ID in server.get("/listings").text

    captured = capfd.readouterr()
    logs = "".join(p.read_text(errors="replace") for p in tmp_path.rglob("*") if p.is_file() and p != site.db)
    emails = repr(vars(site.sender))
    for text in (captured.out, captured.err, caplog.text, logs, emails):
        assert JOB_SELLER_ID not in text
    tables = [r["name"] for r in query(site.db, "SELECT name FROM sqlite_master WHERE type = 'table'")]
    holding = [table for table in tables if JOB_SELLER_ID in repr(query(site.db, f"SELECT * FROM {table}"))]
    assert holding == ["website_listings"]


# ---------------------------------------------------------------- only the standard library


@pytest.mark.parametrize("name", ["website_server.py", "watch/website.py"])
def test_rc34_c17_the_server_and_the_page_builder_add_no_package(name):
    source = (ROOT / "src" / name).read_text(encoding="utf-8")
    local = {path.stem for path in (ROOT / "src").iterdir() if path.suffix == ".py" or path.is_dir()}
    imported = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imported |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and not node.level:
            imported.add(node.module.split(".")[0])
    assert imported - set(sys.stdlib_module_names) - local - {"dotenv"} == set()


# ---------------------------------------------------------------- after the review


@contextlib.contextmanager
def connection(port, data=b""):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.settimeout(5)
        _REAL_CONNECT(sock, ("127.0.0.1", port))
        sock.sendall(data)
        yield sock
    finally:
        sock.close()


def test_rc34_idle_and_half_sent_connections_do_not_block_the_page_or_a_stop(served):
    served.store(row("a1"))
    with connection(served.port), connection(served.port, b"GET / HTTP/1.1\r\nHost: 127"):
        assert served.get("/", timeout=2).status == 200
        started = time.monotonic()
        served.server.shutdown()
        served.server.server_close()
        assert time.monotonic() - started < 3
    assert not [thread for thread in threading.enumerate() if "process_request_thread" in thread.name]


def test_rc34_an_idle_connection_is_closed_after_a_while(served, monkeypatch):
    assert 0 < served.server.RequestHandlerClass.timeout <= 10
    monkeypatch.setattr(served.server.RequestHandlerClass, "timeout", 0.1)
    with connection(served.port) as idle:
        assert idle.recv(1) == b""


def test_rc34_a_stop_waits_for_an_answer_that_is_being_made(served, monkeypatch):
    import db

    served.store(row("a1"))
    reading, go_on = threading.Event(), threading.Event()
    real = db.get_website_rows

    def slow():
        reading.set()
        assert go_on.wait(5)
        return real()

    monkeypatch.setattr(db, "get_website_rows", slow)
    answers = []
    asking = threading.Thread(target=lambda: answers.append(served.get("/")))
    asking.start()
    assert reading.wait(5)
    threading.Timer(0.2, go_on.set).start()
    served.server.shutdown()
    served.server.server_close()
    assert not [thread for thread in threading.enumerate() if "process_request_thread" in thread.name]
    asking.join(5)
    assert answers[0].status == 200 and "a1" in answers[0].text


def test_rc34_a_failure_while_answering_logs_only_its_class_name(served, monkeypatch, capfd):
    def failing(self, status, text):
        raise RuntimeError(f"made-up failure about {SECRET}")

    monkeypatch.setattr(served.server.RequestHandlerClass, "_send", failing)
    with pytest.raises((http.client.HTTPException, ConnectionError)):
        served.get("/")
    served.server.shutdown()
    served.server.server_close()
    assert served.logged == ["a request failed (RuntimeError)"]
    captured = capfd.readouterr()
    assert captured.out + captured.err == ""


def test_rc34_two_host_headers_are_refused(served):
    assert served.get("/", headers=[("Host", "evil.example")]).status == 403


@pytest.mark.parametrize("path", ["/", "/listings"])
def test_rc34_answers_are_never_stored_or_read_as_another_type(served, path):
    answer = served.get(path)
    assert answer.header("cache-control") == "no-store"
    assert answer.header("x-content-type-options") == "nosniff"


def test_rc34_the_page_reads_through_a_connection_that_cannot_write(served, monkeypatch):
    import db

    def refuse():
        raise AssertionError("the page opened a writable connection")

    monkeypatch.setattr(db, "get_connection", refuse)
    assert served.get("/").status == 200


def test_rc34_a_finished_connection_is_forgotten(served):
    for _ in range(3):
        served.get("/")
    # the server lets go just after the browser has its answer
    deadline = time.monotonic() + 5
    while served.server.connections and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not served.server.connections
