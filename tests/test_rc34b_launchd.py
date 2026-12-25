"""RC-34b: the website's launchd agent, its log, and the restart after a pull (criterion 19).

launchctl is never called: install and uninstall get a recording stand-in.
The restart tests run a copy of src/ from a temporary folder as a real process on a free port.
"""
import os
import plistlib
import shutil
import signal
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from rc25_helpers import RecordingCommands
from rc34b_helpers import add_test_login, ROOT, ask, make_db, row, store, SELLER_ID, AUCTION

LABEL = "com.raincheck.website"


@pytest.fixture
def settings(tmp_path):
    import local_runner

    return local_runner.Settings(
        state_dir=tmp_path / "state", log_dir=tmp_path / "logs", repo_root=tmp_path / "home" / "checkout",
        local_zone=local_runner.system_zone({"TZ": "UTC"}), home=tmp_path / "home",
    )


def agent(settings):
    return Path(settings.home) / "Library" / "LaunchAgents" / f"{LABEL}.plist"


# ---------------------------------------------------------------- the agent


def test_rc34_c19_install_adds_an_agent_that_starts_at_login_restarts_and_points_at_the_main_checkout(settings):
    import website_server

    commands = RecordingCommands()
    settings.repo_root.mkdir(parents=True)
    assert website_server.main(["install"], settings=settings, run_command=commands) == 0

    plist = plistlib.loads(agent(settings).read_bytes())
    assert plist["Label"] == LABEL
    assert plist["RunAtLoad"] is True
    assert plist["KeepAlive"] is True
    assert plist["ProgramArguments"] == [sys.executable, str(settings.repo_root / "src" / "website_server.py"), "run"]
    assert plist["WorkingDirectory"] == str(settings.repo_root)
    assert "EnvironmentVariables" not in plist
    for key in ("StandardOutPath", "StandardErrorPath"):
        assert Path(plist[key]).parent == settings.log_dir
    assert settings.log_dir.is_dir()
    domain = f"gui/{os.getuid()}"
    assert commands.commands == [
        ["launchctl", "bootout", f"{domain}/{LABEL}"],
        ["launchctl", "bootstrap", domain, str(agent(settings))],
    ]


def test_rc34_c19_uninstall_removes_only_the_websites_agent(settings):
    import website_server

    settings.repo_root.mkdir(parents=True)
    runners = agent(settings).with_name("com.raincheck.local-runner.plist")
    runners.parent.mkdir(parents=True)
    runners.write_text("the runner's agent")
    website_server.main(["install"], settings=settings, run_command=RecordingCommands())
    commands = RecordingCommands()
    assert website_server.main(["uninstall"], settings=settings, run_command=commands) == 0
    assert not agent(settings).exists()
    assert commands.commands == [["launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}"]]
    assert runners.read_text() == "the runner's agent"


def test_rc34_c19_install_refuses_a_folder_that_launchd_cannot_read(settings, capsys):
    import dataclasses

    import website_server

    inside = dataclasses.replace(settings, repo_root=settings.home / "Desktop" / "RainCheck")
    inside.repo_root.mkdir(parents=True)
    commands = RecordingCommands()
    assert website_server.main(["install"], settings=inside, run_command=commands) != 0
    assert commands.commands == [] and not agent(inside).exists()


def test_rc34_c19_a_taken_port_is_logged_and_the_default_address_is_127_0_0_1_port_8734(settings, monkeypatch):
    """bind is replaced, so nothing is ever bound to 8734."""
    import website_server

    asked = []

    def taken(sock, address):
        asked.append(address)
        raise OSError(48, "Address already in use")

    monkeypatch.setattr(socket.socket, "bind", taken)
    assert website_server.main(["run"], settings=settings) != 0
    assert asked == [("127.0.0.1", 8734)]
    log = (settings.log_dir / "website.log").read_text(encoding="utf-8")
    assert "8734" in log or "in use" in log.lower()


# ---------------------------------------------------------------- the running server


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


# runs the copy's `run` command, looking for changed code every 0.1 seconds instead of every few seconds
START = """
import sys, dotenv
dotenv.load_dotenv = lambda *a, **k: False
sys.path.insert(0, sys.argv[1])
import website_server
assert 0 < website_server.CODE_CHECK_SECONDS <= 10, website_server.CODE_CHECK_SECONDS
website_server.CODE_CHECK_SECONDS = 0.1
sys.exit(website_server.main(["run", "--port", sys.argv[2]]))
"""


