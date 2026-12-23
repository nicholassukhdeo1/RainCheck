"""RC-30a: banned and trusted sellers (docs/specs/RC-30-chrome-hearts.md, D97 to D99).

Test names carry the acceptance criterion they cover (c1 to c13, and the seller parts of c22 and c23).
The command of criteria 9 and 10 is in tests/test_rc30a_seller_hash.py.

Every seller ID here is made up. Yahoo's pages, the sender, and the photos are fakes, and the database is a
fresh temporary file, so nothing touches the network.
"""
import contextlib
import datetime
import hashlib
import io
import itertools
import logging
import re
import shutil
import sqlite3
import subprocess
import traceback
from datetime import timedelta
from pathlib import Path

import pytest

from rc24b_config import config_data, install_test_config, render_toml, write_config
from rc24b_html import card_part, cards_in, category_path, make_listing, parse_review_page
from rc24c1_helpers import (
    NOW, PhotoFactory, Sender, db_rows, html_facts, patch_photos, patch_sender, with_bids_record,
)
from rc24_pages import make_page, make_record

ROOT = Path(__file__).resolve().parent.parent
RICK, KAPITAL = "103538", "106095"
BANNED = "Zq7BannedOneMadeUpSellerAbc12"
BANNED_2 = "Yx8BannedTwoMadeUpSellerDef34"
TRUSTED = "Wv9TrustedMadeUpSellerGhi5678"
NORMAL = "Ut6NormalMadeUpSellerJkl90123"
ALL_IDS = (BANNED, BANNED_2, TRUSTED, NORMAL)
SKIPPED = "trusted seller, skipped: "
SELLER_SECTION = "Removed by seller"
WOMENS_PATH = category_path((23288, "レディースファッション"))
FASHION = category_path((0, "オークション"), (23000, "ファッション"))


def digest(seller_id):
    return hashlib.sha256(seller_id.encode("utf-8")).hexdigest()


def entry(seller_id, note="made-up seller"):
    return {"id_sha256": digest(seller_id), "note": note, "added": datetime.date(2026, 12, 23)}


BAN_ENTRIES = [entry(BANNED, "replica seller 1"), entry(BANNED_2, "replica seller 2")]


def data_with(*, banned=None, trusted=None, kapital=True):
    """The RC-24b test config, plus seller lists; `trusted` maps a brand key to its entries."""
    data = config_data()
    if kapital:
        data["brands"]["kapital"] = {"name": "Kapital", "yahoo_brand_id": KAPITAL}
    if banned is not None:
        data["banned_sellers"] = banned
    for key, entries in (trusted or {}).items():
        data["brands"][key]["trusted_sellers"] = entries
    return data


def load(tmp_path, data):
    from watch.config import load_watch_config

    return load_watch_config(write_config(tmp_path / "rc30a.toml", render_toml(data))).config


def gates_for(tmp_path, data, brand="rick_owens"):
    from watch.pipeline import build_shared_gates

    config = load(tmp_path, data)
    return build_shared_gates(config, config.brands[brand])


def seller(seller_id):
    return {} if seller_id is None else {"seller": {"userId": seller_id}}


def listing(seller_id=NORMAL, **fields):
    return make_listing(**{**seller(seller_id), **fields})


def run_stage(gates, *listings):
    from watch.pipeline import run_shared_stage

    return run_shared_stage(listings, gates)


def results_of(verdict):
    return {result.gate: result for result in verdict.results}


# ---------------------------------------------------------------- the hash


@pytest.mark.parametrize("seller_id", [BANNED, "abcDEF", " padded ", "ビズビム"])
def test_rc30a_c1_the_hash_is_sha256_of_the_id_exactly_as_given(seller_id):
    from watch.sellers import seller_hash

    assert seller_hash(seller_id) == digest(seller_id)


# ---------------------------------------------------------------- criteria 1 and 2: the ban


def banned_gate():
    from watch.gates import BannedSellerGate

    return BannedSellerGate({digest(BANNED): "replica seller 1"})


@pytest.mark.parametrize("seller_id, passed, reason", [
    (BANNED, False, "banned seller: replica seller 1"),
    (NORMAL, True, "seller not banned"),
    (None, False, "seller unknown"),
])
def test_rc30a_c1_c3_the_banned_seller_gate(seller_id, passed, reason):
    result = banned_gate().check(listing(seller_id))
    assert (result.gate, result.passed, result.reason, result.error) == ("banned_seller", passed, reason, False)


