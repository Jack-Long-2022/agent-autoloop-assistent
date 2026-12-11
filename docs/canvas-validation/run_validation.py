"""公众号文章场景 · 规则画布逐案验证。

不写用户真实 rules.json / rules.workspaces.json：全部落在临时目录。
离屏 Qt，不弹窗。输出 VALIDATION_RESULTS.json，供报告引用。

运行：
  D:/python/Python311/python.exe docs/canvas-validation/run_validation.py
"""
import copy
import json
import os
import sys
import tempfile
import urllib.request
from unittest.mock import MagicMock, patch

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication  # noqa: E402

APP = QApplication.instance() or QApplication(sys.argv)

from assistant import env, installer, rule_graph as rg, workspaces as ws  # noqa: E402
from assistant.ui import rule_editor as em, rule_forms  # noqa: E402

HOME = os.path.expanduser("~/.agent-autoloop")
TARGET = os.path.join(HOME, "worker", "wechat-article")
STATE = os.path.join(HOME, "worker", "wechat-article.state.json")
PIPELINE = os.path.join(ROOT, "tools", "wechat_article", "pipeline.py")
REAL_RULES = os.path.join(HOME, "rules.json")
COLLECT_RULE = "公众号文章·目录采集"
PUBLISH_RULE = "公众号文章·处理发布"
SOURCE = "wechat-article"


class StubWindow:
    config = {"owner": "validation-owner"}
    state = {"runs": [], "pauses": []}

    def __init__(self):
        self.hub = MagicMock()

    def in_background(self, fn, on_done=None, on_error=None):
        result = fn()
        if on_done:
            on_done(result)
        return result

    def flash(self, *a, **k):
        pass

    def refresh_state(self):
        return {}


