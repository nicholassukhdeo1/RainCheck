"""RC-30a criteria 9 and 10: src/seller_hash.py (docs/specs/RC-30-chrome-hearts.md, "Adding a seller").

Every seller ID here is made up, and every address is joined from parts, so this file holds no seller page address.
"""
import builtins
import datetime
import hashlib
import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from rc24b_config import config_data, render_toml, write_config

ROOT = Path(__file__).resolve().parent.parent
HOST = "https://auctions.yahoo.co.jp"
SELLER = "Zq7HashCommandMadeUpSeller123"
TWENTY = "Ab1" * 6 + "Cd"
NINETEEN = TWENTY[:-1]


def address(seller_id=SELLER, suffix=""):
    return "/".join([HOST, "seller", seller_id]) + suffix


def run(monkeypatch, capsys, text):
    import seller_hash

    monkeypatch.setattr(builtins, "input", lambda *args: text)
    code = seller_hash.main([])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def entry_lines(out):
    return [line for line in out.splitlines() if line.split(" = ")[0] in ("id_sha256", "note", "added")]


def assert_entry(out, seller_id, days):
    lines = entry_lines(out)
    assert [line.split(" = ")[0] for line in lines] == ["id_sha256", "note", "added"]
    entry = tomllib.loads("\n".join(lines))
    assert entry["id_sha256"] == hashlib.sha256(seller_id.encode("utf-8")).hexdigest()
    assert entry["note"] == "describe without naming the seller"
    # two readings of the clock, so a run across midnight cannot fail
    assert entry["added"] in days
    return lines


@pytest.mark.parametrize("seller_id, suffix", [
    (SELLER, ""),
    (SELLER, "/"),
    (SELLER, "?n=100&s1=score2"),
    (SELLER, "/?n=100"),
    (TWENTY, ""),
], ids=["plain", "slash", "query", "slash-query", "twenty-characters"])
def test_rc30a_c9_a_seller_address_gives_a_valid_entry_without_the_id(monkeypatch, capsys, seller_id, suffix):
    before = datetime.date.today()
    code, out, err = run(monkeypatch, capsys, address(seller_id, suffix))
    assert code == 0
    assert_entry(out, seller_id, (before, datetime.date.today()))
    assert seller_id not in out + err


def test_rc30a_c9_the_printed_lines_load_in_the_config(monkeypatch, capsys, tmp_path):
    from watch.config import load_watch_config

    code, out, _ = run(monkeypatch, capsys, address())
    assert code == 0
    text = render_toml(config_data()) + "\n[[banned_sellers]]\n" + "\n".join(entry_lines(out)) + "\n"
    config = load_watch_config(write_config(tmp_path / "w.toml", text)).config
    assert [item.id_sha256 for item in config.banned_sellers] == [hashlib.sha256(SELLER.encode()).hexdigest()]


def test_rc30a_c9_the_script_reads_the_address_at_a_prompt(tmp_path):
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    before = datetime.date.today()
    done = subprocess.run(
        [sys.executable, str(ROOT / "src" / "seller_hash.py")],
        input=address() + "\n", capture_output=True, text=True, timeout=30, cwd=tmp_path, env=env,
    )
    assert done.returncode == 0, done.stderr
    # the prompt has no newline, so the first printed line may share a line with it
    out = done.stdout.replace("id_sha256 = ", "\nid_sha256 = ")
    assert_entry(out, SELLER, (before, datetime.date.today()))
    assert SELLER not in done.stdout + done.stderr


BAD = {
    "words": "not an address at all",
    "bare-id": SELLER,
    "http": "http://" + address().removeprefix("https://"),
    "no-scheme": address().removeprefix("https://"),
    "other-host": address().replace("auctions.yahoo.co.jp", "example.com"),
    "longer-host": address().replace("yahoo.co.jp", "yahoo.co.jp.example.com"),
    "auction-page": "/".join([HOST, "jp", "auction", SELLER]),
    "extra-path": address(suffix="/items"),
    "fragment": address(suffix="#section"),
    "text-before": "see " + address(),
    "text-after": address() + " and more",
    "two-addresses": address() + " " + address(),
    "space-in-id": address(SELLER[:12] + " " + SELLER[12:]),
    "nineteen-characters": address(NINETEEN),
    "short-with-query": address("shortid9", "?n=100"),
}


@pytest.mark.parametrize("text", list(BAD.values()), ids=list(BAD))
def test_rc30a_c10_other_text_exits_1_and_is_not_repeated(monkeypatch, capsys, text):
    code, out, err = run(monkeypatch, capsys, text)
    assert code == 1
    assert (out + err).strip(), "it should say what was wrong"
    assert text not in out + err
    for part in (SELLER, NINETEEN, "shortid9"):
        assert part not in out + err
    assert "id_sha256 =" not in out


def test_rc30a_c10_an_empty_line_exits_1(monkeypatch, capsys):
    code, out, _ = run(monkeypatch, capsys, "")
    assert code == 1
    assert "id_sha256 =" not in out


@pytest.mark.parametrize("error", [
    EOFError(), KeyboardInterrupt(), UnicodeDecodeError("utf-8", SELLER.encode() + b"\xff", 29, 30, "invalid start byte"),
], ids=["end-of-input", "ctrl-c", "not-utf-8"])
def test_rc30a_c10_input_that_cannot_be_read_exits_1_without_a_traceback(monkeypatch, capsys, error):
    import seller_hash

    def fail(*args):
        raise error

    monkeypatch.setattr(builtins, "input", fail)
    assert seller_hash.main([]) == 1
    captured = capsys.readouterr()
    assert "id_sha256 =" not in captured.out and SELLER not in captured.out + captured.err
