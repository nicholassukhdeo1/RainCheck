"""RC-24b1 config file and loader (criteria 1-10)."""
import hashlib
from datetime import date, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from rc24b_config import Raw, config_data, config_text, render_toml, write_config

ROOT = Path(__file__).resolve().parents[1]


def load(path):
    from watch.config import load_watch_config

    return load_watch_config(path)


def load_data(tmp_path, data):
    return load(write_config(tmp_path / "w.toml", render_toml(data)))


def error_for(tmp_path, data):
    from watch.config import WatchConfigError

    with pytest.raises(WatchConfigError) as caught:
        load_data(tmp_path, data)
    return caught.value


def brand(data, key="rick_owens"):
    return data["brands"][key]


def keyword(data, key="rick_owens", index=0):
    return brand(data, key)["negative_keywords"][index]


def test_rc24b_c1_committed_config_loads_with_expected_values():
    from watch.config import load_watch_config

    loaded = load_watch_config()
    config = loaded.config
    assert config.not_womens.category_ids == (23288, 23312, 2084005069, 2084005204)
    assert list(config.brands) == ["rick_owens"]
    rick = config.brands["rick_owens"]
    assert rick.name == "Rick Owens"
    assert rick.yahoo_brand_id == "103538"
    assert rick.womens_category_ids == (2084199089,)
    first = rick.negative_keywords[0]
    assert first.keyword == "風"
    assert first.unless == ("風合い", "防風")
    assert first.reason.strip()
    assert first.added == date(2026, 11, 28)


def test_rc24b_c2_loaded_config_has_sha256_of_the_bytes_and_the_given_path(tmp_path):
    path = write_config(tmp_path / "w.toml", config_text())
    loaded = load(path)
    assert loaded.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    assert len(loaded.sha256) == 64 and loaded.sha256 == loaded.sha256.lower()
    assert loaded.path == path


def test_rc24b_c2_changing_one_byte_changes_the_hash(tmp_path):
    first = load(write_config(tmp_path / "a.toml", config_text()))
    data = config_data()
    keyword(data)["reason"] = "-style: marks a lookalikf"
    second = load(write_config(tmp_path / "b.toml", render_toml(data)))
    assert first.sha256 != second.sha256


def test_rc24b_c3_loaded_config_is_frozen(tmp_path):
    config = load(write_config(tmp_path / "w.toml", config_text())).config
    with pytest.raises(ValidationError):
        config.brands["rick_owens"].name = "Other"
    with pytest.raises(AttributeError):
        config.not_womens.category_ids.append(1)
    with pytest.raises(TypeError):
        config.brands["rick_owens"].negative_keywords[0].unless[0] = "x"


def test_rc24b_c4_missing_file_message(tmp_path):
    from watch.config import WatchConfigError

    path = tmp_path / "absent.toml"
    with pytest.raises(WatchConfigError) as caught:
        load(path)
    assert str(caught.value) == f"Watch config not found at {path}"
    assert isinstance(caught.value, ValueError)


def test_rc24b_c5_non_utf8_bytes(tmp_path):
    from watch.config import WatchConfigError

    path = write_config(tmp_path / "w.toml", b"\xff")
    with pytest.raises(WatchConfigError, match="is not valid UTF-8"):
        load(path)


def test_rc24b_c6_toml_syntax_error_message(tmp_path):
    from watch.config import WatchConfigError

    path = write_config(tmp_path / "w.toml", b"x = \n")
    with pytest.raises(WatchConfigError) as caught:
        load(path)
    assert str(caught.value).endswith("is not valid TOML: Invalid value (at line 1, column 5)")
    assert str(caught.value).startswith(f"Watch config at {path} is not valid TOML")


def test_rc24b_c7_every_field_problem_is_reported_at_once(tmp_path):
    from watch.config import WatchConfigError

    data = config_data()
    data["brands"] = {
        "a": {
            "name": "A",
            "yahoo_brand_id": "1",
            "negative_keywords": [{"keyword": "  ", "reason": "r", "added": date(2026, 11, 28)}],
        },
        "b": {"name": "B", "yahoo_brand_id": "12a", "exclude": ["x"]},
    }
    path = write_config(tmp_path / "w.toml", render_toml(data))
    with pytest.raises(WatchConfigError) as caught:
        load(path)
    message = str(caught.value)
    assert message.startswith(f"Watch config at {path} is invalid:")
    lines = message.splitlines()
    assert any(line.startswith("- brands.a.negative_keywords[0].keyword:") for line in lines)
    assert any(line.startswith("- brands.b.yahoo_brand_id:") for line in lines)
    assert any(line.startswith("- brands.b.exclude:") for line in lines)


