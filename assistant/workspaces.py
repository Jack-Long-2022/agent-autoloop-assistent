"""规则页的旁路数据：工作画布草稿、组分页、定义去重、事件目录。

这里只写 ~/.agent-autoloop 下的旁路文件；rules.json 的结构和内容由调用方
在显式合并时才决定，本模块绝不悄悄改它。
"""
from __future__ import annotations

import copy
import fnmatch
import json
import os
import tempfile
import uuid

from . import env

VERSION = 1
KINDS = ("sources", "agents", "channels", "events")


def workspaces_file() -> str:
    return os.path.join(env.HOME, "rules.workspaces.json")


def empty_state() -> dict:
    return {
        "version": VERSION,
        "language": "",
        "pageOrder": [],
        "lastPage": "",
        "drafts": [],
        "definitions": {kind: {} for kind in KINDS},
    }


def _normalize(state: dict) -> dict:
    base = empty_state()
    if not isinstance(state, dict):
        return base
    base["language"] = str(state.get("language") or "")
    base["pageOrder"] = [str(x) for x in (state.get("pageOrder") or [])]
    base["lastPage"] = str(state.get("lastPage") or "")
    drafts = state.get("drafts")
    base["drafts"] = [d for d in drafts if isinstance(d, dict)] if isinstance(drafts, list) else []
    definitions = state.get("definitions") or {}
    for kind in KINDS:
        value = definitions.get(kind)
        if isinstance(value, dict):
            base["definitions"][kind] = copy.deepcopy(value)
    return base


def load(path: str | None = None) -> dict:
    target = path or workspaces_file()
    try:
        with open(target, encoding="utf-8") as handle:
            return _normalize(json.load(handle))
    except (OSError, ValueError):
        return empty_state()


