"""RC-38a criteria 1, 2, and 10: schema version 13 and the copy that goes to AWS.

The version 12 database is built from the frozen tests/fixtures/db/schema_v12.sql, never from src/.
"""
import re
import shutil
import sqlite3
from pathlib import Path

import pytest

import db
from conftest import assert_db_is_temp
from dbhelpers import rows, user_version
from rc24b_db import ALL_TABLES, CODE_TABLES, build_v5_database, dump_tables, table_names, table_shape
from rc34_helpers import DAY1, site  # noqa: F401
from rc34b_helpers import Clock, page_words, serving
from rc37a_helpers import EMAIL, PASSWORD, cookies_set, login, post
from rc38_helpers import ADDRESS
from test_rc24b_upgrade import _run_db_script, _upgrade_section
from test_rc37a_upgrade import build_v11_database

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_V12 = ROOT / "tests" / "fixtures" / "db" / "schema_v12.sql"
V12_TABLES = tuple(table for table in ALL_TABLES if table not in CODE_TABLES)


@pytest.fixture
def db_path(tmp_path):
    assert_db_is_temp(tmp_path)
    return tmp_path / "test.db"


def build_v12_database(path):
    """A version 12 database: the rows of the version 11 one, and one in each of the account tables."""
    old = path.with_name("v11_source.db")
    build_v11_database(old)
    conn = sqlite3.connect(path)
    try:
        conn.executescript(SCHEMA_V12.read_text(encoding="utf-8"))
        conn.execute("ATTACH ? AS old", (str(old),))
        with conn:
            names = [row[0] for row in conn.execute("SELECT name FROM old.sqlite_master WHERE type = 'table'")]
            # parents before the tables that point at them
            for table in (table for table in V12_TABLES if table in names):
                columns = ", ".join(row[1] for row in conn.execute(f"PRAGMA old.table_info({table})"))
                conn.execute(f"INSERT INTO main.{table} ({columns}) SELECT {columns} FROM old.{table}")
            conn.execute(
                "INSERT INTO website_users (id, email, password_hash, is_admin, link_key, created_at) "
                "VALUES (7,?,'scrypt$made-up',1,?,'2026-11-01T00:00:00+00:00')", (EMAIL, bytes(32)),
            )
            conn.execute(
                "INSERT INTO website_sessions VALUES (?,7,'2026-12-20T00:00:00+00:00')", ("a" * 64,)
            )
            conn.execute(
                "INSERT INTO website_clicks VALUES (7,'madeUpClick','2026-11-20T00:00:00+00:00',"
                "'2026-12-01T00:00:00+00:00')"
            )
            conn.execute("PRAGMA user_version = 12")
    finally:
        conn.close()
    return path


def code_counts(path):
    return [rows(path, f"SELECT COUNT(*) FROM {table}")[0][0] for table in CODE_TABLES]


# ---------------------------------------------------------------- criterion 1


def test_rc38a_c01_the_frozen_version_12_schema_has_neither_new_table():
    text = SCHEMA_V12.read_text(encoding="utf-8")
    assert "Schema version 12" in text.splitlines()[0]
    assert "website_codes" not in text and "website_requests" not in text


def test_rc38a_c01_the_code_and_the_schema_file_are_at_version_13():
    assert db.SCHEMA_VERSION == 13
    first_line = (ROOT / "src" / "schema.sql").read_text(encoding="utf-8").splitlines()[0]
    assert first_line == "-- Schema version 13 (PRAGMA user_version = 13)."


