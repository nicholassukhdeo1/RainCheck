"""
RC-37c2: the hand that shows how many clicks are left. docs/specs/RC-37-login-and-clicks.md, criteria 48 to 53.

The shapes that the spec leaves open, fixed here:

- `website.page_html(..., viewer=...)` is the page of a normal user, and the hand shows their clicks left. Without a
  viewer it is the admin's page.
- The hand is one element with the ID `hand` and the role `img`. It holds the four pictures, one of them shown.
- The page's other script calls `showHand(n)` with a new number.

The numbers are made up here, because the limit itself is RC-37c1. The scripts run in Node (tests/rc34b_dom.js) with a
fake clock and a fake window. What only a real browser can show, such as a click on a photo below the hand, is checked
there by hand before the merge.
"""
import base64
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from rc34_helpers import DAY1
from rc34b_helpers import (
    NOW, add_test_login, ask, css_rules, listings, make_db, row, served, store, style_of,  # noqa: F401
)
from rc34c_helpers import *  # noqa: F401,F403
from rc34d_helpers import CHOICES, choose, moments
from rc37a_helpers import post as post_form
from test_rc34b_launchd import Running
from test_rc34b_server import broken_file, locked_database, missing_database, older_version
from test_tab_picture import png_chunks

FOLDER = Path(__file__).resolve().parent.parent / "src" / "watch"
NUMBERS = (0, 1, 2, 3)
NAMES = {0: "0 clicks", 1: "1 click", 2: "2 clicks", 3: "3 clicks"}
ADDRESSES = [f"/hand{number}.png" for number in NUMBERS]
WIDTH, HEIGHT = 80, 140  # as the browser rounds 79.5
SIDEWAYS, DOWN = 75, 58  # pixels per second


def viewer_with(clicks):
    """A normal user with this many clicks left."""
    from watch import website

    return website.Viewer(link_key=b"k" * 32, opened=frozenset(f"made-up-{n}" for n in range(3 - clicks)))


def page(clicks, content="<p>No open listings.</p>", *calls):
    """The page of a normal user. calls are JavaScript expressions, each run one second after the one before."""
    from watch import website

    html = website.page_html(content, start_update=False, viewer=viewer_with(clicks))
    later = "".join(f"setTimeout(() => {{ {call}; }}, {1000 * (at + 1)});" for at, call in enumerate(calls))
    # a script of its own, as the one that asks for the number is
    return html.replace("</body>", f"<script>{later}</script></body>")


