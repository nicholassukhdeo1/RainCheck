"""Yahoo Auctions most-bid source and its boundary validation."""

from collections import Counter
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from functools import partial
import json
import logging
import time
import unicodedata
from typing import Annotated, TypeVar
from urllib.parse import quote

from bs4 import BeautifulSoup
from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, ValidationError, WrapValidator
import requests

import http_retry
from watch.listing import AuctionId, Category, Listing, NonBlankText, NonNegativeInt, PositiveInt, Title, is_rating


logger = logging.getLogger(__name__)

MOST_BID_URL = (
    "https://auctions.yahoo.co.jp/category/list/23000?fixed=0&auccat=23000&b={start}"
    "&is_postage_mode=1&n=100&select=3&mode=3&nockie=1&brand_id={brand_id}"
)
# A brand's page inside one section, such as the men's page of Chrome Hearts (RC-30).
CATEGORY_PAGE_URL = (
    "https://auctions.yahoo.co.jp/category/list/{category_id}/{brand_id}?select=3&mode=3&b={start}&n=100&nockie=1"
)
# The home page's search bar with no section chosen (an empty auccat), sorted by most bids like the page above (D91).
NAME_SEARCH_URL = (
    "https://auctions.yahoo.co.jp/search/search?auccat=&p={text}&b={start}&n=100&select=3&mode=3"
)
PAGE_SIZE = 100
MAX_PAGES = 5
YAHOO_TIMEOUT_SECONDS = 30
PAGE_PAUSE_SECONDS = 1.0
LISTING_PATH = ("props", "pageProps", "initialState", "search", "items", "listing", "items")
# An auction's own page has its seller's username and reviews, which the lists mask or leave out (RC-34d),
# and its description and size (RC-34e), and how the auction ended (RC-35).
ITEM_PATH = ("props", "pageProps", "initialState", "item", "detail", "item")
USERNAME_MAX_CHARS = 100
AUCTION_URL_PREFIX = "https://auctions.yahoo.co.jp/jp/auction/"
FLEAMARKET_URL_PREFIX = "https://paypayfleamarket.yahoo.co.jp/item/"


class YahooSourceError(Exception):
    """Yahoo did not return a page this source understands."""


class SellerPageError(YahooSourceError):
    """One auction page is gone or is not the page we asked for, so the lookup skips it."""


@dataclass(frozen=True)
class SellerDetails:
    name: str
    review_count: int


@dataclass(frozen=True)
class SaleFacts:
    """How one auction stands (RC-35). Only a closed one with a buyer has the last three."""

    is_open: bool
    has_buyer: bool  # closed with a highest bidder, where Yahoo draws its SOLD banner
    price_yen: int | None = None  # with tax
    bid_count: int | None = None
    end_time: datetime | None = None


@dataclass(frozen=True)
class AuctionPage:
    """What the lookup reads from one auction page. The description, size, and category are a stranger's text."""

    seller: SellerDetails | None  # None: no usable details of the asked seller
    description: object
    size_field: object
    category_name: object
    has_size_parts: bool  # False: description, itemSpec, and category are all missing
    sale: SaleFacts | None  # None: the page does not say in a way that we can use


@dataclass(frozen=True)
class RecordCheck:
    listing: Listing | None
    failed_fields: tuple[str, ...]


@dataclass(frozen=True)
class ParsedPage:
    listings: tuple[Listing, ...]
    record_count: int
    invalid_count: int
    duplicate_count: int
    invalid_fields: tuple[tuple[str, int], ...]
    total_results: int | None


@dataclass(frozen=True)
class SourceResult:
    listings: tuple[Listing, ...]
    pages_fetched: int
    record_count: int
    invalid_count: int
    duplicate_count: int
    page_cap_reached: bool
    empty_name_searches: tuple[str, ...] = ()  # searches that returned no records at all


def _checked_start(start: int) -> int:
    if not isinstance(start, int) or isinstance(start, bool) or start < 1:
        raise ValueError("start must be an integer of at least 1")
    return start


