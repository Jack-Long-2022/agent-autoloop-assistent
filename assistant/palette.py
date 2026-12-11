"""画布/源码自绘色板：色值只在 palette.json 里存一份。

value() 保持纯 Python（rule_graph 这类模型层可用），color() 延迟 import Qt，
这样不画界面时也不会把 PySide6 拖进来。
"""
from __future__ import annotations

import json
from pathlib import Path

_PATH = Path(__file__).with_name("palette.json")
_CACHE: dict | None = None


def _data():
    global _CACHE
    if _CACHE is None:
        _CACHE = json.loads(_PATH.read_text(encoding="utf-8"))
    return _CACHE


def value(key: str) -> str:
    """取十六进制色值字符串，例如 value("trigger.cron")。"""
    return _data()["colors"][key]


def color(key: str):
    """取 QColor，例如 color("node.border")。"""
    from PySide6.QtGui import QColor

    return QColor(value(key))
