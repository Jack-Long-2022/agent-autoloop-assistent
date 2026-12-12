# 自定义规则文件：选择、校验、预演、备份导入的行为测试。
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from assistant import jsonio, rule_config

CUSTOM = {
    "rules": [
        {"name": "自定义试跑", "when": {"source": "local", "types": ["try.*"]},
         "to": "claude", "prompt": "试一下"},
        {"name": "自定义定时", "when": {"cron": "0 9 * * *"}, "to": "claude", "prompt": "早报"},
    ]
}

CURRENT = {
    "timezone": "Asia/Shanghai",
    "rules": [{"name": "原有规则", "when": {"source": "local", "types": ["old.*"]}, "to": "claude"}],
    "channels": {"desktop": {"name": "桌面通知"}},
}


class RuleConfig(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.custom = os.path.join(self.tmp.name, "custom.json")
        self.current = os.path.join(self.tmp.name, "rules.json")
        with open(self.custom, "w", encoding="utf-8") as handle:
            handle.write(jsonio.dump(CUSTOM))
        with open(self.current, "w", encoding="utf-8") as handle:
            handle.write(jsonio.dump(CURRENT))

    def test_list_rule_files_only_json_and_no_backups(self):
        folder = os.path.join(self.tmp.name, "pool")
        os.makedirs(folder)
        for name in ("a.json", "B.JSON", "skip.txt", "~$a.json", "a.json.bak-1", ".hidden.json"):
            with open(os.path.join(folder, name), "w", encoding="utf-8") as handle:
                handle.write("{}")
        names = [os.path.basename(path) for path in rule_config.list_rule_files(folder)]
        self.assertEqual(names, ["B.JSON", "a.json"])
        self.assertEqual(rule_config.list_rule_files(os.path.join(folder, "missing")), [])

    def test_validate_ok_and_rejects_bad_json(self):
        ok, message, data = rule_config.validate_rule_file(self.custom)
        self.assertTrue(ok, message)
        self.assertEqual(len(data["rules"]), 2)
        with open(self.custom, "w", encoding="utf-8") as handle:
            handle.write("{bad json")
        ok, message, _ = rule_config.validate_rule_file(self.custom)
        self.assertFalse(ok)
        self.assertIn("JSON", message)

    def test_validate_rejects_bad_structure_and_duplicate_names(self):
        cases = [
            [],
            {"rules": {}},
            {"rules": [{"name": "缺 when", "to": "claude"}]},
            {"rules": [{"name": "", "when": {}, "to": "claude"}]},
            {"rules": [{"name": "同名", "when": {}, "to": "claude"},
                       {"name": "同名", "when": {}, "to": "claude"}]},
        ]
        for data in cases:
            with self.subTest(data=data):
                ok, errors = rule_config.validate_data(data)
                self.assertFalse(ok)
                self.assertTrue(errors)

    def test_preview_matches_source_and_types(self):
        ok, _, data = rule_config.validate_rule_file(self.custom)
        self.assertTrue(ok)
        matched, text = rule_config.preview(data, {"source": "local", "types": ["try.start"]})
        self.assertEqual(matched, ["自定义试跑"])
        self.assertIn("定时规则不参与事件预演", text)
        matched, _ = rule_config.preview(data, {"source": "feishu", "types": ["try.start"]})
        self.assertEqual(matched, [])

    def test_import_adds_rules_with_backup_and_keeps_other_sections(self):
        with patch.object(rule_config.cli, "capture", return_value=(0, "ok", "")) as capture:
            ok, message = rule_config.import_rule_file(self.custom, self.current)
        self.assertTrue(ok, message)
        capture.assert_called_once_with(["agent-autoloop", "check"])
        rules = jsonio.load(self.current)
        self.assertEqual([r["name"] for r in rules["rules"]],
                         ["原有规则", "自定义试跑", "自定义定时"])
        self.assertEqual(rules["channels"], CURRENT["channels"])
        self.assertEqual(rules["timezone"], CURRENT["timezone"])
        backups = [name for name in os.listdir(self.tmp.name) if name.startswith("rules.json.bak-")]
        self.assertEqual(len(backups), 1)
        self.assertEqual(jsonio.load(os.path.join(self.tmp.name, backups[0])), CURRENT)
        self.assertIn("备份", message)

    def test_import_skips_duplicate_names(self):
        with patch.object(rule_config.cli, "capture", return_value=(0, "ok", "")):
            ok, message = rule_config.import_rule_file(self.custom, self.current)
            self.assertTrue(ok, message)
            ok, message = rule_config.import_rule_file(self.custom, self.current)
        self.assertFalse(ok)
        self.assertIn("没有新规则", message)
        self.assertEqual(len(jsonio.load(self.current)["rules"]), 3)

    def test_import_restores_original_when_check_fails(self):
        with patch.object(rule_config.cli, "capture", return_value=(1, "", "check failed")):
            ok, message = rule_config.import_rule_file(self.custom, self.current)
        self.assertFalse(ok)
        self.assertIn("已恢复原文件", message)
        self.assertEqual(jsonio.load(self.current), CURRENT)

    def test_conflict_detection_and_overwrite(self):
        with patch.object(rule_config.cli, "capture", return_value=(0, "ok", "")):
            rule_config.import_rule_file(self.custom, self.current)
        self.assertEqual(rule_config.detect_conflicts(self.custom, self.current),
                         ["自定义试跑", "自定义定时"])
        changed = jsonio.load(self.custom)
        changed["rules"][0]["prompt"] = "改过的提示词"
        with open(self.custom, "w", encoding="utf-8") as handle:
            handle.write(jsonio.dump(changed))
        with patch.object(rule_config.cli, "capture", return_value=(0, "ok", "")):
            ok, message = rule_config.import_rule_file(self.custom, self.current,
                                                       conflict="overwrite")
        self.assertTrue(ok, message)
        self.assertIn("覆盖", message)
        rules = jsonio.load(self.current)["rules"]
        self.assertEqual(len(rules), 3)
        self.assertEqual(next(r for r in rules if r["name"] == "自定义试跑")["prompt"],
                         "改过的提示词")

    def test_conflict_rename(self):
        with patch.object(rule_config.cli, "capture", return_value=(0, "ok", "")):
            rule_config.import_rule_file(self.custom, self.current)
            ok, message = rule_config.import_rule_file(self.custom, self.current,
                                                       conflict="rename")
        self.assertTrue(ok, message)
        self.assertIn("改名", message)
        names = [r["name"] for r in jsonio.load(self.current)["rules"]]
        self.assertIn("自定义试跑-2", names)
        self.assertIn("自定义定时-2", names)

    def test_invalid_file_does_not_touch_current(self):
        with open(self.custom, "w", encoding="utf-8") as handle:
            handle.write("[]")
        ok, _ = rule_config.import_rule_file(self.custom, self.current)
        self.assertFalse(ok)
        self.assertEqual(jsonio.load(self.current), CURRENT)


if __name__ == "__main__":
    unittest.main()
