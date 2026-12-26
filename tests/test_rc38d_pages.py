"""RC-38d criteria 35, 42, 44, and 45: `create account` on the login page, the new pages, and the whole journey.

Criterion 42 needs a real browser with JavaScript off, which the verifier does; here the journey follows only the
links and forms of the HTML. What the specification leaves open is written in rc38_helpers.
"""
import re
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from urllib.parse import urlencode

import pytest

import website_accounts
from rc34b_helpers import Clock, css_rules, make_db, row, serving, style_of
from rc37a_helpers import (
    PASSWORD, TOO_MANY_LINE, WRONG, WRONG_LINE, FakeScrypt, add_admin, command, cookies_set, logged_in, login, post,
)
from rc38_helpers import (
    ASKED_LINE, ASKS_SUBJECT, APPROVED_SUBJECT, DONE_LINE, NEW_PASSWORD, RECEIVER,
    WAITING_LINE, FakeGmail, ancestors, allow_email, add_waiting, ask_create, code_cookie, code_in, codes,
    create_cookie_of, declarations_for, emails_to, eventually, requests_, sent_by, users,
)
from test_rc34b_server import broken_file, locked_database, missing_database
from test_rc37b_fades import LoginTab

ADMIN = "boss@example.com"
NORMAL = "user@example.com"
NEW = "newcomer@example.com"
NEW_PAGES = ("/create", "/create/code", "/create/done")


@pytest.fixture
def site(monkeypatch):
    allow_email(monkeypatch)
    gmail = FakeGmail(monkeypatch)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    database = make_db()
    with serving(monkeypatch, database, Clock(now)) as server:
        scrypt = FakeScrypt(monkeypatch)
        add_admin(monkeypatch, ADMIN)
        assert command(monkeypatch, ["add", NORMAL], [PASSWORD, PASSWORD]).code == 0
        scrypt.calls.clear()
        yield SimpleNamespace(server=server, port=server.port, db=database, now=now, gmail=gmail, scrypt=scrypt)


def get(site, path, **options):
    options.setdefault("cookie", None)
    return site.server.get(path, **options)


def text_of(answer):
    return " ".join(answer.document.one("body").text.split())


def links_of(document):
    return {node.text.strip(): node.attrs.get("href") for node in document.all("a")}


# ---------------------------------------------------------------- criterion 35: the link on the login page


def login_pages(site):
    """Every way to the login page, by name."""
    pages = {"front": get(site, "/")}
    pages["wrong"] = login(site.port, NORMAL, WRONG)
    pages["changed"] = get(site, "/forgot/done")
    add_waiting(
        site.db, "waiting@example.com", asked_at=site.now,
        password_hash=website_accounts.hash_password(PASSWORD),
    )
    pages["waiting"] = login(site.port, "waiting@example.com", PASSWORD)
    for _ in range(10):
        login(site.port, NORMAL, WRONG)
    pages["too many"] = login(site.port, NORMAL, WRONG)
    return pages


def the_link(document):
    (link,) = [a for a in document.all("a") if a.attrs.get("href") == "/create"]
    assert " ".join(link.text.split()) == "create account"
    return link


def assert_stands_under_the_fields(document, line):
    link = the_link(document)
    up = list(ancestors(link))[1:]
    assert all("hidden" not in node.attrs for node in [link, *up]), "it always shows"
    assert [n for n in up if n.tag == "p"] == [], "the script reads the first paragraph as the line"
    assert [n for n in up if n.tag == "form" and n.attrs.get("id") == "login"], "it would not fade with the fields"
    order = [id(node) for node in document.walk()]
    (password,) = [n for n in document.all("input") if n.attrs.get("name") == "password"]
    (button,) = document.all("button")
    paragraphs = document.all("p")
    assert [" ".join(p.text.split()) for p in paragraphs] == ([line] if line else [])
    for above in [password, *paragraphs]:
        assert order.index(id(above)) < order.index(id(link))
    assert order.index(id(link)) < order.index(id(button)), "the see-through button takes no space between"


def test_rc38d_c35_create_account_shows_on_the_login_page_at_every_load(site):
    pages = login_pages(site)
    lines = {
        "front": None, "wrong": WRONG_LINE, "changed": "password changed. log in.", "waiting": WAITING_LINE,
        "too many": TOO_MANY_LINE,
    }
    assert [pages[name].status for name in lines] == [200, 401, 200, 403, 429]
    for name, line in lines.items():
        assert_stands_under_the_fields(pages[name].document, line)
        (forgot,) = [a for a in pages[name].document.all("a") if a.attrs.get("href") == "/forgot"]
        assert ("hidden" in forgot.attrs) == (name not in ("wrong", "too many")), name
        assert sorted(links_of(pages[name].document).values()) == ["/create", "/forgot"]


def test_rc38d_c35_the_link_cannot_be_hidden_by_the_style(site):
    document = get(site, "/").document
    found = declarations_for(css_rules(style_of(document)), the_link(document))
    assert not found & {"display:none", "opacity:0", "visibility:hidden"}, found


