"""
The website's rules (RC-34): which rows it keeps, which box each listing gets, and the pages.

Rules only: the callers read the clock and pass in the address checks, and db.py runs the SQL.
"""

from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from datetime import datetime, timedelta
from html import escape
import hashlib
import hmac
import json
import re

from watch import hand, short_title
from watch.listing import Listing, is_rating

# A late bid can move an auction's end, so a row stays a little after it. A chosen margin, not a Yahoo rule.
EXPIRY_GRACE = timedelta(minutes=15)
# An ended auction's row waits for its page to say whether it sold (RC-35), but not for ever.
SALE_WAIT = timedelta(days=30)
# A click on a listing without an end time comes back this long after the last read that found it (RC-37c).
CLICK_WITHOUT_END = timedelta(days=7)
# No auction runs this long after it was read, so a later end time is an error and does not hold a click.
CLICK_LONGEST = timedelta(days=30)
# A normal user holds at most this many listings at a time, and reads this line when they hold them all.
CLICK_LIMIT = 3
NO_CLICKS_LINE = "0 clicks. one comes back when an auction you opened ends."
GONE_LINE = "this listing is no longer here."
# what the admin sees after a press for a request that was already decided or is too old (RC-38c)
NO_REQUEST_LINE = "this request is no longer here."
# A page that could not be used on this many nights is given up.
MAX_PAGE_TRIES = 3
AUCTION_PAGE_URL = "https://auctions.yahoo.co.jp/jp/auction/"
# A seller is looked up about once a week: half a day less, because the check does not end at the same minute each day.
SELLER_REFRESH_AFTER = timedelta(days=6, hours=12)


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
    bid_count: int | None

    def click_returns_at(self) -> datetime:
        """The rule for this row's own values, so that db.py can store it without knowing the rule."""
        end = None if self.end_time is None else datetime.fromisoformat(self.end_time)
        return click_returns_at(end, datetime.fromisoformat(self.read_at))


def click_returns_at(end_time: datetime | None, read_at: datetime) -> datetime:
    """When a click on a listing comes back (RC-37c). The one place for the rule."""
    if end_time is None:
        return read_at + CLICK_WITHOUT_END
    if end_time - read_at > CLICK_LONGEST:
        return read_at + CLICK_LONGEST
    # the moment at which the listing leaves the page: at the planned end a late bid may still extend it
    return end_time + EXPIRY_GRACE


def opening_returns_at(end_time: datetime | None, read_at: datetime, now: datetime) -> datetime | None:
    """
    When a click spent now comes back, or None when the listing has left the page.

    Nothing may have read the listing for so long that the rule's moment has passed, and such a click would
    open the listing for free. Then the rule counts from the opening instead.
    """
    returns_at = click_returns_at(end_time, read_at)
    if returns_at <= now:
        returns_at = click_returns_at(end_time, now)
    return returns_at if returns_at > now else None


@dataclass(frozen=True)
class RowChanges:
    """Rows are named by (brand ID, auction ID). Apply in this order, so a delete wins."""

    save: tuple[WebsiteRow, ...]
    missing: tuple[tuple[str, str], ...]
    delete: tuple[tuple[str, str], ...]


def next_update_at(now: datetime, *, everything_worked: bool) -> datetime:
    """When the next price update may start: we leave Yahoo alone longer after a failure."""
    return now + (timedelta(minutes=30) if everything_worked else timedelta(hours=1))


# What the top of the page says about the last failure (website_state.problem).
PROBLEM_LINES = {"all": "prices not updated", "some": "some prices not updated", "connection": "no connection"}
WAITING_LINE = "waiting for the daily check"
RUNNING_LINE = "updating prices..."
# No wait is longer than this, so a stored time further ahead comes from a wrong clock.
LONGEST_WAIT = timedelta(hours=1)


def update_may_start(state, now: datetime, *, daily_check_due: bool) -> bool:
    """
    The waiting rules, for the server and the update command alike, so that the two cannot disagree.

    state is db.get_website_state(): None before the first daily check, when nothing may start.
    """
    if state is None or daily_check_due:
        return False
    allowed_at = datetime.fromisoformat(state["next_update_at"])
    return not now < allowed_at <= now + LONGEST_WAIT


def page_line(state, *, daily_check_due: bool) -> str:
    """The line at the top of the page while no update runs; "" for none."""
    if daily_check_due:
        return WAITING_LINE
    return "" if state is None else PROBLEM_LINES.get(state["problem"], "")


def _expired(end: datetime | None, now: datetime) -> bool:
    return end is not None and now - end > EXPIRY_GRACE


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
        bid_count=listing.bid_count,
    )


def plan_changes(stored, *, reads, configured_brand_ids, now: datetime) -> RowChanges:
    """What one successful check does to the stored rows.

    stored holds (brand ID, auction ID, end time text or None, address, page_tries) for every row.
    An ended auction stays, hidden from the page, until the lookup has settled it (RC-35).
    """
    end_times, pages = {}, {}
    for brand_id, auction_id, end_time, url, page_tries in stored:
        end_times[(brand_id, auction_id)] = end_time
        pages[(brand_id, auction_id)] = (url, page_tries)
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
    # a saved row replaces the old one, so its page has not failed yet
    pages.update({(row.yahoo_brand_id, row.auction_id): (row.url, 0) for row in save})
    for key, end_time in end_times.items():
        end = None if end_time is None else datetime.fromisoformat(end_time)
        url, page_tries = pages[key]
        # a flea market page does not say how it ended, so its row does not wait
        done = _expired(end, now) and (
            not url.startswith(AUCTION_PAGE_URL) or page_tries >= MAX_PAGE_TRIES or now - end > SALE_WAIT
        )
        if done or key[0] not in configured_brand_ids:
            delete.add(key)
    return RowChanges(tuple(save), tuple(missing), tuple(sorted(delete)))


def most_wanted(listings) -> list:
    """
    Listings that are high in price and in bids first (RC-34d). listings are by ending soonest.

    Each side is a rank among the listings with a known bid count, so one huge number does not
    squash the rest. The two are multiplied, so being strong on only one side is not enough.
    """
    known = [row for row in listings if row["bid_count"] is not None]
    prices = sorted(row["price_yen"] for row in known)
    bids = sorted(row["bid_count"] for row in known)

    def rank(ordered, value):
        # 2 x lower + equal, itself included: the share of lower values with ties as half, kept whole
        return bisect_left(ordered, value) + bisect_right(ordered, value)

    # the square root of the two shares' product orders the same as this product, so equal stays equal.
    # sorted keeps equal ones by ending soonest, also with reverse
    scored = sorted(
        known, key=lambda row: rank(prices, row["price_yen"]) * rank(bids, row["bid_count"]), reverse=True
    )
    return scored + [row for row in listings if row["bid_count"] is None]


# ---- Which sellers to look up (RC-34d) -------------------------------------------------------------

def _is_linkable_id(seller_id: str | None) -> bool:
    # ASCII letters and digits only, so the ID cannot change what an address means
    return seller_id is not None and re.fullmatch(r"[A-Za-z0-9]+", seller_id) is not None


