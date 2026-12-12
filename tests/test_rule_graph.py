# 规则图模型 / 校验 / 预演 / diff 的纯逻辑单测
import datetime
import json
import os
import tempfile
import unittest

from assistant import rule_graph as rg

SAMPLE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "rules", "rules.dev-pipeline.json")


def load_sample():
    with open(SAMPLE, encoding="utf-8") as f:
        return json.load(f)


class TestParse(unittest.TestCase):
    def setUp(self):
        self.data = load_sample()
        self.graph = rg.parse_rules(self.data)

    def test_all_rules_become_nodes(self):
        self.assertEqual(len(self.graph["nodes"]), len(self.data["rules"]))
        names = [n["name"] for n in self.graph["nodes"]]
        self.assertIn("开发·拷问", names)
        self.assertIn("早报", names)

    def test_trigger_types(self):
        by_name = {n["name"]: n for n in self.graph["nodes"]}
        self.assertEqual(by_name["早报"]["trigger"], "cron")
        self.assertEqual(by_name["开发·拷问"]["trigger"], "event")
        self.assertEqual(by_name["Gitee 巡检"]["trigger"], "cron")

    def test_roundtrip_keeps_everything(self):
        rebuilt = rg.build_data(self.data, self.graph)
        self.assertEqual(rebuilt, self.data, "图 → 规则往返必须字节等价（结构相等）")

    def test_unknown_field_preserved(self):
        data = {"rules": [{"name": "x", "when": {"source": "local"}, "to": "claude",
                           "customThing": {"a": 1}}], "elsewhere": []}
        graph = rg.parse_rules(data)
        self.assertEqual(rg.build_data(data, graph)["rules"][0]["customThing"], {"a": 1})

    def test_elsewhere_nodes(self):
        data = {"rules": [], "elsewhere": [{"name": "外部", "to": "claude"}]}
        graph = rg.parse_rules(data)
        self.assertEqual(len(graph["nodes"]), 1)
        self.assertEqual(graph["nodes"][0]["trigger"], "elsewhere")
        self.assertEqual(rg.build_data(data, graph)["elsewhere"][0]["name"], "外部")


class TestEdges(unittest.TestCase):
    def setUp(self):
        self.graph = rg.parse_rules(load_sample())

    def test_pipeline_edges_exist(self):
        by_name = {n["name"]: n["id"] for n in self.graph["nodes"]}
        pairs = {(e["from"], e["to"]) for e in self.graph["edges"]}
        self.assertIn((by_name["开发·立规矩"], by_name["开发·拷问"]), pairs)
        self.assertIn((by_name["开发·拷问"], by_name["开发·成文"]), pairs)
        self.assertIn((by_name["开发·成文"], by_name["开发·拆票"]), pairs)
        self.assertIn((by_name["开发·拆票"], by_name["开发·派工"]), pairs)
        self.assertIn((by_name["开发·实施"], by_name["开发·派工"]), pairs)

    def test_wildcard_matching(self):
        self.assertTrue(rg._patterns_match(["pr.opened"], ["pr.*"]))
        self.assertTrue(rg._patterns_match(["dev.*"], ["dev.start"]))

    def test_cycle_detected(self):
        # ticket-done → 派工 → ticket-ready → 实施 → ticket-done 是合法回环
        self.assertTrue(self.graph["loops"])

    def test_trigger_layout_keeps_branches_and_cycle_in_order(self):
        def rule(name, incoming, outgoing):
            return {"name": name, "when": {"source": "local", "types": incoming},
                    "emits": {"source": "local", "types": outgoing}}

        graph = rg.parse_rules({"rules": [
            rule("retry target", ["start", "retry"], ["decision.*"]),
            rule("start", [], ["start"]),
            rule("approve", ["decision.approve"], ["done"]),
            rule("reject", ["decision.reject"], ["done"]),
            rule("notify", ["decision.approve"], []),
            rule("finish", ["done"], ["retry"]),
            rule("unrelated", [], []),
        ]})
        positions = rg.arrange_by_trigger(graph, 396, 212)
        self.assertEqual(positions, rg.arrange_by_trigger(graph, 396, 212))
        x = {nid: point[0] for nid, point in positions.items()}
        self.assertLess(x["r1"], x["r0"])
        self.assertLess(x["r0"], x["r2"])
        self.assertEqual(x["r2"], x["r3"])
        self.assertEqual(x["r2"], x["r4"])
        self.assertLess(x["r2"], x["r5"])
        self.assertEqual(len(set(positions.values())), len(graph["nodes"]))
        self.assertGreater(positions["r6"][1], max(positions[nid][1] for nid in positions if nid != "r6"))
        labels = {edge["to"]: edge["label"] for edge in graph["edges"] if edge["from"] == "r0"}
        self.assertEqual(labels, {"r2": "decision.approve", "r3": "decision.reject", "r4": "decision.approve"})

    def test_dangling_emit(self):
        data = {"rules": [{"name": "a", "when": {"cron": "0 8 * * *"}, "to": "claude",
                           "emits": {"source": "x", "types": ["x.nobody"]}}], "elsewhere": []}
        graph = rg.parse_rules(data)
        self.assertEqual(len(graph["dangling"]), 1)
        self.assertEqual(graph["dangling"][0]["name"], "a")


