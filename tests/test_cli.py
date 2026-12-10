# 白名单与交互式禁跑的判定（对应 webui 09 票的语义）。
import unittest
from unittest.mock import patch

from assistant import cli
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


class CommandArgv(unittest.TestCase):
    def test_windows_uses_cmd_c_and_keeps_args(self):
        with patch.object(cli.os, "name", "nt"), \
             patch.object(cli.shutil, "which", return_value=None):
            argv = cli.command_argv(["agent-autoloop", "emit", "a.b"])
        self.assertEqual(argv[:2], ["cmd", "/c"])
        self.assertEqual(argv[-2:], ["emit", "a.b"])
        self.assertIn("agent-autoloop.cmd", argv[2])

    def test_posix_uses_entry_directly(self):
        with patch.object(cli.os, "name", "posix"), \
             patch.object(cli.shutil, "which", return_value="/usr/bin/agent-autoloop"):
            argv = cli.command_argv(["agent-autoloop", "status"])
        self.assertEqual(argv, ["/usr/bin/agent-autoloop", "status"])


class KeyNew(unittest.TestCase):
    def test_returns_last_nonempty_line_as_key(self):
        with patch.object(cli, "capture", return_value=(0, "登记中…\nsk-abcdef\n", "")):
            key, err = cli.key_new("channel", "assistant")
        self.assertEqual(key, "sk-abcdef")
        self.assertEqual(err, "")

    def test_failure_returns_none_with_error(self):
        with patch.object(cli, "capture", return_value=(1, "", "没权限")):
            key, err = cli.key_new("channel", "assistant")
        self.assertIsNone(key)
        self.assertEqual(err, "没权限")


class EmitDryRun(unittest.TestCase):
    def test_builds_all_flags_and_dry_run(self):
        def fake_capture(argv):
            self.argv = argv
            return (0, "预览", "")
        with patch.object(cli, "capture", side_effect=fake_capture):
            out, err = cli.emit_dry_run({
                "type": "dev.start", "subject": "s", "summary": "m",
                "detail": "d", "link": "l",
            })
        self.assertEqual(out, "预览")
        self.assertEqual(err, "")
        self.assertEqual(self.argv, [
            "agent-autoloop", "emit", "dev.start",
            "--subject", "s", "--summary", "m", "--detail", "d", "--link", "l", "--dry-run",
        ])

    def test_omits_optional_flags(self):
        def fake_capture(argv):
            self.argv = argv
            return (0, "", "")
        with patch.object(cli, "capture", side_effect=fake_capture):
            cli.emit_dry_run({"type": "dev.start"})
        self.assertEqual(self.argv, ["agent-autoloop", "emit", "dev.start", "--dry-run"])