@pytest.mark.parametrize("index", [0, 1, len(BANNED) - 3])
def test_rc30a_c2_one_letter_in_the_other_case_is_not_banned(index):
    assert BANNED[index].isalpha()
    changed = BANNED[:index] + BANNED[index].swapcase() + BANNED[index + 1:]
    result = banned_gate().check(listing(changed))
    assert (result.passed, result.reason) == (True, "seller not banned")


# ---------------------------------------------------------------- criterion 3: which brands get the gate


@pytest.mark.parametrize("brand", ["rick_owens", "kapital"])
def test_rc30a_c3_one_ban_removes_that_seller_and_an_unknown_one_for_every_brand(tmp_path, brand):
    gates = gates_for(tmp_path, data_with(banned=[entry(BANNED, "replica seller 1")]), brand)
    assert gates[-1].name == "banned_seller"
    stage = run_stage(
        gates, listing(BANNED, auctionId="ban"), listing(None, auctionId="unk"), listing(NORMAL, auctionId="ok")
    )
    found = {v.listing.auction_id: (v.passed, results_of(v)["banned_seller"].reason) for v in stage.verdicts}
    assert found == {
        "ban": (False, "banned seller: replica seller 1"),
        "unk": (False, "seller unknown"),
        "ok": (True, "seller not banned"),
    }


@pytest.mark.parametrize("banned", [None, []], ids=["absent", "empty"])
def test_rc30a_c3_with_no_entries_no_brand_has_the_gate(tmp_path, banned):
    config = load(tmp_path, data_with(banned=banned))
    assert config.banned_sellers == ()
    assert all(brand.trusted_sellers == () for brand in config.brands.values())
    from watch.pipeline import build_shared_gates

    for brand in config.brands.values():
        assert "banned_seller" not in [gate.name for gate in build_shared_gates(config, brand)]


def test_rc30a_c3_the_lists_load_as_tuples_of_entries(tmp_path):
    config = load(tmp_path, data_with(banned=BAN_ENTRIES, trusted={"rick_owens": [entry(TRUSTED, "store")]}))
    assert isinstance(config.banned_sellers, tuple)
    trusted = config.brands["rick_owens"].trusted_sellers
    assert isinstance(trusted, tuple)
    assert [(item.id_sha256, item.note) for item in config.banned_sellers] == [
        (digest(BANNED), "replica seller 1"), (digest(BANNED_2), "replica seller 2")
    ]
    assert (trusted[0].id_sha256, trusted[0].note, trusted[0].added) == (
        digest(TRUSTED), "store", datetime.date(2026, 12, 23)
    )
    assert config.brands["kapital"].trusted_sellers == ()


# ---------------------------------------------------------------- criteria 4 to 6: the trusted seller


LONG_KEYWORD = "k" * 40
MINIMUM = 1_000_000


def strict_data(*, trusted=True):
    """Rick Owens with every optional gate, so one listing can fail all four of the older ones."""
    data = data_with(banned=BAN_ENTRIES, trusted={"rick_owens": [entry(TRUSTED)]} if trusted else None)
    brand = data["brands"]["rick_owens"]
    brand["name_searches"] = ["DRKSHDW"]
    brand["min_price_yen"] = MINIMUM
    return data


def doomed(seller_id=TRUSTED, **fields):
    """Women's category, a skip word, outside the clothing sections, and below the minimum price."""
    return listing(seller_id, **{"title": "風 ring", "price": 11273, "bidCount": 1, "categoryPath": WOMENS_PATH, **fields})


OLDER_GATES = ("not_womens", "negative_keywords", "min_price", "name_match")


def test_rc30a_c4_every_gate_of_a_brand_with_trusted_sellers_keeps_its_name(tmp_path):
    names = [gate.name for gate in gates_for(tmp_path, strict_data())]
    assert names == [*OLDER_GATES, "item_type", "banned_seller"]


def test_rc30a_c4_a_trusted_listing_with_one_bid_passes_and_each_skipped_gate_says_so(tmp_path):
    (other,) = run_stage(gates_for(tmp_path, strict_data()), doomed(NORMAL)).verdicts
    original = results_of(other)
    assert [original[name].passed for name in OLDER_GATES] == [False] * 4

    (verdict,) = run_stage(gates_for(tmp_path, strict_data()), doomed()).verdicts
    assert verdict.passed
    skipped = results_of(verdict)
    for name in OLDER_GATES:
        assert (skipped[name].passed, skipped[name].error) == (True, False)
        assert skipped[name].reason == (SKIPPED + original[name].reason)[:80]
    assert skipped["banned_seller"].reason == "seller not banned"


