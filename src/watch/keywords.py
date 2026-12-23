"""Keyword matching for the watch gates, with the position of every match.

This is a deliberate copy of the matching rule in src/matching.py (D45), so the watch
package depends on nothing in the old deal path. tests/test_rc24b_matching_parity.py
fails if the two ever disagree, so any difference has to be a reviewed change (D46).
"""

import unicodedata


def normalize_text(text: str) -> str:
    """NFKC and lowercase, the same transform src/matching.py applies to titles."""
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    return unicodedata.normalize("NFKC", text).lower()


def _is_ascii_alphanumeric(character: str) -> bool:
    return character.isascii() and character.isalnum()


def keyword_spans(normalized_text: str, keyword: str) -> tuple[tuple[int, int], ...]:
    """Every (start, end) where the keyword occurs in already-normalized text, overlaps included."""
    if not isinstance(normalized_text, str) or not isinstance(keyword, str):
        raise TypeError("text and keyword must be strings")
    keyword_text = normalize_text(keyword)
    if not keyword_text.strip():
        return ()

    spans = []
    position = 0
    while True:
        start = normalized_text.find(keyword_text, position)
        if start == -1:
            return tuple(spans)

        end = start + len(keyword_text)
        # Only ASCII letters and digits at the keyword's outer edges need boundaries,
        # so a Japanese keyword is a plain substring match and "hexa" skips "hexagon".
        left_matches = (
            not _is_ascii_alphanumeric(keyword_text[0])
            or start == 0
            or not _is_ascii_alphanumeric(normalized_text[start - 1])
        )
        right_matches = (
            not _is_ascii_alphanumeric(keyword_text[-1])
            or end == len(normalized_text)
            or not _is_ascii_alphanumeric(normalized_text[end])
        )
        if left_matches and right_matches:
            spans.append((start, end))

        # Moving on by one character keeps overlapping occurrences.
        position = start + 1


def compact_text(value: str) -> str:
    """Only the letters and digits, so "NUMBER (N)INE", "Number Nine", and "numbernine" are the same text.

    Accents are dropped (Ê is e), and so is the long vowel mark ー, because sellers also type it as a hyphen.
    """
    decomposed = unicodedata.normalize("NFD", normalize_text(value))
    # U+0300 to U+036F are the accents; Japanese voicing marks lie elsewhere and must stay, since ビ is not ヒ
    plain = unicodedata.normalize("NFC", "".join(char for char in decomposed if not "\u0300" <= char <= "\u036f"))
    return "".join(char for char in plain if char.isalnum() and char != "ー")
