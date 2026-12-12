"""商品リストから投稿文をClaudeで作り、posts.csv に追加する。

data/products.csv（id,name,url,notes,image_url,not_before）を読み、
まだ posts.csv にない商品だけ投稿文を作る。compose() のチェック
（価格・薬機法/景表法の注意表現・文字数）に引っかかったら、
指摘を伝えて書き直させる。それでも直らないものは追加しない。
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from pathlib import Path

from .compose import Item, compose
from .post_queue import COLUMNS, load_items

MODEL = "claude-opus-5-5"
MAX_ATTEMPTS = 3

SYSTEM_PROMPT = """\
あなたはThreadsの美容アカウント「yuna_beautymemo」の投稿文を書くアシスタントです。
Amazonアソシエイトのリンク付きで、商品を紹介する短い投稿を1つ書きます。

# 文体
- 友達に話すような、やわらかい口語。絵文字は1〜2個まで。
- 本文は60〜200文字くらい。改行は2回まで。
- ハッシュタグは付けないか、付けても1つだけ（Threadsはトピックタグが1つ）。
- 先頭の「#PR」とURLは自動で付くので、本文には書かないでください。

# 守ること（法律・規約）
- 実際の使用感は、「メモ」に書かれている事実だけを使う。メモにない体験
  （「毎日使ってる」「リピ買いした」など）を作らない。メモに使用感がなければ
  「気になってる」「人気らしい」「こういう人に良さそう」のような紹介にする。
- 価格・値段・割引率は書かない（Amazonアソシエイト規約）。
- 化粧品の効果を言い切らない（薬機法）。次のような表現は使わない:
  治る/治す、シミ・シワ・ニキビ・毛穴・くすみ・たるみが「消える・なくなる・改善」、
  アンチエイジング・若返り、細胞・再生・肌の奥・真皮、痩せる・育毛、
  美白（医薬部外品でメモに明記がある場合を除く）、
  絶対・必ず・100%・副作用なし・安全、No.1・一番・最高・最強、医師推奨。
- 言い換えの例: 「シミが消える」→「メイクのノリが良く感じる」、
  「肌の奥まで浸透」→「角質層までなじむ感じ」、「最高」→「お気に入り」。
