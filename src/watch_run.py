"""Run the watch pipeline for one Yahoo brand or every configured brand, or acknowledge review page failures.

--all-brands checks every brand and puts them in one email (RC-26); the daily runner uses it.
--email also sends the bids email (RC-24c1); --preview prints it and --send-preview sends it as a preview,
and neither of those stores a run or marks anything as emailed.
--failed-file and --retry are how the daily runner tries a failed brand again later (RC-31).
--website-day is how the daily runner has a check saved for the local website (RC-34a).
--update-website is how the website updates its prices (RC-34c): it saves each brand as it is read, and does nothing else.
"""

import argparse
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from functools import partial
import logging
import os
from pathlib import Path
import sqlite3
import sys
import unicodedata

from dotenv import load_dotenv
import requests
from urllib3.exceptions import MaxRetryError

import db
import listing_images
import local_runner
import sendemail
import state_files
from watch import bids_email
from watch import config as watch_config
from watch import review_latch, review_page, website
from watch.gates import TRUSTED_SKIP_PREFIX, UNKNOWN_SELLER_REASON
from watch.pipeline import build_shared_gates, run_shared_stage, type_rule
from watch.yahoo_source import YahooSourceError, fetch_most_bid_listings

logger = logging.getLogger(__name__)

# Photos past this many bytes in total count as "no photo" (the same limit as the deal email, RC-19).
MAX_PHOTO_BYTES = 8 * 1024 * 1024
# A price update reads no further brand after this, so one that slept does not go on for hours (RC-34c).
UPDATE_LIMIT = timedelta(minutes=20)


def _brand_id(value: str) -> str:
    if not value or not value.isascii() or not value.isdigit():
        raise argparse.ArgumentTypeError("Yahoo brand ID must contain only ASCII digits")
    return value


def _day(value: str) -> str:
    try:
        # fromisoformat also reads other shapes, such as 20261128, so the text must survive the round trip
        if date.fromisoformat(value).isoformat() == value:
            return value
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("the day must be a date as YYYY-MM-DD")


def _safe_display_text(value: str) -> str:
    # Control characters from a title must not create extra terminal lines or escape sequences.
    return " ".join("".join(" " if unicodedata.category(char) == "Cc" else char for char in value).split())


def _utc_now() -> datetime:
    # A module-level function so tests can replace the clock.
    return datetime.now(timezone.utc)


def _setup_logging() -> None:
    root = logging.getLogger()
    if not root.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        root.addHandler(handler)
        root.setLevel(logging.INFO)


def _discard_page(page_path) -> None:
    """Delete the page written for a run that then failed to store, ignoring a failure to delete."""
    if page_path is None:
        return
    try:
        Path(page_path).unlink()
    except OSError:
        pass


def _acknowledge() -> int:
    """--ack: clear the failure marker and do nothing else (no config, no fetch, no page)."""
    try:
        state = review_latch.clear_review_marker()
    except OSError as error:
        print(f"Error: could not remove the review page failure marker ({type(error).__name__})", file=sys.stderr)
        return 1

    # Printed only after the marker is gone, so a failed --ack prints nothing on stdout.
    if state.unreadable:
        print(f"Cleared an unreadable review page failure marker at {review_latch.MARKER_PATH}.")
    elif not state.failures:
        print("No unacknowledged review page failures.")
    else:
        count = len(state.failures)
        noun = "failure" if count == 1 else "failures"
        print(f"Acknowledged {count} review page {noun} since {state.since.isoformat()}:")
        for failure in state.failures:
            run = "none" if failure.run_id is None else failure.run_id
            started = failure.started_at.astimezone(timezone.utc).isoformat()
            print(f"- {started} brand={failure.yahoo_brand_id} run={run} error={failure.error}")
        print(f"Cleared {review_latch.MARKER_PATH}.")
    return 0


def _record_page_failure(started_at: datetime, brand_id: str, run_id: int, error_name: str, state):
    """Add this run's page failure to the marker; returns (unacked count, state to nag about)."""
    # the run ID lets Nick find the run's stored snapshots and rebuild the page
    failure = review_latch.ReviewFailure(started_at, brand_id, run_id, error_name)
    try:
        review_latch.add_review_failure(failure)
    except (OSError, review_latch.ReviewMarkerError) as marker_error:
        print(f"ERROR: REVIEW PAGE NOT WRITTEN ({error_name})", file=sys.stderr)
        print(
            f"ERROR: could not write the review page failure marker at {review_latch.MARKER_PATH} "
            f"({type(marker_error).__name__}); later runs will not warn about this failure",
            file=sys.stderr,
        )
        # No further latch: this run's own failure still counts, even though no file holds it.
        if state.unreadable:
            return state.unacked_count + 1, state
        known = review_latch.ReviewMarkerState(state.failures + (failure,), False)
        return known.unacked_count, known

    print(
        f"ERROR: REVIEW PAGE NOT WRITTEN ({error_name}), recorded in {review_latch.MARKER_PATH}",
        file=sys.stderr,
    )
    updated = review_latch.read_review_marker()
    if not updated.unreadable and not state.unreadable:
        # an earlier brand's failure that no file could hold must stay counted for the rest of this run
        unwritten = tuple(known for known in state.failures if known not in updated.failures)
        updated = review_latch.ReviewMarkerState(unwritten + updated.failures, False)
    return updated.unacked_count, updated


