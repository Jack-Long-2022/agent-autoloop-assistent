# 类型化节点表单 + 连线设置 + 几个小对话框。
# 全部用原生 Qt 表单控件（theme.qss 已覆盖），按钮沿用 Fluent，避免多套控件风格打架。
import datetime
import os
import re

from PySide6.QtCore import QDateTime, Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDateTimeEdit, QDialog, QFileDialog,
                               QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton,
                               QSpinBox, QTabWidget, QVBoxLayout, QWidget)
from qfluentwidgets import PrimaryPushButton, PushButton

from .. import rule_graph as rg


def _combo(items, current="", editable=True):
    box = QComboBox()
    box.setEditable(editable)
    for key, label in items:
        box.addItem(label, key)
    if current:
        idx = box.findData(current)
        if idx < 0:
            box.addItem(current, current)
            idx = box.findData(current)
        box.setCurrentIndex(idx)
    else:
        box.setCurrentIndex(-1)
    return box


def _selected_key(box):
    data = box.currentData()
    return (data if data is not None else box.currentText()).strip()


class PathField(QWidget):
    """凡是路径参数都用这个控件：目录选文件夹，程序/脚本选文件。"""

    def __init__(self, parent=None, mode="dir", value=""):
        super().__init__(parent)
        self.mode = "file" if mode == "file" else "dir"
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.edit = QLineEdit(value or "")
        self.edit.textChanged.connect(self._refresh_status)
        button = QPushButton("选择文件" if self.mode == "file" else "选择文件夹")
        button.clicked.connect(self._pick)
        row.addWidget(self.edit, 1)
        row.addWidget(button)
        self.status = QLabel("")
        self.status.setProperty("role", "secondary")
        row.addWidget(self.status)
        self._refresh_status()

    def text(self):
        return self.edit.text().strip()

    def setText(self, value):
        self.edit.setText(value or "")

    def _pick(self):
        start = self.text() or os.path.expanduser("~")
        if self.mode == "file":
            value, _ = QFileDialog.getOpenFileName(self, "选择文件", start)
        else:
            value = QFileDialog.getExistingDirectory(self, "选择文件夹", start)
        if value:
            self.edit.setText(value)

    def _refresh_status(self, *_args):
        value = self.text()
        if not value:
            self.status.setText("未填")
        elif os.path.exists(value):
            self.status.setText("✓ 存在")
        else:
            self.status.setText("⚠ 找不到")


