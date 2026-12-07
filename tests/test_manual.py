# 手册提取：对真 CLI 源码跑，断言主要命令齐、emit 的 flags、常量引用可解析。
import os
import unittest

from assistant.env import cli_main
from assistant.manual import extract_manual


class Manual(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # 手册从本机引擎源码提取；CI 等未安装 agent-autoloop 的环境直接跳过。
        path = cli_main()
        if not os.path.exists(path):
            raise unittest.SkipTest(f"未安装 agent-autoloop，跳过手册提取测试：{path}")
        with open(path, encoding="utf-8") as f:
            cls.commands = extract_manual(f.read())

    def test_main_commands_present(self):
        names = [c["name"] for c in self.commands]
        for expected in ["status", "emit", "run", "pause", "resume", "key", "check", "stop", "answer", "resolve"]:
            self.assertIn(expected, names, f"手册缺 {expected}（有 {','.join(names)}）")

    def test_emit(self):
        emit = next(c for c in self.commands if c["name"] == "emit")
        self.assertIn("--subject", emit["usage"])
        self.assertIn("--dry-run", emit["usage"])
        for flag in ["subject", "summary", "detail", "link", "dry-run"]:
            self.assertIn(flag, emit["flags"])

    def test_constant_usage_resolved(self):
        status = next(c for c in self.commands if c["name"] == "status")
        self.assertGreater(len(status["usage"]), 20, "status 的用法文本应是一段说明（引用常量也能解析）")

    def test_single_line_item_not_lost(self):
        # 单行写法的命令项（如 mcp: { ... },）逐行分块也不能漏
        names = [c["name"] for c in self.commands]
        self.assertIn("mcp", names)