def sellers_to_read(rows, now: datetime) -> list[tuple[str, str]]:
    """
    (seller ID, address of one auction of theirs) for every seller who is due, in the order to read them.

    rows holds db.get_website_seller_rows(). The caller caps how many it reads.
    """
    latest = {}  # seller ID -> (how late the listing ends, its row)
    for row in rows:
        end = None if row["end_time"] is None else datetime.fromisoformat(row["end_time"])
        # only an auction that is open and that the latest read found; a flea market page is another kind
        if row["missing"] or (end is not None and end <= now) or not row["url"].startswith(AUCTION_PAGE_URL):
            continue
        if not _is_linkable_id(row["seller_id"]):
            continue
        # the listing that ends last is the least likely to be gone; one without an end time is used last
        key = (end is not None, 0 if end is None else end.timestamp(), row["url"])
        if row["seller_id"] not in latest or key > latest[row["seller_id"]][0]:
            latest[row["seller_id"]] = (key, row)

    due = []
    for seller_id, (key, row) in latest.items():
        read_at = None if row["read_at"] is None else datetime.fromisoformat(row["read_at"])
        if read_at is None:
            # among new sellers, latest ending first, because those pages are the least likely to be gone
            due.append(((0, -key[1], seller_id), seller_id, row["url"]))
        elif now - read_at >= SELLER_REFRESH_AFTER:
            due.append(((1, read_at.timestamp(), seller_id), seller_id, row["url"]))
    return [(seller_id, url) for _, seller_id, url in sorted(due)]


# ---- Which auction pages to open (RC-34e, RC-35) ---------------------------------------------------


def _shown_rows(stored) -> dict:
    """auction ID -> its one row: a brand that found it beats one that did not, then the later read wins."""
    ordered = sorted(stored, key=lambda row: (not row["missing"], datetime.fromisoformat(row["read_at"])))
    return {row["auction_id"]: row for row in ordered}


def _rows_with_brands(listing_rows, brands):
    """(row, brand config) for each listing that the page shows with a title and a size."""
    brands_by_id = {brand.yahoo_brand_id: brand for brand in brands.values()}
    for row in _shown_rows(listing_rows).values():
        if brand := brands_by_id.get(row["yahoo_brand_id"]):
            yield row, brand


def title_facts(listing_rows, brands) -> tuple[set[str], set[str]]:
    """
    The auction IDs of the bags, and of the listings that may be shoes, as the titles say.

    The page's size rules need both: a bag's measurements are its size, and only a shoe's size is in centimeters.
    """
    bags, shoes = set(), set()
    for row, brand in _rows_with_brands(listing_rows, brands):
        try:
            if short_title.is_bag(row["title"], brand):
                bags.add(row["auction_id"])
            if short_title.may_be_shoes(row["title"], brand):
                shoes.add(row["auction_id"])
        except Exception:
            pass  # one strange title must not end the lookup; it is read as neither
    return bags, shoes


def _needs_a_size(listing_rows, now: datetime, brands) -> list:
    """Open listings whose title gives no size and whose page was not read yet, the one ending soonest first."""
    needing = []
    for row, brand in _rows_with_brands(listing_rows, brands):
        end = None if row["end_time"] is None else datetime.fromisoformat(row["end_time"])
        if row["missing"] or (end is not None and end <= now) or not row["url"].startswith(AUCTION_PAGE_URL):
            continue
        if row["size_read_at"] is not None:
            continue
        try:
            if short_title.title_size(row["title"], brand) is not None:
                continue
        except Exception:
            continue  # the page shows no size line for such a title, so there is nothing to look up
        # no end time sorts last
        needing.append(((end is None, 0 if end is None else end.timestamp(), row["auction_id"]), row))
    return [row for _, row in sorted(needing, key=lambda entry: entry[0])]


def sale_outcome(sale) -> str:
    """How an auction ended, from yahoo_source.SaleFacts: "open", "sold", or "not_sold". The one place for it."""
    if sale.is_open:
        return "open"
    return "sold" if sale.has_buyer else "not_sold"


def sold_candidates(listing_rows, brands) -> dict:
    """auction ID -> (the row the page shows, its brand) for each listing that can be stored as sold."""
    return {row["auction_id"]: (row, brand) for row, brand in _rows_with_brands(listing_rows, brands)}


def _sale_pages(listing_rows, now: datetime, brands) -> tuple[list, list, list]:
    """
    The rows whose pages are read to learn of a sale: uncertain, ended, and failed on an earlier night.

    A listing whose brand has left the config is not one, because its rows leave at the next save anyway.
    """
    uncertain, ended, failed = [], [], []
    for row, _ in sold_candidates(listing_rows, brands).values():
        if row["page_tries"] >= MAX_PAGE_TRIES or not row["url"].startswith(AUCTION_PAGE_URL):
            continue
        end = None if row["end_time"] is None else datetime.fromisoformat(row["end_time"])
        # ended from the moment the page hides it, so that a late extension is not read too early
        over = _expired(end, now)
        if not (over or (row["missing"] and (end is None or end > now))):
            continue
        # no end time sorts last
        entry = ((end is None, 0 if end is None else end.timestamp(), row["auction_id"]), row)
        (failed if row["page_tries"] else ended if over else uncertain).append(entry)
    return tuple([row for _, row in sorted(group, key=lambda entry: entry[0])] for group in (uncertain, ended, failed))


def sales_to_check(listing_rows, now: datetime, brands) -> set[str]:
    """The auctions whose page must say how they stand; without that, the page counts as unusable."""
    return {row["auction_id"] for group in _sale_pages(listing_rows, now, brands) for row in group}


def pages_to_read(listing_rows, seller_rows, now: datetime, *, brands) -> list[tuple[str, str, str | None]]:
    """
    (address, auction ID, seller ID or None) of every auction page of one night, in order.

    Uncertain listings come first, because they are on the page now and may be wrong.
    Then sizes, which are of no use after a listing ends, then ended listings, whose closed page stays for long.
    Then the due sellers that none of these cover, because a name can come a day later.
    Pages that failed before come last: three unusable ones in a row end a night, so at the front
    they could end every night. listing_rows holds db.get_website_rows(), and seller_rows
    db.get_website_seller_rows(). The caller caps how many it reads.
    """
    def page(row):
        return row["url"], row["auction_id"], row["seller_id"] if _is_linkable_id(row["seller_id"]) else None

    uncertain, ended, failed = _sale_pages(listing_rows, now, brands)
    pages = [page(row) for row in uncertain + _needs_a_size(listing_rows, now, brands) + ended]
    covered = {seller_id for _, _, seller_id in pages}
    auction_ids = {row["url"]: row["auction_id"] for row in listing_rows}
    pages += [
        (url, auction_ids[url], seller_id)
        for seller_id, url in sellers_to_read(seller_rows, now)
        if seller_id not in covered
    ]
    return pages + [page(row) for row in failed]


# ---- The page (RC-34b) -----------------------------------------------------------------------------

SELLER_URL = "https://auctions.yahoo.co.jp/seller/"
FLEA_MARKET_URL = "https://paypayfleamarket.yahoo.co.jp/"

