"""Shared helpers for the RC-24c1 (bids email) tests.

Interface assumptions the spec leaves open (docs/specs/RC-24c1-bids-email.md), kept in one place:

- `watch.bids_email.PageSummary` is a frozen dataclass built with these keyword arguments:
  `listings_read`, `zero_bid_count`, `with_bids_count`, `womens_removed`, `keyword_removed`,
  `gate_error_count`, `passed_count`, `already_emailed_count`, `invalid_count`, `page_cap_reached`.
  Only `invalid_count` and `page_cap_reached` are named by the spec; the others are the footer's numbers.
- `build_bids_email(listings, photos, summary, ...)` gets Listing objects, and `photos` is a dict from
  auction ID to an object with a `cid` (a listing_images.PreparedImage here); a listing without a photo
  has no key.
- `nag_subject` is the already-formatted short nag, for example `REVIEW PAGE MISSING SINCE 2026-11-30`.
- `src/watch_run.py` calls `send_email(subject, html, text, inline_images=...)` and
  `prepare_listing_image(listing_url, image_url)`; the tests patch the name on `sendemail` or
  `listing_images` and also on `watch_run` when it holds its own reference.
- The run date in the subject comes from the same clock seam as the rest of the run
  (`watch_run._utc_now`), so tests accept the UTC date or the next day (any local zone).
"""
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

from rc24_pages import make_page, make_record

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_V6_PATH = ROOT / "tests" / "fixtures" / "db" / "schema_v6.sql"
AUCTION = "https://auctions.yahoo.co.jp/jp/auction/"
BRAND = "103538"
ARGV = ["--yahoo-brand-id", BRAND]
EMAIL_ARGV = ARGV + ["--email"]
NOW = datetime(2026, 11, 28, 13, 0, 0, tzinfo=timezone.utc)
RUN_DATES = ("2026-11-28", "2026-11-29")
WOMENS_CATEGORY = 2084199089
END_TIME = "2026-12-22T22:10:00+09:00"
# RC-30c: the committed config bans sellers, which also removes a listing whose seller is unknown
SELLER = {"userId": "MadeUpSellerForTheseTests123"}

# The six survivors of 2026-12-21 (spec table) and the two removed as women's, in page order by bids.
SURVIVORS = (
    ("t1255454907", 16, 30500),
    ("g1257010302", 5, 23000),
    ("k1256981338", 5, 36000),
    ("u1256991502", 3, 51000),
    ("w1249215095", 3, 1200),
    ("m1257130118", 2, 23),
)
WOMENS = (("o1256627165", 6, 18000), ("p1257086841", 2, 9000))
SURVIVOR_IDS = [row[0] for row in SURVIVORS]
FOOTER_LINES = (
    "Yahoo page: 100 listings read, 92 with no bids, 8 with bids.",
    "Removed: 2 women's, 0 negative keyword, 0 gate errors.",
    "Passed: 6, of which 0 were emailed before.",
)


def with_bids_record(auction_id, bids, price, *, womens=False, title=None, end_time=END_TIME, **overrides):
    record = make_record(
        auctionId=auction_id,
        title=title or f"Rick Owens test {auction_id}",
        price=price,
        bidCount=bids,
        endTime=end_time,
        imageUrl=f"https://img.example.test/{auction_id}.jpg",
    )
    if womens:
        record["categoryPath"] = [{"id": WOMENS_CATEGORY, "name": "Womens"}]
        record["category"] = {"id": WOMENS_CATEGORY, "name": "Womens"}
    record.update(overrides)
    return record


def page_html(survivors=SURVIVORS, womens=WOMENS, total=100):
    """A most-bid page: survivors and women's listings sorted by bids, padded with zero-bid listings to `total`."""
    rows = [with_bids_record(*row, seller=SELLER) for row in survivors]
    rows += [with_bids_record(*row, womens=True, seller=SELLER) for row in womens]
    rows.sort(key=lambda record: -record["bidCount"])  # stable: keeps the given order among equal bids
    zero_bids = [
        make_record(auctionId=f"z{n:04d}", title=f"Rick Owens zero {n}", price=1000 + n, bidCount=0, seller=SELLER)
        for n in range(total - len(rows))
    ]
    return make_page(rows + zero_bids)


# ---------------------------------------------------------------- reading what a page's HTML says


