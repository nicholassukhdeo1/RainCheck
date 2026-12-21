"""RC-25 criteria 41 to 46: the real executor runs real child processes (no network, no email)."""
import ast
import os
import re
import sys
import textwrap
import time
from pathlib import Path

from rc25_helpers import *  # noqa: F401,F403

SRC = Path(__file__).resolve().parents[1] / "src" / "local_runner.py"


def _script(tmp_path, body, name="child.py"):
    path = tmp_path / name
    path.write_text(textwrap.dedent(body), encoding="utf-8")
    return path


def _job(lr, tmp_path, script, name="probe"):
    return lr.Job(name=name, argv=[sys.executable, str(script)], cwd=tmp_path)


def _log_between(settings, name):
    text = read_log(settings)
    start = re.search(rf"^--- \S+ start {re.escape(name)} ---$", text, re.M)
    end = re.search(rf"^--- \S+ end {re.escape(name)} exit=(\S+) ---$", text, re.M)
    assert start and end, text
    return text[start.end():end.start()], end.group(1)


def test_rc25_c41_output_is_appended_between_the_start_and_end_lines(lr, settings, tmp_path):
    script = _script(tmp_path, "print('hello')\n")
    result = lr.make_executor(settings, timeout_seconds=30)(_job(lr, tmp_path, script))
    assert result.exit_code == 0
    assert result.timed_out is False
    between, code = _log_between(settings, "probe")
    assert "hello" in between
    assert code == "0"


def test_rc25_c42_a_nonzero_exit_is_reported_and_logged(lr, settings, tmp_path):
    script = _script(tmp_path, "import sys\nsys.exit(3)\n")
    result = lr.make_executor(settings, timeout_seconds=30)(_job(lr, tmp_path, script))
    assert result.exit_code == 3
    _, code = _log_between(settings, "probe")
    assert code == "3"


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_rc25_c43_a_timeout_stops_the_child_and_its_process_group(lr, settings, tmp_path):
    pid_file = tmp_path / "grandchild.pid"
    script = _script(
        tmp_path,
        f"""
        import subprocess, sys, time
        grandchild = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
        open({str(pid_file)!r}, "w").write(str(grandchild.pid))
        time.sleep(120)
        """,
    )
    result = lr.make_executor(settings, timeout_seconds=2)(_job(lr, tmp_path, script))
    assert result.timed_out is True
    assert result.exit_code is None
    _, code = _log_between(settings, "probe")
    assert code == "timeout"
    pid = int(pid_file.read_text())
    deadline = time.monotonic() + 10
    while _alive(pid) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not _alive(pid)


def test_rc25_c44_output_tail_is_the_last_20_lines_of_this_child_only(lr, settings, tmp_path):
    settings.log_dir.mkdir(parents=True)
    (settings.log_dir / "runner.log").write_text("OLD LINE FROM EARLIER\n", encoding="utf-8")
    script = _script(
        tmp_path,
        """
        for number in range(1, 30):
            print(f"line {number}")
        print("last\\x1bline")
        """,
    )
    result = lr.make_executor(settings, timeout_seconds=30)(_job(lr, tmp_path, script))
    lines = result.output_tail.splitlines()
    assert len(lines) == 20
    assert "OLD LINE" not in result.output_tail
    assert lines[0] == "line 11"
    assert lines[-1] == "last line"
    assert "\x1b" not in result.output_tail


def test_rc25_c45_a_missing_executable_is_reported_not_raised(lr, settings, tmp_path):
    job = lr.Job(name="probe", argv=[str(tmp_path / "does-not-exist")], cwd=tmp_path)
    result = lr.make_executor(settings, timeout_seconds=30)(job)
    assert result.exit_code is None
    assert result.timed_out is False
    assert "FileNotFoundError" in result.output_tail


def test_rc25_c46_logs_are_appended_never_truncated(lr, settings, tmp_path):
    execute = lr.make_executor(settings, timeout_seconds=30)
    execute(_job(lr, tmp_path, _script(tmp_path, "print('first attempt')\n", "one.py"), name="one"))
    execute(_job(lr, tmp_path, _script(tmp_path, "print('second attempt')\n", "two.py"), name="two"))
    log = read_log(settings)
    assert "first attempt" in log
    assert "second attempt" in log
    assert log.index("first attempt") < log.index("second attempt")


def test_rc25_c46_the_runner_never_truncates_a_file(lr):
    tree = ast.parse(SRC.read_text(encoding="utf-8"))
    truncating = [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "truncate"
    ]
    assert truncating == []
