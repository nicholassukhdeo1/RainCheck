"""Run the watch pipeline for one Yahoo brand, or acknowledge review page failures with --ack."""

import argparse
from datetime import datetime, timezone
import logging
from pathlib import Path
import sqlite3
import sys
import unicodedata

from dotenv import load_dotenv
import requests

import db
from watch import config as watch_config
from watch import review_latch, review_page
from watch.pipeline import build_shared_gates, run_shared_stage
from watch.yahoo_source import YahooSourceError, fetch_most_bid_listings

logger = logging.getLogger(__name__)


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
    args = parser.parse_args(argv)
    _setup_logging()

    if args.ack:
        return _acknowledge()

    # Only a normal run needs the database, so only it reads .env for RAINCHECK_DB_PATH.
    load_dotenv()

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

    # 3 means "finished with errors": a gate raised, or a review page failure is still unacknowledged.
    return 3 if stage.error_count > 0 or unacked > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
