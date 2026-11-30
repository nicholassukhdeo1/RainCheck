"""RC-24b1 watch keyword matcher (criteria 21-25, D45).

This file never imports `matching`; the parity test lives in test_rc24b_matching_parity.py.
"""
import ast
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def kw():
    import watch.keywords as keywords

    return keywords


def test_rc24b_c21_normalize_text_applies_nfkc_and_lowercase():
    assert kw().normalize_text("ＨＥＸＡ") == "hexa"
    assert kw().normalize_text("ﾚﾃﾞｨｰｽ") == "レディース"


@pytest.mark.parametrize("value", [None, 1, b"abc", ["a"]])
def test_rc24b_c21_normalize_text_rejects_non_strings(value):
    with pytest.raises(TypeError):
        kw().normalize_text(value)


def test_rc24b_c22_ascii_word_boundaries():
    keywords = kw()
    assert keywords.keyword_spans("hexa hexagon hexa", "hexa") == ((0, 4), (13, 17))
    assert keywords.keyword_spans(keywords.normalize_text("Rick Owens HEXAGON tee"), "hexa") == ()
    assert keywords.keyword_spans("dunk-low", "dunk") == ((0, 4),)
    assert keywords.keyword_spans("dunks", "dunk") == ()
    assert keywords.keyword_spans("2dunk", "dunk") == ()


def test_rc24b_c22_keyword_is_normalized_itself():
    assert kw().keyword_spans("hexa", "ＨＥＸＡ") == ((0, 4),)


def test_rc24b_c23_non_ascii_edges_are_plain_substrings():
    keywords = kw()
    assert keywords.keyword_spans("ジオバスケット風スニーカー", "風") == ((7, 8),)
    assert keywords.keyword_spans("風合い 防風", "風") == ((0, 1), (5, 6))
    assert keywords.keyword_spans("cafés", "café") == ((0, 4),)


def test_rc24b_c23_overlapping_occurrences_are_all_returned():
    assert kw().keyword_spans("ーーー", "ーー") == ((0, 2), (1, 3))


def test_rc24b_c24_each_edge_of_a_mixed_keyword_is_checked_on_its_own():
    keywords = kw()
    assert keywords.keyword_spans("ageo風", "geo風") == ()
    assert keywords.keyword_spans("a geo風x", "geo風") == ((2, 6),)


@pytest.mark.parametrize("keyword", ["", "   ", "　"])
def test_rc24b_c25_blank_keyword_has_no_spans(keyword):
    assert kw().keyword_spans("rick owens", keyword) == ()


@pytest.mark.parametrize("text,keyword", [(None, "a"), (1, "a"), ("a", None), ("a", 1), (b"a", "a")])
def test_rc24b_c25_non_string_arguments_raise_type_error(text, keyword):
    with pytest.raises(TypeError):
        kw().keyword_spans(text, keyword)


def test_rc24b_c25_keywords_module_imports_only_the_standard_library():
    path = ROOT / "src/watch/keywords.py"
    assert path.is_file()
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".", 1)[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "relative imports are not allowed"
            imported.add((node.module or "").split(".", 1)[0])
    assert imported <= set(sys.stdlib_module_names)
    assert "matching" not in imported


def test_rc24b_c25_matching_and_its_tests_are_unchanged_from_the_spec_baseline():
    # ac085e6 is the commit the spec names as the baseline of the copied rule.
    if shutil.which("git") is None:
        pytest.skip("git is not on PATH")
    probe = subprocess.run(["git", "cat-file", "-e", "ac085e6^{commit}"], cwd=ROOT, capture_output=True, timeout=10)
    if probe.returncode != 0:
        pytest.skip("baseline commit ac085e6 is not available in this clone")
    diff = subprocess.run(
        ["git", "diff", "--name-only", "ac085e6", "--", "src/matching.py", "tests/test_matching.py"],
        cwd=ROOT, capture_output=True, text=True, timeout=10,
    )
    assert diff.returncode == 0, diff.stderr
    assert diff.stdout.split() == []
