# 自定义规则文件的选择、校验、预演与导入：复用现有 rules.json 的备份和 check 机制。
# 纯 Python，不依赖 GUI，方便单元测试；导入后重启中台生效。
import fnmatch
import os
import shutil
import subprocess

from . import cli, env, jsonio


def list_rule_files(directory):
    """列出目录里的候选规则 JSON；备份、临时、隐藏文件不算。"""
    try:
        names = os.listdir(directory)
    except OSError:
        return []
    paths = []
    for name in names:
        if name.startswith((".", "~$")) or ".bak" in name or name.endswith(".tmp"):
            continue
        if not name.lower().endswith(".json"):
            continue
        path = os.path.join(directory, name)
        if os.path.isfile(path):
            paths.append(path)
    return sorted(paths)


def validate_data(data):
    """校验规则文件内容，返回 (是否通过, 错误列表)。"""
    errors = []
    if not isinstance(data, dict):
        return False, ["根节点必须是 JSON 对象"]
    rules = data.get("rules")
    if not isinstance(rules, list):
        return False, ["缺少 rules 数组"]
    names = set()
    for index, rule in enumerate(rules):
        label = f"rules[{index}]"
        if not isinstance(rule, dict):
            errors.append(f"{label} 必须是对象")
            continue
        name = rule.get("name")
        if not isinstance(name, str) or not name.strip():
            errors.append(f"{label}.name 不能为空")
        elif name in names:
            errors.append(f"{label}.name 重复：{name}")
        else:
            names.add(name)
        when = rule.get("when")
        if not isinstance(when, dict):
            errors.append(f"{label}.when 必须是对象")
        target = rule.get("to")
        if not isinstance(target, str) or not target.strip():
            errors.append(f"{label}.to 不能为空")
    return not errors, errors


def validate_rule_file(path):
    """读取并校验文件，返回 (通过?, 说明, 解析后的数据)。"""
    try:
        data = jsonio.load(path)
    except OSError as error:
        return False, f"读不到文件：{error}", None
    except ValueError as error:
        return False, f"不是合法的 JSON：{error}", None
    ok, errors = validate_data(data)
    if not ok:
        return False, "；".join(errors), data
    return True, f"校验通过：共 {len(data['rules'])} 条规则", data


def preview(data, event=None):
    """按事件预演会命中哪些规则。定时规则不参与事件预演，会单独说明。"""
    event = event or {}
    source = event.get("source", "local")
    types = event.get("types") or ([event["type"]] if event.get("type") else [])
    matched = []
    timed = []
    for rule in data.get("rules", []):
        if not isinstance(rule, dict):
            continue
        when = rule.get("when") or {}
        name = rule.get("name", "(未命名)")
        if when.get("cron"):
            timed.append(name)
            continue
        want_source = when.get("source")
        if want_source and want_source != source:
            continue
        want_types = when.get("types") or []
        if isinstance(want_types, str):
            want_types = [want_types]
        if want_types and not any(
                fnmatch.fnmatch(event_type, pattern)
                for event_type in types for pattern in want_types):
            continue
        matched.append(name)
    lines = [
        f"预演事件：source={source}，types={', '.join(types) or '(空)'}",
        "命中 " + str(len(matched)) + " 条：" + ("、".join(matched) if matched else "无"),
    ]
    if timed:
        lines.append("定时规则不参与事件预演：" + "、".join(timed))
    return matched, "\n".join(lines)


def detect_conflicts(path, rules_path=None):
    """返回导入文件里跟当前 rules.json 同名的规则名，供 UI 弹冲突选择。"""
    rules_path = rules_path or env.rules_file()
    ok, _, data = validate_rule_file(path)
    if not ok:
        return []
    try:
        current = jsonio.load(rules_path)
    except (OSError, ValueError):
        return []
    existing = {rule.get("name") for rule in (current.get("rules") or [])
                if isinstance(rule, dict)}
    return [rule["name"] for rule in data["rules"] if rule["name"] in existing]


def import_rule_file(path, rules_path=None, check=True, conflict="skip"):
    """把文件里的规则并进当前 rules.json：先备份、再写盘、再跑 check，不过就恢复。

    conflict: skip 同名跳过（默认，保持旧行为）/ overwrite 同名覆盖 / rename 同名自动改名。
    """
    rules_path = rules_path or env.rules_file()
    ok, message, data = validate_rule_file(path)
    if not ok:
        return False, message
    try:
        current = jsonio.load(rules_path)
    except (OSError, ValueError) as error:
        return False, f"读不到当前 rules.json：{error}"
    if not isinstance(current, dict):
        return False, "当前 rules.json 格式不对（根节点不是对象），没写入"
    current.setdefault("rules", [])
    if not isinstance(current["rules"], list):
        return False, "当前 rules.json 的 rules 不是数组，没写入"

    existing = {rule.get("name") for rule in current["rules"] if isinstance(rule, dict)}
    added, skipped, overwritten, renamed = [], [], [], []
    for rule in data["rules"]:
        name = rule["name"]
        if name not in existing:
            current["rules"].append(rule)
            existing.add(name)
            added.append(name)
            continue
        if conflict == "overwrite":
            for i, old in enumerate(current["rules"]):
                if isinstance(old, dict) and old.get("name") == name:
                    current["rules"][i] = rule
                    break
            overwritten.append(name)
        elif conflict == "rename":
            suffix = 2
            while f"{name}-{suffix}" in existing:
                suffix += 1
            new_name = f"{name}-{suffix}"
            clone = dict(rule)
            clone["name"] = new_name
            current["rules"].append(clone)
            existing.add(new_name)
            added.append(new_name)
            renamed.append(f"{name}→{new_name}")
        else:
            skipped.append(name)
    if not (added or overwritten):
        return False, "没有新规则可加入（都已存在或文件里没有规则），没写入"

    backup = jsonio.save_with_backup(rules_path, current)
    if check:
        try:
            code, out, err = cli.capture(["agent-autoloop", "check"])
        except (OSError, subprocess.SubprocessError) as error:
            shutil.copy2(backup, rules_path)
            return False, f"check 跑不起来，已恢复原文件：{error}"
        if code != 0:
            shutil.copy2(backup, rules_path)
            return False, f"check 没过，已恢复原文件：\n{out}{err}"
    note = f"已加入 {len(added)} 条规则：{'、'.join(added) if added else '无'}"
    if skipped:
        note += f"；同名跳过 {len(skipped)} 条：{'、'.join(skipped)}"
    if overwritten:
        note += f"；同名覆盖 {len(overwritten)} 条：{'、'.join(overwritten)}"
    if renamed:
        note += f"；自动改名：{'、'.join(renamed)}"
    return True, f"{note}。备份 {os.path.basename(backup)}。重启中台后生效。"
