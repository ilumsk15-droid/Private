"""Threads アフィリエイト自動投稿

  python -m threads_poster check            # CSVをチェック（投稿しない）
  python -m threads_poster post --dry-run   # 次に投稿される内容を表示
  python -m threads_poster post             # 投稿する
  python -m threads_poster generate         # 商品リストから投稿文を自動作成
  python -m threads_poster limit            # 24時間の投稿枠を確認
  python -m threads_poster refresh-token    # 長期トークンを延長
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timedelta

from .compose import compose
from .post_queue import JST, State, due_items, load_items
from .threads_api import ThreadsAPIError, ThreadsClient


def _env_int(name: str, default: int) -> int:
    value = os.environ.get(name, "").strip()
    return int(value) if value else default


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="threads_poster", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--queue", default=os.environ.get("POST_QUEUE") or "data/posts.csv")
    p.add_argument("--state", default=os.environ.get("POST_STATE") or "data/posted.json")
    p.add_argument("--disclosure", default=os.environ.get("DISCLOSURE") or "#PR",
                   help="広告表記（既定: #PR）")
    p.add_argument("--topic", default=os.environ.get("TOPIC_TAG") or "美容",
                   help="Threadsのトピック（既定: 美容。空文字でなし）")
    p.add_argument("--allow-price", action="store_true",
                   help="価格表記チェックを無効にする（PA-API等で取得した価格の場合のみ）")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("check", help="CSVの全件をチェック")

    post = sub.add_parser("post", help="期限が来た投稿を公開")
    post.add_argument("--dry-run", action="store_true")
    post.add_argument("--max", type=int, default=_env_int("MAX_PER_RUN", 1),
                      help="1回の実行で投稿する最大件数（既定: 1）")
    post.add_argument("--min-interval", type=int,
                      default=_env_int("MIN_INTERVAL_MINUTES", 120),
                      help="前回投稿からの最低間隔（分, 既定: 120）")

    gen = sub.add_parser("generate", help="products.csv から投稿文をClaudeで作成")
    gen.add_argument("--products", default=os.environ.get("PRODUCTS") or "data/products.csv")
    gen.add_argument("--style", default=os.environ.get("STYLE_EXAMPLES") or "data/style_examples.txt",
                     help="過去の投稿（文体の参考、空行区切り）")
    gen.add_argument("--limit", type=int, default=_env_int("GENERATE_LIMIT", 5),
                     help="1回で作る最大件数（既定: 5）")
    gen.add_argument("--dry-run", action="store_true", help="作るだけで保存しない")

    sub.add_parser("limit", help="投稿枠（24時間で250件）の使用状況")
    sub.add_parser("refresh-token", help="長期トークンを延長")
    return p


def _client() -> ThreadsClient:
    return ThreadsClient(os.environ.get("THREADS_ACCESS_TOKEN", ""),
                         os.environ.get("THREADS_USER_ID") or "me")


def cmd_check(args) -> int:
    items = load_items(args.queue)
    state = State(args.state)
    bad = 0
    for item in items:
        c = compose(item, args.disclosure, args.allow_price)
        mark = "済" if state.is_posted(item.id) else ("NG" if c.errors else "OK")
        print(f"[{mark}] {item.id} ({len(c.text)}文字)")
        for e in c.errors:
            print(f"    エラー: {e}")
        for w in c.warnings:
            print(f"    注意: {w}")
        bad += bool(c.errors) and not state.is_posted(item.id)
    pending = sum(not state.is_posted(i.id) for i in items)
    print(f"\n全{len(items)}件 / 未投稿{pending}件 / エラー{bad}件")
    return 1 if bad else 0


def cmd_post(args, now: datetime | None = None, client: ThreadsClient | None = None) -> int:
    now = now or datetime.now(JST)
    items = load_items(args.queue)
    state = State(args.state)

    last = state.last_posted_at()
    if last and now - last < timedelta(minutes=args.min_interval):
        print(f"前回投稿（{last:%m/%d %H:%M}）から{args.min_interval}分経っていないのでスキップ")
        return 0

    queue = due_items(items, state, now)
    if not queue:
        print("投稿待ちはありません")
        return 0

    posted = 0
    for item in queue:
        if posted >= args.max:
            break
        c = compose(item, args.disclosure, args.allow_price)
        if not c.ok:
            print(f"[スキップ] {item.id}: " + " / ".join(c.errors), file=sys.stderr)
            continue
        for w in c.warnings:
            print(f"[注意] {item.id}: {w}")
        if args.dry_run:
            print(f"--- {item.id}（dry-run・未投稿） ---\n{c.text}\n")
            posted += 1
            continue
        client = client or _client()
        post_id = client.post(c.text, item.image_url or None, args.topic or None)
        state.mark(item.id, post_id, now)
        print(f"[投稿] {item.id} → {post_id}")
        posted += 1

    remaining = len(queue) - posted
    print(f"{posted}件{'（dry-run）' if args.dry_run else ''} / 残り{remaining}件")
    return 0


def cmd_generate(args) -> int:
    import anthropic

    from .generate import run
    try:
        return run(args.products, args.queue, disclosure=args.disclosure,
                   style_path=args.style, limit=args.limit, dry_run=args.dry_run)
    except anthropic.AuthenticationError:
        print("エラー: Claude APIの認証に失敗しました（ANTHROPIC_API_KEY を確認）", file=sys.stderr)
    except anthropic.RateLimitError:
        print("エラー: Claude APIの利用上限に達しました。時間をおいて再実行してください", file=sys.stderr)
    except anthropic.APIStatusError as e:
        print(f"エラー: Claude API (HTTP {e.status_code}): {e.message}", file=sys.stderr)
    except anthropic.APIConnectionError:
        print("エラー: Claude APIに接続できませんでした", file=sys.stderr)
    except anthropic.AnthropicError as e:
        print(f"エラー: {e}", file=sys.stderr)
    return 1


def cmd_limit(args) -> int:
    info = _client().publishing_limit()
    total = (info.get("config") or {}).get("quota_total", 250)
    print(f"過去24時間の投稿: {info.get('quota_usage', '?')} / {total}")
    return 0


def cmd_refresh(args) -> int:
    res = _client().refresh_token()
    days = int(res.get("expires_in", 0)) // 86400
    print("新しいトークン（GitHubのSecret THREADS_ACCESS_TOKEN を更新してください）:")
    print(res.get("access_token", ""))
    print(f"有効期限: 約{days}日")
    return 0


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    handlers = {"check": cmd_check, "post": cmd_post, "generate": cmd_generate,
                "limit": cmd_limit, "refresh-token": cmd_refresh}
    try:
        return handlers[args.command](args)
    except (ThreadsAPIError, ValueError, FileNotFoundError) as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
