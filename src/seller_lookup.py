"""The nightly lookup: each new seller's username and reviews (RC-34d), and missing sizes (RC-34e).

The daily runner starts it after the day's email.  It opens a few auction pages each night, first for the
listings whose title gives no size and then for sellers, and one page answers both.
It stops at the first answer from Yahoo that it does not expect.

It prints no seller ID, username, title, description, size, or auction address,
and an error only by its class name.

Command:
    python src/seller_lookup.py
"""

from datetime import datetime, timedelta, timezone
import logging
import os
from pathlib import Path
import sys
import time

from dotenv import load_dotenv

import db
import local_runner
import sendemail
from watch import short_title, website
from watch import config as watch_config
from watch.yahoo_source import SellerPageError, fetch_auction_page

MAX_PAGES = 40
PAGE_PAUSE_SECONDS = 5
# by the wall clock, so a lookup that slept with the Mac stops when it wakes
TIME_LIMIT = timedelta(minutes=10)
# This many unusable pages in a row means Yahoo's page has probably changed.
MAX_UNUSABLE_IN_A_ROW = 3


def _utc_now() -> datetime:
    """The real clock; a module-level function so tests can replace it."""
    return datetime.now(timezone.utc)


def _end(result: str, code: int, *, read: int = 0, skipped: int = 0, left: int = 0, sizes: int = 0) -> int:
    """The last line, which runner.log keeps."""
    print(f"sellers read={read} skipped={skipped} left={left} sizes={sizes} result={result}", flush=True)
    return code


def _error(what: str, error: Exception) -> None:
    # the class name only: an error's text could carry a seller ID or an address
    print(f"Error: {what} ({type(error).__name__})", file=sys.stderr, flush=True)


def _may_ask(settings) -> bool:
    """The day's check is done, and every brand worked in the latest read."""
    if local_runner.daily_check_is_due(_utc_now(), settings):
        return False
    state = db.get_website_state()
    return state is not None and state["problem"] is None


def _brands():
    """The watched brands. Without them no title's size is known, but sellers can still be read."""
    try:
        return watch_config.load_watch_config().config.brands
    except Exception as error:
        _error("could not read the watch config", error)
        return {}


def _page_size(page, is_bag: bool, may_be_shoes: bool) -> str | None:
    try:
        return short_title.page_size(
            page.description, page.size_field, page.category_name, is_bag, may_be_shoes=may_be_shoes
        )
    except Exception as error:
        # a stranger's text that the rules cannot read is a page without a size, and the seller is still saved
        _error("could not read a size", error)
        return None


def _read_auction_pages() -> int:
    started = _utc_now()
    brands = _brands()
    listings = db.get_website_rows()
    todo = website.pages_to_read(listings, db.get_website_seller_rows(), started, brands=brands)
    bags, shoes = website.title_facts(listings, brands)
    read = skipped = unusable = asked = sizes = 0
    result = "ok"
    try:
        for url, auction_id, seller_id in todo:
            if asked == MAX_PAGES:
                result = "stopped"
                break
            if asked:
                time.sleep(PAGE_PAUSE_SECONDS)
            # looked at after the pause, during which the Mac may have slept
            if _utc_now() - started > TIME_LIMIT:
                result = "stopped"
                break
            asked += 1
            try:
                page = fetch_auction_page(url, auction_id, seller_id)
            except SellerPageError:
                page = None
            except Exception as error:
                _error("could not read an auction page", error)
                result = "yahoo_error"
                break
            # saved one by one, so stopping early keeps what was already read.
            # without the brands we cannot tell a bag, so nothing is stored that would stop a later read
            # a page with none of the three parts stores nothing either, so that it is opened again
            if page is not None and brands and page.has_size_parts:
                size = _page_size(page, auction_id in bags, auction_id in shoes)
                db.save_website_size(auction_id, size, _utc_now())
                sizes += size is not None
            # unusable: no page, or no usable details of a seller that we expected
            if page is None or (seller_id is not None and page.seller is None):
                skipped += 1
                unusable += 1
                if unusable == MAX_UNUSABLE_IN_A_ROW:
                    result = "yahoo_error"
                    break
                continue
            unusable = 0
            if page.seller is not None:
                db.save_website_seller(seller_id, page.seller.name, page.seller.review_count, _utc_now())
            read += 1
    except Exception as error:
        _error("the lookup failed", error)
        result = "failed"

    if asked:
        # leave Yahoo alone before the next price update, longer if its answers ended this.
        # no problem is passed, so the page gets no failure line
        now = _utc_now()
        allowed_at = (
            now + website.LONGEST_WAIT if result == "yahoo_error"
            else website.next_update_at(now, everything_worked=True)
        )
        try:
            db.delay_website_update(allowed_at)
        except Exception as error:
            _error("could not delay the next price update", error)
            result = "failed"

    code = 0 if result in ("ok", "stopped") else 1
    return _end(result, code, read=read, skipped=skipped, left=len(todo) - read - skipped, sizes=sizes)


def main() -> int:
    # urllib3 puts the address in some of its warnings, and that address leads to the seller
    logging.getLogger("urllib3").setLevel(logging.CRITICAL)
    load_dotenv()
    if sendemail.is_dry_run():
        return _end("not_ready", 0)
    try:
        settings = local_runner.load_settings(os.environ, Path.home())
        # never waits: whoever holds the lock is reading Yahoo already
        lock_fd = local_runner.try_yahoo_lock(settings)
        if lock_fd is None:
            return _end("busy", 0)
        try:
            if not _may_ask(settings):
                return _end("not_ready", 0)
            return _read_auction_pages()
        finally:
            os.close(lock_fd)
    except Exception as error:
        _error("the lookup failed", error)
        return _end("failed", 1)


if __name__ == "__main__":
    raise SystemExit(main())
