"""RC-24b1 parity between src/watch/keywords.py and src/matching.py (criteria 26 and 27, D46).

The only RC-24b test file that imports `matching`; RC-24e deletes it with matching.py.
Both answers come from the real modules.  No case here has an exception list.
"""
import pytest

import matching
from rc24_pages import make_record

WATCH_AND_OLD_CASES = [
    # Full-width ASCII.
    ("ＧＥＯ BASKET", "geo", True),
    ("Rick Owens geo basket", "ＧＥＯ", True),
    # Uppercase.
    ("RICK OWENS GEOBASKET", "rick", True),
    ("rick owens", "RICK", True),
    # ASCII word boundaries.
    ("Rick Owens HEXAGON tee", "hexa", False),
    ("hexagon", "hexa", False),
    ("hexa2", "hexa", False),
    ("2hexa", "hexa", False),
    ("hexa", "hexa", True),
    ("mega lace hexa", "hexa", True),
    ("hexa-mid", "hexa", True),
    ("(hexa)", "hexa", True),
    ("hexagon hexa", "hexa", True),
    ("Rick Owens HEXAGON tee", "ｈｅｘａ", False),
    # Japanese substrings, before any exception list.
    ("ジオバスケット風 スニーカー", "風", True),
    ("風合いの良いレザー", "風", True),
    # NFKC compatibility characters.
    ("ﾚﾃﾞｨｰｽ ジャケット", "レディース", True),
    ("ﬁnal sale", "final", True),
    ("Rick Owens ①", "1", True),
    ("10㌔", "キロ", True),
    ("Ｒｉｃｋ　Ｏｗｅｎｓ", "rick owens", True),
    # Mixed edges.
    ("ageo風", "geo風", False),
    ("a geo風x", "geo風", True),
    ("cafés", "café", True),
    # Blank keywords and an empty title.
    ("Rick Owens", "", False),
    ("Rick Owens", "   ", False),
    ("Rick Owens", "　", False),
    ("", "風", False),
]


def watch_answer(title, keyword):
    import watch.keywords as keywords

    return len(keywords.keyword_spans(keywords.normalize_text(title), keyword)) > 0


def old_answer(title, keyword):
    return matching.title_matches(title, (keyword,), ())


def _case_id(case):
    title, keyword, _expected = case
    return f"{title!r}-{keyword!r}"


@pytest.mark.parametrize("title,keyword,expected", WATCH_AND_OLD_CASES, ids=[_case_id(c) for c in WATCH_AND_OLD_CASES])
def test_rc24b_c26_watch_matcher_agrees_with_matching_py(title, keyword, expected):
    old = old_answer(title, keyword)
    assert old is expected, f"corpus no longer exercises the rule: old answer for {title!r} / {keyword!r} is {old}"
    new = watch_answer(title, keyword)
    assert new is old, f"parity broken for title {title!r} and keyword {keyword!r}: watch={new} old={old}"


FIXTURE_KEYWORDS = ("風", "hexa", "rick", "geo", "ジオバスケット", "drkshdw")


def test_rc24b_c26_fixture_titles_agree_for_every_keyword():
    from rc24b_html import fixture_listings

    listings = fixture_listings()
    assert len(listings) == 100
    for listing in listings:
        for keyword in FIXTURE_KEYWORDS:
            assert watch_answer(listing.title, keyword) is old_answer(listing.title, keyword), (
                f"parity broken for title {listing.title!r} and keyword {keyword!r}"
            )


@pytest.mark.parametrize("title,keyword", [(None, "a"), ("a", None), ("a", 1)])
def test_rc24b_c26_non_string_inputs_raise_type_error_in_both(title, keyword):
    import watch.keywords as keywords

    with pytest.raises(TypeError):
        matching.title_matches(title, (keyword,), ())
    with pytest.raises(TypeError):
        keywords.keyword_spans(keywords.normalize_text(title), keyword)


GATE_CASES = [case for case in WATCH_AND_OLD_CASES if case[1].strip() and case[0]]


@pytest.mark.parametrize("title,keyword,expected", GATE_CASES, ids=[_case_id(c) for c in GATE_CASES])
def test_rc24b_c27_gate_without_exceptions_agrees_with_matching_py(title, keyword, expected):
    from watch.gates import KeywordRule, NegativeKeywordsGate
    from watch.yahoo_source import parse_record

    listing = parse_record(make_record(title=title))
    assert listing is not None
    result = NegativeKeywordsGate((KeywordRule(keyword),)).check(listing)
    assert result.passed is (not old_answer(title, keyword)), (
        f"gate disagrees with matching.title_matches for title {title!r} and keyword {keyword!r}"
    )
    assert old_answer(title, keyword) is expected


def test_rc24b_c27_fixture_titles_agree_through_the_gate():
    from rc24b_html import fixture_listings
    from watch.gates import KeywordRule, NegativeKeywordsGate

    for keyword in FIXTURE_KEYWORDS:
        gate = NegativeKeywordsGate((KeywordRule(keyword),))
        for listing in fixture_listings():
            assert gate.check(listing).passed is (not old_answer(listing.title, keyword)), (
                f"gate disagrees for title {listing.title!r} and keyword {keyword!r}"
            )
