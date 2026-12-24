"""
The words of the website's short titles (RC-34e). Only lists: the rules that use them are in short_title.py.

These lists never remove a listing, so they are not skip lists. To change a title, change a word here in a
pull request that shows the title before and after (README, "Short titles and sizes").

They are in code, not in config/watches.toml, because they are language rather than settings, and because
the website restarts by itself when a pull changes a Python file.

All words are written in lowercase where they are matched, because the title is lowercased first.
Every list is a tuple, not a dict or a set, so that a word entered twice is seen by the tests.
"""

# Sellers' filler. A Japanese word that is in no list is dropped anyway, so most of these are English.
FILLER = (
    "archive", "vintage", "rare", "japan", "label", "online", "collection", "genuine", "authentic", "new", "used",
    "mint", "size", "sizes", "color", "lnv", "invoice", "brother", "the", "of", "and", "with", "by", "standard",
    "superfine", "dmgd", "inc", "brand", "made", "men", "mens", "men's", "limited", "edition", "free", "shipping",
    "inch",
    # size words, which the size line shows
    "xxxl", "xxl",
    "新品未使用", "新品同様", "新品", "未使用品", "未使用", "超激レア", "超レア", "激レア", "希少", "極美品", "美品",
    "中古", "名作", "良品", "真作", "国内正規",
)

COLORS = (
    "black", "white", "navy", "beige", "gray", "grey", "red", "blue", "green", "khaki", "olive", "brown", "cream",
    "silver", "gold", "yellow", "pink", "purple", "orange", "charcoal", "natural", "indigo",
    "mbk",  # matte black
    # never shown anyway, but a number beside a color is a size ("黒 2")
    "ブラック", "ホワイト", "ネイビー", "ベージュ", "グレー", "レッド", "ブルー", "グリーン", "カーキ", "オリーブ", "ブラウン",
    "イエロー", "ピンク", "パープル", "オレンジ", "チャコール", "インディゴ", "黒", "白", "赤", "青", "紺", "緑", "灰", "茶",
)

# A number before one of these, or before the brand or a color, stands as a size ("2 メンズ").
# The last three begin like a counter below (本 counts long things, 人 people), so they are looked for first.
AFTER_A_SIZE = ("メンズ", "mens", "日本製", "古着", "中古", "美品", "新品", "本物", "本革", "人気")

# A number before one of these counts something or names a feature, so it is no size ("5 Panel", "3枚").
COUNTED = (
    "円", "%", "点", "回", "年", "期", "着", "本", "枚", "個", "つ", "万", "千", "月", "日", "代", "色", "割", "倍", "件",
    "時", "週", "目", "歳", "番", "人", "cm", "mm", "panel", "pocket", "button", "hole", "tone", "way", "owner", "set",
    "pack", "layer", "line", "tuck", "pleat", "zip", "ポケット", "ボタン", "ホール", "トーン", "オーナー", "セット",
    "タック", "ライン", "ジップ", "パネル", "ウェイ", "レイヤー",
)

# Brands that sellers write so that a search finds them. They are never shown, and mark a stuffed title.
OTHER_BRANDS = (
    "helmut lang", "ヘルムートラング", "raf simons", "ラフシモンズ", "ann demeulemeester", "アンドゥムルメステール",
    "rrl", "hrm", "45rpm", "us army", "margiela", "マルジェラ", "comme des garcons", "コムデギャルソン",
)