def save(state: dict, path: str | None = None) -> str:
    target = path or workspaces_file()
    folder = os.path.dirname(target)
    if folder:
        os.makedirs(folder, exist_ok=True)
    payload = json.dumps(_normalize(state), ensure_ascii=False, indent=2) + "\n"
    fd, tmp = tempfile.mkstemp(prefix=".rules.workspaces-", dir=folder or ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return target


def group_name(rule: dict) -> str:
    return str((rule or {}).get("group") or "未分组")


def group_pages(rules: list[dict], page_order: list[str] | None = None) -> list[dict]:
    grouped: dict[str, list[dict]] = {}
    for rule in rules or []:
        grouped.setdefault(group_name(rule), []).append(rule)
    order = [name for name in (page_order or []) if name in grouped]
    order.extend(sorted(name for name in grouped if name not in order))
    return [{"name": name, "rules": grouped[name], "count": len(grouped[name])} for name in order]


def display_pages(rules: list[dict], page_order: list[str] | None = None,
                  max_per_page: int = 6) -> list[dict]:
    """按组分页；一组太多时只在显示上再切成小页，不改规则里的 group。"""
    pages: list[dict] = []
    for group in group_pages(rules, page_order):
        items = group["rules"]
        if len(items) <= max_per_page:
            pages.append({"name": group["name"], "group": group["name"],
                          "rules": items, "count": len(items)})
            continue
        chunks = (len(items) + max_per_page - 1) // max_per_page
        for index in range(chunks):
            part = items[index * max_per_page:(index + 1) * max_per_page]
            label = f"{group['name']} ({index + 1}/{chunks})"
            pages.append({"name": label, "group": group["name"],
                          "rules": part, "count": len(part)})
    return pages


def dedupe(items: list[dict], key_of) -> list[dict]:
    seen: set[str] = set()
    result: list[dict] = []
    for item in items:
        key = str(key_of(item))
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result


def active_drafts(state: dict) -> list[dict]:
    """已经合并过的草稿不再参与合并和事件汇总，但保留在本地做记录。"""
    return [d for d in state.get("drafts", []) if not d.get("mergedAt")]


def definition_items(master: dict, state: dict, kind: str) -> list[dict]:
    """抽屉登记的定义 + 草稿里的定义 + 总规则里的定义，按 id 去重，草稿优先。"""
    sources: list[dict] = []
    deleted: set[str] = set()

    def collect(bucket):
        for key, value in (bucket or {}).items():
            if isinstance(value, dict) and value.get("__deleted__"):
                deleted.add(key)
                continue
            item = copy.deepcopy(value) if isinstance(value, dict) else {"name": str(value)}
            item["id"] = key
            sources.append(item)

    collect((state.get("definitions") or {}).get(kind) or {})
    for data in [d.get("data") or {} for d in active_drafts(state)] + [master]:
        collect(data.get(kind) or {})
    return [item for item in dedupe(sources, lambda i: i["id"]) if item["id"] not in deleted]


def record_definition(state: dict, kind: str, key: str, values: dict | None) -> None:
    """抽屉登记一条定义：写旁路账本，并同步进活动草稿，合并时才会带上。

    values 为 None 表示删除。events 只进账本，用于事件目录展示；它不属于
    draft.data 的字段，合并时由规则里的 emits/when 推导。
    """
    bucket = state.setdefault("definitions", {}).setdefault(kind, {})
    bucket[key] = {"__deleted__": True} if values is None else copy.deepcopy(values)
    if kind in ("sources", "agents", "channels"):
        for draft in active_drafts(state):
            draft.setdefault("data", {}).setdefault(kind, {})[key] = copy.deepcopy(bucket[key])


def _event_pairs(rule: dict) -> list[tuple[str, str, str]]:
    pairs: list[tuple[str, str, str]] = []
    for key, role in (("when", "接收"), ("emits", "发出")):
        block = rule.get(key) or {}
        if not isinstance(block, dict):
            continue
        source = str(block.get("source") or "")
        types = block.get("types") or []
        if isinstance(types, str):
            types = [types]
        for item in types:
            pairs.append((source, str(item), role))
    return pairs


def event_catalog(master: dict, state: dict) -> list[dict]:
    """汇总所有规则里的事件，按 source + type 去重，并标出谁发、谁接。"""
    drafts = [d.get("data") or {} for d in active_drafts(state)]
    saved: dict[tuple[str, str], dict] = {}
    for key, value in (state.get("definitions", {}).get("events") or {}).items():
        if isinstance(value, dict) and value.get("__deleted__"):
            continue
        if isinstance(value, dict):
            source = str(value.get("source") or "")
            type_name = str(value.get("type") or value.get("name") or key)
        else:
            source, _, type_name = str(key).partition("|")
        saved[(source, type_name)] = {"source": source, "type": type_name, "saved": True}

    for data in [master] + drafts:
        for rule in data.get("rules", []):
            for source, type_name, role in _event_pairs(rule):
                item = saved.setdefault(
                    (source, type_name),
                    {"source": source, "type": type_name, "saved": False},
                )
                field = "emitters" if role == "发出" else "consumers"
                item.setdefault(field, []).append(str(rule.get("name") or "未命名规则"))
    result = list(saved.values())
    for item in result:
        item["wildcard"] = "*" in item["type"] or "?" in item["type"]
        item.setdefault("emitters", [])
        item.setdefault("consumers", [])
    result.sort(key=lambda item: (item["source"], item["type"]))
    return result


def query(items: list[dict], text: str, fields: tuple[str, ...]) -> list[dict]:
    needle = (text or "").strip().lower()
    if not needle:
        return items
    return [
        item for item in items
        if any(needle in str(item.get(field) or "").lower() for field in fields)
    ]


def new_draft(master: dict, group: str = "未分组", name: str | None = None,
              language: str | None = None) -> dict:
    """从总规则派生一张空工作画布，只复制定义，不复制规则。"""
    return {
        "id": f"draft-{uuid.uuid4().hex[:8]}",
        "name": name or f"{group} · 工作画布",
        "group": group or "未分组",
        "language": language or "",
        "positions": {},
        "data": {
            "sources": copy.deepcopy(master.get("sources") or {}),
            "agents": copy.deepcopy(master.get("agents") or {}),
            "channels": copy.deepcopy(master.get("channels") or {}),
            "rules": [],
        },
    }


def apply_language(prompt: str, language: str) -> str:
    if not language:
        return prompt or ""
    prefix = f"（请用{language}回答）"
    text = prompt or ""
    return text if text.startswith(prefix) else prefix + text


def _merge_definition(result: dict, report: dict, kind: str, key: str,
                      value, choice: str, label: str) -> None:
    bucket = result.setdefault(kind, {})
    if key not in bucket:
        bucket[key] = copy.deepcopy(value)
        report["definitions_added"].setdefault(kind, []).append(label or key)
        return
    if choice == "overwrite":
        bucket[key] = copy.deepcopy(value)
        report["definitions_overwritten"].setdefault(kind, []).append(label or key)
    elif choice == "rename":
        new_key = f"{key}-草稿"
        suffix = 2
        while new_key in bucket:
            new_key = f"{key}-草稿{suffix}"
            suffix += 1
        bucket[new_key] = copy.deepcopy(value)
        report["definitions_renamed"].setdefault(kind, []).append(f"{key} → {new_key}")
    else:
        report["definitions_skipped"].setdefault(kind, []).append(label or key)


def merge_draft(master: dict, draft: dict, choices: dict | None = None) -> tuple[dict, dict]:
    """把一张工作画布显式合并入总规则副本；返回 (新数据, 报告)。"""
    choices = choices or {}
    result = copy.deepcopy(master)
    report = {
        "rules_added": [], "rules_overwritten": [], "rules_renamed": [],
        "rules_skipped": [], "definitions_added": {}, "definitions_overwritten": {},
        "definitions_renamed": {}, "definitions_skipped": {}, "definitions_deleted": {},
        "conflicts": [],
    }
    for kind in ("sources", "agents", "channels"):
        for key, value in ((draft.get("data") or {}).get(kind) or {}).items():
            choice = str(choices.get(f"def:{kind}:{key}", "skip"))
            if isinstance(value, dict) and value.get("__deleted__"):
                if key in (master.get(kind) or {}):
                    report["conflicts"].append({"kind": kind, "key": key, "choice": choice})
                    if choice == "delete":
                        result.setdefault(kind, {}).pop(key, None)
                        report["definitions_deleted"].setdefault(kind, []).append(key)
                continue
            _merge_definition(result, report, kind, key, value, choice, key)
            if key in (master.get(kind) or {}) and choice == "skip":
                report["conflicts"].append({"kind": kind, "key": key, "choice": choice})

    existing_names = {str(r.get("name")) for r in result.get("rules", [])}
    for rule in (draft.get("data") or {}).get("rules", []):
        rule = copy.deepcopy(rule)
        name = str(rule.get("name") or "未命名规则")
        if name not in existing_names:
            result.setdefault("rules", []).append(rule)
            existing_names.add(name)
            report["rules_added"].append(name)
            continue
        report["conflicts"].append({"kind": "rule", "key": name})
        choice = str(choices.get(f"rule:{name}", "skip"))
        if choice == "overwrite":
            for index, old in enumerate(result.get("rules", [])):
                if str(old.get("name")) == name:
                    result["rules"][index] = rule
                    break
            report["rules_overwritten"].append(name)
        elif choice == "rename":
            new_name = f"{name}-草稿"
            suffix = 2
            while new_name in existing_names:
                new_name = f"{name}-草稿{suffix}"
                suffix += 1
            rule["name"] = new_name
            result.setdefault("rules", []).append(rule)
            existing_names.add(new_name)
            report["rules_renamed"].append(f"{name} → {new_name}")
        else:
            report["rules_skipped"].append(name)
    return result, report


def path_fields(data: dict) -> list[dict]:
    """列出实际填写的路径参数及其存在性；草稿宽松，合并前再拦。"""
    found: list[dict] = []

    def add(where: str, value) -> None:
        if not isinstance(value, str) or not value.strip():
            return
        text = value.strip().strip('"')
        looks_like_path = ("/" in text or "\\" in text or "." in os.path.basename(text))
        if not looks_like_path:
            return
        found.append({"where": where, "value": text, "exists": os.path.exists(text)})

    for index, rule in enumerate(data.get("rules", [])):
        add(f"规则 {index + 1} · cwd", rule.get("cwd"))
    for key, agent in (data.get("agents") or {}).items():
        if not isinstance(agent, dict):
            continue
        add(f"Agent {key} · program", agent.get("program"))
        command = agent.get("command")
        if isinstance(command, list):
            for part in command:
                add(f"Agent {key} · command", part)
        else:
            add(f"Agent {key} · command", command)
    return found


def patterns_match(emitted: list[str], wanted: list[str]) -> bool:
    for left in emitted or []:
        for right in wanted or []:
            if fnmatch.fnmatch(left, right) or fnmatch.fnmatch(right, left):
                return True
    return False
