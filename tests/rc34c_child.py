"""The website's update child for the RC-34c server tests: the real watch_run.main, offline.

argv: <folder> <watch_run arguments...>.  <folder>/scenario.json holds the pages, the clock, and the config.
The test controls it through files: before the first request of the k-th brand the child writes `at-k` and,
when gated, waits for `go-k` or `go-all`.
"""
import json
import os
import re
import socket
import sys
import time
from datetime import datetime
from pathlib import Path

folder = Path(sys.argv[1])
scenario = json.loads((folder / "scenario.json").read_text(encoding="utf-8"))
ROOT = Path(__file__).resolve().parent.parent

import dotenv  # noqa: E402

dotenv.load_dotenv = lambda *args, **kwargs: False
sys.path.insert(0, str(ROOT / "src"))


def blocked(*args, **kwargs):
    raise RuntimeError("Network access is blocked in tests")


socket.socket.connect = socket.socket.connect_ex = blocked
socket.getaddrinfo = socket.create_connection = blocked


def note(name, line):
    with open(folder / name, "a", encoding="utf-8") as file:
        file.write(line + "\n")


note("starts", str(os.getpid()))

import requests  # noqa: E402

import listing_images  # noqa: E402
import sendemail  # noqa: E402
import watch.config  # noqa: E402
import watch.review_latch  # noqa: E402
import watch.review_page  # noqa: E402
import watch.yahoo_source  # noqa: E402
import watch_run  # noqa: E402

watch.config.CONFIG_PATH = Path(scenario["config"])
watch.review_page.REVIEW_DIR = folder / "review"
watch.review_latch.MARKER_PATH = folder / "marker.json"
listing_images.prepare_listing_image = lambda *args: None
sendemail.send_email = lambda *args, **kwargs: note("emails", "sent") or True
now = datetime.fromisoformat(scenario["now"])
watch_run._utc_now = lambda: now

brands = []


def fetch_page(url):
    brand = re.search(r"brand_id=(\d+)", url).group(1)
    note("requests", brand)
    if brand not in brands:
        brands.append(brand)
        number = len(brands)
        note(f"at-{number}", brand)
        deadline = time.monotonic() + 20
        while scenario["gated"] and not ((folder / f"go-{number}").exists() or (folder / "go-all").exists()):
            if time.monotonic() > deadline:
                raise SystemExit("the test never let this brand go")
            time.sleep(0.01)
    answer = scenario["pages"][brand]
    if answer == "connection":
        raise requests.ConnectionError("offline")
    if answer == "http":
        raise requests.HTTPError("made-up 503")
    return answer


watch.yahoo_source.fetch_page = fetch_page
watch.yahoo_source.time.sleep = lambda _seconds: None

try:
    raise SystemExit(watch_run.main(sys.argv[2:]))
finally:
    note("exited", str(os.getpid()))
