"""RC-34c: the server's side of an update (docs/specs/RC-34-website.md, criteria 19, 20, 24, and 31).

The server runs in a thread on a free port; its updates are real child processes with a fake Yahoo.
"""
import json
import os
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from rc34_helpers import DAY1
from rc34b_helpers import add_test_login, AUCTION, PHOTO, SELLER_PAGE, ask, serving, store, row, Clock as PageClock
from rc34c_helpers import *  # noqa: F401,F403
from test_rc34b_launchd import Running, free_port


def ready(web, **wait):
    """The first check is done and an update may start."""
    assert web.env.check(DAY1) == 0
    web.env.clock.forward(hours=1)


def starting(web, pages=None, *, gated=True):
    child = web.child(pages, gated=gated)
    answer = started(web.port)
    child.wait_at(1)
    return child, answer


def quiet(child):
    """Long enough for a process that was started to say so."""
    time.sleep(0.4)
    return child.lines("starts") == []


# ---------------------------------------------------------------- criterion 20


def test_rc34_c20_no_get_starts_anything(web):
    ready(web)
    child = web.child()
    for path in ("/", "/listings", "/status", "/update", "/?update=1", "/status?start=1"):
        ask(web.port, path)
    assert ask(web.port, "/update").status in (404, 405)
    assert status(web.port)["running"] is False
    assert quiet(child)
    started(web.port)
    child.wait_exited()
    assert len(child.lines("starts")) == 1


@pytest.mark.parametrize(
    "origin",
    [None, "", "null", "http://localhost:8734", "http://127.0.0.1", "http://127.0.0.1:8735",
     "https://127.0.0.1:8734", "http://evil.example", "http://127.0.0.1:8734.evil.example"],
    ids=str,
)
def test_rc34_c20_a_post_with_a_missing_or_foreign_origin_gets_403_and_starts_nothing(web, origin):
    ready(web)
    child = web.child()
    assert post(web.port, origin=origin).status == 403
    assert quiet(child)
    assert post(web.port).status == 200
    child.wait_exited()


def test_rc34_c20_a_post_needs_the_right_host_and_exactly_one_origin(web):
    ready(web)
    child = web.child()
    assert post(web.port, host="localhost:8734").status == 403
    assert post(web.port, host="evil.example").status == 403
    twice = ask(web.port, "/update", method="POST", headers=[("Origin", ORIGIN), ("Origin", "http://evil.example")])
    assert twice.status == 403
    for method in ("PUT", "DELETE", "PATCH"):
        answer = ask(web.port, "/update", method=method, headers=[("Origin", ORIGIN)])
        assert answer.status >= 400, method
    assert quiet(child)
    assert ask(web.port, "/status", host="evil.example").status == 403
    assert post(web.port).status == 200
    child.wait_exited()


def test_rc34_c20_the_security_policy_lets_the_page_ask_its_own_server_and_nothing_else(web):
    answer = ask(web.port, "/")
    policy = {
        words[0]: words[1:]
        for words in (part.split() for part in answer.header("content-security-policy").split(";")) if words
    }
    sources = set(policy.get("connect-src", policy.get("default-src", [])))
    assert sources and sources <= {"'self'", ORIGIN}, f"the page's own requests are blocked or too open: {sources}"


def test_rc34_c21_the_update_is_the_watch_command_run_by_this_python_from_this_code():
    import website_server

    command = [str(part) for part in website_server.UPDATE_COMMAND]
    assert command[0] == sys.executable
    assert Path(command[-3]) == Path(website_server.__file__).resolve().parent / "watch_run.py"
    assert command[-2:] == UPDATE


# ---------------------------------------------------------------- criterion 24: one update, shared