def build_most_bid_url(yahoo_brand_id: str, start: int = 1) -> str:
    if (
        not isinstance(yahoo_brand_id, str)
        or not yahoo_brand_id
        or not yahoo_brand_id.isascii()
        or not yahoo_brand_id.isdigit()
    ):
        raise ValueError("Yahoo brand ID must contain only ASCII digits")
    return MOST_BID_URL.format(start=_checked_start(start), brand_id=yahoo_brand_id)


def build_category_page_url(category_id: int, yahoo_brand_id: str, start: int = 1) -> str:
    if type(category_id) is not int or category_id < 1:
        raise ValueError("category ID must be a positive integer")
    build_most_bid_url(yahoo_brand_id)  # the same rule for the brand ID
    return CATEGORY_PAGE_URL.format(category_id=category_id, brand_id=yahoo_brand_id, start=_checked_start(start))


def build_name_search_url(text: str, start: int = 1) -> str:
    if not isinstance(text, str) or not text.strip():
        raise ValueError("search text must not be blank")
    # safe="" escapes everything, so the text can never add or change another part of the address
    return NAME_SEARCH_URL.format(text=quote(text, safe=""), start=_checked_start(start))


def fetch_page(url: str) -> str:
    response = http_retry.request_with_retry("GET", url, timeout=YAHOO_TIMEOUT_SECONDS)
    response.raise_for_status()
    return response.content.decode("utf-8", errors="replace")


def _valid_offset_datetime(value: object) -> datetime:
    if not isinstance(value, str):
        raise ValueError("end time must be text")
    parsed = datetime.fromisoformat(value)
    if parsed.utcoffset() is None:
        raise ValueError("end time must include a UTC offset")
    try:
        normalized = parsed.astimezone(timezone.utc)
        normalized.astimezone(timezone(timedelta(hours=9)))
    except OverflowError as error:
        raise ValueError("end time is outside the supported range") from error
    return normalized


def _valid_rating(value: str) -> str:
    if not is_rating(value):
        raise ValueError("rating must be a percentage from 0 to 100")
    return value


YahooDatetime = Annotated[datetime, BeforeValidator(_valid_offset_datetime)]
YahooRating = Annotated[NonBlankText, AfterValidator(_valid_rating)]
T = TypeVar("T")


def _lenient(value, handler):
    try:
        return handler(value)
    except ValidationError:
        return None


Lenient = Annotated[T | None, WrapValidator(_lenient), Field(default=None)]


class _YahooModel(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="ignore")


class _YahooCategory(_YahooModel):
    id: int
    name: NonBlankText


class _YahooSeller(_YahooModel):
    user_id: Lenient[NonBlankText] = Field(alias="userId")
    type: Lenient[NonBlankText]
    good_rating: Lenient[YahooRating] = Field(alias="goodRating")


class _YahooRecord(_YahooModel):
    auction_id: AuctionId = Field(alias="auctionId")
    title: Title
    price: PositiveInt
    bid_count: NonNegativeInt = Field(alias="bidCount")
    buy_now_price: Lenient[PositiveInt] = Field(alias="buyNowPrice")
    is_fixed_price: Lenient[bool] = Field(alias="isFixedPrice")
    is_fleamarket_item: Lenient[bool] = Field(alias="isFleamarketItem")
    end_time: Lenient[YahooDatetime] = Field(alias="endTime")
    image_url: Lenient[NonBlankText] = Field(alias="imageUrl")
    category: Lenient[_YahooCategory]
    category_path: Lenient[list[_YahooCategory]] = Field(alias="categoryPath")
    seller: Lenient[_YahooSeller]
    watch_count: Lenient[NonNegativeInt] = Field(alias="watchCount")
    brand_id: Lenient[PositiveInt] = Field(alias="brandId")