@pytest.mark.parametrize("build, version", [(build_v5_database, 5), (build_v12_database, 12)])
def test_rc38a_c01_an_older_database_reaches_13_with_every_value_unchanged(build, version, db_path, capsys):
    build(db_path)
    assert user_version(db_path) == version
    old = sorted(table_names(db_path))
    before = dump_tables(db_path, old)
    columns = {table: [row[1] for row in rows(db_path, f"PRAGMA table_info({table})")] for table in old}
    assert all(before[table] for table in ("brands", "listings")), "the old database holds nothing to keep"
    if version == 12:
        assert all(before[table] for table in ("website_users", "website_sessions", "website_clicks"))
    capsys.readouterr()

    db.init_db()

    assert f"Migrated database at {db_path} from schema version {version} to 13." in capsys.readouterr().out
    assert user_version(db_path) == 13
    for table in old:
        now = rows(db_path, f"SELECT {', '.join(columns[table])} FROM {table}")
        assert sorted(now, key=repr) == before[table], table
    assert table_names(db_path) == set(ALL_TABLES)
    assert code_counts(db_path) == [0, 0]
    assert rows(db_path, "PRAGMA integrity_check") == [("ok",)]
    assert rows(db_path, "PRAGMA foreign_key_check") == []


def test_rc38a_c01_a_migrated_database_has_the_shape_of_a_fresh_one(db_path, tmp_path, monkeypatch):
    build_v12_database(db_path)
    db.init_db()
    fresh = tmp_path / "fresh_reference.db"
    monkeypatch.setenv("RAINCHECK_DB_PATH", str(fresh))
    db.init_db()
    assert user_version(fresh) == user_version(db_path) == 13
    assert table_names(fresh) == table_names(db_path) == set(ALL_TABLES)
    for table in ALL_TABLES:
        assert table_shape(db_path, table) == table_shape(fresh, table), table


# (name, type, not null, default, position in the primary key)
COLUMNS = {
    "website_codes": [
        ("token_hash", "TEXT", 1, None, 1), ("purpose", "TEXT", 1, None, 0), ("email", "TEXT", 1, None, 0),
        ("code_hash", "TEXT", 0, None, 0), ("tries", "INTEGER", 1, "0", 0), ("asked_at", "TEXT", 1, None, 0),
    ],
    "website_requests": [
        ("request_key", "TEXT", 1, None, 1), ("email", "TEXT", 1, None, 0), ("password_hash", "TEXT", 0, None, 0),
        ("asked_at", "TEXT", 1, None, 0), ("declined_at", "TEXT", 0, None, 0),
    ],
}


def refused(conn, statement, values):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(statement, values)


@pytest.mark.parametrize("build", [None, build_v12_database], ids=["fresh", "migrated"])
def test_rc38a_c01_the_two_new_tables_are_the_specs(build, db_path):
    if build:
        build(db_path)
    db.init_db()
    for table, columns in COLUMNS.items():
        assert [row[1:] for row in rows(db_path, f"PRAGMA table_info({table})")] == columns, table
        assert rows(db_path, f"PRAGMA foreign_key_list({table})") == [], table

    conn = sqlite3.connect(db_path)
    try:
        code = "INSERT INTO website_codes (token_hash, purpose, email, code_hash, tries, asked_at) VALUES (?,?,?,?,?,?)"
        conn.execute(code, ("a" * 64, "create", ADDRESS, "b" * 64, 0, "t"))
        conn.execute(code, ("c" * 64, "forgot", ADDRESS, None, 5, "t"))  # one address may have several codes
        conn.execute(code, ("d" * 64, "forgot", "a@b", None, 0, "t"))
        for bad in (
            ("a" * 64, "create", ADDRESS, None, 0, "t"), ("e" * 63, "create", ADDRESS, None, 0, "t"),
            (None, "create", ADDRESS, None, 0, "t"), ("e" * 64, "reset", ADDRESS, None, 0, "t"),
            ("e" * 64, None, ADDRESS, None, 0, "t"), ("e" * 64, "create", "User@example.com", None, 0, "t"),
            ("e" * 64, "create", "ab", None, 0, "t"), ("e" * 64, "create", "x" * 255, None, 0, "t"),
            ("e" * 64, "create", None, None, 0, "t"), ("e" * 64, "create", ADDRESS, "b" * 63, 0, "t"),
            ("e" * 64, "create", ADDRESS, None, -1, "t"), ("e" * 64, "create", ADDRESS, None, None, "t"),
            ("e" * 64, "create", ADDRESS, None, 0, None),
        ):
            refused(conn, code, bad)

        request = (
            "INSERT INTO website_requests (request_key, email, password_hash, asked_at, declined_at) VALUES (?,?,?,?,?)"
        )
        conn.execute(request, ("a" * 32, ADDRESS, "h", "t", None))
        conn.execute(request, ("b" * 32, "declined@example.com", None, "t", "t"))
        for bad in (
            ("a" * 32, "new@example.com", "h", "t", None), ("c" * 32, ADDRESS, "h", "t", None),
            ("c" * 31, "new@example.com", "h", "t", None), (None, "new@example.com", "h", "t", None),
            ("c" * 32, "New@example.com", "h", "t", None), ("c" * 32, "ab", "h", "t", None),
            ("c" * 32, "x" * 255, "h", "t", None), ("c" * 32, None, "h", "t", None),
            ("c" * 32, "new@example.com", "h", None, None),
            ("c" * 32, "new@example.com", None, "t", None),  # waiting without a password
            ("c" * 32, "new@example.com", "h", "t", "t"),  # declined but still with one
        ):
            refused(conn, request, bad)
    finally:
        conn.close()