def test_rc30a_c4_a_trusted_listing_with_no_bids_is_dropped_before_any_gate(tmp_path):
    stage = run_stage(gates_for(tmp_path, strict_data()), doomed(bidCount=0))
    assert (stage.verdicts, stage.prefilter.zero_bid_count, stage.prefilter.with_bids) == ((), 1, ())


class _Fixed:
    name = "fixed"

    def __init__(self, passed=True, reason="original reason", raises=None):
        self.passed, self.reason, self.raises = passed, reason, raises

    def check(self, item):
        from watch.gates import GateResult

        if self.raises is not None:
            raise self.raises
        return GateResult(self.name, self.passed, self.reason)


def wrapped(**fields):
    from watch.gates import TrustedSellerGate

    return TrustedSellerGate(_Fixed(**fields), frozenset({digest(TRUSTED)}))


def test_rc30a_c4_the_wrapper_turns_a_trusted_failure_into_a_pass_of_the_same_gate():
    result = wrapped(passed=False).check(listing(TRUSTED))
    assert (result.gate, result.passed, result.reason, result.error) == ("fixed", True, SKIPPED + "original reason", False)
    assert wrapped().name == "fixed"


def test_rc30a_c6_the_wrapper_keeps_an_error_result_as_a_failure():
    from watch.gates import GateResult, TrustedSellerGate

    failed = GateResult("fixed", False, "error: ValueError", error=True)

    class ReturnsAnError:
        name = "fixed"

        def check(self, item):
            return failed

    assert TrustedSellerGate(ReturnsAnError(), frozenset({digest(TRUSTED)})).check(listing(TRUSTED)) == failed


def test_rc30a_c4_the_wrapper_leaves_a_trusted_pass_as_it_is():
    result = wrapped(reason="fine already").check(listing(TRUSTED))
    assert (result.passed, result.reason) == (True, "fine already")


@pytest.mark.parametrize("length, cut", [(55, False), (56, True), (80, True)])
def test_rc30a_c7_a_skipped_reason_is_cut_to_80_characters(length, cut):
    result = wrapped(passed=False, reason="r" * length).check(listing(TRUSTED))
    assert result.reason == (SKIPPED + "r" * length)[:80]
    assert len(result.reason) == (80 if cut else 25 + length)


@pytest.mark.parametrize("seller_id", [NORMAL, None, TRUSTED.lower()])
def test_rc30a_c5_the_wrapper_has_no_effect_on_any_other_seller(seller_id):
    result = wrapped(passed=False).check(listing(seller_id))
    assert (result.passed, result.reason) == (False, "original reason")


def test_rc30a_c5_the_bypass_belongs_only_to_the_brand_that_lists_the_seller(tmp_path):
    data = strict_data()
    data["brands"]["kapital"]["min_price_yen"] = MINIMUM
    (verdict,) = run_stage(gates_for(tmp_path, data, "kapital"), doomed()).verdicts
    assert not verdict.passed
    found = results_of(verdict)
    assert [found[name].passed for name in ("not_womens", "min_price")] == [False, False]
    assert not any(result.reason.startswith(SKIPPED) for result in verdict.results)


def test_rc30a_c6_the_wrapper_lets_an_exception_through_to_run_gates():
    from watch.gates import run_gates

    gate = wrapped(raises=KeyError("boom"))
    with pytest.raises(KeyError):
        gate.check(listing(TRUSTED))
    (verdict,) = run_gates([listing(TRUSTED)], [gate])
    (result,) = verdict.results
    assert (result.passed, result.error, result.reason) == (False, True, "error: KeyError")
    assert not verdict.passed


def break_gate(monkeypatch, class_name):
    import watch.gates

    def check(self, item):
        raise KeyError("boom")

    monkeypatch.setattr(getattr(watch.gates, class_name), "check", check)


def test_rc30a_c6_a_gate_that_raises_on_a_trusted_listing_fails_it_in_the_pipeline(monkeypatch, tmp_path):
    break_gate(monkeypatch, "NotWomensGate")
    stage = run_stage(gates_for(tmp_path, strict_data()), doomed())
    (verdict,) = stage.verdicts
    result = results_of(verdict)["not_womens"]
    assert (result.passed, result.error, result.reason) == (False, True, "error: KeyError")
    assert not verdict.passed
    assert stage.error_count == 1


# ---------------------------------------------------------------- criterion 8: the config


