# 画布交互冒烟测试：离屏 Qt，不连中台、不写用户 rules.json。
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication(sys.argv)

from assistant import rule_graph as rg  # noqa: E402
from assistant.ui import rule_editor as editor_mod  # noqa: E402
from assistant.ui.rule_canvas import MIME_KIND, NodePalette  # noqa: E402
from assistant.ui import rule_forms  # noqa: E402

SAMPLE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "rules", "rules.dev-pipeline.json")
SMALL = {
    "timezone": "Asia/Shanghai", "askFirst": ["删数据"],
    "sources": {"local": {"name": "本机"}},
    "agents": {"claude": {"name": "Claude Code"}},
    "channels": {"desktop": {"name": "桌面通知"}},
    "rules": [{"name": "试一下", "when": {"source": "local", "types": ["try.*"]},
               "to": "claude", "prompt": "试跑"}],
    "elsewhere": [],
}


class StubWindow:
    config = {"owner": "test"}
    state = {"runs": [], "pauses": []}

    def in_background(self, fn, on_done=None, on_error=None):
        result = fn()
        if on_done:
            on_done(result)
        return result

    def flash(self, *args, **kwargs):
        pass

    def refresh_state(self):
        return {}


class FakeLinkDialog:
    def __init__(self, *args, **kwargs):
        pass

    def exec(self):
        return True

    def values(self):
        return "dev", ["dev.linked"]


class FakeAcceptDialog:
    def __init__(self, *args, **kwargs):
        pass

    def exec(self):
        return True


