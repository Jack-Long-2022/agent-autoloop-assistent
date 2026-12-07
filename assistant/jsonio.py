# rules.json / config.json 的读改写：严格 JSON、2 空格缩进、中文不转义——和引擎写盘字节级一致。
import datetime
import json
import os
import shutil


def dump(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2) + "\n"


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_with_backup(path, obj):
    """改前备份，再原子写回。返回备份路径。"""
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = f"{path}.bak-assistant-{stamp}"
    if os.path.exists(path):
        shutil.copy2(path, backup)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(dump(obj))
    os.replace(tmp, path)
    return backup


def merge_channel(rules, channel_id, entry):
    """把通道条目并进 rules["channels"]：已有的更新值保位置，没有的追加尾；其他内容不动。"""
    rules.setdefault("channels", {})[channel_id] = entry
    return rules
