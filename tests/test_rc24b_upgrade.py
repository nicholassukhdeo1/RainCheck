"""RC-24b2 criteria 102-104: the version 7 upgrade procedure, as documentation and as a rehearsal.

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

from rc24b_db import OLD_TABLES, WATCH_TABLES, build_v5_database, dump_tables, table_names
from dbhelpers import rows, user_version
from rc24c1_helpers import build_v6_database

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
HEADING = "Upgrading a database to schema version 7"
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
    assert f"Migrated database at {working} from schema version 5 to 7." in result.stdout
    # P3: version, integrity, foreign keys, unchanged rows, three new empty tables
    assert user_version(working) == 7
    assert rows(working, "PRAGMA integrity_check") == [("ok",)]
    assert rows(working, "PRAGMA foreign_key_check") == []
    assert dump_tables(working, OLD_TABLES) == before
    assert table_names(working) == set(OLD_TABLES) | set(WATCH_TABLES)
    for table in WATCH_TABLES:
        assert rows(working, f"SELECT COUNT(*) FROM {table}") == [(0,)]
    # the original (the P1 backup) is never modified
    assert original.read_bytes() == original_bytes
    assert user_version(original) == 5
    assert table_names(original) == set(OLD_TABLES)


def test_rc24b_c103_rehearsal_is_repeatable_a_second_run_changes_nothing(tmp_path):
    working = build_v5_database(tmp_path / "working_copy.db")
    assert _run_db_script(working).returncode == 0
    migrated_rows = dump_tables(working, OLD_TABLES + WATCH_TABLES)

    second = _run_db_script(working)

    assert second.returncode == 0, second.stderr
    assert "Migrated database" not in second.stdout
    assert user_version(working) == 7
    assert dump_tables(working, OLD_TABLES + WATCH_TABLES) == migrated_rows


# ---------------------------------------------------------------- RC-24c1: the same steps on a Mac at version 6


V6_WATCH_TABLES = ("watch_runs", "watch_run_listings", "watch_gate_results")


def test_rc24c1_c37_step_l3_expects_stored_runs_to_survive_and_only_the_new_table_to_be_empty():
    section = _upgrade_section()
    l3 = section[section.index("**L3.**"):section.index("**L4.**")]
    for table in V6_WATCH_TABLES:
        assert table in l3, table
    assert "must not be empty" in l3
    assert "Only the new `watch_emailed_listings` table must be present and empty." in l3


def test_rc24c1_c37_rehearsal_of_l2_and_l3_keeps_the_stored_runs_of_a_version_6_database(tmp_path):
    original = tmp_path / "original_v6.db"
    build_v6_database(original)
    working = tmp_path / "working_copy.db"
    shutil.copyfile(original, working)
    kept = tuple(OLD_TABLES) + V6_WATCH_TABLES
    before = dump_tables(original, kept)
    assert all(before[table] for table in V6_WATCH_TABLES), "the rehearsal needs stored runs"

    result = _run_db_script(working)

    assert result.returncode == 0, result.stderr
    assert "from schema version 6 to 7." in result.stdout
    assert user_version(working) == 7
    assert rows(working, "PRAGMA integrity_check") == [("ok",)]
    assert rows(working, "PRAGMA foreign_key_check") == []
    assert dump_tables(working, kept) == before
    assert rows(working, "SELECT COUNT(*) FROM watch_emailed_listings") == [(0,)]