class CanvasSmoke(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "rules.json")
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump(SMALL, handle, ensure_ascii=False)
        patcher = patch.object(editor_mod.env, "rules_file", return_value=self.path)
        patcher.start()
        self.addCleanup(patcher.stop)
        ws_patcher = patch.object(
            editor_mod.ws, "workspaces_file",
            return_value=os.path.join(self.tmp.name, "rules.workspaces.json"))
        ws_patcher.start()
        self.addCleanup(ws_patcher.stop)
        self.editor = editor_mod.RuleEditor(StubWindow())

    def test_editor_builds_with_three_modes(self):
        self.assertEqual(self.editor.stack.count(), 3)
        self.assertEqual(self.editor.pivot.count() if hasattr(self.editor.pivot, "count") else 3, 3)
        self.assertEqual(len(self.editor.graph["nodes"]), 1)
        self.assertEqual(self.editor.status_label.text().split(" · ")[-1], "已生效")

    def test_sample_graph_nodes_edges_loops(self):
        self.editor.load_sample()
        graph = self.editor.graph
        self.assertEqual(len(graph["nodes"]), 17)
        self.assertEqual(len(graph["edges"]), 9)
        self.assertEqual(len(graph["loops"]), 1)
        self.assertIn("未保存改动", self.editor.status_label.text())
        # 画布真的把节点和连线画出来了
        self.assertEqual(len(self.editor.canvas.scene.node_items), 17)
        edge_items = [i for i in self.editor.canvas.scene.items()
                      if type(i).__name__ == "EdgeItem"]
        self.assertEqual(len(edge_items), 9)

    def test_focus_filter_and_palette_mime(self):
        self.editor.load_sample()
        self.assertTrue(self.editor.focus_node("开发·拷问"))
        self.assertIn("开发·拷问", self.editor.insp_name.text())
        self.editor.canvas_filter("Gitee")
        hidden = [i for i in self.editor.canvas.scene.node_items.values() if not i.isVisible()]
        self.assertTrue(hidden)
        self.editor.canvas_filter("")
        palette = NodePalette()
        self.assertEqual(palette.count(), 4)
        mime = palette.mimeData([palette.item(0)])
        self.assertTrue(mime.hasFormat(MIME_KIND))
        self.assertEqual(bytes(mime.data(MIME_KIND)).decode(), "cron")

    def test_link_writes_emits_and_when(self):
        self.editor.load_sample()
        src = next(n for n in self.editor.graph["nodes"] if n["name"] == "开发·立规矩")
        dst = next(n for n in self.editor.graph["nodes"] if n["name"] == "开发·成文")
        with patch.object(rule_forms, "LinkDialog", FakeLinkDialog):
            self.editor.on_link_made(src["id"], dst["id"])
        self.assertEqual(src["emits"]["types"], ["dev.linked"])
        self.assertEqual(dst["when"]["types"], ["dev.linked"])
        self.assertTrue(any(e["from"] == src["id"] and e["to"] == dst["id"]
                            for e in self.editor.graph["edges"]))
        self.assertIn("未保存改动", self.editor.status_label.text())

    def test_type_form_multiline_prompt_and_templates(self):
        self.editor.load_sample()
        node = next(n for n in self.editor.graph["nodes"] if n["name"] == "投资播客日报")
        dialog = rule_forms.RuleDialog(self.editor, node, self.editor.data, skills=[])
        self.assertGreater(len(dialog.prompt_edit.toPlainText()), 1000,
                           "长提示词必须以多行原文呈现，不能是 \\n 转义串")
        dialog.name_edit.setText("改名测试")
        result = dialog.result_node()
        self.assertEqual(result["name"], "改名测试")
        self.assertEqual(result["to"], node["to"])
        self.assertIn(result["tell"], ("", "always", "needed", "never"))

    def test_source_mode_marks_json_error_line(self):
        self.editor.set_mode("source")
        self.editor.source_editor.setPlainText('{\n  "rules": [ bad\n}')
        self.assertIn("✗", self.editor.source_status.text())
        self.assertEqual(self.editor.source_editor._error_line, 2)
        self.editor.source_editor.setPlainText(json.dumps(SMALL, ensure_ascii=False))
        self.assertIn("✓", self.editor.source_status.text())

    def test_apply_source_rebuilds_graph(self):
        self.editor.set_mode("source")
        changed = json.loads(json.dumps(SMALL))
        changed["rules"].append({"name": "新增", "when": {"source": "local", "types": ["new.*"]},
                                 "to": "claude", "prompt": "新"})
        self.editor.source_editor.setPlainText(json.dumps(changed, ensure_ascii=False))
        self.editor.apply_source()
        self.assertEqual(len(self.editor.graph["nodes"]), 2)
        self.assertEqual(self.editor.stack.currentIndex(), 0)

    def test_validation_blocks_bad_rule_and_diff_lists_changes(self):
        self.editor.load_sample()
        self.editor.graph["nodes"][0]["to"] = "不存在的Agent"
        issues = rg.validate(rg.build_data(self.editor.data, self.editor.graph),
                             self.editor.graph, check_fs=False)
        self.assertTrue(any(i["level"] == "error" and i["field"] == "to" for i in issues))
        changes = rg.diff_rules(SMALL, rg.build_data(self.editor.data, self.editor.graph))
        self.assertTrue(any("新增" in c for c in changes))

    def test_save_pipeline_writes_backup_and_check(self):
        """整条保存链路：diff 确认 → 备份 → 写盘 → 引擎 check，全程用临时文件。"""
        self.editor.graph["nodes"][0]["prompt"] = "改过的提示词"
        self.editor._recompute()
        self.editor.mark_dirty()
        with patch.object(editor_mod.installer.env, "rules_file", return_value=self.path), \
             patch.object(editor_mod.installer.cli, "capture", return_value=(0, "ok", "")), \
             patch.object(editor_mod, "DiffDialog", FakeAcceptDialog):
            self.editor.save(False)
        with open(self.path, encoding="utf-8") as handle:
            saved = json.load(handle)
        self.assertEqual(saved["rules"][0]["prompt"], "改过的提示词")
        self.assertEqual(saved["channels"], SMALL["channels"], "别的顶层段不能被写坏")
        backups = [n for n in os.listdir(self.tmp.name) if n.startswith("rules.json.bak-")]
        self.assertEqual(len(backups), 1)
        self.assertIn("还没重启生效", self.editor.status_label.text())

    def test_validation_error_blocks_save(self):
        self.editor.graph["nodes"][0]["to"] = "不存在的Agent"
        self.editor._recompute()
        spy = MagicMock(return_value=FakeAcceptDialog())
        with patch.object(editor_mod, "DiffDialog", spy):
            self.editor.save(False)
            spy.assert_not_called()
        with open(self.path, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["rules"][0]["to"], "claude")
        self.assertIn("没保存", self.editor.output.toPlainText())

    def test_layout_sidecar_never_pollutes_rules_json(self):
        self.editor.load_sample()
        rg.save_layout(self.path, self.editor.graph)
        with open(self.path, encoding="utf-8") as handle:
            raw = handle.read()
        self.assertNotIn("canvas", raw)
        self.assertNotIn('"x"', raw)
        self.assertTrue(os.path.exists(rg.layout_path(self.path)))

    def test_main_window_exposes_focus_rule(self):
        from assistant.ui.main_window import MainWindow
        self.assertTrue(hasattr(MainWindow, "focus_rule"))


if __name__ == "__main__":
    unittest.main()
