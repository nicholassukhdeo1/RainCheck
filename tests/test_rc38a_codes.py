"""RC-38a criteria 5, 6, 7, and 9: storing, trying, limiting, and cleaning up codes and requests.

The database functions get the time from the caller, so every time here is made up.
"""
import hashlib
import hmac
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

import db
from rc37a_helpers import everything_stored, query
from rc38_helpers import (
    ADDRESS, CODE, DAY, HOUR, MINUTE, NOW, SECOND, add_code_row, add_request_row, code_mac, codes, requests_, sha256,
    stamp, token,
)

SRC = Path(__file__).resolve().parent.parent / "src"
OTHER = "somebody@example.com"
WRONG_CODE = "000111"


def add(number=1, *, now=NOW, email=ADDRESS, purpose="forgot", code=CODE, **options):
    return db.add_website_code(sha256(token(number)), purpose, email, code_mac(token(number), code), now, **options)


def attempt(number=1, *, now=NOW, purpose="forgot", code=CODE):
    return db.try_website_code(sha256(token(number)), purpose, code_mac(token(number), code), now)


def at_once(count, function):
    """The results of `count` calls that start together."""
    results, errors = [], []
    barrier = threading.Barrier(count)

    def run(number):
        try:
            barrier.wait(10)
            results.append(function(number))
        except Exception as error:  # reported below
            errors.append(error)

    threads = [threading.Thread(target=run, args=(number,)) for number in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert errors == []
    assert len(results) == count
    return results


# ---------------------------------------------------------------- deleted means gone, also in the file


def test_rc38a_what_the_cleanup_deletes_is_not_left_in_the_database_file(temp_db):
    add_request_row(temp_db, "waiting@example.com", NOW)
    for number in range(5):
        assert add(number)
    path = Path(temp_db)
    assert ADDRESS.encode() in path.read_bytes() and b"waiting@" in path.read_bytes()
    db.clean_website_accounts(NOW + 31 * DAY)
    assert codes(temp_db) == [] and requests_(temp_db) == []
    left = path.read_bytes()
    assert ADDRESS.encode() not in left and b"waiting@" not in left and b"scrypt$made-up" not in left


def test_rc38a_wrong_tries_in_one_browser_do_not_end_the_code_of_another(temp_db):
    assert add(1) and add(2)
    assert [attempt(1, code=WRONG_CODE) for _ in range(6)] == ["wrong"] * 5 + ["over"]
    assert attempt(2) == "right"


# ---------------------------------------------------------------- criterion 5


def hashes(token_text, code):
    import website_accounts

    return website_accounts.code_hashes(token_text, code)


def test_rc38a_c05_the_hashes_are_sha256_of_the_token_and_hmac_of_the_code_keyed_by_the_token():
    assert hashes(token(1), CODE) == (sha256(token(1)), code_mac(token(1), CODE))
    assert hashes(token(2), CODE)[1] != hashes(token(1), CODE)[1]


def test_rc38a_c05_neither_the_code_nor_the_token_is_in_any_table(temp_db):
    token_hash, code_hash = hashes(token(1), CODE)
    assert db.add_website_code(token_hash, "create", ADDRESS, code_hash, NOW) is True
    assert db.try_website_code(token_hash, "create", code_hash, NOW) == "right"

    assert token(1) not in everything_stored(temp_db)
    (row,) = codes(temp_db)
    assert set(row) == {"token_hash", "purpose", "email", "code_hash", "tries", "asked_at"}
    assert (row["token_hash"], row["purpose"], row["email"], row["asked_at"]) == (
        token_hash, "create", ADDRESS, stamp(NOW)
    )
    assert row["code_hash"] == code_hash
    assert CODE not in [str(value) for value in row.values()]


def test_rc38a_c05_the_stored_code_hash_cannot_be_found_by_trying_every_code(temp_db):
    token_hash, code_hash = hashes(token(1), CODE)
    db.add_website_code(token_hash, "create", ADDRESS, code_hash, NOW)
    (row,) = codes(temp_db)
    empty = hmac.new(b"", digestmod="sha256")
    for number in range(10**6):
        written = b"%06d" % number
        keyed = empty.copy()
        keyed.update(written)
        assert row["code_hash"] != keyed.hexdigest()
        assert row["code_hash"] != hashlib.sha256(written).hexdigest()


# ---------------------------------------------------------------- criterion 6


def test_rc38a_c06_a_code_is_right_at_14_minutes_59_seconds(temp_db):
    assert add() is True
    assert attempt(now=NOW + 15 * MINUTE - SECOND) == "right"


@pytest.mark.parametrize("age", [15 * MINUTE, 15 * MINUTE + SECOND, DAY], ids=["15m", "15m1s", "a-day"])
def test_rc38a_c06_a_code_is_over_from_15_minutes(temp_db, age):
    add()
    assert attempt(now=NOW + age) == "over"
    assert attempt(now=NOW + age, code=WRONG_CODE) == "over"


def test_rc38a_c06_every_try_is_counted(temp_db):
    add()
    for expected in (1, 2, 3):
        assert attempt(code=WRONG_CODE) == "wrong"
        assert codes(temp_db)[0]["tries"] == expected


def test_rc38a_c06_after_4_wrong_tries_the_right_code_still_works(temp_db):
    add()
    assert [attempt(code=WRONG_CODE) for _ in range(4)] == ["wrong"] * 4
    assert attempt() == "right"


def test_rc38a_c06_after_5_wrong_tries_the_right_code_is_over(temp_db):
    add()
    assert [attempt(code=WRONG_CODE) for _ in range(5)] == ["wrong"] * 5
    assert attempt() == "over"
    assert attempt(code=WRONG_CODE) == "over"


def test_rc38a_c06_twenty_wrong_tries_at_once_are_compared_5_times(temp_db, monkeypatch):
    add()
    compared, real = [], hmac.compare_digest

    def spy(first, second):
        compared.append(1)
        return real(first, second)

    monkeypatch.setattr(hmac, "compare_digest", spy)
    if hasattr(db, "compare_digest"):  # imported by name
        monkeypatch.setattr(db, "compare_digest", spy)

    results = at_once(20, lambda number: attempt(code=f"{number:06d}"))

    assert sorted(results) == ["over"] * 15 + ["wrong"] * 5
    assert len(compared) == 5
    assert codes(temp_db)[0]["tries"] == 5


def test_rc38a_c06_no_code_for_this_browser_is_over(temp_db):
    assert attempt(9) == "over"
    add(1)
    assert attempt(9) == "over"
    assert codes(temp_db)[0]["tries"] == 0


@pytest.mark.parametrize("asked, tried", [("create", "forgot"), ("forgot", "create")])
def test_rc38a_c06_a_code_belongs_to_its_purpose(temp_db, asked, tried):
    add(purpose=asked)
    assert attempt(purpose=tried) in ("over", "wrong")
    assert attempt(purpose=asked) == "right"


def test_rc38a_c06_a_new_code_ends_the_earlier_one_of_the_same_browser_only(temp_db):
    add(1)
    add(2)  # another browser, the same address
    assert add(3, replaces=sha256(token(1)), code="222333") is True

    assert attempt(1) == "over"
    assert attempt(2) == "right"
    assert attempt(3, code="222333") == "right"
    ended = {row["token_hash"]: row["code_hash"] for row in codes(temp_db)}
    assert len(ended) == 3, "a replaced code still counts as an ask"
    assert ended[sha256(token(1))] is None


def test_rc38a_c06_replacing_a_browser_without_a_code_stores_the_new_one(temp_db):
    assert add(2, replaces=sha256(token(1))) is True
    assert attempt(2) == "right"


# ---------------------------------------------------------------- criterion 7


def five_asks(email=ADDRESS, first=0):
    for number in range(5):
        purpose = ("create", "forgot")[number % 2]
        assert add(first + number, now=NOW + number * HOUR, email=email, purpose=purpose) is True


def test_rc38a_c07_the_6th_ask_for_one_address_is_refused_for_both_purposes_together(temp_db):
    five_asks()
    before = codes(temp_db)
    for purpose in ("create", "forgot"):
        assert add(100, now=NOW + 5 * HOUR, purpose=purpose) is False
    assert codes(temp_db) == before
    assert add(101, now=NOW + 5 * HOUR, email=OTHER) is True


def test_rc38a_c07_a_refused_ask_does_not_end_the_browsers_earlier_code(temp_db):
    five_asks()
    now = NOW + 4 * HOUR + MINUTE
    before = codes(temp_db)
    assert add(100, now=now, replaces=sha256(token(4))) is False
    assert codes(temp_db) == before
    assert attempt(4, now=now, purpose="create") == "right"


def test_rc38a_c07_an_address_can_ask_again_when_its_oldest_ask_is_24_hours_old(temp_db):
    five_asks()
    assert add(100, now=NOW + DAY - SECOND) is False
    assert add(101, now=NOW + DAY) is True
    # one place came free, not all five
    assert add(102, now=NOW + DAY) is False
    assert add(103, now=NOW + DAY + HOUR) is True


def forty_asks():
    for number in range(40):
        assert add(number, now=NOW + number * MINUTE, email=f"user{number}@example.com") is True


def test_rc38a_c07_the_41st_ask_for_all_addresses_is_refused(temp_db):
    forty_asks()
    before = codes(temp_db)
    assert add(100, now=NOW + HOUR, email=OTHER) is False
    assert codes(temp_db) == before
    assert add(101, now=NOW + DAY - SECOND, email=OTHER) is False
    assert add(102, now=NOW + DAY, email=OTHER) is True
    assert add(103, now=NOW + DAY, email="next@example.com") is False


def test_rc38a_c07_replaced_codes_still_count(temp_db):
    earlier = None
    for number in range(5):
        assert add(number, replaces=earlier) is True
        earlier = sha256(token(number))
    assert add(5, replaces=earlier) is False


def test_rc38a_c07_a_restart_changes_none_of_this(temp_db):
    five_asks()
    program = (
        "import datetime, db\n"
        f"now = datetime.datetime.fromisoformat({stamp(NOW + 5 * HOUR)!r})\n"
        f"print(db.add_website_code('a' * 64, 'forgot', {ADDRESS!r}, 'b' * 64, now))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", program], env={**os.environ, "PYTHONPATH": str(SRC)},
        cwd=temp_db.parent, capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "False"
    assert len(codes(temp_db)) == 5


def test_rc38a_c07_twenty_asks_at_once_store_5(temp_db):
    results = at_once(20, add)
    assert results.count(True) == 5 and results.count(False) == 15
    assert len(codes(temp_db)) == 5


# ---------------------------------------------------------------- criterion 9, what the cleanup deletes


def test_rc38a_c09_the_cleanup_deletes_codes_after_24_hours(temp_db):
    add_code_row(temp_db, 1, NOW - DAY - SECOND)
    add_code_row(temp_db, 2, NOW - DAY + SECOND)
    add_code_row(temp_db, 3, NOW)
    db.clean_website_accounts(NOW)
    assert sorted(row["token_hash"] for row in codes(temp_db)) == sorted([sha256(token(2)), sha256(token(3))])


def test_rc38a_c09_the_cleanup_deletes_requests_30_days_after_they_were_asked_or_declined(temp_db):
    month = 30 * DAY
    add_request_row(temp_db, "waiting-old@example.com", NOW - month - SECOND, number=1)
    add_request_row(temp_db, "waiting-new@example.com", NOW - month + SECOND, number=2)
    add_request_row(temp_db, "declined-old@example.com", NOW - 40 * DAY, declined_at=NOW - month - SECOND, number=3)
    # asked long ago but declined lately: the 30 days count from the decline
    add_request_row(temp_db, "declined-new@example.com", NOW - 40 * DAY, declined_at=NOW - month + SECOND, number=4)
    db.clean_website_accounts(NOW)
    assert [row["email"] for row in requests_(temp_db)] == ["declined-new@example.com", "waiting-new@example.com"]


def test_rc38a_c09_the_cleanup_of_nothing_changes_nothing_and_leaves_accounts_alone(temp_db):
    db.add_website_user(
        ADDRESS, "scrypt$made-up", is_admin=False, link_key=bytes(32), created_at=NOW - 400 * DAY
    )
    add_code_row(temp_db, 1, NOW)
    before = temp_db.read_bytes()
    db.clean_website_accounts(NOW)
    assert temp_db.read_bytes() == before
    assert len(query(temp_db, "SELECT * FROM website_users")) == 1
