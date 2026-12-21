"""RC-25 criteria 65 to 69: the deals stamp reserve (D68) and an unreliable end of a child's run.

Disk-full cases are simulated by aiming OSError(ENOSPC) (or a directory squatting on a path) at
the one relevant file, then the tests assert what a user could see: how many times `deals` ran
at the 19:00 and 20:00 starts, which stamps exist, the notices, and the return code.
"""
import errno
import os
import sys
import textwrap
from pathlib import Path

import pytest

from rc25_helpers import *  # noqa: F401,F403


def _reserve(settings, job="deals"):
    return stamps_dir(settings) / f"{DAY}.{job}.reserve"


def _reserves(settings):
    folder = stamps_dir(settings)
    return sorted(p.name for p in folder.iterdir() if p.name.endswith(".reserve")) if folder.exists() else []


def _notice_for(notifier, job):
    return [notice for notice in notifier.notices if notice.job == job]


class ReserveSpy(FakeExecutor):
    """Records the size of the job's reserve file at the moment the job runs (None if absent)."""

    def __init__(self, lr, settings, script=None):
        super().__init__(lr, script)
        self.settings = settings
        self.reserve_size = {}

    def __call__(self, job):
        path = _reserve(self.settings, job.name)
        self.reserve_size[job.name] = path.stat().st_size if path.exists() else None
        return super().__call__(job)


# ---- Criterion 65: the child's real exit code survives a failing log ---------------------------


def _fake_repo_with_deals(settings, body):
    src = Path(settings.repo_root) / "src"
    src.mkdir(parents=True, exist_ok=True)
    (src / "yahoo_scrape.py").write_text(textwrap.dedent(body), encoding="utf-8")


DEALS_THAT_MARKS_ITS_EXIT = """
    import os
    from pathlib import Path
    # The last thing the child does: after this file exists, the child is about to exit.
    Path(os.environ["RC25_CHILD_DONE"]).write_text("done")
"""


def _break_log_after_child_exit(monkeypatch, tmp_path, how):
    done = tmp_path / "child_done.marker"
    monkeypatch.setenv("RC25_CHILD_DONE", str(done))
    real_pread, real_write = os.pread, os.write

    def pread(fd, length, offset):
        if done.exists():
            raise OSError(errno.EIO, "simulated read failure")
        return real_pread(fd, length, offset)

    def write(fd, data):
        if b" end deals" in bytes(data):
            raise OSError(errno.ENOSPC, "simulated disk full")
        return real_write(fd, data)

    monkeypatch.setattr(os, "pread" if how == "read-tail" else "write", pread if how == "read-tail" else write)


@pytest.mark.parametrize("how", ["read-tail", "write-end-line"])
def test_rc25_c65_execute_returns_the_real_exit_code_when_the_log_fails(lr, settings, tmp_path, monkeypatch, how):
    """Criterion 65: an OSError after the child exited must not lose the child's exit code."""
    _fake_repo_with_deals(settings, DEALS_THAT_MARKS_ITS_EXIT)
    job = lr.Job(
        name="deals",
        argv=[sys.executable, str(Path(settings.repo_root) / "src" / "yahoo_scrape.py")],
        cwd=settings.repo_root,
    )
    execute = lr.make_executor(settings, timeout_seconds=30)
    with monkeypatch.context() as patch:
        _break_log_after_child_exit(patch, tmp_path, how)
        result = execute(job)
    assert result.exit_code == 0
    assert result.timed_out is False


@pytest.mark.parametrize("how", ["read-tail", "write-end-line"])
def test_rc25_c65_a_clean_deals_exit_is_stamped_and_never_run_again(
    lr, settings, tmp_path, monkeypatch, how
):
    """Criterion 65: with the real executor, a deals run that exited 0 is stamped ok despite the log error."""
    _fake_repo_with_deals(settings, DEALS_THAT_MARKS_ITS_EXIT)
    monkeypatch.setenv("RAINCHECK_LOCAL_JOBS", "deals")
    execute = lr.make_executor(settings, timeout_seconds=30)
    with monkeypatch.context() as patch:
        _break_log_after_child_exit(patch, tmp_path, how)
        attempt(lr, settings, dec20(19, 0), execute, FakeNotifier())
    assert stamp_path(settings, DAY, "deals").exists()
    later = FakeExecutor(lr)
    attempt(lr, settings, dec20(20, 0), later)
    assert later.names == []


# ---- Criterion 66: the reserve cannot be written ------------------------------------------------


def test_rc25_c66_when_the_reserve_cannot_be_written_deals_is_not_started(lr, settings, watch_cfg):
    """Criterion 66: deals skipped, others run, one failed notice, return 1; a later start runs deals once."""
    stamps_dir(settings).mkdir(parents=True)
    _reserve(settings).mkdir()  # a directory squatting on the reserve path: it cannot be written
    executor, notifier = FakeExecutor(lr), FakeNotifier()
    code = attempt(lr, settings, dec20(19, 0), executor, notifier)
    assert executor.names == ["ebay", "watch-103538"]
    assert not stamp_path(settings, DAY, "deals").exists()
    deals_notices = _notice_for(notifier, "deals")
    assert len(deals_notices) == 1
    notice = deals_notices[0]
    assert notice.outcome == "failed"
    text = notice.output_tail.lower()
    assert "not sent" in text and "stamp" in text
    assert any(name in notice.output_tail for name in ("IsADirectoryError", "PermissionError", "OSError"))
    assert code == 1
    # The folder becomes writable: the next hourly start runs deals exactly once.
    _reserve(settings).rmdir()
    executor.clear()
    attempt(lr, settings, dec20(20, 0), executor, FakeNotifier())
    assert executor.names == ["deals"]


