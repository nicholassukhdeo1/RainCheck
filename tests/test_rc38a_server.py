"""RC-38a criteria 8, 9, 11, and 45: the server starts and stops the sender, and its pages do not change.

The hashes of criterion 11 were taken from the pages as they were before RC-38a, with made-up listings and accounts.
RC-38b and the later pieces change some of these pages on purpose, and then this criterion's test goes.
"""
import hashlib
import threading
import time

import pytest

from rc34b_helpers import Clock, make_db, row, serving
from rc37a_helpers import EMAIL, PASSWORD, FakeScrypt, command, login, token_of
from rc38_helpers import (
    ADDRESS, CODE, DAY, NOW, SECOND, FakeGmail, FakeTime, add_code_row, add_user_row, allow_email, codes, eventually,
)

NORMAL = "normal@example.com"


@pytest.fixture
def mail(monkeypatch):
    allow_email(monkeypatch)
    gmail = FakeGmail(monkeypatch)
    clock = FakeTime().install(monkeypatch)
    yield gmail, clock
    gmail.release()


def timed(function):
    started = time.monotonic()
    function()
    return time.monotonic() - started


def test_rc38a_c09_the_server_cleans_up_when_it_starts_and_every_hour_and_a_get_writes_nothing(monkeypatch, mail):
    _, clock = mail
    database = make_db()
    add_code_row(database, 1, clock.now - DAY - SECOND)
    with serving(monkeypatch, database, Clock(), cleanup=True) as server:
        eventually(lambda: codes(database) == [], what="the cleanup at the start")
        eventually(lambda: clock.waiting is not None, what="the sender's wait")
        add_code_row(database, 2, clock.now - DAY - SECOND)
        before = database.read_bytes()
        for path in ("/", "/listings", "/status", "/sold"):
            assert server.get(path).status == 200
        assert server.get("/", cookie=None).status == 200
        time.sleep(0.2)
        assert database.read_bytes() == before
        clock.forward(hours=1)
        eventually(lambda: codes(database) == [], what="the hourly cleanup")


def test_rc38a_c08_closing_the_server_stops_the_sender(monkeypatch, mail):
    _, clock = mail
    database = make_db()
    before = set(threading.enumerate())
    with serving(monkeypatch, database, Clock(), cleanup=True) as server:
        eventually(lambda: clock.waiting is not None, what="the sender's wait")
        assert server.server.mailer is not None
    eventually(lambda: not set(threading.enumerate()) - before, what="the end of the server's threads")
    add_code_row(database, 1, clock.now - DAY - SECOND)
    clock.forward(hours=2)
    time.sleep(0.2)
    assert len(codes(database)) == 1


def test_rc38a_c08_the_server_stops_within_5_seconds_more_while_gmail_hangs(monkeypatch, mail):
    import website_server

    gmail, _ = mail
    database = make_db()
    add_user_row(database, ADDRESS)
    gmail.hang()
    server = website_server.make_server(0, lambda message: None)
    assert server.server_address[1] != website_server.PORT
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    thread.start()
    try:
        server.mailer.put("forgot", ADDRESS, CODE)
        eventually(lambda: gmail.attempts, what="the attempt")
    finally:
        def stop():
            server.shutdown()
            server.server_close()
            thread.join(10)

        assert timed(stop) < 6.5


# ---------------------------------------------------------------- criterion 11


def fingerprint(answer):
    headers = sorted((name, value) for name, value in answer.pairs if name not in ("date", "set-cookie"))
    return hashlib.sha256(repr((answer.status, headers)).encode() + answer.body).hexdigest()[:20]


@pytest.fixture
def utc(monkeypatch):
    """The pages write some times in the Mac's time zone, so it is fixed."""
    with monkeypatch.context() as patch:
        patch.setenv("TZ", "UTC")
        time.tzset()
        yield
    time.tzset()


def site_answers(monkeypatch, tmp_path):
    """Every page that exists before RC-38a, and the addresses that the later pieces will add."""
    import watch.config

    # no brand of the real config, so that adding a brand does not change these pages
    monkeypatch.setattr(watch.config, "CONFIG_PATH", tmp_path / "no-config.toml")
    database = make_db()
    with serving(monkeypatch, database, Clock()) as server:
        FakeScrypt(monkeypatch)
        assert command(monkeypatch, ["add", NORMAL], [PASSWORD, PASSWORD]).code == 0
        fix_link_key(database)
        server.store(row("madeUpOne"), row("madeUpTwo", price=40000))
        normal = token_of(login(server.port, NORMAL, PASSWORD))
        answers = {
            "login page": server.get("/", cookie=None),
            "wrong login": login(server.port, EMAIL, "not-the-made-up-password"),
            "admin open": server.get("/"),
            "admin listings": server.get("/listings"),
            "admin sold": server.get("/sold"),
            "normal open": server.get("/", cookie=normal),
            "normal listings": server.get("/listings", cookie=normal),
        }
        for path in ("/create", "/create/code", "/create/done", "/forgot", "/forgot/code", "/forgot/done",
                     "/requests"):
            answers[path] = server.get(path)
            answers[f"{path} without a session"] = server.get(path, cookie=None)
        for _ in range(9):
            login(server.port, EMAIL, "not-the-made-up-password")
        answers["too many"] = login(server.port, EMAIL, "not-the-made-up-password")
        return {name: (answer.status, fingerprint(answer)) for name, answer in answers.items()}


def fix_link_key(database):
    """A fixed link_key, so that the references on the normal user's page are the same in every run."""
    import sqlite3

    conn = sqlite3.connect(database)
    try:
        with conn:
            conn.execute("UPDATE website_users SET link_key = ? WHERE email = ?", (bytes(range(32)), NORMAL))
    finally:
        conn.close()


BEFORE_RC38A = {
    "login page": (200, "027d2fe79b44fc786c1b"),
    "wrong login": (401, "096535c02208826d2cdb"),
    "admin open": (200, "e96da2d7fba9f7803d30"),
    "admin listings": (200, "252bbca056af8e3039fb"),
    "admin sold": (200, "da0e0d85e73e40299999"),
    "normal open": (200, "10254b48c854062cb3d7"),
    "normal listings": (200, "d19740c7e7c999fb76c5"),
    "/create": (404, "b0e6e66ab7b679f6a991"),
    "/create without a session": (404, "b0e6e66ab7b679f6a991"),
    "/create/code": (404, "b0e6e66ab7b679f6a991"),
    "/create/code without a session": (404, "b0e6e66ab7b679f6a991"),
    "/create/done": (404, "b0e6e66ab7b679f6a991"),
    "/create/done without a session": (404, "b0e6e66ab7b679f6a991"),
    "/forgot": (404, "b0e6e66ab7b679f6a991"),
    "/forgot without a session": (404, "b0e6e66ab7b679f6a991"),
    "/forgot/code": (404, "b0e6e66ab7b679f6a991"),
    "/forgot/code without a session": (404, "b0e6e66ab7b679f6a991"),
    "/forgot/done": (404, "b0e6e66ab7b679f6a991"),
    "/forgot/done without a session": (404, "b0e6e66ab7b679f6a991"),
    "/requests": (404, "b0e6e66ab7b679f6a991"),
    "/requests without a session": (404, "b0e6e66ab7b679f6a991"),
    "too many": (429, "61bcca968d1ff77d788b"),
}


def test_rc38a_c11_the_websites_pages_are_byte_for_byte_those_of_before(monkeypatch, tmp_path, utc):
    assert site_answers(monkeypatch, tmp_path) == BEFORE_RC38A