def test_rc30a_c8_the_longest_allowed_notes_and_a_long_japanese_note_load(tmp_path):
    forty = ("a" * 19 + " ") * 2
    notes = [forty[:39] + "!", "a" * 19, "あ" * 30]
    banned = [entry(f"{BANNED}{number}", note) for number, note in enumerate(notes)]
    assert [item.note for item in load(tmp_path, data_with(banned=banned)).banned_sellers] == notes


def test_rc30a_c8_one_hash_may_be_trusted_by_two_brands(tmp_path):
    trusted = {"rick_owens": [entry(TRUSTED)], "kapital": [entry(TRUSTED)]}
    config = load(tmp_path, data_with(banned=BAN_ENTRIES, trusted=trusted))
    assert [len(brand.trusted_sellers) for brand in config.brands.values()] == [1, 1]


def assert_rejected(tmp_path, data, where):
    from watch.config import WatchConfigError

    # the control: without it, a loader that does not know these settings at all would pass this test
    load(tmp_path, data_with(banned=BAN_ENTRIES, trusted={"rick_owens": [entry(TRUSTED)]}))
    with pytest.raises(WatchConfigError, match=where) as caught:
        load(tmp_path, data)
    return str(caught.value)


def _lists(bad):
    """The bad entry once in the banned list and once in a brand's trusted list."""
    return [
        ("banned_sellers", data_with(banned=[bad])),
        ("trusted_sellers", data_with(trusted={"rick_owens": [bad]})),
    ]


GOOD = entry(NORMAL)
BAD_ENTRIES = {
    "hash-63": {**GOOD, "id_sha256": "a" * 63},
    "hash-65": {**GOOD, "id_sha256": "a" * 65},
    "hash-uppercase": {**GOOD, "id_sha256": "A" * 64},
    "hash-not-hex": {**GOOD, "id_sha256": "g" * 64},
    "hash-newline": {**GOOD, "id_sha256": "a" * 64 + "\n"},
    "hash-empty": {**GOOD, "id_sha256": ""},
    "note-empty": {**GOOD, "note": ""},
    "note-blank": {**GOOD, "note": "   "},
    "note-41": {**GOOD, "note": ("abcde " * 7)[:41]},
    "note-20-letters-and-digits": {**GOOD, "note": "seller " + "Ab1" * 6 + "Cd"},
    "no-hash": {key: value for key, value in GOOD.items() if key != "id_sha256"},
    "no-note": {key: value for key, value in GOOD.items() if key != "note"},
    "no-added": {key: value for key, value in GOOD.items() if key != "added"},
    "added-as-text": {**GOOD, "added": "2026-12-23"},
    "unknown-key": {**GOOD, "seller_id": "x"},
}


@pytest.mark.parametrize("which", [0, 1], ids=["banned", "trusted"])
@pytest.mark.parametrize("name", list(BAD_ENTRIES))
def test_rc30a_c8_a_bad_entry_is_rejected(tmp_path, name, which):
    where, data = _lists(BAD_ENTRIES[name])[which]
    assert_rejected(tmp_path, data, where)


@pytest.mark.parametrize("field", ["id_sha256", "note"])
def test_rc30a_c8_an_id_pasted_into_an_entry_is_rejected_without_being_echoed(tmp_path, field):
    message = assert_rejected(tmp_path, data_with(banned=[{**GOOD, field: BANNED}]), "banned_sellers")
    assert BANNED not in message


ENTRY = f'[[banned_sellers]]\nid_sha256 = "{"a" * 64}"\nnote = "made up"\nadded = 2026-12-23\n'


@pytest.mark.parametrize("before, after", [
    ("", ENTRY.replace("a" * 64, BANNED)),
    ("", ENTRY.replace("made up", BANNED)),
    ("", ENTRY.replace("2026-12-23", f'"{BANNED}"')),
    (f'banned_sellers = ["{BANNED}"]\n', ""),
    ("", ENTRY + f'{BANNED} = "x"\n'),
    (f'{BANNED} = "x"\n', ""),
    ("", f'[brands.{BANNED}]\nname = "x"\n'),
    ("", f"[{BANNED}]\n[{BANNED}]\n"),
    ("", ENTRY.replace(f'"{"a" * 64}"', BANNED)),
], ids=["hash", "note", "added", "bare-list", "entry-key", "top-key", "brand-key", "table-twice", "no-quotes"])
def test_rc30a_c8_a_pasted_id_is_in_neither_the_error_nor_its_traceback(tmp_path, before, after):
    from watch.config import WatchConfigError, load_watch_config

    path = write_config(tmp_path / "w.toml", before + render_toml(config_data()) + "\n" + after)
    with pytest.raises(WatchConfigError) as caught:
        load_watch_config(path)
    # what Python prints when nothing catches the error, chained errors included
    assert BANNED not in "".join(traceback.format_exception(caught.value))