def test_rc38d_c35_no_style_shows_the_hidden_forgot_password(site):
    # any `display` of the page would win over the `hidden` attribute
    document = get(site, "/").document
    (forgot,) = [a for a in document.all("a") if a.attrs.get("href") == "/forgot"]
    assert "hidden" in forgot.attrs
    found = declarations_for(css_rules(style_of(document)), forgot)
    assert not [one for one in found if one.startswith("display")], found


def test_rc38d_c35_the_page_of_listings_has_no_such_link(site):
    token = logged_in(site.server, None, NORMAL)
    assert "/create" not in get(site, "/", cookie=token).text


@pytest.fixture
def tabs():
    opened = []

    def open_tab(site):
        opened.append(LoginTab(site.server))
        return opened[-1]

    yield open_tab
    for tab in opened:
        tab.close()


def links_in_order(tab):
    """The links that show (the harness leaves hidden elements out), and whether the line stands before them."""
    document = tab.document
    order = [id(node) for node in document.walk()]
    links = document.all("a")
    for line in document.all("p"):
        assert all(order.index(id(line)) < order.index(id(link)) for link in links), "the line is between the links"
    return sorted(link.attrs.get("href") for link in links)


def test_rc38d_c35_with_javascript_it_stays_and_the_line_stands_above_both_links(site, tabs):
    tab = tabs(site)
    assert links_in_order(tab) == ["/create"]
    tab.log_in({"email": NORMAL, "password": WRONG})
    tab.wait(200)
    assert WRONG_LINE in tab.document.one("body").text
    assert links_in_order(tab) == ["/create", "/forgot"]
    tab.log_in({"email": NEW, "password": WRONG})
    tab.wait(200)
    assert links_in_order(tab) == ["/create", "/forgot"]
    assert tab.errors == [] and tab.navigations == []


def test_rc38d_c35_with_javascript_a_waiting_login_shows_create_account_and_no_forgot_link(site, tabs):
    add_waiting(
        site.db, "waiting@example.com", asked_at=site.now,
        password_hash=website_accounts.hash_password(PASSWORD),
    )
    tab = tabs(site)
    tab.log_in({"email": "waiting@example.com", "password": PASSWORD})
    tab.wait(200)
    assert WAITING_LINE in tab.document.one("body").text
    assert links_in_order(tab) == ["/create"]
    assert tab.errors == [] and tab.navigations == []


def test_rc38d_c35_with_javascript_no_answer_keeps_create_account_and_shows_no_forgot_link(site, tabs):
    tab = tabs(site)
    tab._send({"offline": True})
    tab.log_in({"email": NORMAL, "password": WRONG})
    tab.wait(200)
    assert "no answer. try again." in tab.document.one("body").text
    assert links_in_order(tab) == ["/create"]


# ---------------------------------------------------------------- the new pages


def fields_of(answer, action):
    (form,) = answer.document.all("form")
    assert form.attrs.get("method", "").lower() == "post" and form.attrs.get("action") == action
    assert [node.attrs.get("value", "") for node in form.all("input")] == [""] * len(form.all("input"))
    return [node.attrs.get("name") for node in form.all("input")]


def assert_plain(answer):
    for tag in ("script", "header", "img", "select"):
        assert answer.document.all(tag) == [], tag
    rules = css_rules(style_of(answer.document))
    for button in answer.document.all("button"):
        assert all(node.attrs.get("id") != "login" for node in ancestors(button)), "the see-through button's rules"
        found = declarations_for(rules, button)
        assert "color:#0f55e8" in found and "opacity:0" not in found, found


@pytest.mark.parametrize("logged", [False, True], ids=["no-session", "logged-in"])
def test_rc38d_c42_the_create_page_has_one_field_a_button_and_a_way_back(site, logged):
    cookie = logged_in(site.server, None, NORMAL) if logged else None
    answer = get(site, "/create", cookie=cookie)
    assert answer.status == 200 and cookies_set(answer) == []
    assert fields_of(answer, "/create") == ["email"]
    assert [b.text for b in answer.document.all("button")] == ["send code"]
    assert links_of(answer.document) == {"log in": "/"}
    assert_plain(answer)


@pytest.mark.parametrize("headers", [[], code_cookie("made-up")], ids=["no-cookie", "a-cookie"])
def test_rc38d_c42_the_code_page_has_three_fields_and_the_specs_words(site, headers):
    answer = get(site, "/create/code", headers=headers)
    assert answer.status == 200
    assert fields_of(answer, "/create/code") == ["code", "password", "password_again"]
    assert [b.text for b in answer.document.all("button")] == ["create account"]
    assert [n.attrs.get("type") for n in answer.document.all("input")][1:] == ["password", "password"]
    assert links_of(answer.document) == {"ask for a new code": "/create"}
    assert ASKED_LINE in text_of(answer)
    assert "no email? look in spam, or ask for a new code" in text_of(answer)
    assert_plain(answer)


def test_rc38d_c42_the_last_page_says_that_the_request_waits(site):
    answer = get(site, "/create/done")
    assert answer.status == 200 and text_of(answer) == f"{DONE_LINE} log in"
    assert links_of(answer.document) == {"log in": "/"}
    assert answer.document.all("form") == []
    assert_plain(answer)