# The look Nick approved in the mockup. A missing photo's words get their own size, because .frame has 0.
# The text is in Supreme's font, at 12px because its letters are wide; only the countdown keeps Yahoo's look.
# A title takes at most 4 lines, and a long word breaks instead of touching the next column (RC-34e).
# A photo without a safe address is an <a> without href, which must not look like a link.
# A normal user's photo and seller are buttons (.go), which look like the links that the admin has (RC-37c).
# The login page (RC-37a) has its two fields in the middle row of three, so that they are exactly in the center.
# Its button is see-through until the Tab key reaches it: a form of two fields needs one for Enter to submit.
# Its two links stand beside each other in a <div>, and `forgot password` is hidden until a login was refused,
# so no rule may give a link a `display`, which would show it.
# The pages of a code by email (.ask) have the same fields, and buttons that show, like `log out` (RC-38).
# On the admin's page of requests the list moves up after a press, so for a moment no button there takes the
# pointer: otherwise the second click of a double click would decide about the next person (RC-38c).
# Every visible word is lowercase (D124). The style does it, so stored words and hover titles stay as they are;
# a menu does not inherit it. The first line has the order menu at its left end and the other page's link at its right.
STYLE = """
body{font:12px/1.5 "Courier New",Courier,"Hiragino Kaku Gothic ProN","Hiragino Sans",Meiryo,monospace;color:#2f2c2b;text-transform:lowercase;max-width:920px;margin:8px auto;padding:0 8px;display:grid;grid-template-columns:repeat(auto-fill,122px);justify-content:center;gap:24px 11px}
body>p{grid-column:1/-1}
header{grid-column:1/-1;display:flex;justify-content:center;align-items:flex-start;gap:16px;margin-top:8px}
header img{display:block;max-width:none;max-height:none}
.photo{margin-bottom:8px;display:flex;height:122px;align-items:center;justify-content:center}
.frame{position:relative;display:block;font-size:0}
img{max-width:122px;max-height:122px}
.none{display:flex;width:122px;height:122px;align-items:center;justify-content:center;text-align:center;font-size:12px}
.new{position:absolute;top:0;right:0;padding:2.5px 4px;background:#fff;color:#ccc;border-left:1px solid #e0e0e0;border-bottom:1px solid #e0e0e0;font:13px/1.2 "Courier New",Courier,monospace}
.uncertain{background:#e9173d;color:#fff;border:0}
.sold{background:#2f2c2b;color:#fff;border:0}
.top{display:flex;justify-content:space-between;align-items:baseline}
.choices,.requests{margin-top:-20px}
.choices>*{display:inline-block;margin-right:7px}
#update{grid-column:1/-1}
#update[hidden]{display:none}
progress{display:block;width:240px;height:8px;margin-top:4px;accent-color:#e9173d}
progress[hidden]{display:none}
p{margin:4px 0}
.title{display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:4;overflow:hidden;overflow-wrap:anywhere;line-height:1.35}
a{color:#0f55e8;text-decoration:none}
a:hover{text-decoration:underline}
a:not([href]){color:inherit;text-decoration:none}
.price{font-size:18px;font-weight:bold;line-height:1.3}
.time{display:flex;align-items:center;gap:4px}
.time svg{flex:none;color:#6c6a69}
.left{color:#e9173d;font:14px/1.5 "Hiragino Kaku Gothic ProN","Hiragino Sans",Meiryo,sans-serif;font-variant-numeric:tabular-nums}
.seller span{display:block;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
select{font:inherit;color:inherit;text-transform:lowercase;margin-left:6px;padding:3px 26px 3px 8px;border:1px solid #ccc;border-radius:3px;appearance:none;background:linear-gradient(45deg,transparent 50%,#6c6a69 50%) right 13px center/5px 5px no-repeat,linear-gradient(135deg,#6c6a69 50%,transparent 50%) right 8px center/5px 5px no-repeat #fff}
#login{grid-column:1/-1;display:grid;grid-template-rows:1fr auto 1fr;justify-items:center;height:calc(100vh - 16px)}
#login section{display:flex;flex-direction:column;align-items:center;gap:8px}
#login section:first-child{grid-row:2}
#login section:last-child{grid-row:3;align-self:start;margin-top:8px}
#login div{display:flex;gap:16px}
#login input,.ask input{font:inherit;color:inherit;width:200px;padding:3px 8px;border:1px solid #ccc;border-radius:3px}
#login button{font:inherit;color:inherit;padding:3px 8px;border:1px solid #ccc;border-radius:3px;background:#fff;opacity:0}
#login button:focus-visible{opacity:1}
.out{grid-column:1/-1}
.out button,.ask button,.request button{font:inherit;color:#0f55e8;padding:0;border:0;background:none;cursor:pointer}
.ask{grid-column:1/-1;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:8px;min-height:calc(100vh - 16px);text-align:center}
#login.leaving{opacity:0;transition:opacity .6s linear}
.waiting body{visibility:hidden;opacity:0}
.appear body{animation:appear 1.2s linear}
@keyframes appear{from{opacity:0}}
.go{font:inherit;color:#0f55e8;text-transform:lowercase;text-align:left;padding:0;border:0;background:none;cursor:pointer}
.go:hover{text-decoration:underline}
button.photo{width:100%}
.seller .go{display:block;width:100%}
.end{text-align:right}
.request{grid-column:1/-1;overflow-wrap:anywhere}
.request button+button{margin-left:64px}
.request button{animation:rest .8s}
@keyframes rest{from,to{pointer-events:none}}
""" + hand.STYLE

# A photo that does not load says so. Both pages use this; the sold page has it as a script of its own.
PHOTO_SCRIPT = """
function noPhoto(img) {
  // the browser puts the words of a missing header picture in its place
  if (img.closest("header")) return;
  const words = document.createElement("span");
  words.className = "none";
  words.textContent = "Photo unavailable";
  img.replaceWith(words);
}
// an image's error event does not bubble, so listen on the way down; some may have failed already
document.addEventListener("error", e => { if (e.target.localName === "img") noPhoto(e.target); }, true);
for (const img of document.querySelectorAll("img")) if (img.complete && !img.naturalWidth) noPhoto(img);
"""

