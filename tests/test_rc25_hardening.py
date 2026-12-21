"""RC-25 criteria 70 and 71: unusable folders do not crash the runner, and system_zone reads TZ and /etc/localtime."""
import datetime as dt
import os
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from rc25_helpers import *  # noqa: F401,F403


# ---- Criterion 70: unwritable log folder, unusable state folder or lock file ----------------------


def test_rc25_c70_an_unwritable_log_folder_does_not_crash_the_run(lr, settings, watch_cfg, capsys):
    """Criterion 70: runner lines go to stderr, jobs still run, and problems are still emailed."""
    settings.log_dir.parent.mkdir(parents=True, exist_ok=True)
    settings.log_dir.write_text("a file where the log folder should be", encoding="utf-8")
    executor, notifier = FakeExecutor(lr, {"deals": [1]}), FakeNotifier()
    code = attempt(lr, settings, dec20(19, 0), executor, notifier)
    assert executor.names == ["ebay", "deals", "watch-103538"]
    assert code == 1
    assert [notice.job for notice in notifier.notices] == ["deals"]
    assert capsys.readouterr().err.strip() != ""


def test_rc25_c70_run_through_main_survives_an_unwritable_log_folder(lr, settings, watch_cfg, capsys):
    """Criterion 70: the same through `main(["run"])`, the way launchd starts it."""
    settings.log_dir.parent.mkdir(parents=True, exist_ok=True)
    settings.log_dir.write_text("not a folder", encoding="utf-8")
    notifier = FakeNotifier()
    code = call_main(
        lr,
        ["run"],
        settings=settings,
        clock=lambda: dec20(19, 0),
        execute=FakeExecutor(lr, {"ebay": [1]}),
        notify=notifier,
        preflight=no_preflight_problem,
    )
    assert code == 1
    assert [notice.job for notice in notifier.notices] == ["ebay"]
    assert capsys.readouterr().err.strip() != ""


def _expected_error_class(path):
    try:
        os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    except OSError as error:
        return type(error).__name__
    raise AssertionError("the path was expected to be unusable")


def _unusable_state(settings, how):
    if how == "state-folder-is-a-file":
        settings.state_dir.parent.mkdir(parents=True, exist_ok=True)
        settings.state_dir.write_text("a file, not a folder", encoding="utf-8")
        return settings.state_dir / "runner.lock"
    settings.state_dir.mkdir(parents=True)
    (settings.state_dir / "runner.lock").mkdir()  # a folder where the lock file should be
    return settings.state_dir / "runner.lock"


@pytest.mark.parametrize("how", ["state-folder-is-a-file", "lock-file-is-a-folder"])
def test_rc25_c70_an_unusable_state_folder_or_lock_file_is_a_preflight_notice(
    lr, settings, watch_cfg, how
):
    """Criterion 70: one preflight notice naming the error class, no job runs, exit code 1."""
    lock_path = _unusable_state(settings, how)
    expected_class = _expected_error_class(lock_path)
    executor, notifier = FakeExecutor(lr), FakeNotifier()
    code = attempt(lr, settings, dec20(19, 0), executor, notifier)
    assert code == 1
    assert executor.names == []
    assert [notice.job for notice in notifier.notices] == ["preflight"]
    assert expected_class in notifier.notices[0].output_tail


# ---- Criterion 71: system_zone ------------------------------------------------------------------

TOKYO_ZONEINFO = Path("/usr/share/zoneinfo/Asia/Tokyo")


@pytest.mark.parametrize("value", ["Asia/Tokyo", ":Asia/Tokyo"])
def test_rc25_c71_tz_name_with_or_without_a_leading_colon(lr, tmp_path, value):
    """Criterion 71: TZ=Asia/Tokyo and TZ=:Asia/Tokyo name the zone."""
    zone = lr.system_zone({"TZ": value}, localtime_path=tmp_path / "no-such-localtime")
    assert isinstance(zone, ZoneInfo)
    assert zone.key == "Asia/Tokyo"


@pytest.mark.skipif(not TOKYO_ZONEINFO.exists(), reason="no system zoneinfo file")
def test_rc25_c71_tz_as_an_absolute_zoneinfo_path(lr, tmp_path):
    """Criterion 71: TZ=/usr/share/zoneinfo/Asia/Tokyo names the zone."""
    zone = lr.system_zone({"TZ": str(TOKYO_ZONEINFO)}, localtime_path=tmp_path / "no-such-localtime")
    assert isinstance(zone, ZoneInfo)
    assert zone.key == "Asia/Tokyo"


def _localtime_link(tmp_path, zone_name):
    target = tmp_path / "usr" / "share" / "zoneinfo" / Path(zone_name)
    target.parent.mkdir(parents=True)
    target.write_bytes(b"not a real zone file; only the path matters")
    link = tmp_path / "etc_localtime"
    link.symlink_to(target)
    return link


def test_rc25_c71_without_tz_the_localtime_symlink_names_the_zone(lr, tmp_path):
    """Criterion 71: no TZ, so the injectable localtime symlink path decides."""
    zone = lr.system_zone({}, localtime_path=_localtime_link(tmp_path, "Asia/Tokyo"))
    assert isinstance(zone, ZoneInfo)
    assert zone.key == "Asia/Tokyo"


def test_rc25_c71_an_empty_tz_falls_through_to_the_localtime_symlink(lr, tmp_path):
    """Criterion 71: an empty TZ counts as unset."""
    zone = lr.system_zone({"TZ": ""}, localtime_path=_localtime_link(tmp_path, "Asia/Tokyo"))
    assert zone.key == "Asia/Tokyo"


def test_rc25_c71_an_unknown_tz_falls_through_to_the_localtime_symlink(lr, tmp_path):
    """Criterion 71: an unusable TZ is not fatal; the symlink is tried next."""
    zone = lr.system_zone({"TZ": "Not/AZone"}, localtime_path=_localtime_link(tmp_path, "Asia/Tokyo"))
    assert zone.key == "Asia/Tokyo"


def test_rc25_c71_with_nothing_usable_it_returns_the_current_fixed_offset(lr, tmp_path):
    """Criterion 71: no TZ and no usable localtime path gives today's fixed offset."""
    zone = lr.system_zone({}, localtime_path=tmp_path / "missing")
    assert isinstance(zone, dt.tzinfo)
    now = dt.datetime.now(dt.timezone.utc)
    assert now.astimezone(zone).utcoffset() == now.astimezone().utcoffset()


def test_rc25_c71_a_localtime_path_that_does_not_name_a_zone_gives_the_fixed_offset(lr, tmp_path):
    """Criterion 71: a symlink with no zoneinfo part is not usable."""
    target = tmp_path / "plain_file"
    target.write_text("x", encoding="utf-8")
    link = tmp_path / "etc_localtime"
    link.symlink_to(target)
    zone = lr.system_zone({}, localtime_path=link)
    now = dt.datetime.now(dt.timezone.utc)
    assert now.astimezone(zone).utcoffset() == now.astimezone().utcoffset()