class TestValidation(unittest.TestCase):
    def test_sample_has_no_errors(self):
        issues = rg.validate(load_sample(), check_fs=False)
        errors = [i for i in issues if i["level"] == "error"]
        self.assertEqual(errors, [], f"样例不该有 error：{errors}")

    def test_unknown_agent_and_channel(self):
        data = {"agents": {"claude": {}}, "channels": {"feishu": {}},
                "rules": [{"name": "x", "when": {"source": "local", "types": ["a"]},
                           "to": "ghost", "channels": ["slack"]}], "elsewhere": []}
        issues = rg.validate(data, check_fs=False)
        fields = {i["field"] for i in issues if i["level"] == "error"}
        self.assertIn("to", fields)
        self.assertIn("channels", fields)

    def test_duplicate_name(self):
        data = {"rules": [{"name": "x", "when": {"source": "local"}, "to": "a"},
                          {"name": "x", "when": {"source": "local"}, "to": "a"}],
                "elsewhere": []}
        self.assertTrue(any(i["field"] == "name" for i in rg.validate(data, check_fs=False)))

    def test_bad_cron(self):
        self.assertFalse(rg.cron_valid("99 8 * * *"))
        self.assertFalse(rg.cron_valid("0 8 * *"))
        self.assertTrue(rg.cron_valid("*/5 * * * *"))


class TestCronPreview(unittest.TestCase):
    def test_matches(self):
        at = datetime.datetime(2026, 12, 9, 8, 0)
        self.assertTrue(rg.cron_matches("0 8 * * *", at))
        self.assertFalse(rg.cron_matches("0 9 * * *", at))
        self.assertTrue(rg.cron_matches("*/5 * * * *", datetime.datetime(2026, 12, 9, 8, 10)))

    def test_preview_cron_rules(self):
        at_800 = rg.preview_cron(load_sample(), datetime.datetime(2026, 12, 9, 8, 0))
        names = [h["name"] for h in at_800["hits"]]
        self.assertIn("早报", names)
        self.assertIn("投资播客日报", names)
        self.assertIn("Gitee 巡检", names)  # */5 在整点也命中
        self.assertNotIn("邮箱采集", names)  # 30 8 只在 8:30
        at_803 = rg.preview_cron(load_sample(), datetime.datetime(2026, 12, 9, 8, 3))
        self.assertNotIn("早报", [h["name"] for h in at_803["hits"]])
        self.assertNotIn("Gitee 巡检", [h["name"] for h in at_803["hits"]])


class TestPreviewChain(unittest.TestCase):
    def test_dev_pipeline_chain(self):
        result = rg.preview_chain(load_sample(), {"source": "dev", "types": ["dev.start"]})
        names = [s["name"] for s in result["steps"]]
        self.assertIn("开发·立规矩", names)
        self.assertIn("开发·拷问", names)
        self.assertIn("开发·成文", names)
        self.assertIn("开发·派工", names)
        self.assertIn("开发·实施", names)
        self.assertTrue(len(result["steps"]) >= 6)
        text = rg.preview_chain_text(result)
        self.assertIn("预演事件", text)
        self.assertIn("开发·立规矩", text)
        self.assertIn("→ claude", text)

    def test_event_source_filter(self):
        result = rg.preview_chain(load_sample(), {"source": "local", "types": ["try.run"]})
        self.assertTrue(any(s["name"] == "试一下" for s in result["steps"]))


class TestDiffAndLayout(unittest.TestCase):
    def test_diff_add_change_delete(self):
        old = {"rules": [{"name": "a", "to": "claude", "when": {"cron": "0 8 * * *"}}]}
        new = {"rules": [{"name": "a", "to": "workbuddy", "when": {"cron": "0 8 * * *"}},
                         {"name": "b", "to": "claude", "when": {"source": "local"}}]}
        changes = rg.diff_rules(old, new)
        self.assertTrue(any("新增" in c for c in changes))
        self.assertTrue(any("to" in c for c in changes))

    def test_layout_sidecar(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "rules.json")
            graph = rg.parse_rules({"rules": [{"name": "a", "when": {}, "to": "x"}]})
            graph["nodes"][0]["x"], graph["nodes"][0]["y"] = 123.4, 56.7
            rg.save_layout(path, graph)
            self.assertFalse(os.path.exists(path), "坐标不能写进 rules.json 本身")
            pos = rg.load_layout(path)
            self.assertAlmostEqual(pos["a"]["x"], 123.4)

    def test_new_node_templates(self):
        self.assertEqual(rg.new_node("cron")["when"], {"cron": "0 8 * * *"})
        self.assertEqual(rg.new_node("event")["when"]["source"], "local")
        self.assertTrue(rg.new_node("collector")["emits"])
        self.assertEqual(rg.new_node("elsewhere")["trigger"], "elsewhere")


if __name__ == "__main__":
    unittest.main()