# The countdown follows the browser's clock. 900000 ms is EXPIRY_GRACE: a late bid can move the end.
SCRIPT = """
const box = document.getElementById("update");
const label = box.querySelector("label");
const bar = box.querySelector("progress");
const menu = document.querySelector("select");
const menuLine = menu.closest("p");
// a line that only some pages have, or null. a price update brings only listings, so it has to stay
const requestsLine = document.querySelector(".requests");
// for each choice of the menu, the number on a listing to sort by, and which way
const ORDERS = {
  wanted: ["wanted", 1], ending: ["ending", 1], highest: ["price", -1], lowest: ["price", 1],
  most: ["bids", -1], fewest: ["bids", 1],
};
function arrange() {
  const [name, way] = ORDERS[menu.value];
  // unknown bids go last either way; equal listings stay by ending soonest
  const key = listing => name in listing.dataset ? way * listing.dataset[name] : Number.MAX_VALUE;
  const listings = [...document.querySelectorAll("div")];
  listings.sort((a, b) => key(a) - key(b) || a.dataset.ending - b.dataset.ending);
  // before `log out`, which never moves, so this works whatever order they are in now.
  // a page without it, because the database could not be read, has no listings and only its script
  (document.querySelector(".out") || document.querySelector("body script")).before(...listings);
}
// the browser may block its storage; the menu then works, and a reload starts with Ending soonest
let stored = null;
try { stored = localStorage.getItem("raincheck-order"); } catch (error) {}
menu.value = stored;
// an unknown value leaves nothing chosen
if (!menu.value) menu.value = "ending";
arrange();
// only moves what is on the page, so it asks the server, and Yahoo, for nothing
menu.addEventListener("change", () => {
  try { localStorage.setItem("raincheck-order", menu.value); } catch (error) {}
  arrange();
  scrollTo(0, 0);
});
const two = n => String(n).padStart(2, "0");
const NO_CLICKS_LINE = """ + json.dumps(NO_CLICKS_LINE) + """;
""" + PHOTO_SCRIPT + """function tick() {
  for (const left of document.querySelectorAll(".left")) {
    const listing = left.closest("div");
    const ms = left.dataset.end - Date.now();
    if (ms < -900000) {
      listing.remove();
      if (!document.querySelector("div")) {
        const none = document.createElement("p");
        none.textContent = "No open listings.";
        box.after(none);
      }
    } else if (ms <= 0) {
      left.textContent = "May have ended";
      // the words now say it is uncertain; a listing that is also new gets that box back
      const box = listing.querySelector(".uncertain");
      if (box && box.dataset.new) {
        box.className = box.textContent = "new";
      } else if (box) box.remove();
    } else {
      const s = Math.ceil(ms / 1000);
      const d = Math.floor(s / 86400);
      left.textContent = (d ? d + "d " : "") + two(Math.floor(s / 3600) % 24) + ":" + two(Math.floor(s / 60) % 60) + ":" + two(s % 60);
    }
  }
}
tick();
setInterval(tick, 1000);

// null when there is no answer, such as while the server restarts for new code
async function ask(path, method = "GET") {
  try {
    const answer = await fetch(path, {method});
    // the login has ended: show the login page, and never answer, so that nothing else runs meanwhile
    if (answer.status === 401) {
      location.replace("/");
      return new Promise(() => {});
    }
    if (answer.ok) return await (path === "/listings" ? answer.text() : answer.json());
  } catch (error) {}
  return null;
}
function show(state) {
  label.textContent = state.message;
  bar.max = state.total || 1;
  bar.value = state.done;
  bar.hidden = !state.running;
  box.hidden = !state.message;
}
// put the new listings in without a reload, and keep the one at the top of the window where it is
function replaceListings(html, state) {
  // the admin's photo is a link, and a normal user's a button with the listing's reference
  const address = listing => {
    const photo = listing.querySelector(".photo");
    return photo.getAttribute("href") || photo.getAttribute("value");
  };
  // a window that is not scrolled stays at the top, so new listings that end soonest are in sight
  const anchors = !scrollY ? [] : [...document.querySelectorAll("div")]
    .map(listing => [address(listing), listing.getBoundingClientRect()])
    .filter(([href, place]) => href && place.bottom > 0);
  const fresh = document.createElement("template");
  fresh.innerHTML = html;
  const kept = old => old === menuLine || old === requestsLine || old === box || old.id === "hand" || old.localName === "header" || old.localName === "form" || old.localName === "script";
  for (const old of [...document.body.children]) if (!kept(old)) old.remove();
  box.after(fresh.content);
  // before the window's place is restored below, which looks at where each listing now is
  arrange();
  show(state);
  tick();
  // the first of them that is still there
  for (const [href, place] of anchors) {
    const same = [...document.querySelectorAll("div")].find(listing => address(listing) === href);
    if (same) {
      scrollBy(0, same.getBoundingClientRect().top - place.top);
      break;
    }
  }
}
async function follow(path, method) {
  let state = await ask(path, method);
  if (!state) return;
  const second = () => new Promise(done => setTimeout(done, 1000));
  const ran = state.running;
  while (state.running) {
    show(state);
    await second();
    state = await ask("/status") || state;
  }
  let listings = ran && await ask("/listings");
  // the server may be restarting for new code just now; without this, old prices would stay unnoticed
  for (let tries = 0; ran && !listings && tries < 30; tries++) {
    await second();
    listings = await ask("/listings");
  }
  if (listings) replaceListings(listings, state);
  else show(state);
  // the update may have found an auction over, so that a click came back
  // asked anew, because state can be half a minute old by now
  if (ran && openForm) refresh();
}
// only a normal user's page has this form. it asks our own server how many clicks are left and what is opened,
// which reads the database and never asks Yahoo
const openForm = document.querySelector("#open");
function reveal(state) {
  showHand(state.clicks);
  let line = document.querySelector(".noclicks");
  if (state.clicks > 0) {
    if (line) line.remove();
  } else if (!line) {
    line = document.createElement("p");
    line.className = "noclicks";
    line.textContent = NO_CLICKS_LINE;
    box.after(line);
  }
  for (const listing of document.querySelectorAll("div")) {
    const button = listing.querySelector("button");
    const opened = button && state.opened[button.getAttribute("value")];
    let mark = listing.querySelector(".opened");
    if (!opened) {
      // a name and a title that were already shown may stay until the next load
      if (mark) mark.remove();
      continue;
    }
    if (!mark) {
      mark = document.createElement("p");
      mark.className = mark.textContent = "opened";
      listing.append(mark);
    }
    // textContent and attributes only, because these are a stranger's words
    const name = listing.querySelector(".seller span");
    if (name && opened.name !== null) {
      name.textContent = opened.name;
      name.setAttribute("title", opened.name);
    }
    const title = listing.querySelector(".title");
    if (title) {
      title.setAttribute("title", opened.title);
      if (title.dataset.untitled) title.textContent = opened.title;
    }
    const photo = listing.querySelector("img");
    if (photo) photo.setAttribute("alt", opened.title);
  }
}
async function refresh() {
  const state = await ask("/status");
  // without them, another account has logged in since this page was loaded
  if (state && state.opened) reveal(state);
}
if (openForm) {
  // a second later, the new tab's request has spent the click
  openForm.addEventListener("submit", () => setTimeout(refresh, 1000));
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
  setInterval(refresh, 60000);
}
// once per load: coming back to an open tab asks for nothing
if (box.dataset.start) follow("/update", "POST");
else follow("/status", "GET");
"""

