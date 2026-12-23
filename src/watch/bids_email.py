"""The bids email: a pure builder that turns survivors into a subject, an HTML body, and a text body (RC-24c1).

Two kinds: one brand (build_bids_email), and the daily email with every brand in one list (RC-26).

Pure on purpose (like the review page): no database, no network, no sending.
`src/watch_run.py` fetches photos, sends, and records, so this file is easy to test.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import html
import re
import unicodedata
from typing import Mapping, Sequence

from watch.listing import Listing

_JST = timezone(timedelta(hours=9))
_PHOTO_SIZE = 100  # pixels; the size listing_images.py already makes

# The same look as the old deal email (src/digest.py). Inline styles, because mail apps drop style sheets.
_HTML_START = (
    # the viewport tag stops phones from shrinking the page to a desktop-width view
    '<!DOCTYPE html><html><head><meta charset="utf-8">'
    '<meta name="viewport" content="width=device-width, initial-scale=1"></head>'
    '<body style="margin:0;padding:16px;font-family:Arial,Helvetica,sans-serif;font-size:14px;color:#222222">'
    # 600px is the conventional email width: it fits Gmail's reading pane and phones
    '<div style="max-width:600px;margin:0 auto;line-height:1.4;overflow-wrap:anywhere;word-break:break-word">'
)
_HTML_END = "</div></body></html>"
_CELL_STYLE = "padding:12px 0;vertical-align:top;border-top:1px solid #dddddd"


@dataclass(frozen=True)
class PageSummary:
    """The page's counts, so Nick can compare the email with the Yahoo page himself."""

    listings_read: int
    zero_bid_count: int
    with_bids_count: int
    womens_removed: int
    keyword_removed: int
    gate_error_count: int
    passed_count: int
    already_emailed_count: int
    invalid_count: int
    page_cap_reached: bool
    min_price_yen: int | None = None  # None: the brand has no minimum, and the footer does not mention one
    price_removed: int = 0
    page_name: str = "brand page"  # or "category page", when the brand has one (RC-30)
    category_removed: int | None = None  # None: the brand is not limited to categories (RC-30)
    price_rule_removed: int | None = None  # None: the brand has no price and bid rules
    strict_brand_name: str | None = None
    strict_removed: int = 0  # found by this brand, but failed the strict brand's rules
    name_search_count: int = 0  # searches for the brand's name that the other counts include (RC-27, RC-28)
    empty_name_searches: tuple[str, ...] = ()
    unrelated_removed: int = 0  # found by a name search, but not clothing or not naming the brand (RC-29)
    banned_removed: int = 0  # from a banned seller (RC-30)
    unknown_seller_removed: int = 0  # no seller ID, so the ban could not be checked
    trusted_passed: int = 0  # passed only because the seller is trusted


@dataclass(frozen=True)
class BidsEmail:
    subject: str
    html: str
    text: str
    inline_images: tuple  # exactly the photos of the rows shown


def _one_line(value: str) -> str:
    # A title or brand name must not add lines to the subject or the text body.
    return " ".join("".join(" " if unicodedata.category(char) == "Cc" else char for char in value).split())


def _bids(count: int) -> str:
    return f"{count} bid" if count == 1 else f"{count} bids"


def _end_lines(end: datetime | None, created_at: datetime) -> list[str]:
    """The end time and the time left, counted from one instant (created_at) so the email is static."""
    if end is None:
        return ["End time unavailable"]
    try:
        remaining = end - created_at
        ends = end.astimezone(_JST)
    except (ValueError, OverflowError):
        return ["End time unavailable"]
    if remaining <= timedelta(0):
        return ["End time passed; check the listing"]
    # Drop fractional seconds before splitting the duration into whole minutes.
    minutes_total = remaining.days * 1440 + remaining.seconds // 60
    if minutes_total == 0:
        left = "less than 1m"
    else:
        days, rest = divmod(minutes_total, 1440)
        hours, minutes = divmod(rest, 60)
        left = f"{days}d {hours}h {minutes}m"
    return [
        f"Ends {ends:%Y-%m-%d %H:%M} JST (may change)",
        f"Time left when this email was made: {left}",
    ]


def _name_searches(count: int) -> str:
    return "name search" if count == 1 else f"{count} name searches"


def _empty_search_lines(summary: PageSummary) -> list[str]:
    # The other sources' listings would otherwise hide it.
    return [
        f'The name search "{_one_line(text)}" returned nothing at all, so Yahoo\'s search may have changed.'
        for text in summary.empty_name_searches
    ]