class _HtmlFacts(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags = []
        self.imgs = []
        self.links = []
        self.text_parts = []
        self.lang_ja_titles = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        self.tags.append(tag)
        if tag == "img":
            self.imgs.append(attributes)
        if tag == "a" and "href" in attributes:
            self.links.append(attributes["href"])
        if attributes.get("lang") == "ja":
            self.lang_ja_titles.append(tag)

    def handle_data(self, data):
        self.text_parts.append(data)

    @property
    def text(self):
        return " ".join(" ".join(self.text_parts).split())


def html_facts(html):
    parser = _HtmlFacts()
    parser.feed(html)
    parser.close()
    return parser


# ---------------------------------------------------------------- fakes for the two external boundaries


@dataclass
class SentEmail:
    subject: str
    html: str
    text: str
    inline_images: tuple


@dataclass
class Sender:
    """Stands in for send_email: records every call, then returns `result` or raises it."""
    result: object = True
    calls: list = field(default_factory=list)
    on_send: object = None

    def __call__(self, subject, html_body, text_body, *, inline_images=()):
        self.calls.append(SentEmail(subject, html_body, text_body, tuple(inline_images)))
        if self.on_send is not None:
            self.on_send()
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result


@dataclass
class PhotoFactory:
    """Stands in for prepare_listing_image. `missing` ids return None, `broken` ids raise, `size` is the byte size."""
    missing: tuple = ()
    broken: tuple = ()
    size: int = 12
    calls: list = field(default_factory=list)

    def __call__(self, listing_url, image_url):
        from listing_images import PreparedImage

        self.calls.append((listing_url, image_url))
        auction_id = listing_url.rsplit("/", 1)[-1]
        if auction_id in self.broken:
            raise RuntimeError("secret-photo-detail")
        if auction_id in self.missing:
            return None
        return PreparedImage(f"photo-{auction_id}", "image/jpeg", b"x" * self.size)


def patch_sender(monkeypatch, sender):
    import sendemail
    import watch_run

    monkeypatch.setattr(sendemail, "send_email", sender)
    if hasattr(watch_run, "send_email"):
        monkeypatch.setattr(watch_run, "send_email", sender)
    return sender


def patch_photos(monkeypatch, factory):
    import listing_images
    import watch_run

    monkeypatch.setattr(listing_images, "prepare_listing_image", factory)
    if hasattr(watch_run, "prepare_listing_image"):
        monkeypatch.setattr(watch_run, "prepare_listing_image", factory)
    return factory


# ---------------------------------------------------------------- reading the database with plain sqlite3


def db_rows(path, sql, params=()):
    conn = sqlite3.connect(path)
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def emailed(path, brand=BRAND):
    """(auction_id, run_id) of every emailed row of one brand, sorted."""
    return db_rows(
        path,
        "SELECT auction_id, run_id FROM watch_emailed_listings WHERE yahoo_brand_id = ? ORDER BY auction_id",
        (brand,),
    )


def run_count(path):
    return db_rows(path, "SELECT COUNT(*) FROM watch_runs")[0][0]


# ---------------------------------------------------------------- a version 6 database with stored runs


def build_v6_database(path, *, with_runs=True):
    """A version 6 database from the frozen version 6 schema, stamped 6, with rows in the old tables and one stored run."""
    conn = sqlite3.connect(path)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(SCHEMA_V6_PATH.read_text(encoding="utf-8"))
        conn.execute("INSERT INTO brands (id, name, yahoo_brand_id) VALUES (1, 'Rick Owens', '103538')")
        conn.execute(
            "INSERT INTO items (id, brand_id, name, market_price_usd, search_query, manual_price_usd, active, config_source) "
            "VALUES (1, 1, 'ramones', 420.0, 'rick+owens+ramones', NULL, 1, 'catalog')"
        )
        if with_runs:
            conn.execute(
                "INSERT INTO watch_runs (id, yahoo_brand_id, config_sha256, started_at, finished_at, pages_fetched, "
                "record_count, parsed_count, invalid_count, duplicate_count, zero_bid_count, with_bids_count, "
                "survivor_count, page_cap_reached) VALUES (1,'103538',?,?,?,1,3,3,0,0,1,2,1,0)",
                ("a" * 64, "2026-11-28T13:00:00+00:00", "2026-11-28T13:00:05+00:00"),
            )
            conn.executemany(
                "INSERT INTO watch_run_listings (run_id, auction_id, title, bid_count, price_yen, leaf_category_id, image_url) "
                "VALUES (1,?,?,?,?,NULL,NULL)",
                [("a1", "Rick Owens one", 3, 1000), ("a2", "Rick Owens two", 2, 2000)],
            )
            conn.executemany(
                "INSERT INTO watch_gate_results (run_id, auction_id, gate, passed, error, reason) VALUES (1,?,?,?,0,?)",
                [("a1", "not_womens", 1, "not a women's category"), ("a2", "not_womens", 0, "women's category 1")],
            )
        conn.execute("PRAGMA user_version = 6")
        conn.commit()
    finally:
        conn.close()
    return path


# ---------------------------------------------------------------- reading one row of the email (RC-24c2b)


class _RowParser(HTMLParser):
    """The text of each table row, one line per block, so a line's inline tags do not split it."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows = []
        self._row = None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self._row = {"ids": set(), "parts": []}
            self.rows.append(self._row)
        elif self._row is not None and tag == "a":
            href = dict(attrs).get("href") or ""
            if "/jp/auction/" in href:
                self._row["ids"].add(href.rsplit("/", 1)[-1])
        if self._row is not None and tag in ("div", "p", "td", "br"):
            self._row["parts"].append("\n")

    def handle_data(self, data):
        if self._row is not None:
            self._row["parts"].append(data)

    def handle_endtag(self, tag):
        if self._row is not None and tag in ("div", "p", "td"):
            self._row["parts"].append("\n")
        elif tag == "tr":
            self._row = None


def html_rows(html):
    """Auction ID -> the lines of that listing's table row."""
    parser = _RowParser()
    parser.feed(html)
    parser.close()
    rows = {}
    for row in parser.rows:
        (auction_id,) = row["ids"]
        rows[auction_id] = [line.strip() for line in "".join(row["parts"]).split("\n") if line.strip()]
    return rows


def text_rows(text):
    """Auction ID -> the lines of that listing's block in the text body."""
    rows = {}
    for block in text.split("\n\n"):
        lines = [line.strip() for line in block.splitlines()]
        ids = [line.rsplit("/", 1)[-1] for line in lines if "/jp/auction/" in line]
        if ids:
            (auction_id,) = ids
            rows[auction_id] = lines
    return rows