def test_rc24b_c7_unless_location_uses_list_positions(tmp_path):
    data = config_data()
    keyword(data)["unless"] = ["風合い", "防水"]
    message = str(error_for(tmp_path, data))
    assert any(line.startswith("- brands.rick_owens.negative_keywords[0].unless[1]:") for line in message.splitlines())


def _empty_file(tmp_path):
    from watch.config import WatchConfigError

    with pytest.raises(WatchConfigError):
        load(write_config(tmp_path / "empty.toml", ""))


def test_rc24b_c8_empty_file_is_rejected(tmp_path):
    _empty_file(tmp_path)


def _mutations():
    cases = {}

    def case(name):
        def register(function):
            cases[name] = function
            return function
        return register

    @case("missing not_womens table")
    def _(d):
        del d["not_womens"]

    @case("no brands")
    def _(d):
        d["brands"] = {}

    @case("brand key uppercase")
    def _(d):
        d["brands"] = {"Rick": d["brands"]["rick_owens"]}

    @case("brand key starts with a digit")
    def _(d):
        d["brands"] = {"1x": d["brands"]["rick_owens"]}

    @case("brand key 41 characters")
    def _(d):
        d["brands"] = {"a" * 41: d["brands"]["rick_owens"]}

    @case("blank name")
    def _(d):
        brand(d)["name"] = "  "

    for label, value in (("empty", ""), ("letters", "12a"), ("fullwidth", "１２"), ("integer", 103538)):
        @case(f"yahoo_brand_id {label}")
        def _(d, value=value):
            brand(d)["yahoo_brand_id"] = value

    def second_brand(d, **changes):
        other = {"name": "Chrome Hearts", "yahoo_brand_id": "103539"}
        other.update(changes)
        d["brands"]["chrome_hearts"] = other

    @case("same yahoo_brand_id twice")
    def _(d):
        second_brand(d, yahoo_brand_id="103538")

    @case("same name twice")
    def _(d):
        second_brand(d, name="Rick Owens")

    @case("not_womens.category_ids empty")
    def _(d):
        d["not_womens"]["category_ids"] = []

    bad_ids = [("true", True), ("string", "2084199089"), ("float", 1.5), ("zero", 0), ("negative", -1),
               ("23000", 23000), ("23172", 23172)]
    for label, value in bad_ids:
        @case(f"general id {label}")
        def _(d, value=value):
            d["not_womens"]["category_ids"] = [23288, value]

        @case(f"brand womens id {label}")
        def _(d, value=value):
            brand(d)["womens_category_ids"] = [2084199089, value]

    @case("general id repeated")
    def _(d):
        d["not_womens"]["category_ids"] = [23288, 23288]

    @case("brand womens id repeated")
    def _(d):
        brand(d)["womens_category_ids"] = [2084199089, 2084199089]

    @case("brand lists a general id")
    def _(d):
        brand(d)["womens_category_ids"] = [2084199089, 23288]

    for label, value in (("blank", "  "), ("41 characters", "k" * 41), ("newline", "a\nb"), ("tab", "a\tb")):
        @case(f"keyword {label}")
        def _(d, value=value):
            keyword(d)["keyword"] = value

    @case("keywords equal after NFKC and lowercase")
    def _(d):
        brand(d)["negative_keywords"] = [
            {"keyword": "ＲＩＣＫ", "reason": "r", "added": date(2026, 11, 28)},
            {"keyword": "rick", "reason": "r", "added": date(2026, 11, 28)},
        ]

    for label, value in (
        ("blank", ["風合い", "  "]),
        ("41 characters", ["風" + "x" * 40]),
        ("tab", ["風\t合い"]),
        ("does not contain the keyword", ["防水"]),
        ("equals the keyword", ["風"]),
        ("repeated", ["風合い", "風合い"]),
        ("given as a string", "風合い"),
    ):
        @case(f"unless {label}")
        def _(d, value=value):
            keyword(d)["unless"] = value

    for label, value in (("blank", "  "), ("201 characters", "r" * 201)):
        @case(f"reason {label}")
        def _(d, value=value):
            keyword(d)["reason"] = value

    @case("added as a string")
    def _(d):
        keyword(d)["added"] = "2026-11-28"

    @case("added as a datetime")
    def _(d):
        keyword(d)["added"] = datetime(2026, 11, 28, 0, 0, 0)

    @case("unknown top-level key")
    def _(d):
        d["extra"] = 1

    @case("unknown not_womens key")
    def _(d):
        d["not_womens"]["extra"] = 1

    @case("unknown brand key")
    def _(d):
        brand(d)["extra"] = 1

    @case("blocked_sellers in a brand")
    def _(d):
        brand(d)["blocked_sellers"] = ["x"]

    @case("unknown keyword key")
    def _(d):
        keyword(d)["extra"] = 1

    return cases