class _SendFailed(Exception):
    """Raised inside recording_watch_emails so Gmail refusing the email rolls the marking back."""


def _send(email) -> bool:
    """Send one built email; any failure is False, logged with the class name only (never server text)."""
    try:
        return bool(
            sendemail.send_email(email.subject, email.html, email.text, inline_images=email.inline_images)
        )
    except Exception as error:
        logger.error("Unable to send email (%s)", type(error).__name__)
        return False


def _prepare_photos(listings, used_bytes=0) -> dict:
    """Photos for one brand's listings; a listing that gets no photo is simply left out of the result.

    used_bytes is what other brands' photos already take in the same email.
    """
    photos = {}
    total_bytes = used_bytes
    # one budget per brand: the module limits it to 60 requests and 300 seconds
    with listing_images.image_budget():
        for listing in listings:
            try:
                photo = listing_images.prepare_listing_image(listing.url, listing.image_url)
            except Exception as error:
                # a broken photo only costs that row its photo
                logger.warning("Photo failed (%s)", type(error).__name__)
                photo = None
            if photo is None or total_bytes + len(photo.data) > MAX_PHOTO_BYTES:
                continue
            total_bytes += len(photo.data)
            photos[listing.auction_id] = photo
    return photos


def _page_summary(check, already_emailed_count) -> bids_email.PageSummary:
    source, stage = check.source, check.stage

    def removed_by(gate_name, reason=None):
        # a gate that raised is counted as an error, not as a removal
        return sum(
            1
            for verdict in stage.verdicts
            for result in verdict.results
            if result.gate == gate_name and not result.passed and not result.error
            and (reason is None or result.reason == reason)
        )

    unknown_sellers = removed_by("banned_seller", UNKNOWN_SELLER_REASON)
    # only survivors: a listing that a gate error still removed did not get through on trust
    trusted_passed = sum(
        verdict.passed and any(result.reason.startswith(TRUSTED_SKIP_PREFIX) for result in verdict.results)
        for verdict in stage.verdicts
    )

    return bids_email.PageSummary(
        listings_read=len(source.listings),
        zero_bid_count=stage.prefilter.zero_bid_count,
        with_bids_count=len(stage.prefilter.with_bids),
        womens_removed=removed_by("not_womens"),
        keyword_removed=removed_by("negative_keywords"),
        gate_error_count=stage.error_count,
        passed_count=len(check.survivors),
        already_emailed_count=already_emailed_count,
        invalid_count=source.invalid_count,
        page_cap_reached=source.page_cap_reached,
        min_price_yen=check.brand.min_price_yen,
        price_removed=removed_by("min_price"),
        page_name="brand page" if check.brand.category_page_id is None else "category page",
        # None means the brand has no such setting, so the footer does not mention it
        category_removed=removed_by("category_match") if check.brand.only_category_ids else None,
        price_rule_removed=removed_by("price_bids") if check.brand.price_bid_rules else None,
        strict_brand_name=check.strict_brand_name,
        strict_removed=removed_by("strict_brand"),
        name_search_count=len(check.brand.name_searches),
        empty_name_searches=source.empty_name_searches,
        unrelated_removed=removed_by("name_match"),
        banned_removed=removed_by("banned_seller") - unknown_sellers,
        unknown_seller_removed=unknown_sellers,
        trusted_passed=trusted_passed,
    )


def _item_types(checks) -> dict:
    """Auction ID -> item type (None means unsure), for every survivor of these brands.

    Asked of the rule again, not read from the stored reason, which the trusted sellers' bypass rewrites.
    """
    types = {}
    # Only survivors, so a brand whose gates removed a listing, or whose rule raised on it, has no say.
    # The brands are in config order, and the first real type wins: one brand's unsure hides nothing.
    for check in checks:
        rule = type_rule(check.brand)
        for listing in check.survivors:
            if types.get(listing.auction_id) is None:
                types[listing.auction_id] = rule.classify(listing).item_type
    return types


