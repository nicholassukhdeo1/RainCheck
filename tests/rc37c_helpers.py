"""Shared helpers for the RC-37c1 tests (3 clicks), docs/specs/RC-37-login-and-clicks.md.

Names and shapes that the spec leaves open, fixed here for the implementer:

- `POST /open` takes a form with exactly one field, `photo` or `seller`, whose value is the reference.
  The reference is HMAC-SHA256(key=website_users.link_key, msg=auction ID in UTF-8), its first 32 hex digits.
- A normal user's photo button keeps the class `photo`. Each button belongs to the one form of `/open`, as its child
  or through `form="..."`. Each listing stays one `div`, with `p.price` as before.
- The line of an opened listing is an element whose whole text is `opened`, after the seller.
- `/status` for a normal user adds `clicks`, the number left, and `opened`, an object:
  {reference: {"name": the seller's full name or null, "title": the full original title}}, only for listings that
  are on the page and whose click is held. The admin's `/status` keeps its four keys.
- `db.spend_click(user_id, auction_id, now, limit, *, returns_at)`: `returns_at(end_time, read_at, now)` is called with
  aware datetimes (`end_time` may be None) for the row that the page would show, and gives the moment, or None when
  the listing has left the page, which makes the outcome "gone".
- `website.click_returns_at(end_time, read_at)`, for the saves, and `website.opening_returns_at(end_time, read_at, now)`,
  for an opening, take aware datetimes, `end_time` also None.

Every account, seller, title, and auction ID here is made up: the repository is public.
"""
import contextlib
import hashlib
import hmac
import html
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from urllib.parse import unquote

from rc34b_helpers import AUCTION, FLEA, NOW, PHOTO, SELLER_PAGE, row, store
from rc37a_helpers import add_session, execute, post, query

VISVIM = "105731"  # a brand of the real config, so its listings get a short title and a size
UNWATCHED = "999999"
NO_CLICKS_LINE = "0 clicks. one comes back when an auction you opened ends."
GONE_LINE = "this listing is no longer here."
NORMAL_EMAIL, NORMAL_TOKEN = "normal@example.com", "madeUpNormalSessionToken-0123456789_abcdefg"
SECOND_EMAIL, SECOND_TOKEN = "second@example.com", "madeUpSecondSessionToken-0123456789_abcdefg"
TWIN_TOKEN = "madeUpNormalOtherBrowserToken-0123456789_ab"
FOREVER = datetime(9999, 12, 31, tzinfo=timezone.utc)
KEYS = {NORMAL_EMAIL: bytes(range(32)), SECOND_EMAIL: bytes(range(100, 132))}


def make_user(database, email=NORMAL_EMAIL, token=NORMAL_TOKEN):
    """A normal account with one session, written straight into the database. Returns its ID."""
    execute(
        database,
        "INSERT INTO website_users (email, password_hash, is_admin, link_key, created_at) VALUES (?,?,0,?,?)",
        (email, "scrypt$made-up-nobody-logs-in-with-it", KEYS[email], "2026-11-01T00:00:00+00:00"),
    )
    add_session(database, email, token, FOREVER)
    (found,) = query(database, "SELECT id FROM website_users WHERE email = ?", (email,))
    return found["id"]


def ref(auction_id, email=NORMAL_EMAIL):
    return hmac.new(KEYS[email], auction_id.encode("utf-8"), hashlib.sha256).hexdigest()[:32]


def stamp(moment):
    """How every time of these tables is stored: UTC with whole seconds."""
    return moment.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def add_click(database, user_id, auction_id, returns_at, opened_at=NOW - timedelta(hours=1)):
    execute(
        database, "INSERT INTO website_clicks (user_id, auction_id, opened_at, returns_at) VALUES (?,?,?,?)",
        (user_id, auction_id, stamp(opened_at), stamp(returns_at)),
    )


def clicks(database, user_id=None):
    """auction ID -> its row, of one user or of everybody (then keyed by (user ID, auction ID))."""
    rows = query(database, "SELECT * FROM website_clicks")
    if user_id is None:
        return {(found["user_id"], found["auction_id"]): found for found in rows}
    return {found["auction_id"]: found for found in rows if found["user_id"] == user_id}


# ---------------------------------------------------------------- listings


