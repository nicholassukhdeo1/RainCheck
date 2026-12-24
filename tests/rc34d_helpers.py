"""Shared helpers for the RC-34d1 tests (bid counts and the order menu), docs/specs/RC-34d-bids-order-sellers.md.

Interface assumptions the spec leaves open, kept in one place:

- `website.most_wanted(rows)` takes a list of rows (mappings with `auction_id`, `price_yen`, and `bid_count`,
  `None` when unknown) that is already in the order of ending soonest, and returns the same rows as a new list.
- The menu's choices are found by their words; the option values, and so what `localStorage` holds, are open.
"""
import json
import shutil
import subprocess
from datetime import timedelta
from types import SimpleNamespace

import pytest

from rc34b_helpers import NOW, ROOT, auction_ids, parse, row

ENDING, WANTED = "ending soonest", "most wanted"  # lowercase since D124 (RC-35b)
HIGHEST, LOWEST, MOST, FEWEST = "highest price", "lowest price", "most bids", "fewest bids"
CHOICES = [WANTED, ENDING, HIGHEST, LOWEST, MOST, FEWEST]  # as the menu lists them
KEY = "raincheck-order"


def listing(auction_id, price, bids, hours, **changes):
    """A website_listings row. `bids` None is a row stored before the upgrade; `hours` None has no end time."""
    if bids is not None:
        changes["bid_count"] = bids
    return row(auction_id, price=price, end=None if hours is None else timedelta(hours=hours), **changes)


# (price, bids, hours to the end); every order of the menu gives a different page
MIXED = {
    "a": (5000, 3, 1), "b": (9000, None, 2), "c": (1000, 10, 3), "d": (9000, 3, 4),
    "e": (20000, 1, 5), "f": (1000, None, None), "g": (7000, 10, 6),
}
ORDERS = {
    ENDING: "abcdegf",
    WANTED: "gdaecbf",
    HIGHEST: "ebdgacf",
    LOWEST: "cfagbde",
    MOST: "cgadebf",
    FEWEST: "eadcgbf",
}


def mixed_rows():
    return [listing(name, *values) for name, values in MIXED.items()]


def moments(html, *steps, storage=None, now=NOW, broken_images=False, url=None):
    """The page's script in Node: one moment after loading, then one after each step (see rc34b_dom.js)."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is not installed, so the page's script cannot be run")
    result = subprocess.run(
        [node, str(ROOT / "tests" / "rc34b_dom.js")],
        input=json.dumps({
            "html": html, "now": int(now.timestamp() * 1000), "steps": list(steps),
            "brokenImages": broken_images, "storage": {} if storage is None else storage, "url": url,
        }),
        capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, f"the page's script failed:\n{result.stderr}"
    made = []
    for moment in json.loads(result.stdout):
        moment["document"] = parse(moment.pop("html"))
        made.append(SimpleNamespace(**moment))
    return made


def order(moment):
    """The auction IDs in the order they are on the page, as one string when each is one letter."""
    ids = auction_ids(moment.document)
    return "".join(ids) if all(len(name) == 1 for name in ids) else ids


def chosen(moment):
    (menu,) = moment.menus
    return menu["chosen"]


def choose(words):
    return {"choose": words}