def run(html, *steps, **options):
    """The moments of the page in a browser with these options of rc34b_dom.js, such as reducedMotion or frame."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is not installed, so the page's script cannot be run")
    done = subprocess.run(
        [node, str(ROOT / "tests" / "rc34b_dom.js")], capture_output=True, text=True, timeout=60,
        input=json.dumps({"html": html, "now": int(NOW.timestamp() * 1000), "steps": list(steps), **options}),
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def real_content(served, *rows):
    served.store(*rows)
    return served.get("/listings").text


def hands(document):
    return [node for node in document.walk() if node.attrs.get("id") == "hand"]


def shown_hand(document):
    """(the image's name, the address of the one picture that can be seen)."""
    (hand,) = hands(document)
    assert hand.attrs["role"] == "img"
    (picture,) = [img for img in hand.all("img") if "hidden" not in img.attrs]
    return hand.attrs["aria-label"], picture.attrs["src"]


def place(moment):
    (found,) = moment.fixed
    assert found["id"] == "hand"
    return found


def assert_inside(found, width=375, height=800):
    assert -0.001 <= found["left"] <= width - found["width"] + 0.001, found
    assert -0.001 <= found["top"] <= height - found["height"] + 0.001, found


# ---------------------------------------------------------------- criterion 48: the picture and the name


@pytest.mark.parametrize("clicks", NUMBERS)
def test_rc37c_c48_the_page_is_made_with_the_right_picture_and_name(clicks):
    document = parse(page(clicks))
    assert shown_hand(document) == (NAMES[clicks], f"/hand{clicks}.png")
    (hand,) = hands(document)
    # all four are loaded with the page, so that the hand never disappears while it changes
    assert sorted(img.attrs["src"] for img in hand.all("img")) == ADDRESSES
    # a screen reader gets one image, so the pictures inside have no names of their own
    assert [img.attrs["alt"] for img in hand.all("img")] == [""] * 4


def test_rc37c_c48_the_picture_and_the_name_change_together_without_a_reload():
    found = moments(page(3, "", *(f"showHand({n})" for n in (2, 1, 0, 1, 3))), *[{"advance": 1000}] * 5)
    assert [shown_hand(moment.document) for moment in found] == [
        (NAMES[n], f"/hand{n}.png") for n in (3, 2, 1, 0, 1, 3)
    ]
    for moment in found:
        assert moment.errors == [] and moment.navigations == []
        # only the page's own question about the update, which is not the hand's
        assert [request["url"] for request in moment.requests] == ["/status"]


@pytest.mark.parametrize("wrong", ["", "undefined", "null", "-1", "4", "1.5", "'x'"])
def test_rc37c_c48_an_unknown_number_leaves_the_hand_as_it_is(wrong):
    _, moment = moments(page(2, "", f"showHand({wrong})"), {"advance": 1500})
    assert shown_hand(moment.document) == (NAMES[2], "/hand2.png")
    assert moment.errors == []


def test_rc37c_c48_the_hand_has_no_words(served):
    for clicks in NUMBERS:
        (hand,) = hands(parse(page(clicks)))
        assert hand.text == "" and "title" not in hand.attrs


def test_rc37c_edge_with_no_open_listing_the_hand_is_there():
    document = parse(page(3))
    assert "No open listings." in document.one("body").text and shown_hand(document) == (NAMES[3], "/hand3.png")


# ---------------------------------------------------------------- criterion 49: the menu and a price update


def test_rc37c_c49_every_order_of_the_menu_keeps_the_hand_and_all_listings(served):
    content = real_content(served, row("a1", price=3000), row("a2", price=1000), row("a3", price=2000))
    without = moments(served.page().text, *map(choose, CHOICES))
    found = moments(page(1, content), *map(choose, CHOICES))
    for plain, moment in zip(without, found, strict=True):
        assert shown_hand(moment.document) == (NAMES[1], "/hand1.png")
        order = [item.one("a", "photo").attrs["href"] for item in listings(moment.document)]
        assert len(order) == 3
        assert order == [item.one("a", "photo").attrs["href"] for item in listings(plain.document)]
        assert moment.errors == []


def test_rc37c_c49_a_price_update_keeps_the_hand_its_number_and_the_place_in_the_window(web):
    from watch import website

    web.env.yahoo.pages[RICK] = page_of(item("r1"), item("r2"), item("r3"))
    assert web.env.check(DAY1) == 0
    web.env.clock.forward(hours=1)
    pages = pages_of_four()
    pages[RICK] = page_of(
        item("r1"), item("r2"), item("r3"), item("n1", end="2026-11-29T22:00:00+09:00"),
    )
    child = web.child(pages, gated=True)
    html = website.page_html(ask(web.port, "/listings").text, start_update=True, viewer=viewer_with(3))
    html = html.replace("</body>", "<script>setTimeout(() => showHand(1), 1000)</script></body>")
    tab = Tab(web.port, now=web.env.clock.now, html=html)
    try:
        child.wait_at(1)
        tab.advance(1500)
        assert shown_hand(tab.document) == (NAMES[1], "/hand1.png")
        tab.scroll_to(tab.tops["r3"] + tab.scroll + 100)
        assert tab.tops["r3"] == -100
        before = tab.moment["fixed"][0]
        child.release()
        tab.until(lambda t: "n1" in t.tops and t.bar is None, "the update is shown")
        assert shown_hand(tab.document) == (NAMES[1], "/hand1.png")
        assert tab.tops["r3"] == -100
        assert len(listings(tab.document)) == len(tab.tops)
        after = tab.advance(500).moment["fixed"][0]
        assert (after["left"], after["top"]) != (before["left"], before["top"]), "it stopped moving"
        assert tab.errors == []
    finally:
        tab.close()


# ---------------------------------------------------------------- criterion 50: the size


def styles(document):
    return css_rules(style_of(document))


def test_rc37c_c50_it_is_140_pixels_tall_whatever_the_screen_and_in_front_of_the_photos():
    from watch import hand

    assert hand.HAND_HEIGHT == HEIGHT
    document = parse(page(3))
    rules = styles(document)
    assert {"position:fixed", "right:0", "bottom:0", "height:140px", "pointer-events:none", "z-index:1"} <= rules["#hand"]
    # the page's rule for photos would make it smaller, and the pictures' own numbers would make it wider
    assert {"height:140px", "width:auto", "max-width:none", "max-height:none"} <= rules["#hand img"]
    assert not [part for part in rules["#hand"] | rules["#hand img"] if part.startswith(("background", "border"))]
    assert "@media" not in style_of(document)
    # so the browser knows the shape before a picture has arrived
    assert {(img.attrs["width"], img.attrs["height"]) for img in hands(document)[0].all("img")} == {("250", "440")}


def test_rc37c_c50_the_height_is_one_constant():
    source = (FOLDER / "hand.py").read_text(encoding="utf-8")
    assert source.count("HAND_HEIGHT = 140") == 1
    changed = {"__file__": str(FOLDER / "hand.py"), "__name__": "changed"}
    exec(compile(source.replace("HAND_HEIGHT = 140", "HAND_HEIGHT = 200"), "changed", "exec"), changed)
    rules = css_rules(changed["STYLE"])
    assert "height:200px" in rules["#hand"] and "height:200px" in rules["#hand img"]
    assert "140" not in changed["STYLE"] + changed["SCRIPT"] + changed["html"](3)


# ---------------------------------------------------------------- criterion 51: the movement


def test_rc37c_c51_it_sets_out_from_the_corner_where_the_style_puts_it():
    start, later = moments(page(3), {"advance": 200})
    assert (place(start)["left"], place(start)["top"]) == (375 - WIDTH, 800 - HEIGHT)
    assert place(later)["left"] < 375 - WIDTH and place(later)["top"] < 800 - HEIGHT


@pytest.mark.parametrize("frame", [4, 8, 16, 50, 100])
def test_rc37c_c51_it_moves_75_and_58_pixels_in_a_second_at_every_frame_rate(frame):
    found = run(page(3), {"advance": 1000}, {"advance": 1000}, frame=frame)
    start, end = (moment["fixed"][0] for moment in found[1:])
    # one frame more or less may fall into the second
    assert start["left"] - end["left"] == pytest.approx(SIDEWAYS, abs=SIDEWAYS * frame / 1000 + 0.01)
    assert start["top"] - end["top"] == pytest.approx(DOWN, abs=DOWN * frame / 1000 + 0.01)


def test_rc37c_c51_it_turns_around_at_all_four_edges_in_straight_lines_and_never_leaves():
    found = [place(moment) for moment in moments(page(3), *[{"advance": 100}] * 600)]
    for one in found:
        assert_inside(one)
    lefts, tops = [one["left"] for one in found], [one["top"] for one in found]
    # it reaches each edge, within what it moves in a tenth of a second
    assert min(lefts) < 8 and max(lefts[50:]) > 375 - WIDTH - 8
    assert min(tops) < 6 and max(tops[200:]) > 800 - HEIGHT - 6
    # between two turns every step is as long as the others
    for values, speed, room in ((lefts, SIDEWAYS, 375 - WIDTH), (tops, DOWN, 800 - HEIGHT)):
        steps = [after - before for before, after in zip(values, values[1:])][1:]
        full = [step for step in steps if abs(abs(step) - speed / 10) <= speed * 0.017]
        turns = 60 * speed / room
        assert len(steps) - len(full) <= turns + 1
        assert min(full) < 0 < max(full)


def test_rc37c_c51_it_stays_inside_a_window_that_was_made_smaller_or_larger():
    steps = [{"advance": 100}, {"resize": [1400, 900]}, {"advance": 9000}, {"resize": [375, 400]}, {"advance": 20}]
    found = moments(page(3), *steps, *[{"advance": 100}] * 100)
    assert_inside(place(found[3]), 1400, 900)
    for moment in found[5:]:
        assert_inside(place(moment), 375, 400)
    assert len({place(moment)["left"] for moment in found[5:]}) > 50, "it stopped"


def test_rc37c_c51_a_window_smaller_than_the_hand_breaks_nothing():
    found = moments(page(3), {"resize": [60, 90]}, {"advance": 2000}, {"resize": [375, 800]}, *[{"advance": 100}] * 5)
    assert all(moment.errors == [] for moment in found)
    # it stands in the corner until there is room again
    assert (place(found[2])["left"], place(found[2])["top"]) == (60 - WIDTH, 90 - HEIGHT)
    assert_inside(place(found[-1]))
    assert place(found[-1]) != place(found[-2])


def test_rc37c_c51_it_does_not_jump_after_an_hour_in_a_hidden_tab():
    _, before, after = moments(page(3), {"advance": 1000}, {"away": 3_600_000})
    before, after = place(before), place(after)
    # at most a tenth of a second
    assert 0 < before["left"] - after["left"] <= SIDEWAYS / 10 + 0.01
    assert 0 < before["top"] - after["top"] <= DOWN / 10 + 0.01


# ---------------------------------------------------------------- criterion 53: standing still


@pytest.mark.parametrize("options", [{"reducedMotion": True}, {"noScripts": True}], ids=str)
def test_rc37c_c53_with_reduced_motion_or_without_a_script_it_stands_in_the_corner(options):
    windows = [(375, 800), (375, 800), (1400, 900), (1400, 900)]
    found_at = run(page(2), {"advance": 5000}, {"resize": [1400, 900]}, {"advance": 1000}, **options)
    for moment, (width, height) in zip(found_at, windows, strict=True):
        (found,) = moment["fixed"]
        assert (found["left"], found["top"]) == (width - WIDTH, height - HEIGHT)
        assert shown_hand(parse(moment["html"])) == (NAMES[2], "/hand2.png")


def test_rc37c_c53_with_reduced_motion_the_number_still_changes():
    last = run(page(2, "", "showHand(1)"), {"advance": 1500}, reducedMotion=True)[-1]
    assert shown_hand(parse(last["html"])) == (NAMES[1], "/hand1.png")


def test_rc37c_c53_the_setting_counts_as_soon_as_it_changes():
    steps = [{"advance": 2000}, {"reduce": True}, {"advance": 2000}, {"reduce": False}, {"advance": 1000}]
    found = [moment["fixed"][0] for moment in run(page(2), *steps)]
    corner = (375 - WIDTH, 800 - HEIGHT)
    assert (found[1]["left"], found[1]["top"]) != corner
    assert all((one["left"], one["top"]) == corner for one in found[2:4])
    end = found[-1]
    assert (end["left"], end["top"]) != corner
    assert_inside(end)
    # one movement and not two at once
    after = [moment["fixed"][0] for moment in run(page(2), *steps, {"advance": 1000})][-1]
    assert abs(after["left"] - end["left"]) <= SIDEWAYS * 1.02


def test_rc37c_c53_it_is_no_live_region_and_the_policy_blocks_nothing_of_it():
    for clicks in NUMBERS:
        document = parse(page(clicks))
        (hand,) = hands(document)
        assert hand.tag != "div" and hand.parent.tag == "body"  # the page's script takes every div for a listing
        for node in hand.walk():
            assert not [name for name in node.attrs if name.startswith(("aria-live", "aria-atomic", "on")) or name == "style"]
            assert node.attrs.get("role") in (None, "img")


# ---------------------------------------------------------------- a missing picture


@pytest.mark.parametrize("number", NUMBERS)
def test_rc37c_c52_when_one_picture_fails_there_is_no_hand_and_the_page_works(served, number):
    content = real_content(served, row("a1"), row("a2"))
    html = page(3, content, "showHand(1)", "showHand(0)")
    # the hand's pictures are the first below the header
    assert [img.attrs["src"] for img in parse(html).photos()][number] == f"/hand{number}.png"
    start, failed, later = moments(html, {"fail": [number]}, {"advance": 3000})
    assert len(hands(start.document)) == 1 and start.frames == 1
    for moment in (failed, later):
        assert hands(moment.document) == [] and moment.fixed == []
        assert len(listings(moment.document)) == 2 and len(moment.document.photos()) == 2
        assert "Photo unavailable" not in moment.document.one("body").text
        assert moment.errors == []
    assert later.frames == 0, "it still animates what nobody can see"


def test_rc37c_c52_pictures_that_failed_before_the_script_ran_leave_no_hand_either(served):
    content = real_content(served, row("a1"))
    (moment,) = moments(page(3, content), broken_images=True)
    assert hands(moment.document) == [] and moment.errors == []
    # the listing's photo, and nothing for the hand
    assert moment.document.one("body").text.count("Photo unavailable") == 1


@pytest.mark.parametrize("number", NUMBERS)
def test_rc37c_c52_a_page_made_without_one_of_the_files_has_no_hand_also_without_a_script(monkeypatch, tmp_path, number):
    from watch import hand

    monkeypatch.setitem(hand.PICTURES, ADDRESSES[number], tmp_path / "missing.png")
    html = page(3, "<p>No open listings.</p>", "showHand(1)")
    assert hands(parse(html)) == [] and "/hand" not in html
    # the page's other script may call it all the same
    for moment in moments(html, {"advance": 1500}):
        assert moment.errors == [] and "No open listings." in moment.document.one("body").text


# ---------------------------------------------------------------- only on a normal user's page of open listings


def test_rc37c_c33_the_admins_page_the_sold_page_and_the_login_page_have_nothing_of_it(served):
    from watch import hand

    served.store(row("a1"))
    for answer in (served.get("/"), served.get("/listings"), served.get("/sold"), served.get("/", cookie=None)):
        assert answer.status == 200
        assert hands(answer.document) == [] and hand.SCRIPT not in answer.text
        assert "/hand" not in answer.text and 'id="hand"' not in answer.text


@pytest.mark.parametrize("path", ["/", "/sold"])
def test_rc37c_a_page_that_could_not_be_read_has_no_hand(served, monkeypatch, path):
    with missing_database(served.db, monkeypatch):
        answer = served.get(path)
    assert answer.status == 503 and hands(answer.document) == [] and "/hand" not in answer.text


# ---------------------------------------------------------------- criterion 52: the addresses


def test_rc37c_c52_the_policy_names_the_hands_script_and_allows_our_own_pictures(served):
    from watch import hand

    policy = dict(part.strip().split(" ", 1) for part in served.page().header("content-security-policy").split(";"))
    digest = base64.b64encode(hashlib.sha256(hand.SCRIPT.encode("utf-8")).digest()).decode()
    assert f"'sha256-{digest}'" in policy["script-src"].split() and "'self'" in policy["img-src"].split()
    document = parse(page(2))
    assert hand.SCRIPT in ["".join(script.children) for script in document.all("script")]


@pytest.mark.parametrize("number", NUMBERS)
def test_rc37c_c52_a_picture_is_sent_with_a_session_only(served, number):
    answer = served.get(ADDRESSES[number])
    assert answer.status == 200 and answer.header("content-type") == "image/png"
    assert answer.body == (FOLDER / f"hand{number}.png").read_bytes()
    assert answer.header("cross-origin-resource-policy") == "same-origin"
    for name in ("content-security-policy", "referrer-policy", "x-content-type-options"):
        assert answer.header(name) == served.get("/").header(name)
    for cookie in (None, "madeUpUnknownToken"):
        refused = served.get(ADDRESSES[number], cookie=cookie)
        assert refused.status == 401 and b"PNG" not in refused.body
    assert served.get(ADDRESSES[number], host="evil.example").status == 403
    assert served.logged == []


@pytest.mark.parametrize("path", [
    "/hand4.png", "/hand.png", "/hand-1.png", "/hand3.png/", "/hand3.PNG", "/hand3.png/../db.py", "/hand3.png%00",
    "/%68and3.png", "/watch/hand3.png", "/hand.py", "/../watch/hand3.png",
])
def test_rc37c_c52_no_other_path_gives_a_picture_or_a_file(served, path):
    answer = served.get(path)
    assert answer.status == 404 and b"PNG" not in answer.body and b"import " not in answer.body


def test_rc37c_c52_a_post_to_a_picture_gets_404(served):
    answer = post_form(served.port, ADDRESSES[3], cookie=TOKEN)
    assert answer.status == 404 and b"PNG" not in answer.body


@pytest.mark.parametrize("fault", [missing_database, locked_database, broken_file, older_version])
def test_rc37c_c52_no_picture_is_sent_while_nobody_can_be_checked(served, monkeypatch, fault):
    with fault(served.db, monkeypatch):
        answer = served.get(ADDRESSES[3])
    assert answer.status == 503 and b"PNG" not in answer.body
    (line,) = served.logged
    assert line.startswith("could not check the session (")


def test_rc37c_c52_a_missing_file_gives_404_and_everything_else_works(tmp_path):
    class Without(Running):
        def start(self):
            (self.src / "watch" / "hand2.png").unlink(missing_ok=True)
            super().start()

    database = make_db()
    store(database, row("a1"))
    add_test_login(database)
    server = Without(tmp_path)
    try:
        server.wait_until_serving()
        assert [ask(server.port, address).status for address in ADDRESSES] == [200, 200, 404, 200]
        for path in ("/", "/sold", "/listings", "/status", "/tab-picture.png"):
            assert ask(server.port, path).status == 200, path
        assert "hand" not in server.log.read_text(encoding="utf-8")
    finally:
        server.stop()
    assert "Traceback" not in server.output.read_text()


# ---------------------------------------------------------------- the files


@pytest.mark.parametrize("number", NUMBERS)
def test_rc37c_the_file_is_a_cut_out_hand_without_metadata(number):
    data = (FOLDER / f"hand{number}.png").read_bytes()
    assert len(data) < 120 * 1024
    assert set(png_chunks(data)) <= {"IHDR", "PLTE", "tRNS", "IDAT", "IEND"}
    with Image.open(FOLDER / f"hand{number}.png") as picture:
        assert picture.size == (250, 440)
        alpha = picture.convert("RGBA").getchannel("A")
    # no background, and the wrist reaches the bottom edge, so the hand does not jump when the number changes
    assert alpha.getpixel((0, 0)) == alpha.getpixel((249, 0)) == 0
    assert alpha.crop((0, 439, 250, 440)).getextrema()[1] > 150  # not 255, because the cut has a soft edge


def test_rc37c_the_four_files_are_four_pictures():
    assert len({(FOLDER / f"hand{number}.png").read_bytes() for number in NUMBERS}) == 4
