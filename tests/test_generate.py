import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from threads_poster.generate import (GenerationError, Product, Writer,
                                     build_user_message, generate_post, run)
from threads_poster.post_queue import load_items


class FakeMessages:
    def __init__(self, texts, stop_reason="end_turn"):
        self.texts = list(texts)
        self.stop_reason = stop_reason
        self.calls = []

    def create(self, **kw):
        self.calls.append(kw)
        text = self.texts.pop(0)
        return SimpleNamespace(
            stop_reason=self.stop_reason,
            content=[SimpleNamespace(type="thinking", thinking=""),
                     SimpleNamespace(type="text", text=json.dumps({"text": text}))])


def fake_writer(texts, **kw):
    messages = FakeMessages(texts, **kw)
    client = SimpleNamespace(beta=SimpleNamespace(messages=messages))
    return Writer(client), messages


PRODUCT = Product("cream-001", "保湿クリーム", "https://amzn.to/abc123", "夜に使ってる。ベタつかない")


class GenerateTest(unittest.TestCase):
    def test_request_shape(self):
        writer, msgs = fake_writer(["しっとりする保湿クリーム🫶"])
        item, issues = generate_post(PRODUCT, writer, disclosure="【PR】",
                                     examples=[], recent=[])
        self.assertEqual(issues, [])
        self.assertEqual(item.text, "しっとりする保湿クリーム🫶")
        kw = msgs.calls[0]
        self.assertEqual(kw["model"], "claude-opus-5-5")
        self.assertEqual(kw["fallbacks"], "default")
        self.assertEqual(kw["output_config"]["format"]["type"], "json_schema")
        self.assertIn("夜に使ってる", kw["messages"][0]["content"])

    def test_rewrites_when_risky(self):
        writer, msgs = fake_writer(["シミが消えた！最高", "メイクのノリが良く感じる✨"])
        item, _ = generate_post(PRODUCT, writer, disclosure="【PR】", examples=[], recent=[])
        self.assertEqual(item.text, "メイクのノリが良く感じる✨")
        second = msgs.calls[1]["messages"][0]["content"]
        self.assertIn("シミが消えた！最高", second)
        self.assertIn("薬機法", second)

    def test_gives_up_after_attempts(self):
        writer, _ = fake_writer(["1,980円で買える"] * 3)
        item, issues = generate_post(PRODUCT, writer, disclosure="【PR】", examples=[], recent=[])
        self.assertIsNone(item)
        self.assertTrue(issues)

    def test_refusal(self):
        writer, _ = fake_writer(["x"], stop_reason="refusal")
        with self.assertRaises(GenerationError):
            writer.write("x")

    def test_message_without_notes_says_none(self):
        msg = build_user_message(Product("a", "リップ", "https://amzn.to/x"), [], [])
        self.assertIn("メモ: （なし）", msg)

    def test_run_appends_only_new_products(self):
        d = Path(tempfile.mkdtemp())
        (d / "products.csv").write_text(
            "id,name,url,notes\n"
            "old,古い商品,https://amzn.to/old1,\n"
            "new,新しい商品,https://amzn.to/new1,\n"
            "bad,サンプル,https://amzn.to/XXXXXXX,\n", encoding="utf-8")
        (d / "posts.csv").write_text(
            "id,text,url,image_url,not_before\nold,前の投稿,https://amzn.to/old1,,", encoding="utf-8")
        writer, msgs = fake_writer(["新しい商品の紹介です"])
        run(d / "products.csv", d / "posts.csv", disclosure="【PR】",
            style_path=d / "none.txt", limit=5, writer=writer)
        items = load_items(d / "posts.csv")
        self.assertEqual([i.id for i in items], ["old", "new"])
        self.assertEqual(items[1].text, "新しい商品の紹介です")
        self.assertEqual(len(msgs.calls), 1)  # サンプルURLはAPIを呼ばずにスキップ
        self.assertIn("前の投稿", msgs.calls[0]["messages"][0]["content"])


if __name__ == "__main__":
    unittest.main()
