# 公众号文章目录流水线：采集、去重、状态、重试、异常路径。
import argparse
import contextlib
import datetime as dt
import io
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from tools.wechat_article import pipeline as pl  # noqa: E402

VALID = "# 标题一\n\n这是一段足够长的正文内容，用来测试采集器能不能正常发出事件。\n\n- 第一点\n- 第二点\n"


class WechatPipeline(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.target = os.path.join(self.tmp.name, "articles")
        self.state = os.path.join(self.tmp.name, "state.json")
        os.makedirs(self.target)

    def write(self, name, content):
        path = os.path.join(self.target, name)
        mode = "wb" if isinstance(content, bytes) else "w"
        kwargs = {} if isinstance(content, bytes) else {"encoding": "utf-8"}
        with open(path, mode, **kwargs) as handle:
            handle.write(content)
        return path

    def collect(self):
        args = argparse.Namespace(target=self.target, state=self.state, context="")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            pl.collect(args)
        return out.getvalue()

    @staticmethod
    def events(text):
        marker = "```agent-autoloop\n"
        if marker not in text:
            return []
        return json.loads(text.split(marker, 1)[1].split("\n```", 1)[0]).get("events", [])

    def load(self):
        with open(self.state, encoding="utf-8") as handle:
            return json.load(handle)

    def test_collect_emits_once_and_dedups_by_content(self):
        self.write("a.md", VALID)
        self.write("copy.md", VALID)
        events = self.events(self.collect())
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["type"], "article.new")
        aid = events[0]["subject"]
        self.assertEqual(self.events(self.collect()), [], "重复扫描不能重复发事件")
        state = self.load()["articles"]
        self.assertEqual(len(state), 1, "同内容两份文件只算一篇")
        self.assertEqual(state[aid]["status"], "new")
        self.assertEqual(len(state[aid]["events"]), 1)

    def test_invalid_article_emitted_once(self):
        self.write("bad.md", b"\x00\xff not an article")
        events = self.events(self.collect())
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["type"], "article.invalid")
        self.assertIn("二进制", events[0]["summary"])
        self.assertEqual(self.events(self.collect()), [])
        state = self.load()["articles"]
        self.assertEqual(next(iter(state.values()))["status"], "invalid")

    def test_failed_article_retries_after_cooldown(self):
        self.write("a.md", VALID)
        aid = self.events(self.collect())[0]["subject"]
        state = self.load()
        old = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=10)).isoformat().replace("+00:00", "Z")
        state["articles"][aid].update({"status": "failed", "last_error_at": old})
        pl.save_state(self.state, state)
        retry = self.events(self.collect())
        self.assertEqual(len(retry), 1)
        self.assertTrue(retry[0]["id"].endswith("-r1"))

    def test_publish_state_transitions_are_idempotent(self):
        self.write("a.md", VALID)
        aid = self.events(self.collect())[0]["subject"]

        def run(action, **kwargs):
            args = argparse.Namespace(action=action, state=self.state, article_id=aid,
                                      path="", title="", info_id="", media_id="",
                                      account_id="", reason="")
            for key, value in kwargs.items():
                setattr(args, key, value)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                pl.mutate(args)
            return json.loads(out.getvalue())

        self.assertFalse(run("claim")["skip"])
        run("composed", info_id="yx50test")
        again = run("claim")
        self.assertTrue(again["skip"])
        self.assertEqual(again["info_id"], "yx50test")
        self.assertEqual(run("published", media_id="m-1", account_id="acct-1")["media_id"], "m-1")
        self.assertEqual(self.load()["articles"][aid]["status"], "published")
        self.assertEqual(self.events(self.collect()), [], "发布成功后不再重复发事件")

    def test_blocks_are_flat_and_nonempty(self):
        path = self.write("a.md", VALID)
        with open(path, encoding="utf-8") as handle:
            blocks = pl.markdown_blocks(handle.read())
        self.assertTrue(blocks)
        self.assertEqual(blocks[0]["type"], "lead")
        self.assertIn("list", [block["type"] for block in blocks])
        for block in blocks:
            self.assertIn("type", block)
            self.assertNotIn("blocks", block)

    def test_missing_directory_returns_notice(self):
        shutil_target = os.path.join(self.tmp.name, "gone")
        args = argparse.Namespace(target=shutil_target, state=self.state, context="")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            pl.collect(args)
        text = out.getvalue()
        self.assertIn("没跑成", text)
        self.assertIn("wechat-article-dir-missing", text)

    def test_corrupt_state_recovers_with_backup(self):
        with open(self.state, "w", encoding="utf-8") as handle:
            handle.write("{not json")
        self.write("a.md", VALID)
        self.assertEqual(len(self.events(self.collect())), 1)
        self.assertTrue(any(name.startswith("state.json.bad-") for name in os.listdir(self.tmp.name)))
        self.assertEqual(self.load()["version"], 1)


if __name__ == "__main__":
    unittest.main()