def _rule_removals(summary: PageSummary) -> list[str]:
    parts = []
    # the brand's own limits are shown even at zero, so the line says they were applied
    if summary.category_removed is not None:
        parts.append(f"{summary.category_removed} outside its categories")
    if summary.price_rule_removed is not None:
        parts.append(f"{summary.price_rule_removed} failed the price and bid rule")
    if summary.strict_removed > 0:
        parts.append(f"{summary.strict_removed} removed as {_one_line(summary.strict_brand_name)}")
    return parts


def _seller_removals(summary: PageSummary) -> list[str]:
    # Said only when above zero, so an email without seller lists reads as before.
    counts = ((summary.banned_removed, "from banned sellers"), (summary.unknown_seller_removed, "with seller unknown"))
    return [f"{count} {words}" for count, words in counts if count > 0]


def _trusted_line(summary: PageSummary) -> list[str]:
    # not a removal: this is what the bypass let through
    if summary.trusted_passed == 0:
        return []
    return [f"{summary.trusted_passed} passed as a trusted seller."]


def _listings_read(summary: PageSummary) -> str:
    noun = "listing" if summary.listings_read == 1 else "listings"
    return f"{summary.listings_read} {noun} read"


def _footer_lines(summary: PageSummary) -> list[str]:
    below_minimum = ""
    if summary.min_price_yen is not None:
        below_minimum = f"{summary.price_removed} below ¥{summary.min_price_yen:,}, "
    source, unrelated = "Yahoo page", ""
    if summary.name_search_count > 0:
        unrelated = f"{summary.unrelated_removed} unrelated, "
        source = f"Yahoo {summary.page_name} and {_name_searches(summary.name_search_count)}"
    extra = "".join(f"{part}, " for part in _rule_removals(summary) + _seller_removals(summary))
    lines = [
        f"{source}: {_listings_read(summary)}, {summary.zero_bid_count} with no bids, "
        f"{summary.with_bids_count} with bids.",
        # A listing can fail several gates, so these can add up to more than the number of removed listings.
        f"Removed: {summary.womens_removed} women's, {summary.keyword_removed} negative keyword, "
        f"{below_minimum}{unrelated}{extra}{summary.gate_error_count} gate errors.",
        f"Passed: {summary.passed_count}, of which {summary.already_emailed_count} were emailed before.",
    ]
    lines += _trusted_line(summary)
    # Each of these can hide a listing, so they are said out loud.
    if summary.invalid_count > 0:
        lines.append(f"{summary.invalid_count} records on the page could not be read and were skipped.")
    if summary.page_cap_reached:
        lines.append("The page limit was reached, so listings past it were not read.")
    return lines + _empty_search_lines(summary)


def _brand_footer_line(name: str, summary: PageSummary) -> str:
    """One brand's counts on one line, for the email that holds every brand (RC-26)."""
    removed = f"{summary.womens_removed} women's, {summary.keyword_removed} negative keyword"
    if summary.min_price_yen is not None:
        removed += f", {summary.price_removed} below ¥{summary.min_price_yen:,}"
    source = ""
    if summary.name_search_count > 0:
        removed += f", {summary.unrelated_removed} unrelated"
        article = "a " if summary.name_search_count == 1 else ""
        source = f" from the {summary.page_name} and {article}{_name_searches(summary.name_search_count)}"
    removed += "".join(f", {part}" for part in _rule_removals(summary) + _seller_removals(summary))
    parts = [
        f"{_one_line(name)}: {_listings_read(summary)}{source}, {summary.with_bids_count} with bids.",
        f"Removed: {removed}.",
    ]
    if summary.gate_error_count > 0:
        parts.append(f"{summary.gate_error_count} gate errors.")
    parts.append(f"Passed: {summary.passed_count}, {summary.already_emailed_count} emailed before.")
    parts += _trusted_line(summary)
    if summary.invalid_count > 0:
        parts.append(f"{summary.invalid_count} records could not be read and were skipped.")
    if summary.page_cap_reached:
        parts.append("The page limit was reached, so listings past it were not read.")
    return " ".join(parts + _empty_search_lines(summary))


def _html_detail(line: str) -> str:
    # On a phone these lines wrap; keep "1d 21h 50m" and "(may change)" in one piece when they do.
    escaped = html.escape(line, quote=True)
    kept = re.sub(r"(\d+d \d+h \d+m|\(may change\))$", r'<span style="white-space:nowrap">\1</span>', escaped)
    return f"<div>{kept}</div>"


