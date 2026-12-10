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