def failed_field_names(
    error: ValidationError, known_names: frozenset[str], prefix: str = ""
) -> tuple[str, ...]:
    names = set()
    for entry in error.errors():
        location = entry.get("loc", ())
        if not location:
            name = "(record)"
        else:
            field_name = location[0]
            name = f"{prefix}{field_name}" if isinstance(field_name, str) and field_name in known_names else "(other)"
        names.add(name)
    return tuple(sorted(names))


def _listing_from_record(record: _YahooRecord) -> Listing:
    is_fleamarket = record.is_fleamarket_item is True
    url_prefix = FLEAMARKET_URL_PREFIX if is_fleamarket else AUCTION_URL_PREFIX
    category = None
    if record.category is not None:
        category = Category(id=record.category.id, name=record.category.name)
    category_path = tuple(
        Category(id=category_entry.id, name=category_entry.name)
        for category_entry in (record.category_path or ())
    )
    return Listing(
        auction_id=record.auction_id,
        url=url_prefix + record.auction_id,
        title=record.title,
        bid_count=record.bid_count,
        price_yen=record.price,
        buy_now_price_yen=record.buy_now_price,
        is_fixed_price=record.is_fixed_price,
        is_fleamarket=is_fleamarket,
        end_time=record.end_time,
        image_url=record.image_url,
        category=category,
        category_path=category_path,
        seller_id=record.seller.user_id if record.seller is not None else None,
        seller_type=record.seller.type if record.seller is not None else None,
        seller_rating=record.seller.good_rating if record.seller is not None else None,
        watch_count=record.watch_count,
        yahoo_brand_id=record.brand_id,
    )


def check_record(record: object) -> RecordCheck:
    try:
        validated = _YahooRecord.model_validate(record)
    except ValidationError as error:
        aliases = frozenset(field.alias or name for name, field in _YahooRecord.model_fields.items())
        return RecordCheck(None, failed_field_names(error, aliases))
    try:
        listing = _listing_from_record(validated)
    except ValidationError as error:
        return RecordCheck(None, failed_field_names(error, frozenset(Listing.model_fields), prefix="Listing."))
    return RecordCheck(listing, ())


def parse_record(record: object) -> Listing | None:
    return check_record(record).listing


def _invalid_field_counts(fields_by_record: list[tuple[str, ...]]) -> tuple[tuple[str, int], ...]:
    counts = Counter(name for fields in fields_by_record for name in fields)
    return tuple(sorted(counts.items(), key=lambda pair: (-pair[1], pair[0])))


def _format_invalid_fields(fields: tuple[tuple[str, int], ...]) -> str:
    return ", ".join(f"{name}={count}" for name, count in fields)


def _warn_if_sort_metadata_changed(parent: dict) -> None:
    metadata = parent.get("metadata")
    if isinstance(metadata, dict) and "sort" in metadata and metadata["sort"] != "-BID_COUNT":
        logger.warning("Yahoo page metadata sort is not bid count descending")


def _next_data(html: str):
    """The data Yahoo embeds in a page for its own scripts."""
    soup = BeautifulSoup(html, "html.parser")
    script = soup.find("script", id="__NEXT_DATA__")
    if script is None or script.string is None or not script.string.strip():
        raise YahooSourceError("Yahoo page has no __NEXT_DATA__ script; the layout may have changed")
    try:
        return json.loads(script.string)
    except json.JSONDecodeError as error:
        raise YahooSourceError("Yahoo __NEXT_DATA__ is not valid JSON") from error


