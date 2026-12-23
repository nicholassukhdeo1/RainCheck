"""One-off collector for recently sold Rick Owens auctions on Yahoo Auctions Japan (run 2026-11-28).

It walks the sold-listings search 100 results at a time, 3 seconds apart, every request with a 20 second timeout.
It only gathers listings; every label in this folder was made by hand.

Usage: python3 -I collect_sold.py sold_raw.json
"""
import json, re, sys, time, urllib.request
OUT = sys.argv[1]
BASE = ("https://auctions.yahoo.co.jp/closedsearch/closedsearch?fixed=0&auccat=23000&b={b}"
        "&is_postage_mode=1&n=100&select=6&mode=3&nockie=1&brand_id=103538")
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
seen, rows, total = set(), [], None
b = 1
while True:
    req = urllib.request.Request(BASE.format(b=b), headers={"User-Agent": UA, "Accept-Language": "ja,en;q=0.8"})
    html = urllib.request.urlopen(req, timeout=20).read().decode("utf-8")
    d = json.loads(re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S).group(1))
    lst = d["props"]["pageProps"]["initialState"]["search"]["items"]["listing"]
    total = lst.get("totalResultsAvailable", total)
    items = lst.get("items") or []
    new = 0
    for i in items:
        if i["auctionId"] in seen: continue
        seen.add(i["auctionId"]); new += 1
        # Seller IDs identify real people, so they are never saved (the repository is public).
        rows.append({k: i.get(k) for k in ("auctionId","title","bidCount","price","endTime","imageUrl","categoryPath","watchCount")})
    print(f"b={b} got={len(items)} new={new} total={total}", flush=True)
    if not items or new == 0 or b + 100 > min(total or 0, 2000): break
    b += 100
    time.sleep(3)
json.dump(rows, open(OUT, "w"), ensure_ascii=False)
print("rows", len(rows))
