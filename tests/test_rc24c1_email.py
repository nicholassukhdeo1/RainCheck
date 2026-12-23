"""RC-24c1 criteria 1-9: the pure bids email builder in src/watch/bids_email.py.

Names follow test_rc24c1_c<criterion>_<what it checks>.  The builder is imported inside each
test so a missing module fails that test only (collection always succeeds).
The interface the tests assume is written at the top of tests/rc24c1_helpers.py.
"""
import dataclasses
import re
from datetime import date, datetime, timedelta, timezone

import pytest

from rc24b_html import make_listing
from rc24c1_helpers import END_TIME, FOOTER_LINES, html_facts, with_bids_record

RUN_DATE = date(2026, 12, 21)
CREATED_AT = datetime(2026, 12, 21, 10, 5, 0, tzinfo=timezone.utc)  # 1d 3h 5m before END_TIME (13:10 UTC on the 22nd)
NAG_LINE = "REVIEW PAGE MISSING SINCE 2026-11-30, run --ack after checking"
NAG_SUBJECT = "REVIEW PAGE MISSING SINCE 2026-11-30"
UNREADABLE_NAG_LINE = "REVIEW PAGE MISSING SINCE AN UNKNOWN DATE (unreadable marker at /x/marker.json), run --ack after checking"
UNREADABLE_NAG_SUBJECT = "REVIEW PAGE MISSING SINCE AN UNKNOWN DATE"

ROWS = (
    ("t1255454907", 16, 30500),
    ("g1257010302", 5, 23000),
    ("k1256981338", 5, 36000),
    ("u1256991502", 3, 51000),
    ("w1249215095", 3, 1200),
    ("m1257130118", 2, 23),
)


def module():
    import watch.bids_email as bids_email

    return bids_email


def summary(**overrides):
    values = dict(
        listings_read=100, zero_bid_count=92, with_bids_count=8, womens_removed=2, keyword_removed=0,
        gate_error_count=0, passed_count=6, already_emailed_count=0, invalid_count=0, page_cap_reached=False,
    )
    values.update(overrides)
    return module().PageSummary(**values)


def listings(rows=ROWS, **overrides):
    return [make_listing(**with_bids_record(auction_id, bids, price, **overrides)) for auction_id, bids, price in rows]


def photos_for(items):
    from listing_images import PreparedImage

    return {
        item.auction_id: PreparedImage(f"cid-{item.auction_id}", "image/jpeg", b"jpeg-" + item.auction_id.encode())
        for item in items
    }


def build(items=None, photos=None, page=None, **overrides):
    items = listings() if items is None else items
    kwargs = dict(
        brand_name="Rick Owens", run_date=RUN_DATE, created_at=CREATED_AT,
        nag_subject=None, nag_line=None, preview=False, item_types={},
    )
    kwargs.update(overrides)
    return module().build_bids_email(
        items, photos_for(items) if photos is None else photos, page if page is not None else summary(), **kwargs
    )


def lines_of(text):
    return text.splitlines()


# ---------------------------------------------------------------- criterion 1


def test_rc24c1_c1_six_listings_give_the_plural_subject():
    assert build().subject == "RainCheck: 6 listings with bids - Rick Owens - 2026-12-21"


def test_rc24c1_c1_one_listing_gives_the_singular_subject():
    one = listings(ROWS[:1])
    assert build(one, page=summary(passed_count=1)).subject == "RainCheck: 1 listing with bids - Rick Owens - 2026-12-21"


def test_rc24c1_c1_the_result_is_a_frozen_dataclass_with_the_four_documented_fields():
    email = build()
    assert dataclasses.is_dataclass(email)
    assert [f.name for f in dataclasses.fields(email)] == ["subject", "html", "text", "inline_images"]
    with pytest.raises(dataclasses.FrozenInstanceError):
        email.subject = "changed"


# ---------------------------------------------------------------- criterion 2


def test_rc24c1_c2_every_listing_appears_once_in_each_body_in_the_given_order():
    email = build()
    for body in (html_facts(email.html).text, email.text):
        positions = []
        for _id, _bids, price in ROWS:
            # the whole price: "¥23" must not also match the start of "¥23,000"
            found = re.findall(rf"Current price ¥{price:,}(?![\d,])", body)
            assert len(found) == 1, price
            positions.append(re.search(rf"Current price ¥{price:,}(?![\d,])", body).start())
        assert positions == sorted(positions)


