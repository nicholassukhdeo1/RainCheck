"""RC-25 criteria 58 to 60: the deal job exits 4 when it failed after the digest was sent (D62)."""
import pytest

import db
import yahoo_scrape
from test_yahoo_scrape import (  # noqa: F401  (yahoo_http is a fixture)
    URL_1,
    _fixed_listing,
    sql_rows,
    yahoo_http,
)


def _fail_recording(monkeypatch):
    def failing(deals, *, sources_by_url=None, **rate_arguments):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(db, "record_listing_matches", failing, raising=False)


def test_rc25_c58_recording_failure_after_a_sent_digest_exits_4_and_keeps_its_log_line(
    yahoo_http, seeded_db, sent_emails, monkeypatch, caplog
):
    _fail_recording(monkeypatch)
    with pytest.raises(SystemExit) as exc:
        yahoo_scrape.main()
    assert exc.value.code == 4
    assert len(sent_emails) == 1
    assert any("Post-send listing batch recording failed" in r.getMessage() for r in caplog.records)


def test_rc25_c59_an_item_failure_after_a_sent_digest_exits_4(
    yahoo_http, seeded_db, sent_emails, monkeypatch
):
    shared_url = "https://auctions.yahoo.co.jp/jp/auction/shared"
    monkeypatch.setattr(yahoo_scrape, "parse_listings", lambda html: [
        _fixed_listing("shared", shared_url, "Rick Owens Ramones Pod Shorts", 10000),
    ])
    original = yahoo_scrape.find_item_deals

    def fail_first_item(item, *args, **kwargs):
        if item.name == "rick owens ramones":
            raise ValueError("bad calculation")
        return original(item, *args, **kwargs)

    monkeypatch.setattr(yahoo_scrape, "find_item_deals", fail_first_item)
    with pytest.raises(SystemExit) as exc:
        yahoo_scrape.main()
    assert exc.value.code == 4
    assert len(sent_emails) == 1


def test_rc25_c59_an_unexpected_exception_after_a_sent_digest_exits_4(
    yahoo_http, seeded_db, sent_emails, monkeypatch
):
    real_info = yahoo_scrape.logger.info

    def exploding_info(message, *args, **kwargs):
        if str(message).startswith("Yahoo digest sent"):
            raise RuntimeError("unexpected")
        return real_info(message, *args, **kwargs)

    monkeypatch.setattr(yahoo_scrape.logger, "info", exploding_info)
    with pytest.raises(SystemExit) as exc:
        yahoo_scrape.main()
    assert exc.value.code == 4
    assert len(sent_emails) == 1


def test_rc25_c59_a_failed_send_still_exits_1(yahoo_http, seeded_db, monkeypatch):
    monkeypatch.setattr(yahoo_scrape, "send_email", lambda *args, **kwargs: False)
    with pytest.raises(SystemExit) as exc:
        yahoo_scrape.main()
    assert exc.value.code == 1


def test_rc25_c59_an_exception_before_the_send_still_exits_1(
    yahoo_http, seeded_db, sent_emails, monkeypatch
):
    def boom(_date):
        raise RuntimeError("rate lookup exploded")

    monkeypatch.setattr(yahoo_scrape, "resolve_yen_to_usd_rate", boom)
    with pytest.raises(SystemExit) as exc:
        yahoo_scrape.main()
    assert exc.value.code == 1
    assert sent_emails == []


def test_rc25_c59_the_preview_path_is_unchanged(yahoo_http, seeded_db, sent_emails, monkeypatch):
    _fail_recording(monkeypatch)
    monkeypatch.setenv("RAINCHECK_DRY_RUN", "0")
    assert yahoo_scrape.main(preview=True, send_preview=True) == 0
    assert len(sent_emails) == 1


def test_rc25_c60_the_lambda_treats_exit_4_as_a_failure(monkeypatch):
    import ebay_pricing
    import lambda_handler
    from types import SimpleNamespace

    monkeypatch.setattr(
        ebay_pricing, "refresh_market_prices",
        lambda: SimpleNamespace(had_failure=False, failed_item_ids=()),
    )

    def exit_4():
        raise SystemExit(4)

    monkeypatch.setattr(yahoo_scrape, "main", exit_4)
    assert lambda_handler._run_jobs() is True
