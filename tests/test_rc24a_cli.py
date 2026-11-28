"""RC-24a command behavior and isolation (criteria 33-43, 54-55)."""
import ast
from pathlib import Path

import pytest
import requests

from rc24_pages import make_page, make_record


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/rc24/most_bid_rick_owens_2026-11-28.html"
SURVIVORS = [
    "h1253314322", "q1253457050", "k1238908792", "w1253638859", "r1253690094",
    "g1253685291", "g1253587518", "h1253639756", "s1254022708", "v1254014004",
    "n1253958788", "o1253345731", "t1253436786", "r1253321861",
]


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


def test_rc24a_c33_fixture_command_prints_survivors_in_source_order(monkeypatch, capsys):
    install_fixture_fetch(monkeypatch)
    assert command().main(["--yahoo-brand-id", "103538"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 15
    assert [line.rsplit("/", 1)[-1] for line in lines[:-1]] == SURVIVORS
    assert lines[-1].startswith("funnel brand=103538 ")


def test_rc24a_c34_fixture_command_formats_listing_and_funnel_exactly(monkeypatch, capsys):
    install_fixture_fetch(monkeypatch)
    command().main(["--yahoo-brand-id", "103538"])
    lines = capsys.readouterr().out.splitlines()
    expected_title = "1円〜!! RICK OWENS リックオウエンス パンツ 22SS ドローストリング カーゴパンツ FOGACHINE ボトムス ジョガーパンツ チャコール"
    assert lines[1] == f"bids=14 | ¥23,500 | {expected_title} | https://auctions.yahoo.co.jp/jp/auction/q1253457050"
    assert lines[-1] == "funnel brand=103538 pages=1 records=100 parsed=100 invalid=0 duplicate=0 gate.bids_above_zero.pass=14 gate.bids_above_zero.fail=86 survivors=14 page_cap_reached=no"


def test_rc24a_c35_terminal_controls_are_sanitized_for_display(monkeypatch, capsys):
    import watch.yahoo_source as source

    monkeypatch.setattr(source, "fetch_page", lambda _url: make_page([make_record(title="a\nb\tc\x1b[31m  d")]))
    command().main(["--yahoo-brand-id", "103538"])
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].split(" | ")[2] == "a b c [31m d"
    assert len(lines) == 2


def test_rc24a_c36_zero_survivors_is_success_with_only_funnel_line(monkeypatch, capsys):
    import watch.yahoo_source as source

    monkeypatch.setattr(source, "fetch_page", lambda _url: make_page([make_record(auctionId=f"a{i}", bidCount=0) for i in range(3)], total=3))
    assert command().main(["--yahoo-brand-id", "103538"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 1
    assert "survivors=0" in out[0]


def test_rc24a_c37_page_cap_is_success_and_reported_in_funnel(monkeypatch, capsys):
    import watch.yahoo_source as source

    install_no_sleep_command_fetch(monkeypatch)
    pages = {}
    for page_index, start in enumerate((1, 101, 201, 301, 401)):
        url = source.build_most_bid_url("103538", start)
        pages[url] = make_page([make_record(auctionId=f"p{page_index}a{i}", bidCount=1) for i in range(100)], total=1000)
    monkeypatch.setattr(source, "fetch_page", lambda url: pages[url])
    assert command().main(["--yahoo-brand-id", "103538"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[-1].endswith("page_cap_reached=yes")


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


def test_rc24a_c42_watch_code_has_no_imports_from_legacy_or_side_effect_modules():
    forbidden = {"db", "sendemail", "digest", "yahoo_scrape", "ebay_pricing", "lambda_handler", "listing_images", "sqlite3", "smtplib", "boto3"}
    paths = sorted((ROOT / "src/watch").glob("*.py")) + [ROOT / "src/watch_run.py"]
    assert paths and all(path.is_file() for path in paths)
    imported = set()
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".", 1)[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".", 1)[0])
    assert imported.isdisjoint(forbidden)


def test_rc24a_c43_successful_command_does_not_create_configured_database(monkeypatch, tmp_path, capsys):
    db_path = tmp_path / "should-not-exist.db"
    monkeypatch.setenv("RAINCHECK_DB_PATH", str(db_path))
    install_fixture_fetch(monkeypatch)
    assert command().main(["--yahoo-brand-id", "103538"]) == 0
    capsys.readouterr()
    assert not db_path.exists()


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
