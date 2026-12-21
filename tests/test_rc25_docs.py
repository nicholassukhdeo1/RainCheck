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
        "RAINCHECK_LOCAL_JOBS=watch",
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