def _build_email(brand_name, listings, photos, summary, nag_state, *, item_types, preview):
    created_at = _utc_now()
    return bids_email.build_bids_email(
        listings,
        photos,
        summary,
        brand_name=brand_name,
        # the Mac's local date: the daily run opens at 19:00 New York time, already tomorrow in UTC
        run_date=created_at.astimezone().date(),
        created_at=created_at,
        nag_subject=review_latch.nag_subject(nag_state),
        nag_line=review_latch.nag_line(nag_state),
        item_types=item_types,
        preview=preview,
    )


@dataclass(frozen=True)
class _BrandCheck:
    """One brand's page after the gates. run_id is None in a preview, which stores nothing."""

    brand: watch_config.BrandConfig
    source: object
    stage: object
    survivors: tuple
    run_id: int | None = None
    strict_brand_name: str | None = None  # whose rules the strict_brand gate applied, for the footer
    read_at: datetime | None = None  # when Yahoo was read, for the website


class _BrandFailed(Exception):
    """This brand could not be checked. The message is the reason, and its Error: line is already printed."""


def _brand_failed(reason: str) -> _BrandFailed:
    print(f"Error: {reason}", file=sys.stderr)
    return _BrandFailed(reason)


def _send_and_mark(email, marks) -> tuple[str, int]:
    """Send one built email and mark its listings. Returns (result word, exit code 0, 1, or 4).

    marks holds (brand ID, run ID, auction IDs) for each brand with a new listing in the email.
    """
    if sendemail.is_dry_run():
        # print it through send_email and mark nothing, so a dry run never uses up a listing
        return ("dry_run", 0) if _send(email) else ("failed", 1)

    if not marks:
        # the "nothing new" email (D73): there is nothing to mark
        if not _send(email):
            print("Error: the email was not sent", file=sys.stderr)
            return "failed", 1
        return "nothing_new", 0

    # The rows go in before the send and commit after it: almost everything that can fail fails
    # before the email leaves, so a retry is safe (see db.recording_watch_emails).
    sent = False
    try:
        with db.recording_watch_emails(marks, _utc_now()):
            if not _send(email):
                raise _SendFailed
            sent = True
    except _SendFailed:
        print("Error: the email was not sent", file=sys.stderr)
        return "failed", 1
    except Exception as error:
        if sent:
            # Gmail accepted it but the commit failed: exit 4, so the runner stamps the day and does not retry
            # logger, not print: logging never raises when the log cannot be written
            logger.error("The email was sent but could not be marked as emailed (%s)", type(error).__name__)
            return "sent_not_recorded", 4
        print(f"Error: could not prepare to mark the listings ({type(error).__name__})", file=sys.stderr)
        return "failed", 1
    return "sent", 0


def _print_after_send(line: str, stream=None) -> None:
    try:
        print(line, file=stream)
    except OSError as error:
        # a log that cannot be written must not replace the exit code, which says whether to retry
        logger.error("Could not print the run's results (%s)", type(error).__name__)


def _split_new(check: _BrandCheck) -> tuple[list, int]:
    """The survivors not emailed before, for this brand or any other (D94), and how many were."""
    already_ids = db.get_emailed_auction_ids()
    new = [listing for listing in check.survivors if listing.auction_id not in already_ids]
    return new, len(check.survivors) - len(new)


def _send_bids_email(check: _BrandCheck, nag_state) -> int:
    """--yahoo-brand-id --email: one brand's email. Returns 0, 1, or 4."""
    brand = check.brand

    def finish(new, already, no_photo, result, code):
        _print_after_send(
            f"email brand={brand.yahoo_brand_id} new={new} already_emailed={already} no_photo={no_photo} result={result}"
        )
        return code

    try:
        new, already = _split_new(check)
    except Exception as error:
        print(f"Error: could not read the emailed listings ({type(error).__name__})", file=sys.stderr)
        return finish(0, 0, 0, "failed", 1)

    # no photo is fetched for a listing that is not going to be emailed
    photos = _prepare_photos(new)
    # created_at is taken after the photos, because they can take minutes
    summary = _page_summary(check, already)
    email = _build_email(
        brand.name, new, photos, summary, nag_state, item_types=_item_types([check]), preview=False
    )
    marks = [(brand.yahoo_brand_id, check.run_id, [listing.auction_id for listing in new])] if new else []
    result, code = _send_and_mark(email, marks)
    return finish(len(new), already, len(new) - len(photos), result, code)