@pytest.mark.parametrize("path", NEW_PAGES)
def test_rc38d_c44_the_new_pages_have_the_policy_of_every_page_and_contact_nobody_else(site, path):
    answer, other = get(site, path), get(site, "/forgot")
    changing = ("date", "content-length")
    assert [p for p in answer.pairs if p[0] not in changing] == [p for p in other.pairs if p[0] not in changing]
    assert re.findall(r"""(?:src|href|action)=["'](?:https?:)?//""", answer.text) == []


@pytest.mark.parametrize("path", NEW_PAGES)
def test_rc38d_c45_no_get_of_the_new_pages_writes_or_sends_anything(site, path):
    value = create_cookie_of(ask_create(site.port, NEW))
    eventually(lambda: emails_to(site.gmail, NEW), what="the code")
    before, sent = site.db.read_bytes(), len(site.gmail.attempts)
    for _ in range(2):
        answer = get(site, path, headers=code_cookie(value))
        assert answer.status == 200 and cookies_set(answer) == []
    assert site.db.read_bytes() == before and len(site.gmail.attempts) == sent


@pytest.mark.parametrize("fault", [missing_database, locked_database, broken_file])
def test_rc38d_c45_the_new_pages_read_nothing_from_the_database(site, monkeypatch, fault):
    with fault(site.db, monkeypatch):
        statuses = [get(site, path).status for path in NEW_PAGES]
    assert statuses == [200, 200, 200]


@pytest.mark.parametrize("path", ["/create/", "/Create", "/create/code/x"])
def test_rc38d_c45_other_addresses_are_still_unknown(site, path):
    assert get(site, path).status == 404
    assert post(site.port, path, {"email": NEW}).status == 404
    assert codes(site.db) == []


# ---------------------------------------------------------------- criterion 42: the whole journey


def submit(site, answer, typed, *, cookie=None, headers=()):
    """Send the page's one form as a browser without JavaScript does."""
    (form,) = answer.document.all("form")
    assert form.attrs.get("method", "").lower() == "post"
    names = [n.attrs["name"] for n in form.all("input") if "name" in n.attrs]
    assert names == list(typed), "the page's fields"
    return post(site.port, form.attrs["action"], urlencode(typed), cookie=cookie, headers=list(headers))


def follow(site, answer, words, **options):
    address = links_of(answer.document)[words]
    return get(site, address, **options)


def test_rc38d_c42_from_create_account_over_approve_to_a_first_login_with_3_clicks(site):
    site.server.store(*[
        row(f"a{n}", end=site.now + timedelta(days=4), read_at=site.now - timedelta(hours=1)) for n in range(1, 6)
    ])
    front = get(site, "/")
    ask_page = follow(site, front, "create account")
    asked = submit(site, ask_page, {"email": "NewComer@Example.com"})
    value = create_cookie_of(asked)
    browser = code_cookie(value)
    code_page = get(site, asked.header("location"), headers=browser)
    eventually(lambda: emails_to(site.gmail, NEW), what="the code")
    code = code_in(emails_to(site.gmail, NEW)[0])
    proven = submit(
        site, code_page, {"code": f"{code[:3]} {code[3:]}", "password": NEW_PASSWORD, "password_again": NEW_PASSWORD},
        headers=browser,
    )
    assert (proven.status, proven.header("location")) == (303, "/create/done")
    last = get(site, proven.header("location"))
    assert DONE_LINE in text_of(last)

    waiting = submit(site, follow(site, last, "log in"), {"email": NEW, "password": NEW_PASSWORD})
    assert waiting.status == 403 and WAITING_LINE in text_of(waiting)

    eventually(lambda: emails_to(site.gmail, RECEIVER, ASKS_SUBJECT), what="email 4")
    admin = logged_in(site.server, None, ADMIN)
    listing = get(site, "/", cookie=admin)
    assert links_of(listing.document)["1 request"] == "/requests"
    requests_page = get(site, "/requests", cookie=admin)
    assert NEW in text_of(requests_page)
    (approve,) = [b for b in requests_page.document.all("button") if b.attrs.get("name") == "approve"]
    method, action, fields = sent_by(requests_page.document, approve)
    assert post(site.port, action, dict(fields), cookie=admin).status == 303
    eventually(lambda: emails_to(site.gmail, NEW, APPROVED_SUBJECT), what="email 5")
    assert requests_(site.db) == []

    entered = login(site.port, NEW, NEW_PASSWORD)
    assert entered.status == 303
    token = cookies_set(entered)[0].split(";")[0].partition("=")[2]
    page = get(site, "/", cookie=token)
    assert page.status == 200 and "/jp/auction/" not in page.text, "a normal user's page"
    references = [n.attrs["value"] for n in page.document.all("button") if n.attrs.get("name") == "photo"]
    opened = [post(site.port, "/open", {"photo": r}, cookie=token).status for r in references[:4]]
    assert opened == [303, 303, 303, 403]
    assert get(site, "/requests", cookie=token).status == 404
    (made,) = [u for u in users(site.db) if u["email"] == NEW]
    assert made["is_admin"] == 0
