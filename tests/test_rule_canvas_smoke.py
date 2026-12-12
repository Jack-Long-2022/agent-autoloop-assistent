# 画布交互冒烟测试：离屏 Qt，不连中台、不写用户 rules.json。
import copy
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRectF, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication(sys.argv)

from assistant import rule_graph as rg  # noqa: E402
from assistant import workspaces as ws  # noqa: E402
from assistant.ui import rule_editor as editor_mod  # noqa: E402
from assistant.ui import rule_wizard as wizard_mod  # noqa: E402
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

    def test_adapt_canvas_fits_real_pipeline_and_saves_layout_only(self):
        editor = self.editor
        with open(SAMPLE, encoding="utf-8") as handle:
            data = json.load(handle)
        data.pop("elsewhere", None)
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False)
        editor.load()
        before = rg.layout_positions(editor.graph)
        editor.resize(980, 640)
        editor.show()
        self.addCleanup(editor.close)
        _app.processEvents()

        editor.adapt_canvas_button.click()
        _app.processEvents()
        arranged = rg.layout_positions(editor.graph)
        self.assertNotEqual(before, arranged)
        self.assertLess(editor.canvas.transform().m11(), 0.5)
        scene = editor.canvas.scene
        self.assertEqual(sum(edge.loop for edge, _, _ in scene.edge_items), 1)
        viewport = QRectF(editor.canvas.viewport().rect())
        transform = editor.canvas.viewportTransform()
        for item in scene.items():
            self.assertTrue(viewport.contains(transform.mapRect(item.sceneBoundingRect())))
        editor.adapt_canvas_button.click()
        self.assertEqual(arranged, rg.layout_positions(editor.graph))

        with patch.object(editor_mod.installer, "save_rules_text") as save_engine, \
             patch.object(editor, "_restart") as restart:
            editor.save()
            save_engine.assert_not_called()
            restart.assert_not_called()
        self.assertEqual(rg.load_layout(self.path), arranged)
        with open(self.path, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle), data)
        editor.load()
        self.assertEqual(rg.layout_positions(editor.graph), arranged)
        self.assertFalse(editor.dirty)

    def test_adapt_canvas_in_group_changes_only_that_groups_positions(self):
        editor = self.editor
        editor.load_sample()
        editor.group_tabs.setCurrentText("dev-pipeline")
        current = {node["name"] for node in editor.canvas.scene.graph["nodes"]}
        before = rg.layout_positions(editor.graph)
        self.assertTrue(current)
        self.assertLess(len(current), len(before))
        editor.adapt_canvas_button.click()
        after = rg.layout_positions(editor.graph)
        self.assertTrue(any(before[name] != after[name] for name in current))
        self.assertEqual({name: before[name] for name in before.keys() - current},
                         {name: after[name] for name in after.keys() - current})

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

    def test_orphan_fields_warn_and_clear_only_on_save(self):
        data = copy.deepcopy(SMALL)
        data["agents"]["script"] = {"name": "固定脚本", "use": "command",
                                    "command": ["python", "clean.py"]}
        node = {"name": "采集", "trigger": "event", "to": "script",
                "when": {"source": "local", "types": ["x.*"]},
                "prompt": "历史提示词", "skill": "历史技能"}
        dialog = rule_forms.RuleDialog(self.editor, node, data, skills=[], master=data)
        self.assertFalse(dialog.orphan_box.isHidden())
        text = dialog.orphan_label.text()
        self.assertIn("提示词", text)
        self.assertIn("技能", text)

        with patch.object(rule_forms.QMessageBox, "question",
                          return_value=rule_forms.QMessageBox.Yes):
            dialog._clear_orphans()
        result = dialog.result_node()
        self.assertNotIn("prompt", result)
        self.assertNotIn("skill", result)
        self.assertEqual(node["prompt"], "历史提示词", "清理不能改动画布原节点")
        self.assertEqual(node["skill"], "历史技能")
        self.assertTrue(dialog.orphan_box.isHidden())

        dialog.agent_combo.setCurrentIndex(dialog.agent_combo.findData("claude"))
        result = dialog.result_node()
        self.assertEqual(result["prompt"], "历史提示词", "字段重新可见即撤销清理")
        self.assertEqual(result["skill"], "历史技能")

        external = dict(node)
        external.pop("prompt"); external.pop("skill")
        external.update(trigger="elsewhere", is_elsewhere=True, when={},
                        emits={"source": "local", "types": ["x.*"]})
        dialog2 = rule_forms.RuleDialog(self.editor, external, data, skills=[], master=data)
        self.assertIn("发出事件", dialog2.orphan_label.text())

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

    def test_definition_used_syncs_draft_and_reports(self):
        editor = self.editor
        editor.derive_current_group()
        node = copy.deepcopy(SMALL["rules"][0])
        node["id"] = "n0"
        node["trigger"] = "event"
        node["x"], node["y"] = 0, 0
        editor.graph["nodes"].append(node)
        editor._recompute()
        editor._selected_id = node["id"]

        class ChosenDrawer:
            chosen = {"kind": "sources", "id": "src-new", "item": {}}

            def __init__(self, *args, **kwargs):
                pass

            def exec(self):
                return True

            def values(self):
                return copy.deepcopy(editor.workspaces)

        with patch.object(editor_mod, "DefinitionDrawer", ChosenDrawer):
            editor.open_definitions()
        self.assertEqual(node["when"]["source"], "src-new")
        self.assertIn("用到当前节点", editor.output.toPlainText())
        draft = next(d for d in editor.workspaces["drafts"]
                     if d["id"] == editor.current_draft_id)
        self.assertEqual(draft["data"]["rules"][0]["when"]["source"], "src-new")

    def test_runs_dialog_shows_attempts(self):
        window = StubWindow()
        window.state = {"runs": [{
            "id": 41, "rule": "文章·新增识别", "state": "failed", "attempts": 2,
            "error": "调用 workbuddy 失败：连接超时", "createdAt": "2026-12-10T12:00:00.000Z",
        }]}
        dialog = editor_mod.RunsDialog(None, window, "文章·新增识别")
        self.assertEqual(dialog.table.columnCount(), 6)
        self.assertEqual(dialog.table.horizontalHeaderItem(2).text(), "重试")
        self.assertEqual(dialog.table.item(0, 2).text(), "2")
        self.assertIn("连接超时", dialog.table.item(0, 4).text())

    def test_main_window_exposes_focus_rule(self):
        from assistant.ui.main_window import MainWindow
        self.assertTrue(hasattr(MainWindow, "focus_rule"))

    def test_master_scope_is_editable(self):
        editor = self.editor
        self.assertEqual(editor.scope, "master")
        self.assertFalse(editor.readonly)
        self.assertEqual(editor.scope_combo.itemText(0), "总规则（可编辑）")
        self.assertNotIn("只读", editor.status_label.text())
        self.assertNotIn("只读", editor.output.toPlainText())

        node = editor.graph["nodes"][0]

        class FakeForm:
            def __init__(self, parent, node, data, skills=None, is_new=False, **kwargs):
                pass

            def exec(self):
                return True

            def result_node(self):
                changed = dict(node)
                changed["prompt"] = "总规则里直接改"
                return changed

        with patch.object(rule_forms, "RuleDialog", FakeForm):
            editor.edit_node(node["id"])
        self.assertEqual(editor.graph["nodes"][0]["prompt"], "总规则里直接改")
        self.assertIn("未保存改动", editor.status_label.text())

    def test_double_click_on_node_opens_config_form(self):
        editor = self.editor
        node = editor.graph["nodes"][0]
        item = editor.canvas.scene.node_items[node["id"]]
        seen = []
        editor.canvas.scene.editRequested.connect(lambda nid: seen.append(nid))

        class FakeForm:
            def __init__(self, parent, node, data, skills=None, is_new=False, **kwargs):
                self.node = node

            def exec(self):
                return True

            def result_node(self):
                changed = dict(self.node)
                changed["prompt"] = "双击改过的配置"
                return changed

        with patch.object(rule_forms, "RuleDialog", FakeForm):
            item.mouseDoubleClickEvent(MagicMock())
            self.assertEqual(seen, [node["id"]])
            # 双击发出的信号已经连到 edit_node：表单真的能改配置并存回画布
            self.assertEqual(editor.graph["nodes"][0]["prompt"], "双击改过的配置")

    def test_save_as_toggle_renames_buttons_and_writes_copy(self):
        editor = self.editor
        self.assertFalse(editor.save_as_toggle.isChecked())
        self.assertEqual(editor.save_only_btn.text(), "仅保存")
        editor.save_as_toggle.setChecked(True)
        self.assertEqual(editor.save_only_btn.text(), "另存副本")
        self.assertEqual(editor.save_button.text(), "另存副本")
        self.assertIn("另存", editor.output.toPlainText())

        editor.graph["nodes"][0]["prompt"] = "另存的副本内容"
        editor._recompute()
        target = os.path.join(self.tmp.name, "copy.json")
        with patch.object(editor_mod, "QFileDialog", FakeSaveAsDialog(target)):
            editor.save(False)
        with open(target, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["rules"][0]["prompt"], "另存的副本内容")
        with open(self.path, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["rules"][0]["prompt"], "试跑",
                             "另存不能动正在使用的 rules.json")
        self.assertIn("另存到", editor.output.toPlainText())

        editor.save_as_toggle.setChecked(False)
        self.assertEqual(editor.save_button.text(), "保存并生效")

    def test_save_as_refuses_to_overwrite_live_rules(self):
        editor = self.editor
        with patch.object(editor_mod, "QFileDialog", FakeSaveAsDialog(self.path)):
            editor.save_as()
        self.assertIn("不能覆盖", editor.output.toPlainText())
        with open(self.path, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["rules"][0]["prompt"], "试跑")

    def _multi_group_file(self):
        data = copy.deepcopy(SMALL)
        data["rules"] = [
            {"name": "采集", "group": "collect", "when": {"source": "local", "types": ["a.*"]},
             "to": "claude", "prompt": "采集"},
            {"name": "发布", "group": "publish", "when": {"source": "local", "types": ["b.*"]},
             "to": "claude", "prompt": "发布"},
            {"name": "零散", "when": {"source": "local", "types": ["c.*"]},
             "to": "claude", "prompt": "零散"},
        ]
        target = os.path.join(self.tmp.name, "saved-draft.json")
        with open(target, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False)
        return target, data

    def test_group_tabs_are_visible_buttons_not_combo(self):
        target, _ = self._multi_group_file()
        self.editor.load_draft_file(target)
        # 分页是真的标签：全部 + 三个 group，且每个都能被点
        self.assertEqual(self.editor.group_tabs.count(), 4)
        labels = [self.editor.group_tabs._buttons[i].text()
                  for i in range(self.editor.group_tabs.count())]
        self.assertEqual(labels, ["全部", "collect", "publish", "未分组"])
        self.editor.group_tabs.setCurrentText("publish")
        self.assertEqual(self.editor.current_page, "publish")
        visible = [n["name"] for n in self.editor._view_graph()["nodes"]]
        self.assertEqual(visible, ["发布"])
        self.editor.group_tabs.setCurrentText("全部")
        self.assertEqual(len(self.editor._view_graph()["nodes"]), 3)

    def test_load_draft_file_into_separate_draft(self):
        target, data = self._multi_group_file()
        self.editor.load_draft_file(target)
        self.assertEqual(self.editor.scope, "draft")
        self.assertEqual(len(self.editor.graph["nodes"]), 3)
        drafts = self.editor.workspaces["drafts"]
        self.assertEqual(len(drafts), 1)
        self.assertEqual(drafts[0]["sourceFile"], target)
        self.assertEqual(len(drafts[0]["data"]["rules"]), 3)
        self.assertIn("载入", self.editor.output.toPlainText())
        # 源文件与正在使用的 rules.json 都没被改
        with open(target, encoding="utf-8") as handle:
            self.assertEqual(len(json.load(handle)["rules"]), 3)
        with open(self.path, encoding="utf-8") as handle:
            self.assertEqual(len(json.load(handle)["rules"]), 1)

    def test_same_file_reload_reuses_draft_and_remembers_recent(self):
        target, _ = self._multi_group_file()
        self.editor.load_draft_file(target)
        self.assertEqual(len(self.editor.workspaces["drafts"]), 1)
        self.assertEqual(self.editor.workspaces["recentFiles"], [os.path.abspath(target)])
        # 改一下文件再载入：复用同一张草稿，内容刷新，不会越点越多
        with open(target, encoding="utf-8") as handle:
            data = json.load(handle)
        data["rules"].append({"name": "新增一条", "group": "publish",
                              "when": {"source": "local", "types": ["d.*"]}, "to": "claude"})
        with open(target, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False)
        self.editor.load_draft_file(target)
        self.assertEqual(len(self.editor.workspaces["drafts"]), 1)
        self.assertEqual(len(self.editor.graph["nodes"]), 4)
        self.assertIn("已刷新", self.editor.output.toPlainText())

    def test_failed_load_removes_stale_recent_entry(self):
        target, _ = self._multi_group_file()
        self.editor.load_draft_file(target)
        os.remove(target)
        self.editor.load_draft_file(target)
        self.assertEqual(self.editor.workspaces["recentFiles"], [])
        self.assertIn("读不到", self.editor.output.toPlainText())

    def test_merge_dialog_choices_use_shared_key(self):
        target, _ = self._multi_group_file()
        self.editor.load_draft_file(target)
        conflict = {"kind": "sources", "key": "local", "choice": "overwrite"}
        self.assertEqual(ws.conflict_choice_key(conflict), "sources:local")

    def test_merge_dialog_shows_rule_diffs_in_row(self):
        draft = ws.new_draft(self.editor.original, "dev")
        draft["data"]["rules"] = [
            {"name": "试一下", "group": "ops", "prompt": "改过的提示词", "to": "claude"},
        ]
        _, report = ws.merge_draft(self.editor.original, draft)
        dialog = editor_mod.MergeDialog(self.editor, report, [], [])
        self.assertEqual(dialog.table.columnCount(), 4)
        self.assertEqual(dialog.table.horizontalHeaderItem(2).text(),
                         "关键差异（总规则 → 草稿）")
        rows = [i for i, (c, _) in enumerate(dialog.combos) if c["kind"] == "rule"]
        self.assertEqual(rows, [0], "值相同的定义不该占冲突行")
        cell = dialog.table.cellWidget(rows[0], 2)
        self.assertIsNotNone(cell)
        self.assertIn("提示词", cell.text())
        self.assertIn("试跑 → 改过的提示词", cell.text())
        self.assertIn("分组", cell.text())
        self.assertIn("提示词", cell.toolTip())
        #  combo 挪到第 4 列，choices 键仍正确
        self.assertEqual(list(dialog.choices()), ["rule:试一下"])
        # 长差异不能压扁：行高要能容下折行后的文字
        self.assertGreaterEqual(dialog.table.rowHeight(rows[0]),
                                19 * len(cell.text().splitlines()) + 12)

    def test_merge_dialog_row_height_fits_long_diffs(self):
        report = {"conflicts": [{
            "kind": "rule", "key": "长提示词", "choice": "skip",
            "diff": [{"label": "提示词", "old": "旧" * 60, "new": "新" * 60},
                     {"label": "触发", "old": "cron", "new": "event"},
                     {"label": "分组", "old": "dev", "new": "ops"}],
        }]}
        dialog = editor_mod.MergeDialog(self.editor, report, [], [])
        cell = dialog.table.cellWidget(0, 2)
        self.assertGreater(dialog.table.rowHeight(0), 46)
        self.assertEqual(cell.toolTip(), cell.text())
        self.assertIn("提示词", cell.text())

    def test_load_draft_file_rejects_bad_content(self):
        bad = os.path.join(self.tmp.name, "bad.json")
        with open(bad, "w", encoding="utf-8") as handle:
            handle.write("{not json")
        self.editor.load_draft_file(bad)
        self.assertIn("读不到", self.editor.output.toPlainText())
        self.assertEqual(self.editor.scope, "master")
        self.assertEqual(self.editor.workspaces["drafts"], [])

        wrong = os.path.join(self.tmp.name, "wrong.json")
        with open(wrong, "w", encoding="utf-8") as handle:
            json.dump({"hello": "world"}, handle)
        self.editor.load_draft_file(wrong)
        self.assertIn("不像规则文件", self.editor.output.toPlainText())
        self.assertEqual(self.editor.workspaces["drafts"], [])