def test_rc30a_c8_an_ordinary_typo_is_still_named(tmp_path):
    message = assert_rejected(tmp_path, data_with(banned=[{**GOOD, "ntoe": "x"}]), "banned_sellers")
    assert "banned_sellers[0].ntoe" in message


@pytest.mark.parametrize("data, where", [
    (data_with(banned=[entry(BANNED), entry(BANNED, "again")]), "banned_sellers"),
    (data_with(trusted={"rick_owens": [entry(TRUSTED), entry(TRUSTED, "again")]}), "trusted_sellers"),
], ids=["banned", "trusted"])
def test_rc30a_c8_a_hash_repeated_in_one_list_is_rejected(tmp_path, data, where):
    assert_rejected(tmp_path, data, where)


@pytest.mark.parametrize("brand", ["rick_owens", "kapital"])
def test_rc30a_c8_a_hash_both_banned_and_trusted_by_any_brand_is_rejected(tmp_path, brand):
    data = data_with(banned=[entry(BANNED)], trusted={brand: [entry(BANNED)]})
    assert_rejected(tmp_path, data, "sellers")


# ---------------------------------------------------------------- whole runs


def record(auction_id, seller_id=NORMAL, *, bids=2, price=20000, title=None, **fields):
    return with_bids_record(
        auction_id, bids, price, title=title or f"title {auction_id}", **{**seller(seller_id), **fields}
    )


@pytest.fixture
def run_env(monkeypatch, tmp_path):
    """Runs the real watch_run.main with Yahoo, the photos, and send_email replaced."""
    import db
    import watch.yahoo_source as source
    import watch_run

    ticks = itertools.count()
    monkeypatch.setattr(watch_run, "_utc_now", lambda: NOW + timedelta(seconds=next(ticks)))
    monkeypatch.delenv("RAINCHECK_DRY_RUN", raising=False)
    pages = {}
    monkeypatch.setattr(
        source, "fetch_page", lambda url: make_page(pages[re.search(r"brand_id=(\d+)", url).group(1)])
    )
    sender = patch_sender(monkeypatch, Sender())
    patch_photos(monkeypatch, PhotoFactory())
    with contextlib.redirect_stdout(io.StringIO()):
        db.init_db()

    class Env:
        def install(self, data):
            install_test_config(monkeypatch, tmp_path, render_toml(data))

    env = Env()
    env.pages, env.sender, env.run, env.db = pages, sender, watch_run.main, Path(db.get_db_path())
    return env


ALL_BRANDS = ["--all-brands", "--email"]
ONE_BRAND = ["--yahoo-brand-id", RICK, "--email"]


def brand_footer(email, name):
    return next(line for line in email.text.splitlines() if line.startswith(f"{name}: "))


def footer(email):
    """The last block of the text body."""
    return email.text.rstrip("\n").split("\n\n")[-1]


def mixed_pages():
    """Rick Owens: 3 banned, 2 unknown, 1 trusted with a skip word, 1 ordinary. Kapital: nothing to say."""
    return {
        RICK: [
            record("ban1", BANNED), record("ban2", BANNED_2), record("ban3", BANNED),
            record("unk1", None), record("unk2", None),
            record("ok1", NORMAL),
            # last, because a Yahoo page is sorted by bid count and this one has the fewest
            record("tru1", TRUSTED, bids=1, title="title 風 tru1"),
        ],
        KAPITAL: [record("kap1", NORMAL)],
    }


def mixed_config():
    return data_with(banned=BAN_ENTRIES, trusted={"rick_owens": [entry(TRUSTED, "trusted store 1")]})


def emailed_ids(email):
    return sorted(re.findall(r"/jp/auction/(\w+)$", email.text, re.MULTILINE))