# The fades after a login (RC-37b). The login page sends its form from here, so that the fields can fade out
# before the listings page is loaded. The 600 ms are the .leaving transition of STYLE.
# Without this script the form is sent as usual and nothing fades.
LOGIN_SCRIPT = """
const form = document.querySelector("#login");
const button = form.querySelector("button");
const forgot = form.querySelector('a[href="/forgot"]');
const stillness = matchMedia("(prefers-reduced-motion: reduce)");
let waiting = false;
let stopped;
function ready() {
  waiting = button.disabled = false;
}
// offer is true when the server's page shows `forgot password`, which then stays
function refused(words, offer) {
  let line = form.querySelector("p");
  if (!line) {
    line = document.createElement("p");
    line.setAttribute("role", "alert");
    // above both links, which share one element
    forgot.parentNode.before(line);
  }
  line.textContent = words;
  if (offer) forgot.hidden = false;
  // nothing that was typed stays, as when the server sends the page again
  form.reset();
  ready();
}
form.addEventListener("submit", async event => {
  event.preventDefault();
  if (waiting) return;
  waiting = button.disabled = true;
  const giveUp = new AbortController();
  const timer = setTimeout(() => giveUp.abort(), 20000);
  try {
    const body = new URLSearchParams(new FormData(form));
    // the redirect is not followed: it only says that the login was correct
    const answer = await fetch("/login", {method: "POST", body, redirect: "manual", signal: giveUp.signal});
    if (answer.type !== "opaqueredirect") {
      // a refused login is answered by this page with its line; anything else, such as a 503, has none
      const page = new DOMParser().parseFromString(await answer.text(), "text/html");
      const line = page.querySelector("#login p");
      const link = page.querySelector('#login a[href="/forgot"]');
      refused(line ? line.textContent : "no answer. try again.", Boolean(link) && !link.hidden);
      return;
    }
  } catch (error) {
    refused("no answer. try again.");
    return;
  } finally {
    clearTimeout(timer);
  }
  // tells the listings page to fade in; a browser may block its storage
  try { sessionStorage.setItem("raincheck-login", "1"); } catch (error) {}
  if (!stillness.matches) form.classList.add("leaving");
  setTimeout(() => {
    form.reset();
    // replace, so that Back does not lead here again
    location.replace("/");
    // still here, because the loading was stopped: without this the page would stay white
    stopped = setTimeout(() => {
      try { sessionStorage.removeItem("raincheck-login"); } catch (error) {}
      form.classList.remove("leaving");
      refused("no answer. try again.");
    }, 10000);
  }, stillness.matches ? 0 : 600);
});
// a browser may bring this page back as it was left, which must not be faded out
addEventListener("pageshow", event => {
  if (!event.persisted) return;
  clearTimeout(stopped);
  form.classList.remove("leaving");
  form.reset();
  ready();
});
"""

# In the head of the listings page, so that it hides the page before anything is drawn. Only after a login.
# It has its own timer, so that an error in the main script cannot leave the screen white: it shows the page
# after at least 400 ms, once every photo in the window has loaded or failed, and at 3000 ms whatever happens.
# Both times count from when the page began to load. While hidden, nothing can be clicked or focused.
ARRIVE_SCRIPT = """
try {
  if (sessionStorage.getItem("raincheck-login")) {
    // taken away first, so that a reload shows the listings at once
    sessionStorage.removeItem("raincheck-login");
    if (!matchMedia("(prefers-reduced-motion: reduce)").matches) {
      const page = document.documentElement;
      page.classList.add("waiting");
      const onItsWay = img => !img.complete && img.getBoundingClientRect().top < innerHeight;
      const timer = setInterval(() => {
        const passed = performance.now();
        if (passed < 3000 && (passed < 400 || document.readyState === "loading" || [...document.images].some(onItsWay))) return;
        clearInterval(timer);
        page.classList.remove("waiting");
        page.classList.add("appear");
      }, 20);
    }
  }
} catch (error) {}
"""

CLOCK = (
    '<svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">'
    '<path d="M11.99 2C6.47 2 2 6.48 2 12s4.47 10 9.99 10C17.52 22 22 17.52 22 12S17.52 2 11.99 2z'
    "M12 20c-4.42 0-8-3.58-8-8s3.58-8 8-8 8 3.58 8 8-3.58 8-8 8z"
    'm.5-13H11v6l5.25 3.15.75-1.23-4.5-2.67z"/></svg>'
)


# the choices of both order menus, by the value that names the order. They are written in lowercase here too,
# because a browser may draw an open menu without the page's style
MENU_WORDS = {
    "wanted": "most wanted", "ending": "ending soonest", "highest": "highest price", "lowest": "lowest price",
    "most": "most bids", "fewest": "fewest bids",
}


# the picture in the browser tab (D137) and the drawing of the header (D140); the server sends the files
TAB_PICTURE_ADDRESS = "/tab-picture.png"
HEADER_DRAWING_ADDRESS = "/header.png"
# the drawing's file is over three times this size, so that it stays sharp on every screen. the head is the tab's picture
HEADER = (
    f'<header><img src="{HEADER_DRAWING_ADDRESS}" alt="r-c by" width="110" height="73">'
    '<a href="https://www.tiktok.com/@clonesadvice" target="_blank" rel="noopener">'
    f'<img src="{TAB_PICTURE_ADDRESS}" alt="clonesadvice on tiktok" width="52" height="52"></a></header>'
)


def _menu_line(choices: dict, chosen: str, link: str) -> str:
    """The first line of both pages: the order menu, and the link to the other page."""
    options = "".join(
        f'<option value="{value}"{" selected" if value == chosen else ""}>{words}</option>'
        for value, words in choices.items()
    )
    return f'<p class="top"><label>order <select name="order" autocomplete="off">{options}</select></label>{link}</p>'


# the script sorts by the value; "ending" is the order the listings are sent in
MENU = _menu_line(MENU_WORDS, "ending", '<a href="/sold">sold</a>')


def _document(body: str, *scripts: str, early: str = "") -> str:
    """What the pages share: the head with the one style, and the scripts at the end.

    early is a script for the head, which runs before anything is drawn.
    """
    early = f"<script>{early}</script>\n" if early else ""
    scripts = "".join(f"<script>{script}</script>\n" for script in scripts)
    return (
        '<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width">\n<title>RainCheck</title>\n'
        f'<link rel="icon" type="image/png" href="{TAB_PICTURE_ADDRESS}">\n'
        f"<style>{STYLE}</style>\n{early}</head>\n<body>\n{body}\n{scripts}</body>\n</html>\n"
    )


# a button in a form, because no GET changes anything here. it stands below the last listing, at the left
LOG_OUT = '<form class="out" method="post" action="/logout"><button>log out</button></form>'


def _said(line: str) -> str:
    """The one line under the fields that says why something was refused."""
    return f'<p role="alert">{escape(line)}</p>' if line else ""


def login_html(line: str = "", *, offer_reset: bool = False) -> str:
    """The login page (RC-37a): two fields, and after a refused login one line. Its script fades them out.

    `create account` always shows (RC-38d). offer_reset shows `forgot password` (RC-38b) beside it. That is for
    a refused login, which every address gets alike.
    It never holds anything that was typed, or anything about listings or accounts.
    """
    said = _said(line)
    # in no <p>, because the script reads the first one as the line
    links = (
        '<div><a href="/create">create account</a>'
        f'<a href="/forgot"{"" if offer_reset else " hidden"}>forgot password</a></div>'
    )
    return _document(
        '<form id="login" method="post" action="/login">\n'
        '<section>\n'
        '<input name="email" type="text" inputmode="email" autocapitalize="off" autocomplete="username" '
        'aria-label="email" placeholder="email">\n'
        '<input name="password" type="password" autocomplete="current-password" '
        'aria-label="password" placeholder="password">\n'
        '</section>\n'
        # the line and the links come before the see-through button, so that they stand right under the fields
        f'<section>{said}{links}<button>log in</button></section>\n'
        '</form>',
        LOGIN_SCRIPT,
    )


