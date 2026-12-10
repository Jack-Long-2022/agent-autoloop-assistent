# 保存链路的安全基线：备份 → 写盘 → check → 失败恢复。
# mock 掉 jsonio/cli/env，不碰真实 rules.json，也不启动中台。
import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from assistant import installer


class SaveRulesText(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "rules.json")

    def test_rejects_invalid_json_before_any_write(self):
        with patch.object(installer.jsonio, "save_with_backup") as backup:
            ok, msg = installer.save_rules_text("{bad")
        self.assertFalse(ok)
        self.assertIn("JSON", msg)
        backup.assert_not_called()

    def test_success_touches_backup_and_check(self):
        backup_path = os.path.join(self.tmp.name, "bak")
        with patch.object(installer.env, "rules_file", return_value=self.path), \
             patch.object(installer.jsonio, "save_with_backup", return_value=backup_path) as backup, \
             patch.object(installer.cli, "capture", return_value=(0, "ok", "")) as capture:
            ok, msg = installer.save_rules_text('{"rules": []}')
        self.assertTrue(ok)
        self.assertIn("备份", msg)
        backup.assert_called_once()
        capture.assert_called_once_with(["agent-autoloop", "check"])

    def test_check_failure_restores_original(self):
        backup_path = os.path.join(self.tmp.name, "bak")
        with patch.object(installer.env, "rules_file", return_value=self.path), \
             patch.object(installer.jsonio, "save_with_backup", return_value=backup_path), \
             patch.object(installer.cli, "capture", return_value=(1, "", "check failed")), \
             patch.object(installer.shutil, "copy2") as restore:
            ok, msg = installer.save_rules_text('{"rules": []}')
        self.assertFalse(ok)
        self.assertIn("已恢复原文件", msg)
        restore.assert_called_once_with(backup_path, self.path)


class InstallIdempotent(unittest.TestCase):
    def test_already_installed_does_nothing(self):
        log = MagicMock()
        with patch.object(installer.env, "assistant_secret", return_value={"key": "k"}), \
             patch.object(installer, "_channel_registered", return_value=True), \
             patch.object(installer.cli, "key_new") as key_new, \
             patch.object(installer.jsonio, "save_with_backup") as backup:
            self.assertTrue(installer.install(log))
        key_new.assert_not_called()
        backup.assert_not_called()
        self.assertIn("不用再装", " ".join(str(c) for c in log.call_args_list))


class Preflight(unittest.TestCase):
    def test_preflight_returns_check_tuples(self):
        with patch.object(installer.env, "HOME", "/fake/home"), \
             patch.object(installer.os.path, "isdir", return_value=True), \
             patch.object(installer.shutil, "which", return_value=None), \
             patch.object(installer.env, "cli_entry", return_value="/fake/cli.cmd"), \
             patch.object(installer.os.path, "exists", return_value=True), \
             patch.object(installer.env, "hub_config", return_value=None), \
             patch.object(installer.env, "load_json", return_value={}), \
             patch.object(installer.env, "assistant_secret", return_value=None), \
             patch.object(installer, "_channel_registered", return_value=False):
            checks = installer.preflight()
        names = [c[0] for c in checks]
        for expected in ("安装目录", "命令可用", "config.json", "rules.json", "助手已安装"):
            self.assertIn(expected, names)
        self.assertTrue(all(isinstance(c, tuple) and len(c) == 3 for c in checks))


if __name__ == "__main__":
    unittest.main()
