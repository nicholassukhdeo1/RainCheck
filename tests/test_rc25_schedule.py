"""RC-25 criteria 1 to 6: the daily window (D57, D58)."""
import datetime as dt
from zoneinfo import ZoneInfo

from rc25_helpers import *  # noqa: F401,F403


def test_rc25_c1_start_before_opening_runs_nothing(lr, settings, watch_cfg):
    executor, notifier = FakeExecutor(lr), FakeNotifier()
    code = attempt(lr, settings, dec20(18, 59), executor, notifier)
    assert code == 0
    assert executor.names == []
    assert notifier.notices == []
    assert stamp_files(settings) == []


def test_rc25_c2_start_at_opening_runs_every_pending_job(lr, settings, watch_cfg):
    executor = FakeExecutor(lr)
    attempt(lr, settings, dec20(19, 0), executor)
    assert executor.names == ["ebay", "deals", "watch-103538"]


def test_rc25_c3_late_evening_start_catches_up_after_shutdown(lr, settings, watch_cfg):
    executor = FakeExecutor(lr)
    attempt(lr, settings, dec20(23, 30), executor)
    assert executor.names == ["ebay", "deals", "watch-103538"]
    assert stamp_files(settings) == [
        "2026-12-20.deals.json",
        "2026-12-20.ebay.json",
        "2026-12-20.watch-103538.json",
    ]


def test_rc25_c4_a_missed_evening_is_not_caught_up_the_next_morning(lr, settings, watch_cfg):
    executor, notifier = FakeExecutor(lr), FakeNotifier()
    code = attempt(lr, settings, dec21(0, 30), executor, notifier)
    assert code == 0
    assert executor.names == []
    assert notifier.notices == []
    assert stamp_files(settings) == []


def test_rc25_c5_summer_window_opens_at_2000_edt(lr, settings):
    window = lr.schedule_window(at(2026, 7, 1, 12, 0), settings)
    assert window.key == dt.date(2026, 7, 1)
    assert window.opens_at == dt.datetime(2026, 7, 1, 20, 0, tzinfo=dt.timezone(dt.timedelta(hours=-4)))
    assert window.opens_at.astimezone(ZoneInfo("Asia/Tokyo")) == dt.datetime(
        2026, 7, 2, 9, 0, tzinfo=ZoneInfo("Asia/Tokyo")
    )
    assert window.closes_at == at(2026, 7, 2, 0, 0)


def test_rc25_c5_winter_window_opens_at_1900_est(lr, settings):
    window = lr.schedule_window(dec20(12, 0), settings)
    assert window.key == dt.date(2026, 12, 20)
    assert window.opens_at == dt.datetime(2026, 12, 20, 19, 0, tzinfo=dt.timezone(dt.timedelta(hours=-5)))
    assert window.opens_at.astimezone(ZoneInfo("Asia/Tokyo")) == dt.datetime(
        2026, 12, 21, 9, 0, tzinfo=ZoneInfo("Asia/Tokyo")
    )
    assert window.closes_at == dec21(0, 0)


def test_rc25_c5_closes_at_is_the_next_local_midnight_on_a_spring_forward_day(lr, settings):
    window = lr.schedule_window(at(2026, 3, 8, 21, 0), settings)
    assert window.key == dt.date(2026, 3, 8)
    assert window.closes_at == at(2026, 3, 9, 0, 0)


def test_rc25_c5_key_is_the_local_date_of_a_utc_instant(lr, settings):
    now = dt.datetime(2026, 12, 21, 0, 30, tzinfo=dt.timezone.utc)  # 19:30 EST on Dec 20
    window = lr.schedule_window(now, settings)
    assert window.key == dt.date(2026, 12, 20)


def test_rc25_c6_schedule_constants(lr):
    assert lr.SCHEDULE_TIME == dt.time(9, 0)
    assert lr.SCHEDULE_ZONE.key == "Asia/Tokyo"