def test_rc24c1_c2_a_row_shows_bids_price_end_time_in_jst_time_left_and_a_link():
    items = listings(ROWS[:1])
    email = build(items, page=summary(passed_count=1))
    for body in (html_facts(email.html).text, email.text):
        assert "16 bids" in body
        assert "Current price ¥30,500" in body
        assert "Ends 2026-12-22 22:10 JST (may change)" in body
        assert "Time left when this email was made: 1d 3h 5m" in body
    url = "https://auctions.yahoo.co.jp/jp/auction/t1255454907"
    assert url in html_facts(email.html).links
    assert email.text.count(url) == 1


def test_rc24c1_c2_one_bid_is_written_in_the_singular():
    items = listings([("a1", 1, 5000)])
    email = build(items, page=summary(passed_count=1))
    for body in (html_facts(email.html).text, email.text):
        assert "1 bid" in body
        assert "1 bids" not in body


def test_rc24c1_c2_the_title_link_is_marked_japanese():
    assert html_facts(build().html).lang_ja_titles


def test_rc24c1_c2_the_photo_links_to_the_listing():
    email = build(listings(ROWS[:1]), page=summary(passed_count=1))
    facts = html_facts(email.html)
    # the photo and the title both link to the listing
    assert facts.links.count("https://auctions.yahoo.co.jp/jp/auction/t1255454907") >= 2


# ---------------------------------------------------------------- criterion 3


def test_rc24c1_c3_a_missing_end_time_says_it_is_unavailable():
    items = [make_listing(**with_bids_record("a1", 3, 1000, endTime=None))]
    assert items[0].end_time is None
    email = build(items, page=summary(passed_count=1))
    for body in (html_facts(email.html).text, email.text):
        assert "End time unavailable" in body
        assert "Time left" not in body


@pytest.mark.parametrize("offset", [timedelta(0), timedelta(seconds=-1), timedelta(days=-3)])
def test_rc24c1_c3_an_end_time_at_or_before_created_at_says_it_passed(offset):
    end = (CREATED_AT + offset).astimezone(timezone(timedelta(hours=9))).isoformat()
    items = [make_listing(**with_bids_record("a1", 3, 1000, endTime=end))]
    email = build(items, page=summary(passed_count=1))
    for body in (html_facts(email.html).text, email.text):
        assert "End time passed; check the listing" in body
        assert "Time left" not in body


def test_rc24c1_c3_an_end_time_after_created_at_shows_neither_special_line():
    email = build()
    assert "End time unavailable" not in email.text
    assert "End time passed" not in email.text


# ---------------------------------------------------------------- criterion 4


def test_rc24c1_c4_a_hostile_title_is_escaped_on_one_line_and_adds_no_tag():
    title = 'x<script>alert("hi")</script>\n"quoted" \'single\' & more\tend'
    items = [make_listing(**with_bids_record("a1", 3, 1000, title=title))]
    email = build(items, page=summary(passed_count=1))
    facts = html_facts(email.html)
    assert "script" not in facts.tags
    assert "<script" not in email.html.lower()
    assert "&lt;script&gt;" in email.html
    assert "&quot;quoted&quot;" in email.html
    assert "&#x27;single&#x27;" in email.html
    assert "&amp; more" in email.html
    # the line break and the tab became spaces, in both bodies
    assert "&lt;/script&gt; &quot;quoted&quot;" in email.html
    assert "&amp; more end" in email.html
    assert "</script>\n" not in email.text and "more\tend" not in email.text
    assert '</script> "quoted"' in email.text or "</script> &quot;quoted&quot;" in email.text


def test_rc24c1_c4_a_brand_name_with_a_line_break_gives_a_one_line_subject():
    email = build(brand_name="Rick\nOwens")
    assert email.subject == "RainCheck: 6 listings with bids - Rick Owens - 2026-12-21"
    assert "\n" not in email.subject and "\r" not in email.subject


def test_rc24c1_c4_a_brand_name_with_markup_is_escaped_in_the_html():
    email = build(brand_name="<b>Rick</b>")
    assert "<b>Rick</b>" not in email.html
    assert "&lt;b&gt;Rick&lt;/b&gt;" in email.html


