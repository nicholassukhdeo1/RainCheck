"""RC-25 criteria 47 to 52: the launchd property list, install, and uninstall (launchctl never runs)."""
import os
import plistlib
import subprocess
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
    """Criterion 51 as amended by D69: bootout first, then bootstrap."""
    settings = _install_settings(lr, settings, tmp_path)
    commands = RecordingCommands()
    assert call_main(lr, ["install"], settings=settings, run_command=commands) == 0
    path = _plist_path(settings)
    assert plistlib.loads(path.read_bytes())["Label"] == LABEL
    assert commands.commands == [
        ["launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}"],
        ["launchctl", "bootstrap", f"gui/{os.getuid()}", str(path)],
    ]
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


# ---- Review amendment: criteria 72 to 74 -----------------------------------------------------------


def test_rc25_c72_install_boots_out_before_it_writes_the_plist(lr, settings, tmp_path):
    """Criterion 72: at the moment of bootout the old plist is still there; bootstrap sees the new one."""
    settings = _install_settings(lr, settings, tmp_path)
    path = _plist_path(settings)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"OLD PLIST")
    seen = {}

    def on_call(verb):
        seen[verb] = path.read_bytes() if path.exists() else None

    commands = ScriptedCommands(on_call=on_call)
    assert call_main(lr, ["install"], settings=settings, run_command=commands) == 0
    assert seen["bootout"] == b"OLD PLIST"
    assert plistlib.loads(seen["bootstrap"])["Label"] == LABEL


def test_rc25_c72_install_continues_when_bootout_says_not_loaded(lr, settings, tmp_path):
    """Criterion 72: a non-zero bootout (not loaded) does not stop install."""
    settings = _install_settings(lr, settings, tmp_path)
    commands = ScriptedCommands(returncodes={"bootout": 3})
    assert call_main(lr, ["install"], settings=settings, run_command=commands) == 0
    assert [command[1] for command in commands.commands] == ["bootout", "bootstrap"]
    assert _plist_path(settings).exists()


def test_rc25_c72_a_failed_bootstrap_exits_1_and_says_to_run_install_again(lr, settings, tmp_path, capsys):
    """Criterion 72: bootstrap failure gives exit 1 and a message to run install again."""
    settings = _install_settings(lr, settings, tmp_path)
    commands = ScriptedCommands(returncodes={"bootstrap": 5})
    assert call_main(lr, ["install"], settings=settings, run_command=commands) == 1
    captured = capsys.readouterr()
    message = (captured.out + captured.err).lower()
    assert "install" in message and "again" in message


def test_rc25_c72_running_install_twice_succeeds(lr, settings, tmp_path):
    """Criterion 72: installing over an installed copy works and boots out each time."""
    settings = _install_settings(lr, settings, tmp_path)
    commands = ScriptedCommands()
    assert call_main(lr, ["install"], settings=settings, run_command=commands) == 0
    assert call_main(lr, ["install"], settings=settings, run_command=commands) == 0
    assert [command[1] for command in commands.commands] == ["bootout", "bootstrap", "bootout", "bootstrap"]


@pytest.mark.parametrize("verb", ["bootout", "bootstrap"])
@pytest.mark.parametrize(
    "error",
    [subprocess.TimeoutExpired(["launchctl"], 30), FileNotFoundError("launchctl"), OSError("boom")],
    ids=["timeout", "missing-launchctl", "oserror"],
)
def test_rc25_c73_install_survives_launchctl_raising(lr, settings, tmp_path, capsys, verb, error):
    """Criterion 73: TimeoutExpired or OSError from launchctl gives exit 1 and one error line, no traceback."""
    settings = _install_settings(lr, settings, tmp_path)
    commands = ScriptedCommands(raises={verb: error})
    assert call_main(lr, ["install"], settings=settings, run_command=commands) == 1
    captured = capsys.readouterr()
    assert "Traceback" not in captured.out + captured.err
    assert len([line for line in captured.err.splitlines() if line.strip()]) == 1


@pytest.mark.parametrize(
    "error",
    [subprocess.TimeoutExpired(["launchctl"], 30), FileNotFoundError("launchctl"), OSError("boom")],
    ids=["timeout", "missing-launchctl", "oserror"],
)
def test_rc25_c73_a_failed_uninstall_exits_1_and_keeps_the_plist(lr, settings, tmp_path, capsys, error):
    """Criterion 73: uninstall with a raising launchctl exits 1, prints one line, and keeps the plist."""
    settings = _install_settings(lr, settings, tmp_path)
    call_main(lr, ["install"], settings=settings, run_command=ScriptedCommands())
    capsys.readouterr()
    commands = ScriptedCommands(raises={"bootout": error})
    assert call_main(lr, ["uninstall"], settings=settings, run_command=commands) == 1
    captured = capsys.readouterr()
    assert "Traceback" not in captured.out + captured.err
    assert len([line for line in captured.err.splitlines() if line.strip()]) == 1
    assert _plist_path(settings).exists()


@pytest.mark.parametrize("protected", ["Desktop", "Documents", "Downloads"])
def test_rc25_c74_install_refuses_when_the_protected_folder_is_a_symlink(
    lr, settings, tmp_path, capsys, protected
):
    """Criterion 74: ~/Desktop (etc.) is a symlink and the checkout is inside its target."""
    target = tmp_path / "elsewhere" / protected
    repo = target / "RainCheck"
    repo.mkdir(parents=True)
    Path(settings.home).mkdir(parents=True)
    (Path(settings.home) / protected).symlink_to(target)
    linked = lr.Settings(
        state_dir=settings.state_dir,
        log_dir=settings.log_dir,
        repo_root=repo,
        local_zone=settings.local_zone,
        home=settings.home,
    )
    commands = RecordingCommands()
    assert call_main(lr, ["install"], settings=linked, run_command=commands) == 1
    captured = capsys.readouterr()
    assert "README" in captured.out + captured.err
    assert not _plist_path(linked).exists()
    assert commands.commands == []
