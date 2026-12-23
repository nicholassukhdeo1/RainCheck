"""Work out a brand's name searches before adding it to config/watches.toml (D95, D96).

    python src/brand_check.py 106095
    python src/brand_check.py 106095 --name Kapital --spelling kapital --spelling キャピタル --spelling KOUNTRY

The first form lists the common words in the brand page's titles, to find the spellings sellers use.
The second counts the spellings, tests the three most common with and without quotation marks,
and shows what the real filters would keep and drop. It changes nothing and sends nothing.
"""

import argparse
from collections import Counter
from datetime import datetime
import json
import re
import sys
import time

import requests

from watch.config import BrandConfig, WatchConfigError, load_watch_config
from watch.gates import looks_womens
from watch.keywords import compact_text, normalize_text
from watch.pipeline import build_shared_gates, run_shared_stage
from watch.yahoo_source import (
    PAGE_SIZE,
    YAHOO_TIMEOUT_SECONDS,
    YahooSourceError,
    build_category_page_url,
    build_most_bid_url,
    build_name_search_url,
    parse_page,
)

BRAND_PAGES = 5
MAX_SPELLINGS = 3  # D95
# Yahoo refused every page for over an hour after dozens of quick requests on 2026-12-22.
PAUSE_SECONDS = 2.5
QUIET_FROM_HOUR = 18  # the daily run opens at 19:00 and needs the same pages
# Below this share of first-page titles naming the brand, the search is mostly about something else.
MIN_NAMED_SHARE = 0.8


class CheckStopped(Exception):
    """Yahoo did not answer normally, so the check ends."""


def _now() -> datetime:
    return datetime.now()


class _Yahoo:
    """One page at a time, with a pause between pages and no retries."""

    def __init__(self):
        self._started = False

    def read(self, url):
        if self._started:
            time.sleep(PAUSE_SECONDS)
        self._started = True
        try:
            response = requests.get(url, timeout=YAHOO_TIMEOUT_SECONDS)
        except requests.RequestException as error:
            raise CheckStopped(type(error).__name__) from error
        if response.status_code != 200:
            raise CheckStopped(f"HTTP {response.status_code}")
        try:
            return parse_page(response.content.decode("utf-8", errors="replace"))
        except YahooSourceError as error:
            raise CheckStopped(str(error)) from error


def _read_brand_page(yahoo, brand_id, category_page_id):
    listings = {}
    for number in range(BRAND_PAGES):
        start = number * PAGE_SIZE + 1
        # the same page the daily run reads (RC-30)
        if category_page_id is None:
            url = build_most_bid_url(brand_id, start)
        else:
            url = build_category_page_url(category_page_id, brand_id, start)
        page = yahoo.read(url)
        listings.update((listing.auction_id, listing) for listing in page.listings)
        if page.record_count < PAGE_SIZE:
            break
    return tuple(listings.values())


def _percent(part, whole):
    return f"{100 * part // whole}%" if whole else "0%"


def _print_words(listings):
    print(f"\nCommon words in {len(listings)} titles (pick every spelling of the brand's name):")
    words = Counter(
        word for listing in listings for word in set(re.findall(r"[^\W_]+", normalize_text(listing.title))) if len(word) > 1
    )
    for word, count in words.most_common(40):
        print(f"  {count:4} {_percent(count, len(listings)):>4} {word}")


def _print_womens_categories(listings, config):
    known = set(config.not_womens.category_ids).union(*(brand.womens_category_ids for brand in config.brands.values()))
    found = Counter(
        (entry.id, entry.name)
        for listing in listings
        for entry in listing.category_path
        if looks_womens(entry.name) and entry.id not in known
    )
    print("\nWomen's categories that are not in the config yet:" if found else "\nNo new women's categories.")
    for (category_id, name), count in found.most_common():
        print(f"- {category_id} {name} ({count} listing{'' if count == 1 else 's'})")


def _count_spellings(listings, spellings):
    """(spelling, titles that contain it), most common first; a tie keeps the order given."""
    titles = [normalize_text(listing.title) for listing in listings]
    counts = [(text, sum(normalize_text(text) in title for title in titles)) for text in spellings]
    return sorted(counts, key=lambda pair: -pair[1])


def _names_brand(listing, names, brand_id):
    title = compact_text(listing.title)
    return listing.yahoo_brand_id == brand_id or any(name in title for name in names)


