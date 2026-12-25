"""D137: the picture in the browser tab.

The server is real and listens on a free port, never 8734; the database is temporary and made up.
A missing picture is tried on a copy of src/ in a process of its own, so that the real file stays.
"""
import struct
from pathlib import Path

import pytest
from PIL import Image

from rc34b_helpers import HOST, add_test_login, ask, listings, make_db, row, served, serving, store, Clock  # noqa: F401
from rc37a_helpers import EMAIL, WRONG, execute, is_login_page, login, post
from test_rc34b_launchd import Running
from test_rc34b_server import broken_file, locked_database, missing_database, older_version

ROOT = Path(__file__).resolve().parent.parent
PICTURE = ROOT / "src" / "watch" / "tab_picture.png"
ADDRESS = "/tab-picture.png"
LINK = {"rel": "icon", "type": "image/png", "href": ADDRESS}


def assert_has_the_tab_picture(answer):
    """Exactly one link, the picture's, in the head."""
    (link,) = answer.document.all("link")
    assert link.attrs == LINK
    assert link.parent.tag == "head"


def assert_is_the_picture(answer):
    assert answer.status == 200
    assert answer.header("content-type") == "image/png"
    assert answer.body == PICTURE.read_bytes()


# ---------------------------------------------------------------- the pages


@pytest.mark.parametrize("path, session", [("/", True), ("/", False), ("/sold", True), ("/sold?page=9", True)])
def test_d137_every_page_names_the_picture_once_in_its_head(served, path, session):
    served.store(row("a1"))
    answer = served.get(path) if session else served.get(path, cookie=None)
    assert answer.status == 200
    assert_has_the_tab_picture(answer)


def test_d137_the_login_page_names_it_also_with_its_error_lines(served):
    for number in range(10):
        answer = login(served.port, EMAIL, WRONG)
        assert answer.status == 401, number
    assert is_login_page(answer)
    assert_has_the_tab_picture(answer)
    refused = login(served.port, EMAIL, WRONG)
    assert refused.status == 429
    assert_has_the_tab_picture(refused)


@pytest.mark.parametrize("path", ["/", "/sold"])
@pytest.mark.parametrize("fault", [missing_database, locked_database, broken_file, older_version])
def test_d137_the_503_pages_name_it(served, monkeypatch, path, fault):
    with fault(served.db, monkeypatch):
        answer = served.get(path)
    assert answer.status == 503
    assert_has_the_tab_picture(answer)


def test_d137_the_answer_of_listings_is_not_a_page_and_names_nothing(served):
    served.store(row("a1"))
    answer = served.get("/listings")
    assert answer.status == 200 and len(listings(answer.document)) == 1
    assert answer.document.all("link") == []


# ---------------------------------------------------------------- the picture's address


@pytest.mark.parametrize("session", [True, False], ids=["session", "no-session"])
def test_d137_the_picture_is_sent_with_and_without_a_session(served, session):
    answer = served.get(ADDRESS) if session else served.get(ADDRESS, cookie=None)
    assert_is_the_picture(answer)
    assert answer.header("content-length") == str(len(answer.body))
    assert [name for name, _ in answer.pairs if name == "set-cookie"] == []


def test_d137_another_website_cannot_load_the_picture_to_see_that_raincheck_runs_here(served):
    assert served.get(ADDRESS).header("cross-origin-resource-policy") == "same-origin"


def test_d137_the_picture_has_the_headers_of_the_other_answers_and_is_cached_for_a_day_at_most(served):
    answer, page = served.get(ADDRESS), served.get("/")
    assert_is_the_picture(answer)
    for name in ("content-security-policy", "referrer-policy", "x-content-type-options"):
        assert [value for found, value in answer.pairs if found == name] == [page.header(name)], name
    assert "access-control-allow-origin" not in answer.headers
    (caching,) = [value for name, value in answer.pairs if name == "cache-control"]
    words = [word.strip().lower() for word in caching.split(",")]
    ages = [int(word.split("=", 1)[1]) for word in words if word.startswith(("max-age=", "s-maxage="))]
    assert "no-store" in words or "no-cache" in words or (ages and max(ages) <= 86400), caching
    assert "immutable" not in words and "expires" not in answer.headers
    assert page.header("cache-control") == "no-store"


@pytest.mark.parametrize("path", ["/", "/listings", "/status", "/sold", "/login", "/favicon.ico", "/nothing-here"])
@pytest.mark.parametrize("session", [True, False], ids=["session", "no-session"])
def test_d137_every_other_answer_is_still_never_stored(served, path, session):
    answer = served.get(path) if session else served.get(path, cookie=None)
    assert [value for name, value in answer.pairs if name == "cache-control"] == ["no-store"]


@pytest.mark.parametrize("host", ["localhost:8734", "127.0.0.1", "evil.example", "127.0.0.1:8734.evil.example", "", None],
                         ids=str)
def test_d137_another_host_gets_403_and_no_picture(served, host):
    assert_is_the_picture(served.get(ADDRESS))
    answer = served.get(ADDRESS, host=host)
    assert answer.status == 403
    assert b"PNG" not in answer.body and answer.header("content-type") != "image/png"


def test_d137_the_picture_needs_no_database_and_no_session_check(served, monkeypatch):
    import sqlite3

    import db

    def refuse(*args, **kwargs):
        raise AssertionError("the database was used for the picture")

    monkeypatch.setattr(sqlite3, "connect", refuse)
    monkeypatch.setattr(db, "get_session_user", refuse)
    for cookie in ({}, {"cookie": None}):
        assert_is_the_picture(served.get(ADDRESS, **cookie))
    assert served.logged == []