# ---------------------------------------------------------------- criterion 5


def test_rc24c1_c5_every_img_source_is_a_cid_that_matches_exactly_one_inline_image():
    email = build()
    facts = html_facts(email.html)
    sources = [img["src"] for img in facts.imgs]
    assert len(sources) == 6
    assert all(source.startswith("cid:") for source in sources)
    cids = [image.cid for image in email.inline_images]
    for source in sources:
        assert cids.count(source[len("cid:"):]) == 1
    # no inline image is unused, and no cid is referenced twice
    assert sorted(cids) == sorted(source[len("cid:"):] for source in sources)
    assert len(set(sources)) == len(sources)


def test_rc24c1_c5_the_html_has_no_remote_image():
    assert "http://" not in "".join(img.get("src", "") for img in html_facts(build().html).imgs)
    assert not [img for img in html_facts(build().html).imgs if not img["src"].startswith("cid:")]


def test_rc24c1_c5_inline_images_are_exactly_the_photos_of_the_rows_shown():
    items = listings()
    photos = photos_for(items)
    photos["not-in-the-email"] = photos[items[0].auction_id]  # a photo for a listing that is not a row
    email = build(items, photos)
    assert sorted(image.cid for image in email.inline_images) == sorted(f"cid-{i.auction_id}" for i in items)


# ---------------------------------------------------------------- criterion 29 (builder part): no photo


def test_rc24c1_c29_a_listing_without_a_photo_is_a_row_with_photo_unavailable_and_its_link():
    items = listings(ROWS[:3])
    photos = photos_for(items)
    del photos[items[1].auction_id]
    email = build(items, photos, page=summary(passed_count=3))
    facts = html_facts(email.html)
    assert len(facts.imgs) == 2
    assert facts.text.count("Photo unavailable") == 1
    assert email.text.count("Photo unavailable") == 1
    assert "Current price ¥23,000" in facts.text
    assert "https://auctions.yahoo.co.jp/jp/auction/g1257010302" in facts.links
    assert sorted(image.cid for image in email.inline_images) == ["cid-k1256981338", "cid-t1255454907"]


# ---------------------------------------------------------------- criterion 30 (builder part): photo size


def test_rc24c1_c30_photos_are_shown_at_100_by_100_pixels():
    imgs = html_facts(build().html).imgs
    assert imgs and all(img.get("width") == "100" and img.get("height") == "100" for img in imgs)


# ---------------------------------------------------------------- criterion 6


def test_rc24c1_c6_the_footer_counts_the_page_in_plain_words():
    email = build()
    text_lines = lines_of(email.text)
    html_text = html_facts(email.html).text
    for line in FOOTER_LINES:
        assert line in text_lines
        assert line in html_text


def test_rc24c1_c6_the_footer_counts_listings_emailed_before():
    email = build(page=summary(already_emailed_count=4))
    assert "Passed: 6, of which 4 were emailed before." in lines_of(email.text)


def test_rc24c1_c6_gate_errors_and_negative_keywords_are_counted():
    email = build(page=summary(keyword_removed=3, gate_error_count=1, womens_removed=2))
    assert "Removed: 2 women's, 3 negative keyword, 1 gate errors." in lines_of(email.text)


def _extra_lines(**overrides):
    base = set(lines_of(build().text))
    return [line for line in lines_of(build(page=summary(**overrides)).text) if line not in base]


def test_rc24c1_c6_unreadable_records_add_one_footer_line_naming_the_count():
    extra = _extra_lines(invalid_count=3)
    assert len(extra) == 1 and "3" in extra[0]
    assert "3" in html_facts(build(page=summary(invalid_count=3)).html).text


def test_rc24c1_c6_a_reached_page_cap_adds_one_footer_line():
    extra = _extra_lines(page_cap_reached=True)
    assert len(extra) == 1
    assert extra[0].strip()


def test_rc24c1_c6_no_extra_line_when_nothing_was_unreadable_and_the_cap_was_not_reached():
    assert _extra_lines() == []


# ---------------------------------------------------------------- criterion 7


