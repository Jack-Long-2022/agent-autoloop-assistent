# 白名单与交互式禁跑的判定（对应 webui 09 票的语义）。
import unittest

from assistant.cli import check_command


class CheckCommand(unittest.TestCase):
    def test_rejects_non_autoloop(self):
        for line in ["dir C:\\", "rm -rf /", "node -v"]:
            with self.assertRaises(ValueError, msg=line) as ctx:
                check_command(line)
            self.assertIn("只跑 agent-autoloop", str(ctx.exception))

    def test_rejects_interactive(self):
        for word in ["restore", "uninstall", "init", "join", "mcp"]:
            with self.assertRaises(ValueError, msg=word) as ctx:
                check_command(f"agent-autoloop {word}")
            self.assertIn("终端", str(ctx.exception))

    def test_passes_normal(self):
        self.assertEqual(check_command("agent-autoloop status"),
                         ["agent-autoloop", "status"])
        # 多余空白收拢；中文参数原样保留
        self.assertEqual(check_command("  agent-autoloop   emit  try.x --subject a-b "),
                         ["agent-autoloop", "emit", "try.x", "--subject", "a-b"])
        with self.assertRaises(ValueError):
            check_command("   ")