def _type_line(item_type: str | None) -> str:
    return f"Type: {item_type or 'unsure'}"


def _html_row(listing: Listing, photo, created_at: datetime, item_type: str | None, brand: str | None = None) -> str:
    url = html.escape(listing.url, quote=True)
    title = html.escape(_one_line(listing.title), quote=True)
    if photo is not None:
        picture = (
            f'<a href="{url}"><img src="cid:{html.escape(photo.cid, quote=True)}" alt="" '
            f'width="{_PHOTO_SIZE}" height="{_PHOTO_SIZE}" style="display:block;border:0"></a>'
        )
    else:
        picture = "Photo unavailable"
    details = "".join(
        _html_detail(line)
        for line in [_type_line(item_type), _bids(listing.bid_count), f"Current price ¥{listing.price_yen:,}"]
        + _end_lines(listing.end_time, created_at)
    )
    brand_line = ""
    if brand is not None:
        brand_line = (
            '<div style="font-size:12px;font-weight:bold;color:#666666;margin-bottom:2px">'
            f"{html.escape(_one_line(brand), quote=True)}</div>"
        )
    return (
        "<tr>"
        f'<td style="{_CELL_STYLE};width:{_PHOTO_SIZE}px">{picture}</td>'
        f'<td style="{_CELL_STYLE};padding-left:12px">{brand_line}'
        f'<div style="font-size:15px;font-weight:bold;margin-bottom:4px"><a href="{url}" lang="ja">{title}</a></div>'
        f"{details}</td>"
        "</tr>"
    )


def _text_row(
    number: int, listing: Listing, photo, created_at: datetime, item_type: str | None, brand: str | None = None
) -> str:
    lines = [f"{number}. {_one_line(listing.title)}"]
    if brand is not None:
        lines.append(f"   {_one_line(brand)}")
    lines.append(f"   {_type_line(item_type)}")
    lines.append(f"   {_bids(listing.bid_count)}")
    lines.append(f"   Current price ¥{listing.price_yen:,}")
    lines += [f"   {line}" for line in _end_lines(listing.end_time, created_at)]
    if photo is None:
        lines.append("   Photo unavailable")
    lines.append(f"   {listing.url}")
    return "\n".join(lines)


def _headline(count: int) -> str:
    if count == 0:
        return "nothing new with bids"
    return "1 listing with bids" if count == 1 else f"{count} listings with bids"


def _compose(
    rows: Sequence[tuple[str | None, Listing]],
    photos: Mapping[str, object],
    footer: Sequence[str],
    *,
    item_types: Mapping[str, str | None],
    footer_gap: int = 0,
    brand_name: str | None,
    problems: Sequence[str],
    run_date: date,
    created_at: datetime,
    nag_subject: str | None,
    nag_line: str | None,
    preview: bool,
    retry: bool = False,
) -> BidsEmail:
    """The subject and both bodies. Each row is (brand name to show or None, listing), already in order."""
    if created_at.utcoffset() is None:
        raise ValueError("created_at must include a timezone")

    headline = _headline(len(rows))
    name = [_one_line(brand_name)] if brand_name is not None else []
    # The nag goes first so a phone does not cut it off (D42).
    parts = ([nag_subject] if nag_subject else []) + [headline] + name + [run_date.isoformat()]
    prefix = "RainCheck PREVIEW: " if preview else "RainCheck RETRY: " if retry else "RainCheck: "
    subject = prefix + " - ".join(parts)

    notices = []
    if preview:
        notices.append(
            "This is a PREVIEW. It may repeat listings that were already emailed, "
            "and nothing in it was marked as emailed."
        )
    notices += [_one_line(problem) for problem in problems]
    if nag_line:
        notices.append(_one_line(nag_line))

    shown = [(brand, listing, photos.get(listing.auction_id)) for brand, listing in rows]
    inline_images = tuple(photo for _, _, photo in shown if photo is not None)

    # text body
    text_blocks = list(notices)
    if shown:
        text_blocks.append(
            "\n\n".join(
                _text_row(number, listing, photo, created_at, item_types.get(listing.auction_id), brand)
                for number, (brand, listing, photo) in enumerate(shown, 1)
            )
        )
    else:
        text_blocks.append("No new listing with bids passed the checks.")
    text_blocks.append("\n".join(footer))
    text = "\n\n".join(text_blocks) + "\n"

    # HTML body: every value goes through html.escape, and photos are inline (cid:), never remote
    html_parts = [f"<p><strong>{html.escape(notice, quote=True)}</strong></p>" for notice in notices]
    heading = " - ".join([headline.capitalize()] + name)
    html_parts.append(f'<h2 style="font-size:18px;margin:0 0 12px">{html.escape(heading, quote=True)}</h2>')
    if shown:
        html_parts.append(
            '<table style="border-collapse:collapse;width:100%">'
            + "".join(
                _html_row(listing, photo, created_at, item_types.get(listing.auction_id), brand)
                for brand, listing, photo in shown
            )
            + "</table>"
        )
    else:
        html_parts.append("<p>No new listing with bids passed the checks.</p>")
    gap = f' style="margin-bottom:{footer_gap}px"' if footer_gap else ""
    html_parts.append(
        '<div style="border-top:1px solid #dddddd;padding-top:12px;font-size:13px;color:#666666">'
        + "".join(f"<div{gap}>{html.escape(line, quote=True)}</div>" for line in footer)
        + "</div>"
    )
    html_body = _HTML_START + "".join(html_parts) + _HTML_END

    return BidsEmail(subject=subject, html=html_body, text=text, inline_images=inline_images)


