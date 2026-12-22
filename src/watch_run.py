"""Run the watch pipeline for one Yahoo brand, or acknowledge review page failures with --ack.

--email also sends the bids email (RC-24c1); --preview prints it and --send-preview sends it as a preview,
and neither of those stores a run or marks anything as emailed.
"""

import argparse
from datetime import datetime, timezone
import logging
import os
from pathlib import Path
import sqlite3
import sys
import unicodedata

from dotenv import load_dotenv
import requests

import db
import listing_images
import sendemail
from watch import bids_email
from watch import config as watch_config
from watch import review_latch, review_page
from watch.pipeline import build_shared_gates, run_shared_stage
from watch.yahoo_source import YahooSourceError, fetch_most_bid_listings

logger = logging.getLogger(__name__)

# Photos past this many bytes in total count as "no photo" (the same limit as the deal email, RC-19).
MAX_PHOTO_BYTES = 8 * 1024 * 1024


def _brand_id(value: str) -> str:
    if not value or not value.isascii() or not value.isdigit():
        raise argparse.ArgumentTypeError("Yahoo brand ID must contain only ASCII digits")
    return value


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
    return updated.unacked_count, updated


class _SendFailed(Exception):
    """Raised inside recording_watch_email so Gmail refusing the email rolls the marking back."""


def _send(email) -> bool:
    """Send one built email; any failure is False, logged with the class name only (never server text)."""
    try:
        return bool(
            sendemail.send_email(email.subject, email.html, email.text, inline_images=email.inline_images)
        )
    except Exception as error:
        logger.error("Unable to send email (%s)", type(error).__name__)
        return False


def _prepare_photos(listings) -> dict:
    """Photos for the listings to be emailed; a listing that gets no photo is simply left out of the result."""
    photos = {}
    total_bytes = 0
    # one budget for the whole run: the module limits it to 60 requests and 300 seconds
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


def _page_summary(brand, source, stage, survivors, already_emailed_count) -> bids_email.PageSummary:
    def removed_by(gate_name):
        # a gate that raised is counted as an error, not as a removal
        return sum(
            1
            for verdict in stage.verdicts
            for result in verdict.results
            if result.gate == gate_name and not result.passed and not result.error
        )

    return bids_email.PageSummary(
        listings_read=len(source.listings),
        zero_bid_count=stage.prefilter.zero_bid_count,
        with_bids_count=len(stage.prefilter.with_bids),
        womens_removed=removed_by("not_womens"),
        keyword_removed=removed_by("negative_keywords"),
        gate_error_count=stage.error_count,
        passed_count=len(survivors),
        already_emailed_count=already_emailed_count,
        invalid_count=source.invalid_count,
        page_cap_reached=source.page_cap_reached,
        min_price_yen=brand.min_price_yen,
        price_removed=removed_by("min_price"),
    )


def _build_email(brand_name, listings, photos, summary, nag_state, *, preview):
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
        preview=preview,
    )


def _send_bids_email(brand, source, stage, survivors, run_id, nag_state) -> int:
    """--email: send the survivors not emailed before and mark them. Returns 0, 1, or 4."""
    brand_id = brand.yahoo_brand_id

    def finish(new, already, no_photo, result, code):
        try:
            print(f"email brand={brand_id} new={new} already_emailed={already} no_photo={no_photo} result={result}")
        except OSError as error:
            # a log that cannot be written must not replace the exit code, which says whether to retry
            logger.error("Could not print the email result (%s)", type(error).__name__)
        return code

    try:
        already_ids = db.get_emailed_auction_ids(brand_id)
    except Exception as error:
        print(f"Error: could not read the emailed listings ({type(error).__name__})", file=sys.stderr)
        return finish(0, 0, 0, "failed", 1)
    new = [listing for listing in survivors if listing.auction_id not in already_ids]
    already = len(survivors) - len(new)

    # no photo is fetched for a listing that is not going to be emailed
    photos = _prepare_photos(new)
    no_photo = len(new) - len(photos)
    # created_at is taken after the photos, because they can take minutes
    summary = _page_summary(brand, source, stage, survivors, already)
    email = _build_email(brand.name, new, photos, summary, nag_state, preview=False)

    if sendemail.is_dry_run():
        # print it through send_email and mark nothing, so a dry run never uses up a listing
        if not _send(email):
            return finish(len(new), already, no_photo, "failed", 1)
        return finish(len(new), already, no_photo, "dry_run", 0)

    if not new:
        # the "nothing new" email (D73): there is nothing to mark
        if not _send(email):
            print("Error: the email was not sent", file=sys.stderr)
            return finish(0, already, no_photo, "failed", 1)
        return finish(0, already, no_photo, "nothing_new", 0)

    # The rows go in before the send and commit after it: almost everything that can fail fails
    # before the email leaves, so a retry is safe (see db.recording_watch_email).
    sent = False
    try:
        with db.recording_watch_email(
            brand_id, run_id, [listing.auction_id for listing in new], _utc_now()
        ):
            if not _send(email):
                raise _SendFailed
            sent = True
    except _SendFailed:
        print("Error: the email was not sent", file=sys.stderr)
        return finish(len(new), already, no_photo, "failed", 1)
    except Exception as error:
        if sent:
            # Gmail accepted it but the commit failed: exit 4, so the runner stamps the day and does not retry
            # logger, not print: logging never raises when the log cannot be written
            logger.error("The email was sent but could not be marked as emailed (%s)", type(error).__name__)
            return finish(len(new), already, no_photo, "sent_not_recorded", 4)
        print(f"Error: could not prepare to mark the listings ({type(error).__name__})", file=sys.stderr)
        return finish(len(new), already, no_photo, "failed", 1)
    return finish(len(new), already, no_photo, "sent", 0)