@pytest.mark.parametrize("fault", [missing_database, locked_database, broken_file, older_version])
def test_d137_the_picture_is_sent_while_the_database_cannot_be_used(served, monkeypatch, fault):
    with fault(served.db, monkeypatch):
        assert_is_the_picture(served.get(ADDRESS, cookie=None))
    assert served.logged == []


def test_d137_the_picture_is_sent_at_version_11(monkeypatch):
    database = make_db()
    execute(database, "PRAGMA user_version = 11")
    before = database.read_bytes()
    with serving(monkeypatch, database, Clock()) as server:
        assert_is_the_picture(server.get(ADDRESS))
        assert server.logged == []
    assert database.read_bytes() == before


def test_d137_asking_for_the_picture_is_never_logged(served, capfd):
    served.get(ADDRESS)
    served.get(ADDRESS, cookie=None)
    served.get(ADDRESS, host="evil.example")
    post(served.port, ADDRESS)
    served.get("/tab_picture.png")
    assert served.logged == []
    captured = capfd.readouterr()
    assert captured.out + captured.err == ""


OTHER_PATHS = (
    "/tab_picture.png", "/tab-picture.png/", "/tab-picture.png/..", "/tab-picture.png/../db.py", "/tab-picture",
    "/tab-picture.jpg", "/Tab-Picture.png", "/tab-picture.png%00", "/%74ab-picture.png", "/watch/tab_picture.png",
    "/src/watch/tab_picture.png", "/tab-picture.png/../website_server.py", "/../watch/tab_picture.png",
    "/favicon.ico",
)


@pytest.mark.parametrize("path", OTHER_PATHS)
def test_d137_no_other_path_gives_the_picture_or_a_file(served, path):
    assert_is_the_picture(served.get(ADDRESS))
    for cookie in ({}, {"cookie": None}):
        answer = served.get(path, **cookie)
        assert answer.status == 404
        assert b"PNG" not in answer.body and b"import " not in answer.body


@pytest.mark.parametrize("session", [True, False], ids=["session", "no-session"])
def test_d137_a_post_to_the_picture_gets_404(served, session):
    assert_is_the_picture(served.get(ADDRESS))
    cookie = {} if not session else {"cookie": "madeUpTestSessionToken-0123456789_abcdefghi"}
    answer = post(served.port, ADDRESS, **cookie)
    assert answer.status == 404 and b"PNG" not in answer.body


# ---------------------------------------------------------------- a missing file


class Copied(Running):
    """The real `run` command on a copy of src/, with or without the picture."""

    def __init__(self, tmp_path, *, picture):
        self.picture = picture
        super().__init__(tmp_path)

    def start(self):
        if not self.picture:
            (self.src / "watch" / "tab_picture.png").unlink(missing_ok=True)
        super().start()


@pytest.mark.parametrize("picture", [True, False], ids=["with-the-file", "without-the-file"])
def test_d137_without_the_file_the_address_gives_404_and_every_page_still_works(tmp_path, picture):
    database = make_db()
    store(database, row("a1"))
    add_test_login(database)
    server = Copied(tmp_path, picture=picture)
    try:
        server.wait_until_serving()
        for cookie in ({}, {"cookie": None}):
            answer = ask(server.port, ADDRESS, **cookie)
            if picture:
                assert_is_the_picture(answer)
            else:
                assert answer.status == 404 and b"PNG" not in answer.body
        login_page = ask(server.port, "/", cookie=None)
        assert login_page.status == 200 and is_login_page(login_page)
        for path in ("/", "/sold", "/listings", "/status"):
            assert ask(server.port, path).status == 200, path
        assert_has_the_tab_picture(login_page)
        assert server.process.poll() is None
        log = server.log.read_text(encoding="utf-8")
        # the copy has no config/, so it may log that; nothing about the picture or a failed request
        for unwanted in ("picture", ".png", "a request failed", "FileNotFoundError"):
            assert unwanted not in log, unwanted
    finally:
        server.stop()
    assert "Traceback" not in server.output.read_text()


# ---------------------------------------------------------------- the picture itself


def png_chunks(data):
    """The names of the chunks, read to the end of the file."""
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    names, at = [], 8
    while at < len(data):
        (length,) = struct.unpack(">I", data[at:at + 4])
        names.append(data[at + 4:at + 8].decode("ascii"))
        at += 12 + length
    assert at == len(data) and names[-1] == "IEND", "something follows the picture"
    return names


def test_d137_the_picture_holds_no_metadata_and_is_under_40_kb():
    data = PICTURE.read_bytes()
    assert len(data) < 40 * 1024
    # only what draws the picture: no tEXt, zTXt, iTXt, eXIf, tIME, or a profile
    drawing = {"IHDR", "PLTE", "tRNS", "IDAT", "IEND", "sRGB", "gAMA", "cHRM", "sBIT", "pHYs"}
    assert set(png_chunks(data)) <= drawing


def test_d137_the_picture_is_square_with_a_transparent_corner():
    with Image.open(PICTURE) as picture:
        assert picture.format == "PNG"
        width, height = picture.size
        assert width == height
        alpha = picture.convert("RGBA").getchannel("A")
    corners = [alpha.getpixel((x, y)) for x in (0, width - 1) for y in (0, height - 1)]
    assert 0 in corners, corners
    assert alpha.getextrema()[1] == 255, "the picture itself is not invisible"
