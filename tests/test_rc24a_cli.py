"""RC-24a command behavior and isolation (criteria 33-43, 54-55)."""
import ast
import contextlib
import io
from pathlib import Path

import pytest
import requests

from rc24_pages import make_page, make_record
from rc24b_config import install_test_config


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/rc24/most_bid_rick_owens_2026-11-28.html"
# RC-24b criterion 51: the 14 listings with bids minus the two women's items (h1253314322, n1253958788).
SURVIVORS = [
    "q1253457050", "k1238908792", "w1253638859", "r1253690094", "g1253685291",
    "g1253587518", "h1253639756", "s1254022708", "v1254014004", "o1253345731",
    "t1253436786", "r1253321861",
]


@pytest.fixture(autouse=True)
def _watch_test_config(monkeypatch, tmp_path):
    """RC-24b: every main call reads the watch config, so each test gets the test config."""
    try:
        install_test_config(monkeypatch, tmp_path)
    except ModuleNotFoundError as error:
        if error.name != "watch.config":
            raise
        # Before RC-24b1 exists, the old command reads no config; once it does, a missing module is a failure.


@pytest.fixture(autouse=True)
def _version_6_database():
    """RC-24b2: every main call checks the database first, so each test gets a fresh version 6 database.

    init_db prints a line; it is swallowed here so it cannot reach a test's captured stdout.
    """
    import db

    with contextlib.redirect_stdout(io.StringIO()):
        db.init_db()


def command():
    import watch_run

    return watch_run


def install_fixture_fetch(monkeypatch):
    import watch.yahoo_source as source

    monkeypatch.setattr(source, "fetch_page", lambda _url: FIXTURE.read_text(encoding="utf-8"))


def install_no_sleep_command_fetch(monkeypatch):
    import watch.yahoo_source as source

    cli = command()
    real_fetch = source.fetch_most_bid_listings
    def fetch_without_wait(*args, **kwargs):
        kwargs["sleep"] = lambda _seconds: None
        return real_fetch(*args, **kwargs)
    monkeypatch.setattr(source, "fetch_most_bid_listings", fetch_without_wait)
    if hasattr(cli, "fetch_most_bid_listings"):
        monkeypatch.setattr(cli, "fetch_most_bid_listings", fetch_without_wait)