# (the seller's word as a pattern, shown, kind of garment, type)
# The first pattern that matches a piece of text takes it, so a longer word stands before the word inside it.
# The type is one of watch.item_type.ITEM_TYPES, or "object" for something that has no size.
TYPES = (
    (r"スケートボードデッキ|skateboard deck", "Skateboard Deck", "deck", "object"),
    (r"チャッキードール|ぬいぐるみ|人形|\bdoll\b", "Doll", "doll", "object"),
    (r"サングラス|sunglasses", "Sunglasses", "glasses", "accessories"),
    (r"眼鏡|メガネフレーム|アイウェア|glasses|eyewear", "Glasses", "glasses", "accessories"),
    (r"ペンダント|pendant", "Pendant", "pendant", "accessories"),
    # リング is also inside スプリング (spring), シアリング (shearling), or イヤリング (earring), so it counts only as a
    # word of its own, or after a word that names a kind of ring
    (r"(?:(?<![ァ-ヶー])|(?<=バンド)|(?<=クロス)|(?<=シルバー)|(?<=ゴールド)|(?<=スカル)|(?<=ダガー)|(?<=ピンキー))"
     r"リング(?![ァ-ヶー])|\bring\b", "Ring", "ring", "accessories"),
    (r"ネックレス|necklace", "Necklace", "necklace", "accessories"),
    (r"ブレスレット|bracelet", "Bracelet", "bracelet", "accessories"),
    (r"グローブ|手袋|gloves?\b", "Gloves", "gloves", "accessories"),
    (r"マフラー|ストール|\bscarf\b", "Scarf", "scarf", "accessories"),
    (r"ベルト(?!ループ)|\bbelt\b", "Belt", "belt", "accessories"),
    (r"ウォレットチェーン|wallet chain", "Wallet Chain", "wallet chain", "accessories"),
    (r"財布|ウォレット|\bwallet\b", "Wallet", "wallet", "accessories"),
    (r"ピアス|\bearrings?\b", "Earring", "earring", "accessories"),
    (r"キャップ|\bcap\b", "Cap", "cap", "accessories"),
    (r"ビーニー|\bbeanie\b", "Beanie", "cap", "accessories"),
    (r"メッセンジャーバッグ", "Messenger Bag", "bag", "bags"),
    # not リュックオーエン, a common misspelling of Rick Owens
    (r"バックパック|リュック(?!オ)|デイパック|backpack", "Backpack", "bag", "bags"),
    (r"ショルダーバッグ|shoulder bag", "Shoulder Bag", "bag", "bags"),
    (r"トートバッグ|\btote\b", "Tote Bag", "bag", "bags"),
    (r"バッグ|\bbag\b", "Bag", "bag", "bags"),
    (r"ポーチ|\bpouch\b", "Pouch", "bag", "bags"),
    (r"スニーカー|sneakers?\b|\bsneaks\b", "Sneakers", "sneakers", "shoes"),
    # "boot cut" is a shape of pants, not a boot
    (r"ブーツ(?!カット)|\bboots?\b(?! ?cut)", "Boots", "boots", "shoes"),
    (r"サンダル|sandals?\b", "Sandals", "sandals", "shoes"),
    (r"ミュール|\bmules?\b", "Mules", "mules", "shoes"),
    (r"クリーパー|creepers?\b", "Creepers", "creepers", "shoes"),
    (r"トラック ?パンツ|track pants?", "Track Pants", "pants", "bottoms"),
    (r"スウェットパンツ|sweat ?pants?", "Sweatpants", "pants", "bottoms"),
    (r"カーゴパンツ|cargo pants?", "Cargo Pants", "pants", "bottoms"),
    (r"ジーンズ|デニムパンツ|(?<!ジ)\bjeans?\b", "Jeans", "jeans", "bottoms"),
    (r"ショートパンツ|ショーツ|\bshorts\b", "Shorts", "shorts", "bottoms"),
    (r"スカート|\bskirt\b", "Skirt", "skirt", "bottoms"),
    (r"チノパン(?!ツ)|chino pants?", "Chino Pants", "pants", "bottoms"),
    (r"パンツ|\bpants\b|trousers?", "Pants", "pants", "bottoms"),
    (r"スタジアムジャンパー|スタジャン|varsity jacket", "Varsity Jacket", "jacket", "tops"),
    (r"ダウンベスト|down vest", "Down Vest", "vest", "tops"),
    (r"ダウンジャケット|down jacket", "Down Jacket", "jacket", "tops"),
    (r"ボンバージャケット|bomber jacket", "Bomber Jacket", "jacket", "tops"),
    (r"レザージャケット|leather jacket", "Leather Jacket", "jacket", "tops"),
    (r"トラッカージャケット|trucker jacket", "Trucker Jacket", "jacket", "tops"),
    (r"フライトジャケット|flight jacket", "Flight Jacket", "jacket", "tops"),
    (r"ライダース(?:ジャケット)?|riders jacket", "Riders Jacket", "jacket", "tops"),
    (r"ランチコート|ranch coat", "Ranch Coat", "coat", "tops"),
    (r"チェスターコート|chester coat", "Chesterfield Coat", "coat", "tops"),
    (r"モッズコート|mod coat", "Mod Coat", "coat", "tops"),
    (r"\banorak\b|アノラック", "Anorak", "jacket", "tops"),
    (r"\bpullover\b", "Pullover", "hoodie", "tops"),
    (r"ジップアップパーカー|zip[- ]up hoodie", "Zip-Up Hoodie", "hoodie", "tops"),
    (r"マウンテンパーカー|mountain parka", "Mountain Parka", "jacket", "tops"),
    (r"\bparka\b", "Parka", "jacket", "tops"),
    (r"パーカー?|フーディー?|hoodie|hooded sweatshirt", "Hoodie", "hoodie", "tops"),
    (r"スウェット(?!パンツ|ショーツ)|トレーナー|sweatshirt", "Sweatshirt", "sweatshirt", "tops"),
    (r"カーディガン|cardigan", "Cardigan", "cardigan", "tops"),
    (r"セーター|sweater", "Sweater", "knit", "tops"),
    (r"ニット|\bknit\b", "Knit", "knit", "tops"),
    (r"tシャツ|t-shirt|\btee\b", "T-Shirt", "tshirt", "tops"),
    (r"ネルシャツ|flannel shirt", "Flannel Shirt", "shirt", "tops"),
    (r"シャツ(?!ー)|\bshirt\b", "Shirt", "shirt", "tops"),
    (r"ジャケット|ブルゾン|\bjacket\b|\bjkt\b|ジャンパー|outershirt", "Jacket", "jacket", "tops"),
    (r"コート|\bcoat\b", "Coat", "coat", "tops"),
    (r"ベスト|\bvest\b", "Vest", "vest", "tops"),
    (r"skivvy", "Skivvy", "knit", "tops"),
)

