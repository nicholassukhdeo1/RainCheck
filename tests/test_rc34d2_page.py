"""RC-34d2 criteria 34 to 38: the seller's two lines on the page."""
import base64
import hashlib

import pytest

from rc34b_helpers import (  # noqa: F401  (served is a fixture)
    FLEA, NOW, SELLER_ID, SELLER_PAGE, TOKEN, by_id, css_rules, row, run_script, seller_link, served, style_of,
)
from rc34d2_helpers import NAME

KNOWN = "MadeUpKnownSeller5Tr8"


def store(served, *rows, name=NAME, review_count=1250, seller=KNOWN):
    import db

    served.store(*rows)
    db.save_website_seller(seller, name, review_count, NOW)


def username(item):
    """The <span> with the username, inside the seller link."""
    (span,) = seller_link(item).all("span")
    return span


def second_line(item):
    return seller_link(item).text.removeprefix(username(item).text).strip()


def assert_known(item, name=NAME, line="(1,250) 99.8%"):
    link = seller_link(item)
    assert link.attrs["href"] == SELLER_PAGE + KNOWN
    span = username(item)
    assert span.text == name
    assert name in (span.attrs.get("title"), link.attrs.get("title"))
    assert link.text.startswith(name)
    assert second_line(item) == line


def test_rc34d_c34_a_known_seller_shows_the_name_then_the_count_and_score_in_one_link(served):
    store(served, row("a1", seller_id=KNOWN), row("a2", seller_id=KNOWN))
    for path in ("/", "/listings"):
        document = served.get(path).document
        for auction_id in ("a1", "a2"):
            item = by_id(document, auction_id)
            assert_known(item)
            assert "Seller" not in item.text
            assert item.all("div") in ([], [item])


def test_rc34d_c34_the_username_span_gets_the_one_line_rule(served):
    store(served, row("a1", seller_id=KNOWN))
    document = served.page().document
    node = username(by_id(document, "a1")).parent
    while node is not None and "seller" not in node.classes:
        node = node.parent
    assert node is not None, "no element around the span has the class seller"
    assert css_rules(style_of(document))[".seller span"] == {
        "display:block", "overflow:hidden", "white-space:nowrap", "text-overflow:ellipsis",
    }


@pytest.mark.parametrize("rating", [None, "", "abc", "101%"])
def test_rc34d_c34_without_a_usable_score_the_second_line_is_only_the_count(served, rating):
    store(served, row("a1", seller_id=KNOWN, seller_rating=rating))
    assert_known(by_id(served.page().document, "a1"), line="(1,250)")


def test_rc34d_c34_a_seller_with_0_reviews_shows_0(served):
    store(served, row("a1", seller_id=KNOWN), review_count=0)
    assert_known(by_id(served.page().document, "a1"), line="(0) 99.8%")


def test_rc34d_c34_a_japanese_name_is_shown_as_it_is(served):
    store(served, row("a1", seller_id=KNOWN), name="古着の店")
    assert_known(by_id(served.page().document, "a1"), name="古着の店")


def test_rc34d_c35_an_unknown_seller_shows_todays_text(served):
    store(served, row("a1"), row("a2", seller_rating=None), row("k1", seller_id=KNOWN))
    document = served.page().document
    assert seller_link(by_id(document, "a1")).text == "Seller 99.8%"
    assert seller_link(by_id(document, "a2")).text == "Seller"
    assert seller_link(by_id(document, "a1")).attrs["href"] == SELLER_PAGE + SELLER_ID
    assert seller_link(by_id(document, "a1")).all("span") == []
    assert_known(by_id(document, "k1"))


@pytest.mark.parametrize("rating, text", [("99.8%", "Seller 99.8%"), (None, "Seller unknown")])
def test_rc34d_c35_a_flea_market_listing_of_a_known_seller_shows_todays_text(served, rating, text):
    store(served, row("z1", url=FLEA + "z1", seller_id=KNOWN, seller_rating=rating), row("a1", seller_id=KNOWN))
    answer = served.page()
    flea = by_id(answer.document, "z1")
    assert seller_link(flea) is None
    assert text in flea.text and NAME not in flea.text and "1,250" not in flea.text
    assert_known(by_id(answer.document, "a1"))


@pytest.mark.parametrize("rating, text", [("99.8%", "Seller 99.8%"), (None, "Seller unknown")])
def test_rc34d_c35_an_id_that_cannot_be_linked_shows_todays_text(served, rating, text):
    store(served, row("a1", seller_id="bad/id", seller_rating=rating), seller="bad/id")
    item = by_id(served.page().document, "a1")
    assert seller_link(item) is None
    assert text in item.text and NAME not in item.text and "1,250" not in item.text


HOSTILE = '"><script>alert(1)</script>'


def test_rc34d_c37_a_hostile_name_appears_only_escaped_in_the_text_and_the_title(served):
    store(served, row("a1", seller_id=KNOWN), name=HOSTILE)
    for path in ("/", "/listings"):
        answer = served.get(path)
        assert "<script>alert" not in answer.text and '"><script' not in answer.text
        assert len(answer.document.all("script")) == (2 if path == "/" else 0)  # RC-37b added one in the head
        assert_known(by_id(answer.document, "a1"), name=HOSTILE)


def test_rc34d_c34_the_pages_script_keeps_the_sellers_lines(served):
    store(served, row("a1", seller_id=KNOWN))
    ((document, requests),) = run_script(served.page().text, now=NOW)
    assert_known(by_id(document, "a1"))


def test_rc34d_c38_apart_from_the_two_hashes_the_security_policy_is_unchanged(served):
    from watch import hand, website

    def hashed(text):
        return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode("ascii") + "'"

    store(served, row("a1", seller_id=KNOWN), name=HOSTILE)
    policy = served.page().header("content-security-policy")
    # RC-35b: the sold page's two scripts, for failed photos and for its menu, are named too, in any order
    sold_scripts = ["".join(block.children) for block in served.get("/sold").document.all("script")]
    named = policy.split("script-src ")[1].split(";")[0]
    assert len(sold_scripts) == 2
    # RC-37b: also the fade's two scripts, on the login page and in the head of the listings page
    others = ["".join(block.children) for cookie in (None, TOKEN) for block in served.get("/", cookie=cookie).document.all("script")]
    # RC-37c2: the hand's script, which only a normal user's page has
    every = {hashed(script) for script in [website.SCRIPT, *sold_scripts, *others, hand.SCRIPT]}
    assert len(every) == 6 and sorted(named.split()) == sorted(every)
    # D137 added 'self' to img-src; the two sources may stand in either order
    policy = policy.replace("img-src 'self' https://auc-pctr.c.yimg.jp;", "img-src https://auc-pctr.c.yimg.jp 'self';")
    assert policy == (
        f"default-src 'none'; style-src {hashed(website.STYLE)}; script-src {named}; "
        "img-src https://auc-pctr.c.yimg.jp 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
        # RC-37c: a normal user's form is answered by a redirect to Yahoo
        "form-action 'self' https://auctions.yahoo.co.jp https://paypayfleamarket.yahoo.co.jp"
    )