def _build_daily_email(
    checks, listings_by_brand, already_by_brand, failed, nag_state, *, preview, retry=False, will_retry=False
):
    """The one email for every brand (RC-26), and its photos."""
    photos = {}
    for listings in listings_by_brand:
        used_bytes = sum(len(photo.data) for photo in photos.values())
        # a listing that several brands found has one row, so it needs its photo only once
        photos.update(_prepare_photos([item for item in listings if item.auction_id not in photos], used_bytes))
    # taken after the photos, because they can take minutes
    created_at = _utc_now()
    email = bids_email.build_daily_email(
        [
            bids_email.BrandListings(check.brand.name, tuple(listings), _page_summary(check, already))
            for check, listings, already in zip(checks, listings_by_brand, already_by_brand, strict=True)
        ],
        photos,
        failed_brands=[brand.name for brand, _ in failed],
        run_date=created_at.astimezone().date(),
        created_at=created_at,
        nag_subject=review_latch.nag_subject(nag_state),
        nag_line=review_latch.nag_line(nag_state),
        item_types=_item_types(checks),
        preview=preview,
        retried_brands=[check.brand.name for check in checks] if retry else (),
        will_retry=will_retry,
    )
    return email, photos


def _send_daily_email(checks, failed, nag_state, *, retry, will_retry) -> int:
    """--all-brands --email: one email with the new listings of every brand. Returns 0, 1, or 4."""

    def finish(new, already, no_photo, result, code):
        _print_after_send(
            f"email brands={len(checks)} new={new} already_emailed={already} no_photo={no_photo} "
            f"failed_brands={len(failed)} result={result}"
        )
        return code

    try:
        split = [_split_new(check) for check in checks]
    except Exception as error:
        print(f"Error: could not read the emailed listings ({type(error).__name__})", file=sys.stderr)
        return finish(0, 0, 0, "failed", 1)
    new_by_brand = [new for new, _ in split]
    already_by_brand = [already for _, already in split]
    # a listing that several brands found counts once here; each brand's footer line keeps its own count
    new_ids = {listing.auction_id for new in new_by_brand for listing in new}
    already_ids = {listing.auction_id for check in checks for listing in check.survivors} - new_ids

    email, photos = _build_daily_email(
        checks, new_by_brand, already_by_brand, failed, nag_state,
        preview=False, retry=retry, will_retry=will_retry,
    )
    marks = [
        (check.brand.yahoo_brand_id, check.run_id, [listing.auction_id for listing in new])
        for check, new in zip(checks, new_by_brand, strict=True)
        if new
    ]
    result, code = _send_and_mark(email, marks)
    return finish(len(new_ids), len(already_ids), len(new_ids - photos.keys()), result, code)


def _update_failed_file(path, failed, *, retry) -> None:
    """After a sent email, leave in the file exactly the brands that still need a retry (RC-31)."""
    try:
        if failed:
            state_files.write_failed_brand_ids(path, [brand.yahoo_brand_id for brand, _ in failed])
        elif retry:
            path.unlink(missing_ok=True)
    except OSError as error:
        # never the exit code: the email has left, and a failure code could send it again
        names = ", ".join(brand.name for brand, _ in failed)
        outcome = f"so {names} will not be retried today" if failed else "so nothing more will be retried today"
        _print_after_send(
            f"Error: could not update the failed brands file ({type(error).__name__}), {outcome}", sys.stderr
        )


def _website_read(check: _BrandCheck) -> website.BrandRead:
    """What the website needs from one brand that was read."""
    return website.BrandRead(
        brand_id=check.brand.yahoo_brand_id,
        passing=check.survivors,
        errored_ids=frozenset(
            verdict.listing.auction_id
            for verdict in check.stage.verdicts
            if any(result.error for result in verdict.results)
        ),
        found_ids=frozenset(listing.auction_id for listing in check.source.listings),
        read_at=check.read_at,
    )


def _update_website(check_day, checks, failed, configured_brand_ids, *, retry) -> bool:
    """A daily check's last step: save what it found for the website (RC-34a).

    False means it failed and changed nothing. The email has been dealt with by now, so nothing here can touch it.
    """
    try:
        now = _utc_now()
        next_update_at = website.next_update_at(now, everything_worked=not failed)
        if not checks:
            # a retry only asked for the brands that had failed, so it leaves the line as it was
            db.delay_website_update(next_update_at, None if retry else "all")
            return True
        reads = tuple(_website_read(check) for check in checks)
        plan = partial(website.plan_changes, reads=reads, configured_brand_ids=configured_brand_ids, now=now)
        db.save_website_check(check_day, next_update_at, "some" if failed else None, plan)
    except Exception as error:
        # the class name only: an error's text could carry a seller ID
        _print_after_send(f"Error: could not update the website ({type(error).__name__})", sys.stderr)
        return False
    return True


