"""RC-38b criteria 12, 44, and 45: the `forgot password` link on the login page.

Criterion 13 (where the link stands, its font, and its fade) needs a real browser and is checked by the verifier;
here only what makes it possible is checked, namely that the link is inside the form that fades.
The login page's script runs in Node with the harness of RC-37b, and talks to the real test server.
"""
import base64
import hashlib
import re

import pytest

from rc34b_helpers import served  # noqa: F401  (a fixture)
from rc37a_helpers import EMAIL, PASSWORD, TOO_MANY_LINE, WRONG, WRONG_LINE, FakeScrypt, add_admin, login
from test_rc37b_fades import LoginTab

UNKNOWN = "nobody@example.com"


@pytest.fixture
def site(served, monkeypatch):
    FakeScrypt(monkeypatch)
    add_admin(monkeypatch)
    return served


@pytest.fixture
def tabs(site):
    opened = []

    def open_tab():
        opened.append(LoginTab(site))
        return opened[-1]

    yield open_tab
    for tab in opened:
        tab.close()


def forgot_links(document):
    return [node for node in document.all("a") if node.attrs.get("href") == "/forgot"]


def the_link(document):
    (link,) = forgot_links(document)
    assert link.text == "forgot password"
    return link


def ancestors(node):
    while node.parent is not None:
        node = node.parent
        yield node


def only_other_link_is_create_account(document):
    """RC-38d: `create account` always shows beside it; test_rc38d_pages checks where."""
    (other,) = [a for a in document.all("a") if a.attrs.get("href") != "/forgot"]
    assert (other.attrs.get("href"), other.text) == ("/create", "create account") and "hidden" not in other.attrs


def too_many(site):
    for _ in range(10):
        assert login(site.port, EMAIL, WRONG).status == 401
    answer = login(site.port, EMAIL, WRONG)
    assert answer.status == 429
    return answer


# ---------------------------------------------------------------- what the server sends (also without JavaScript)


def test_rc38b_c12_the_front_page_does_not_show_forgot_password(site):
    answer = site.get("/", cookie=None)
    assert answer.status == 200
    assert "hidden" in the_link(answer.document).attrs
    only_other_link_is_create_account(answer.document)


def test_rc38b_c12_after_a_wrong_login_the_page_shows_it(site):
    answer = login(site.port, EMAIL, WRONG)
    assert answer.status == 401
    assert "hidden" not in the_link(answer.document).attrs
    only_other_link_is_create_account(answer.document)


def test_rc38b_c12_a_known_and_an_unknown_address_get_the_same_bytes(site):
    known = login(site.port, EMAIL, WRONG)
    unknown = login(site.port, UNKNOWN, WRONG)
    assert (known.status, known.body) == (unknown.status, unknown.body)
    assert [p for p in known.pairs if p[0] != "date"] == [p for p in unknown.pairs if p[0] != "date"]
    the_link(known.document)


def test_rc38b_c12_after_too_many_tries_the_page_shows_it(site):
    answer = too_many(site)
    assert "hidden" not in the_link(answer.document).attrs
    only_other_link_is_create_account(answer.document)


def test_rc38b_c12_the_front_page_hides_it_again_after_a_refusal(site):
    login(site.port, EMAIL, WRONG)
    assert "hidden" in the_link(site.get("/", cookie=None).document).attrs


@pytest.mark.parametrize("refused", [False, True], ids=["front", "after-a-wrong-login"])
def test_rc38b_c13_the_link_is_in_the_form_after_the_fields_and_the_line_and_in_no_paragraph(site, refused):
    answer = login(site.port, EMAIL, WRONG) if refused else site.get("/", cookie=None)
    link = the_link(answer.document)
    up = list(ancestors(link))
    assert [node for node in up if node.tag == "p"] == [], "the script reads the first paragraph as the line"
    assert [node for node in up if node.tag == "form" and node.attrs.get("id") == "login"], "it would not fade"
    order = [id(node) for node in answer.document.walk()]
    (password,) = [node for node in answer.document.all("input") if node.attrs.get("name") == "password"]
    assert order.index(id(password)) < order.index(id(link))
    paragraphs = answer.document.all("p")
    if refused:
        assert [p.text for p in paragraphs] == [WRONG_LINE]
        assert order.index(id(paragraphs[0])) < order.index(id(link))
    else:
        assert paragraphs == []


# ---------------------------------------------------------------- with JavaScript


def visible_links(tab):
    """The harness leaves hidden elements out of what it shows."""
    return forgot_links(tab.document)


def test_rc38b_c12_with_javascript_a_wrong_login_shows_the_link_and_it_stays(tabs):
    tab = tabs()
    assert visible_links(tab) == []
    tab.log_in({"email": EMAIL, "password": WRONG})
    tab.wait(200)
    assert WRONG_LINE in tab.document.one("body").text
    the_link(tab.document)
    tab.log_in({"email": UNKNOWN, "password": WRONG})
    tab.wait(200)
    the_link(tab.document)
    assert tab.navigations == []


def test_rc38b_c12_with_javascript_too_many_tries_shows_the_link(site, tabs):
    tab = tabs()
    for _ in range(10):
        assert login(site.port, EMAIL, WRONG).status == 401
    tab.log_in({"email": EMAIL, "password": PASSWORD})
    tab.wait(200)
    assert TOO_MANY_LINE in tab.document.one("body").text
    the_link(tab.document)


def test_rc38b_c12_with_javascript_no_answer_from_the_server_shows_no_link(tabs):
    tab = tabs()
    tab._send({"offline": True})
    tab.log_in({"email": EMAIL, "password": WRONG})
    tab.wait(200)
    assert "no answer. try again." in tab.document.one("body").text
    assert visible_links(tab) == []


def test_rc38b_c12_with_javascript_a_correct_login_shows_no_link(tabs):
    tab = tabs()
    tab.log_in({"email": EMAIL, "password": PASSWORD})
    for _ in range(40):
        assert visible_links(tab) == []
        tab._send({"advance": 20})
    assert tab.navigations, "the login did not work"


# ---------------------------------------------------------------- the security policy


def named(text):
    return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode("ascii") + "'"


@pytest.mark.parametrize("path", ["/", "/forgot", "/forgot/code", "/forgot/done"])
def test_rc38b_c44_the_security_policy_names_every_style_and_script_of_the_page(site, path):
    answer = site.get(path, cookie=None)
    assert answer.status == 200
    policy = answer.header("content-security-policy")
    assert "form-action 'self'" in policy
    for tag in ("style", "script"):
        for text in re.findall(rf"<{tag}>(.*?)</{tag}>", answer.text, flags=re.S):
            assert named(text) in policy, tag
    assert re.findall(r"""(?:src|href|action)=["'](?:https?:)?//""", answer.text) == []
