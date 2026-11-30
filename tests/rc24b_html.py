"""Helpers for RC-24b tests: build listings and shared stages, and parse review pages."""
from html.parser import HTMLParser
from pathlib import Path

from rc24_pages import make_record

FIXTURE = Path(__file__).resolve().parent / "fixtures/rc24/most_bid_rick_owens_2026-11-28.html"
KEYWORD_TITLE = "Rick Owens ジオバスケット風 スニーカー"


def fixture_listings():
    import watch.yahoo_source as source

    return source.parse_page(FIXTURE.read_text(encoding="utf-8")).listings


def make_listing(**overrides):
    """A real Listing built through the parser; keys are Yahoo record keys."""
    from watch.yahoo_source import parse_record

    listing = parse_record(make_record(**overrides))
    assert listing is not None, f"test record was rejected: {overrides}"
    return listing


def category_path(*entries):
    return [{"id": entry_id, "name": name} for entry_id, name in entries]


def shared_gates(tmp_path):
    from watch.pipeline import build_shared_gates
    from rc24b_config import load_test_config

    loaded = load_test_config(tmp_path)
    return build_shared_gates(loaded.config, loaded.config.brands["rick_owens"])


def build_stage(tmp_path, listings, gates=None):
    from watch.pipeline import run_shared_stage

    return run_shared_stage(tuple(listings), gates if gates is not None else shared_gates(tmp_path))


class _ReviewParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.h2 = []
        self.h1 = []
        self.title = []
        self.metas = []
        self.html_attrs = None
        self.script_tags = 0
        self.cards = []
        self._section = None
        self._card = None
        self._capture = None  # [kind, attrs, text parts, tag]
        self._h2_parts = None
        self._h1_parts = None
        self._title_parts = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "html":
            self.html_attrs = attrs
        elif tag == "meta":
            self.metas.append(attrs)
        elif tag == "script":
            self.script_tags += 1
        elif tag == "h1":
            self._h1_parts = []
        elif tag == "title":
            self._title_parts = []
        elif tag == "h2":
            self._h2_parts = []
        elif tag == "article" and attrs.get("class") == "card":
            self._card = {"auction_id": attrs.get("data-auction-id"), "section": self._section, "parts": []}
            self.cards.append(self._card)
        elif self._card is not None and tag == "img":
            self._card["parts"].append({"kind": "img", "attrs": attrs, "text": ""})
        elif self._card is not None and tag in ("p", "a"):
            kind = "a" if tag == "a" else "p." + (attrs.get("class") or "")
            self._capture = [kind, attrs, [], tag]

    def handle_data(self, data):
        for parts in (self._h1_parts, self._h2_parts, self._title_parts):
            if parts is not None:
                parts.append(data)
        if self._capture is not None:
            self._capture[2].append(data)

    def handle_endtag(self, tag):
        if tag == "h1" and self._h1_parts is not None:
            self.h1.append("".join(self._h1_parts))
            self._h1_parts = None
        elif tag == "title" and self._title_parts is not None:
            self.title.append("".join(self._title_parts))
            self._title_parts = None
        elif tag == "h2" and self._h2_parts is not None:
            text = "".join(self._h2_parts)
            self.h2.append(text)
            self._section = text
            self._h2_parts = None
        elif tag == "article":
            self._card = None
        elif self._capture is not None and tag == self._capture[3]:
            kind, attrs, parts, _tag = self._capture
            self._card["parts"].append({"kind": kind, "attrs": attrs, "text": "".join(parts)})
            self._capture = None


def parse_review_page(page_html):
    parser = _ReviewParser()
    parser.feed(page_html)
    parser.close()
    return parser


def card_part(card, kind):
    """The first part of a card with this kind, or None."""
    for part in card["parts"]:
        if part["kind"] == kind:
            return part
    return None


def cards_in(parsed, section_prefix):
    return [card for card in parsed.cards if (card["section"] or "").startswith(section_prefix)]