MUTATIONS = _mutations()


@pytest.mark.parametrize("name", sorted(MUTATIONS))
def test_rc24b_c8_invalid_config_raises_watch_config_error(tmp_path, name):
    data = config_data()
    MUTATIONS[name](data)
    error_for(tmp_path, data)


def test_rc24b_c8_control_untouched_config_loads(tmp_path):
    # Control for the mutations above: an untouched config loads.
    load_data(tmp_path, config_data())


def test_rc24b_c9_optional_keys_may_be_omitted(tmp_path):
    data = config_data()
    data["brands"]["chrome_hearts"] = {"name": "Chrome Hearts", "yahoo_brand_id": "103539"}
    del keyword(data)["unless"]
    config = load_data(tmp_path, data).config
    hearts = config.brands["chrome_hearts"]
    assert hearts.womens_category_ids == ()
    assert hearts.negative_keywords == ()
    assert config.brands["rick_owens"].negative_keywords[0].unless == ()


def test_rc24b_c9_boundary_lengths_are_accepted(tmp_path):
    data = config_data()
    keyword(data)["keyword"] = "k" * 40
    keyword(data)["unless"] = []
    keyword(data)["reason"] = "r" * 200
    config = load_data(tmp_path, data).config
    assert config.brands["rick_owens"].negative_keywords[0].keyword == "k" * 40
    assert len(config.brands["rick_owens"].negative_keywords[0].reason) == 200


def test_rc24b_c9_forty_character_exception_is_accepted(tmp_path):
    data = config_data()
    keyword(data)["unless"] = ["風" + "x" * 39]
    config = load_data(tmp_path, data).config
    assert len(config.brands["rick_owens"].negative_keywords[0].unless[0]) == 40


def test_rc24b_c9_two_brands_with_different_names_and_ids(tmp_path):
    data = config_data()
    data["brands"]["chrome_hearts"] = {"name": "Chrome Hearts", "yahoo_brand_id": "103539"}
    assert sorted(load_data(tmp_path, data).config.brands) == ["chrome_hearts", "rick_owens"]


def test_rc24b_c9_keyword_is_stored_as_written(tmp_path):
    data = config_data()
    keyword(data)["keyword"] = "ＲＩＣＫ"
    keyword(data)["unless"] = []
    assert load_data(tmp_path, data).config.brands["rick_owens"].negative_keywords[0].keyword == "ＲＩＣＫ"


def test_rc24b_c10_keyword_text_is_not_echoed_in_errors(tmp_path):
    data = config_data()
    keyword(data)["keyword"] = "SECRET-KW-" + "x" * 31
    keyword(data)["unless"] = []
    message = str(error_for(tmp_path, data))
    assert "SECRET-KW" not in message


def test_rc24b_c10_exception_text_is_not_echoed_in_errors(tmp_path):
    data = config_data()
    keyword(data)["keyword"] = "x"
    keyword(data)["unless"] = ["SECRET-EX-" + "x" * 31]
    message = str(error_for(tmp_path, data))
    assert "SECRET-EX" not in message
    assert "unless[0]" in message


def test_rc24b_helper_renders_dates_and_raw_values_unquoted():
    # Guards the test helper itself: a Raw fragment is written unquoted.
    assert "added = 2026-11-28" in config_text()
    assert 'x = 1' in render_toml({"x": Raw("1")})
