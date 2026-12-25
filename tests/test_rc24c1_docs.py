"""RC-24c1 criteria 36 and 37: import boundaries and the documentation.

The existing documentation tests (test_rc10_docs.py, test_rc24b_upgrade.py, test_rc24b_recording.py,
test_rc25_docs.py, test_rc25_second_review.py) are updated for the current version and keep running.
"""
import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")
AWS_RETURN_FILES = ("README.md", ".env.example", "CLAUDE.md", "AGENTS.md", "docs/BACKLOG.md")


def imported_modules(path):
    tree = ast.parse(Path(path).read_text(encoding="utf-8"), filename=str(path))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".", 1)[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module.split(".", 1)[0])
    return names


def section(text, heading, level_chars="#"):
    """The text under a heading, up to the next heading of the same or a higher level."""
    match = re.search(rf"^(#+)[ \t]+{re.escape(heading)}[ \t]*$", text, flags=re.MULTILINE)
    assert match is not None, f'no section titled "{heading}"'
    level = len(match.group(1))
    rest = text[match.end():]
    end = re.search(rf"^#{{1,{level}}}[ \t]+\S", rest, flags=re.MULTILINE)
    return rest[: end.start()] if end else rest


# ---------------------------------------------------------------- criterion 36


def test_rc24c1_c36_the_email_builder_exists_in_the_watch_package():
    assert (ROOT / "src" / "watch" / "bids_email.py").is_file()


def test_rc24c1_c36_no_file_in_src_watch_imports_db_sendemail_listing_images_or_digest():
    paths = sorted((ROOT / "src" / "watch").glob("*.py"))
    assert "bids_email.py" in [p.name for p in paths]
    forbidden = {"db", "sendemail", "listing_images", "digest"}
    for path in paths:
        assert imported_modules(path).isdisjoint(forbidden), f"{path.name} imports {sorted(imported_modules(path) & forbidden)}"


def test_rc24c1_c36_watch_run_does_not_import_digest_or_yahoo_scrape():
    imported = imported_modules(ROOT / "src" / "watch_run.py")
    assert imported.isdisjoint({"digest", "yahoo_scrape"}), sorted(imported & {"digest", "yahoo_scrape"})


def test_rc24c1_c36_watch_run_is_the_one_file_that_uses_sendemail_and_listing_images():
    imported = imported_modules(ROOT / "src" / "watch_run.py")
    assert {"sendemail", "listing_images"} <= imported


# ---------------------------------------------------------------- criterion 37 (README)


def test_rc24c1_c37_the_readme_describes_the_three_flags():
    for flag in ("--email", "--preview", "--send-preview"):
        assert flag in README, f"README does not describe {flag}"


def test_rc24c1_c37_the_readme_exit_code_table_has_exit_code_4_for_the_watch_command():
    block = section(README, "Output and exit codes")
    assert re.search(r"^\|\s*4\s*\|", block, flags=re.MULTILINE), "exit code 4 is missing from the watch exit code table"
    row = re.search(r"^\|\s*4\s*\|(.*)$", block, flags=re.MULTILINE).group(1).lower()
    assert "email" in row and "sent" in row


def test_rc24c1_c37_the_readme_says_watch_in_the_job_list_sends_the_bids_email():
    block = section(README, "Running daily on your Mac (RC-25)")
    assert "bids email" in block
    assert "RAINCHECK_LOCAL_JOBS" in block


def test_rc24c1_c37_the_readme_upgrade_section_is_for_version_12_with_the_mac_steps_in_order():
    block = section(README, "Upgrading a database to schema version 12")
    position = 0
    steps = [
        ("uninstall the runner", r"local_runner\.py\s+uninstall"),
        ("pull main", r"\bpull\b"),
        ("L1", r"^[ \t]*(?:\|[ \t]*|[-*+][ \t]+|\d+\.[ \t]+)?(?:\*\*|__)?L1\b"),
        ("L4", r"^[ \t]*(?:\|[ \t]*|[-*+][ \t]+|\d+\.[ \t]+)?(?:\*\*|__)?L4\b"),
        ("preview the email", r"watch_run\.py\s+--yahoo-brand-id\s+103538\s+--preview"),
        ("install the runner", r"local_runner\.py\s+install"),
    ]
    for label, pattern in steps:
        found = re.compile(pattern, flags=re.MULTILINE | re.IGNORECASE).search(block, position)
        assert found is not None, f"step '{label}' is missing, or out of order, in the version 12 upgrade section"
        position = found.end()


