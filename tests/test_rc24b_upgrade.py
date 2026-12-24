"""RC-24b2 criteria 102-104: the upgrade procedure (version 10 since RC-34e2), as documentation and as a rehearsal.

Criterion 102 is a documentation check on README.md.
Criterion 103 rehearses steps P2 and P3 against a throwaway copy of a version 5 database in a
subprocess.  Criterion 104 (running P0 to P6 against production with Nick) is an orchestrator
check; no test runs AWS, S3, or anything that touches the real database.
"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from rc24b_db import OLD_TABLES, WATCH_TABLES, WEBSITE_TABLES, build_v5_database, dump_tables, table_names
from dbhelpers import rows, user_version
from test_rc34d1_upgrade import OLD_LISTING, build_v8_database

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
HEADING = "Upgrading a database to schema version 10"
LABELS = ["P0", "P1", "P2", "P3", "P4", "P5", "P6", "L1", "L2", "L3", "L4"]


# ---------------------------------------------------------------- criterion 102


def _upgrade_section():
    text = README.read_text(encoding="utf-8")
    match = re.search(rf"^(#+)[ \t]+{re.escape(HEADING)}[ \t]*$", text, flags=re.MULTILINE)
    assert match is not None, f'README.md has no section titled "{HEADING}"'
    level = len(match.group(1))
    rest = text[match.end():]
    # the section runs to the next heading of the same or a higher level
    end = re.search(rf"^#{{1,{level}}}[ \t]+\S", rest, flags=re.MULTILINE)
    return rest[: end.start()] if end else rest


def test_rc24b_c102_readme_has_the_upgrade_section():
    assert _upgrade_section().strip()


def test_rc24b_c102_the_step_labels_appear_in_order_p0_to_p6_then_l1_to_l4():
    section = _upgrade_section()
    position = 0
    for label in LABELS:
        # a step starts a line, optionally after a list marker, table bar, or bold markers (for example "- **P0.** ...")
        pattern = re.compile(rf"^[ \t]*(?:\|[ \t]*|[-*+][ \t]+|\d+\.[ \t]+)?(?:\*\*|__)?{label}\b", flags=re.MULTILINE)
        found = pattern.search(section, position)
        assert found is not None, f"step {label} is missing, or out of order, in the README upgrade section"
        position = found.end()


def test_rc24b_c102_each_step_label_appears_exactly_once_as_a_step():
    section = _upgrade_section()
    for label in LABELS:
        pattern = re.compile(rf"^[ \t]*(?:\|[ \t]*|[-*+][ \t]+|\d+\.[ \t]+)?(?:\*\*|__)?{label}\b", flags=re.MULTILINE)
        assert len(pattern.findall(section)) == 1, label


def test_rc24b_c102_the_section_says_production_is_upgraded_right_after_the_merge_with_the_unchanged_lambda():
    section = _upgrade_section().lower()
    assert "rc-24b2" in section
    assert "right after" in section and "merge" in section
    assert "unchanged" in section and "lambda" in section
    assert "main" in section


def test_rc24b_c102_the_section_names_the_database_check_commands_and_the_backup_directory():
    section = _upgrade_section()
    for needle in ("user_version", "integrity_check", "foreign_key_check", "RAINCHECK_DB_PATH", "~/RainCheck-backups"):
        assert needle in section, needle


# ---------------------------------------------------------------- criterion 103


def _run_db_script(db_copy):
    env = {key: value for key, value in os.environ.items() if not key.startswith(("AWS_", "SENDER_", "RECEIVER_"))}
    env["RAINCHECK_DB_PATH"] = str(db_copy)
    return subprocess.run(
        [sys.executable, str(ROOT / "src" / "db.py")],  # no --seed, as in step P2
        cwd=db_copy.parent, env=env, capture_output=True, text=True, timeout=60,
    )


def test_rc24b_c103_rehearsal_of_p2_and_p3_migrates_a_copy_and_leaves_the_original_untouched(tmp_path):
    original = build_v5_database(tmp_path / "original_v5.db")
    original_bytes = original.read_bytes()
    working = tmp_path / "working_copy.db"
    shutil.copyfile(original, working)
    before = dump_tables(original, OLD_TABLES)

    result = _run_db_script(working)

    assert result.returncode == 0, result.stderr
    assert f"Migrated database at {working} from schema version 5 to 10." in result.stdout
    # P3: version, integrity, foreign keys, unchanged rows, the new empty tables
    assert user_version(working) == 10
    assert rows(working, "PRAGMA integrity_check") == [("ok",)]
    assert rows(working, "PRAGMA foreign_key_check") == []
    assert dump_tables(working, OLD_TABLES) == before
    assert table_names(working) == set(OLD_TABLES) | set(WATCH_TABLES) | set(WEBSITE_TABLES)
    for table in WATCH_TABLES + WEBSITE_TABLES:
        assert rows(working, f"SELECT COUNT(*) FROM {table}") == [(0,)]
    # the original (the P1 backup) is never modified
    assert original.read_bytes() == original_bytes
    assert user_version(original) == 5
    assert table_names(original) == set(OLD_TABLES)


def test_rc24b_c103_rehearsal_is_repeatable_a_second_run_changes_nothing(tmp_path):
    working = build_v5_database(tmp_path / "working_copy.db")
    assert _run_db_script(working).returncode == 0
    migrated_rows = dump_tables(working, OLD_TABLES + WATCH_TABLES + WEBSITE_TABLES)

    second = _run_db_script(working)

    assert second.returncode == 0, second.stderr
    assert "Migrated database" not in second.stdout
    assert user_version(working) == 10
    assert dump_tables(working, OLD_TABLES + WATCH_TABLES + WEBSITE_TABLES) == migrated_rows


# ---------------------------------------------------------------- the same steps on the Mac, now at version 9 (RC-34e2)


V8_KEPT_TABLES = (
    "watch_runs", "watch_run_listings", "watch_gate_results", "watch_emailed_listings",
    "website_listings", "website_first_added", "website_state",
)
V9_KEPT_TABLES = V8_KEPT_TABLES + ("website_sellers",)


def test_rc34e_c24_step_l3_expects_the_stored_rows_to_survive_and_only_the_new_table_to_be_empty():
    section = _upgrade_section()
    l3 = section[section.index("**L3.**"):section.index("**L4.**")]
    for table in V9_KEPT_TABLES:
        assert table in l3, table
    assert "must not be empty" in l3
    assert "present and empty" in l3
    assert "website_sizes" in l3


def test_rc34d_c1_rehearsal_of_l2_and_l3_keeps_every_row_of_a_version_8_database(tmp_path):
    original = tmp_path / "original_v8.db"
    build_v8_database(original)
    working = tmp_path / "working_copy.db"
    shutil.copyfile(original, working)
    # website_listings gains a column, so its old columns are compared by name
    kept = tuple(OLD_TABLES) + tuple(table for table in V8_KEPT_TABLES if table != "website_listings")
    listings = f"SELECT {', '.join(OLD_LISTING)} FROM website_listings ORDER BY auction_id"
    before, before_listings = dump_tables(original, kept), rows(original, listings)
    assert all(before[table] for table in kept if table not in OLD_TABLES) and before_listings

    result = _run_db_script(working)

    assert result.returncode == 0, result.stderr
    assert "from schema version 8 to 10." in result.stdout
    assert user_version(working) == 10
    assert rows(working, "PRAGMA integrity_check") == [("ok",)]
    assert rows(working, "PRAGMA foreign_key_check") == []
    assert dump_tables(working, kept) == before
    assert rows(working, listings) == before_listings
    assert rows(working, "SELECT COUNT(*) FROM website_listings WHERE bid_count IS NOT NULL") == [(0,)]
    assert rows(working, "SELECT COUNT(*) FROM website_sellers") == [(0,)]