def test_rc24a_c33_superseded_by_rc24b_c51_fixture_command_prints_survivors_in_source_order(monkeypatch, capsys):
    install_fixture_fetch(monkeypatch)
    assert command().main(["--yahoo-brand-id", "103538"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 13
    assert [line.rsplit("/", 1)[-1] for line in lines[:-1]] == SURVIVORS
    assert lines[-1].startswith("funnel brand=103538 ")


def test_rc24a_c34_superseded_by_rc24b_c52_fixture_command_formats_listing_and_funnel_exactly(monkeypatch, capsys):
    install_fixture_fetch(monkeypatch)
    command().main(["--yahoo-brand-id", "103538"])
    lines = capsys.readouterr().out.splitlines()
    expected_title = "1円〜!! RICK OWENS リックオウエンス パンツ 22SS ドローストリング カーゴパンツ FOGACHINE ボトムス ジョガーパンツ チャコール"
    assert lines[0] == f"bids=14 | ¥23,500 | {expected_title} | https://auctions.yahoo.co.jp/jp/auction/q1253457050"
    # RC-24b2 appends " run=1" (the first run on a new database).
    assert lines[-1] == (
        "funnel brand=103538 pages=1 records=100 parsed=100 invalid=0 duplicate=0 zero_bids=86 with_bids=14 "
        "gate.not_womens.pass=12 gate.not_womens.fail=2 gate.negative_keywords.pass=14 gate.negative_keywords.fail=0 gate.item_type.pass=14 gate.item_type.fail=0 "
        "errors=0 unacked_review_failures=0 survivors=12 page_cap_reached=no run=1"
    )


def test_rc24a_c35_terminal_controls_are_sanitized_for_display(monkeypatch, capsys):
    import watch.yahoo_source as source

    monkeypatch.setattr(source, "fetch_page", lambda _url: make_page([make_record(title="a\nb\tc\x1b[31m  d")]))
    command().main(["--yahoo-brand-id", "103538"])
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].split(" | ")[2] == "a b c [31m d"
    assert len(lines) == 2


def test_rc24a_c36_superseded_by_rc24b_c58_zero_bid_listings_give_only_the_funnel_line_and_an_empty_page(monkeypatch, capsys):
    import watch.yahoo_source as source

    monkeypatch.setattr(source, "fetch_page", lambda _url: make_page([make_record(auctionId=f"a{i}", bidCount=0) for i in range(3)], total=3))
    assert command().main(["--yahoo-brand-id", "103538"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out == [
        "funnel brand=103538 pages=1 records=3 parsed=3 invalid=0 duplicate=0 zero_bids=3 with_bids=0 "
        "gate.not_womens.pass=0 gate.not_womens.fail=0 gate.negative_keywords.pass=0 gate.negative_keywords.fail=0 gate.item_type.pass=0 gate.item_type.fail=0 "
        "errors=0 unacked_review_failures=0 survivors=0 page_cap_reached=no run=1"
    ]
    import watch.review_page as review_page

    pages = sorted(Path(review_page.REVIEW_DIR).glob("*.html"))
    assert len(pages) == 1
    assert "Nothing was removed by a negative keyword, and no gate raised an error." in pages[0].read_text(encoding="utf-8")


def test_rc24a_c37_superseded_by_rc24b_c59_page_cap_is_success_and_reported_in_funnel(monkeypatch, capsys):
    import watch.yahoo_source as source

    install_no_sleep_command_fetch(monkeypatch)
    pages = {}
    for page_index, start in enumerate((1, 101, 201, 301, 401)):
        url = source.build_most_bid_url("103538", start)
        pages[url] = make_page([make_record(auctionId=f"p{page_index}a{i}", bidCount=1) for i in range(100)], total=1000)
    monkeypatch.setattr(source, "fetch_page", lambda url: pages[url])
    assert command().main(["--yahoo-brand-id", "103538"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert "page_cap_reached=yes" in lines[-1]


def test_rc24a_c38_connection_error_has_clean_failure_output(monkeypatch, capsys):
    import watch.yahoo_source as source

    monkeypatch.setattr(source, "fetch_page", lambda _url: (_ for _ in ()).throw(requests.ConnectionError("offline")))
    assert command().main(["--yahoo-brand-id", "103538"]) == 1
    result = capsys.readouterr()
    assert result.out == ""
    assert "Error: Yahoo request failed (ConnectionError)" in result.err


def test_rc24a_c39_http_error_reports_status_without_stdout(monkeypatch, capsys):
    import watch.yahoo_source as source

    response = type("Response", (), {"status_code": 503})()
    failure = requests.HTTPError("service unavailable", response=response)
    monkeypatch.setattr(source, "fetch_page", lambda _url: (_ for _ in ()).throw(failure))
    assert command().main(["--yahoo-brand-id", "103538"]) == 1
    result = capsys.readouterr()
    assert result.out == "" and "Error: Yahoo returned HTTP 503" in result.err


def test_rc24a_c40_layout_error_is_reported_without_stdout(monkeypatch, capsys):
    import watch.yahoo_source as source

    monkeypatch.setattr(source, "fetch_page", lambda _url: "<html></html>")
    assert command().main(["--yahoo-brand-id", "103538"]) == 1
    result = capsys.readouterr()
    assert result.out == "" and "Error: Yahoo page has no __NEXT_DATA__ script" in result.err


def test_rc24a_c40_empty_fetching_page_error_does_not_leak_metadata_to_stderr(monkeypatch, capsys):
    import watch.yahoo_source as source

    total_sentinel = "SECRET-META-42"
    monkeypatch.setattr(source, "fetch_page", lambda _url: make_page([], total=total_sentinel, is_fetching=True))

    assert command().main(["--yahoo-brand-id", "103538"]) == 1
    result = capsys.readouterr()

    assert result.out == ""
    assert "reports results" in result.err
    assert "empty" in result.err
    assert total_sentinel not in result.err


@pytest.mark.parametrize("argv", [
    ["--yahoo-brand-id", "abc"], ["--yahoo-brand-id", ""],
    ["--yahoo-brand-id", "1/2"], [],
])
def test_rc24a_c41_bad_or_missing_brand_id_is_usage_error_before_fetch(monkeypatch, argv):
    import watch.yahoo_source as source

    calls = []
    monkeypatch.setattr(source, "fetch_page", lambda url: calls.append(url))
    with pytest.raises(SystemExit) as error:
        command().main(argv)
    assert error.value.code == 2
    assert calls == []


def test_rc24a_c42_superseded_by_rc24b_c69_watch_code_has_no_imports_from_legacy_or_side_effect_modules():
    # RC-24b2 relaxes this: only src/watch_run.py may import db and sqlite3; src/watch/ may not.
    # RC-24c1 relaxes it again: src/watch_run.py may also import sendemail and listing_images.
    forbidden = {
        "matching", "db", "sendemail", "digest", "yahoo_scrape", "ebay_pricing", "lambda_handler",
        "listing_images", "sqlite3", "smtplib", "boto3",
    }
    paths = sorted((ROOT / "src/watch").glob("*.py")) + [ROOT / "src/watch_run.py"]
    assert paths and all(path.is_file() for path in paths)
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".", 1)[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".", 1)[0])
        allowed = {"db", "sqlite3", "sendemail", "listing_images"} if path == ROOT / "src/watch_run.py" else set()
        assert imported.isdisjoint(forbidden - allowed), f"{path.name} imports {sorted(imported & (forbidden - allowed))}"


# RC-24a criterion 43 (the command uses no database) is superseded by RC-24b criterion 94
# (a missing database fails the run), checked in tests/test_rc24b_recording.py.


def test_rc24a_c54_renamed_required_field_error_reaches_command_without_warning(monkeypatch, capsys, caplog):
    import watch.yahoo_source as source

    records = []
    for index in range(3):
        record = make_record(auctionId=f"a{index}")
        record["bids"] = record.pop("bidCount")
        records.append(record)
    monkeypatch.setattr(source, "fetch_page", lambda _url: make_page(records))
    with caplog.at_level("WARNING", logger="watch.yahoo_source"):
        assert command().main(["--yahoo-brand-id", "103538"]) == 1
    result = capsys.readouterr()
    assert result.out == ""
    assert "Error: Yahoo listing records changed shape: 0 of 3 records were valid; invalid fields: bidCount=3" in result.err
    assert caplog.records == []