class RuleDialog(QDialog):
    """编辑一个节点：四类协议切模板、触发/输出/提示词/并发分四页，提示词是多行框。"""

    def __init__(self, parent, node, data, skills=None, is_new=False):
        super().__init__(parent)
        self.node = node
        self.data = data
        self.is_new = is_new
        self._loading = True
        self.setWindowTitle(("新建节点 · " if is_new else "编辑节点 · ") + node["name"])
        self.resize(760, 620)
        self.setMinimumWidth(640)

        agents = data.get("agents") or {}
        channels = data.get("channels") or {}
        sources = data.get("sources") or {}
        self._agent_items = [(k, f"{k} — {(v.get('name') if isinstance(v, dict) else '') or ''}")
                             for k, v in agents.items()]
        self._channel_items = [(k, f"{k} — {(v.get('name') if isinstance(v, dict) else '') or ''}")
                               for k, v in channels.items()]
        self._source_items = [(k, f"{k} — {(v.get('name') if isinstance(v, dict) else '') or ''}")
                              for k, v in sources.items()]
        self._skills = skills if skills is not None else rg.detect_skills()

        outer = QVBoxLayout(self)
        self.tabs = QTabWidget()
        outer.addWidget(self.tabs, 1)
        self.tabs.addTab(self._page_basic(), "基本")
        self.tabs.addTab(self._page_trigger(), "触发")
        self.tabs.addTab(self._page_output(), "输出 / 连线")
        self.tabs.addTab(self._page_prompt(), "提示词")
        self.tabs.addTab(self._page_advanced(), "高级")

        self.status = QLabel("")
        self.status.setProperty("role", "bad")
        outer.addWidget(self.status)
        actions = QHBoxLayout()
        actions.addStretch()
        cancel = PushButton("取消")
        cancel.clicked.connect(self.reject)
        ok = PrimaryPushButton("保存节点")
        ok.clicked.connect(self._on_ok)
        actions.addWidget(cancel)
        actions.addWidget(ok)
        outer.addLayout(actions)

        self._loading = False
        self._refresh_raw()

    # —— 页 1：基本 ——
    def _page_basic(self):
        page = QWidget()
        form = QFormLayout(page)
        form.setLabelAlignment(Qt.AlignRight)
        self.name_edit = QLineEdit(self.node["name"])
        form.addRow("规则名 *", self.name_edit)
        hint = QLabel("中台里靠名字认规则，不能重名。改名字等于删旧建新。")
        hint.setProperty("role", "secondary")
        form.addRow("", hint)

        self.kind_combo = QComboBox()
        for kind, info in rg.KINDS.items():
            self.kind_combo.addItem(f"{info['label']} — {info['hint']}", kind)
        self.kind_combo.setCurrentIndex(max(0, self.kind_combo.findData(self._current_kind())))
        self.kind_combo.currentIndexChanged.connect(self._on_kind_changed)
        form.addRow("协议类型", self.kind_combo)

        self.agent_combo = _combo(self._agent_items, self.node.get("to", ""))
        form.addRow("交给 Agent *", self.agent_combo)
        agent_hint = QLabel("下拉里是 rules.json 的 agents；没有就先去 agents 段登记。")
        agent_hint.setProperty("role", "secondary")
        form.addRow("", agent_hint)

        cwd_row = QHBoxLayout()
        self.cwd_edit = QLineEdit(self.node.get("cwd", ""))
        self.cwd_edit.textChanged.connect(self._check_cwd)
        browse = QPushButton("浏览…")
        browse.clicked.connect(self._pick_cwd)
        cwd_row.addWidget(self.cwd_edit, 1)
        cwd_row.addWidget(browse)
        form.addRow("工作目录", cwd_row)
        self.cwd_status = QLabel("")
        form.addRow("", self.cwd_status)
        self._check_cwd(self.cwd_edit.text())

        self.skill_combo = _combo([(s, s) for s in self._skills], self.node.get("skill", ""))
        form.addRow("技能", self.skill_combo)
        skill_hint = QLabel("从本机技能目录扫出来的；也可以直接手打。")
        skill_hint.setProperty("role", "secondary")
        form.addRow("", skill_hint)
        return page

    def _current_kind(self):
        if self.node.get("is_elsewhere"):
            return "elsewhere"
        if self.node.get("emits"):
            return "collector"
        return self.node.get("trigger", "event")

    def _on_kind_changed(self, _index):
        if self._loading:
            return
        kind = self.kind_combo.currentData()
        template = rg.new_node(kind)
        self.trigger_combo.setCurrentIndex({"cron": 0, "event": 1, "elsewhere": 2}[template["trigger"]])
        when = template.get("when") or {}
        self.cron_edit.setText(when.get("cron", "") or "")
        self.source_combo.setCurrentIndex(max(0, self.source_combo.findData(when.get("source", ""))))
        self.types_edit.setText(", ".join(rg._types(when.get("types"))))
        emits = template.get("emits") or {}
        self.emits_check.setChecked(bool(emits))
        self.emit_source_combo.setCurrentIndex(max(0, self.emit_source_combo.findData(emits.get("source", ""))))
        self.emit_types_edit.setText(", ".join(rg._types(emits.get("types"))))
        self.status.setText(f"已套用「{rg.KINDS[kind]['label']}」模板：触发条件和 emits 已重置，"
                           "规则名 / Agent / 提示词保留。不想要就点取消。")
        self._refresh_raw()

    def _pick_cwd(self):
        path = QFileDialog.getExistingDirectory(self, "选工作目录", self.cwd_edit.text() or os.path.expanduser("~"))
        if path:
            self.cwd_edit.setText(path)

    def _check_cwd(self, text):
        if not text:
            self.cwd_status.setText("没填，Agent 会在中台默认目录跑")
            self.cwd_status.setProperty("role", "idle")
        elif os.path.isdir(text):
            self.cwd_status.setText("✓ 目录存在")
            self.cwd_status.setProperty("role", "ok")
        else:
            self.cwd_status.setText("⚠ 本机找不到这个目录，保存时会警告")
            self.cwd_status.setProperty("role", "bad")
        self.cwd_status.style().unpolish(self.cwd_status)
        self.cwd_status.style().polish(self.cwd_status)
        self._refresh_raw()

    # —— 页 2：触发 ——
    def _page_trigger(self):
        page = QWidget()
        form = QFormLayout(page)
        self.trigger_combo = QComboBox()
        self.trigger_combo.addItem("⏱ 定时（cron）", "cron")
        self.trigger_combo.addItem("⚡ 事件（source + types）", "event")
        self.trigger_combo.addItem("↗ 外部任务（elsewhere）", "elsewhere")
        self.trigger_combo.setCurrentIndex(max(0, self.trigger_combo.findData(self.node.get("trigger", "event"))))
        self.trigger_combo.currentIndexChanged.connect(lambda _: self._refresh_raw())
        form.addRow("怎么触发", self.trigger_combo)

        self.cron_edit = QLineEdit((self.node.get("when") or {}).get("cron", ""))
        self.cron_edit.textChanged.connect(self._check_cron)
        form.addRow("cron 表达式", self.cron_edit)
        self.cron_status = QLabel("5 段：分 时 日 月 周，例 0 8 * * * / */5 * * * *")
        self.cron_status.setProperty("role", "secondary")
        form.addRow("", self.cron_status)

        self.source_combo = _combo(self._source_items, (self.node.get("when") or {}).get("source", ""))
        form.addRow("事件来源 source", self.source_combo)
        self.types_edit = QLineEdit(", ".join(rg._types((self.node.get("when") or {}).get("types"))))
        self.types_edit.setPlaceholderText("dev.*, pr.opened（逗号分隔，支持 * 通配）")
        form.addRow("事件类型 types", self.types_edit)
        type_hint = QLabel("上游节点 emits 里写的类型能对上，画布上就会连出一条线。")
        type_hint.setProperty("role", "secondary")
        form.addRow("", type_hint)
        self._check_cron(self.cron_edit.text())
        return page

    def _check_cron(self, text):
        if text and not rg.cron_valid(text):
            self.cron_status.setText("✗ 表达式不合法（要 5 段）")
            self.cron_status.setProperty("role", "bad")
        elif text:
            self.cron_status.setText("✓ 合法。可在「预演」里指定时刻看会不会触发")
            self.cron_status.setProperty("role", "ok")
        else:
            self.cron_status.setText("5 段：分 时 日 月 周，例 0 8 * * * / */5 * * * *")
            self.cron_status.setProperty("role", "secondary")
        self.cron_status.style().unpolish(self.cron_status)
        self.cron_status.style().polish(self.cron_status)
        self._refresh_raw()

    # —— 页 3：输出 ——
    def _page_output(self):
        page = QWidget()
        form = QFormLayout(page)
        emits = self.node.get("emits") or {}
        self.emits_check = QCheckBox("这条规则跑完会发出事件，放行下游")
        self.emits_check.setChecked(bool(emits))
        self.emits_check.stateChanged.connect(lambda _: self._refresh_raw())
        form.addRow("发事件", self.emits_check)
        self.emit_source_combo = _combo(self._source_items, emits.get("source", ""))
        self.emit_types_edit = QLineEdit(", ".join(rg._types(emits.get("types"))))
        self.emit_types_edit.setPlaceholderText("dev.setupped")
        self.emit_types_edit.textChanged.connect(self._refresh_raw)
        form.addRow("发出 source", self.emit_source_combo)
        form.addRow("发出 types", self.emit_types_edit)
        self.downstream_label = QLabel("")
        self.downstream_label.setWordWrap(True)
        self.downstream_label.setProperty("role", "secondary")
        form.addRow("下游会接到", self.downstream_label)

        tell = self.node.get("tell", "")
        self.tell_combo = QComboBox()
        for value, label in rg.TELL_VALUES.items():
            self.tell_combo.addItem(label, value)
        self.tell_combo.setCurrentIndex(max(0, self.tell_combo.findData(tell)))
        self.tell_combo.currentIndexChanged.connect(self._refresh_raw)
        form.addRow("什么时候告诉你", self.tell_combo)
        self.tell_hint = QLabel("")
        self.tell_hint.setProperty("role", "secondary")
        form.addRow("", self.tell_hint)

        self.channels_list = QListWidget()
        self.channels_list.setMaximumHeight(110)
        checked = set(self.node.get("channels") or [])
        for key, label in self._channel_items:
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, key)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if key in checked else Qt.Unchecked)
            self.channels_list.addItem(item)
        self.channels_list.itemChanged.connect(lambda _: self._refresh_raw())
        form.addRow("发到哪些通道", self.channels_list)
        self._refresh_downstream()
        return page

    def _refresh_downstream(self):
        src = _selected_key(self.emit_source_combo)
        types = [t.strip() for t in self.emit_types_edit.text().split(",") if t.strip()]
        if not self.emits_check.isChecked() or not types:
            self.downstream_label.setText("（没开发事件，或没填类型）")
            return
        hits = []
        for rule in (self.data.get("rules") or []):
            when = rule.get("when") or {}
            if when.get("cron"):
                continue
            if when.get("source") and src and when["source"] != src:
                continue
            want = rg._types(when.get("types"))
            if rg._patterns_match(types, want):
                hits.append(rule.get("name", ""))
        self.downstream_label.setText("、".join(hits) if hits else "⚠ 现在没有任何规则接这个事件")

    # —— 页 4：提示词 ——
    def _page_prompt(self):
        page = QWidget()
        box = QVBoxLayout(page)
        box.addWidget(QLabel("提示词（多行；自动转成 JSON 字符串，不用手动写 \\n）"))
        self.prompt_edit = QPlainTextEdit()
        self.prompt_edit.setPlainText(self.node.get("prompt", ""))
        self.prompt_edit.setMinimumHeight(240)
        self.prompt_edit.setProperty("role", "mono")
        self.prompt_edit.textChanged.connect(self._refresh_raw)
        box.addWidget(self.prompt_edit, 1)

        snippet_row = QHBoxLayout()
        snippet_row.addWidget(QLabel("插入常用片段"))
        self.snippet_combo = QComboBox()
        for title, text in rg.prompt_snippets().items():
            self.snippet_combo.addItem(title, text)
        snippet_row.addWidget(self.snippet_combo, 1)
        insert = QPushButton("插入")
        insert.clicked.connect(self._insert_snippet)
        snippet_row.addWidget(insert)
        box.addLayout(snippet_row)
        ph = QLabel("可用占位符：{prompt} {subject} {id} {answers} {chosen} {type} {summary} {detail}")
        ph.setProperty("role", "secondary")
        box.addWidget(ph)
        return page

    def _insert_snippet(self):
        text = self.snippet_combo.currentData()
        if text:
            cursor = self.prompt_edit.textCursor()
            if self.prompt_edit.toPlainText() and not self.prompt_edit.toPlainText().endswith("\n"):
                cursor.insertText("\n")
            cursor.insertText(text)
            self.prompt_edit.setTextCursor(cursor)

    # —— 页 5：高级 ——
    def _page_advanced(self):
        page = QWidget()
        form = QFormLayout(page)
        self.group_edit = QLineEdit(self.node.get("group", "") or "")
        self.group_edit.setPlaceholderText("同组名共享并发额度，如 dev-pipeline")
        form.addRow("组 group", self.group_edit)
        self.parallel_spin = QSpinBox()
        self.parallel_spin.setRange(0, 20)
        self.parallel_spin.setValue(int(self.node.get("parallel") or 0))
        self.parallel_spin.setToolTip("按事件 subject 分事项并行；0 表示不写这个字段")
        form.addRow("并行 parallel", self.parallel_spin)
        self.max_spin = QSpinBox()
        self.max_spin.setRange(0, 20)
        self.max_spin.setValue(int(self.node.get("maxActive") or 0))
        self.max_spin.setToolTip("同组同时最多几轮在跑；0 表示不写")
        form.addRow("同时在跑上限 maxActive", self.max_spin)
        hint = QLabel("parallel / maxActive 要配合 group 才有意义；画布节点上会显示这些徽标。")
        hint.setProperty("role", "secondary")
        hint.setWordWrap(True)
        form.addRow("", hint)
        form = QFormLayout()
        form.addRow("本节点 JSON 预览", QLabel("随表单实时更新"))
        self.raw_preview = QPlainTextEdit()
        self.raw_preview.setReadOnly(True)
        self.raw_preview.setProperty("role", "mono")
        self.raw_preview.setMinimumHeight(200)
        form.addRow(self.raw_preview)
        for widget in (self.group_edit,):
            widget.textChanged.connect(lambda _: self._refresh_raw())
        self.parallel_spin.valueChanged.connect(lambda _: self._refresh_raw())
        self.max_spin.valueChanged.connect(lambda _: self._refresh_raw())
        return page

    def _refresh_raw(self):
        if self._loading or not hasattr(self, "raw_preview"):
            return
        try:
            import json
            self.raw_preview.setPlainText(json.dumps(rg.rule_from_node(self.result_node()),
                                                    ensure_ascii=False, indent=2))
            self._refresh_downstream()
        except Exception:
            pass
        if hasattr(self, "tell_combo"):
            value = self.tell_combo.currentData()
            self.tell_hint.setText(rg.TELL_VALUES.get(value, ""))

    # —— 汇总 ——
    def result_node(self):
        node = dict(self.node)
        node["name"] = self.name_edit.text().strip()
        node["to"] = _selected_key(self.agent_combo)
        node["cwd"] = self.cwd_edit.text().strip()
        node["skill"] = _selected_key(self.skill_combo)
        trigger = self.trigger_combo.currentData()
        if trigger == "cron":
            node["when"] = {"cron": self.cron_edit.text().strip()}
        elif trigger == "elsewhere":
            node["when"] = {}
        else:
            node["when"] = {"source": _selected_key(self.source_combo),
                            "types": [t.strip() for t in self.types_edit.text().split(",") if t.strip()]}
        node["trigger"] = trigger
        node["is_elsewhere"] = trigger == "elsewhere"
        if self.emits_check.isChecked():
            node["emits"] = {"source": _selected_key(self.emit_source_combo),
                             "types": [t.strip() for t in self.emit_types_edit.text().split(",") if t.strip()]}
        else:
            node["emits"] = None
        node["tell"] = self.tell_combo.currentData() or ""
        node["channels"] = [self.channels_list.item(i).data(Qt.UserRole)
                            for i in range(self.channels_list.count())
                            if self.channels_list.item(i).checkState() == Qt.Checked]
        node["prompt"] = self.prompt_edit.toPlainText()
        node["group"] = self.group_edit.text().strip()
        node["parallel"] = self.parallel_spin.value() or None
        node["maxActive"] = self.max_spin.value() or None
        return node

    def _on_ok(self):
        node = self.result_node()
        problems = []
        if not node["name"]:
            problems.append("规则名不能空")
        if not node["to"]:
            problems.append("没选 Agent")
        if node["trigger"] == "cron" and not rg.cron_valid(node["when"].get("cron", "")):
            problems.append("cron 不合法")
        if node["trigger"] == "event" and not node["when"].get("types"):
            problems.append("事件规则没写 types")
        if node["emits"] and not node["emits"].get("types"):
            problems.append("发事件没写 types")
        if problems:
            self.status.setText("✗ " + "；".join(problems))
            return
        self.accept()


