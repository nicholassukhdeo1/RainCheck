"""RC-37a criteria 1, 2, and 8: schema version 13 and the copy that goes to AWS.

The version 11 database is built from the frozen tests/fixtures/db/schema_v11.sql, never from src/.
"""
import re
import shutil
import sqlite3
from pathlib import Path

import pytest

import db
from conftest import assert_db_is_temp
from dbhelpers import rows, user_version
from rc24b_db import ACCOUNT_TABLES, ALL_TABLES, CODE_TABLES, build_v5_database, dump_tables, table_names, table_shape
from rc34_helpers import DAY1, site  # noqa: F401
from rc34b_helpers import Clock, page_words, serving
from rc37a_helpers import EMAIL, PASSWORD, FakeScrypt, command, cookies_set, login, post
from test_rc24b_upgrade import _run_db_script, _upgrade_section
from test_rc35a_upgrade import build_v10_database

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_V11 = ROOT / "tests" / "fixtures" / "db" / "schema_v11.sql"
V11_TABLES = tuple(table for table in ALL_TABLES if table not in ACCOUNT_TABLES + CODE_TABLES)
MADE_UP_HASH = "scrypt$made-up-hash-for-the-upload-test"


@pytest.fixture
def db_path(tmp_path):
    assert_db_is_temp(tmp_path)
    return tmp_path / "test.db"


def build_v11_database(path):
    """A version 11 database with a row in every table that version 10 or 11 fills."""
    old = path.with_name("v10_source.db")
    build_v10_database(old)
    conn = sqlite3.connect(path)
    try:
        conn.executescript(SCHEMA_V11.read_text(encoding="utf-8"))
        conn.execute("ATTACH ? AS old", (str(old),))
        with conn:
            names = [row[0] for row in conn.execute("SELECT name FROM old.sqlite_master WHERE type = 'table'")]
            # parents before the tables that point at them
            for table in (table for table in V11_TABLES if table in names):
                columns = ", ".join(row[1] for row in conn.execute(f"PRAGMA old.table_info({table})"))
                conn.execute(f"INSERT INTO main.{table} ({columns}) SELECT {columns} FROM old.{table}")
            conn.execute("INSERT OR IGNORE INTO brands (id, name, yahoo_brand_id) VALUES (900, 'Made Up', '900')")
            conn.execute(
                "INSERT INTO listings (brand_id, url, title, price_yen, first_seen_at, last_seen_at) "
                "VALUES (900, 'https://example.test/made-up', 'made-up title', 100, 'f', 'l')"
            )
            conn.execute("UPDATE website_listings SET page_tries = 2")
            conn.execute(
                "INSERT INTO website_sold VALUES "
                "('madeUpSold11','1','b','made-up sold title',NULL,5,1,'2026-11-28T10:00:00+00:00',NULL,'M','r')"
            )
            conn.execute("PRAGMA user_version = 11")
    finally:
        conn.close()
        old.unlink()
    return path


def account_counts(path):
    return [rows(path, f"SELECT COUNT(*) FROM {table}")[0][0] for table in ACCOUNT_TABLES]


# ---------------------------------------------------------------- criterion 1


def test_rc37a_c01_the_frozen_version_11_schema_has_no_account_table():
    text = SCHEMA_V11.read_text(encoding="utf-8")
    assert text.startswith("-- Schema version 11 (PRAGMA user_version = 11).")
    for table in ACCOUNT_TABLES:
        assert table not in text


def test_rc37a_c01_the_code_and_the_schema_file_are_at_version_13():
    assert db.SCHEMA_VERSION == 13
    assert sorted(db.MIGRATIONS) == list(range(1, 14))
    first_line = (ROOT / "src" / "schema.sql").read_text(encoding="utf-8").splitlines()[0]
    assert first_line == "-- Schema version 13 (PRAGMA user_version = 13)."


@pytest.mark.parametrize("build, version", [(build_v5_database, 5), (build_v11_database, 11)], ids=["v5", "v11"])
def test_rc37a_c01_an_older_database_reaches_13_with_every_value_unchanged(build, version, db_path, capsys):
    build(db_path)
    old = tuple(table for table in V11_TABLES if table in table_names(db_path))
    before = dump_tables(db_path, old)
    columns = {table: [row[1] for row in rows(db_path, f"PRAGMA table_info({table})")] for table in old}
    assert all(before[table] for table in ("brands", "listings")), "the old database holds nothing to keep"
    if version == 11:
        assert all(before[table] for table in ("website_listings", "website_sold", "website_sellers"))
    capsys.readouterr()

    db.init_db()

    assert f"Migrated database at {db_path} from schema version {version} to 13." in capsys.readouterr().out
    assert user_version(db_path) == 13
    for table in old:
        now = rows(db_path, f"SELECT {', '.join(columns[table])} FROM {table}")
        assert sorted(now, key=repr) == before[table], table
    assert table_names(db_path) == set(ALL_TABLES)
    assert account_counts(db_path) == [0, 0, 0]
    assert rows(db_path, "PRAGMA integrity_check") == [("ok",)]
    assert rows(db_path, "PRAGMA foreign_key_check") == []