def _parse_page(html: str) -> tuple[ParsedPage, bool]:
    data = _next_data(html)
    dotted_path = ".".join(LISTING_PATH)
    node = data
    parent = None
    for key in LISTING_PATH:
        if not isinstance(node, dict) or key not in node:
            raise YahooSourceError(
                f"Yahoo __NEXT_DATA__ is missing the listing path {dotted_path} (stopped at '{key}')"
            )
        parent = node
        node = node[key]
    if not isinstance(node, list):
        raise YahooSourceError(f"Yahoo __NEXT_DATA__ listing path {dotted_path} is not a list")

    total = parent.get("totalResultsAvailable")
    total_results = total if isinstance(total, int) and not isinstance(total, bool) and total >= 0 else None
    if not node:
        reports_results = isinstance(total, int) and not isinstance(total, bool) and total > 0
        if reports_results or parent.get("isFetching") is True:
            raise YahooSourceError(f"Yahoo page reports results but {dotted_path} is empty")
        _warn_if_sort_metadata_changed(parent)
        return ParsedPage((), 0, 0, 0, (), total_results), False

    listings = []
    seen_ids = set()
    invalid_fields_by_record = []
    invalid_count = 0
    duplicate_count = 0
    previous_bid_count = None
    has_zero_bid_listing = False
    for raw_record in node:
        check = check_record(raw_record)
        if check.listing is None:
            invalid_count += 1
            invalid_fields_by_record.append(check.failed_fields)
            continue
        listing = check.listing
        # A duplicate zero-bid record still proves that later sorted pages cannot contain bids.
        has_zero_bid_listing = has_zero_bid_listing or listing.bid_count == 0
        # Check source ordering before deduplication because repeats still affect pagination safety.
        if previous_bid_count is not None and listing.bid_count > previous_bid_count:
            raise YahooSourceError("Yahoo page is not sorted by bid count")
        previous_bid_count = listing.bid_count
        if listing.auction_id in seen_ids:
            duplicate_count += 1
        else:
            seen_ids.add(listing.auction_id)
            listings.append(listing)

    if not listings:
        fields = _invalid_field_counts(invalid_fields_by_record)
        detail = _format_invalid_fields(fields)
        raise YahooSourceError(
            f"Yahoo listing records changed shape: 0 of {len(node)} records were valid; invalid fields: {detail}"
        )

    invalid_fields = _invalid_field_counts(invalid_fields_by_record)
    skipped = invalid_count + duplicate_count
    if skipped:
        message = (
            f"Skipped {skipped} of {len(node)} Yahoo listing records: "
            f"{invalid_count} invalid, {duplicate_count} duplicate"
        )
        if invalid_count:
            message += f"; invalid fields: {_format_invalid_fields(invalid_fields)}"
        logger.warning(message)

    _warn_if_sort_metadata_changed(parent)
    return (
        ParsedPage(tuple(listings), len(node), invalid_count, duplicate_count, invalid_fields, total_results),
        has_zero_bid_listing,
    )


def parse_page(html: str) -> ParsedPage:
    return _parse_page(html)[0]


def _clean_username(raw: str) -> str:
    """A username is a stranger's text: keep only what can be seen, on one line, and not too much of it."""
    kept = []
    for character in raw:
        kind = unicodedata.category(character)
        if kind in ("Cc", "Zl", "Zp"):
            kept.append(" ")
        # direction marks, zero-width characters, and others that are invisible or invalid
        elif kind not in ("Cf", "Cs", "Co", "Cn"):
            kept.append(character)
    return " ".join("".join(kept).split())[:USERNAME_MAX_CHARS]


def _is_count(value: object) -> bool:
    return type(value) is int and value >= 0  # type(), because True is an int too


def _at(node, *keys):
    """The value under the keys, or None as soon as a step is missing or is not an object."""
    for key in keys:
        node = node.get(key) if isinstance(node, dict) else None
    return node


def _seller_details(node, seller_id: str | None) -> SellerDetails | None:
    # the page must be about the seller we asked for, or a name would be stored under the wrong ID
    if seller_id is None or not isinstance(node, dict) or node.get("aucUserId") != seller_id:
        return None
    points = _at(node, "rating", "ult")
    good, bad = _at(points, "goodPoint"), _at(points, "badPoint")
    raw_name = node.get("displayName")
    name = _clean_username(raw_name) if isinstance(raw_name, str) else ""
    if not (name and _is_count(good) and _is_count(bad)):
        return None
    # good plus bad is the number of reviews; Yahoo's other totals are good minus bad
    return SellerDetails(name, good + bad)