def test_rc30a_c7_a_run_with_a_trusted_survivor_is_stored_with_short_reasons(run_env):
    data = data_with(banned=BAN_ENTRIES, trusted={"rick_owens": [entry(TRUSTED)]}, kapital=False)
    data["brands"]["rick_owens"]["negative_keywords"] = [
        {"keyword": LONG_KEYWORD, "reason": "long on purpose", "added": datetime.date(2026, 12, 23)}
    ]
    run_env.install(data)
    run_env.pages[RICK] = [record("tru1", TRUSTED, bids=1, title=f"title {LONG_KEYWORD}")]

    assert run_env.run(ONE_BRAND) == 0
    assert db_rows(run_env.db, "SELECT survivor_count, with_bids_count FROM watch_runs") == [(1, 1)]
    rows = db_rows(run_env.db, "SELECT gate, passed, error, reason FROM watch_gate_results")
    stored = {gate: (passed, error, reason) for gate, passed, error, reason in rows}
    assert stored["negative_keywords"] == (1, 0, f"{SKIPPED}negative keyword {LONG_KEYWORD}"[:80])
    assert all(len(reason) <= 80 for _, _, reason in stored.values())
    assert emailed_ids(run_env.sender.calls[0]) == ["tru1"]


def test_rc30a_c4_a_run_drops_a_trusted_listing_with_no_bids(run_env):
    run_env.install(mixed_config())
    run_env.pages.update({RICK: [record("tru1", TRUSTED, bids=1), record("tru0", TRUSTED, bids=0)], KAPITAL: []})
    assert run_env.run(ALL_BRANDS) == 0
    assert emailed_ids(run_env.sender.calls[0]) == ["tru1"]
    assert db_rows(run_env.db, "SELECT DISTINCT auction_id FROM watch_gate_results") == [("tru1",)]
    assert db_rows(run_env.db, "SELECT zero_bid_count FROM watch_runs WHERE yahoo_brand_id = ?", (RICK,)) == [(1,)]


def test_rc30a_c6_a_run_stores_the_error_of_a_trusted_listing_and_does_not_email_it(run_env, monkeypatch):
    break_gate(monkeypatch, "NotWomensGate")
    run_env.install(data_with(banned=BAN_ENTRIES, trusted={"rick_owens": [entry(TRUSTED)]}, kapital=False))
    run_env.pages[RICK] = [record("tru1", TRUSTED)]
    run_env.run(ONE_BRAND)
    assert db_rows(
        run_env.db, "SELECT passed, error, reason FROM watch_gate_results WHERE gate = 'not_womens'"
    ) == [(0, 1, "error: KeyError")]
    assert db_rows(run_env.db, "SELECT survivor_count FROM watch_runs") == [(0,)]
    (sent,) = run_env.sender.calls
    assert emailed_ids(sent) == []


# ---------------------------------------------------------------- criterion 11: no ID anywhere


def database_text(path):
    conn = sqlite3.connect(path)
    try:
        tables = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        assert "watch_gate_results" in tables
        return "\n".join(repr(row) for table in tables for row in conn.execute(f'SELECT * FROM "{table}"'))
    finally:
        conn.close()


@pytest.mark.parametrize("argv", [ALL_BRANDS, ONE_BRAND, ["--all-brands", "--preview"]], ids=["daily", "one", "preview"])
def test_rc30a_c11_no_seller_id_appears_anywhere(run_env, capsys, caplog, argv):
    import watch.review_page as review_page

    caplog.set_level(logging.DEBUG)
    run_env.install(mixed_config())
    run_env.pages.update(mixed_pages())

    assert run_env.run(argv) == 0
    captured = capsys.readouterr()
    places = {"stdout": captured.out, "stderr": captured.err, "log": caplog.text}
    if "--preview" not in argv:
        (sent,) = run_env.sender.calls
        assert {"ok1", "tru1"} <= set(emailed_ids(sent))
        assert not {"ban1", "ban2", "ban3", "unk1", "unk2"} & set(emailed_ids(sent))
        pages = list(Path(review_page.REVIEW_DIR).glob("*.html"))
        assert pages
        places |= {
            "subject": sent.subject, "email html": sent.html, "email text": sent.text,
            "review pages": "".join(page.read_text(encoding="utf-8") for page in pages),
            "database": database_text(run_env.db),
        }
        assert "banned seller: replica seller 1" in places["database"]
    else:
        assert "tru1" in captured.out and "ban1" not in captured.out
    for where, text in places.items():
        for seller_id in ALL_IDS:
            assert seller_id.lower() not in text.lower(), f"a seller ID appears in {where}"


# ---------------------------------------------------------------- criterion 12: the review page


