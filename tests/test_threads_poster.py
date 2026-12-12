import io
import json
import tempfile
import unittest
import urllib.error
import urllib.parse
from argparse import Namespace
from datetime import datetime
from pathlib import Path

from threads_poster.__main__ import cmd_post
from threads_poster.compose import Item, compose
from threads_poster.post_queue import JST, State, due_items, load_items
from threads_poster.threads_api import ThreadsAPIError, ThreadsClient


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeOpener:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, req, timeout=None):
        self.calls.append(req)
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return FakeResp(json.dumps(r).encode())


class ComposeTest(unittest.TestCase):
    def test_adds_disclosure_and_url(self):
        c = compose(Item("a", "いい商品", "https://amzn.to/abc"))
        self.assertTrue(c.ok)
        self.assertEqual(c.text, "#PR いい商品\nhttps://amzn.to/abc")
        c = compose(Item("a", "いい商品", "https://amzn.to/abc"), disclosure="【PR】")
        self.assertEqual(c.text, "【PR】いい商品\nhttps://amzn.to/abc")

    def test_does_not_duplicate_disclosure(self):
        c = compose(Item("a", "#PR いい商品", "https://amzn.to/abc"))
        self.assertEqual(c.text.count("#PR"), 1)

    def test_hashtag_disclosure_goes_first(self):
        c = compose(Item("a", "いい商品", "https://amzn.to/abc"), disclosure="#PR")
        self.assertTrue(c.text.startswith("#PR いい商品"))

    def test_rejects_price(self):
        for t in ("今なら1,980円", "¥2980", "１万円以下"):
            self.assertFalse(compose(Item("a", t, "https://amzn.to/x")).ok, t)
        self.assertTrue(compose(Item("a", "¥2980", "https://amzn.to/x"),
                                allow_price=True).ok)

    def test_no_link_post_has_no_disclosure(self):
        c = compose(Item("tip", "冬の保湿、みんなどうしてる？"))
        self.assertTrue(c.ok)
        self.assertEqual(c.text, "冬の保湿、みんなどうしてる？")
        self.assertEqual(c.warnings, [])

    def test_placeholder_url_rejected(self):
        self.assertFalse(compose(Item("a", "x", "https://amzn.to/XXXXXXX")).ok)

    def test_too_long(self):
        self.assertFalse(compose(Item("a", "あ" * 500, "https://amzn.to/x")).ok)

    def test_warns_non_amazon(self):
        c = compose(Item("a", "x", "https://example.com/"))
        self.assertTrue(c.ok)
        self.assertTrue(c.warnings)
        self.assertFalse(compose(Item("a", "x", "https://www.amazon.co.jp/dp/B0")).warnings)


class BeautyTest(unittest.TestCase):
    def test_flags_risky_claims(self):
        for t in ("シミが消えた", "ニキビが治る", "毛穴が目立たなくなる…じゃなく毛穴が消える",
                  "アンチエイジングに", "肌の奥まで浸透", "絶対おすすめ", "No.1美容液"):
            c = compose(Item("a", t, "https://amzn.to/x"))
            self.assertTrue(c.ok, t)  # 注意のみ、投稿は止めない
            self.assertTrue(any("薬機法" in w or "景表法" in w or "ガイドライン" in w
                                for w in c.warnings), t)

    def test_plain_review_has_no_warning(self):
        c = compose(Item("a", "ベタつかないのにしっとり。香りも控えめで使いやすい",
                         "https://amzn.to/x"))
        self.assertEqual(c.warnings, [])


class QueueTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.csv = self.dir / "posts.csv"
        self.csv.write_text(
            "id,text,url,image_url,not_before\n"
            "a,one,https://amzn.to/1,,\n"
            ",,,,\n"
            "b,two,https://amzn.to/2,,2026-12-20 09:00\n"
            "c,three 1000円,https://amzn.to/3,,\n"
            "d,four,https://amzn.to/4,,\n",
            encoding="utf-8")
        self.state = self.dir / "posted.json"

    def args(self, **kw):
        base = dict(queue=self.csv, state=self.state, disclosure="【PR】",
                    allow_price=False, dry_run=False, max=1, min_interval=120,
                    topic="美容")
        base.update(kw)
        return Namespace(**base)

    def test_due_respects_not_before_jst(self):
        items = load_items(self.csv)
        st = State(self.state)
        before = datetime(2026, 12, 20, 8, 59, tzinfo=JST)
        after = datetime(2026, 12, 20, 9, 0, tzinfo=JST)
        self.assertEqual([i.id for i in due_items(items, st, before)], ["a", "c", "d"])
        self.assertEqual([i.id for i in due_items(items, st, after)], ["a", "b", "c", "d"])

    def test_duplicate_id(self):
        self.csv.write_text("id,text\nx,1\nx,2\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            load_items(self.csv)

    def test_post_flow_interval_and_skip_invalid(self):
        now = datetime(2026, 12, 12, 9, 0, tzinfo=JST)
        client = ThreadsClient("tok", opener=FakeOpener([
            {"id": "c1"}, {"status": "FINISHED"}, {"id": "p1"},
            {"id": "c2"}, {"status": "FINISHED"}, {"id": "p2"},
        ]), sleep=lambda s: None)

        self.assertEqual(cmd_post(self.args(), now, client), 0)
        self.assertEqual(State(self.state).posted["a"]["post_id"], "p1")

        # 120分経っていなければ投稿しない
        cmd_post(self.args(), datetime(2026, 12, 12, 10, 0, tzinfo=JST), client)
        self.assertEqual(len(State(self.state).posted), 1)

        # 価格入りの c は飛ばして d を投稿
        cmd_post(self.args(), datetime(2026, 12, 12, 11, 0, tzinfo=JST), client)
        self.assertEqual(set(State(self.state).posted), {"a", "d"})

    def test_dry_run_does_not_post(self):
        now = datetime(2026, 12, 12, 9, 0, tzinfo=JST)
        opener = FakeOpener([])
        cmd_post(self.args(dry_run=True, max=5), now,
                 ThreadsClient("tok", opener=opener))
        self.assertEqual(opener.calls, [])
        self.assertFalse(self.state.exists())


class ClientTest(unittest.TestCase):
    def test_post_sends_expected_requests(self):
        opener = FakeOpener([{"id": "c1"}, {"status": "IN_PROGRESS"},
                             {"status": "FINISHED"}, {"id": "p1"}])
        sleeps = []
        client = ThreadsClient("tok", opener=opener, sleep=sleeps.append)
        self.assertEqual(client.post("hello", "https://img/x.jpg"), "p1")
        create = opener.calls[0]
        self.assertTrue(create.full_url.endswith("/me/threads"))
        body = urllib.parse.parse_qs(create.data.decode())
        self.assertEqual(body["media_type"], ["IMAGE"])
        self.assertEqual(body["image_url"], ["https://img/x.jpg"])
        self.assertTrue(opener.calls[-1].full_url.endswith("/me/threads_publish"))
        self.assertEqual(sleeps, [5])

    def test_topic_tag_sent_and_fallback(self):
        opener = FakeOpener([{"id": "c1"}, {"status": "FINISHED"}, {"id": "p1"}])
        ThreadsClient("tok", opener=opener).post("hi", topic_tag="美容")
        body = urllib.parse.parse_qs(opener.calls[0].data.decode())
        self.assertEqual(body["topic_tag"], ["美容"])

        err = urllib.error.HTTPError("u", 400, "bad", {},
                                     io.BytesIO(b'{"error":{"message":"Invalid parameter"}}'))
        opener = FakeOpener([err, {"id": "c2"}, {"status": "FINISHED"}, {"id": "p2"}])
        self.assertEqual(ThreadsClient("tok", opener=opener).post("hi", topic_tag="美容"), "p2")
        retry = urllib.parse.parse_qs(opener.calls[1].data.decode())
        self.assertNotIn("topic_tag", retry)

    def test_error_message_hides_token(self):
        err = urllib.error.HTTPError(
            "https://x?access_token=SECRET", 400, "bad", {},
            io.BytesIO(b'{"error":{"message":"Invalid parameter"}}'))
        client = ThreadsClient("SECRET", opener=FakeOpener([err]))
        with self.assertRaises(ThreadsAPIError) as cm:
            client.create_container("x")
        self.assertIn("Invalid parameter", str(cm.exception))
        self.assertNotIn("SECRET", str(cm.exception))

    def test_container_error(self):
        client = ThreadsClient("t", opener=FakeOpener([{"status": "ERROR",
                                                        "error_message": "bad img"}]))
        with self.assertRaises(ThreadsAPIError):
            client.wait_until_ready("c1")


if __name__ == "__main__":
    unittest.main()