def _test_quotes(yahoo, text, names, brand_id):
    """Search with and without quotation marks. Returns (the text to search for, its page), or None for no results."""
    results = []
    for query in (text, f'"{text}"'):
        page = yahoo.read(build_name_search_url(query))
        named = sum(_names_brand(listing, names, brand_id) for listing in page.listings)
        share = named / len(page.listings) if page.listings else 0
        results.append((query, page, share))
    (_, plain, plain_share), (_, quoted, quoted_share) = results
    if not plain.listings and not quoted.listings:
        print(f"- {text}: no results")
        return None
    # Without them Yahoo also finds the brand's other spellings, so they are used only when it finds other words too.
    needed = plain_share < MIN_NAMED_SHARE and quoted_share > plain_share
    print(f"- {text}: quotation marks {'NEEDED' if needed else 'not needed'}")
    for label, (_, page, share) in zip(("without", "with"), results, strict=True):
        total = page.record_count if page.total_results is None else page.total_results
        print(f"    {label}: {total:,} results, {int(share * 100)}% of the first page names the brand")
    return results[1 if needed else 0][:2]


def _brand_config(config, brand_id, name, searches):
    """The brand's own settings if it is in the config, with the searches being tested."""
    for brand in config.brands.values():
        if brand.yahoo_brand_id == brand_id:
            return brand.model_copy(update={"name_searches": searches})
    return BrandConfig(name=name, yahoo_brand_id=brand_id, name_searches=searches)


def _print_filter_result(listings, gates):
    verdicts = run_shared_stage(listings, gates).verdicts
    kept = [verdict for verdict in verdicts if verdict.passed]
    print(f"\nExtra listings with bids that the brand page does not show. Kept by the filters: {len(kept)}")
    for verdict in kept:
        print(f"- {verdict.listing.bid_count} bids, ¥{verdict.listing.price_yen:,}: {verdict.listing.title}")
    print(f"\nDropped by the filters: {len(verdicts) - len(kept)}")
    for verdict in verdicts:
        if not verdict.passed:
            reasons = "; ".join(result.reason for result in verdict.results if not result.passed)
            print(f"- {verdict.listing.bid_count} bids, {reasons}: {verdict.listing.title}")


def _toml_text(text):
    return f"'{text}'" if '"' in text and "'" not in text else json.dumps(text, ensure_ascii=False)


def check_brand(brand_id, name, spellings):
    config = load_watch_config().config
    yahoo = _Yahoo()
    category_page_id = next(
        (brand.category_page_id for brand in config.brands.values() if brand.yahoo_brand_id == brand_id), None
    )
    brand_page = _read_brand_page(yahoo, brand_id, category_page_id)
    if not spellings:
        _print_words(brand_page)
        _print_womens_categories(brand_page, config)
        return

    print(f"\nSpellings in {len(brand_page)} titles from the brand page:")
    counts = _count_spellings(brand_page, spellings)
    for text, count in counts:
        print(f"- {text}: {_percent(count, len(brand_page))}")

    print("\nQuotation marks:")
    names = [compact_text(text) for text in (name, *spellings)]
    tested = [_test_quotes(yahoo, text, names, int(brand_id)) for text, _ in counts[:MAX_SPELLINGS]]
    chosen = [result for result in tested if result is not None]
    searches = tuple(query for query, _ in chosen)

    on_brand_page = {listing.auction_id for listing in brand_page}
    extra = {
        listing.auction_id: listing
        for _, page in chosen
        for listing in page.listings
        if listing.auction_id not in on_brand_page
    }
    _print_filter_result(tuple(extra.values()), build_shared_gates(config, _brand_config(config, brand_id, name, searches)))
    print("\nFor config/watches.toml:")
    print(f"name_searches = [{', '.join(_toml_text(text) for text in searches)}]")


def _parse_args(argv):
    parser = argparse.ArgumentParser(description="Work out a brand's name searches. Changes nothing and sends nothing.")
    parser.add_argument("brand_id", help="the number after brand_id= in the brand page's address")
    parser.add_argument("--name", help="the brand's name, as the email should show it")
    parser.add_argument("--spelling", action="append", default=[], help="a way sellers write the name; repeat for each")
    args = parser.parse_args(argv)
    if not (args.brand_id.isascii() and args.brand_id.isdigit()):
        parser.error("the brand ID must contain only digits")
    if args.spelling and not (args.name and compact_text(args.name)):
        parser.error("--spelling needs --name")
    if any('"' in text or not compact_text(text) for text in args.spelling):
        parser.error("a spelling needs a letter or digit, and no quotation marks: the check adds them itself")
    return args


def main(argv=None) -> int:
    args = _parse_args(argv)
    if _now().hour >= QUIET_FROM_HOUR:
        print("Not now: the daily run opens at 19:00 and needs the same Yahoo pages. Try before 18:00.", file=sys.stderr)
        return 1
    try:
        check_brand(args.brand_id, args.name, args.spelling)
    except WatchConfigError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    except CheckStopped as error:
        print(f"Stopped: {error}. Yahoo may be limiting this Mac, so do not retry now; wait an hour.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