def test_rc37a_c01_a_migrated_database_has_the_shape_of_a_fresh_one(db_path, tmp_path, monkeypatch):
    build_v11_database(db_path)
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
    "website_users": [
        ("id", "INTEGER", 0, None, 1), ("email", "TEXT", 1, None, 0), ("password_hash", "TEXT", 1, None, 0),
        ("is_admin", "INTEGER", 1, "0", 0), ("link_key", "BLOB", 1, None, 0), ("created_at", "TEXT", 1, None, 0),
    ],
    "website_sessions": [
        ("token_hash", "TEXT", 1, None, 1), ("user_id", "INTEGER", 1, None, 0), ("expires_at", "TEXT", 1, None, 0),
    ],
    "website_clicks": [
        ("user_id", "INTEGER", 1, None, 1), ("auction_id", "TEXT", 1, None, 2), ("opened_at", "TEXT", 1, None, 0),
        ("returns_at", "TEXT", 1, None, 0),
    ],
}


@pytest.mark.parametrize("build", [None, build_v11_database], ids=["fresh", "migrated"])
def test_rc37a_c01_the_three_new_tables_are_the_specs(build, db_path):
    if build:
        build(db_path)
    db.init_db()
    for table, columns in COLUMNS.items():
        assert [row[1:] for row in rows(db_path, f"PRAGMA table_info({table})")] == columns, table
    for table in ("website_sessions", "website_clicks"):
        ((_, _, parent, source, target, _, on_delete, _),) = rows(db_path, f"PRAGMA foreign_key_list({table})")
        assert (parent, source, target, on_delete) == ("website_users", "user_id", "id", "CASCADE"), table

    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        insert = "INSERT INTO website_users (email, password_hash, link_key, created_at) VALUES (?,?,?,'c')"
        conn.execute(insert, (EMAIL, "h", bytes(32)))
        conn.execute(insert, ("a@b", "h", bytes(32)))
        conn.execute(insert, ("x" * 254, "h", bytes(32)))
        for bad in (
            (EMAIL, "h", bytes(32)), ("User2@example.com", "h", bytes(32)), ("ab", "h", bytes(32)),
            ("x" * 255, "h", bytes(32)), (None, "h", bytes(32)), ("c@d.e", None, bytes(32)),
            ("c@d.e", "h", bytes(31)), ("c@d.e", "h", bytes(33)), ("c@d.e", "h", "x" * 32), ("c@d.e", "h", None),
        ):
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(insert, bad)
        (admin,) = conn.execute("SELECT is_admin FROM website_users WHERE email = ?", (EMAIL,)).fetchone()
        assert admin == 0
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE website_users SET is_admin = 2 WHERE email = ?", (EMAIL,))

        (user_id,) = conn.execute("SELECT id FROM website_users WHERE email = ?", (EMAIL,)).fetchone()
        session = "INSERT INTO website_sessions VALUES (?,?,?)"
        conn.execute(session, ("a" * 64, user_id, "e"))
        for bad in (("a" * 64, user_id, "e"), ("b" * 63, user_id, "e"), (None, user_id, "e"),
                    ("c" * 64, 999, "e"), ("d" * 64, user_id, None)):
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(session, bad)
        click = "INSERT INTO website_clicks VALUES (?,?,'o','r')"
        conn.execute(click, (user_id, "madeUpAuction1"))
        for bad in ((user_id, "madeUpAuction1"), (999, "madeUpAuction2"), (user_id, None)):
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(click, bad)
        conn.execute("DELETE FROM website_users WHERE id = ?", (user_id,))
        for table in ("website_sessions", "website_clicks"):
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == (0,), table
    finally:
        conn.close()


@pytest.mark.parametrize("build", [None, build_v11_database], ids=["fresh", "migrated"])
def test_rc37a_c01_a_second_run_changes_nothing(build, db_path, capsys):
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


def test_rc37a_c01_a_failing_migration_12_leaves_version_11_untouched(db_path, monkeypatch):
    build_v11_database(db_path)
    before = dump_tables(db_path, V11_TABLES)
    assert 12 in db.MIGRATIONS
    monkeypatch.setitem(db.MIGRATIONS, 12, db.MIGRATIONS[12] + ("INSERT INTO no_such_table VALUES (1)",))

    with pytest.raises(sqlite3.OperationalError):
        db.init_db()

    assert user_version(db_path) == 11
    assert table_names(db_path) == set(V11_TABLES)
    assert dump_tables(db_path, V11_TABLES) == before


def test_rc37a_c01_rehearsal_of_the_macs_upgrade_from_version_11(tmp_path):
    original = build_v11_database(tmp_path / "original_v11.db")
    original_bytes = original.read_bytes()
    working = tmp_path / "working_copy.db"
    shutil.copyfile(original, working)

    result = _run_db_script(working)

    assert result.returncode == 0, result.stderr
    assert "from schema version 11 to 13." in result.stdout
    assert dump_tables(working, V11_TABLES) == dump_tables(original, V11_TABLES)
    assert account_counts(working) == [0, 0, 0]
    assert original.read_bytes() == original_bytes