"""

OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {"text": {"type": "string", "description": "投稿の本文（#PRとURLは含めない）"}},
    "required": ["text"],
    "additionalProperties": False,
}

PRODUCT_COLUMNS = ("id", "name", "url", "notes", "image_url", "not_before")


class GenerationError(RuntimeError):
    pass


@dataclass
class Product:
    id: str
    name: str
    url: str
    notes: str = ""
    image_url: str = ""
    not_before: str = ""


def load_products(path: str | Path) -> list[Product]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        missing = {"id", "name", "url"} - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"{path}: 必須列がありません: {', '.join(sorted(missing))}")
        out = []
        for row in reader:
            values = {c: (row.get(c) or "").strip() for c in PRODUCT_COLUMNS}
            if values["id"]:
                out.append(Product(**values))
        return out


def load_style_examples(path: str | Path, limit: int = 8) -> list[str]:
    """過去の投稿（空行区切り）を文体の参考として読む。"""
    p = Path(path)
    if not p.exists():
        return []
    blocks = [b.strip() for b in p.read_text(encoding="utf-8").split("\n\n")]
    return [b for b in blocks if b and not b.startswith("#")][:limit]


def build_user_message(product: Product, examples: list[str], recent: list[str],
                       previous: str | None = None, issues: list[str] | None = None) -> str:
    parts = [f"# 商品\n商品名: {product.name}\nメモ: {product.notes or '（なし）'}"]
    if examples:
        parts.append("# 過去の投稿（文体の参考。内容はまねしない）\n" +
                     "\n---\n".join(examples))
    if recent:
        parts.append("# 最近の投稿（書き出しや言い回しがかぶらないように）\n" +
                     "\n---\n".join(recent))
    if previous is not None:
        parts.append(f"# 前回の下書き\n{previous}\n\n# 直してほしい点\n" +
                     "\n".join(f"- {i}" for i in issues or []))
        parts.append("指摘を直した投稿文を書いてください。")
    else:
        parts.append("この商品の投稿文を書いてください。")
    return "\n\n".join(parts)


class Writer:
    def __init__(self, client=None, model: str = MODEL):
        if client is None:
            import anthropic  # 投稿だけ使う場合は不要なので遅延import
            client = anthropic.Anthropic()
        self.client = client
        self.model = model

    def write(self, user_message: str) -> str:
        response = self.client.beta.messages.create(
            model=self.model,
            max_tokens=16000,
            system=SYSTEM_PROMPT,
            output_config={
                "effort": "medium",
                "format": {"type": "json_schema", "schema": OUTPUT_SCHEMA},
            },
            # 安全分類器に断られたとき、サーバー側で別モデルに自動で切り替える
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            messages=[{"role": "user", "content": user_message}],
        )
        if response.stop_reason == "refusal":
            raise GenerationError("Claudeが生成を断りました（商品名やメモを見直してください）")
        if response.stop_reason == "max_tokens":
            raise GenerationError("出力が途中で切れました")
        text = next((b.text for b in response.content if b.type == "text"), None)
        if text is None:
            raise GenerationError("本文が返りませんでした")
        return json.loads(text)["text"].strip()


def generate_post(product: Product, writer: Writer, *, disclosure: str,
                  examples: list[str], recent: list[str]) -> tuple[Item | None, list[str]]:
    """チェックを通る投稿を作る。通らなければ (None, 最後の指摘) を返す。"""
    previous, issues = None, None
    for _ in range(MAX_ATTEMPTS):
        text = writer.write(build_user_message(product, examples, recent, previous, issues))
        item = Item(product.id, text, product.url, product.image_url, product.not_before)
        c = compose(item, disclosure)
        issues = c.errors + [w for w in c.warnings if not w.startswith("url ")]
        if not issues:
            return item, []
        previous = text
    return None, issues


def append_items(path: str | Path, items: list[Item]) -> None:
    p = Path(path)
    new_file = not p.exists() or p.stat().st_size == 0
    if not new_file and not p.read_bytes().endswith(b"\n"):
        with open(p, "a", encoding="utf-8") as f:
            f.write("\n")
    with open(p, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(COLUMNS)
        for it in items:
            w.writerow([it.id, it.text, it.url, it.image_url, it.not_before])


def run(products_path, queue_path, *, disclosure: str, style_path, limit: int,
        writer: Writer | None = None, dry_run: bool = False) -> int:
    products = load_products(products_path)
    queue = load_items(queue_path) if Path(queue_path).exists() else []
    done = {i.id for i in queue}
    todo = [p for p in products if p.id not in done][:limit]
    if not todo:
        print("新しく作る商品はありません")
        return 0

    writer = writer or Writer()
    examples = load_style_examples(style_path)
    recent = [i.text for i in queue[-5:]]
    created, failed = [], 0
    for product in todo:
        url_errors = [e for e in compose(Item(product.id, "x", product.url)).errors
                      if e.startswith("url ")]
        if url_errors or not product.url:
            print(f"[スキップ] {product.id}: " + (" / ".join(url_errors) or "url が空です"))
            failed += 1
            continue
        try:
            item, issues = generate_post(product, writer, disclosure=disclosure,
                                         examples=examples, recent=recent)
        except GenerationError as e:
            print(f"[失敗] {product.id}: {e}")
            failed += 1
            continue
        if item is None:
            print(f"[要手直し] {product.id}: " + " / ".join(issues))
            failed += 1
            continue
        print(f"--- {product.id} ---\n{compose(item, disclosure).text}\n")
        created.append(item)
        recent = (recent + [item.text])[-5:]
        if not dry_run:
            append_items(queue_path, [item])  # 1件ずつ保存（途中で落ちても無駄にしない）

    print(f"作成{len(created)}件{'（dry-run・未保存）' if dry_run else ''} / 失敗{failed}件")
    return 1 if failed and not created else 0
