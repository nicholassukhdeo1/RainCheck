"""RC-38a criteria 8, 9, and 45: the server starts and stops the sender.

Criterion 11, that no page changed with RC-38a, had its test until RC-38b changed the login page on purpose.
"""
import threading
import time

import pytest

from rc34b_helpers import Clock, make_db, serving
from rc38_helpers import (
    ADDRESS, CODE, DAY, SECOND, FakeGmail, FakeTime, add_code_row, add_user_row, allow_email, codes, eventually,
)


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
