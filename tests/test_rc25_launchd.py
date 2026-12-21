"""RC-25 criteria 47 to 52: the launchd property list, install, and uninstall (launchctl never runs)."""
import os
import plistlib
from pathlib import Path

import pytest

from rc25_helpers import *  # noqa: F401,F403


def _render(lr, tmp_path, python=None):
    python = python or (tmp_path / "venv" / "bin" / "python")
    return plistlib.loads(
        lr.render_plist(python=python, repo_root=tmp_path / "repo", log_dir=tmp_path / "logs")
    )


def test_rc25_c47_plist_label_working_directory_and_arguments(lr, tmp_path):
    link = tmp_path / "venv" / "bin" / "python"
    link.parent.mkdir(parents=True)
    link.symlink_to(sys_executable())
    plist = _render(lr, tmp_path, python=link)
    assert plist["Label"] == LABEL
    assert plist["RunAtLoad"] is True
    assert plist["WorkingDirectory"] == str(tmp_path / "repo")
    assert plist["ProgramArguments"] == [str(link), str(tmp_path / "repo" / "src" / "local_runner.py"), "run"]


def sys_executable():
    import sys

    return sys.executable


def test_rc25_c48_schedule_is_every_hour_on_the_hour_with_no_interval_or_keepalive(lr, tmp_path):
    plist = _render(lr, tmp_path)
    assert plist["StartCalendarInterval"] == [{"Minute": 0}]
    assert "StartInterval" not in plist
    assert "KeepAlive" not in plist


def test_rc25_c49_stdout_and_stderr_go_to_launchd_log(lr, tmp_path):
    plist = _render(lr, tmp_path)
    expected = str(tmp_path / "logs" / "launchd.log")
    assert plist["StandardOutPath"] == expected
    assert plist["StandardErrorPath"] == expected


def test_rc25_c50_plist_has_no_environment_or_secrets(lr, tmp_path):
    raw = lr.render_plist(python=tmp_path / "py", repo_root=tmp_path / "repo", log_dir=tmp_path / "logs")
    assert "EnvironmentVariables" not in plistlib.loads(raw)
    text = raw.decode("utf-8")
    for word in ("PASSWORD", "SECRET", "CLIENT_ID"):
        assert word not in text


def _install_settings(lr, settings, tmp_path):
    checkout = tmp_path / "checkouts" / "RainCheck"
    checkout.mkdir(parents=True)
    return lr.Settings(
        state_dir=settings.state_dir,
        log_dir=settings.log_dir,
        repo_root=checkout,
        local_zone=settings.local_zone,
        home=settings.home,
    )


def _plist_path(settings):
    return Path(settings.home) / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def test_rc25_c51_install_writes_the_plist_and_bootstraps_it(lr, settings, tmp_path):
    settings = _install_settings(lr, settings, tmp_path)
    commands = RecordingCommands()
    assert call_main(lr, ["install"], settings=settings, run_command=commands) == 0
    path = _plist_path(settings)
    assert plistlib.loads(path.read_bytes())["Label"] == LABEL
    assert commands.commands == [["launchctl", "bootstrap", f"gui/{os.getuid()}", str(path)]]
    assert settings.log_dir.is_dir()


def test_rc25_c51_uninstall_boots_out_deletes_the_plist_and_keeps_state(lr, settings, tmp_path):
    settings = _install_settings(lr, settings, tmp_path)
    call_main(lr, ["install"], settings=settings, run_command=RecordingCommands())
    write_stamp(settings, DAY, "ebay")
    settings.log_dir.mkdir(parents=True, exist_ok=True)
    (settings.log_dir / "runner.log").write_text("keep me\n", encoding="utf-8")
    commands = RecordingCommands(returncode=3)  # launchctl says "not loaded"
    assert call_main(lr, ["uninstall"], settings=settings, run_command=commands) == 0
    assert commands.commands == [["launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}"]]
    assert not _plist_path(settings).exists()
    assert stamp_path(settings, DAY, "ebay").exists()
    assert (settings.log_dir / "runner.log").read_text(encoding="utf-8") == "keep me\n"


@pytest.mark.parametrize(
    "protected", ["Desktop", "Documents", "Downloads", "Library/Mobile Documents"]
)
def test_rc25_c52_install_refuses_privacy_protected_folders(lr, settings, tmp_path, capsys, protected):
    repo = Path(settings.home) / protected / "RainCheck"
    repo.mkdir(parents=True)
    protected_settings = lr.Settings(
        state_dir=settings.state_dir,
        log_dir=settings.log_dir,
        repo_root=repo,
        local_zone=settings.local_zone,
        home=settings.home,
    )
    commands = RecordingCommands()
    assert call_main(lr, ["install"], settings=protected_settings, run_command=commands) == 1
    captured = capsys.readouterr()
    assert "README" in captured.out + captured.err
    assert not _plist_path(protected_settings).exists()
    assert commands.commands == []