@pytest.mark.parametrize(
    "nag_subject, nag_line",
    [(NAG_SUBJECT, NAG_LINE), (UNREADABLE_NAG_SUBJECT, UNREADABLE_NAG_LINE)],
    ids=["dated", "unreadable"],
)
def test_rc24c1_c7_a_nag_goes_first_in_the_subject_and_in_full_in_both_bodies(nag_subject, nag_line):
    email = build(nag_subject=nag_subject, nag_line=nag_line)
    assert email.subject == f"RainCheck: {nag_subject} - 6 listings with bids - Rick Owens - 2026-12-21"
    assert nag_line in html_facts(email.html).text
    assert nag_line in email.text
    assert "--ack" in email.text


def test_rc24c1_c7_without_a_nag_nothing_mentions_the_review_page():
    email = build()
    for part in (email.subject, email.html, email.text):
        assert "REVIEW PAGE" not in part


def test_rc24c1_c7_the_nag_also_leads_the_nothing_new_subject():
    email = build([], {}, nag_subject=NAG_SUBJECT, nag_line=NAG_LINE)
    assert email.subject == f"RainCheck: {NAG_SUBJECT} - nothing new with bids - Rick Owens - 2026-12-21"


def test_rc24c1_c7_review_latch_nag_subject_is_short_dated_unknown_or_none():
    import watch.review_latch as latch

    failure = latch.ReviewFailure(datetime(2026, 11, 30, 5, 0, tzinfo=timezone.utc), "103538", 1, "PermissionError")
    earlier = latch.ReviewFailure(datetime(2026, 11, 28, 5, 0, tzinfo=timezone.utc), "103538", 2, "PermissionError")
    assert latch.nag_subject(latch.ReviewMarkerState((failure,), False)) == "REVIEW PAGE MISSING SINCE 2026-11-30"
    assert latch.nag_subject(latch.ReviewMarkerState((failure, earlier), False)) == "REVIEW PAGE MISSING SINCE 2026-11-28"
    assert latch.nag_subject(latch.ReviewMarkerState((), True)) == "REVIEW PAGE MISSING SINCE AN UNKNOWN DATE"
    assert latch.nag_subject(latch.ReviewMarkerState((), False)) is None


# ---------------------------------------------------------------- criterion 8


def test_rc24c1_c8_a_preview_subject_starts_with_the_preview_label():
    email = build(preview=True)
    assert email.subject.startswith("RainCheck PREVIEW:")
    assert "6 listings with bids - Rick Owens - 2026-12-21" in email.subject


def test_rc24c1_c8_a_preview_says_so_in_both_bodies_and_that_nothing_was_marked():
    email = build(preview=True)
    for body in (html_facts(email.html).text.lower(), email.text.lower()):
        assert "preview" in body
        assert "repeat" in body
        assert "marked" in body


def test_rc24c1_c8_a_normal_email_is_not_labeled_a_preview():
    email = build()
    assert "PREVIEW" not in email.subject
    assert "preview" not in email.text.lower()


# ---------------------------------------------------------------- criterion 9


def test_rc24c1_c9_a_created_at_without_a_timezone_raises_value_error():
    with pytest.raises(ValueError):
        build(created_at=datetime(2026, 12, 21, 10, 5, 0))


def test_rc24c1_c9_a_naive_created_at_also_fails_for_the_nothing_new_email():
    with pytest.raises(ValueError):
        build([], {}, created_at=datetime(2026, 12, 21, 10, 5, 0))


# ---------------------------------------------------------------- criterion 28 (builder part): nothing new


def test_rc24c1_c28_the_nothing_new_email_has_its_subject_the_footer_and_no_rows_or_photos():
    email = build([], {}, page=summary(passed_count=6, already_emailed_count=6))
    assert email.subject == "RainCheck: nothing new with bids - Rick Owens - 2026-12-21"
    assert "no new listing" in email.text.lower()
    assert "no new listing" in html_facts(email.html).text.lower()
    assert "Passed: 6, of which 6 were emailed before." in lines_of(email.text)
    facts = html_facts(email.html)
    assert facts.imgs == []
    assert email.inline_images == () or list(email.inline_images) == []
    assert "Current price" not in email.text and "Current price" not in facts.text
    assert not [link for link in facts.links if "/auction/" in link]