def test_rc25_c66_deals_runs_at_most_once_across_the_19_and_20_starts_when_the_reserve_is_fixed(
    lr, settings, watch_cfg
):
    """Criterion 66: times deals ran at 19:00 is 0 (cannot reserve) and at 20:00 is 1."""
    stamps_dir(settings).mkdir(parents=True)
    _reserve(settings).mkdir()
    executor = FakeExecutor(lr)
    attempt(lr, settings, dec20(19, 0), executor)
    first = executor.names.count("deals")
    _reserve(settings).rmdir()
    attempt(lr, settings, dec20(20, 0), executor)
    assert (first, executor.names.count("deals")) == (0, 1)


# ---- Criterion 67: the stamp cannot be written, but the reserve can be renamed ------------------


def _fail_stamp_replace(monkeypatch, fail_reserve_rename):
    """ENOSPC for os.replace onto a deals stamp (and, when asked, for every other way onto it)."""
    real_replace, real_rename = os.replace, os.rename

    def guarded(real):
        def inner(src, dst, *args, **kwargs):
            if str(dst).endswith(".deals.json"):
                from_reserve = str(src).endswith(".reserve")
                if fail_reserve_rename or not from_reserve:
                    raise OSError(errno.ENOSPC, "simulated disk full")
            return real(src, dst, *args, **kwargs)

        return inner

    monkeypatch.setattr(os, "replace", guarded(real_replace))
    monkeypatch.setattr(os, "rename", guarded(real_rename))


@pytest.mark.parametrize("deals_exit", [0, 4])
def test_rc25_c67_a_failed_stamp_write_falls_back_to_renaming_the_reserve(
    lr, settings, watch_cfg, monkeypatch, capsys, deals_exit
):
    """Criterion 67: stamp exists via the reserve, stamp_failed notice with will_retry false, no resend."""
    executor, notifier = FakeExecutor(lr, {"deals": [deals_exit]}), FakeNotifier()
    with monkeypatch.context() as patch:
        _fail_stamp_replace(patch, fail_reserve_rename=False)
        attempt(lr, settings, dec20(19, 0), executor, notifier)
    assert stamp_path(settings, DAY, "deals").exists()
    assert _reserves(settings) == []
    stamp_failed = [n for n in _notice_for(notifier, "deals") if n.outcome == "stamp_failed"]
    assert len(stamp_failed) == 1
    assert stamp_failed[0].will_retry is False
    executor.clear()
    attempt(lr, settings, dec20(20, 0), executor)
    assert "deals" not in executor.names
    call_main(
        lr, ["status"], settings=settings, clock=lambda: dec20(20, 30), execute=executor
    )
    assert "deals: done" in capsys.readouterr().out


# ---- Criterion 68: both fail -------------------------------------------------------------------


def test_rc25_c68_when_the_stamp_and_the_reserve_rename_both_fail_the_notice_warns_of_a_resend(
    lr, settings, watch_cfg, monkeypatch
):
    """Criterion 68: notice says the digest may be sent again and names RAINCHECK_LOCAL_JOBS=watch."""
    executor, notifier = FakeExecutor(lr), FakeNotifier()
    with monkeypatch.context() as patch:
        _fail_stamp_replace(patch, fail_reserve_rename=True)
        attempt(lr, settings, dec20(19, 0), executor, notifier)
    assert not stamp_path(settings, DAY, "deals").exists()
    notices = [n for n in _notice_for(notifier, "deals") if n.outcome == "stamp_failed"]
    assert len(notices) == 1
    text = notices[0].output_tail
    assert "RAINCHECK_LOCAL_JOBS=watch" in text
    assert "again" in text.lower()
    assert "sent" in text.lower()


# ---- Criterion 69: reserve lifecycle ------------------------------------------------------------


def test_rc25_c69_the_reserve_is_4096_bytes_while_deals_and_watch_run_but_not_ebay(lr, settings, watch_cfg):
    """Criterion 69 (D68), changed by RC-24c1 criteria 33 and 34: deals and watch jobs have a reserve; ebay has none."""
    executor = ReserveSpy(lr, settings)
    attempt(lr, settings, dec20(19, 0), executor)
    assert executor.reserve_size["deals"] == 4096
    assert executor.reserve_size["ebay"] is None
    assert executor.reserve_size["watch-103538"] == 4096


@pytest.mark.parametrize("deals_exit", [0, 4, 1, 3])
def test_rc25_c69_no_reserve_remains_after_an_attempt(lr, settings, watch_cfg, deals_exit):
    """Criterion 69: after ok, sent_then_failed, and failed outcomes alike, no .reserve file remains."""
    attempt(lr, settings, dec20(19, 0), FakeExecutor(lr, {"deals": [deals_exit]}))
    assert _reserves(settings) == []


def test_rc25_c69_a_leftover_reserve_alone_does_not_count_as_complete(lr, settings, watch_cfg, capsys):
    """Criterion 69: a stray reserve is not a stamp; deals still runs, and status shows it pending."""
    stamps_dir(settings).mkdir(parents=True)
    _reserve(settings).write_bytes(b"\0" * 4096)
    call_main(lr, ["status"], settings=settings, clock=lambda: dec20(19, 30), execute=FakeExecutor(lr))
    assert "deals: pending" in capsys.readouterr().out
    executor = FakeExecutor(lr)
    attempt(lr, settings, dec20(19, 0), executor)
    assert "deals" in executor.names
    assert stamp_path(settings, DAY, "deals").exists()
    assert _reserves(settings) == []
