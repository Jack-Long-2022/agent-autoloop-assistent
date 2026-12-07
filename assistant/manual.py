# 命令手册的数据：从 CLI 源码的命令表提取，不手工维护；CLI 升级后重新读就是新手册。
import json
import os
import re

from . import env

CONSTANT = re.compile(r'^const ([A-Z_][A-Z0-9_]*) = (`(?:[^`\\]|\\.)*`|"(?:[^"\\]|\\.)*");', re.M)
USAGE = re.compile(r'usage:\s*([A-Z_][A-Z0-9_]*|`(?:[^`\\]|\\.)*`|"(?:[^"\\]|\\.)*")')
FLAGS = re.compile(r'flags:\s*\[([^\]]*)\]')
HEAD = re.compile(r'^  ([a-zA-Z][\w-]*): ')


def _unquote(raw):
    if raw.startswith('"'):
        return json.loads(raw)
    return raw[1:-1]  # 模板字面量 `...`


def extract_manual(source):
    """先收顶层字符串常量（usage 会引用 HELP 这些名字），再对 TAKES 块逐行分块。

    命令项有单行写法也有多行写法，按行首缩进两格的「名字: 」切，比结构正则稳。
    """
    constants = {m.group(1): _unquote(m.group(2)) for m in CONSTANT.finditer(source)}
    start = source.find("const TAKES")
    takes = "" if start < 0 else source[start:source.find("\n};", start)]
    blocks = []
    for line in takes.split("\n"):
        head = HEAD.match(line)
        if head:
            blocks.append([head.group(1), ""])
        if blocks:
            blocks[-1][1] += line + "\n"
    entries = []
    for name, text in blocks:
        match = USAGE.search(text)
        raw = match.group(1) if match else ""
        if raw in constants:
            usage = constants[raw]
        elif raw:
            usage = _unquote(raw)
        else:
            usage = ""
        flags_match = FLAGS.search(text)
        flags = ([f.strip().strip("\"'") for f in flags_match.group(1).split(",") if f.strip()]
                 if flags_match else [])
        if usage:
            entries.append({"name": name, "flags": flags, "usage": usage.strip()})
    return entries


def manual():
    try:
        with open(env.cli_main(), encoding="utf-8") as f:
            return extract_manual(f.read())
    except OSError:
        return []  # 引擎源码不在（版本变了/路径变了）：显示「手册不可用」，不阻塞别的功能