def _is_positive(value: object) -> bool:
    return _is_count(value) and value >= 1


def _sale_facts(item: dict) -> SaleFacts | None:
    """
    Strict, because a sale is kept forever: anything unfamiliar is None, never a guess.

    Read from the fields that Yahoo draws its SOLD banner from, not from the banner, which a redesign can change.
    """
    status = item.get("status")
    if status == "open":
        return SaleFacts(is_open=True, has_buyer=False)
    # never a sale, even with a bidder: nobody bought it
    if status == "cancelled":
        return SaleFacts(is_open=False, has_buyer=False)
    if status != "closed":
        return None
    bidders = _at(item, "highestBidders", "bidder")
    if not isinstance(bidders, list) or not all(isinstance(bidder, dict) for bidder in bidders):
        return None
    if not bidders:
        # bids without any listed bidder contradict each other, and "not sold" would delete the listing
        if _is_positive(item.get("bids")):
            return None
        return SaleFacts(is_open=False, has_buyer=False)
    # the bidders' names are only counted, never kept
    price, taxed, bids = item.get("price"), item.get("taxinPrice"), item.get("bids")
    if not (_is_positive(price) and _is_positive(bids)):
        return None
    # the lists' prices include tax, so a wrong price with tax must not fall back to the one without
    if taxed is None:
        taxed = price
    if not (_is_positive(taxed) and taxed >= price):
        return None
    try:
        end_time = _valid_offset_datetime(item.get("endTime"))
    except ValueError:
        return None
    return SaleFacts(is_open=False, has_buyer=True, price_yen=taxed, bid_count=bids, end_time=end_time)


def _auction_page(html: str, auction_id: str, seller_id: str | None) -> AuctionPage:
    try:
        item = _at(_next_data(html), *ITEM_PATH)
    except YahooSourceError:
        raise SellerPageError("no page data") from None
    # the page must be about the auction we asked for, or its size would be stored for another listing
    if _at(item, "auctionId") != auction_id:
        raise SellerPageError("no data of this auction")
    path = _at(item, "category", "path")
    return AuctionPage(
        seller=_seller_details(item.get("seller"), seller_id),
        description=item.get("description"),
        size_field=_at(item, "itemSpec", "size"),
        category_name=_at(path[-1], "name") if isinstance(path, list) and path else None,
        has_size_parts=any(item.get(part) is not None for part in ("description", "itemSpec", "category")),
        sale=_sale_facts(item),
    )


def fetch_auction_page(url: str, auction_id: str, seller_id: str | None) -> AuctionPage:
    """One request for one auction page (RC-34d, RC-34e, RC-35).

    No http_retry, which would ask up to three times: when Yahoo does not answer, the lookup stops.
    Raises SellerPageError for a page to skip; every other error means the lookup should end.
    """
    response = requests.get(url, timeout=YAHOO_TIMEOUT_SECONDS, allow_redirects=False)
    if response.status_code in (404, 410):
        raise SellerPageError("the auction page is gone")
    # raise_for_status would let a redirect or an empty 204 through
    if response.status_code != 200:
        raise YahooSourceError("Yahoo did not return the auction page")
    return _auction_page(response.content.decode("utf-8", errors="replace"), auction_id, seller_id)


