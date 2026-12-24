"""Shared helpers for the RC-34e2 tests (sizes from auction pages), docs/specs/RC-34e-short-titles-and-size.md.

The contract, following the spec's Interfaces section; the points marked (fixed here) are ones it leaves open.

Schema version 10 adds one table and changes no existing row:
    website_sizes (auction_id TEXT PRIMARY KEY NOT NULL,
                   size TEXT CHECK (size IS NULL OR length(size) BETWEEN 1 AND 30),
                   read_at TEXT NOT NULL)

- `db.save_website_size(auction_id, size, read_at)`: add or replace one row; `read_at` is an aware datetime,
  stored as ISO text; `size` None means "read, no size found", and it never replaces a stored size.
- A page without `description`, `itemSpec`, and `category` stores no size row, so it is opened again.
- `db.get_website_rows()` also returns `page_size`.
- `short_title.page_size(description, size_field, category_name, is_bag, *, may_be_shoes=True) -> str | None`.
  Centimeters are a size only when `may_be_shoes` is true.  The lookup passes it by keyword: False when the
  title's type is clearly something else than shoes, True for shoes and for an unclear type.
  (fixed here) `description` is the page's own value, which is a LIST of strings, one per line, whose text may
  hold HTML entities.  `size_field` and `category_name` are the page's values as they are.  Any of them may be
  missing (None) or of a wrong type.  It returns the size without the word "Size", written like title_size's.
- `website.pages_to_read(listing_rows, seller_rows, now, *, brands)`: every page of one night, in order, without
  the cap.  (fixed here) `listing_rows` is `db.get_website_rows()`, `seller_rows` is
  `db.get_website_seller_rows()`, and `brands` is `WatchConfig.brands`, as for `listings_html` (the spec's
  signature has no way to find a title's size without it).  Each page is a tuple
  `(url, auction_id, seller_id)`, with `seller_id` None when the listing has no usable one.
- `yahoo_source.fetch_auction_page(url, auction_id, seller_id)` replaces `fetch_seller`: the same errors for
  the same HTTP answers, and SellerPageError also for a page about another auction.  (fixed here) What it
  returns has `.seller`, a SellerDetails, or None when the page is this auction's but has no usable details of
  the asked seller.
- The lookup reads these from `props.pageProps.initialState.item.detail.item`:
  `auctionId`, `description`, `itemSpec.size`, and the last `name` in `category.path`.
- The lookup's last line: `sellers read=R skipped=S left=L sizes=Z sold=D result=X` (`sold` is RC-35's).
  (fixed here) `skipped` is what it was: a page that is gone, is about another auction, or, when a seller was
  expected, has no usable seller (its size is saved all the same).  `read` is every other page asked for.
  `sizes` is the number of pages this night that gave a size (a stored NULL is not counted).
- (fixed here) A listing whose brand is not in the config gets no page for its size, because the page shows no
  size line for it; if the config cannot be read, the lookup still reads the sellers.
- The lookup calls `short_title.page_size` and `short_title.title_size` through the module, so that a failure
  can be simulated.

Every seller, auction, title, and description here is made up: the repository is public.
"""
from datetime import timedelta

import pytest

from rc34b_helpers import AUCTION, make_db, row, store  # noqa: F401
from rc34d2_helpers import ANY_AUCTION, NAME, lookup, next_data_page, sale_fields, seller_data, seller_id  # noqa: F401
from rc34e_helpers import CHROME, KAPITAL, SUPREME, VISVIM, brand_of, config_file, configured  # noqa: F401

NO_SIZE_TITLE = "VISVIM ジャケット"
SIZED_TITLE = "VISVIM ジャケット サイズ2"
BAG_TITLE = "KAPITAL バッグ"
BAG_LINES = ["【サイズ】", "マチ20cm,高さ32cm,幅58cm"]


def wanted(auction_id, seller=1, *, hours=96, title=NO_SIZE_TITLE, brand=VISVIM, **changes):
    """A stored listing; `seller` is a number, None, or a text used as it is. `hours` None: no end time."""
    end = None if hours is None else timedelta(hours=hours)
    identity = seller_id(seller) if isinstance(seller, int) else seller
    return row(auction_id, brand=brand, title=title, end=end, seller_id=identity, **changes)


def sized(auction_id, seller=1, **changes):
    """A listing whose title gives its size."""
    changes.setdefault("title", SIZED_TITLE)
    return wanted(auction_id, seller, **changes)


def page(seller=None, *, auction_id=ANY_AUCTION, description=..., size=..., category=..., sale=None, **seller_fields):
    """
    A made-up auction page with only the fields the lookup reads; `...` leaves a field out.
    `description`, `size` (itemSpec.size) and `category` (the last name of category.path) are put in as given.
    `seller` None leaves the seller object out. `sale` replaces the sale fields (RC-35), by default of an open auction.
    """
    item = {"auctionId": auction_id, **(sale_fields() if sale is None else sale)}
    if seller is not None:
        item["seller"] = seller_data(seller, **seller_fields)
    if description is not ...:
        item["description"] = description
    if size is not ...:
        item["itemSpec"] = {"segment": "made-up", "size": size}
    if category is not ...:
        item["category"] = {"path": [{"name": "made-up section"}, {"name": category}]}
    return next_data_page({"props": {"pageProps": {"initialState": {"item": {"detail": {"item": item}}}}}})


def answering(**fields):
    """For the fake's script or by_url: the page of whoever has the asked auction."""
    return lambda seller: page(seller, **fields)


def stored_sizes(database):
    """auction ID -> size (None: read, no size found)."""
    from rc34_helpers import query

    return {found["auction_id"]: found["size"] for found in query(database, "SELECT * FROM website_sizes")}


def asked(lookup):
    """The auction IDs asked for, in order."""
    return [url.removeprefix(AUCTION) for url in lookup.auctions.urls]


@pytest.fixture
def nightly(lookup, config_file):
    """The lookup with the real config's brands."""
    lookup.config = config_file
    return lookup