def test_rc24c1_c37_the_readme_says_what_the_first_scheduled_email_contains():
    block = section(README, "Upgrading a database to schema version 12").lower()
    assert "every current survivor" in block or "all current survivors" in block or "every survivor" in block


def test_rc24c1_c37_no_link_still_points_at_an_older_upgrade_section():
    for name in ("README.md", "CLAUDE.md", "AGENTS.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        for version in (6, 7, 8, 9, 10, 11):
            assert f"Upgrading a database to schema version {version}" not in text, name
            assert f"upgrading-a-database-to-schema-version-{version}" not in text.lower(), name


@pytest.mark.parametrize("name", ["CLAUDE.md", "AGENTS.md"])
def test_rc24c1_c37_the_handoffs_name_the_version_12_upgrade_steps(name):
    text = (ROOT / name).read_text(encoding="utf-8")
    assert "Upgrading a database to schema version 12" in text


def test_rc24c1_c37_the_when_aws_returns_section_has_the_d76_steps_in_order():
    block = section(README, "When AWS returns")
    position = 0
    for needle in ("DailySchedule", "EventBridge Scheduler", "us-east-2", "template.yaml", "DISABLED", "RAINCHECK_LOCAL_JOBS=ebay,watch"):
        index = block.find(needle, position)
        assert index != -1, f"'{needle}' is missing, or out of order, in the README's 'When AWS returns' section"
        position = index + len(needle)


@pytest.mark.parametrize("name", AWS_RETURN_FILES)
def test_rc24c1_c37_no_file_still_says_to_set_local_jobs_to_watch_when_aws_returns(name):
    text = (ROOT / name).read_text(encoding="utf-8")
    for match in re.finditer(r"RAINCHECK_LOCAL_JOBS=watch(?![\w,])", text):
        context = text[max(0, match.start() - 300): match.end() + 300].lower()
        assert "aws" not in context, f"{name} still says to set RAINCHECK_LOCAL_JOBS=watch when AWS returns"


def test_rc24c1_c37_the_env_example_says_the_watch_job_sends_the_bids_email():
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert "bids email" in text


def test_rc24c1_c37_the_usage_guide_names_the_new_flags():
    text = (ROOT / "docs" / "usage.md").read_text(encoding="utf-8")
    assert "--email" in text and "--preview" in text


# ---------------------------------------------------------------- backlog edits listed in the spec


def test_rc24c1_backlog_entry_is_split_into_c1_and_c2():
    text = (ROOT / "docs" / "BACKLOG.md").read_text(encoding="utf-8")
    entry = section(text, "RC-24: Watch pipeline (listing finding)")
    assert "L (split into RC-24a, RC-24b, RC-24c1, RC-24c2, RC-24d, and RC-24e;" in entry
    assert "**Touches (RC-24c1):**" in entry
    assert "docs/specs/RC-24c1-bids-email.md" in entry
    # RC-24c2 has its own line since its spec was approved
    (own,) = [line for line in entry.splitlines() if "**Touches (RC-24c2):**" in line]
    assert "docs/specs/RC-24c2-types-and-skip-lists.md" in own
    (later,) = [line for line in entry.splitlines() if "Touches (later pieces)" in line]
    assert "(RC-24d)" in later and "RC-24c" not in later
    assert "RC-24c1 emails each new survivor once, with report-once storage and a preview" in entry
    assert "RC-24c2 adds the type classifier, routing, and per-watch gates" in entry