# ---- A code by email (RC-38) -----------------------------------------------------------------------
#
# No script, so these pages work the same with and without JavaScript. They never hold anything that was typed.


def ask_html(page: str, line: str = "") -> str:
    """The page that asks for a code. page is its own address, which its form posts to."""
    return _document(
        f'<form class="ask" method="post" action="{page}">\n'
        '<input name="email" type="text" inputmode="email" autocapitalize="off" autocomplete="username" '
        'aria-label="email" placeholder="email">\n'
        f'{_said(line)}<button>send code</button>\n'
        '<a href="/">log in</a>\n'
        '</form>'
    )


def code_html(page: str, button: str, line: str = "") -> str:
    """The page that takes the code and the password, after the page that asked, at {page}/code."""
    return _document(
        f'<form class="ask" method="post" action="{page}/code">\n'
        '<p>look in your email for a code. it works for 15 minutes.</p>\n'
        '<input name="code" type="text" inputmode="numeric" autocomplete="one-time-code" '
        'aria-label="code" placeholder="code">\n'
        '<input name="password" type="password" autocomplete="new-password" '
        'aria-label="password" placeholder="password">\n'
        '<input name="password_again" type="password" autocomplete="new-password" '
        'aria-label="password again" placeholder="password again">\n'
        f'{_said(line)}<button>{button}</button>\n'
        f'<p>no email? look in spam, or <a href="{page}">ask for a new code</a></p>\n'
        '</form>'
    )


def account_asked_html() -> str:
    """The last page of `create account`: the request waits for the admin."""
    return _document(
        '<div class="ask">\n'
        '<p>your request is waiting for approval. you get an email with the answer.</p>\n'
        '<a href="/">log in</a>\n'
        '</div>'
    )


# ---- What a normal user is shown (RC-37c) ----------------------------------------------------------
#
# Their page holds no address of a listing or seller and no ID, and no full name or title before they open the
# listing. What they may not see never leaves the server, so it is decided here, where a row becomes HTML.


@dataclass(frozen=True)
class Viewer:
    """A normal user. The admin is None everywhere below, and sees everything."""

    link_key: bytes
    opened: frozenset[str]  # the auction IDs of the clicks they hold

    @property
    def clicks_left(self) -> int:
        # never negative: a late extension can hold a click again, and so make 4
        return max(0, CLICK_LIMIT - len(self.opened))


def reference(link_key: bytes, auction_id: str) -> str:
    """
    What stands for an auction ID on a normal user's page. A plain hash would not do, because auction IDs
    are short enough to try them all.
    """
    return hmac.new(link_key, auction_id.encode("utf-8"), hashlib.sha256).hexdigest()[:32]


def _sees_all(row, viewer: Viewer | None) -> bool:
    return viewer is None or row["auction_id"] in viewer.opened


def _shown_name(row, viewer: Viewer | None) -> str:
    # always 8 asterisks, so that the length of a name is not given away
    return row["seller_name"] if _sees_all(row, viewer) else row["seller_name"][:3] + "*" * 8


def seller_address(row) -> str | None:
    """The seller's page on Yahoo, or None for a seller who is not a link."""
    seller_id = row["seller_id"]
    if not _is_linkable_id(seller_id) or row["url"].startswith(FLEA_MARKET_URL):
        return None
    return SELLER_URL + seller_id


def _page_rows(stored, now: datetime) -> list:
    """(end or None, row) of every listing that the page shows, the one ending soonest first."""
    shown = []
    for row in _shown_rows(stored).values():
        end = None if row["end_time"] is None else datetime.fromisoformat(row["end_time"])
        if not _expired(end, now):
            # no end time sorts last
            shown.append(((end is None, 0 if end is None else end.timestamp(), row["auction_id"]), end, row))
    shown.sort(key=lambda entry: entry[0])
    return [(end, row) for _, end, row in shown]


def find_listing(stored, *, now: datetime, link_key: bytes, wanted: str):
    """(end or None, row) of the listing on the page that this reference stands for, or None."""
    for end, row in _page_rows(stored, now):
        # compare_digest takes the same time wherever the first difference is. bytes, because it
        # refuses a str that is not ASCII
        if hmac.compare_digest(reference(link_key, row["auction_id"]).encode(), wanted.encode("utf-8")):
            return end, row
    return None


def opened_details(stored, *, now: datetime, viewer: Viewer) -> dict:
    """reference -> the full name and title of each listing on the page that the user has opened."""
    return {
        reference(viewer.link_key, row["auction_id"]): {
            "name": None if seller_address(row) is None or row["seller_name"] is None else _shown_name(row, viewer),
            "title": row["title"],
        }
        for _, row in _page_rows(stored, now)
        if row["auction_id"] in viewer.opened
    }


def _button(what: str, row, viewer: Viewer, content: str, css_class: str = "go") -> str:
    """A button of the one hidden form of /open: it says what to open, and of which listing."""
    value = reference(viewer.link_key, row["auction_id"])
    return f'<button class="{css_class}" form="open" name="{what}" value="{value}">{content}</button>'


# hidden, because the buttons belong to it from where they stand. the new tab gets no access to ours
OPEN_FORM = '<form id="open" method="post" action="/open" target="_blank" rel="noopener" hidden></form>'


def refusal_html(line: str, address: str = "/", words: str = "open") -> str:
    """One line with a way back: to the listings, or from a request that is gone to the others."""
    return _document(f'<p>{escape(line)}</p>\n<p><a href="{address}">{words}</a></p>')


# ---- The admin's page of requests (RC-38c) ----------------------------------------------------------
#
# A page of its own, so that an approval does not stand beside photos that are clicked all day. No script.


def requests_html(waiting) -> str:
    """
    The requests that wait, in the order of db.get_website_requests(). The address is a stranger's text, so
    it is escaped. Each button sends its request's reference.
    """
    requests = []
    for request in waiting:
        # this Mac's own date, like the other dates on the website
        asked = datetime.fromisoformat(request["asked_at"]).astimezone()
        key = escape(request["request_key"])
        requests.append(
            '<form class="request" method="post" action="/requests">\n'
            f'<p>{escape(request["email"])}</p>\n'
            f"<p>asked {asked:%Y-%m-%d}</p>\n"
            f'<p><button name="approve" value="{key}">approve</button>'
            f'<button name="decline" value="{key}">decline</button></p>\n'
            "</form>"
        )
    content = "\n".join(requests) or "<p>nobody is waiting.</p>"
    return _document(f'<p class="end"><a href="/">open</a></p>\n{content}')