def _could_not_connect(error) -> bool:
    """True only when the request never got through, as just after the Mac wakes.

    A timeout or a cut-off connection may be Yahoo turning us away, so it counts as Yahoo's error.
    """
    if not isinstance(error, requests.ConnectionError):
        return False
    if isinstance(error, (requests.Timeout, requests.exceptions.SSLError)):
        return False
    reason = error.args[0] if error.args else None
    # requests wraps a failure to connect in MaxRetryError; other wrapped errors happened on an open connection
    return isinstance(reason, MaxRetryError) or not isinstance(reason, BaseException)


def _update_result(result: str, code: int) -> int:
    """The last line of a price update; the website's server writes its word to website.log."""
    print(f"update result={result}", flush=True)
    return code


def _update_prices(loaded) -> int:
    """--update-website: read the brands one by one and save each one for the website (RC-34c).

    No email, stamp, run, review page, or failed-brands file.
    """
    settings = local_runner.load_settings(os.environ, Path.home())
    try:
        # never waits: whoever holds the lock is reading Yahoo already
        lock_fd = local_runner.try_yahoo_lock(settings)
    except OSError as error:
        print(f"Error: could not use yahoo.lock ({type(error).__name__})", file=sys.stderr)
        return _update_result("failed", 1)
    if lock_fd is None:
        print("Not started: Yahoo is being read already")
        return _update_result("busy", 0)
    try:
        return _locked_update(loaded, settings)
    finally:
        os.close(lock_fd)


def _locked_update(loaded, settings) -> int:
    brands = list(loaded.config.brands.values())
    configured_ids = frozenset(brand.yahoo_brand_id for brand in brands)
    started_at = _utc_now()
    try:
        due = local_runner.daily_check_is_due(started_at, settings)
        if not website.update_may_start(db.get_website_state(), started_at, daily_check_due=due):
            print("Not started: it is too soon, or the daily check comes first")
            return _update_result("too_soon", 0)
        # stored before the first request, so a crash cannot cause quick repeats
        db.start_website_update(started_at + website.LONGEST_WAIT)
    except Exception as error:
        print(f"Error: could not prepare the update ({type(error).__name__})", file=sys.stderr)
        return _update_result("failed", 1)

    checks = []
    # what stays if every brand works
    result, problem, wait = "ok", None, timedelta(minutes=30)
    for brand in brands:
        now = _utc_now()
        if checks and (now - started_at >= UPDATE_LIMIT or local_runner.daily_check_is_due(now, settings)):
            result, problem = "stopped", "some"
            break
        try:
            check = _read_brand(loaded, brand)[0]
        except Exception as error:
            if not isinstance(error, _BrandFailed):
                _brand_failed(f"unexpected {type(error).__name__}")
            offline = _could_not_connect(error.__cause__)
            result = "no_connection" if offline else "yahoo_error"
            if checks:
                # a connection lost after some brands counts as a finished read
                problem, wait = "some", wait if offline else website.LONGEST_WAIT
            elif offline:
                problem, wait = "connection", timedelta(minutes=1)
            else:
                problem, wait = "all", website.LONGEST_WAIT
            break
        try:
            db.save_website_brand(
                partial(
                    website.plan_changes, reads=(_website_read(check),),
                    configured_brand_ids=configured_ids, now=_utc_now(),
                )
            )
        except Exception as error:
            # the class name only: an error's text could carry a seller ID
            print(f"Error: could not update the website ({type(error).__name__})", file=sys.stderr)
            result, problem, wait = "failed", "some" if checks else "all", website.LONGEST_WAIT
            break
        checks.append(check)
        # the server moves its bar on this line
        print(f"progress done={len(checks)} total={len(brands)}", flush=True)

    _print_brand_problems(checks, [])
    try:
        db.set_website_update(_utc_now() + wait, problem)
    except Exception as error:
        print(f"Error: could not update the website ({type(error).__name__})", file=sys.stderr)
        return _update_result("failed", 1)
    if result not in ("ok", "stopped"):
        return _update_result(result, 1)
    # 3 as for the daily check: finished, but a gate raised
    return _update_result(result, 3 if any(check.stage.error_count > 0 for check in checks) else 0)


def _show_preview(args, email) -> int:
    if args.send_preview:
        if not _send(email):
            print("Error: the preview email was not sent", file=sys.stderr)
            return 1
        print("Preview email sent.")
    else:
        print(f"Subject: {email.subject}\n")
        print(email.text)
    return 0


def _preview(args, checks, failed, nag_state) -> int:
    """--preview prints the email and --send-preview sends it; neither opens a database or marks anything."""
    if not any(check.survivors for check in checks):
        print("No listings to preview")
        return 0
    if args.all_brands:
        email, _ = _build_daily_email(
            checks, [check.survivors for check in checks], [0] * len(checks), failed, nag_state, preview=True
        )
    else:
        (check,) = checks
        photos = _prepare_photos(check.survivors)
        email = _build_email(
            check.brand.name, check.survivors, photos, _page_summary(check, 0), nag_state,
            item_types=_item_types(checks), preview=True,
        )
    return _show_preview(args, email)


