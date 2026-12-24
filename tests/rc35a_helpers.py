"""Shared helpers for the RC-35a tests (saving sold listings), docs/specs/RC-35-sold-listings.md.

The contract, following the spec's Interfaces section; the points marked (fixed here) are ones it leaves open.

Schema version 11 adds `website_listings.page_tries` and the table `website_sold`, as in the spec.

- `yahoo_source.fetch_auction_page(url, auction_id, seller_id)` returns a page with `.sale`: None when the facts
  cannot be used, and otherwise a SaleFacts with `is_open`, `has_buyer`, `price_yen`, `bid_count`, `end_time`.
  (fixed here) `end_time` is an aware datetime, like a Listing's.  `price_yen`, `bid_count`, and `end_time` of a
  page without a buyer are not tested.
- `website.sale_outcome(sale)` returns "open", "sold", or "not_sold".
- `website.pages_to_read(listing_rows, seller_rows, now, *, brands)` returns the five steps in order, uncapped,
  as tuples `(url, auction_id, seller_id)`; `listing_rows` is `db.get_website_rows()`.
- `website.sales_to_check(listing_rows, now, brands)` returns the auction IDs of steps 1, 3, and 5.
- `db.delete_website_listing(auction_id)` and `db.add_page_try(auction_id)`.
  The arguments of `db.save_website_sold` are not fixed by the spec, so it is tested through the lookup.
- `website.plan_changes` is only run through `db.save_website_check`, because the spec does not give the new form
  of the stored rows it gets.
- The lookup's last line ends `... sizes=Z sold=D result=X`; D is the number of sales stored this night.
- (fixed here) `website_sold.page_size` is the size that an auction page gave, tonight's or an earlier night's.

Every seller, buyer, auction, title, and price here is made up: the repository is public.
"""
import sqlite3
from datetime import datetime, timedelta, timezone
from functools import partial

from rc34_helpers import query
from rc34b_helpers import NOW, make_db, row, store  # noqa: F401
from rc34d2_helpers import BUYER, NAME, START, lookup, sale_fields, sellers_stored, seller_id, state_of  # noqa: F401
from rc34e2_helpers import (  # noqa: F401
    BAG_LINES, BAG_TITLE, KAPITAL, NO_SIZE_TITLE, SIZED_TITLE, VISVIM, asked, brand_of, config_file, configured,
    nightly, page, stored_sizes,
)

# 09:07:28 UTC on the lookup's first morning, about five hours before START
SOLD_END = "2026-11-28T18:07:28+09:00"
SOLD_AT = datetime(2026, 11, 28, 9, 7, 28, tzinfo=timezone.utc)
SOLD_COLUMNS = (
    "auction_id", "yahoo_brand_id", "brand_name", "title", "image_url", "price_yen", "bid_count", "sold_at",
    "planned_end_at", "page_size", "read_at",
)


def closed(**changes):
    """The sale fields of a page that Yahoo marks SOLD: closed, with a highest bidder."""
    values = {"status": "closed", "price": 91500, "taxinPrice": 100650, "bids": 2, "endTime": SOLD_END}
    values.update(changes)
    return sale_fields(**values)


def no_buyer(**changes):
    changes.setdefault("highestBidders", {"totalHighestBidders": 0, "isMore": False, "bidder": []})
    changes.setdefault("bids", 0)
    return closed(**changes)


def sold_page(seller=1, *, sale=None, **fields):
    """The auction page of seller number `seller`, or of nobody (None), closed with 2 bids unless `sale` says else."""
    identity = seller_id(seller) if isinstance(seller, int) else seller
    return page(identity, sale=closed() if sale is None else sale, **fields)


def ending(auction_id, seller=1, *, after=timedelta(hours=-5), title=SIZED_TITLE, brand=VISVIM, **changes):
    """
    A stored listing that ends `after` the lookup's first start (START); negative: it has ended.
    `after` None: no end time.  Its title gives its size unless `title` says else, so only RC-35 reads its page.
    """
    end = None if after is None else START + after
    identity = seller_id(seller) if isinstance(seller, int) else seller
    return row(auction_id, brand=brand, title=title, end=end, seller_id=identity, **changes)


def uncertain(auction_id, seller=1, *, after=timedelta(days=2), **changes):
    return ending(auction_id, seller, after=after, missing=1, **changes)


def sold(database):
    """auction ID -> its row of website_sold."""
    return {found["auction_id"]: found for found in query(database, "SELECT * FROM website_sold")}


def kept(database):
    """Every (brand ID, auction ID) of website_listings."""
    return {(found["yahoo_brand_id"], found["auction_id"])
            for found in query(database, "SELECT * FROM website_listings")}


def kept_ids(database):
    return {auction_id for _, auction_id in kept(database)}


def tries(database):
    """auction ID -> page_tries (the highest of its rows)."""
    found = {}
    for one in query(database, "SELECT auction_id, page_tries FROM website_listings"):
        found[one["auction_id"]] = max(found.get(one["auction_id"], 0), one["page_tries"])
    return found


def execute(database, sql, params=()):
    conn = sqlite3.connect(database)
    try:
        with conn:
            conn.execute(sql, params)
    finally:
        conn.close()


def add_sold(database, auction_id="madeUpSold1", **changes):
    values = dict(zip(SOLD_COLUMNS, (
        auction_id, VISVIM, "Visvim", "a made-up sold title", None, 5000, 1, "2026-11-01T00:00:00+00:00",
        None, None, "2026-11-01T12:00:00+00:00",
    )))
    values.update(changes)
    execute(
        database, f"INSERT INTO website_sold ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})",
        tuple(values.values()),
    )


def save(now, *reads, configured_ids=None):
    """One successful check's save with these brand reads, through the real database and rules."""
    import db
    from watch import website

    if configured_ids is None:
        configured_ids = {brand.yahoo_brand_id for brand in configured().values()}
    plan = partial(website.plan_changes, reads=reads, configured_brand_ids=configured_ids, now=now)
    db.save_website_check(now.date().isoformat(), now + timedelta(minutes=30), None, plan)


def read_of(brand, now, *, passing=(), found=(), errored=()):
    from watch import website

    ids = {listing.auction_id for listing in passing} | set(found)
    return website.BrandRead(brand, tuple(passing), frozenset(errored), frozenset(ids), now)


def listing_read(auction_id, *, end, price=9000):
    """A listing as a read of Yahoo's lists finds it."""
    from rc34b_helpers import AUCTION
    from watch.listing import Listing

    return Listing(
        auction_id=auction_id, url=AUCTION + auction_id, title=f"title {auction_id}", bid_count=2, price_yen=price,
        buy_now_price_yen=None, is_fixed_price=None, is_fleamarket=False, end_time=end, image_url=None,
        category=None, category_path=(), seller_id=seller_id(), seller_type=None, watch_count=None,
    )


def night(nightly):
    """A night later, with the fake's record of requests emptied."""
    nightly.auctions.calls.clear()
    nightly.clock.forward(days=1)
    return nightly.run()