def _and_list(names: Sequence[str]) -> str:
    *others, last = names
    return f"{', '.join(others)} and {last}" if others else last


def build_bids_email(
    listings: Sequence[Listing],
    photos: Mapping[str, object],
    summary: PageSummary,
    *,
    brand_name: str,
    run_date: date,
    created_at: datetime,
    nag_subject: str | None,
    nag_line: str | None,
    item_types: Mapping[str, str | None],
    preview: bool = False,
) -> BidsEmail:
    """
    One email for one brand. `photos` maps an auction ID to an object with a `cid`; a listing
    without a key is shown with "Photo unavailable". `item_types` maps an auction ID to its item type;
    None, or no key, is shown as "unsure". No listings gives the short "nothing new" email (D73).
    """
    return _compose(
        [(None, listing) for listing in listings],
        photos,
        _footer_lines(summary),
        item_types=item_types,
        brand_name=brand_name,
        problems=(),
        run_date=run_date,
        created_at=created_at,
        nag_subject=nag_subject,
        nag_line=nag_line,
        preview=preview,
    )


@dataclass(frozen=True)
class BrandListings:
    """One brand's share of the daily email, listings in the order of its Yahoo page."""

    name: str
    listings: tuple[Listing, ...]
    summary: PageSummary


def build_daily_email(
    brands: Sequence[BrandListings],
    photos: Mapping[str, object],
    *,
    failed_brands: Sequence[str],
    run_date: date,
    created_at: datetime,
    nag_subject: str | None,
    nag_line: str | None,
    item_types: Mapping[str, str | None],
    preview: bool = False,
    retried_brands: Sequence[str] = (),
    will_retry: bool = False,
) -> BidsEmail:
    """One email for every brand (D88): one list, most bids first, with the brand name on each row (D89).

    A listing that several brands found has one row, which names them all (D94).
    retried_brands makes it a retry email (RC-31): `brands` then holds only the brands tried again.
    will_retry promises another try for the failed brands, so pass it only when one is really coming.
    """
    found = {}  # auction ID -> (the first brand's copy of the listing, the names of every brand that found it)
    for brand in brands:
        for listing in brand.listings:
            found.setdefault(listing.auction_id, (listing, []))[1].append(brand.name)
    rows = [(", ".join(names), listing) for listing, names in found.values()]
    # sort() is stable, so equal bid counts keep the config order, then the page order
    rows.sort(key=lambda row: -row[1].bid_count)
    problems = []
    if retried_brands:
        problems.append(f"These brands could not be checked in today's first run: {_and_list(retried_brands)}.")
    if failed_brands:
        if retried_brands:
            problems.append(f"{_and_list(failed_brands)} still could not be checked.")
        else:
            promise = " RainCheck will try again within the next hours." if will_retry else ""
            problems.append(f"{_and_list(failed_brands)} could not be checked today.{promise}")
    return _compose(
        rows,
        photos,
        [_brand_footer_line(brand.name, brand.summary) for brand in brands],
        item_types=item_types,
        # each brand's line wraps on a phone, so a gap keeps the brands apart
        footer_gap=8,
        # a retry names its brands in the subject, where the one-brand email has its name
        brand_name=", ".join(retried_brands) or None,
        problems=problems,
        run_date=run_date,
        created_at=created_at,
        nag_subject=nag_subject,
        nag_line=nag_line,
        preview=preview,
        retry=bool(retried_brands),
    )
