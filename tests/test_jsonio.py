# rules.json 的合并与写盘：不动其他内容、先备份、格式与引擎字节级一致。
import json
import os
import tempfile
import unittest

from assistant.jsonio import dump, merge_channel, save_with_backup

ROUND = {
    "rules": [{"name": "试一下", "when": {"type": "try.*"}, "to": ["edit"], "cwd": "~/try"}],
    "channels": {"desktop": {"name": "桌面", "answerers": ["desktop"]}},
}


class Jsonio(unittest.TestCase):
    def test_merge_keeps_everything_and_order(self):
        rules = json.loads(json.dumps(ROUND))
        merge_channel(rules, "assistant", {"name": "助手", "answerers": ["assistant"]})
        self.assertEqual(rules["rules"], ROUND["rules"])
        self.assertEqual(rules["channels"]["desktop"], ROUND["channels"]["desktop"])
        self.assertEqual(rules["channels"]["assistant"], {"name": "助手", "answerers": ["assistant"]})
        # 已有通道保位置，新通道追加尾
        self.assertEqual(list(rules["channels"]), ["desktop", "assistant"])

    def test_merge_updates_in_place(self):
        rules = json.loads(json.dumps(ROUND))
        rules["channels"]["assistant"] = {"name": "旧"}
        merge_channel(rules, "assistant", {"name": "助手", "answerers": ["assistant"]})
        self.assertEqual(list(rules["channels"]), ["desktop", "assistant"])
        self.assertEqual(rules["channels"]["assistant"]["name"], "助手")

    def test_backup_and_format(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "rules.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write(dump(ROUND))
            merged = json.loads(json.dumps(ROUND))
            merge_channel(merged, "assistant", {"name": "助手", "answerers": ["assistant"]})
            backup = save_with_backup(path, merged)
            self.assertTrue(os.path.exists(backup), "改前应有备份")
            with open(path, encoding="utf-8") as f:
                text = f.read()
            self.assertIn("助手", text)          # 中文不转义
            self.assertTrue(text.startswith('{\n  "'))  # 2 空格缩进
            self.assertTrue(text.endswith("\n"))  # 末尾换行
            self.assertEqual(json.loads(text), merged)
            # 原备份内容还是旧的
            with open(backup, encoding="utf-8") as f:
                self.assertNotIn("assistant", f.read())


if __name__ == "__main__":
    unittest.main()