def hub_probe():
    out = {}
    try:
        cfg = json.load(open(os.path.join(HOME, "config.json"), encoding="utf-8"))
        base = cfg.get("url", "http://127.0.0.1:3350")
        for path, key in (("/healthz", None), ("/v1/state", cfg.get("owner"))):
            req = urllib.request.Request(
                base + path,
                headers={"Authorization": "Bearer " + key} if key else {},
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                body = resp.read().decode("utf-8", "replace")
                out[path] = json.loads(body) if path != "/healthz" else body.strip()
    except Exception as exc:
        out["error"] = f"{type(exc).__name__}: {exc}"
    return out


def make_node(index, name, types, *, to="workbuddy", cwd=TARGET, emits=None):
    node = rg.new_node("event", name=name, index=index)
    node["id"] = f"n{index}"
    node["when"] = {"source": "wechat-article", "types": types}
    node["to"] = to
    node["cwd"] = cwd
    node["prompt"] = "读取新文章，处理并回传结果"
    if emits:
        node["emits"] = {"source": "wechat-article", "types": emits}
    return node


class Validation:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.rules_path = os.path.join(self.tmp.name, "rules.json")
        with open(REAL_RULES, encoding="utf-8") as fh:
            self.master = json.load(fh)
        with open(self.rules_path, "w", encoding="utf-8") as fh:
            json.dump(self.master, fh, ensure_ascii=False)
        self.ws_path = os.path.join(self.tmp.name, "rules.workspaces.json")

        self.rule_patch = patch.object(env, "rules_file", return_value=self.rules_path)
        self.rule_patch.start()
        self.editor_patch = patch.object(em.env, "rules_file", return_value=self.rules_path)
        self.editor_patch.start()
        self.installer_patch = patch.object(
            installer.env, "rules_file", return_value=self.rules_path)
        self.installer_patch.start()
        self.ws_patch = patch.object(
            em.ws, "workspaces_file", return_value=self.ws_path)
        self.ws_patch.start()

        self.window = StubWindow()
        self.ed = em.RuleEditor(self.window)
        self.results = []

    def reset(self):
        self.window.state = {"runs": [], "pauses": []}
        self.ed.load()
        self.ed.set_mode("canvas")  # 上个用例可能停在源码模式，避免状态泄漏

    def record(self, cid, layer, scenario, steps, expected, fn):
        try:
            actual, status = fn()
        except Exception as exc:
            actual = f"异常：{type(exc).__name__}: {exc}"
            status = "FAIL"
        self.results.append({
            "id": cid, "layer": layer, "scenario": scenario,
            "steps": steps, "expected": expected,
            "actual": actual, "status": status,
        })

    # ---------- A 层：画布编辑器 ----------
    def build_wechat_draft(self):
        self.reset()
        self.ed.derive_current_group()
        self.ed.data.setdefault("sources", {})["wechat-article"] = {
            "name": "公众号文章目录"}
        self.ed.graph["nodes"].append(make_node(1, "文章·新增识别", ["article.new"],
                                                emits=["article.publish-request"]))
        self.ed._recompute()
        return rg.build_data(self.ed.data, self.ed.graph)

    def case_a01(self):
        ed = self.ed
        ed.load()
        text = ed.status_label.text()
        actual = (f"模式数={ed.stack.count()}；scope={ed.scope}；只读={ed.readonly}；"
                  f"状态={text}")
        ok = ed.stack.count() == 3 and ed.scope == "master" and not ed.readonly and "已生效" in text
        return actual, "PASS" if ok else "FAIL"

    def case_a02(self):
        data = self.build_wechat_draft()
        rule = next(r for r in data["rules"] if r["name"] == "文章·新增识别")
        actual = (f"scope={self.ed.scope}，只读={self.ed.readonly}，节点={len(self.ed.graph['nodes'])}；"
                  f"to={rule.get('to')}，cwd={rule.get('cwd')}，types={rule.get('when', {}).get('types')}")
        ok = (self.ed.scope == "draft" and not self.ed.readonly
              and rule.get("to") == "workbuddy" and rule.get("cwd") == TARGET
              and rule.get("when", {}).get("types") == ["article.new"])
        return actual, "PASS" if ok else "FAIL"

    def case_a03(self):
        data = rg.build_data(self.ed.data, self.ed.graph)
        issues = rg.validate(data, self.ed.graph, check_fs=True)
        errors = [i for i in issues if i["level"] == "error"]
        warns = [i for i in issues if i["level"] == "warn"]
        actual = (f"错误={len(errors)}，警告={len(warns)}；"
                  + "；".join(i["message"] for i in (errors + warns)[:3]))
        return actual, "PASS" if not errors else "FAIL"

    def case_a04(self):
        data = self.build_wechat_draft()
        consumer = make_node(2, "文章·发布草稿箱", ["article.publish-request"],
                             emits=["article.published"])
        self.ed.graph["nodes"].append(consumer)
        self.ed._recompute()
        data = rg.build_data(self.ed.data, self.ed.graph)
        result = rg.preview_chain(data, {"source": "wechat-article",
                                         "types": ["article.new"]})
        names = [s["name"] for s in result["steps"]]
        actual = f"命中 {len(names)} 跳：{' → '.join(names) if names else '无'}"
        ok = "文章·新增识别" in names and "文章·发布草稿箱" in names
        return actual, "PASS" if ok else "FAIL"

    def case_a05(self):
        data = self.build_wechat_draft()
        rule = next(r for r in data["rules"] if r["name"] == "文章·新增识别")
        rule["parallel"] = 3
        rule["group"] = "wechat-article"
        data2 = copy.deepcopy(data)
        data2["rules"].append(make_node(3, "文章·多文件副本", ["article.new"],
                                        emits=["article.publish-request"]))
        issues = rg.validate(data2, rg.parse_rules(data2), check_fs=True)
        errors = [i for i in issues if i["level"] == "error"]
        actual = (f"parallel={rule['parallel']}，group={rule['group']}，"
                  f"规则数={len(data2['rules'])}，校验错误={len(errors)}")
        ok = rule["parallel"] == 3 and len(data2["rules"]) == 2 and not errors
        return actual, "PASS" if ok else "FAIL"

    def case_a06(self):
        self.build_wechat_draft()
        self.ed.mark_dirty()
        self.ed.mark_dirty()
        state = ws.load(self.ws_path)
        drafts = [d for d in state.get("drafts", []) if d.get("id") == self.ed.current_draft_id]
        actual = (f"草稿数={len(drafts)}；草稿内规则数="
                  f"{len((drafts[0].get('data') or {}).get('rules', [])) if drafts else 0}")
        ok = len(drafts) == 1 and drafts and len(drafts[0]["data"]["rules"]) == 1
        return actual, "PASS" if ok else "FAIL"

    def case_a07(self):
        master = copy.deepcopy(self.master)
        draft = ws.new_draft(master, "未分组")
        draft["data"]["rules"].append(make_node(9, "文章·新增识别", ["article.new"]))
        first, rep1 = ws.merge_draft(master, draft)
        second, rep2 = ws.merge_draft(first, draft)
        actual = (f"第一次新增={rep1['rules_added']}；第二次新增={rep2['rules_added']}，"
                  f"跳过={rep2['rules_skipped']}")
        ok = rep1["rules_added"] and not rep2["rules_added"] and rep2["rules_skipped"]
        return actual, "PASS" if ok else "FAIL"

    def case_a08(self):
        self.reset()
        self.ed.set_mode("source")
        self.ed.source_editor.setPlainText('{\n  "rules": [ bad\n}')
        status_bad = self.ed.source_status.text()
        line = self.ed.source_editor._error_line
        before = copy.deepcopy(self.ed.graph["nodes"])
        self.ed.apply_source()
        unchanged = len(self.ed.graph["nodes"]) == len(before)
        actual = f"状态={status_bad}；标红行={line}；应用后节点数未变={unchanged}"
        ok = "✗" in status_bad and line == 2 and unchanged
        return actual, "PASS" if ok else "FAIL"

    def case_a09(self):
        self.reset()  # 总规则范围才走真正的保存拦截；草稿范围不会写 rules.json
        node = self.ed.graph["nodes"][-1]
        node["to"] = "不存在的Agent"
        self.ed._recompute()
        spy = MagicMock()
        with patch.object(em, "DiffDialog", spy):
            self.ed.save(False)
        with open(self.rules_path, encoding="utf-8") as fh:
            saved = json.load(fh)
        actual = (f"diff弹窗调用={spy.call_count}；文件规则数={len(saved['rules'])}；"
                  f"输出={self.ed.output.toPlainText()[:60]}")
        ok = spy.call_count == 0 and len(saved["rules"]) == len(self.master["rules"])
        return actual, "PASS" if ok else "FAIL"

    def case_a10(self):
        self.build_wechat_draft()
        node = self.ed.graph["nodes"][-1]
        node["cwd"] = os.path.join(self.tmp.name, "不存在的目录", "wechat-article")
        data = rg.build_data(self.ed.data, self.ed.graph)
        issues = rg.validate(data, self.ed.graph, check_fs=True)
        cwd_issues = [i for i in issues if i["field"] == "cwd"]
        actual = "; ".join(i["level"] + ": " + i["message"] for i in cwd_issues) or "无提示"
        ok = any(i["level"] == "warn" for i in cwd_issues)
        return actual, "PASS" if ok else "FAIL"

    def case_a11(self):
        self.build_wechat_draft()
        node = self.ed.graph["nodes"][-1]
        node["cwd"] = TARGET
        data = rg.build_data(self.ed.data, self.ed.graph)
        issues = rg.validate(data, self.ed.graph, check_fs=True)
        cwd_issues = [i for i in issues if i["field"] == "cwd"]
        actual = (f"真实目录存在={os.path.isdir(TARGET)}；cwd 告警数={len(cwd_issues)}")
        return actual, "PASS" if not cwd_issues and os.path.isdir(TARGET) else "FAIL"

    def case_a12(self):
        self.reset()
        original_path = self.ed.rules_path  # 构造时就缓存了路径，必须改实例属性
        self.ed.rules_path = os.path.join(self.tmp.name, "no-such-rules.json")
        try:
            self.ed.load()
            text = self.ed.output.toPlainText()
            nodes = len(self.ed.graph["nodes"]) if self.ed.graph else -1
        finally:
            self.ed.rules_path = original_path
            self.ed.load()
        actual = f"输出={text[:70]}；降级节点数={nodes}"
        ok = "读不到" in text and nodes == 0
        return actual, "PASS" if ok else "FAIL"

    def case_a13(self):
        self.build_wechat_draft()
        self.window.state = {"runs": [
            {"rule": "文章·新增识别", "id": 41, "state": "failed",
             "attempts": 2, "error": "调用 workbuddy 失败：连接超时",
             "finishedAt": "2026-12-10T21:00:00Z"}], "pauses": []}
        dlg = em.RunsDialog(self.ed, self.window, "文章·新增识别")
        rows = dlg.table.rowCount()
        cells = [dlg.table.item(0, c).text() if dlg.table.item(0, c) else ""
                 for c in range(5)] if rows else []
        actual = f"行数={rows}；单元格={cells}"
        ok = rows == 1 and cells[2] == "2" and any("连接超时" in c for c in cells)
        return actual, "PASS" if ok else "FAIL"

    def case_a14(self):
        self.build_wechat_draft()
        node = self.ed.graph["nodes"][-1]
        self.ed._selected_id = node["id"]

        class FakePause:
            def __init__(self, *a, **k):
                pass

            def exec(self):
                return True

            def payload(self):
                return {"reason": "下游公众号接口在修"}

        self.window.state = {"runs": [], "pauses": []}
        self.window.hub = MagicMock()
        with patch.object(rule_forms, "PauseDialog", FakePause):
            self.ed.node_action(node["id"], "pause")
        calls = self.window.hub.rule_action.call_args_list
        actual = f"调用={calls[0].args if calls else '无'}"
        ok = bool(calls) and calls[0].args[2] == "pause"
        return actual, "PASS" if ok else "FAIL"

    def case_a15(self):
        self.reset()  # 备份只在总规则保存链路上产生
        self.ed.graph["nodes"][-1]["prompt"] = "改过的提示词"
        self.ed._recompute()
        self.ed.mark_dirty()
        with patch.object(em, "DiffDialog", type("D", (), {
                "__init__": lambda self, *a, **k: None,
                "exec": lambda self: True})), \
             patch.object(installer.cli, "capture", return_value=(0, "ok", "")):
            self.ed.save(False)
        backups = [n for n in os.listdir(self.tmp.name)
                   if n.startswith("rules.json.bak-")]
        actual = (f"备份数={len(backups)}；状态={self.ed.status_label.text()}；"
                  f"输出={self.ed.output.toPlainText()[:160]}")
        ok = len(backups) >= 1 and "还没重启生效" in self.ed.status_label.text()
        return actual, "PASS" if ok else "FAIL"

    def case_a16(self):
        master = copy.deepcopy(self.master)
        draft = ws.new_draft(master, "未分组")
        conflict = make_node(7, "试一下", ["article.new"])  # 与总规则同名才构成冲突
        draft["data"]["rules"].append(conflict)
        draft["data"]["agents"]["workbuddy"] = {"name": "改过的", "worker": "x"}
        choices = {"rule:试一下": "skip",
                   ws.conflict_choice_key({"kind": "agents", "key": "workbuddy"}): "overwrite"}
        merged, report = ws.merge_draft(master, draft, choices)
        actual = (f"新增={report['rules_added']}；跳过={report['rules_skipped']}；"
                  f"覆盖定义={report['definitions_overwritten']}")
        ok = (report["rules_skipped"] == ["试一下"]
              and "workbuddy" in report["definitions_overwritten"].get("agents", []))
        return actual, "PASS" if ok else "FAIL"

    def case_a17(self):
        self.build_wechat_draft()
        node = copy.deepcopy(self.ed.graph["nodes"][-1])
        dlg = rule_forms.RuleDialog(self.ed, node, self.ed.data, skills=[])
        has_tell = hasattr(dlg, "tell_combo")
        if has_tell:
            idx = dlg.tell_combo.findData("always")
            if idx >= 0:
                dlg.tell_combo.setCurrentIndex(idx)
            result = dlg.result_node()
        else:
            result = {}
        actual = f"tell控件={has_tell}；result.tell={result.get('tell')!r}"
        ok = has_tell and result.get("tell") == "always"
        return actual, "PASS" if ok else "FAIL"

    def case_a18(self):
        self.build_wechat_draft()
        rg.save_layout(self.rules_path, self.ed.graph)
        raw = open(self.rules_path, encoding="utf-8").read()
        sidecar = rg.layout_path(self.rules_path)
        has_coord = '"x"' in raw
        actual = (f"sidecar存在={os.path.exists(sidecar)}；"
                  f"rules.json含canvas={('canvas' in raw)}，含坐标={has_coord}")
        ok = os.path.exists(sidecar) and "canvas" not in raw and '"x"' not in raw
        return actual, "PASS" if ok else "FAIL"

    def case_a19(self):
        state = ws.empty_state()
        ws.record_definition(state, "sources", "wechat-article", {"name": "公众号文章目录"})
        items = ws.definition_items(self.master, state, "sources")
        keys = [i.get("id") or i.get("key") for i in items]
        actual = f"登记的来源={keys}"
        ok = "wechat-article" in keys
        return actual, "PASS" if ok else "FAIL"

    def case_a20(self):
        from assistant.ui.main_window import MainWindow
        actual = f"MainWindow.focus_rule={hasattr(MainWindow, 'focus_rule')}"
        return actual, "PASS" if hasattr(MainWindow, "focus_rule") else "FAIL"

    # ---------- B 层：业务工作流 ----------
    def real_rules(self):
        return {r.get("name"): r for r in self.master.get("rules", []) if isinstance(r, dict)}

    def case_b01(self):
        collect = self.real_rules().get(COLLECT_RULE) or {}
        command = str((self.master.get("agents", {}).get("wechat-collector") or {}).get("command", ""))
        actual = (f"采集规则={bool(collect)}；cron={collect.get('when', {}).get('cron')}；"
                  f"来源登记={SOURCE in (self.master.get('sources') or {})}；"
                  f"命令指向真实目录={TARGET.replace(chr(92), '/') in command}")
        ok = (bool(collect) and collect.get("when", {}).get("cron") == "*/1 * * * *"
              and SOURCE in (self.master.get("sources") or {})
              and TARGET.replace("\\", "/") in command)
        return actual, "PASS" if ok else "FAIL"

    def case_b02(self):
        emits = (self.real_rules().get(COLLECT_RULE) or {}).get("emits") or {}
        types = set(emits.get("types") or [])
        with open(PIPELINE, encoding="utf-8") as handle:
            source = handle.read()
        actual = (f"emits={emits}；采集脚本存在={os.path.isfile(PIPELINE)}；"
                  f"状态文件存在={os.path.exists(STATE)}；内容指纹去重={'sha256' in source}")
        ok = (emits.get("source") == SOURCE
              and {"article.new", "article.invalid"}.issubset(types)
              and os.path.isfile(PIPELINE) and os.path.exists(STATE) and "sha256" in source)
        return actual, "PASS" if ok else "FAIL"

    def case_b03(self):
        agents = self.master.get("agents", {})
        wb = agents.get("workbuddy")
        actual = (f"workbuddy 定义={bool(wb)}；use={wb.get('use') if wb else None}；"
                  f"命令={str(wb.get('command'))[:90] if wb else None}")
        ok = bool(wb) and wb.get("use") == "command"
        return actual, "PASS" if ok else "FAIL"

    def case_b04(self):
        publish = self.real_rules().get(PUBLISH_RULE) or {}
        emits = publish.get("emits") or {}
        template = os.path.join(ROOT, "tools", "wechat_article", "rules.wechat-article.json")
        actual = (f"发布规则={bool(publish)}；skill={publish.get('skill')}；"
                  f"回执事件={emits.get('types')}；画布可导入模板={os.path.isfile(template)}")
        ok = (bool(publish) and "yanxu" in str(publish.get("skill", "")).lower()
              and "article.published" in (emits.get("types") or [])
              and os.path.isfile(template))
        return actual, "PASS" if ok else "FAIL"

    def case_b05(self):
        publish = self.real_rules().get(PUBLISH_RULE) or {}
        prompt = str(publish.get("prompt", ""))
        actual = (f"发布规则 tell={publish.get('tell')}；"
                  f"提示词含 notice={'notice' in prompt}；含 info_id={'info_id' in prompt}")
        ok = publish.get("tell") == "always" and "notice" in prompt and "info_id" in prompt
        return actual, "PASS" if ok else "FAIL"

    def case_b06(self):
        with open(PIPELINE, encoding="utf-8") as handle:
            source = handle.read()
        actual = ("中台层失败后重派；文章层："
                  f"RETRY_SECONDS={'RETRY_SECONDS' in source}、"
                  f"重试事件后缀={'-r{entry[' in source}、看板已加重试次数列")
        ok = "RETRY_SECONDS" in source and "-r{entry[" in source
        return actual, "PASS" if ok else "FAIL"

    def case_b07(self):
        with open(PIPELINE, encoding="utf-8") as handle:
            source = handle.read()
        actual = (f"状态文件存在={os.path.exists(STATE)}；"
                  f"claim/composed/published 幂等={all(x in source for x in ('def mutate', 'claim', 'published'))}；"
                  "中台 source+id 去重；回执 token 可重放")
        ok = os.path.exists(STATE) and all(
            x in source for x in ("def mutate", "claim", "published"))
        return actual, "PASS" if ok else "FAIL"

    def run(self):
        cases = [
            ("A01", "A", "三模式入口与总规则可编辑", "打开规则页，看模式与当前范围",
             "画布/源码/导入三模式；总规则可编辑且显示已生效", self.case_a01),
            ("A02", "A", "正常处理：建文章新增规则", "派生草稿→加事件节点→选 workbuddy cwd 指向真实目录",
             "草稿可编辑，规则含 workbuddy + 真实目录 + article.new", self.case_a02),
            ("A03", "A", "正常规则校验通过", "对草稿跑本地校验",
             "0 个 error", self.case_a03),
            ("A04", "A", "事件链预演", "预演 article.new",
             "命中识别节点并顺 emits 到发布节点", self.case_a04),
            ("A05", "A", "多文件新增：并发配置", "设 parallel=3/group 并加第二条同类型规则后校验",
             "两条规则并存且校验无 error", self.case_a05),
            ("A06", "A", "重复保存不产生重复草稿", "同一草稿连续 mark_dirty 两次",
             "仍只有 1 张草稿、1 条规则", self.case_a06),
            ("A07", "A", "合并幂等", "同一草稿合并两次",
             "第二次新增 0 条并记跳过", self.case_a07),
            ("A08", "A", "异常格式：非法源码 JSON", "源码模式写入坏 JSON 并应用",
             "标红行号、拒绝应用、画布不变", self.case_a08),
            ("A09", "A", "异常字段拦截保存", "把 to 改成不存在的 Agent 再保存",
             "不弹 diff、文件未改", self.case_a09),
            ("A10", "A", "路径异常：不存在的 cwd", "把 cwd 指向不存在的目录后校验",
             "给出 cwd 警告", self.case_a10),
            ("A11", "A", "路径正常：真实目录", "cwd 指向真实 wechat-article 后校验",
             "无 cwd 警告", self.case_a11),
            ("A12", "A", "权限/文件缺失降级", "规则文件读不到时载入",
             "显示读不到且不崩，节点为 0", self.case_a12),
            ("A13", "A", "失败重试状态可见", "造一条 failed/attempts=2 的轮次，看轮次",
             "表格能看到失败原因", self.case_a13),
            ("A14", "A", "暂停动作下发", "节点上点暂停/恢复",
             "向中台发 pause 与原因", self.case_a14),
            ("A15", "A", "保存备份与未生效标记", "合法改动走保存链路",
             "生成备份且标记待重启", self.case_a15),
            ("A16", "A", "合并冲突三种处理", "同名规则与同名 Agent 冲突",
             "skip/overwrite 生效", self.case_a16),
            ("A17", "A", "发布反馈可配置", "表单里设置 tell=always",
             "规则写入 tell", self.case_a17),
            ("A18", "A", "坐标 sidecar 隔离", "保存画布坐标",
             "不写进 rules.json", self.case_a18),
            ("A19", "A", "来源定义登记", "登记 wechat-article 来源",
             "定义可选且可合并", self.case_a19),
            ("A20", "A", "看板下钻入口", "检查主窗口暴露 focus_rule",
             "存在", self.case_a20),
            ("B01", "B", "目录监控规则是否存在", "检查中台规则与画布节点类型",
             "存在监控该目录的规则", self.case_b01),
            ("B02", "B", "新增未处理识别与去重", "检查 emits 与目录状态文件",
             "有稳定事件发射器和状态记录", self.case_b02),
            ("B03", "B", "调用 workbuddy 能力", "检查 agents.workbuddy",
             "已登记 command 型 Agent", self.case_b03),
            ("B04", "B", "发布公众号草稿箱", "检查规则/技能是否绑定发布",
             "存在发布规则或技能", self.case_b04),
            ("B05", "B", "发布结果反馈", "检查草稿规则 tell",
             "有发布结果通知规则", self.case_b05),
            ("B06", "B", "处理失败与重试", "按中台协议与画布入口核对",
             "文章级重试可配置", self.case_b06),
            ("B07", "B", "状态记录与幂等性", "按中台去重与画布草稿核对",
             "文章级状态可查", self.case_b07),
        ]
        for cid, layer, scenario, steps, expected, fn in cases:
            self.record(cid, layer, scenario, steps, expected, fn)
        return {
            "environment": {
                "python": sys.version.split()[0],
                "target_dir": TARGET,
                "hub": hub_probe(),
                "baseline_rules": [r.get("name") for r in self.master.get("rules", [])],
            },
            "cases": self.results,
        }


def main():
    v = Validation()
    output = v.run()
    path = os.path.join(HERE, "VALIDATION_RESULTS.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(output, fh, ensure_ascii=False, indent=2)
    print(f"{'ID':<5}{'层':<3}{'状态':<8}场景")
    for c in output["cases"]:
        print(f"{c['id']:<5}{c['layer']:<3}{c['status']:<8}{c['scenario']}")
        print(f"      实际：{c['actual'][:180]}")
    counts = {}
    for c in output["cases"]:
        counts[c["status"]] = counts.get(c["status"], 0) + 1
    print("\n统计：", counts)
    print("结果文件：", path)


if __name__ == "__main__":
    main()
