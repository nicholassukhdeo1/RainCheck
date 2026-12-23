"""The photo review page: every listing a negative keyword or its seller removed, and every gate error.

(D34, D35, D37, RC-30)

Nick cannot read Japanese, so he judges a removal from the photo, and Chrome translates the title.
"""

import html
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from watch.pipeline import SharedStage

# Looked up at call time, so tests can replace it.
REVIEW_DIR = Path(__file__).resolve().parents[2] / "watch_review"

_EMPTY_SENTENCE = "Nothing was removed by a negative keyword, and no gate raised an error."
_KEYWORD_GATE = "negative_keywords"
_SELLER_GATE = "banned_seller"

_STYLE = """
body { font-family: sans-serif; margin: 1rem; }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 1rem; }
.card { border: 1px solid #ccc; border-radius: 6px; padding: 0.5rem; }
.card img { max-width: 240px; height: auto; display: block; }
.reason { font-weight: bold; }
"""


def _escape(value) -> str:
    # Every scraped or configured value goes through this, in text and in attributes alike.
    return html.escape(str(value), quote=True)


def _usable_url(url) -> bool:
    """Only absolute http and https URLs may become a link or an image (no javascript:, data:, or relative paths)."""
    if not isinstance(url, str):
        return False
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return parts.scheme.lower() in ("http", "https") and bool(parts.netloc)


def _card(listing, reason: str, gate_name: str | None = None) -> str:
    parts = [f'<article class="card" data-auction-id="{_escape(listing.auction_id)}">']
    if _usable_url(listing.image_url):
        parts.append(f'<img src="{_escape(listing.image_url)}" alt="Listing photo" loading="lazy">')
    else:
        parts.append('<p class="no-photo">No photo</p>')
    if gate_name is not None:
        parts.append(f'<p class="gate">Gate: {_escape(gate_name)}</p>')
    parts.append(f'<p class="reason">{_escape(reason)}</p>')
    parts.append(f'<p class="title" lang="ja">{_escape(listing.title)}</p>')
    if _usable_url(listing.url):
        parts.append(
            f'<a href="{_escape(listing.url)}" target="_blank" rel="noopener noreferrer">'
            f"Open listing {_escape(listing.auction_id)}</a>"
        )
    else:
        parts.append('<p class="no-link">No valid link</p>')
    parts.append("</article>")
    return "\n".join(parts)


def _section(title: str, cards: list[str], empty_line: str) -> str:
    heading = f"<h2>{title} ({len(cards)})</h2>\n"
    if not cards:
        # outside the grid, whose narrow columns would wrap the sentence
        return f"{heading}<p>{empty_line}</p>"
    body = "\n".join(cards)
    return f"{heading}<div class=\"grid\">\n{body}\n</div>"


def render_review_page(stage: SharedStage, *, yahoo_brand_id: str, started_at: datetime) -> str:
    """A pure function of the stage it is given: it makes no request."""
    keyword_cards = []
    seller_cards = []
    error_cards = []
    for verdict in stage.verdicts:
        for result in verdict.results:
            if result.gate == _KEYWORD_GATE and not result.passed and not result.error:
                keyword_cards.append(_card(verdict.listing, result.reason))
            if result.gate == _SELLER_GATE and not result.passed and not result.error:
                seller_cards.append(_card(verdict.listing, result.reason))
            if result.error:
                error_cards.append(_card(verdict.listing, result.reason, gate_name=result.gate))

    heading = f"RainCheck review: brand {_escape(yahoo_brand_id)}"
    started = started_at.astimezone(timezone.utc).isoformat()
    sections = [
        _section("Removed by a negative keyword", keyword_cards, "No listing was removed by a negative keyword."),
        _section("Removed by seller", seller_cards, "No listing was removed by its seller."),
        _section("Gate errors", error_cards, "No gate raised an error."),
    ]
    lines = [
        "<!DOCTYPE html>",
        '<html lang="ja">',
        "<head>",
        '<meta charset="utf-8">',
        # Defense in depth: the page has no script, and this also stops any from being added by accident.
        "<meta http-equiv=\"Content-Security-Policy\" "
        "content=\"default-src 'none'; img-src http: https:; style-src 'unsafe-inline'\">",
        f"<title>{heading}</title>",
        f"<style>{_STYLE}</style>",
        "</head>",
        "<body>",
        f"<h1>{heading}</h1>",
        f"<p>started_at: {_escape(started)}</p>",
    ]
    if not keyword_cards and not seller_cards and not error_cards:
        lines.append(f"<p>{_EMPTY_SENTENCE}</p>")
    lines.extend(sections)
    lines.extend(["</body>", "</html>", ""])
    return "\n".join(lines)


def write_review_page(page_html: str, *, yahoo_brand_id: str, started_at: datetime) -> Path:
    """Write the page into REVIEW_DIR and return its path; an OSError is the caller's to handle."""
    folder = Path(REVIEW_DIR)
    folder.mkdir(parents=True, exist_ok=True)
    stamp = started_at.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    path = folder / f"{stamp}-{yahoo_brand_id}.html"
    # Exclusive-create mode ("x") never overwrites an earlier page; it raises FileExistsError instead.
    with open(path, "x", encoding="utf-8") as handle:
        handle.write(page_html)
    return path
