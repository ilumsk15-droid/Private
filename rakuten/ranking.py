"""楽天市場ランキングAPIから今日の商品候補を集め、data/候補_YYYY-MM-DD.md に保存する。

使い方（rakuten/ の中で）:
    python ranking.py                 # APIから取得して保存
    python ranking.py --from-json x   # 保存済みのAPI応答(JSON)から作る（テスト用）

.env の値は読むだけで、画面・ファイルには書き出さない。
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
JST = timezone(timedelta(hours=9))

# 楽天市場ランキングAPI（未確認の場合は .env の RAKUTEN_RANKING_ENDPOINT で差し替え）
DEFAULT_ENDPOINT = "https://app.rakuten.co.jp/services/api/IchibaItem/Ranking/20220601"

# ジャンルID（楽天市場ジャンル検索APIで確認できる。違っていたら .env の RAKUTEN_GENRES で差し替え）
DEFAULT_GENRES = {
    "日用品": "215783",   # 日用品雑貨・文房具・手芸
    "食品": "100227",     # 食品
    "キッチン用品": "558944",  # キッチン用品・食器・調理器具
}

MIN_REVIEW_AVG = 4.0
MIN_REVIEW_COUNT = 100
MAX_PRICE = 3000
TOP_N = 30

# 商品名から落とす宣伝文句
PROMO_WORDS = [
    "送料無料", "あす楽", "ポイント", "クーポン", "セール", "SALE", "最大", "倍", "限定",
    "期間", "店内", "楽天1位", "1位", "ランキング", "スーパーDEAL", "お買い物マラソン",
    "半額", "OFF", "割引", "即納", "メール便", "ネコポス", "公式", "あすつく",
]


def load_env(path: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    for k in ("RAKUTEN_APP_ID", "RAKUTEN_AFFILIATE_ID", "RAKUTEN_ACCESS_KEY",
              "RAKUTEN_RANKING_ENDPOINT", "RAKUTEN_GENRES"):
        if os.environ.get(k):
            env[k] = os.environ[k]
    return env


def short_name(name: str, limit: int = 40) -> str:
    s = re.sub(r"【[^】]*】|［[^］]*］|\[[^\]]*\]|＜[^＞]*＞|<[^>]*>|≪[^≫]*≫|《[^》]*》|＼[^／]*／", " ", name)
    s = re.sub(r"(ポイント|P)\s*\d+\s*倍|最大\s*\d+\s*(%|％)?\s*(OFF|オフ)?|\d+\s*(%|％)\s*(OFF|オフ)|\d+倍", " ", s)
    s = re.sub(r"[★☆◆◇■□●○※♪！!]+", " ", s)
    for w in PROMO_WORDS:
        s = s.replace(w, " ")
    s = re.sub(r"\s+", " ", s).strip(" 　/／|｜-")
    return s if len(s) <= limit else s[:limit].rstrip() + "…"


def tokens(text: str) -> list[str]:
    return [t for t in re.split(r"[\s　/／・,、]+", text) if len(t) >= 2]


def load_bought(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as f:
        return [r for r in csv.DictReader(f) if (r.get("item_name") or "").strip()]


def match_bought(item_name: str, genre: str, bought: list[dict]) -> dict | None:
    """bought.csv の商品名の語がすべてランキング商品名に含まれていれば、買っている物とみなす。"""
    for row in bought:
        cat = (row.get("category") or "").strip()
        if cat and cat != genre:
            continue
        ts = tokens(row["item_name"])
        if ts and all(t in item_name for t in ts):
            return row
    return None


def fetch_genre(env: dict, genre_id: str) -> list[dict]:
    params = {
        "applicationId": env["RAKUTEN_APP_ID"],
        "affiliateId": env["RAKUTEN_AFFILIATE_ID"],
        "genreId": genre_id,
        "page": "1",
        "format": "json",
        "formatVersion": "2",
    }
    if env.get("RAKUTEN_ACCESS_KEY"):
        params["accessKey"] = env["RAKUTEN_ACCESS_KEY"]
    url = env.get("RAKUTEN_RANKING_ENDPOINT") or DEFAULT_ENDPOINT
    req = urllib.request.Request(url + "?" + urllib.parse.urlencode(params),
                                 headers={"User-Agent": "rakuten-research/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=20) as res:
            data = json.load(res)
    except urllib.error.HTTPError as e:
        # エラー本文にはIDが入らないが、URLは出さない
        body = e.read().decode("utf-8", "replace")[:300]
        raise SystemExit(f"ジャンル {genre_id} の取得に失敗: HTTP {e.code} {body}") from None
    except urllib.error.URLError as e:
        raise SystemExit(f"ジャンル {genre_id} の取得に失敗: {e.reason}") from None
    return normalize_items(data)


def normalize_items(data: dict) -> list[dict]:
    items = data.get("Items") or data.get("items") or []
    # formatVersion=1 は {"Item": {...}} で包まれている
    return [it.get("Item", it) if isinstance(it, dict) else it for it in items]


def keep(item: dict) -> bool:
    try:
        return (float(item.get("reviewAverage") or 0) >= MIN_REVIEW_AVG
                and int(item.get("reviewCount") or 0) >= MIN_REVIEW_COUNT
                and int(item.get("availability") or 0) == 1
                and 0 < int(item.get("itemPrice") or 0) <= MAX_PRICE)
    except (TypeError, ValueError):
        return False


def safe_url(item: dict) -> str:
    url = item.get("affiliateUrl") or ""
    # 対象者限定クーポンのURLは集めない
    if "coupon" in url.lower():
        return ""
    return url


def build_rows(genre_items: dict[str, list[dict]], bought: list[dict]) -> tuple[list[dict], list[dict]]:
    owned, others = [], []
    for genre, items in genre_items.items():
        for it in items[:TOP_N]:
            if not keep(it):
                continue
            url = safe_url(it)
            if not url:
                continue
            price = int(it["itemPrice"])
            rate = float(it.get("affiliateRate") or 0)
            row = {
                "genre": genre,
                "rank": it.get("rank", ""),
                "name": short_name(it.get("itemName", "")),
                "price": price,
                "rate": rate,
                "reward": price * rate / 100,
                "review_avg": float(it["reviewAverage"]),
                "review_count": int(it["reviewCount"]),
                "url": url,
                "shop": it.get("shopName", ""),
            }
            hit = match_bought(it.get("itemName", ""), genre, bought)
            if hit:
                row["hypothesis"] = (f"家計の「{hit['item_name']}」"
                                     + (f"（{hit['shop']}で購入）" if hit.get("shop") else "")
                                     + "を楽天のまとめ買いに置き換え")
                owned.append(row)
            else:
                others.append(row)
    return owned, others


def score(r: dict) -> float:
    # 1件あたりの報酬目安 × レビュー件数の多さ（売れやすさの代わり）
    return r["reward"] * math.log10(r["review_count"])


def table(rows: list[dict], with_hypothesis: bool) -> str:
    head = "| ジャンル | 順位 | 商品名 | 価格 | 料率 | レビュー | アフィリエイトURL |"
    sep = "|---|---|---|---|---|---|---|"
    if with_hypothesis:
        head += " 家計の置き換え仮説 |"
        sep += "---|"
    lines = [head, sep]
    for r in rows:
        line = (f"| {r['genre']} | {r['rank']} | {r['name'].replace('|', '｜')} | {r['price']:,}円 | "
                f"{r['rate']:g}% | {r['review_avg']:.2f}（{r['review_count']:,}件） | {r['url']} |")
        if with_hypothesis:
            line += f" {r['hypothesis']} |"
        lines.append(line)
    return "\n".join(lines)


def render(owned: list[dict], others: list[dict], now: datetime, bought_count: int) -> str:
    out = [
        f"# 商品候補 {now:%Y-%m-%d}",
        "",
        f"取得: {now:%Y-%m-%d %H:%M} JST / 楽天市場ランキングAPI（各ジャンル上位{TOP_N}件）",
        f"条件: レビュー平均{MIN_REVIEW_AVG}以上・{MIN_REVIEW_COUNT}件以上・在庫あり・{MAX_PRICE:,}円以下",
        "価格・料率は取得時点の値。投稿には書かない（CLAUDE.md）。",
        "",
        "## 買っている物（data/bought.csv と一致）",
        "",
    ]
    out.append(table(owned, True) if owned else
               f"なし（bought.csv {bought_count}件と一致する商品がランキングにありませんでした）")
    out += ["", "## 今日投稿するなら狙い目の3商品", ""]
    picks = sorted(owned, key=score, reverse=True)[:3]
    if picks:
        for i, r in enumerate(picks, 1):
            out.append(f"{i}. **{r['name']}** — 1件あたり報酬目安 約{r['reward']:.0f}円"
                       f"（{r['price']:,}円×{r['rate']:g}%）、レビュー{r['review_count']:,}件で"
                       f"{r['genre']}ランキング{r['rank']}位。家計で実際に買っている物なので体験で書ける"
                       f"（仮説: {r['hypothesis']}）。")
    else:
        out.append("買っている物と一致する商品がないため、選んでいません。")
    out += ["", "## 参考: 条件は満たすが購入実績なし（投稿しない）", ""]
    out.append(table(others, False) if others else "なし")
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--from-json", help="ジャンル名→API応答 のJSONファイル（テスト用）")
    ap.add_argument("--out-dir", default=str(HERE / "data"))
    args = ap.parse_args(argv)

    env = load_env(HERE / ".env")
    genres = DEFAULT_GENRES
    if env.get("RAKUTEN_GENRES"):  # 例: 日用品=215783,食品=100227
        genres = dict(p.split("=", 1) for p in env["RAKUTEN_GENRES"].split(","))

    if args.from_json:
        raw = json.loads(Path(args.from_json).read_text(encoding="utf-8"))
        genre_items = {g: normalize_items(raw.get(g, {})) for g in genres}
    else:
        missing = [k for k in ("RAKUTEN_APP_ID", "RAKUTEN_AFFILIATE_ID") if not env.get(k)]
        if missing:
            print(f"rakuten/.env に {', '.join(missing)} がありません（.env.example を参照）", file=sys.stderr)
            return 1
        genre_items = {}
        for g, gid in genres.items():
            genre_items[g] = fetch_genre(env, gid)
            time.sleep(1)  # 1秒1回の目安を守る

    bought = load_bought(HERE / "data" / "bought.csv")
    owned, others = build_rows(genre_items, bought)
    now = datetime.now(JST)
    out = Path(args.out_dir) / f"候補_{now:%Y-%m-%d}.md"
    out.write_text(render(owned, others, now, len(bought)), encoding="utf-8")
    print(f"保存: {out}（買っている物 {len(owned)}件 / 購入実績なし {len(others)}件）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
