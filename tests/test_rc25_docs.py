"""RC-25 criterion 61: the README section for the local runner."""
import re
from pathlib import Path

import pytest

README = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
HEADING = "Running daily on your Mac (RC-25)"


def _section():
    match = re.search(rf"^##+ {re.escape(HEADING)}\s*$", README, re.M)
    assert match, f"README.md has no '{HEADING}' section"
    rest = README[match.end():]
    following = re.search(r"^## ", rest, re.M)
    return rest[: following.start()] if following else rest


@pytest.mark.parametrize(
    "needle",
    [
        "~/Desktop",
        "python src/local_runner.py install",
        "python src/local_runner.py uninstall",
        "python src/local_runner.py status",
        "run --now",
        "STATE_DIR",
        "LOG_DIR",
        "runner.log",
        "launchd.log",
        "09:00 JST",
        "19:00 EST",
        "20:00 EDT",
        "midnight",
        "RAINCHECK_LOCAL_JOBS=ebay,watch",
    ],
)
def test_rc25_c61_section_contains(needle):
    assert needle in _section()


@pytest.mark.parametrize(
    "pattern",
    [
        r"(move|moving)\b.*\bcheckout|\bcheckout\b.*\b(move|moving)\b",
        r"catch[- ]?up",
        r"delet\w+.*\bstamp|\bstamp.*delet\w+",
        r"never uploaded|not uploaded|never upload",
    ],
)
def test_rc25_c61_section_explains(pattern):
    assert re.search(pattern, _section(), re.I | re.S)


def test_rc25_c61_the_deal_job_description_mentions_exit_4():
    assert re.search(r"exit(s| code)?( with code)? 4\b", README, re.I)


@pytest.mark.parametrize(
    "pattern",
    [
        r"\b5 attempts\b",
        r"\b4\b[^.\n]{0,40}\bsummer\b|\bsummer\b[^.\n]{0,40}\b4\b",
        r"\bwinter\b",
        r"(re-?running|running)\s+`?(python src/local_runner\.py )?install`?[^.]*replac\w+|replac\w+[^.]*installed copy",
        r"\b(install|uninstall)\b[^.]{0,80}\bstop\w*[^.]{0,40}\brun in progress|\bstop\w*[^.]{0,40}\brun in progress",
    ],
    ids=["five-attempts", "four-in-summer", "winter", "reinstall-replaces", "install-stops-a-run"],
)
def test_rc25_c75_section_states_the_amended_behavior(pattern):
    """Criterion 75: attempts per window, install replaces the installed copy, install/uninstall stop a run."""
    assert re.search(pattern, _section(), re.I | re.S), pattern
