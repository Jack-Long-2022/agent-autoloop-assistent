import os
import tempfile
import unittest

from assistant import workspaces as ws


class WorkspacesTests(unittest.TestCase):
    def setUp(self):
        self.master = {
            "sources": {"local": {"name": "本机"}},
            "agents": {"claude": {"name": "Claude", "worker": "w1"}},
            "channels": {"desktop": {"name": "桌面"}},
            "rules": [
                {"name": "甲", "group": "dev", "emits": {"source": "local", "types": ["dev.done"]}},
                {"name": "乙", "when": {"source": "local", "types": ["dev.*"]}},
            ],
        }

    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "rules.workspaces.json")
            state = ws.empty_state()
            state["language"] = "中文"
            state["drafts"].append(ws.new_draft(self.master, "dev"))
            ws.save(state, path)
            loaded = ws.load(path)
            self.assertEqual(loaded["language"], "中文")
            self.assertEqual(len(loaded["drafts"]), 1)
            self.assertIn("sources", loaded["definitions"])

    def test_group_pages(self):
        pages = ws.group_pages(self.master["rules"], ["dev"])
        self.assertEqual([p["name"] for p in pages], ["dev", "未分组"])
        self.assertEqual(pages[0]["count"], 1)
        self.assertEqual(pages[1]["count"], 1)

    def test_event_catalog_dedupes_and_counts_roles(self):
        draft = ws.new_draft(self.master, "dev")
        draft["data"]["rules"] = [
            {"name": "丙", "emits": {"source": "local", "types": ["dev.done"]}},
        ]
        state = ws.empty_state()
        state["drafts"].append(draft)
        catalog = ws.event_catalog(self.master, state)
        done = [e for e in catalog if e["type"] == "dev.done"]
        self.assertEqual(len(done), 1)
        self.assertEqual(done[0]["emitters"], ["甲", "丙"])
        wildcard = [e for e in catalog if e["type"] == "dev.*"]
        self.assertEqual(wildcard[0]["wildcard"], True)
        self.assertEqual(wildcard[0]["consumers"], ["乙"])

    def test_display_pages_split_large_group(self):
        rules = [{"name": f"规则{i}", "group": "大组"} for i in range(13)]
        pages = ws.display_pages(rules, max_per_page=6)
        self.assertEqual([p["name"] for p in pages],
                         ["大组 (1/3)", "大组 (2/3)", "大组 (3/3)"])
        self.assertTrue(all(p["count"] <= 6 for p in pages))
        self.assertTrue(all(p["group"] == "大组" for p in pages))

    def test_definitions_dedupe_by_id(self):
        draft = ws.new_draft(self.master, "dev")
        draft["data"]["agents"]["codex"] = {"name": "Codex"}
        state = ws.empty_state()
        state["drafts"].append(draft)
        agents = ws.definition_items(self.master, state, "agents")
        self.assertEqual([a["id"] for a in agents], ["claude", "codex"])
        self.assertEqual(len(ws.dedupe(agents + agents, lambda a: a["id"])), 2)

    def test_new_draft_ids_never_collide(self):
        drafts = [ws.new_draft(self.master, group)
                  for group in ("dev", "ops", "dev", "ops")]
        ids = [d["id"] for d in drafts]
        self.assertEqual(len(ids), len(set(ids)))

    def test_registered_definition_shows_and_merges(self):
        state = ws.empty_state()
        draft = ws.new_draft(self.master, "dev")
        state["drafts"].append(draft)
        ws.record_definition(state, "agents", "zcode", {"name": "ZCode", "use": "zcode"})
        agents = ws.definition_items(self.master, state, "agents")
        self.assertEqual([a["id"] for a in agents], ["zcode", "claude"])
        merged, report = ws.merge_draft(self.master, draft)
        self.assertEqual(report["definitions_added"]["agents"], ["zcode"])
        self.assertIn("zcode", merged["agents"])

    def test_registered_definition_without_draft_is_visible_only(self):
        state = ws.empty_state()
        ws.record_definition(state, "sources", "newsrc", {"name": "新来源"})
        self.assertIn("newsrc",
                      [i["id"] for i in ws.definition_items(self.master, state, "sources")])
        self.assertEqual(state["drafts"], [])

    def test_deleted_registration_hides_item(self):
        state = ws.empty_state()
        ws.record_definition(state, "sources", "local", None)
        self.assertNotIn("local",
                         [i["id"] for i in ws.definition_items(self.master, state, "sources")])

    def test_merge_draft_conflict_choices(self):
        draft = ws.new_draft(self.master, "dev")
        draft["data"]["rules"] = [{"name": "甲", "prompt": "新提示词"}]
        merged, report = ws.merge_draft(self.master, draft)
        self.assertEqual(report["rules_skipped"], ["甲"])
        self.assertEqual(len(merged["rules"]), 2)

        merged, report = ws.merge_draft(
            self.master, draft, {"rule:甲": "rename"})
        self.assertEqual(report["rules_renamed"], ["甲 → 甲-草稿"])
        self.assertEqual(len(merged["rules"]), 3)

    def test_same_group_different_names_are_appended(self):
        """合并按规则名匹配，不按 group：同组不同名一律追加。"""
        draft = ws.new_draft(self.master, "dev")
        draft["data"]["rules"] = [
            {"name": "甲", "group": "dev", "prompt": "新甲"},
            {"name": "丙", "group": "dev", "prompt": "新的"},
        ]
        merged, report = ws.merge_draft(self.master, draft)
        names = [r["name"] for r in merged["rules"]]
        self.assertEqual(names.count("甲"), 1)  # 同名只留一份，默认跳过覆盖
        self.assertEqual(names.count("丙"), 1)  # 不同名即使同 group 也追加
        self.assertEqual(report["rules_added"], ["丙"])
        self.assertEqual(report["rules_skipped"], ["甲"])

    def test_conflict_differences_puts_prompt_first_and_skips_equal_fields(self):
        old = {"name": "甲", "group": "dev", "to": "claude", "prompt": "旧提示词\n第二行"}
        new = {"name": "甲", "group": "ops", "to": "claude",
               "prompt": "新提示词\n第二行\n第三行\n第四行\n第五行"}
        diffs = ws.conflict_differences(old, new, is_rule=True)
        self.assertEqual(diffs[0]["field"], "prompt")
        self.assertEqual(diffs[0]["old"], "旧提示词 / 第二行")
        self.assertIn("共 5 行", diffs[0]["new"])
        self.assertIn("group", [d["field"] for d in diffs])
        self.assertNotIn("to", [d["field"] for d in diffs], "两边一样的字段不该出现")

    def test_conflict_differences_treats_missing_as_empty_and_handles_dicts(self):
        old = {"when": {"source": "local", "types": ["try.*"]}}
        new = {"when": {"types": ["try.*"], "source": "local"}, "tell": ""}
        self.assertEqual(ws.conflict_differences(old, new), [],
                         "空值/键顺序不同不算差异")
        short = ws.value_brief({"a": list(range(60))})
        self.assertTrue(short.endswith("…"))
        self.assertEqual(ws.format_conflict_diff([]), "两份内容一致")

    def test_merge_report_conflicts_carry_rule_diffs(self):
        draft = ws.new_draft(self.master, "dev")
        draft["data"]["rules"] = [
            {"name": "甲", "group": "ops", "prompt": "甲级新提示词", "to": "claude"},
            {"name": "丙", "prompt": "全新的"},
        ]
        _, report = ws.merge_draft(self.master, draft)
        conflict = next(c for c in report["conflicts"] if c["kind"] == "rule")
        self.assertEqual(conflict["key"], "甲")
        labels = [d["label"] for d in conflict["diff"]]
        self.assertEqual(labels[0], "提示词")
        self.assertIn("分组", labels)
        self.assertIn("甲级新提示词", ws.format_conflict_diff(conflict["diff"]))
        self.assertEqual(report["rules_added"], ["丙"])

    def test_definition_conflict_choices_are_honored(self):
        """界面拼的键和后端读的键必须一致，否则用户选的覆盖全被当成 skip。"""
        draft = ws.new_draft(self.master, "dev")
        draft["data"]["sources"]["local"] = {"name": "改名后的本机"}
        key = ws.conflict_choice_key({"kind": "sources", "key": "local"})
        self.assertEqual(key, "sources:local")
        merged, report = ws.merge_draft(self.master, draft, {key: "overwrite"})
        self.assertEqual(merged["sources"]["local"]["name"], "改名后的本机")
        self.assertEqual(report["definitions_overwritten"]["sources"], ["local"])

    def test_definition_delete_choice_removes_from_master(self):
        draft = ws.new_draft(self.master, "dev")
        draft["data"]["sources"]["local"] = {"name": "本来想删"}
        merged, report = ws.merge_draft(
            self.master, draft, {"sources:local": "delete"})
        self.assertNotIn("local", merged["sources"])
        self.assertEqual(report["definitions_deleted"]["sources"], ["local"])

    def test_remember_recent_file_dedupes_and_caps(self):
        with tempfile.TemporaryDirectory() as folder:
            state = ws.empty_state()
            first = os.path.join(folder, "a.json")
            second = os.path.join(folder, "b.json")
            ws.remember_recent_file(state, first)
            ws.remember_recent_file(state, second)
            ws.remember_recent_file(state, first)
            self.assertEqual(state["recentFiles"], [first, second])
            for index in range(10):
                ws.remember_recent_file(state, os.path.join(folder, f"f{index}.json"))
            self.assertEqual(len(state["recentFiles"]), 8)
            path = os.path.join(folder, "ws.json")
            ws.save(state, path)
            self.assertEqual(len(ws.load(path)["recentFiles"]), 8)

    def test_apply_language_and_path_fields(self):
        self.assertEqual(ws.apply_language("写测试", "中文"), "（请用中文回答）写测试")
        with tempfile.TemporaryDirectory() as folder:
            data = {
                "rules": [{"name": "甲", "cwd": folder}],
                "agents": {"a": {"program": os.path.join(folder, "missing.exe")}},
            }
            fields = ws.path_fields(data)
            self.assertTrue(fields[0]["exists"])
            self.assertFalse(fields[1]["exists"])

    def test_patterns_match(self):
        self.assertTrue(ws.patterns_match(["dev.ticket-done"], ["dev.*"]))
        self.assertFalse(ws.patterns_match(["dev.ticket-done"], ["ops.*"]))


if __name__ == "__main__":
    unittest.main()