class LinkDialog(QDialog):
    """拖完线之后填：发出的事件是什么。默认直接采用下游节点正在监听的类型。"""

    def __init__(self, parent, src, dst, data):
        super().__init__(parent)
        self.setWindowTitle("连线：设置事件")
        self.resize(520, 260)
        sources = data.get("sources") or {}
        items = [(k, f"{k} — {(v.get('name') if isinstance(v, dict) else '') or ''}")
                 for k, v in sources.items()]
        existing = src.get("emits") or {}
        want = (dst.get("when") or {})
        default_source = existing.get("source") or want.get("source") or "local"
        default_types = rg._types(existing.get("types")) or rg._types(want.get("types")) or ["link.step"]
        if not default_types:
            default_types = ["link.step"]

        box = QVBoxLayout(self)
        box.addWidget(QLabel(f"从「{src['name']}」连到「{dst['name']}」"))
        form = QFormLayout()
        self.source_combo = _combo(items, default_source)
        self.types_edit = QLineEdit(", ".join(default_types))
        self.types_edit.textChanged.connect(self._refresh)
        form.addRow("发出 source", self.source_combo)
        form.addRow("发出 types", self.types_edit)
        box.addLayout(form)
        self.preview = QLabel("")
        self.preview.setWordWrap(True)
        box.addWidget(self.preview, 1)
        note = QLabel("保存后：上游写入 emits，下游的 when 自动对齐这两个值。")
        note.setProperty("role", "secondary")
        box.addWidget(note)
        actions = QHBoxLayout()
        actions.addStretch()
        cancel = PushButton("取消")
        cancel.clicked.connect(self.reject)
        ok = PrimaryPushButton("连上")
        ok.clicked.connect(self._on_ok)
        actions.addWidget(cancel)
        actions.addWidget(ok)
        box.addLayout(actions)
        self._refresh()

    def _refresh(self):
        types = [t.strip() for t in self.types_edit.text().split(",") if t.strip()]
        self.preview.setText("下游将监听：" + (", ".join(types) if types else "（没填）"))

    def values(self):
        return (_selected_key(self.source_combo),
                [t.strip() for t in self.types_edit.text().split(",") if t.strip()])

    def _on_ok(self):
        source, types = self.values()
        if not source or not types:
            QMessageBox.warning(self, "填全", "source 和 types 都要填")
            return
        self.accept()