class Running:
    def __init__(self, tmp_path):
        self.src = tmp_path / "checkout" / "src"
        shutil.copytree(ROOT / "src", self.src, ignore=shutil.ignore_patterns("__pycache__", "*.db", ".env*"))
        self.log = tmp_path / "runner_logs" / "website.log"
        self.port = free_port()
        assert self.port != 8734
        self.output = tmp_path / "process.out"
        self.home = tmp_path / "home"
        self.home.mkdir()
        self.start()

    def start(self):
        with self.output.open("wb") as out:
            self.process = subprocess.Popen(
                [sys.executable, "-c", START, str(self.src), str(self.port)],
                stdout=out, stderr=subprocess.STDOUT, cwd=self.src.parent,
                env={**os.environ, "HOME": str(self.home), "PYTHONPATH": ""},
            )

    def wait_until_serving(self):
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            assert self.process.poll() is None, self.output.read_text()
            try:
                return ask(self.port, "/", timeout=2)
            except OSError:  # refused; a busy Mac also answers "Invalid argument" before anything listens
                time.sleep(0.05)
        pytest.fail("the server did not start")

    def wait_until_ended(self):
        try:
            return self.process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            pytest.fail("the server is still running")

    def stop(self):
        if self.process.poll() is None:
            self.process.kill()
            self.process.wait(timeout=5)


@pytest.fixture
def running(tmp_path):
    database = make_db()
    # the process has the real clock, so the listing must end far in the future
    store(database, row("a1", end=datetime(2099, 1, 1, tzinfo=timezone.utc)))
    add_test_login(database)  # RC-37a: the listings are shown to the admin
    server = Running(tmp_path)
    try:
        server.wait_until_serving()
        yield server
    finally:
        server.stop()


def change_existing(src):
    path = src / "watch" / "website.py"
    path.write_text(path.read_text(encoding="utf-8") + "\n# pulled\n", encoding="utf-8")


def add_new(src):
    (src / "watch" / "just_pulled.py").write_text("# new after a pull\n", encoding="utf-8")


@pytest.mark.parametrize("change", [change_existing, add_new])
def test_rc34_c19_a_changed_python_file_ends_the_server(running, change):
    # without a change it keeps serving, also after many looks at the code
    time.sleep(0.5)
    assert running.process.poll() is None
    assert ask(running.port, "/", timeout=5).status == 200
    change(running.src)
    assert running.wait_until_ended() == 0, running.output.read_text()
    assert "stop" in running.log.read_text(encoding="utf-8").lower()


def test_rc34_c19_the_log_has_start_and_stop_and_no_seller_id_title_or_address(running):
    assert SELLER_ID in ask(running.port, "/", timeout=5).text
    ask(running.port, f"/seller/{SELLER_ID}?t=1", timeout=5)
    ask(running.port, "/", host=f"{SELLER_ID}.example", timeout=5)
    running.process.send_signal(signal.SIGTERM)  # what launchctl bootout sends
    running.wait_until_ended()
    log = running.log.read_text(encoding="utf-8")
    assert "start" in log.lower() and "stop" in log.lower()
    for text in (log, running.output.read_text()):
        for private in (SELLER_ID, "title a1", AUCTION, "Traceback"):
            assert private not in text


# ---------------------------------------------------------------- docs


def test_rc34_c19_the_docs_say_how_to_open_the_page_and_where_the_server_is():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for text in ("http://127.0.0.1:8734/", "website_server.py install", "website_server.py uninstall", "website.log"):
        assert text in readme, text
    for name in ("CLAUDE.md", "AGENTS.md"):
        assert "website_server.py" in (ROOT / name).read_text(encoding="utf-8"), name


def test_rc34_a_file_changed_while_the_server_was_still_loading_counts_as_a_change(running):
    # website.py is imported after the snapshot, so changing db.py from inside it falls in that gap
    running.stop()
    page = running.src / "watch" / "website.py"
    db_file = running.src / "db.py"
    page.write_text(
        page.read_text(encoding="utf-8")
        + f"\nfrom pathlib import Path as _P\n_f = _P({str(db_file)!r})\n"
        + "if not _f.read_text(encoding='utf-8').endswith('# pulled\\n'):\n"
        + "    _f.write_text(_f.read_text(encoding='utf-8') + '# pulled\\n', encoding='utf-8')\n",
        encoding="utf-8",
    )
    running.start()
    assert running.wait_until_ended() == 0
