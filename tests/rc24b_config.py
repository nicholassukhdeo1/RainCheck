"""Helpers that build valid (and deliberately broken) watch config TOML for RC-24b tests.

`config_data(**overrides)` returns the "test config" of the RC-24b spec as plain
Python data, `render_toml(data)` turns data into TOML text, and `config_text`
combines the two.  Tests break a config by editing the data before rendering.
"""
import copy
import datetime
import json
import re
from pathlib import Path


class Raw(str):
    """A TOML fragment written as is (for example an unquoted bare value)."""


def _default_data():
    return {
        "not_womens": {"category_ids": [23288, 23312, 2084005069, 2084005204]},
        "clothing": {"section_ids": [23000, 23140]},
        "brands": {
            "rick_owens": {
                "name": "Rick Owens",
                "yahoo_brand_id": "103538",
                "womens_category_ids": [2084199089],
                "negative_keywords": [
                    {
                        "keyword": "風",
                        "unless": ["風合い", "防風"],
                        "reason": "-style: marks a lookalike",
                        "added": datetime.date(2026, 11, 28),
                    }
                ],
            }
        },
    }


def config_data(**overrides):
    """The test config as nested data; top-level keys in overrides replace the defaults."""
    data = _default_data()
    data.update(copy.deepcopy(overrides))
    return data


def _value(value):
    if isinstance(value, Raw):
        return str(value)
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, datetime.datetime):
        return value.isoformat()
    if isinstance(value, datetime.date):
        return value.isoformat()
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_value(item) for item in value) + "]"
    raise TypeError(f"cannot render {type(value).__name__}")


def _key(key):
    return key if re.fullmatch(r"[A-Za-z0-9_-]+", key) else json.dumps(key, ensure_ascii=False)


def _is_table_list(value):
    return isinstance(value, list) and bool(value) and all(isinstance(item, dict) for item in value)


def _render_table(path, table, lines, *, header):
    if header:
        lines.append(f"[{path}]")
    plain = {k: v for k, v in table.items() if not isinstance(v, dict) and not _is_table_list(v)}
    for key, value in plain.items():
        lines.append(f"{_key(key)} = {_value(value)}")
    if header or plain:
        lines.append("")
    for key, value in table.items():
        sub_path = f"{path}.{_key(key)}" if path else _key(key)
        if isinstance(value, dict):
            _render_table(sub_path, value, lines, header=True)
        elif _is_table_list(value):
            for entry in value:
                lines.append(f"[[{sub_path}]]")
                for entry_key, entry_value in entry.items():
                    lines.append(f"{_key(entry_key)} = {_value(entry_value)}")
                lines.append("")


def render_toml(data):
    lines = []
    _render_table("", data, lines, header=False)
    return "\n".join(lines).rstrip("\n") + "\n"


def config_text(**overrides):
    return render_toml(config_data(**overrides))


def write_config(path, text):
    path = Path(path)
    if isinstance(text, bytes):
        path.write_bytes(text)
    else:
        path.write_text(text, encoding="utf-8")
    return path


def load_test_config(tmp_path):
    """Write the test config under tmp_path and load it; returns a LoadedWatchConfig."""
    from watch.config import load_watch_config

    path = write_config(Path(tmp_path) / "watches_for_helper.toml", config_text())
    return load_watch_config(path)


def install_test_config(monkeypatch, tmp_path, text=None):
    """Point watch.config.CONFIG_PATH at a config file in tmp_path; returns that path."""
    import watch.config

    path = write_config(Path(tmp_path) / "watches.toml", config_text() if text is None else text)
    monkeypatch.setattr(watch.config, "CONFIG_PATH", path)
    return path