class AskFirstDialog(QDialog):
    """askFirst：常见项勾选 + 自定义逐行，解决纯文本数组没法维护的问题。"""

    PRESETS = ["删数据", "停服", "花钱", "对外发消息", "改产品方向", "新建或轮换密钥",
               "修改权限", "改写 git 历史", "覆盖或删除已有笔记", "发邮件", "提交代码", "改配置"]

    def __init__(self, parent, current):
        super().__init__(parent)
        self.setWindowTitle("askFirst · 哪些事要先问我")
        self.resize(520, 420)
        box = QVBoxLayout(self)
        box.addWidget(QLabel("勾上就加进 askFirst；下面文本框一行一条可以补自定义。"))
        self.list = QListWidget()
        current = list(current or [])
        for preset in self.PRESETS:
            item = QListWidgetItem(preset)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if preset in current else Qt.Unchecked)
            self.list.addItem(item)
        box.addWidget(self.list, 1)
        box.addWidget(QLabel("自定义（一行一条）"))
        self.custom = QPlainTextEdit()
        self.custom.setPlainText("\n".join(x for x in current if x not in self.PRESETS))
        box.addWidget(self.custom)
        actions = QHBoxLayout()
        actions.addStretch()
        cancel = PushButton("取消")
        cancel.clicked.connect(self.reject)
        ok = PrimaryPushButton("保存")
        ok.clicked.connect(self.accept)
        actions.addWidget(cancel)
        actions.addWidget(ok)
        box.addLayout(actions)

    def values(self):
        result = [self.list.item(i).text() for i in range(self.list.count())
                  if self.list.item(i).checkState() == Qt.Checked]
        result += [line.strip() for line in self.custom.toPlainText().splitlines() if line.strip()]
        return list(dict.fromkeys(result))