@pytest.mark.parametrize("build", [None, build_v12_database], ids=["fresh", "migrated"])
def test_rc38a_c01_a_second_run_changes_nothing(build, db_path, capsys):
    if build:
        build(db_path)
    db.init_db()
    assert user_version(db_path) == 13
    before = dump_tables(db_path, ALL_TABLES)
    schema = rows(db_path, "SELECT name, sql FROM sqlite_master ORDER BY name")
    capsys.readouterr()

    db.init_db()

    assert "Migrated database" not in capsys.readouterr().out
    assert dump_tables(db_path, ALL_TABLES) == before
    assert rows(db_path, "SELECT name, sql FROM sqlite_master ORDER BY name") == schema


def test_rc38a_c01_a_failing_migration_13_leaves_version_12_untouched(db_path, monkeypatch):
    build_v12_database(db_path)
    before = dump_tables(db_path, V12_TABLES)
    assert 13 in db.MIGRATIONS
    monkeypatch.setitem(db.MIGRATIONS, 13, db.MIGRATIONS[13] + ("INSERT INTO no_such_table VALUES (1)",))

    with pytest.raises(sqlite3.OperationalError):
        db.init_db()

    assert user_version(db_path) == 12
    assert table_names(db_path) == set(V12_TABLES)
    assert dump_tables(db_path, V12_TABLES) == before


def test_rc38a_c01_rehearsal_of_the_macs_upgrade_from_version_12(tmp_path):
    original = build_v12_database(tmp_path / "original_v12.db")
    original_bytes = original.read_bytes()
    working = tmp_path / "working_copy.db"
    shutil.copyfile(original, working)

    result = _run_db_script(working)

    assert result.returncode == 0, result.stderr
    assert "from schema version 12 to 13." in result.stdout
    assert dump_tables(working, V12_TABLES) == dump_tables(original, V12_TABLES)
    assert code_counts(working) == [0, 0]
    assert original.read_bytes() == original_bytes


def test_rc38a_c01_the_readme_has_the_step_to_13_and_the_new_tables():
    section = _upgrade_section()
    for needle in ("from schema version 12 to 13.", *CODE_TABLES, "website_server.py uninstall",
                   "website_server.py install", "~/RainCheck-backups", "password hash"):
        assert needle in section, needle


def test_rc38a_c01_the_database_guide_describes_the_new_tables():
    text = (ROOT / "docs" / "database.md").read_text(encoding="utf-8")
    for needle in CODE_TABLES:
        assert needle in text, needle


# ---------------------------------------------------------------- criterion 2


@pytest.fixture
def version_12_server(db_path, monkeypatch):
    build_v12_database(db_path)
    with serving(monkeypatch, db_path, Clock()) as server:
        yield server