def page_html(
    content: str, *, start_update: bool, log_out: bool = True, viewer: Viewer | None = None, waiting: int = 0
) -> str:
    """The whole page around the listings, or around one line that replaces them.

    With start_update, loading it asks for a price update; otherwise only for the line at the top.
    log_out is False when it is not known who asks, because the database cannot be read.
    A normal user's page also has the form that its buttons send, and the hand with their clicks left.
    waiting is how many requests for an account the admin has to answer; 0 for everybody else (RC-38c).
    """
    start = ' data-start="1"' if start_update else ""
    # hidden until the script has something to say
    update = (
        f'<section id="update" hidden{start}><label for="bar"></label>'
        '<progress id="bar" value="0" max="1" hidden></progress></section>'
    )
    if log_out:
        content = f"{content}\n{LOG_OUT}"
    scripts = [SCRIPT]
    if viewer is not None:
        update = f"{OPEN_FORM}\n{update}"
        content = f"{hand.html(viewer.clicks_left)}\n{content}"
        # first, because the main script uses showHand
        scripts.insert(0, hand.SCRIPT)
    menu = MENU
    if waiting:
        menu += f'\n<p class="requests"><a href="/requests">{waiting} request{"" if waiting == 1 else "s"}</a></p>'
    return _document(f"{HEADER}\n{menu}\n{update}\n{content}", *scripts, early=ARRIVE_SCRIPT)


def listings_html(stored, *, now: datetime, brands, safe_listing_url, safe_image_url, viewer=None) -> str:
    """
    Every open listing, the one ending soonest first. Each carries its numbers for the other orders.

    stored holds the rows of db.get_website_rows, and brands the watch config's brands; a row of a brand
    that is not in them shows no title and size. The two checks return a safe address or None.
    Without a viewer it is the admin's page.
    """
    shown = _page_rows(stored, now)

    # worked out here rather than in the browser, where the rule would be harder to test
    wanted = {row["auction_id"]: place for place, row in enumerate(most_wanted([row for _, row in shown]))}
    brands_by_id = {brand.yahoo_brand_id: brand for brand in brands.values()}
    listings = "\n".join(
        _listing_html(
            row, end, now, safe_listing_url, safe_image_url, ending=place, wanted=wanted[row["auction_id"]],
            title=_title_and_size(row, brands_by_id.get(row["yahoo_brand_id"]), brands.values()), viewer=viewer,
        )
        for place, (end, row) in enumerate(shown)
    ) or "<p>No open listings.</p>"
    if viewer is not None and not viewer.clicks_left:
        return f'<p class="noclicks">{NO_CLICKS_LINE}</p>\n{listings}'
    return listings


def _link(url: str | None, content: str, css_class: str = "") -> str:
    attributes = f' class="{css_class}"' if css_class else ""
    if url is not None:
        attributes += f' href="{escape(url)}" target="_blank" rel="noopener"'
    return f"<a{attributes}>{content}</a>"


def _box(row, end: datetime | None, now: datetime) -> str:
    # the first check's listings would all be new, so it gives no labels
    new = row["added_day"] == row["check_day"] and row["check_day"] != row["first_check_day"]
    if row["missing"] and (end is None or end > now):
        then_new = ' data-new="1"' if new else ""
        return f'<span class="new uncertain"{then_new}>uncertain</span>'
    return '<span class="new">new</span>' if new else ""


def _seller_html(row, viewer: Viewer | None) -> str:
    """The seller's paragraph: two lines once the username is known (RC-34d), otherwise one."""
    rating = row["seller_rating"] if row["seller_rating"] and is_rating(row["seller_rating"]) else None
    address = seller_address(row)

    def opens(content):
        # the admin has a link; a normal user a button, without the address
        return _link(address, content) if viewer is None else _button("seller", row, viewer, content)

    if address is not None and row["seller_name"] is not None:
        name = escape(_shown_name(row, viewer))
        numbers = f"({row['review_count']:,})" + (f" {escape(rating)}" if rating else "")
        # a span, not a div, because the script treats every div as a listing. title shows a cut name in full
        content = f'<span title="{name}">{name}</span>{numbers}'
        return f'<p class="seller">{opens(content)}</p>'
    words = f"Seller {rating}" if rating else "Seller"
    if address is not None:
        return f"<p>{opens(escape(words))}</p>"
    return f"<p>{escape(words) if rating else 'Seller unknown'}</p>"


def _bids(count: int | None) -> str:
    if count is None:
        return "Bids unavailable"  # stored before the upgrade, until a read finds it again
    return f"{count:,} bid{'' if count == 1 else 's'}"


def _title_and_size(row, brand, partners, unwatched_title: str | None = None) -> tuple[str | None, str | None]:
    """
    The short title and the size (RC-34e), worked out now so that a corrected word fixes every listing.

    Without a brand, which the config no longer has or could not be read, there are no rules for the title:
    unwatched_title stands for it with the auction page's size, and without one there is neither.
    """
    if brand is None:
        if unwatched_title is None:
            return None, None
        return unwatched_title, row["page_size"]
    try:
        title = short_title.short_title(row["title"], brand, partners)
        # the title's size is the brand's own, in the seller's words; the auction page's comes second
        size = short_title.title_size(row["title"], brand) or row["page_size"]
        if size is None and short_title.takes_a_size(row["title"], brand):
            size = "unknown"
    except Exception:
        # one strange title must not take the page down; nothing is logged, because the text is a stranger's
        title, size = brand.name, None
    return title, size


def _hover_title(row, short: str | None, viewer: Viewer | None) -> str:
    """The text over the title and the photo's alt text: the seller's own title only for who may see it."""
    return row["title"] if _sees_all(row, viewer) else short or "untitled"


def _title_lines(row, title: str | None, size: str | None, viewer: Viewer | None = None) -> str:
    # both titles are a seller's text, so both are escaped; the full one shows while the pointer is over it
    hover = escape(_hover_title(row, title, viewer))
    if title is not None:
        lines = f'<p class="title" title="{hover}">{escape(title)}</p>\n'
    elif viewer is None:
        return ""
    elif _sees_all(row, viewer):
        lines = f'<p class="title" title="{hover}">{hover}</p>\n'
    else:
        lines = '<p class="title" data-untitled="1">untitled</p>\n'
    if size is not None:
        lines += f"<p>Size {escape(size)}</p>\n"
    return lines


def _photo_link(row, url: str | None, box: str, safe_listing_url, safe_image_url, *, alt: str, viewer=None) -> str:
    """The photo with its box, which opens the auction. Both addresses are checked here."""
    image_url = safe_image_url(row["image_url"])
    if image_url is None:
        photo = '<span class="none">Photo unavailable</span>'
    else:
        photo = f'<img src="{escape(image_url)}" alt="{escape(alt)}">'
    content = f'<span class="frame">{photo}{box}</span>'
    address = safe_listing_url(url)
    if viewer is not None and address is not None:
        return _button("photo", row, viewer, content, "photo go")
    return _link(address, content, "photo")


def _price(price_yen: int, hover: str = "") -> str:
    attributes = f' title="{hover}"' if hover else ""
    return f'<p class="price"{attributes}>¥{price_yen:,}</p>'