def _preview(args, brand, source, stage, survivors, nag_state) -> int:
    """--preview prints the email and --send-preview sends it; neither opens a database or marks anything."""
    if not survivors:
        print("No listings to preview")
        return 0
    photos = _prepare_photos(survivors)
    summary = _page_summary(brand, source, stage, survivors, 0)
    email = _build_email(brand.name, survivors, photos, summary, nag_state, preview=True)
    if args.send_preview:
        if not _send(email):
            print("Error: the preview email was not sent", file=sys.stderr)
            return 1
        print("Preview email sent.")
    else:
        print(f"Subject: {email.subject}\n")
        print(email.text)
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Read Yahoo's most-bid listings for one brand.")
    # Exactly one of the two: a normal run for a brand, or acknowledging review page failures.
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--yahoo-brand-id", type=_brand_id)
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
    args = parser.parse_args(argv)
    if (args.email or args.preview or args.send_preview) and args.yahoo_brand_id is None:
        parser.error("--email, --preview, and --send-preview need --yahoo-brand-id")
    preview = args.preview or args.send_preview
    _setup_logging()

    if args.ack:
        return _acknowledge()

    # Only a normal run needs the database, so only it reads .env for RAINCHECK_DB_PATH.
    load_dotenv()

    # A preview that went to the dry-run printer would look sent but not be; refuse before any fetch.
    if args.send_preview and sendemail.is_dry_run():
        print("Error: --send-preview needs RAINCHECK_DRY_RUN off, or it would send nothing", file=sys.stderr)
        return 1

    # Read the marker first so even a run that fails later shows the nag line.
    marker_state = review_latch.read_review_marker()
    nag = review_latch.nag_line(marker_state)
    if nag:
        print(nag, file=sys.stderr)

    try:
        loaded = watch_config.load_watch_config()
    except watch_config.WatchConfigError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    brand = next(
        (item for item in loaded.config.brands.values() if item.yahoo_brand_id == args.yahoo_brand_id),
        None,
    )
    if brand is None:
        print(f"Error: Yahoo brand {args.yahoo_brand_id} is not in the watch config", file=sys.stderr)
        return 1
    gate_list = build_shared_gates(loaded.config, brand)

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

    started_at = _utc_now()
    try:
        source = fetch_most_bid_listings(args.yahoo_brand_id)
        stage = run_shared_stage(source.listings, gate_list)
        finished_at = _utc_now()
    except requests.HTTPError as error:
        status = getattr(getattr(error, "response", None), "status_code", None)
        if status is not None:
            print(f"Error: Yahoo returned HTTP {status}", file=sys.stderr)
        else:
            print("Error: Yahoo request failed (HTTPError)", file=sys.stderr)
        return 1
    except requests.RequestException as error:
        print(f"Error: Yahoo request failed ({type(error).__name__})", file=sys.stderr)
        return 1
    except YahooSourceError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    survivors = [verdict.listing for verdict in stage.verdicts if verdict.passed]
    if preview:
        # no review page, no marker entry, no stored run: a preview cannot change real history
        code = _preview(args, brand, source, stage, survivors, marker_state)
        if code == 0 and (stage.error_count > 0 or marker_state.unacked_count > 0):
            return 3
        return code

    # A page that cannot be written does not fail the run (D41); it goes into the marker instead (D42).
    page_path = None
    page_error = None
    page_html = review_page.render_review_page(stage, yahoo_brand_id=args.yahoo_brand_id, started_at=started_at)
    try:
        page_path = review_page.write_review_page(
            page_html, yahoo_brand_id=args.yahoo_brand_id, started_at=started_at
        )
    except OSError as error:
        page_error = type(error).__name__

    # Store the run before printing, so printed output always matches a stored run.
    survivor_count = sum(verdict.passed for verdict in stage.verdicts)
    try:
        run_id = db.record_watch_run(
            db.WatchRunSummary(
                yahoo_brand_id=args.yahoo_brand_id,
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
            print(f"Error: could not record the watch run ({type(error).__name__})", file=sys.stderr)
            return 1
        if isinstance(error, db.SchemaVersionError):
            print(f"Error: {error}", file=sys.stderr)
            return 1
        raise

    unacked = marker_state.unacked_count
    nag_state = marker_state
    if page_error is not None:
        unacked, nag_state = _record_page_failure(
            started_at, args.yahoo_brand_id, run_id, page_error, marker_state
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
        f"funnel brand={args.yahoo_brand_id} pages={source.pages_fetched} "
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

    email_code = 0
    if args.email:
        email_code = _send_bids_email(brand, source, stage, survivors, run_id, nag_state)

    # 4 (sent, but not marked) wins over 1 (not sent), and 1 wins over 3.
    if email_code != 0:
        return email_code
    # 3 means "finished with errors": a gate raised, or a review page failure is still unacknowledged.
    return 3 if stage.error_count > 0 or unacked > 0 else 0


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
