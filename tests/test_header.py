"""D140: the header of the open and the sold page: hand-drawn letters, then the tab's picture as a link to TikTok."""
from pathlib import Path

import pytest
from PIL import Image

from rc34_helpers import DAY1
from rc34b_helpers import NOW, ask, row, served, store  # noqa: F401  (served is a fixture)
from rc34c_helpers import *  # noqa: F401,F403
from rc34d_helpers import moments
from rc37c_helpers import NORMAL_TOKEN, make_user, put, status as clicks_status, things
from test_rc34b_server import broken_file, locked_database, missing_database, older_version

DRAWING = Path(__file__).resolve().parent.parent / "src" / "watch" / "header.png"
TIKTOK = "https://www.tiktok.com/@clonesadvice"


def assert_has_the_header(document):
    (header,) = document.all("header")
    assert header.parent.tag == "body"
    first = next(node for node in document.walk() if node.parent is header.parent)
    assert first is header, "it comes before everything else on the page"
    letters, head = header.all("img")
    assert (letters.attrs["src"], letters.attrs["alt"]) == ("/header.png", "r-c by")
    assert (head.attrs["src"], head.attrs["alt"]) == ("/tab-picture.png", "clonesadvice on tiktok")
    (link,) = header.all("a")
    assert head.parent is link and letters.parent is header
    assert link.attrs == {"href": TIKTOK, "target": "_blank", "rel": "noopener"}


@pytest.mark.parametrize("path", ["/", "/sold", "/sold?page=9"])
def test_d140_the_admin_and_a_normal_user_see_it(served, path):
    make_user(served.db)
    put(served, *things(2))
    assert_has_the_header(served.get(path).document)
    assert_has_the_header(served.get(path, cookie=NORMAL_TOKEN).document)


@pytest.mark.parametrize("path", ["/", "/sold"])
@pytest.mark.parametrize("fault", [missing_database, locked_database, broken_file, older_version])
def test_d140_the_503_pages_have_it(served, monkeypatch, path, fault):
    with fault(served.db, monkeypatch):
        answer = served.get(path)
    assert answer.status == 503
    assert_has_the_header(answer.document)


def test_d140_the_login_page_stays_without_it(served):
    assert served.get("/", cookie=None).document.all("header") == []


def test_d140_the_drawing_is_the_file_and_needs_no_session(served):
    for cookie in ({}, {"cookie": None}):
        answer = served.get("/header.png", **cookie)
        assert (answer.status, answer.header("content-type")) == (200, "image/png")
        assert answer.body == DRAWING.read_bytes()
        assert answer.header("cross-origin-resource-policy") == "same-origin"


def test_d140_the_drawing_is_see_through_and_keeps_its_shape_on_the_page(served):
    with Image.open(DRAWING) as picture:
        assert picture.mode == "RGBA" and picture.getpixel((0, 0))[3] == 0
        assert picture.info == {}, "nothing but the picture is in the file"
        wide, high = picture.size
    letters = served.get("/").document.all("header")[0].all("img")[0]
    shown = int(letters.attrs["width"]), int(letters.attrs["height"])
    assert abs(shown[0] * high / wide - shown[1]) < 1
    assert wide >= 3 * shown[0], "sharp on a phone too"


@pytest.mark.parametrize("path", ["/", "/sold"])
def test_d140_pictures_that_do_not_load_never_become_photo_unavailable(served, path):
    served.store(row("a1"))
    page = served.get(path).text
    for moment in (moments(page, broken_images=True)[-1], moments(page, {"failImages": True})[-1]):
        assert_has_the_header(moment.document)
        assert "unavailable" not in moment.document.one("header").text


def test_d140_the_head_uses_no_click(served):
    make_user(served.db)
    put(served, *things(1))
    header = served.get("/", cookie=NORMAL_TOKEN).document.all("header")[0]
    assert header.all("button") == []
    assert clicks_status(served)["clicks"] == 3


def test_d140_a_price_update_keeps_it_first(web):
    assert web.env.check(DAY1) == 0
    web.env.clock.forward(hours=1)
    child = web.child(gated=True)
    tab = Tab(web.port, now=web.env.clock.now)
    try:
        child.wait_at(1)
        tab.until(lambda t: t.bar is not None, "the bar")
        child.release()
        tab.until(lambda t: t.bar is None, "the update is over")
        assert_has_the_header(tab.document)
        assert tab.errors == []
    finally:
        tab.close()