def test_rc30a_c12_the_review_page_shows_banned_and_unknown_sellers_and_no_trusted_one(tmp_path):
    from watch.review_page import render_review_page

    stage = run_stage(
        gates_for(tmp_path, mixed_config()),
        listing(BANNED, auctionId="ban1", title="banned <coat>", imageUrl="https://img.example.test/ban1.jpg"),
        listing(None, auctionId="unk1", title="unknown coat", imageUrl="https://img.example.test/unk1.jpg"),
        listing(TRUSTED, auctionId="tru1", title="風 trusted coat"),
        listing(NORMAL, auctionId="ok1", title="ordinary coat"),
    )
    page = render_review_page(stage, yahoo_brand_id=RICK, started_at=NOW)
    parsed = parse_review_page(page)
    cards = {card["auction_id"]: card for card in cards_in(parsed, SELLER_SECTION)}
    assert sorted(cards) == ["ban1", "unk1"]
    assert [card["auction_id"] for card in parsed.cards if card["auction_id"] == "tru1"] == []
    for auction_id, title, reason in (
        ("ban1", "banned <coat>", "banned seller: replica seller 1"),
        ("unk1", "unknown coat", "seller unknown"),
    ):
        card = cards[auction_id]
        assert card_part(card, "p.reason")["text"] == reason
        assert card_part(card, "p.title")["text"] == title
        assert card_part(card, "img")["attrs"]["src"] == f"https://img.example.test/{auction_id}.jpg"


def test_rc30a_c12_a_page_with_only_a_banned_seller_does_not_say_that_nothing_was_removed(tmp_path):
    from watch.review_page import render_review_page

    gates = gates_for(tmp_path, data_with(banned=BAN_ENTRIES))
    for seller_id, nothing in ((BANNED, False), (NORMAL, True)):
        page = render_review_page(run_stage(gates, listing(seller_id)), yahoo_brand_id=RICK, started_at=NOW)
        assert ("Nothing was removed" in page) is nothing


def test_rc30a_c12_a_run_writes_the_seller_cards_to_its_review_page(run_env):
    import watch.review_page as review_page

    run_env.install(mixed_config())
    run_env.pages.update(mixed_pages())
    assert run_env.run(ALL_BRANDS) == 0
    (path,) = Path(review_page.REVIEW_DIR).glob(f"*-{RICK}.html")
    parsed = parse_review_page(path.read_text(encoding="utf-8"))
    assert sorted(card["auction_id"] for card in cards_in(parsed, SELLER_SECTION)) == [
        "ban1", "ban2", "ban3", "unk1", "unk2"
    ]


# ---------------------------------------------------------------- criterion 22: the footer's seller counts


def assert_seller_counts(line):
    assert re.search(r"\b3 [^.,;0-9]*banned sellers", line), line
    assert re.search(r"\b2 [^.,;0-9]*seller unknown", line), line
    assert re.search(r"\b1 [^.,;0-9]*trusted seller", line), line


def test_rc30a_c22_the_daily_footer_counts_each_kind_of_seller_on_its_brands_line(run_env):
    run_env.install(mixed_config())
    run_env.pages.update(mixed_pages())
    assert run_env.run(ALL_BRANDS) == 0
    (sent,) = run_env.sender.calls
    rick = brand_footer(sent, "Rick Owens")
    assert_seller_counts(rick)
    # the trusted listing's skip word is not a removal
    assert "0 negative keyword" in rick and "Passed: 2," in rick
    assert rick in html_facts(sent.html).text
    kapital = brand_footer(sent, "Kapital")
    for words in ("banned sellers", "seller unknown", "trusted seller"):
        assert words not in kapital


def test_rc30a_c22_the_one_brand_footer_counts_each_kind_of_seller(run_env):
    run_env.install(mixed_config())
    run_env.pages.update(mixed_pages())
    assert run_env.run(ONE_BRAND) == 0
    (sent,) = run_env.sender.calls
    assert_seller_counts(footer(sent))


@pytest.mark.parametrize("argv", [ALL_BRANDS, ONE_BRAND], ids=["daily", "one"])
def test_rc30a_c22_a_seller_count_of_zero_is_left_out(run_env, argv):
    run_env.install(mixed_config())
    run_env.pages.update({RICK: [record("ok1", NORMAL)], KAPITAL: [record("kap1", NORMAL)]})
    assert run_env.run(argv) == 0
    (sent,) = run_env.sender.calls
    assert emailed_ids(sent)
    for words in ("banned sellers", "seller unknown", "trusted seller"):
        assert words not in footer(sent)


def test_rc30a_c22_a_ban_gate_that_raises_is_counted_as_an_error_not_a_removal(run_env, monkeypatch):
    run_env.install(data_with(banned=BAN_ENTRIES, kapital=False))
    run_env.pages[RICK] = [record("ban1", BANNED), record("unk1", None)]
    break_gate(monkeypatch, "BannedSellerGate")
    run_env.run(ALL_BRANDS)
    (sent,) = run_env.sender.calls
    line = brand_footer(sent, "Rick Owens")
    assert "2 gate errors" in line
    assert "banned sellers" not in line and "seller unknown" not in line


