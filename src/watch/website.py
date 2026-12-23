"""Which rows the website keeps (RC-34). Rules only: watch_run reads the clock and db.py runs the SQL."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from watch.listing import Listing

# A late bid can move an auction's end, so a row stays a little after it. A chosen margin, not a Yahoo rule.
EXPIRY_GRACE = timedelta(minutes=15)


@dataclass(frozen=True)
class BrandRead:
    """One brand that was read successfully. A brand that failed has none, so its rows stay as they are."""

    brand_id: str
    passing: tuple[Listing, ...]
    errored_ids: frozenset[str]  # a gate raised, so we do not know whether it still passes
    found_ids: frozenset[str]  # everything Yahoo showed, passing or not
    read_at: datetime


@dataclass(frozen=True)
class WebsiteRow:
    yahoo_brand_id: str
    auction_id: str
    url: str
    title: str
    price_yen: int
    image_url: str | None
    end_time: str | None
    seller_id: str | None
    seller_rating: str | None
    read_at: str


@dataclass(frozen=True)
class RowChanges:
    """Rows are named by (brand ID, auction ID). Apply in this order, so a delete wins."""

    save: tuple[WebsiteRow, ...]
    missing: tuple[tuple[str, str], ...]
    delete: tuple[tuple[str, str], ...]


def next_update_at(now: datetime, *, everything_worked: bool) -> datetime:
    """When the next price update may start: we leave Yahoo alone longer after a failure."""
    return now + (timedelta(minutes=30) if everything_worked else timedelta(hours=1))


def _row(brand_id: str, listing: Listing, read_at: datetime) -> WebsiteRow:
    return WebsiteRow(
        yahoo_brand_id=brand_id,
        auction_id=listing.auction_id,
        url=listing.url,
        title=listing.title,
        price_yen=listing.price_yen,
        image_url=listing.image_url,
        end_time=None if listing.end_time is None else listing.end_time.isoformat(),
        seller_id=listing.seller_id,
        seller_rating=listing.seller_rating,
        read_at=read_at.isoformat(),
    )


def plan_changes(stored, *, reads, configured_brand_ids, now: datetime) -> RowChanges:
    """What one successful check does to the stored rows.

    stored holds (brand ID, auction ID, end time text or None) for every row.
    """
    end_times = {(brand_id, auction_id): end_time for brand_id, auction_id, end_time in stored}
    save, missing, delete = [], [], set()
    for read in reads:
        passing_ids = {listing.auction_id for listing in read.passing}
        for key in end_times:
            brand_id, auction_id = key
            if brand_id != read.brand_id or auction_id in passing_ids or auction_id in read.errored_ids:
                continue
            if auction_id in read.found_ids:
                delete.add(key)  # read, and it no longer passes
            elif end_times[key] is None:
                delete.add(key)  # without an end time it would never leave
            else:
                missing.append(key)
        save += [_row(read.brand_id, listing, read.read_at) for listing in read.passing]

    # judged on the end time each row will have, and on every brand's rows, read or not
    end_times.update({(row.yahoo_brand_id, row.auction_id): row.end_time for row in save})
    for key, end_time in end_times.items():
        expired = end_time is not None and now - datetime.fromisoformat(end_time) > EXPIRY_GRACE
        if expired or key[0] not in configured_brand_ids:
            delete.add(key)
    return RowChanges(tuple(save), tuple(missing), tuple(sorted(delete)))