def _read_pages(build_url, max_pages: int, sleep) -> SourceResult:
    """Read one source's pages, most bids first, until the rest cannot contain a listing with bids."""
    all_listings = []
    seen_ids = set()
    pages_fetched = 0
    record_count = 0
    invalid_count = 0
    duplicate_count = 0
    page_cap_reached = False

    for page_number in range(1, max_pages + 1):
        start = 1 + (page_number - 1) * PAGE_SIZE
        page, has_zero_bid_listing = _parse_page(fetch_page(build_url(start)))
        pages_fetched += 1
        record_count += page.record_count
        invalid_count += page.invalid_count
        duplicate_count += page.duplicate_count
        for listing in page.listings:
            if listing.auction_id in seen_ids:
                duplicate_count += 1
                continue
            seen_ids.add(listing.auction_id)
            all_listings.append(listing)

        wants_next = (
            page.record_count == PAGE_SIZE
            and not has_zero_bid_listing
            and (page.total_results is None or page.total_results > page_number * PAGE_SIZE)
        )
        if not wants_next:
            break
        if page_number == max_pages:
            page_cap_reached = True
            logger.warning("Page cap of %d reached; more listings with bids may exist", max_pages)
            break
        sleep(PAGE_PAUSE_SECONDS)

    return SourceResult(
        tuple(all_listings), pages_fetched, record_count, invalid_count, duplicate_count, page_cap_reached
    )


def _with_brand(listing: Listing, yahoo_brand_id: int | None) -> Listing:
    return listing.model_copy(update={"yahoo_brand_id": yahoo_brand_id})


def _merge(sources: list[SourceResult], empty_name_searches: tuple[str, ...]) -> SourceResult:
    """Every source as one list, most bids first, with each listing kept once.

    A listing in several is kept as the first one showed it, unless it got a bid before a later one was read:
    the older copy could still have no bids, and would be dropped.
    """
    merged = {}
    for source in sources:
        for listing in source.listings:
            known = merged.get(listing.auction_id)
            if known is None:
                merged[listing.auction_id] = listing
            elif listing.bid_count > known.bid_count:
                # keep the first copy's brand: a brand page listing stays one, whatever a search says
                merged[listing.auction_id] = _with_brand(listing, known.yahoo_brand_id)
    repeats = sum(len(source.listings) for source in sources) - len(merged)
    return SourceResult(
        # sorted() is stable, so ties keep the order in which the listings were first found
        tuple(sorted(merged.values(), key=lambda listing: -listing.bid_count)),
        sum(source.pages_fetched for source in sources),
        sum(source.record_count for source in sources),
        sum(source.invalid_count for source in sources),
        sum(source.duplicate_count for source in sources) + repeats,
        any(source.page_cap_reached for source in sources),
        empty_name_searches,
    )


def fetch_most_bid_listings(
    yahoo_brand_id: str,
    *,
    name_searches: tuple[str, ...] = (),
    category_page_id: int | None = None,
    max_pages: int = MAX_PAGES,
    sleep=time.sleep,
) -> SourceResult:
    """The brand page's listings, plus a whole-site search for each text in name_searches (RC-27, RC-28).

    With category_page_id, the brand's page inside that section is read instead of its Fashion page (RC-30).
    max_pages applies to each source. If any source fails, so does the call: a partial result would look complete.
    """
    if not isinstance(max_pages, int) or isinstance(max_pages, bool) or max_pages < 1:
        raise ValueError("max_pages must be an integer of at least 1")
    # Validate the ID and every search text before any fetch.
    build_most_bid_url(yahoo_brand_id)
    build_page_url = partial(build_most_bid_url, yahoo_brand_id)
    if category_page_id is not None:
        build_category_page_url(category_page_id, yahoo_brand_id)
        build_page_url = partial(build_category_page_url, category_page_id, yahoo_brand_id)
    for text in name_searches:
        build_name_search_url(text)

    brand_page = _read_pages(build_page_url, max_pages, sleep)
    # Yahoo tags some of the page's listings with the ID of one of the brand's lines; they are the brand's too (RC-29).
    tagged = tuple(_with_brand(listing, int(yahoo_brand_id)) for listing in brand_page.listings)
    sources = [replace(brand_page, listings=tagged)]
    for text in name_searches:
        sleep(PAGE_PAUSE_SECONDS)
        sources.append(_read_pages(partial(build_name_search_url, text), max_pages, sleep))
    empty = tuple(
        text for text, source in zip(name_searches, sources[1:], strict=True) if source.record_count == 0
    )
    return _merge(sources, empty)
