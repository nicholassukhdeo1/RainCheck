"""Shared helpers for the RC-34e1 tests (short titles and title sizes), docs/specs/RC-34e-short-titles-and-size.md.

Names and shapes the spec leaves open, fixed here for the implementer:

- `website.listings_html(stored, *, now, brands, safe_listing_url, safe_image_url)`.
  `brands` is `WatchConfig.brands` as loaded: a mapping of config key to `BrandConfig`, found by
  `yahoo_brand_id` for each row (`row["yahoo_brand_id"]`, which `db.get_website_rows` now returns).
- `short_title.short_title(title, brand, partners)`: `brand` is a `BrandConfig`; `partners` is an iterable
  of `BrandConfig`, the watched brands that may be named as a partner. The caller may pass every configured
  brand (`brands.values()`), so the function ignores the title's own brand in it.
  The partners of `title_words.PARTNERS` are known without being passed.
- `short_title.title_size(title, brand)`: returns the size without the word "Size", such as `US 9.5`.
- `watch.website` calls both through the module (`from watch import short_title`, then
  `short_title.short_title(...)` and `short_title.title_size(...)`), so a failure can be simulated.
- `watch.title_words` holds these names, each a tuple (no dicts or sets, so a double entry can be seen):
    FILLER            words                              ("archive", "新品", ...)
    COLORS            words
    OTHER_BRANDS      spellings of brands that are never shown
    TYPES             (seller's word or pattern, shown, ...more columns if needed)
    TRANSLATIONS      (Japanese word or pattern, English; "" means the word is dropped)
    TIDY              (seller's spelling, shown)
    PARTNERS          (shown, (spelling, ...))
    BRAND_SPELLINGS   (configured brand name, (extra spelling, ...)), on top of name_searches
  A name search may be in quotation marks (`"KOUNTRY"`); the marks are not part of the spelling.
- The server loads the config for every request. If it cannot, it passes `brands={}`.
- A listing whose brand is not in `brands` gets neither line.
- When the rules raise for a listing, its title line is the brand's name and it has no size line at all.
- The two lines are the listing's first `<p>` elements, before `p.price`; their class names are open.
"""
import re
from pathlib import Path

import pytest

from rc24b_config import install_test_config
from rc34b_helpers import ROOT, by_id, listings, row, served  # noqa: F401  (served is a fixture)

CONFIG = ROOT / "config" / "watches.toml"
TITLES = Path(__file__).resolve().parent / "fixtures" / "rc34e_titles.tsv"

RICK, KAPITAL, NUMBER_NINE, UNDERCOVER = "103538", "106095", "115256", "103696"
VISVIM, VETEMENTS, CHROME, SUPREME = "105731", "164094", "100710", "106605"

JAPANESE = re.compile("[\u3040-\u30ff\u31f0-\u31ff\u3400-\u4dbf\u4e00-\u9fff\u3005\u3006\uff66-\uff9f]")