def test_rc37a_c01_the_readme_has_the_step_to_12_the_new_tables_and_the_admin_account():
    section = _upgrade_section()
    for needle in ("from schema version 12 to 13.", *ACCOUNT_TABLES, "website_accounts.py add", "--admin",
                   "website_server.py uninstall", "website_server.py install", "~/RainCheck-backups"):
        assert needle in section, needle


def test_rc37a_c01_the_database_guide_describes_the_new_tables():
    text = (ROOT / "docs" / "database.md").read_text(encoding="utf-8")
    for needle in ACCOUNT_TABLES:
        assert needle in text, needle


# ---------------------------------------------------------------- criterion 2


@pytest.fixture
def version_11_server(db_path, monkeypatch):
    build_v11_database(db_path)
    with serving(monkeypatch, db_path, Clock()) as server:
        yield server


@pytest.mark.parametrize(
    "path, line", [("/", "Thelistingscouldnotberead."), ("/sold", "Thesoldlistingscouldnotberead.")]
)
@pytest.mark.parametrize("with_cookie", [True, False], ids=["cookie", "no-cookie"])
def test_rc37a_c02_with_version_11_the_pages_answer_503_without_a_login_form(version_11_server, path, line, with_cookie):
    before = version_11_server.db.read_bytes()
    answer = version_11_server.get(path) if with_cookie else version_11_server.get(path, cookie=None)
    assert answer.status == 503
    assert line in page_words(answer.document)
    for tag in ("input", "form"):
        assert answer.document.all(tag) == [], tag
    assert "made-up sold title" not in answer.text and "madeUpSold11" not in answer.text
    assert version_11_server.db.read_bytes() == before


def test_rc37a_c02_with_version_11_the_other_requests_answer_503_and_the_log_names_only_the_error(
    version_11_server, monkeypatch, tmp_path, capfd
):
    server = version_11_server
    before = server.db.read_bytes()
    answers = [
        server.get("/listings"), server.get("/status"), server.get("/listings", cookie=None),
        server.get("/status", cookie=None), login(server.port), post(server.port, "/update", cookie=None),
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


@pytest.mark.parametrize("fault", ["locked", "missing"])
def test_rc37a_c02_a_login_answers_503_when_the_database_cannot_be_used(db_path, monkeypatch, fault):
    from test_rc34b_server import locked_database, missing_database

    db.init_db()
    with serving(monkeypatch, db_path, Clock()) as server:
        FakeScrypt(monkeypatch)
        assert command(monkeypatch, ["add", EMAIL, "--admin"], [PASSWORD, PASSWORD]).code == 0
        with {"locked": locked_database, "missing": missing_database}[fault](db_path, monkeypatch):
            answer = login(server.port)
        assert answer.status == 503
        assert cookies_set(answer) == []
        assert login(server.port).status == 303, "the server goes on"
        logged = "".join(server.logged)
    assert EMAIL not in logged and PASSWORD not in logged


def test_rc37a_c02_the_daily_job_refuses_version_11_as_before(site, capfd):
    conn = sqlite3.connect(site.db)
    with conn:
        for table in ("website_clicks", "website_sessions", "website_users"):
            conn.execute(f"DROP TABLE IF EXISTS {table}")
        conn.execute("PRAGMA user_version = 11")
    conn.close()
    before = site.db.read_bytes()

    with pytest.raises(db.SchemaVersionError, match="expects version 13"):
        db.get_connection().close()
    assert site.check(DAY1) != 0

    assert "expects version 13" in capfd.readouterr().err
    assert site.yahoo.calls == []
    assert site.db.read_bytes() == before


# ---------------------------------------------------------------- criterion 8


def test_rc37a_c08_the_aws_upload_steps_empty_the_account_tables_in_the_copy_before_vacuum(db_path):
    text = (ROOT / "docs" / "aws-operations.md").read_text(encoding="utf-8")
    section = text.split("### Production preflight and initial upload", 1)[1].split("\n### ", 1)[0]
    (statement,) = re.findall(r"""sqlite3 "\$UPLOAD_PATH" '([^']*VACUUM;[^']*)'""", section)
    for table in ACCOUNT_TABLES:
        assert table in statement, table
        assert statement.index(table) < statement.index("VACUUM"), table
    db.init_db()
    conn = sqlite3.connect(db_path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO website_users (email, password_hash, is_admin, link_key, created_at) VALUES (?,?,1,?,'c')",
                (EMAIL, MADE_UP_HASH, bytes(32)),
            )
            conn.execute("INSERT INTO website_sessions VALUES (?,1,'e')", ("f" * 64,))
            conn.execute("INSERT INTO website_clicks VALUES (1,'madeUpClickedAuction','o','r')")
        conn.executescript(statement)  # the sqlite3 command also runs with foreign keys off
    finally:
        conn.close()
    assert account_counts(db_path) == [0, 0, 0]
    stored = db_path.read_bytes()
    for private in (EMAIL, MADE_UP_HASH, "f" * 64, "madeUpClickedAuction"):
        assert private.encode() not in stored, private
