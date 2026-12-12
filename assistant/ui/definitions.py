"""定义抽屉：Sources / Agents / Channels / 事件，统一新增、查询、去重显示。"""
from __future__ import annotations

import copy
import os

from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout,
                               QLabel, QLineEdit, QMessageBox, QPushButton, QTableWidget,
                               QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)
from qfluentwidgets import PrimaryPushButton, PushButton

from .. import workspaces as ws
from .rule_forms import PathField

KIND_LABELS = {
    "sources": "Sources · 事件来源",
    "agents": "Agents · 执行体",
    "channels": "Channels · 通道",
    "events": "事件 · Source + 类型",
}


class _ItemDialog(QDialog):
    def __init__(self, parent, kind, item=None, state=None):
        super().__init__(parent)
        self.kind = kind
        self.item = copy.deepcopy(item or {})
        self.state = state or ws.empty_state()
        self.setWindowTitle(("新增 " if not item else "编辑 ") + KIND_LABELS[kind])
        self.resize(560, 380)
        outer = QVBoxLayout(self)
        self.form = QFormLayout()
        outer.addLayout(self.form, 1)
        if kind == "sources":
            self.id_edit = QLineEdit(self.item.get("id", ""))
            self.name_edit = QLineEdit(self.item.get("name", ""))
            self.form.addRow("id *", self.id_edit)
            self.form.addRow("名字", self.name_edit)
        elif kind == "agents":
            self.id_edit = QLineEdit(self.item.get("id", ""))
            self.name_edit = QLineEdit(self.item.get("name", ""))
            self.use_combo = QComboBox()
            self.use_combo.setEditable(True)
            for value in ("claude", "command", "codex", "zcode", "dsh"):
                self.use_combo.addItem(value)
            self.use_combo.setCurrentText(str(self.item.get("use") or "command"))
            self.access_combo = QComboBox()
            self.access_combo.setEditable(True)
            for value in ("read", "edit", ""):
                self.access_combo.addItem(value)
            self.access_combo.setCurrentText(str(self.item.get("access") or "read"))
            self.program = PathField(self, "file", self.item.get("program", ""))
            command = self.item.get("command")
            if isinstance(command, list):
                command_text = ", ".join(str(x) for x in command)
            else:
                command_text = str(command or "")
            self.command_edit = QLineEdit(command_text)
            insert = QPushButton("插入路径")
            insert.clicked.connect(self._insert_path)
            command_row = QHBoxLayout()
            command_row.addWidget(self.command_edit, 1)
            command_row.addWidget(insert)
            self.form.addRow("Agent id *", self.id_edit)
            self.form.addRow("名字", self.name_edit)
            self.form.addRow("类型", self.use_combo)
            self.form.addRow("权限", self.access_combo)
            self.form.addRow("程序 / 脚本", self.program)
            self.form.addRow("命令参数", command_row)
            note = QLabel("Worker 就是 Agent，这里不再单独填 worker。")
            note.setProperty("role", "secondary")
            self.form.addRow("", note)
        elif kind == "channels":
            self.id_edit = QLineEdit(self.item.get("id", ""))
            self.name_edit = QLineEdit(self.item.get("name", ""))
            answerers = self.item.get("answerers") or []
            self.answerers_edit = QLineEdit(", ".join(str(x) for x in answerers))
            self.form.addRow("id *", self.id_edit)
            self.form.addRow("名字", self.name_edit)
            self.form.addRow("接收人（逗号分隔）", self.answerers_edit)
        else:
            sources = ws.definition_items(self.state.get("__master__") or {}, self.state, "sources")
            self.source_combo = QComboBox()
            self.source_combo.setEditable(True)
            for source in sources:
                self.source_combo.addItem(source["id"])
            self.source_combo.setCurrentText(str(self.item.get("source") or "local"))
            self.type_edit = QLineEdit(str(self.item.get("type") or ""))
            self.form.addRow("source *", self.source_combo)
            self.form.addRow("类型 *", self.type_edit)
            note = QLabel("带 * 或 ? 的算通配；同样 source + 类型只显示一次。")
            note.setProperty("role", "secondary")
            self.form.addRow("", note)
        actions = QHBoxLayout()
        actions.addStretch()
        cancel = PushButton("取消")
        cancel.clicked.connect(self.reject)
        ok = PrimaryPushButton("保存")
        ok.clicked.connect(self.accept)
        actions.addWidget(cancel)
        actions.addWidget(ok)
        outer.addLayout(actions)

    def _insert_path(self):
        value, _ = QFileDialog.getOpenFileName(self, "选一个路径加进命令")
        if value:
            current = [x.strip() for x in self.command_edit.text().split(",") if x.strip()]
            current.append(value)
            self.command_edit.setText(", ".join(current))

    def values(self) -> dict:
        if self.kind == "sources":
            return {"id": self.id_edit.text().strip(), "name": self.name_edit.text().strip()}
        if self.kind == "agents":
            command = [x.strip() for x in self.command_edit.text().split(",") if x.strip()]
            return {
                "id": self.id_edit.text().strip(), "name": self.name_edit.text().strip(),
                "use": self.use_combo.currentText().strip(),
                "access": self.access_combo.currentText().strip(),
                "program": self.program.text(),
                "command": command,
            }
        if self.kind == "channels":
            return {
                "id": self.id_edit.text().strip(), "name": self.name_edit.text().strip(),
                "answerers": [x.strip() for x in self.answerers_edit.text().split(",") if x.strip()],
            }
        return {
            "id": f"{self.source_combo.currentText().strip()}|{self.type_edit.text().strip()}",
            "source": self.source_combo.currentText().strip(),
            "type": self.type_edit.text().strip(),
        }


