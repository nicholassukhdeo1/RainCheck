"""Run the read-only RC-24a watch pipeline for one Yahoo brand."""

import argparse
import logging
import sys
import unicodedata

import requests

from watch.gates import BidsAboveZeroGate, funnel_counts, run_gates
from watch.yahoo_source import YahooSourceError, fetch_most_bid_listings


def _brand_id(value: str) -> str:
    if not value or not value.isascii() or not value.isdigit():
        raise argparse.ArgumentTypeError("Yahoo brand ID must contain only ASCII digits")
    return value


def _safe_display_text(value: str) -> str:
    # Control characters from a title must not create extra terminal lines or escape sequences.
    return " ".join("".join(" " if unicodedata.category(char) == "Cc" else char for char in value).split())


def _setup_logging() -> None:
    root = logging.getLogger()
    if not root.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        root.addHandler(handler)
        root.setLevel(logging.INFO)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Read Yahoo's most-bid listings for one brand.")
    parser.add_argument("--yahoo-brand-id", required=True, type=_brand_id)
    args = parser.parse_args(argv)
    _setup_logging()

    gate_list = (BidsAboveZeroGate(),)
    try:
        source = fetch_most_bid_listings(args.yahoo_brand_id)
        verdicts = run_gates(source.listings, gate_list)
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

    for verdict in verdicts:
        if verdict.passed:
            listing = verdict.listing
            title = _safe_display_text(listing.title)
            print(f"bids={listing.bid_count} | ¥{listing.price_yen:,} | {title} | {listing.url}")

    counts = funnel_counts(verdicts, gate_list)
    gate_parts = " ".join(
        f"gate.{name}.pass={passed} gate.{name}.fail={failed}"
        for name, passed, failed in counts
    )
    line = (
        f"funnel brand={args.yahoo_brand_id} pages={source.pages_fetched} "
        f"records={source.record_count} parsed={len(source.listings)} invalid={source.invalid_count} "
        f"duplicate={source.duplicate_count}"
    )
    if gate_parts:
        line += f" {gate_parts}"
    line += f" survivors={sum(verdict.passed for verdict in verdicts)} "
    line += f"page_cap_reached={'yes' if source.page_cap_reached else 'no'}"
    print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
