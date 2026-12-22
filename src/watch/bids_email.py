"""The bids email: a pure builder that turns survivors into a subject, an HTML body, and a text body (RC-24c1).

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


def _footer_lines(summary: PageSummary) -> list[str]:
    below_minimum = ""
    if summary.min_price_yen is not None:
        below_minimum = f"{summary.price_removed} below ¥{summary.min_price_yen:,}, "
    lines = [
        f"Yahoo page: {summary.listings_read} listings read, {summary.zero_bid_count} with no bids, "
        f"{summary.with_bids_count} with bids.",
        # A listing can fail several gates, so these can add up to more than the number of removed listings.
        f"Removed: {summary.womens_removed} women's, {summary.keyword_removed} negative keyword, "
        f"{below_minimum}{summary.gate_error_count} gate errors.",
        f"Passed: {summary.passed_count}, of which {summary.already_emailed_count} were emailed before.",
    ]
    # Both of these can hide a listing, so they are said out loud.
    if summary.invalid_count > 0:
        lines.append(f"{summary.invalid_count} records on the page could not be read and were skipped.")
    if summary.page_cap_reached:
        lines.append("The page limit was reached, so listings past it were not read.")
    return lines


def _html_detail(line: str) -> str:
    # On a phone these lines wrap; keep "1d 21h 50m" and "(may change)" in one piece when they do.
    escaped = html.escape(line, quote=True)
    kept = re.sub(r"(\d+d \d+h \d+m|\(may change\))$", r'<span style="white-space:nowrap">\1</span>', escaped)
    return f"<div>{kept}</div>"


def _html_row(listing: Listing, photo, created_at: datetime) -> str:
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
        for line in [_bids(listing.bid_count), f"Current price ¥{listing.price_yen:,}"]
        + _end_lines(listing.end_time, created_at)
    )
    return (
        "<tr>"
        f'<td style="{_CELL_STYLE};width:{_PHOTO_SIZE}px">{picture}</td>'
        f'<td style="{_CELL_STYLE};padding-left:12px">'
        f'<div style="font-size:15px;font-weight:bold;margin-bottom:4px"><a href="{url}" lang="ja">{title}</a></div>'
        f"{details}</td>"
        "</tr>"
    )


def _text_row(number: int, listing: Listing, photo, created_at: datetime) -> str:
    lines = [f"{number}. {_one_line(listing.title)}"]
    lines.append(f"   {_bids(listing.bid_count)}")
    lines.append(f"   Current price ¥{listing.price_yen:,}")
    lines += [f"   {line}" for line in _end_lines(listing.end_time, created_at)]
    if photo is None:
        lines.append("   Photo unavailable")
    lines.append(f"   {listing.url}")
    return "\n".join(lines)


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
    preview: bool = False,
) -> BidsEmail:
    """
    One email for one brand. `photos` maps an auction ID to an object with a `cid`; a listing
    without a key is shown with "Photo unavailable". No listings gives the short "nothing new" email (D73).
    """
    if created_at.utcoffset() is None:
        raise ValueError("created_at must include a timezone")

    brand = _one_line(brand_name)
    rows = list(listings)
    headline = "nothing new with bids" if not rows else (
        f"{len(rows)} listing with bids" if len(rows) == 1 else f"{len(rows)} listings with bids"
    )
    # The nag goes first so a phone does not cut it off (D42).
    parts = ([nag_subject] if nag_subject else []) + [headline, brand, run_date.isoformat()]
    subject = ("RainCheck PREVIEW: " if preview else "RainCheck: ") + " - ".join(parts)

    notices = []
    if preview:
        notices.append(
            "This is a PREVIEW. It may repeat listings that were already emailed, "
            "and nothing in it was marked as emailed."
        )
    if nag_line:
        notices.append(_one_line(nag_line))
    footer = _footer_lines(summary)

    shown = [(listing, photos.get(listing.auction_id)) for listing in rows]
    inline_images = tuple(photo for _, photo in shown if photo is not None)

    # text body
    text_blocks = list(notices)
    if rows:
        text_blocks.append("\n\n".join(_text_row(n, listing, photo, created_at) for n, (listing, photo) in enumerate(shown, 1)))
    else:
        text_blocks.append("No new listing with bids passed the checks.")
    text_blocks.append("\n".join(footer))
    text = "\n\n".join(text_blocks) + "\n"

    # HTML body: every value goes through html.escape, and photos are inline (cid:), never remote
    html_parts = [f"<p><strong>{html.escape(notice, quote=True)}</strong></p>" for notice in notices]
    html_parts.append(
        '<h2 style="font-size:18px;margin:0 0 12px">'
        f"{html.escape(headline.capitalize(), quote=True)} - {html.escape(brand, quote=True)}</h2>"
    )
    if rows:
        html_parts.append(
            '<table style="border-collapse:collapse;width:100%">'
            + "".join(_html_row(listing, photo, created_at) for listing, photo in shown)
            + "</table>"
        )
    else:
        html_parts.append("<p>No new listing with bids passed the checks.</p>")
    html_parts.append(
        '<div style="border-top:1px solid #dddddd;padding-top:12px;font-size:13px;color:#666666">'
        + "".join(f"<div>{html.escape(line, quote=True)}</div>" for line in footer)
        + "</div>"
    )
    html_body = _HTML_START + "".join(html_parts) + _HTML_END

    return BidsEmail(subject=subject, html=html_body, text=text, inline_images=inline_images)