# Japanese type words that sellers chain together only to be found. A long chain of them says nothing.
STUFFED_TYPES = (
    "スウェット", "カーディガン", "ジャケット", "ブルゾン", "パーカー", "パーカ", "パンツ", "デニム", "ニット", "シャツ",
    "コート", "ベスト", "スニーカー", "ブーツ", "セーター", "tシャツ",
)

# (Japanese word or pattern, English), for material, cut, and model names. "" means the word is dropped.
TRANSLATIONS = (
    ("ジャカード", "Jacquard"), ("ナイロン", "Nylon"), ("クロスパッチ", "Cross Patch"), ("ダガー", "Dagger"),
    ("タイヤトラック", "Tire Track"), ("セメタリークロス", "Cemetery Cross"), ("ジオバスケット", "Geobasket"),
    ("ビンテージ", ""), ("サルエル", "Sarouel"), ("ローカット", "Low"), (r"ウール(?!フリース)", "Wool"),
    ("タータンチェック", "Tartan"), ("デニム", "Denim"), ("ワイヤー", "Wire"), ("ツイード", "Tweed"),
    ("ジャックパーセル型", "Jack Purcell"), ("クロスシームアウト", "Cross Seam Out"),
    ("時計仕掛けのオレンジ", "A Clockwork Orange"), ("レザー", "Leather"), ("フライト", "Flight"),
    ("カシミヤ", "Cashmere"), ("ワッペン", "Patch"), ("スナフキン", "Snufkin"), ("コーデュロイ", "Corduroy"),
    ("ボア", "Boa"), ("グランジデニム", "Grunge Denim"), ("ヒッコリー", "Hickory"), ("アーガイル", "Argyle"),
    ("ウエスタン", "Western"), ("ワイドスラックス", "Wide"), ("ハート", "Heart"), ("タートルネック", "Turtleneck"),
    ("ダッフル", "Duffle"), ("コットン", "Cotton"), ("キャンバス", "Canvas"), ("フリース", "Fleece"), ("縮絨", ""),
    ("フーデッド", "Hooded"), ("ヌーベル", "Nouvelle"), ("音符柄", "Music Note"), ("チェック", "Check"),
    ("ヌプシ", "Nuptse"),
)

# (the seller's English spelling, shown). A spelling of several words is kept together,
# also when one of its words is filler on its own.
TIDY = (
    ("vintage sneaks", "Vintage Sneaks"), ("a clockwork orange", "A Clockwork Orange"),
    ("jkt", "Jacket"), ("glove", "Gloves"), ("pant", "Pants"), ("mule", "Mules"), ("jean", "Jeans"),
    ("p.f.d", "PFD"), ("pfd", "PFD"), ("gore-tex", "Gore-Tex"), ("rtg", "RTG"), ("sbt", "SBT"), ("lgma", "LGMA"),
    ("usa", "USA"), ("sb", "SB"), ("up", "Up"), ("new era", "New Era"), ("tee", "T-Shirt"),
    # model names with a number, which would otherwise be dropped as product codes
    ("n-1", "N-1"), ("ma-1", "MA-1"), ("b-15", "B-15"), ("m-51", "M-51"),
)

# Partners that are shown after an "x": (shown, (spellings)). Watched brands are partners too, without being here.
PARTNERS = (
    ("The North Face", ("the north face", "north face", "ザノースフェイス", "ノースフェイス")),
    ("Yohji Yamamoto", ("yohji yamamoto", "yoji yamamoto", "ヨウジヤマモト")),
    ("Dr. Martens", ("dr. martens", "dr.martens", "ドクターマーチン")),
    ("Takashi Murakami", ("takashi murakami", "村上隆")),
    ("Moncler", ("moncler", "モンクレール")),
    ("Levi's", ("levi's", "levis", "リーバイス")),
    ("Playboy", ("playboy", "プレイボーイ")),
    ("Dickies", ("dickies", "ディッキーズ")),
    ("Nike", ("nike", "ナイキ")),
    ("Studious", ("studious",)),
    ("Champion", ("champion", "チャンピオン")),
    ("Timberland", ("timberland",)),
    ("Stone Island", ("stone island",)),
    ("Birkenstock", ("birkenstock",)),
)

# (brand name in config/watches.toml, (more spellings than its name_searches))
BRAND_SPELLINGS = (
    ("Rick Owens", ("rick owens drkshdw", "リック・オウエンス", "リックオーエンス", "リュックオーエン", "ダークシャドウ")),
    ("Kapital", ("kapital kountry",)),
    ("Number Nine", ("n(n) by", "n(n)", "エヌエヌバイナンバーナイン", "takahiro miyashita", "宮下貴裕", "宮下", "soloist")),
    ("Undercover", ("under coverism", "アンダーカバイズム", "jonio")),
)

# Name searches that are a line of the brand, not a spelling of it, so they stay in the title.
PRODUCT_LINES = ("matty boy",)