class DefinitionDrawer(QDialog):
    """一个抽屉看全四类定义；重复 id 只显示一次，查询框按 id/名字过滤。"""

    def __init__(self, parent, master, state):
        super().__init__(parent)
        self.master = copy.deepcopy(master)
        self.state = copy.deepcopy(state)
        self.state["__master__"] = self.master
        self.chosen = None
        self.setWindowTitle("定义抽屉 · Sources / Agents / Channels / 事件")
        self.resize(820, 560)
        outer = QVBoxLayout(self)
        self.tabs = QTabWidget()
        outer.addWidget(self.tabs, 1)
        for kind, label in KIND_LABELS.items():
            self.tabs.addTab(self._make_tab(kind), label)
        note = QLabel("新增 / 修改先落在工作草稿；没有工作草稿时只记在本机账本，合并不会带上。点合并才写入总规则。")
        note.setProperty("role", "secondary")
        outer.addWidget(note)
        self.status_label = QLabel("")
        self.status_label.setProperty("role", "secondary")
        outer.addWidget(self.status_label)
        actions = QHBoxLayout()
        actions.addStretch()
        close = PushButton("关闭")
        close.clicked.connect(self.accept)
        actions.addWidget(close)
        outer.addLayout(actions)
        self._refresh_all()

    def _make_tab(self, kind):
        page = QWidget()
        box = QVBoxLayout(page)
        bar = QHBoxLayout()
        search = QLineEdit()
        search.setPlaceholderText("按 id / 名字 / source / 类型搜索")
        search.textChanged.connect(lambda: self._refresh(kind))
        bar.addWidget(search, 1)
        add = PushButton("＋ 新增")
        add.clicked.connect(lambda: self._add(kind))
        edit = PushButton("编辑")
        edit.clicked.connect(lambda: self._edit(kind))
        delete = PushButton("删除")
        delete.clicked.connect(lambda: self._delete(kind))
        use = PushButton("用到")
        use.clicked.connect(lambda: self._use(kind))
        for button in (add, edit, delete, use):
            bar.addWidget(button)
        box.addLayout(bar)
        table = QTableWidget()
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.setSelectionBehavior(QTableWidget.SelectRows)
        table.doubleClicked.connect(lambda index: self._use(kind))
        box.addWidget(table, 1)
        self.__setattr__(f"search_{kind}", search)
        self.__setattr__(f"table_{kind}", table)
        return page

    def _items(self, kind):
        if kind == "events":
            items = ws.event_catalog(self.master, self.state)
            text = self.search_events.text()
            return ws.query(items, text, ("source", "type"))
        items = ws.definition_items(self.master, self.state, kind)
        text = getattr(self, f"search_{kind}").text()
        items = ws.query(items, text, ("id", "name"))
        return items

    def _refresh_all(self):
        for kind in KIND_LABELS:
            self._refresh(kind)

    def _refresh(self, kind):
        items = self._items(kind)
        table = getattr(self, f"table_{kind}")
        if kind == "events":
            headers = ["source", "类型", "发出规则", "接收规则", "说明"]
            table.setColumnCount(len(headers))
            table.setHorizontalHeaderLabels(headers)
            table.setRowCount(len(items))
            for row, item in enumerate(items):
                values = [item["source"], item["type"],
                          ", ".join(item["emitters"]), ", ".join(item["consumers"]),
                          "通配符" if item["wildcard"] else ("草稿新增" if item.get("saved") else "规则汇总")]
                for col, value in enumerate(values):
                    table.setItem(row, col, QTableWidgetItem(str(value)))
        else:
            headers = ["id", "名字", "详情", "来源"]
            table.setColumnCount(len(headers))
            table.setHorizontalHeaderLabels(headers)
            table.setRowCount(len(items))
            master_keys = set((self.master.get(kind) or {}).keys())
            draft_keys = set(((self.state.get("definitions") or {}).get(kind) or {}).keys())
            for row, item in enumerate(items):
                detail = {k: v for k, v in item.items() if k not in ("id", "name")}
                origin = "草稿" if item["id"] in draft_keys else ("总规则" if item["id"] in master_keys else "")
                values = [item["id"], item.get("name", ""),
                          str(detail)[:160], origin]
                for col, value in enumerate(values):
                    table.setItem(row, col, QTableWidgetItem(str(value)))
        table.resizeColumnsToContents()

    def _current(self, kind):
        table = getattr(self, f"table_{kind}")
        row = table.currentRow()
        items = self._items(kind)
        if row < 0 or row >= len(items):
            QMessageBox.information(self, "先选一行", "先在列表里选中一条。")
            return None
        return items[row]

    def _add(self, kind):
        dialog = _ItemDialog(self, kind, None, self.state)
        if not dialog.exec():
            return
        self._store(kind, dialog.values())
        self._refresh(kind)

    def _edit(self, kind):
        item = self._current(kind)
        if not item:
            return
        dialog = _ItemDialog(self, kind, item, self.state)
        if not dialog.exec():
            return
        self._store(kind, dialog.values())
        self._refresh(kind)

    def _store(self, kind, values):
        key = values.get("id") or ""
        if not key:
            QMessageBox.warning(self, "没填 id", "id 不能空。")
            return
        values = {k: v for k, v in values.items() if k != "id"}
        ws.record_definition(self.state, kind, key, values)
        if kind == "events":
            suffix = "已登记到事件目录；事件由规则里的发出/接收推导，不会单独写进总规则。"
        elif ws.active_drafts(self.state):
            suffix = "已存进工作草稿；点「合并草稿」才会写进总规则。"
        else:
            suffix = "已记到本机账本；当前没有工作草稿，合并不会带上它，请先派生画布。"
        self.status_label.setText(f"已保存「{key}」。{suffix}")

    def _delete(self, kind):
        item = self._current(kind)
        if not item:
            return
        key = item.get("id") or f"{item.get('source')}|{item.get('type')}"
        answer = QMessageBox.question(
            self, "删除定义", f"删「{key}」？合并时会再确认一次。",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        ws.record_definition(self.state, kind, key, None)
        self.status_label.setText(f"已标记删除「{key}」，合并草稿时会再确认一次。")
        self._refresh(kind)

    def _use(self, kind):
        item = self._current(kind)
        if not item:
            return
        key = item.get("id") or f"{item.get('source')}|{item.get('type')}"
        self.chosen = {"kind": kind, "id": key, "item": item}
        self.accept()

    def values(self):
        payload = {k: v for k, v in self.state.items() if k != "__master__"}
        return payload
