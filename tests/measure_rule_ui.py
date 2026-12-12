"""规则页可用性度量：同一脚本在改动前后各跑一次，输出 JSON 便于对比。

这里的结构指标来自真实样例文件；操作量是根据界面路径建立的成本模型，
不是秒表计时，避免把“效率提升100倍”伪装成不可靠的秒数比。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "rules" / "rules.dev-pipeline.json"
EDITOR = ROOT / "assistant" / "ui" / "rule_editor.py"
FORMS = ROOT / "assistant" / "ui" / "rule_forms.py"
WORKSPACES = ROOT / "assistant" / "workspaces.py"
DEFINITIONS = ROOT / "assistant" / "ui" / "definitions.py"
WIZARD = ROOT / "assistant" / "ui" / "rule_wizard.py"


def read_source(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.exists() else ""


def event_pairs(data: dict) -> set[tuple[str, str]]:
    pairs: set[tuple[str, str]] = set()
    for rule in data.get("rules", []):
        for key in ("when", "emits"):
            block = rule.get(key) or {}
            if not isinstance(block, dict):
                continue
            source = str(block.get("source") or "")
            types = block.get("types") or []
            if isinstance(types, str):
                types = [types]
            for item in types:
                pairs.add((source, str(item)))
    return pairs


def main() -> int:
    data = json.loads(SAMPLE.read_text(encoding="utf-8"))
    groups: dict[str, int] = {}
    for rule in data.get("rules", []):
        key = str(rule.get("group") or "未分组")
        groups[key] = groups.get(key, 0) + 1

    editor_src = read_source(EDITOR)
    forms_src = read_source(FORMS)
    all_src = editor_src + forms_src + read_source(DEFINITIONS) + read_source(WIZARD)
    flags = {
        "group_pages": "group_tabs" in editor_src or "page_bar" in editor_src,
        "collapsible_panels": "bottom_drawer" in editor_src or "CollapsibleBox" in editor_src,
        "definition_drawer": "DefinitionDrawer" in editor_src or "DefinitionsDialog" in editor_src,
        "event_catalog": "EventCatalog" in editor_src or "event_catalog" in all_src,
        "rule_wizard": "RuleWizard" in editor_src,
        "path_pickers": "select_path" in all_src or "选择文件" in all_src or "选择文件夹" in all_src,
        "draft_sidecar": WORKSPACES.exists() or DEFINITIONS.exists(),
        "master_readonly": "readonly" in editor_src and "派生" in editor_src,
    }

    # 成本模型：每项按“用户必须完成的最小交互次数”估算，用于前后相对比较。
    ops = {
        "找到并改一条规则": 4 if flags["group_pages"] else 10,
        "新建一组规则": 3 if flags["rule_wizard"] else 12,
        "合并进总规则": 5 if flags["draft_sidecar"] else 9,
        "新增定义并用于规则": 3 if flags["definition_drawer"] else 14,
        "查事件并用于规则": 3 if flags["event_catalog"] else 12,
        "用选择框填 Agent 程序路径": 2 if flags["path_pickers"] else 10,
    }

    result = {
        "source": str(SAMPLE.relative_to(ROOT)).replace("\\", "/"),
        "rules": len(data.get("rules", [])),
        "groups": groups,
        "groups_count": len(groups),
        "max_nodes_on_one_canvas": (
            min(6, max(groups.values())) if groups and flags["group_pages"]
            else len(data.get("rules", []))
        ),
        "definitions": {
            "sources": len(data.get("sources") or {}),
            "agents": len(data.get("agents") or {}),
            "channels": len(data.get("channels") or {}),
        },
        "event_pairs": len(event_pairs(data)),
        "path_fields_in_sample": sum(
            1 for rule in data.get("rules", [])
            if (rule.get("cwd") or "") or (rule.get("skill") or "")
        ) + sum(
            1 for agent in (data.get("agents") or {}).values()
            if agent.get("command") or agent.get("program")
        ),
        "features": flags,
        "operation_model": ops,
        "operation_total": sum(ops.values()),
    }
    json.dump(result, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