def _read_brand(loaded, brand):
    """Fetch one brand's listings and run its gates. Returns (check, started_at, finished_at) or raises _BrandFailed."""
    gate_list = build_shared_gates(loaded.config, brand)
    started_at = _utc_now()
    try:
        # passed only when set, so a brand without one is fetched exactly as before
        page = {} if brand.category_page_id is None else {"category_page_id": brand.category_page_id}
        source = fetch_most_bid_listings(brand.yahoo_brand_id, name_searches=brand.name_searches, **page)
        stage = run_shared_stage(source.listings, gate_list)
        finished_at = _utc_now()
    except requests.HTTPError as error:
        status = getattr(getattr(error, "response", None), "status_code", None)
        reason = "Yahoo request failed (HTTPError)" if status is None else f"Yahoo returned HTTP {status}"
        raise _brand_failed(reason) from error
    except requests.RequestException as error:
        raise _brand_failed(f"Yahoo request failed ({type(error).__name__})") from error
    except YahooSourceError as error:
        raise _brand_failed(str(error)) from error
    survivors = tuple(verdict.listing for verdict in stage.verdicts if verdict.passed)
    strict_name = next((other.name for other in loaded.config.brands.values() if other.strict_everywhere), None)
    check = _BrandCheck(brand, source, stage, survivors, strict_brand_name=strict_name, read_at=finished_at)
    return check, started_at, finished_at


def _store_brand(loaded, check: _BrandCheck, started_at, finished_at, marker_state):
    """Write the review page, store the run, and print its results. Returns (check with its run ID, nag state, unacked)."""
    brand_id = check.brand.yahoo_brand_id
    source, stage = check.source, check.stage

    # A page that cannot be written does not fail the run (D41); it goes into the marker instead (D42).
    page_path = None
    page_error = None
    page_html = review_page.render_review_page(stage, yahoo_brand_id=brand_id, started_at=started_at)
    try:
        page_path = review_page.write_review_page(
            page_html, yahoo_brand_id=brand_id, started_at=started_at
        )
    except OSError as error:
        page_error = type(error).__name__

    # Store the run before printing, so printed output always matches a stored run.
    survivor_count = sum(verdict.passed for verdict in stage.verdicts)
    try:
        run_id = db.record_watch_run(
            db.WatchRunSummary(
                yahoo_brand_id=brand_id,
                config_sha256=loaded.sha256,
                started_at=started_at,
                finished_at=finished_at,
                pages_fetched=source.pages_fetched,
                record_count=source.record_count,
                parsed_count=len(source.listings),
                invalid_count=source.invalid_count,
                duplicate_count=source.duplicate_count,
                zero_bid_count=stage.prefilter.zero_bid_count,
                with_bids_count=len(stage.prefilter.with_bids),
                survivor_count=survivor_count,
                page_cap_reached=source.page_cap_reached,
            ),
            [
                db.WatchListingSnapshot(
                    auction_id=verdict.listing.auction_id,
                    title=verdict.listing.title,
                    bid_count=verdict.listing.bid_count,
                    price_yen=verdict.listing.price_yen,
                    leaf_category_id=None if verdict.listing.category is None else verdict.listing.category.id,
                    image_url=verdict.listing.image_url,
                )
                for verdict in stage.verdicts
            ],
            [
                db.WatchGateRow(
                    auction_id=verdict.listing.auction_id,
                    gate=result.gate,
                    passed=result.passed,
                    error=result.error,
                    reason=result.reason,
                )
                for verdict in stage.verdicts
                for result in verdict.results
            ],
        )
    except BaseException as error:
        # A failed run leaves no page behind and no marker entry; its Error: line is the report.
        _discard_page(page_path)
        # A ValueError is the validation refusing the run (for example the clock stepping backwards
        # between started_at and finished_at). It is reported like a database failure, class name only.
        if isinstance(error, (sqlite3.Error, ValueError)):
            raise _brand_failed(f"could not record the watch run ({type(error).__name__})") from error
        if isinstance(error, db.SchemaVersionError):
            raise _brand_failed(str(error)) from error
        raise

    unacked = marker_state.unacked_count
    nag_state = marker_state
    if page_error is not None:
        unacked, nag_state = _record_page_failure(
            started_at, brand_id, run_id, page_error, marker_state
        )
        print(review_latch.nag_line(nag_state), file=sys.stderr)
    else:
        logger.info("Review page: %s", page_path)

    for verdict in stage.verdicts:
        if verdict.passed:
            listing = verdict.listing
            title = _safe_display_text(listing.title)
            print(f"bids={listing.bid_count} | ¥{listing.price_yen:,} | {title} | {listing.url}")

    gate_parts = " ".join(
        f"gate.{name}.pass={passed} gate.{name}.fail={failed}"
        for name, passed, failed in stage.counts
    )
    line = (
        f"funnel brand={brand_id} pages={source.pages_fetched} "
        f"records={source.record_count} parsed={len(source.listings)} invalid={source.invalid_count} "
        f"duplicate={source.duplicate_count} zero_bids={stage.prefilter.zero_bid_count} "
        f"with_bids={len(stage.prefilter.with_bids)}"
    )
    if gate_parts:
        line += f" {gate_parts}"
    line += f" errors={stage.error_count} unacked_review_failures={unacked}"
    line += f" survivors={survivor_count} "
    line += f"page_cap_reached={'yes' if source.page_cap_reached else 'no'} run={run_id}"
    print(line)
    return replace(check, run_id=run_id), nag_state, unacked