class PauseDialog(QDialog):
    """暂停时填原因和自动恢复时间（引擎 API 支持 reason / until）。"""

    def __init__(self, parent, name, resume=False):
        super().__init__(parent)
        self.setWindowTitle(("恢复" if resume else "暂停") + "规则 · " + name)
        self.resume = resume
        box = QVBoxLayout(self)
        if not resume:
            form = QFormLayout()
            self.reason = QLineEdit()
            self.reason.setPlaceholderText("为什么停，例：下游在修")
            form.addRow("原因", self.reason)
            self.use_until = QCheckBox("到这个时间自动恢复")
            self.until = QDateTimeEdit(QDateTime.currentDateTime().addSecs(3600))
            self.until.setDisplayFormat("yyyy-MM-dd HH:mm")
            self.until.setCalendarPopup(True)
            self.until.setEnabled(False)
            self.use_until.stateChanged.connect(lambda s: self.until.setEnabled(bool(s)))
            form.addRow("自动恢复", self.use_until)
            form.addRow("时间", self.until)
            box.addLayout(form)
        else:
            box.addWidget(QLabel("恢复后，暂停期间跳过的事件不会自动补跑；需要可在命令行 replay。"))
        actions = QHBoxLayout()
        actions.addStretch()
        cancel = PushButton("取消")
        cancel.clicked.connect(self.reject)
        ok = PrimaryPushButton("确定")
        ok.clicked.connect(self.accept)
        actions.addWidget(cancel)
        actions.addWidget(ok)
        box.addLayout(actions)

    def payload(self):
        if self.resume:
            return {}
        body = {}
        if self.reason.text().strip():
            body["reason"] = self.reason.text().strip()
        if self.use_until.isChecked():
            body["until"] = self.until.dateTime().toString(Qt.ISODate)
        return body