class FakeSaveAsDialog:
    getSaveFileName = staticmethod(lambda *args, **kwargs: (FakeSaveAsDialog.path, "JSON 文件 (*.json)"))
    path = None

    def __init__(self, path):
        FakeSaveAsDialog.path = path


class _FakeDefinitionDrawer:
    chosen = None

    def __init__(self, parent, data, state):
        self.state = copy.deepcopy(state)
        ws.record_definition(self.state, "sources", "src-new", {"name": "新来源"})
        ws.record_definition(self.state, "channels", "chan-new", {"name": "新通道"})

    def exec(self):
        return True

    def values(self):
        return self.state


class WizardDefinitionRefresh(unittest.TestCase):
    DATA = {
        "sources": {"local": {"name": "本机"}},
        "agents": {"claude": {"name": "Claude"}},
        "channels": {"desktop": {"name": "桌面"}},
        "rules": [],
    }

    def _wizard(self):
        return wizard_mod.RuleWizard(None, copy.deepcopy(self.DATA), ws.empty_state())

    def test_new_definitions_reach_controls_and_checked_channels_survive(self):
        wizard = self._wizard()
        for index in range(wizard.channels_list.count()):
            if wizard.channels_list.item(index).text() == "desktop":
                wizard.channels_list.item(index).setCheckState(Qt.Checked)
        with patch.object(wizard_mod, "DefinitionDrawer", _FakeDefinitionDrawer):
            wizard._open_definitions("sources")
        self.assertIn("src-new",
                      [wizard.source_combo.itemText(i) for i in range(wizard.source_combo.count())])
        self.assertEqual(wizard._selected_channels(), ["desktop"])

    def test_used_channel_is_checked_after_drawer_closes(self):
        class ChosenDrawer(_FakeDefinitionDrawer):
            chosen = {"kind": "channels", "id": "chan-new", "item": {}}

        wizard = self._wizard()
        with patch.object(wizard_mod, "DefinitionDrawer", ChosenDrawer):
            wizard._open_definitions("channels")
        self.assertIn("chan-new", wizard._selected_channels())


if __name__ == "__main__":
    unittest.main()