def test_rc30a_c22_a_trusted_listing_with_a_gate_error_is_counted_as_neither_removed_nor_passed(run_env, monkeypatch):
    run_env.install(data_with(trusted={"rick_owens": [entry(TRUSTED)]}, kapital=False))
    # 風 makes one gate skip while another raises
    run_env.pages[RICK] = [record("tru1", TRUSTED, title="title 風 tru1")]
    break_gate(monkeypatch, "NotWomensGate")
    run_env.run(ALL_BRANDS)
    (sent,) = run_env.sender.calls
    line = brand_footer(sent, "Rick Owens")
    assert "1 gate errors" in line and "0 women's" in line and "Passed: 0," in line
    assert "trusted seller" not in line


# ---------------------------------------------------------------- criterion 23: nothing changes without lists


@pytest.mark.parametrize("empty", [None, []], ids=["absent", "empty"])
def test_rc30a_c23_without_seller_lists_the_email_funnel_and_stored_gates_are_unchanged(run_env, capsys, empty):
    data = data_with(banned=empty, trusted=None if empty is None else {"rick_owens": [], "kapital": []})
    run_env.install(data)
    run_env.pages.update({
        RICK: [record("a1", None), record("a2", BANNED, title="title 風 a2")],
        KAPITAL: [record("k1", TRUSTED)],
    })
    assert run_env.run(ALL_BRANDS) == 0
    (sent,) = run_env.sender.calls
    assert footer(sent).splitlines() == [
        "Rick Owens: 2 listings read, 2 with bids. Removed: 0 women's, 1 negative keyword. Passed: 1, 0 emailed before.",
        "Kapital: 1 listing read, 1 with bids. Removed: 0 women's, 0 negative keyword. Passed: 1, 0 emailed before.",
    ]
    funnel = next(line for line in capsys.readouterr().out.splitlines() if line.startswith("funnel brand=103538 "))
    assert funnel == (
        "funnel brand=103538 pages=1 records=2 parsed=2 invalid=0 duplicate=0 zero_bids=0 with_bids=2 "
        "gate.not_womens.pass=2 gate.not_womens.fail=0 gate.negative_keywords.pass=1 gate.negative_keywords.fail=1 gate.item_type.pass=2 gate.item_type.fail=0 "
        "errors=0 unacked_review_failures=0 survivors=1 page_cap_reached=no run=1"
    )
    assert db_rows(
        run_env.db, "SELECT auction_id, gate, passed, reason FROM watch_gate_results ORDER BY auction_id, gate"
    ) == [
        ("a1", "item_type", 1, "unsure (no clue)"),
        ("a1", "negative_keywords", 1, "no negative keyword"),
        ("a1", "not_womens", 1, "no category data"),
        ("a2", "item_type", 1, "unsure (no clue)"),
        ("a2", "negative_keywords", 0, "negative keyword 風"),
        ("a2", "not_womens", 1, "no category data"),
        ("k1", "item_type", 1, "unsure (no clue)"),
        ("k1", "negative_keywords", 1, "no negative keyword"),
        ("k1", "not_womens", 1, "no category data"),
    ]


# ---------------------------------------------------------------- criterion 13: the public repository


SELLER_ADDRESS = re.compile(rb"auctions\.yahoo\.co\.jp/seller/[A-Za-z0-9]{20,}", re.IGNORECASE)


def test_rc30a_c13_the_pattern_finds_a_seller_address_with_an_id():
    address = "/".join(["https://auctions.yahoo.co.jp", "seller", BANNED])
    assert SELLER_ADDRESS.search(address.encode("utf-8"))
    assert not SELLER_ADDRESS.search("/".join(["https://auctions.yahoo.co.jp", "seller", "<ID>"]).encode("utf-8"))


@pytest.mark.skipif(shutil.which("git") is None, reason="git is not on PATH")
def test_rc30a_c13_no_tracked_file_contains_a_seller_page_address():
    listed = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, timeout=10)
    if listed.returncode != 0:
        pytest.skip("not inside a git work tree")
    names = [name.decode("utf-8") for name in listed.stdout.split(b"\0") if name]
    assert "config/watches.toml" in names
    # only file names go into the message, so a failure does not repeat the address
    found = [name for name in names if (ROOT / name).is_file() and SELLER_ADDRESS.search((ROOT / name).read_bytes())]
    assert found == []
