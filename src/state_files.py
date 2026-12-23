"""Small JSON files that the local runner and its jobs keep in the state folder (RC-25, RC-31)."""

import json
import os
import tempfile
from pathlib import Path


def write_json_atomically(path, data):
    """Replace `path` with `data` as JSON.  Raises OSError, and then `path` is left as it was."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Write a temporary file, flush it to disk, then rename it into place: the rename is atomic,
    # so a crash can leave a stray temporary file but never a half-written one.
    handle, temp_name = tempfile.mkstemp(dir=path.parent, prefix=".state-", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as temp_file:
            json.dump(data, temp_file)
            temp_file.flush()
            os.fsync(temp_file.fileno())
        os.replace(temp_name, path)
    except BaseException:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass
        raise


def read_json(path):
    """The file's contents.  Raises OSError if it cannot be read and ValueError if it is not JSON."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except RecursionError as error:
        # absurdly deep nesting is just another damaged file
        raise ValueError("the JSON is nested too deeply") from error


def write_failed_brand_ids(path, brand_ids):
    write_json_atomically(path, {"yahoo_brand_ids": list(brand_ids)})


def read_failed_brand_ids(path):
    """The Yahoo brand IDs that wait for a retry (RC-31); a missing or empty file means none.

    Raises OSError or ValueError for a file that cannot be read or does not look like ours.
    """
    path = Path(path)
    try:
        if path.stat().st_size == 0:
            return []
    except FileNotFoundError:
        return []
    data = read_json(path)
    ids = data.get("yahoo_brand_ids") if isinstance(data, dict) else None
    if not isinstance(ids, list) or not all(isinstance(brand_id, str) for brand_id in ids):
        raise ValueError("not a list of brand IDs")
    return ids