def _check_all(brands, check_one):
    """Run check_one for every brand; a brand that fails is skipped so the others still go out.

    Returns the finished checks, and (brand, reason) for each brand that failed.
    """
    done = []
    failed = []
    for brand in brands:
        try:
            done.append(check_one(brand))
        except _BrandFailed as error:
            failed.append((brand, str(error)))
        except Exception as error:
            # Unexpected, so it is named, but by class only: a message could carry listing text.
            failed.append((brand, str(_brand_failed(f"unexpected {type(error).__name__}"))))
    return done, failed


def _print_brand_problems(checks, failed) -> None:
    """Repeat every brand's problem at the very end: the runner's notice shows only a job's last 20 lines."""
    for check in checks:
        if check.stage.error_count > 0:
            brand = check.brand
            _print_after_send(
                f"Error: {brand.name} ({brand.yahoo_brand_id}) had {check.stage.error_count} gate errors", sys.stderr
            )
    for brand, reason in failed:
        _print_after_send(f"Error: {brand.name} ({brand.yahoo_brand_id}) was not checked: {reason}", sys.stderr)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Read Yahoo's most-bid listings for one brand or for every configured brand.")
    # Exactly one of the three: a run for one brand, a run for all of them, or acknowledging review page failures.
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--yahoo-brand-id", type=_brand_id)
    mode.add_argument("--all-brands", action="store_true", help="check every brand in config/watches.toml, in one email")
    mode.add_argument(
        "--ack",
        action="store_true",
        help="clear the review page failure marker; fetches nothing",
    )
    # At most one of the three email flags. They only make sense with a brand (and never with --ack).
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--email", action="store_true", help="also send the bids email and mark its listings as emailed")
    action.add_argument("--preview", action="store_true", help="print the bids email; stores and sends nothing")
    action.add_argument(
        "--send-preview", action="store_true", help="send the bids email labeled PREVIEW; stores and marks nothing"
    )
    action.add_argument(
        "--update-website", action="store_true",
        help="with --all-brands: update the website's prices; sends no email and stores no run",
    )
    # Only the daily runner passes these two (RC-31).
    parser.add_argument(
        "--failed-file", type=Path, help="with --all-brands --email: write the brands that could not be checked here"
    )
    parser.add_argument("--retry", action="store_true", help="check only the brands listed in --failed-file")
    parser.add_argument(
        "--website-day", type=_day,
        help="with --all-brands --email: save what passed for the website, as part of this day's check",
    )
    args = parser.parse_args(argv)
    # refused before any fetch: a half-given retry would check every brand and email a normal subject
    if args.retry and not (args.all_brands and args.email and args.failed_file):
        parser.error("--retry needs --all-brands, --email, and --failed-file")
    if args.failed_file and not (args.all_brands and args.email):
        parser.error("--failed-file needs --all-brands and --email")
    if args.website_day and not (args.all_brands and args.email):
        parser.error("--website-day needs --all-brands and --email")
    if (args.email or args.preview or args.send_preview) and args.ack:
        parser.error("--email, --preview, and --send-preview need --yahoo-brand-id or --all-brands")
    if args.update_website and not args.all_brands:
        parser.error("--update-website needs --all-brands")
    preview = args.preview or args.send_preview
    _setup_logging()

    if args.ack:
        return _acknowledge()

    # Only a normal run needs the database, so only it reads .env for RAINCHECK_DB_PATH.
    load_dotenv()

    if args.update_website and sendemail.is_dry_run():
        parser.error("--update-website cannot run while RAINCHECK_DRY_RUN is on")

    # A preview that went to the dry-run printer would look sent but not be; refuse before any fetch.
    if args.send_preview and sendemail.is_dry_run():
        print("Error: --send-preview needs RAINCHECK_DRY_RUN off, or it would send nothing", file=sys.stderr)
        return 1

    # Read the marker first so even a run that fails later shows the nag line.
    nag_state = review_latch.read_review_marker()
    unacked = nag_state.unacked_count
    nag = review_latch.nag_line(nag_state)
    if nag:
        print(nag, file=sys.stderr)

    try:
        loaded = watch_config.load_watch_config()
    except watch_config.WatchConfigError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    brands = [
        brand for brand in loaded.config.brands.values()
        if args.all_brands or brand.yahoo_brand_id == args.yahoo_brand_id
    ]
    if not brands:
        print(f"Error: Yahoo brand {args.yahoo_brand_id} is not in the watch config", file=sys.stderr)
        return 1
    if args.retry:
        try:
            wanted = state_files.read_failed_brand_ids(args.failed_file)
        except (OSError, ValueError) as error:
            print(f"Error: could not read the failed brands file ({type(error).__name__})", file=sys.stderr)
            return 1
        # config order; a brand that has left the config is ignored
        brands = [brand for brand in brands if brand.yahoo_brand_id in wanted]
        if not brands:
            print("No failed brands to retry")
            return 0

    # Open and close the database now, so a missing or wrong-version file fails before any Yahoo request.
    # A preview never touches a database, so it works before the first database exists.
    if not preview:
        try:
            db.get_connection().close()
        except db.SchemaVersionError as error:
            print(f"Error: {error}", file=sys.stderr)
            return 1
        except sqlite3.Error as error:
            # e.g. the file is locked: a clean line with the class name only, never a traceback
            print(f"Error: could not open the database ({type(error).__name__})", file=sys.stderr)
            return 1

    if args.update_website:
        return _update_prices(loaded)

    if preview:
        # no review page, no marker entry, no stored run: a preview cannot change real history
        def check_one(brand):
            return _read_brand(loaded, brand)[0]
    else:
        def check_one(brand):
            # Each brand sees the review page failures of the brands before it, even if no file could hold them.
            nonlocal nag_state, unacked
            check, nag_state, unacked = _store_brand(loaded, *_read_brand(loaded, brand), nag_state)
            return check

    # a run by hand has no --website-day, and a dry run changes nothing even with it
    saves_website = args.website_day is not None and not sendemail.is_dry_run()
    # every configured brand, not only the ones a retry reads: rows of the others must not be deleted
    configured_ids = frozenset(brand.yahoo_brand_id for brand in loaded.config.brands.values())

    if args.all_brands:
        checks, failed = _check_all(brands, check_one)
        if not checks:
            _print_brand_problems(checks, failed)
            if saves_website:
                _update_website(args.website_day, checks, failed, configured_ids, retry=args.retry)
            return 1
    else:
        try:
            checks, failed = [check_one(brands[0])], []
        except _BrandFailed:
            return 1

    email_code = 0
    if preview:
        email_code = _preview(args, checks, failed, nag_state)
    elif args.email and args.all_brands:
        # a dry run writes no file, so it must not promise a retry either
        keeps_file = args.failed_file is not None and not sendemail.is_dry_run()
        email_code = _send_daily_email(
            checks, failed, nag_state, retry=args.retry, will_retry=keeps_file and not args.retry
        )
    elif args.email:
        email_code = _send_bids_email(checks[0], nag_state)

    if args.all_brands:
        _print_brand_problems(checks, failed)

    # Only after the email left (0, or 4 for sent but not recorded). Printed last, to be in the notice's tail.
    if args.failed_file and email_code in (0, 4) and not sendemail.is_dry_run():
        _update_failed_file(args.failed_file, failed, retry=args.retry)

    # The last step, whatever happened to the email.
    website_failed = saves_website and not _update_website(
        args.website_day, checks, failed, configured_ids, retry=args.retry
    )

    # 4 (sent, but not marked) wins over 1 (not sent), and 1 wins over 3.
    if email_code != 0:
        return email_code
    # 3 means "finished with errors": a gate raised, a brand could not be checked,
    # or a review page failure is still unacknowledged.
    finished_with_errors = website_failed or failed or unacked > 0
    return 3 if finished_with_errors or any(check.stage.error_count > 0 for check in checks) else 0


def _exit_with(code: int):
    """End the process with exactly this exit code, even when the log cannot be written."""
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    except OSError:
        # Buffered output to a file is held back until now, so a full disk shows up here. A normal exit
        # would try to flush again, fail, and exit 120 instead of the code that says whether to retry.
        os._exit(code)
    raise SystemExit(code)


if __name__ == "__main__":
    _exit_with(main())
