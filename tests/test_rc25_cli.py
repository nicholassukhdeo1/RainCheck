"""RC-25 criteria 53 to 57: the command line, isolation, and the no-AWS rule."""
import ast
import os
from pathlib import Path

import pytest

from rc25_helpers import *  # noqa: F401,F403

SRC = Path(__file__).resolve().parents[1] / "src" / "local_runner.py"


def _run(lr, settings, argv, executor, now):
    return call_main(
        lr,
        argv,
        settings=settings,
        clock=lambda: now,
        execute=executor,
        notify=FakeNotifier(),
        preflight=no_preflight_problem,
    )


def test_rc25_c53_run_before_opening_does_nothing(lr, settings, watch_cfg):
    executor = FakeExecutor(lr)
    assert _run(lr, settings, ["run"], executor, dec20(18, 59)) == 0
    assert executor.names == []


def test_rc25_c53_run_now_executes_pending_jobs_before_opening(lr, settings, watch_cfg):
    executor = FakeExecutor(lr)
    assert _run(lr, settings, ["run", "--now"], executor, dec20(18, 59)) == 0
    assert executor.names == ["ebay", "deals", "watch-103538"]


def test_rc25_c54_status_prints_window_and_one_line_per_job_without_the_lock(
    lr, settings, watch_cfg, capsys
):
    import fcntl

    write_stamp(settings, DAY, "deals", outcome="ok")
    settings.state_dir.mkdir(parents=True, exist_ok=True)
    fd = os.open(settings.state_dir / "runner.lock", os.O_CREAT | os.O_RDWR)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        executor = FakeExecutor(lr)
        code = _run(lr, settings, ["status"], executor, dec20(19, 30))
    finally:
        os.close(fd)
    out = capsys.readouterr().out
    assert code == 0
    assert executor.names == []
    assert "2026-12-20" in out
    assert "19:00" in out
    assert "00:00" in out
    assert "ebay: pending" in out
    assert "deals: done ok" in out
    assert "watch-103538: pending" in out


def test_rc25_c55_unknown_command_exits_2_with_usage(lr, capsys):
    with pytest.raises(SystemExit) as outcome:
        lr.main(["frobnicate"])
    assert outcome.value.code == 2
    assert "usage" in capsys.readouterr().err.lower()


def test_rc25_c56_runner_imports_nothing_from_aws():
    tree = ast.parse(SRC.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert not imported & {"boto3", "botocore", "lambda_handler"}


def test_rc25_c57_tests_run_with_runner_folders_in_tmp_path(tmp_path, request):
    assert Path(os.environ["RAINCHECK_STATE_DIR"]).is_relative_to(tmp_path)
    assert Path(os.environ["RAINCHECK_LOG_DIR"]).is_relative_to(tmp_path)
    assert "RAINCHECK_LOCAL_JOBS" not in os.environ
    assert "_guard_real_runner_locations" in request.fixturenames


def test_rc25_settings_fall_back_to_defaults_for_empty_variables(lr, tmp_path):
    home = tmp_path / "home"
    settings = lr.load_settings({"RAINCHECK_STATE_DIR": "", "RAINCHECK_LOG_DIR": ""}, home=home)
    assert Path(settings.state_dir) == home / "Library" / "Application Support" / "RainCheck"
    assert Path(settings.log_dir) == home / "Library" / "Logs" / "RainCheck"
    custom = lr.load_settings(
        {"RAINCHECK_STATE_DIR": str(tmp_path / "s"), "RAINCHECK_LOG_DIR": str(tmp_path / "l")}, home=home
    )
    assert Path(custom.state_dir) == tmp_path / "s"
    assert Path(custom.log_dir) == tmp_path / "l"
