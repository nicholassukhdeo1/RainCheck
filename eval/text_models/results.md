# Text model results

Seed 23. Small test sets: one listing can move a percentage by several points.

## 1. Is it shoes?

Trained on 674 auto-sorted types, tested on 107 types Nick reviewed.

- random check (typical listings):
  - rule  (auto-sort): precision 100%, recall 100%  (n=50: 8 caught, 0 false alarms, 0 missed)
  - model:             precision 100%, recall 100%  (n=50: 8 caught, 0 false alarms, 0 missed)
- unclear (hard listings):
  - rule  (auto-sort): precision 100%, recall   7%  (n=57: 1 caught, 0 false alarms, 14 missed)
  - model:             precision 100%, recall  67%  (n=57: 10 caught, 0 false alarms, 5 missed)
    missed      | Rick Owens リックオウエンス レザー ンダル モード ブラック 25㎝相当
    missed      | 42サイズ RICK OWENS DRKSHDW ABSTRACT SNEAK グレー系 DU01D1840 CB リックオウエンス ダーク
    missed      | リックオウエンスコンバース　26CM
    missed      | ★☆CONVERSE　コンバース　TURBOWPN　ターボウェポン　リックオーエンス　ダークシャドウ　MID　25.5㎝
    missed      | 美品 CONVERSE DRKSHDW by Rick Owens A01290C TURBOWPN ユニセックス24cm MENS 6/W
  Text pieces pushing toward YES `ニー`, `スニ`, `スニー`, `スニーカ`, `ニーカ`, `ニーカー`, `ーカー`, `ーカ`, `ブー`, `ブーツ`, `ーツ`, `ュー`
  Text pieces pushing toward NO:  `パン`, `ンツ`, `パンツ`, `ャケッ`, `ャケット`, `ジャケッ`, `ジャケ`, `ャケ`, `ジャ`, `ショ`, `ング`, `シャツ`

## 2. Would Nick want it?

Trained on 624, tested on 157 (133 wanted).
Scored on catching the NOT-wanted ones, since the baseline already says yes to everything.

  - baseline (always yes):  precision  n/a, recall   0%  (n=157: 0 caught, 0 false alarms, 24 missed)
  - rule (Nick's out list): precision 100%, recall  25%  (n=157: 6 caught, 0 false alarms, 18 missed)
  - model:                  precision  34%, recall  42%  (n=157: 10 caught, 19 false alarms, 14 missed)
    missed      | Rick Owens Dr.Martens Quad Sole Steel Toe Boot 
    missed      | Veja×Rick Owens/ヴェジャ×リックオウエンス Runner Style 2 V-Knit 28.5 /080
    missed      | RICK OWENS リックオウエンス / 美品 22SS FOGACHINE / Tommy Vネック ニット セーター / RU-01B
    missed      | リックオウエンス　のパンツ等に適合 互換性のある ウエスト紐 ドローストリング ダークシャドウ
    missed      | RICK OWENS/リックオウエンス 18SS NECKWALLET ネックウォレット RB18S0103/LCW /060
    missed      | Rick Owens リックオウエンス BOZO HIKER TRACTOR BOOTS トラクターブーツ ショートブーツ S20 7883
    missed      | ◆ ニコラスアンドマーク 00s希少 レーヨンカシミア混ぜ カットオフ ロング タンクトップ サイズ42 国内正規 ブルピナリ ダークシャド
    missed      | RICK OWENS(リックオウエンス) SUPERSTAR ANKLE BOOT メンズ 表記無 中古 古着 0927
    ... and 25 more
  Text pieces pushing toward YES `ru`, `s`, `ジャ`, `ケット`, `ケッ`, `u0`, `ジャケ`, `ャケ`, `ャケッ`, `ジャケッ`, `ャケット`, `ru0`
  Text pieces pushing toward NO:  `バッ`, `トバッグ`, `a`, `ッグ`, `バッグ`, `cm`, `トー`, `トバッ`, `トバ`, `ートバ`, `ートバッ`, `トートバ`

## 3. Is it a replica?

Trained on 696, tested on 175 (18 replicas).

- all test listings:
  - rule  (flea market = rep): precision  30%, recall  89%  (n=175: 16 caught, 38 false alarms, 2 missed)
  - rule  (title has 風):      precision 100%, recall  17%  (n=175: 3 caught, 0 false alarms, 15 missed)
  - model:                     precision  44%, recall  83%  (n=175: 15 caught, 19 false alarms, 3 missed)
    false alarm | Minna Hitotsu ROSE スタッズシューズ
    false alarm | ２連レイヤード レザー アンクレット ブラック ディアスキン ナンバーナイン ホワイトハーツ julius
    false alarm | リックオウエンス　のパンツ等に適合 互換性のある ウエスト紐 ドローストリング ダークシャドウ
    false alarm | リックオウエンス Rick Owens トートバッグ
    false alarm | 【限定コラボ】リックオウエンス ダークシャドウ × コンバース ターボダーク ハイ
    false alarm | リックオウエンス Rick Owens ハンガー 上着用
    false alarm | MLVINCE メルヴィンス チェック柄 長袖シャツ ブルー系 XL
    false alarm | CONVERSE rick owens turbowpn 27cm
    ... and 14 more
- real auctions only (what the live pipeline sees):
  - rule  (flea market = rep): precision  n/a, recall   0%  (n=121: 0 caught, 0 false alarms, 2 missed)
  - rule  (title has 風):      precision 100%, recall  50%  (n=121: 1 caught, 0 false alarms, 1 missed)
  - model:                     precision   0%, recall   0%  (n=121: 0 caught, 1 false alarms, 2 missed)
    false alarm | ２連レイヤード レザー アンクレット ブラック ディアスキン ナンバーナイン ホワイトハーツ julius
    missed      | 新品未使用　タグ付　リックオウエンス 半袖Tシャツ Sサイズ
    missed      | 即日発送！Rick Owens MEGA BUMPER 風サイズ41 27.5〜28.5cm GEOBASKET メガバンパー ジオバスケッ
  Text pieces pushing toward YES `flea market`, `モー`, `ラモー`, `ラモ`, `ラモーン`, `モーンズ`, `モーン`, `ズ`, `スニ`, `スニー`, `ーンズ`, `us`
  Text pieces pushing toward NO:  `log10(price)`, `バッ`, `バッグ`, `ッグ`, `トー`, `トート`, `トバッグ`, `グ`, `ートバッ`, `トートバ`, `トバッ`, `ートバ`
  Weights on the extra features: log10(price) -2.19, flea market +1.92