# the spec's table: (brand, seller's title, short title, size that the title gives)
EXAMPLES = [
    (SUPREME, "【100円スタート】 SUPREME シュプリーム x THE NORTH FACE 19SS ARC LOGO FLEECE DENALI JACKET フリース デナリ ジャケット サイズM",
     "Supreme x The North Face Arc Logo Fleece Denali Jacket 19SS", "M"),
    (CHROME, "美品 CHROME HEARTS クロムハーツ レザー クロスパッチ デニムパンツ ジーンズ ボタンフライ イエロー 38",
     "Chrome Hearts Leather Cross Patch Jeans", "38"),
    (VISVIM, "VISVIM PURSER DECK ジャケット　サイズ5 ダメージ加工　チャコールグレー", "Visvim Purser Deck Jacket", "5"),
    (RICK, "Rick Owens/リックオウエンス 24SS Lido Low Sneaks ローカットスニーカー/41 /080",
     "Rick Owens Lido Low Sneaks 24SS", "41"),
    (RICK, "【新品同様】Dr.Martens ドクターマーチン 43066001 RICK OWENS QUAD MEGALACE ミュール UK7 メンズ",
     "Rick Owens x Dr. Martens Quad Megalace Mules", "UK 7"),
    (UNDERCOVER, "アンダーカバー　UNDERCOVER　ワイヤー　ツイード　パンツ　96年　サイズＬ", "Undercover Wire Tweed Pants", "L"),
    (KAPITAL, "希少 KAPITAL KOUNTRY ワッペンスナフキン バッグ", "Kapital Patch Snufkin Bag", None),
    (CHROME, "幻のシープスキンレザー！国内正規品最終入荷分！歴代ナンバー1！廃盤品！クロムハーツ STIFF レザーダウンベスト",
     "Chrome Hearts Stiff Down Vest", None),
    (CHROME, "CHROME HEARTS/クロムハーツ SBT BAND/SBT バンドリング/21号 /000", "Chrome Hearts SBT Band Ring", "21"),
    (KAPITAL, "★ KAPITAL キャピタル ベスト アウター 切りっぱなしデザイン 裏起毛 重ね着 日本製 カジュアル ブラウン系 2 メンズ",
     "Kapital Vest", "2"),
    (SUPREME, "1円スタート！　良品　超激レア　Supreme × Nike SB Dunk High Red Stars 28.5cm 307385-161",
     "Supreme x Nike SB Dunk High Stars", "28.5 cm"),
    (SUPREME, "Supreme x north face bones ヌプシ Black M Jacket", "Supreme x The North Face Bones Jacket", "M"),
    (KAPITAL, "UNKNOWN イギリス製 英国製 US ARMY 米軍 M-51タイプ モッズコート コットンサテン 綿100%裏ボア ミリタリーパーカーRRL HRM 45RPM KAPITAL",
     "Kapital Mod Coat", None),
    (RICK, "helmut lang coated denim jacket drkshdw rick owens raf simons archive ann", "Rick Owens Jacket", None),
    (RICK, "新品 42 リックオウエンス RICK OWENS クリーパー レザーブーツ デニム スニーカー Tシャツ DRKSHDW ビートル トラクター",
     "Rick Owens", "42"),
]


def configured():
    """The brands of the real config, as the server passes them to the page."""
    from watch.config import load_watch_config

    return load_watch_config(CONFIG).config.brands


def brand_of(yahoo_brand_id):
    (found,) = [brand for brand in configured().values() if brand.yahoo_brand_id == yahoo_brand_id]
    return found


def short(title, yahoo_brand_id, partners=None):
    from watch import short_title

    brands = configured()
    return short_title.short_title(title, brand_of(yahoo_brand_id), brands.values() if partners is None else partners)


def size(title, yahoo_brand_id=SUPREME):
    from watch import short_title

    return short_title.title_size(title, brand_of(yahoo_brand_id))


def fixture_titles():
    """(brand ID, title) for every real title of the fixture: no auction IDs and no sellers."""
    return [tuple(line.split("\t")) for line in TITLES.read_text(encoding="utf-8").splitlines()]


def spellings(yahoo_brand_id):
    brand = brand_of(yahoo_brand_id)
    return [brand.name] + [search.strip('"') for search in brand.name_searches]


def head(item):
    """The lines of a listing above its price: the title and then the size, as their texts."""
    lines = item.all("p")
    (price,) = item.all("p", "price")
    return [line.text for line in lines[: lines.index(price)]]


def head_of(document, auction_id):
    return head(by_id(document, auction_id))


def listing(auction_id, brand, title, **changes):
    return row(auction_id, brand=brand, title=title, **changes)


@pytest.fixture
def config_file(monkeypatch, tmp_path):
    """The server's config, as a copy of the real one that a test may change."""
    return install_test_config(monkeypatch, tmp_path, CONFIG.read_text(encoding="utf-8"))


@pytest.fixture
def shop(served, config_file):
    served.config = config_file
    return served