class Thing:
    """One made-up listing: its row, its seller's name, and what tells it apart on a page (its price)."""

    def __init__(self, number, *, title=None, name=..., brand=VISVIM, **changes):
        self.number = number
        self.auction_id = f"zq{number}madeUpAuction{number}k"
        self.price = 10_000 + number * 111
        self.seller_id = changes.pop("seller_id", f"MadeUpSellerZq{number}Xy")
        self.name = f"Zelda{number}VintageStore" if name is ... else name
        self.title = f"VISVIM ジャケット 美品 秘密の目印{number}番" if title is None else title
        changes.setdefault("url", AUCTION + self.auction_id)
        changes.setdefault("end", timedelta(days=2, minutes=number))
        self.row = row(
            self.auction_id, brand=brand, price=self.price, title=self.title, seller_id=self.seller_id, **changes,
        )

    @property
    def url(self):
        return self.row["url"]

    @property
    def seller_url(self):
        return SELLER_PAGE + self.seller_id

    @property
    def end(self):
        return datetime.fromisoformat(self.row["end_time"])

    @property
    def masked(self):
        return self.name[:3] + "*" * 8


def things(count=5):
    return [Thing(number) for number in range(1, count + 1)]


def put(served, *listed):
    """Store these listings and their sellers' names."""
    import db

    served.store(*(thing.row for thing in listed))
    for thing in listed:
        if thing.seller_id is not None and thing.name is not None:
            db.save_website_seller(thing.seller_id, thing.name, 1234, NOW - timedelta(days=1))


# ---------------------------------------------------------------- reading a page


def entries(document):
    return [node for node in document.all("div") if node.all("p", "price")]


def entry(document, thing):
    (found,) = [node for node in entries(document) if node.one("p", "price").text == f"¥{thing.price:,}"]
    return found


def buttons(node, name=None):
    return [b for b in node.all("button") if b.attrs.get("name") in ((name,) if name else ("photo", "seller"))]


def opened_lines(node):
    # the innermost elements only, so that a wrapper around the word is not counted twice
    return [
        found for found in node.walk()
        if found.text == "opened" and not any(child.text == "opened" for child in list(found.walk())[1:])
    ]


def hover_title(node):
    """(the hover text of the title line, the photo's alt text or None)."""
    lines = node.all("p", "title")
    images = node.all("img")
    return (lines[0].attrs.get("title") if lines else None, images[0].attrs.get("alt") if images else None)


def seller_text(node):
    (line,) = node.all("p", "seller")
    return line.text


def forms_of_open(document):
    return [form for form in document.all("form") if form.attrs.get("action") == "/open"]


# ---------------------------------------------------------------- asking


def open_(port, what, reference, token=NORMAL_TOKEN, **options):
    return post(port, "/open", {what: reference}, cookie=token, **options)


def open_thing(served, thing, what="photo", email=NORMAL_EMAIL, token=NORMAL_TOKEN):
    return open_(served.port, what, ref(thing.auction_id, email), token)


def spent(served, thing, what="photo", **options):
    """Open it, and insist that the answer leads to Yahoo."""
    answer = open_thing(served, thing, what, **options)
    wanted = thing.url if what == "photo" else thing.seller_url
    assert (answer.status, answer.header("location")) == (303, wanted), (answer.status, answer.header("location"))
    return answer


def status(served, token=NORMAL_TOKEN):
    answer = served.get("/status", cookie=token)
    assert answer.status == 200
    return json.loads(answer.text)


# ---------------------------------------------------------------- looking for what must not be there


def searched(answer):
    """Everything an answer says, in every way it could be written, in lowercase."""
    body = answer.text
    forms = [body, html.unescape(body), unquote(body)]
    with contextlib.suppress(ValueError):
        forms.append(json.dumps(json.loads(body), ensure_ascii=False))
    forms += [f"{name}: {value}" for name, value in answer.headers.items() if name != "content-security-policy"]
    forms += [unquote(value) for value in answer.headers.values()]
    return "\n".join(forms).lower()


def assert_absent(answer, words, where=""):
    text = searched(answer)
    for word in words:
        for written in (word, html.escape(word), json.dumps(word)[1:-1]):
            assert written.lower() not in text, f"{where}: {word!r} is in the answer"


@contextlib.contextmanager
def locked(database):
    """Another process holds the write lock; reading still works."""
    conn = sqlite3.connect(database, timeout=5, isolation_level=None)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield
        finally:
            conn.execute("ROLLBACK")
    finally:
        conn.close()