def _listing_html(
    row, end, now, safe_listing_url, safe_image_url, *, ending: int, wanted: int, title, viewer: Viewer | None
) -> str:
    short, size = title
    photo = _photo_link(
        row, row["url"], _box(row, end, now), safe_listing_url, safe_image_url,
        alt=_hover_title(row, short, viewer), viewer=viewer,
    )
    # this Mac's own time; only shown while the pointer is over the price
    read = datetime.fromisoformat(row["read_at"]).astimezone().strftime("read %Y-%m-%d %H:%M")
    if end is None:
        time_left = "<span>End time unavailable</span>"
    else:
        # the script writes the countdown from this, in milliseconds as JavaScript counts
        time_left = f'<span class="left" data-end="{int(end.timestamp() * 1000)}"></span>'
    # what the order menu sorts by; all whole numbers
    numbers = f'data-ending="{ending}" data-wanted="{wanted}" data-price="{row["price_yen"]}"'
    if row["bid_count"] is not None:
        numbers += f' data-bids="{row["bid_count"]}"'
    return (
        f"<div {numbers}>\n"
        f"{photo}\n"
        f"{_title_lines(row, short, size, viewer)}"
        f"{_price(row['price_yen'], read)}\n"
        f"<p>{_bids(row['bid_count'])}</p>\n"
        f'<p class="time">{CLOCK}{time_left}</p>\n'
        f"{_seller_html(row, viewer)}\n"
        # so that a user sees what is free to open again
        + ("<p class=\"opened\">opened</p>\n" if viewer is not None and row["auction_id"] in viewer.opened else "")
        + "</div>"
    )


# ---- The page of sold listings (RC-35b) ------------------------------------------------------------

SOLD_PER_PAGE = 100
DEFAULT_SOLD_ORDER = "recent"
# the normal page's choices, with the latest sale where "ending soonest" stands, because nothing here is ending
SOLD_MENU_WORDS = {
    "wanted": "most wanted", "recent": "recently sold", "highest": "highest price", "lowest": "lowest price",
    "most": "most bids", "fewest": "fewest bids",
}

# The server sorts, because an order covers every sale and not only the ones on the screen.
SOLD_MENU_SCRIPT = """
const menu = document.querySelector("select");
// the choice that the page was sent with, which is its order
const shown = menu.value;
menu.addEventListener("change", () => {
  // keeps the brand and starts at the first page; the default order stays out of the address
  const brand = location.search.match(/brand=[0-9]+/);
  const query = [brand && brand[0], menu.value !== "recent" && "order=" + menu.value].filter(Boolean).join("&");
  location.assign(query ? "/sold?" + query : "/sold");
});
// after going back, a browser may show this page as it was left, with the other choice still in the menu
addEventListener("pageshow", () => { menu.value = shown; });
"""
# A longer page number is only a page after the last one; this keeps it within what SQLite can skip.
PAGE_NUMBER_DIGITS = 12


def sold_address(query: str) -> tuple[str | None, str, int] | None:
    """(brand ID or None, order, page number) from the query of /sold, or None for one that is not exactly right."""
    values = {}
    for part in query.split("&") if query else ():
        # plain ASCII digits only, so int() cannot be surprised; each name once
        found = re.fullmatch(r"(brand)=([0-9]+)|(order)=([a-z]+)|(page)=([1-9][0-9]*)", part)
        if found is None:
            return None
        name, value = [group for group in found.groups() if group is not None]
        if name in values:
            return None
        values[name] = value
    order, page = values.get("order", DEFAULT_SOLD_ORDER), values.get("page", "1")
    if order not in SOLD_MENU_WORDS:
        return None
    return values.get("brand"), order, int(page) if len(page) <= PAGE_NUMBER_DIGITS else 10**PAGE_NUMBER_DIGITS


def sold_shell(content: str, order: str, *, log_out: bool = True) -> str:
    """The sold page around its content. Its scripts handle photos and the menu, and fetch nothing."""
    line = _menu_line(SOLD_MENU_WORDS, order, '<a href="/">open</a>')
    if log_out:
        content = f"{content}\n{LOG_OUT}"
    return _document(f"{HEADER}\n{line}\n{content}", PHOTO_SCRIPT, SOLD_MENU_SCRIPT)


def _sold_link(words: str, brand_id: str | None, order: str, page: int = 1) -> str:
    query = [f"brand={brand_id}"] if brand_id is not None else []
    if order != DEFAULT_SOLD_ORDER:
        query.append(f"order={order}")
    if page > 1:
        query.append(f"page={page}")
    address = "/sold" + ("?" + "&".join(query) if query else "")
    return f'<a href="{escape(address)}">{words}</a>'


def sold_page_html(
    rows, counts, *, brand_id: str | None, order: str, page: int, brands, safe_listing_url, safe_image_url
) -> str:
    """
    One page of sold listings, with the brand filter above it.

    rows and counts hold db.get_sold_page(): this page's sales, and brand ID -> (name, sales) of all of them.
    """
    every = sum(sales for _, sales in counts.values())
    choices = [(None, "All", every)]
    choices += sorted(
        ((key, name, sales) for key, (name, sales) in counts.items()), key=lambda entry: entry[1].casefold()
    )
    # plain links, so the filter needs no script and each choice can be bookmarked
    brand_filter = " ".join(
        f"<strong>{words}</strong>" if key == brand_id else _sold_link(words, key, order)
        for key, words in ((key, f"{escape(name)} ({sales:,})") for key, name, sales in choices)
    )
    content = [f'<p class="choices">{brand_filter}</p>']

    total = every if brand_id is None else counts.get(brand_id, ("", 0))[1]
    last_page = -(-total // SOLD_PER_PAGE)  # rounded up
    before = (page - 1) * SOLD_PER_PAGE
    # in an element of its own, so that it gets the same gap as the links
    line = [f"<span>{before + 1:,}-{before + len(rows):,} of {total:,}</span>"] if rows else []
    if page > 1 and last_page:
        # from a page after the last one, back to the last that has sales
        line.append(_sold_link("Newer", brand_id, order, min(page - 1, last_page)))
    if page < last_page:
        line.append(_sold_link("Older", brand_id, order, page + 1))
    if line:
        content.append(f'<p class="choices">{" ".join(line)}</p>')

    brands_by_id = {brand.yahoo_brand_id: brand for brand in brands.values()}
    content += [
        _sold_listing_html(row, brands_by_id.get(row["yahoo_brand_id"]), brands.values(), safe_listing_url, safe_image_url)
        for row in rows
    ] or ["<p>No sold listings.</p>"]
    return sold_shell("\n".join(content), order)


def _sold_listing_html(row, brand, partners, safe_listing_url, safe_image_url) -> str:
    # only the auction ID is stored; the address passes the same check as on the normal page
    url = AUCTION_PAGE_URL + row["auction_id"]
    photo = _photo_link(
        row, url, '<span class="new sold">sold</span>', safe_listing_url, safe_image_url, alt=row["title"]
    )
    # this Mac's own date, with the time while the pointer is over it. the style does not reach a hover title
    sold = datetime.fromisoformat(row["sold_at"]).astimezone()
    return (
        "<div>\n"
        f"{photo}\n"
        f"{_title_lines(row, *_title_and_size(row, brand, partners, unwatched_title=row['brand_name']))}"
        f"{_price(row['price_yen'])}\n"
        f"<p>{_bids(row['bid_count'])}</p>\n"
        f'<p title="sold {sold:%Y-%m-%d %H:%M}">Sold {sold:%Y-%m-%d}</p>\n'
        "</div>"
    )