@pytest.mark.parametrize(
    "path, line", [("/", "Thelistingscouldnotberead."), ("/sold", "Thesoldlistingscouldnotberead.")]
)
@pytest.mark.parametrize("with_cookie", [True, False], ids=["cookie", "no-cookie"])
def test_rc38a_c02_with_version_12_the_pages_answer_503_without_a_login_form(version_12_server, path, line, with_cookie):
    before = version_12_server.db.read_bytes()
    answer = version_12_server.get(path) if with_cookie else version_12_server.get(path, cookie=None)
    assert answer.status == 503
    assert line in page_words(answer.document)
    for tag in ("input", "form"):
        assert answer.document.all(tag) == [], tag
    assert "made-up sold title" not in answer.text and "madeUpSold11" not in answer.text
    assert version_12_server.db.read_bytes() == before


def test_rc38a_c02_with_version_12_the_other_requests_answer_503_and_the_log_names_only_the_error(
    version_12_server, tmp_path, capfd
):
    server = version_12_server
    before = server.db.read_bytes()
    answers = [
        server.get("/listings"), server.get("/status"), server.get("/listings", cookie=None),
        server.get("/status", cookie=None), login(server.port), post(server.port, "/update", cookie=None),
        post(server.port, "/logout"),
    ]
    for answer in answers:
        assert answer.status == 503, answer.status
        assert cookies_set(answer) == []
        for private in ("title", "madeUpSold11", str(tmp_path), "Traceback", "sqlite3."):
            assert private not in answer.text
    assert server.db.read_bytes() == before
    captured = capfd.readouterr()
    logged = "".join(server.logged)
    assert "SchemaVersionError" in logged
    for private in (EMAIL, PASSWORD, str(tmp_path), "expects version"):
        assert private not in logged + captured.out + captured.err


def test_rc38a_c02_doctor_runs_on_a_version_13_database(db_path, capsys):
    import reports

    db.init_db()
    assert user_version(db_path) == 13
    capsys.readouterr()
    assert reports.main(["doctor"]) in (0, None)
    assert "doctor: 0 error findings" in capsys.readouterr().out


def test_rc38a_c02_doctor_refuses_a_version_12_database(db_path, capsys):
    import reports

    build_v12_database(db_path)
    before = db_path.read_bytes()
    try:
        code = reports.main(["doctor"])
    except SystemExit as stop:
        code = stop.code
    assert code == 1
    assert "expects version 13" in capsys.readouterr().err
    assert db_path.read_bytes() == before


def test_rc38a_c02_the_daily_job_refuses_version_12(site, capfd):
    conn = sqlite3.connect(site.db)
    try:
        conn.execute("DROP TABLE IF EXISTS website_codes")
        conn.execute("DROP TABLE IF EXISTS website_requests")
        conn.execute("PRAGMA user_version = 12")
        conn.commit()
    finally:
        conn.close()
    before = site.db.read_bytes()

    assert site.check(DAY1) == 1

    assert "expects version 13" in capfd.readouterr().err
    assert site.yahoo.calls == []
    assert site.db.read_bytes() == before


# ---------------------------------------------------------------- criterion 10


def test_rc38a_c10_the_aws_upload_steps_empty_the_new_tables_in_the_copy_before_vacuum(db_path):
    text = (ROOT / "docs" / "aws-operations.md").read_text(encoding="utf-8")
    section = text.split("### Production preflight and initial upload", 1)[1].split("\n### ", 1)[0]
    (statement,) = re.findall(r"""sqlite3 "\$UPLOAD_PATH" '([^']*VACUUM;[^']*)'""", section)
    for table in CODE_TABLES:
        assert table in statement, table
        assert statement.index(table) < statement.index("VACUUM"), table
    private = ("waiting@example.com", "scrypt$made-up", "asker@example.com", "f" * 64, "e" * 64)
    db.init_db()
    conn = sqlite3.connect(db_path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO website_codes (token_hash, purpose, email, code_hash, asked_at) "
                "VALUES (?,'create','asker@example.com',?,'t')", ("f" * 64, "e" * 64),
            )
            conn.execute(
                "INSERT INTO website_requests (request_key, email, password_hash, asked_at) "
                "VALUES (?,'waiting@example.com','scrypt$made-up','t')", ("d" * 32,),
            )
        conn.executescript(statement)
    finally:
        conn.close()
    assert code_counts(db_path) == [0, 0]
    stored = db_path.read_bytes()
    for text_ in private:
        assert text_.encode() not in stored, text_
