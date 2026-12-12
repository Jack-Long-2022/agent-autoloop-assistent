"""三步新建规则：触发 → 交给谁/发到哪 → 提示词/产出事件。"""
from __future__ import annotations

import copy
import json

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPlainTextEdit, QTabWidget, QVBoxLayout, QWidget)
from qfluentwidgets import PrimaryPushButton, PushButton

from .. import rule_graph as rg
from .. import workspaces as ws
from .definitions import DefinitionDrawer
from .rule_forms import PathField


class RuleWizard(QDialog):
    def __init__(self, parent, data, state, group="未分组", language=""):
        super().__init__(parent)
        self.data = copy.deepcopy(data)
        self.state = copy.deepcopy(state)
        self.group = group or "未分组"
        self.language = language or ""
        self.setWindowTitle(f"新建规则 · {self.group}")
        self.resize(760, 620)
        outer = QVBoxLayout(self)
        self.tabs = QTabWidget()
        outer.addWidget(self.tabs, 1)
        self.tabs.addTab(self._step_trigger(), "① 怎么触发")
        self.tabs.addTab(self._step_owner(), "② 交给谁 / 发到哪")
        self.tabs.addTab(self._step_output(), "③ 说什么 / 发什么")
        preview = QLabel("实时预览")
        preview.setProperty("role", "section")
        outer.addWidget(preview)
        self.preview_edit = QPlainTextEdit()
        self.preview_edit.setReadOnly(True)
        self.preview_edit.setProperty("role", "mono")
        self.preview_edit.setFixedHeight(150)
        outer.addWidget(self.preview_edit)
        actions = QHBoxLayout()
        actions.addStretch()
        cancel = PushButton("取消")
        cancel.clicked.connect(self.reject)
        ok = PrimaryPushButton("放到画布")
        ok.clicked.connect(self._on_ok)
        actions.addWidget(cancel)
        actions.addWidget(ok)
        outer.addLayout(actions)
        self._refresh_events()
        self._refresh_preview()

    def _definition_items(self, kind):
        return ws.definition_items(self.data, self.state, kind)

    def _step_trigger(self):
        page = QWidget()
        form = QFormLayout(page)
        self.name_edit = QLineEdit("新规则")
        self.trigger_combo = QComboBox()
        self.trigger_combo.addItem("定时触发", "cron")
        self.trigger_combo.addItem("事件触发", "event")
        self.trigger_combo.currentIndexChanged.connect(self._refresh_preview)
        self.cron_edit = QLineEdit("0 9 * * *")
        self.cron_edit.textChanged.connect(self._refresh_preview)
        self.source_combo = QComboBox()
        self.source_combo.setEditable(True)
        for item in self._definition_items("sources"):
            self.source_combo.addItem(item["id"])
        self.source_combo.currentTextChanged.connect(self._refresh_preview)
        self.types_combo = QComboBox()
        self.types_combo.setEditable(True)
        self.types_combo.currentTextChanged.connect(self._refresh_preview)
        event_button = PushButton("查事件目录")
        event_button.clicked.connect(lambda: self._open_definitions("events"))
        types_row = QHBoxLayout()
        types_row.addWidget(self.types_combo, 1)
        types_row.addWidget(event_button)
        form.addRow("规则名 *", self.name_edit)
        form.addRow("触发方式", self.trigger_combo)
        form.addRow("cron（定时）", self.cron_edit)
        form.addRow("source（事件）", self.source_combo)
        form.addRow("事件类型", types_row)
        hint = QLabel("事件类型从已有规则自动汇总；点「查事件目录」可搜出谁发、谁接。")
        hint.setProperty("role", "secondary")
        form.addRow("", hint)
        return page

    def _step_owner(self):
        page = QWidget()
        form = QFormLayout(page)
        self.agent_combo = QComboBox()
        self.agent_combo.setEditable(True)
        for item in self._definition_items("agents"):
            self.agent_combo.addItem(item["id"], item["id"])
        self.agent_combo.currentTextChanged.connect(self._refresh_preview)
        agent_row = QHBoxLayout()
        agent_row.addWidget(self.agent_combo, 1)
        agent_add = PushButton("＋ Agent")
        agent_add.clicked.connect(lambda: self._open_definitions("agents"))
        agent_row.addWidget(agent_add)
        self.channels_list = QListWidget()
        for item in self._definition_items("channels"):
            row = QListWidgetItem(item["id"])
            row.setFlags(row.flags() | Qt.ItemIsUserCheckable)
            row.setCheckState(Qt.Unchecked)
            self.channels_list.addItem(row)
        channel_row = QHBoxLayout()
        channel_row.addWidget(self.channels_list, 1)
        channel_add = PushButton("＋ Channel")
        channel_add.clicked.connect(lambda: self._open_definitions("channels"))
        channel_row.addWidget(channel_add)
        self.cwd = PathField(self, "dir", "")
        self.language_edit = QLineEdit(self.language)
        self.language_edit.setPlaceholderText("画布默认语言，可留空")
        form.addRow("交给 Agent *", agent_row)
        form.addRow("发到哪些 Channel", channel_row)
        form.addRow("工作目录", self.cwd)
        form.addRow("规则语言", self.language_edit)
        return page

    def _step_output(self):
        page = QWidget()
        form = QFormLayout(page)
        self.prompt_edit = QPlainTextEdit()
        self.prompt_edit.setPlaceholderText("这一次要让 Agent 做什么")
        self.prompt_edit.textChanged.connect(self._refresh_preview)
        self.emit_check = QCheckBox("完成后发出事件")
        self.emit_source_combo = QComboBox()
        self.emit_source_combo.setEditable(True)
        for item in self._definition_items("sources"):
            self.emit_source_combo.addItem(item["id"])
        self.emit_types_combo = QComboBox()
        self.emit_types_combo.setEditable(True)
        event_button = PushButton("查事件目录")
        event_button.clicked.connect(lambda: self._open_definitions("events"))
        emit_row = QHBoxLayout()
        emit_row.addWidget(self.emit_source_combo, 1)
        emit_row.addWidget(self.emit_types_combo, 1)
        emit_row.addWidget(event_button)
        form.addRow("提示词", self.prompt_edit)
        form.addRow("产出事件", self.emit_check)
        form.addRow("", emit_row)
        return page

    def _refresh_events(self):
        catalog = ws.event_catalog(self.data, self.state)
        values = sorted({f"{item['source']}|{item['type']}" for item in catalog})
        self.types_combo.clear()
        self.types_combo.addItems(values)
        self.emit_types_combo.clear()
        self.emit_types_combo.addItems(values)

    def _open_definitions(self, kind):
        drawer = DefinitionDrawer(self, self.data, self.state)
        if not drawer.exec():
            return
        self.state = drawer.values()
        chosen = drawer.chosen
        checked = set(self._selected_channels())
        self._refresh_definition_controls(checked, chosen, kind)
        self._refresh_events()
        if kind == "events" and chosen:
            source = chosen["item"].get("source", "")
            type_name = chosen["item"].get("type", "")
            self.source_combo.setCurrentText(source)
            self.types_combo.setCurrentText(type_name)
            self.emit_source_combo.setCurrentText(source)
            self.emit_types_combo.setCurrentText(type_name)
        self._refresh_preview()

    def _refresh_definition_controls(self, checked, chosen, kind):
        """抽屉关掉后把新登记的东西补进控件，保住用户已经填/勾的内容。"""
        for combo in (self.source_combo, self.emit_source_combo):
            current = combo.currentText()
            existing = {combo.itemText(i) for i in range(combo.count())}
            for item in self._definition_items("sources"):
                if item["id"] not in existing:
                    combo.addItem(item["id"])
            if current and combo.currentText() != current:
                combo.setCurrentText(current)

        current_agent = self.agent_combo.currentText()
        self.agent_combo.clear()
        for item in self._definition_items("agents"):
            self.agent_combo.addItem(item["id"], item["id"])
        if chosen and kind == "agents":
            self.agent_combo.setCurrentText(chosen["id"])
        elif current_agent:
            self.agent_combo.setCurrentText(current_agent)

        self.channels_list.clear()
        for item in self._definition_items("channels"):
            key = item["id"]
            row = QListWidgetItem(key)
            row.setFlags(row.flags() | Qt.ItemIsUserCheckable)
            picked = bool(chosen and kind == "channels" and key == chosen["id"])
            row.setCheckState(Qt.Checked if key in checked or picked else Qt.Unchecked)
            self.channels_list.addItem(row)

    def _selected_channels(self):
        return [self.channels_list.item(i).text()
                for i in range(self.channels_list.count())
                if self.channels_list.item(i).checkState() == Qt.Checked]

    def _build_node(self):
        node = rg.new_node("event", index=1)
        node["name"] = self.name_edit.text().strip() or "新规则"
        node["group"] = self.group
        node["to"] = self.agent_combo.currentText().strip()
        node["cwd"] = self.cwd.text()
        node["channels"] = self._selected_channels()
        node["prompt"] = ws.apply_language(self.prompt_edit.toPlainText(), self.language_edit.text().strip())
        if self.trigger_combo.currentData() == "cron":
            node["trigger"] = "cron"
            node["when"] = {"cron": self.cron_edit.text().strip()}
            node["is_elsewhere"] = False
        else:
            node["trigger"] = "event"
            types = [x.strip() for x in self.types_combo.currentText().split(",") if x.strip()]
            node["when"] = {"source": self.source_combo.currentText().strip(), "types": types}
            node["is_elsewhere"] = False
        if self.emit_check.isChecked():
            types = [x.strip() for x in self.emit_types_combo.currentText().split(",") if x.strip()]
            node["emits"] = {"source": self.emit_source_combo.currentText().strip(), "types": types}
        else:
            node["emits"] = None
        return node

    def _refresh_preview(self, *_args):
        self.preview_edit.setPlainText(json.dumps(rg.rule_from_node(self._build_node()),
                                                  ensure_ascii=False, indent=2))

    def _on_ok(self):
        if not self.agent_combo.currentText().strip():
            QMessageBox.warning(self, "还差一步", "先选一个 Agent；没有就在②里新增。")
            return
        self.result = self._build_node()
        self.accept()

    def result_node(self):
        return getattr(self, "result", None) or self._build_node()

    def values(self):
        return self.state