def test_rc34_c24_progress_moves_once_per_brand_and_a_second_post_joins(web):
    ready(web)
    child, first = starting(web)
    assert first["running"] is True and first["message"] == RUNNING
    for done in range(4):
        child.wait_at(done + 1)
        wait_for(lambda: status(web.port)["done"] == done, f"{done} brands done")
        answer = started(web.port)
        assert answer == status(web.port)
        assert (answer["running"], answer["done"], answer["total"], answer["message"]) == (True, done, 4, RUNNING)
        child.release(done + 1)
    last = finished(web.port)
    assert last["message"] == ""
    assert len(child.lines("starts")) == 1 and len(child.lines("requests")) == 4
    assert listing_rows(web.db)[(FOURTH, "f1")]["read_at"] == web.env.clock.now.isoformat()
    again = started(web.port)
    wait_for(lambda: not status(web.port)["running"], "nothing runs")
    assert len(child.lines("requests")) == 4, f"a second update so soon: {again}"


def test_rc34_c24_posts_at_the_same_moment_start_one_update(web):
    ready(web)
    child = web.child(gated=True)
    together = threading.Barrier(6)
    answers = []

    def press():
        together.wait(5)
        answers.append(post(web.port).status)

    threads = [threading.Thread(target=press) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    child.wait_at(1)
    time.sleep(0.3)
    assert answers == [200] * 6
    assert len(child.lines("starts")) == 1


def test_rc34_c29_while_the_runner_holds_the_lock_no_update_runs(web):
    ready(web)
    child = web.child()
    with held_lock(web.env.state_dir):
        started(web.port)
        finished(web.port)
        assert child.lines("requests") == []
    started(web.port)
    wait_for(lambda: len(child.lines("requests")) == 4, "with the lock free the update runs")


# ---------------------------------------------------------------- a child that goes wrong


BROKEN = {
    "crashes": "raise RuntimeError('made-up crash about {secret}')",
    "nonsense": "import sys; sys.stdout.buffer.write(b'\\xff\\x00 done 999999 {{\\n\\n' * 50); print('brand ' * 9)",
    "floods": "import sys; [print('x' * 1000) or print('y' * 1000, file=sys.stderr) for _ in range(2000)]",
    "silent": "pass",
}


@pytest.mark.parametrize("kind", [*BROKEN, "cannot-start"])
def test_rc34_c24_a_child_that_crashes_or_prints_nonsense_ends_the_update_and_the_server_goes_on(web, monkeypatch, kind):
    ready(web)
    marker = web.env.tmp_path / f"ran-{kind}"
    if kind == "cannot-start":
        command = [str(web.env.tmp_path / "no-such-program")]
    else:
        code = f"open({str(marker)!r}, 'w').close(); " if kind != "floods" else f"open({str(marker)!r}, 'w').close()\n"
        command = [sys.executable, "-c", code + BROKEN[kind].format(secret=SELLER_ID)]
    monkeypatch.setattr(web.module, "UPDATE_COMMAND", command, raising=False)
    lines_before = len(web.logged)
    answer = post(web.port)
    assert answer.status == 200
    if kind != "cannot-start":
        wait_for(marker.exists, "the child ran")
    end = finished(web.port)
    assert end["done"] <= max(end["total"], 0)
    assert ask(web.port, "/").status == 200
    wait_for(lambda: len(web.logged) > lines_before, "the update's result is logged")
    logged = "".join(web.logged[lines_before:])
    for private in (SELLER_ID, "Traceback", "title ", AUCTION):
        assert private not in logged
    assert SELLER_ID not in answer.text and SELLER_ID not in json.dumps(end)


def test_rc34_c31_the_log_and_the_update_answers_never_hold_the_seller_id(web, capfd):
    ready(web)
    capfd.readouterr()  # the daily check's own output names the listings, as it always has
    pages = pages_of_four()
    pages[UNDERCOVER] = "http"
    lines_before = len(web.logged)
    child, first = starting(web, pages, gated=False)
    end = finished(web.port)
    child.wait_exited()
    wait_for(lambda: len(web.logged) > lines_before, "the update's result is logged")
    assert child.lines("requests") == [RICK, KAPITAL, UNDERCOVER]
    said = "".join(web.logged[lines_before:]) + json.dumps([first, end, started(web.port)])
    captured = capfd.readouterr()
    for private in (SELLER_ID, "title r1", AUCTION, PHOTO, SELLER_PAGE):
        assert private not in said + captured.out + captured.err
    assert SELLER_ID in ask(web.port, "/").text and SELLER_ID in ask(web.port, "/listings").text


def test_rc34_c18_the_database_is_closed_before_the_status_is_sent(web, monkeypatch):
    import db

    ready(web)
    open_now = []
    real = sqlite3.connect

    class Tracked(sqlite3.Connection):
        def close(self):
            open_now.remove(id(self))
            super().close()

    def connect(*args, **kwargs):
        conn = real(*args, **{**kwargs, "factory": Tracked})
        open_now.append(id(conn))
        return conn

    seen = []
    send = socket.socket.sendall

    def sending(sock, *args, **kwargs):
        if sock.getsockname()[1] == web.port:
            seen.append(len(open_now))
        return send(sock, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", connect)
    monkeypatch.setattr(socket.socket, "sendall", sending)
    status(web.port)
    assert seen and set(seen) == {0}


def test_rc34_c17_an_unreadable_database_does_not_stop_the_server_on_status_or_post(web):
    ready(web)
    good = web.db.read_bytes()
    web.db.write_bytes(b"this is not a database " * 200)
    try:
        answers = [ask(web.port, "/status"), post(web.port)]
    finally:
        web.db.write_bytes(good)
    for answer in answers:
        assert answer.status in (200, 503)
        assert "Traceback" not in answer.text and str(web.env.tmp_path) not in answer.text
    finished(web.port)
    assert ask(web.port, "/").status == 200


# ---------------------------------------------------------------- criterion 19: a pull or a stop during an update


DRIVER = """
import sys, dotenv, json
from datetime import datetime
from pathlib import Path
dotenv.load_dotenv = lambda *a, **k: False
sys.path.insert(0, sys.argv[1])
import local_runner, website_server
website_server.CODE_CHECK_SECONDS = 0.1
website_server.UPDATE_COMMAND = json.loads(sys.argv[3])
now = datetime.fromisoformat(sys.argv[4])
website_server.utc_now = lambda: now
sys.exit(website_server.main(["run", "--port", sys.argv[2]]))
"""


class Updating(Running):
    """A copy of src/ serving in its own process group, as launchd starts it, with a gated update."""

    def __init__(self, tmp_path, child, now, config_path):
        self.command, self.now = json.dumps(child.command + UPDATE), now.isoformat()
        # a checkout has its config beside src/, and here it is the same one the update reads
        config = tmp_path / "checkout" / "config"
        config.mkdir(parents=True)
        (config / "watches.toml").write_bytes(config_path.read_bytes())
        super().__init__(tmp_path)

    def start(self):
        with self.output.open("wb") as out:
            self.process = subprocess.Popen(
                [sys.executable, "-c", DRIVER, str(self.src), str(self.port), self.command, self.now],
                stdout=out, stderr=subprocess.STDOUT, cwd=self.src.parent, start_new_session=True,
                env={**os.environ, "HOME": str(self.home), "PYTHONPATH": ""},
            )

    def kill_group(self):
        """What launchd does with whatever is left of a job."""
        try:
            os.killpg(self.process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass


@pytest.fixture
def updating(four):
    assert four.check(DAY1) == 0
    add_test_login(four.db)  # RC-37a: this server runs in its own process, without serving()
    four.clock.forward(hours=1)
    child = Child(four.tmp_path / "gated", four.config_path, pages=pages_of_four(), now=four.clock.now, gated=True)
    server = Updating(four.tmp_path, child, four.clock.now, four.config_path)
    server.child, server.state_dir = child, four.state_dir
    try:
        server.wait_until_serving()
        assert post(server.port).status == 200
        child.wait_at(1)
        yield server
    finally:
        child.release()
        server.kill_group()
        server.stop()


def test_rc34_c19_a_changed_python_file_ends_the_server_only_after_the_running_update(updating):
    path = updating.src / "watch" / "website.py"
    path.write_text(path.read_text(encoding="utf-8") + "\n# pulled\n", encoding="utf-8")
    time.sleep(0.8)  # several looks at the code
    assert updating.process.poll() is None, "it left while an update was running"
    assert updating.child.lines("exited") == []
    updating.child.release()
    assert updating.wait_until_ended() == 0, updating.output.read_text()
    assert len(updating.child.lines("exited")) == 1, "the update was cut off"
    assert len(updating.child.lines("requests")) == 4
    assert lock_is_free(updating.state_dir)
    log = updating.log.read_text(encoding="utf-8").lower()
    assert "start" in log and "stop" in log
    for private in (SELLER_ID.lower(), "title r1", AUCTION):
        assert private not in log + updating.output.read_text().lower()


def test_rc34_c19_a_stop_during_an_update_leaves_no_update_running(updating):
    updating.process.send_signal(signal.SIGTERM)
    updating.wait_until_ended()
    # before kill_group, which would hide it: an update that survived the stop
    # would hold the lock and write during a database upgrade
    assert not alive(updating.child.lines("starts")[0])
    assert lock_is_free(updating.state_dir)
    assert "stop" in updating.log.read_text(encoding="utf-8").lower()


def test_rc34_c19_a_stop_while_waiting_to_load_new_code_ends_the_update_too(updating):
    path = updating.src / "watch" / "website.py"
    path.write_text(path.read_text(encoding="utf-8") + "\n# pulled\n", encoding="utf-8")
    time.sleep(0.8)  # it has seen the change and waits for the update
    assert updating.process.poll() is None
    updating.process.send_signal(signal.SIGTERM)
    updating.wait_until_ended()
    assert not alive(updating.child.lines("starts")[0])


# ---------------------------------------------------------------- after the review: an update that does not end


STUBBORN = """
import os, signal, sys, time
signal.signal(signal.SIGTERM, signal.SIG_IGN)
with open(sys.argv[1] + ".new", "w") as file:
    file.write(str(os.getpid()))
os.rename(sys.argv[1] + ".new", sys.argv[1])
time.sleep(120)
"""


def stubborn(web, monkeypatch):
    """An update that hangs and ignores SIGTERM. Returns a function that waits for its process ID."""
    ready(web)
    marker = web.env.tmp_path / "stubborn-pid"
    monkeypatch.setattr(web.module, "UPDATE_COMMAND", [sys.executable, "-c", STUBBORN, str(marker)])
    return lambda: wait_for(lambda: marker.exists() and marker.read_text(), "the update hangs")


def test_rc34_a_stop_ends_an_update_that_ignores_sigterm(web, monkeypatch):
    pid = stubborn(web, monkeypatch)
    monkeypatch.setattr(web.module, "UPDATE_STOP_SECONDS", 0.3)
    assert started(web.port)["running"]
    child = pid()
    try:
        web.server.updater.stop()
        wait_for(lambda: not alive(child), "the update is gone", timeout=5)
    finally:
        if alive(child):
            os.kill(int(child), signal.SIGKILL)


def test_rc34_an_update_that_hangs_is_ended_after_a_limit(web, monkeypatch):
    # after the update's own 20 minutes, which it checks between brands
    assert 20 * 60 < web.module.UPDATE_KILL_SECONDS <= 40 * 60
    pid = stubborn(web, monkeypatch)
    monkeypatch.setattr(web.module, "UPDATE_KILL_SECONDS", 4)  # time enough for the process to start
    assert started(web.port)["running"]
    child = None
    try:
        child = pid()
        wait_for(lambda: not status(web.port)["running"], "the update is over", timeout=30)
        assert not alive(child)
    finally:
        if child and alive(child):
            os.kill(int(child), signal.SIGKILL)


def test_rc34_a_server_that_is_leaving_starts_no_update(web):
    ready(web)
    child = web.child()
    web.server.updater.close()
    assert not started(web.port)["running"]
    assert quiet(child)


def test_rc34_with_a_dry_run_the_server_starts_no_update(web, monkeypatch):
    ready(web)
    child = web.child()
    monkeypatch.setenv("RAINCHECK_DRY_RUN", "true")
    answer = started(web.port)
    assert (answer["running"], answer["message"]) == (False, "")
    assert quiet(child)
