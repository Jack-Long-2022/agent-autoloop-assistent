# 类型化节点表单 + 连线设置 + 几个小对话框。
# 全部用原生 Qt 表单控件（theme.qss 已覆盖），按钮沿用 Fluent，避免多套控件风格打架。
import datetime
import os
import re

from PySide6.QtCore import QDateTime, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDateTimeEdit, QDialog, QFileDialog,
                               QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton,
                               QSpinBox, QStackedWidget, QTabWidget, QVBoxLayout, QWidget)
from qfluentwidgets import PrimaryPushButton, PushButton

from .. import rule_graph as rg
from .. import workspaces as ws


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


def _refill_combo(combo, items, current):
    """重填下拉但保住当前选中值（定义抽屉关掉后刷新用）。"""
    current = (current or "").strip()
    combo.blockSignals(True)
    combo.clear()
    for key, label in items:
        combo.addItem(label, key)
    if current:
        idx = combo.findData(current)
        if idx >= 0:
            combo.setCurrentIndex(idx)
        else:
            combo.addItem(current, current)
            combo.setCurrentIndex(combo.count() - 1)
    else:
        combo.setCurrentIndex(-1)
    combo.blockSignals(False)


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
    """编辑一个节点：六步导航 + 顶部身份条 + 底部 JSON 预览。

    步骤按配置顺序：触发 → 执行 → 技能 → 提示词 → 事件输出 → 通知。
    Agent 为 command 时隐藏技能/提示词；命令里含 {prompt} 的 command 保留提示词。
    """

    STEPS = (
        ("trigger", "① 触发条件"),
        ("execute", "② 执行配置"),
        ("skill", "③ 技能"),
        ("prompt", "④ 提示词"),
        ("output", "⑤ 事件输出"),
        ("notify", "⑥ 通知"),
    )

    def __init__(self, parent, node, data, skills=None, is_new=False,
                 state=None, master=None, on_global_change=None):
        super().__init__(parent)
        self.node = node
        self.data = data
        self.is_new = is_new
        self._loading = True
        self.state = state or ws.empty_state()
        self.master = master or data
        self._globals = on_global_change
        self._show_skill = True
        self._show_prompt = True
        self._show_output = True
        # 用户点「清理隐藏字段」时记在这里，不直接改 self.node：
        # 否则在弹窗里清理后点「取消」，画布上的原节点也会被污染。
        self._cleared = set()
        self.setWindowTitle(("新建节点 · " if is_new else "编辑节点 · ") + node["name"])
        self.resize(820, 700)
        self.setMinimumWidth(720)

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

        # 先把六页都造出来，控件属性齐全后底部预览才能实时刷新。
        self.pages = {
            "trigger": self._page_trigger(),
            "execute": self._page_execute(),
            "skill": self._page_skill(),
            "prompt": self._page_prompt(),
            "output": self._page_output(),
            "notify": self._page_notify(),
        }

        outer = QVBoxLayout(self)
        outer.addLayout(self._identity_bar())
        outer.addWidget(self._orphan_bar())

        main = QHBoxLayout()
        self.step_list = QListWidget()
        self.step_list.setFixedWidth(180)
        self.stack = QStackedWidget()
        for index, (key, label) in enumerate(self.STEPS):
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, index)
            item.setData(Qt.UserRole + 1, key)
            self.step_list.addItem(item)
            self.stack.addWidget(self.pages[key])
        self.step_list.currentRowChanged.connect(self._on_step_changed)
        main.addWidget(self.step_list)
        main.addWidget(self.stack, 1)
        outer.addLayout(main, 1)

        preview_label = QLabel("本节点 JSON 预览 · 随表单实时更新")
        preview_label.setProperty("role", "section")
        outer.addWidget(preview_label)
        self.raw_preview = QPlainTextEdit()
        self.raw_preview.setReadOnly(True)
        self.raw_preview.setProperty("role", "mono")
        self.raw_preview.setFixedHeight(118)
        outer.addWidget(self.raw_preview)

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

        self.step_list.setCurrentRow(0)
        self._loading = False
        self._refresh_visibility()
        self._refresh_raw()

    # —— 顶部身份条 ——
    def _identity_bar(self):
        bar = QHBoxLayout()
        bar.addWidget(QLabel("规则名 *"))
        self.name_edit = QLineEdit(self.node["name"])
        bar.addWidget(self.name_edit, 1)
        self.trigger_badge = QLabel("")
        self.trigger_badge.setProperty("role", "secondary")
        self.agent_badge = QLabel("")
        self.agent_badge.setProperty("role", "secondary")
        bar.addWidget(self.trigger_badge)
        bar.addWidget(self.agent_badge)

        self.kind_combo = QComboBox()
        for kind, info in rg.KINDS.items():
            index = self.kind_combo.count()
            self.kind_combo.addItem(info["label"], kind)
            self.kind_combo.setItemData(index, info["hint"], Qt.ToolTipRole)
        self.kind_combo.setCurrentIndex(max(0, self.kind_combo.findData(self._current_kind())))
        apply = PushButton("套用模板")
        apply.setToolTip("按协议类型一次性填好触发条件和 emits；规则名 / Agent / 提示词保留")
        apply.clicked.connect(self._apply_template)
        bar.addWidget(self.kind_combo)
        bar.addWidget(apply)
        return bar

    def _current_kind(self):
        if self.node.get("is_elsewhere"):
            return "elsewhere"
        if self.node.get("emits"):
            return "collector"
        return self.node.get("trigger", "event")

    def _apply_template(self):
        """模板是宏，不是字段：必须点按钮才覆盖 when / emits。"""
        kind = self.kind_combo.currentData()
        if not kind:
            return
        answer = QMessageBox.question(
            self, "套用协议模板",
            f"套用「{rg.KINDS[kind]['label']}」会重置触发条件和 emits；"
            "规则名 / Agent / 提示词 / 技能保留。继续？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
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
        self.status.setText(f"已套用「{rg.KINDS[kind]['label']}」模板：触发条件和 emits 已重置。"
                            "不想要就点取消。")
        self._refresh_visibility()
        self._refresh_raw()

    def _on_kind_changed(self, _index):
        """旧调用点兼容；模板现在必须显式套用，不再随下拉切换。"""
        self._apply_template()

    # —— 孤立字段警告 ——
    def _orphan_bar(self):
        bar = QWidget()
        self.orphan_box = bar
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 0, 0, 0)
        self.orphan_label = QLabel("")
        self.orphan_label.setProperty("role", "bad")
        self.orphan_label.setWordWrap(True)
        row.addWidget(self.orphan_label, 1)
        clean = PushButton("清理这些字段")
        clean.setToolTip("只影响本次保存；取消弹窗不会改动画布上的原节点")
        clean.clicked.connect(self._clear_orphans)
        self.orphan_clean = clean
        row.addWidget(clean)
        bar.setVisible(False)
        return bar

    def _orphan_values(self):
        """隐藏但仍有值的字段 → (key, 名字, 原因)。值取当前控件，含本次编辑。"""
        found = []
        if not self._show_skill:
            value = _selected_key(self.skill_combo)
            if value:
                found.append(("skill", "技能", "固定脚本不使用技能"))
        if not self._show_prompt:
            value = self.prompt_edit.toPlainText().strip()
            if value:
                found.append(("prompt", "提示词", "命令里没有 {prompt}，提示词不会传给脚本"))
        if not self._show_output:
            src = _selected_key(self.emit_source_combo)
            types = [t.strip() for t in self.emit_types_edit.text().split(",") if t.strip()]
            if src or types:
                found.append(("emits", "发出事件", "外部任务不发出事件"))
        return [item for item in found if item[0] not in self._cleared]

    def _refresh_orphans(self):
        orphans = self._orphan_values()
        self.orphan_box.setVisible(bool(orphans))
        if not orphans:
            self.orphan_label.setText("")
            return
        names = "、".join(item[1] for item in orphans)
        reasons = "；".join(item[2] for item in orphans)
        self.orphan_label.setText(f"⚠ 孤立字段：{names} 当前配置用不上，但原值仍会写进 JSON。"
                                  f"原因：{reasons}。")

    def _clear_orphans(self):
        orphans = self._orphan_values()
        if not orphans:
            return
        names = "、".join(item[1] for item in orphans)
        answer = QMessageBox.question(
            self, "清理孤立字段",
            f"从这条规则里移除：{names}？\n只影响本次保存，不会立刻改动画布上的节点；"
            "取消弹窗则什么都不改。继续？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        self._cleared.update(item[0] for item in orphans)
        self.status.setText(f"已标记移除：{names}（保存后生效；切回可编辑类型还能重新填）。")
        self._refresh_orphans()
        self._refresh_raw()

    # —— 步 1：触发条件 ——
    def _page_trigger(self):
        page = QWidget()
        box = QVBoxLayout(page)
        top = QFormLayout()
        self.trigger_combo = QComboBox()
        self.trigger_combo.addItem("⏱ 定时（cron）", "cron")
        self.trigger_combo.addItem("⚡ 事件（source + types）", "event")
        self.trigger_combo.addItem("↗ 外部任务（elsewhere）", "elsewhere")
        self.trigger_combo.setCurrentIndex(max(0, self.trigger_combo.findData(self.node.get("trigger", "event"))))
        self.trigger_combo.currentIndexChanged.connect(lambda _: (self._refresh_visibility(), self._refresh_raw()))
        top.addRow("怎么触发", self.trigger_combo)
        box.addLayout(top)

        self.cron_group = QWidget()
        form = QFormLayout(self.cron_group)
        self.cron_edit = QLineEdit((self.node.get("when") or {}).get("cron", ""))
        self.cron_edit.textChanged.connect(self._check_cron)
        form.addRow("cron 表达式", self.cron_edit)
        self.cron_status = QLabel("5 段：分 时 日 月 周，例 0 8 * * * / */5 * * * *")
        self.cron_status.setProperty("role", "secondary")
        form.addRow("", self.cron_status)
        box.addWidget(self.cron_group)

        self.event_group = QWidget()
        form = QFormLayout(self.event_group)
        self.source_combo = _combo(self._source_items, (self.node.get("when") or {}).get("source", ""))
        source_row = QHBoxLayout()
        source_row.addWidget(self.source_combo, 1)
        add_source = PushButton("＋Source")
        add_source.clicked.connect(lambda: self._open_definitions("sources"))
        source_row.addWidget(add_source)
        form.addRow("事件来源 source", source_row)
        self.types_edit = QLineEdit(", ".join(rg._types((self.node.get("when") or {}).get("types"))))
        self.types_edit.setPlaceholderText("dev.*, pr.opened（逗号分隔，支持 * 通配）")
        types_row = QHBoxLayout()
        types_row.addWidget(self.types_edit, 1)
        find_event = PushButton("查事件目录")
        find_event.clicked.connect(lambda: self._open_definitions("events"))
        types_row.addWidget(find_event)
        form.addRow("事件类型 types", types_row)
        type_hint = QLabel("上游节点 emits 里写的类型能对上，画布上就会连出一条线。")
        type_hint.setProperty("role", "secondary")
        form.addRow("", type_hint)
        box.addWidget(self.event_group)
        box.addStretch(1)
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

    # —— 步 2：执行配置 ——
    def _page_execute(self):
        page = QWidget()
        box = QVBoxLayout(page)
        form = QFormLayout()
        agent_row = QHBoxLayout()
        self.agent_combo = _combo(self._agent_items, self.node.get("to", ""))
        self.agent_combo.currentTextChanged.connect(lambda _: (self._refresh_visibility(), self._refresh_raw()))
        agent_row.addWidget(self.agent_combo, 1)
        add_agent = PushButton("＋Agent")
        add_agent.clicked.connect(lambda: self._open_definitions("agents"))
        agent_row.addWidget(add_agent)
        form.addRow("交给 Agent *", agent_row)
        agent_hint = QLabel("下拉里是 rules.json 的 agents；类型决定下面有没有技能 / 提示词。")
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
        box.addLayout(form)

        self.advanced_toggle = PushButton("并发与分组（展开）")
        self.advanced_toggle.setCheckable(True)
        self.advanced_box = QWidget()
        advanced = QFormLayout(self.advanced_box)
        self.group_edit = QLineEdit(self.node.get("group", "") or "")
        self.group_edit.setPlaceholderText("同组名共享并发额度，如 dev-pipeline")
        advanced.addRow("组 group", self.group_edit)
        self.parallel_spin = QSpinBox()
        self.parallel_spin.setRange(0, 20)
        self.parallel_spin.setValue(int(self.node.get("parallel") or 0))
        self.parallel_spin.setToolTip("按事件 subject 分事项并行；0 表示不写这个字段")
        advanced.addRow("并行 parallel", self.parallel_spin)
        self.max_spin = QSpinBox()
        self.max_spin.setRange(0, 20)
        self.max_spin.setValue(int(self.node.get("maxActive") or 0))
        self.max_spin.setToolTip("同组同时最多几轮在跑；0 表示不写")
        advanced.addRow("同时在跑上限 maxActive", self.max_spin)
        hint = QLabel("parallel / maxActive 要配合 group 才有意义；画布节点上会显示这些徽标。")
        hint.setProperty("role", "secondary")
        hint.setWordWrap(True)
        advanced.addRow("", hint)
        self.advanced_box.setVisible(False)
        self.advanced_toggle.toggled.connect(self._on_advanced_toggled)
        box.addWidget(self.advanced_toggle)
        box.addWidget(self.advanced_box)
        box.addStretch(1)
        return page

    def _on_advanced_toggled(self, on):
        self.advanced_box.setVisible(on)
        self.advanced_toggle.setText("并发与分组（收起）" if on else "并发与分组（展开）")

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

    # —— 步 3：技能 ——
    def _page_skill(self):
        page = QWidget()
        box = QVBoxLayout(page)
        form = QFormLayout()
        self.skill_combo = _combo([(s, s) for s in self._skills], self.node.get("skill", ""))
        self.skill_combo.currentTextChanged.connect(lambda _: self._refresh_raw())
        form.addRow("技能", self.skill_combo)
        hint = QLabel("从本机技能目录扫出来的；也可以直接手打。提示词里要用到技能时，两边一起配。")
        hint.setProperty("role", "secondary")
        hint.setWordWrap(True)
        form.addRow("", hint)
        box.addLayout(form)
        row = QHBoxLayout()
        open_dir = PushButton("打开技能目录")
        open_dir.clicked.connect(self._open_skill_dir)
        go_prompt = PushButton("去提示词页 →")
        go_prompt.clicked.connect(lambda: self._goto("prompt"))
        row.addWidget(open_dir)
        row.addWidget(go_prompt)
        row.addStretch(1)
        box.addLayout(row)
        box.addStretch(1)
        return page

    def _open_skill_dir(self):
        home = os.path.expanduser("~")
        dirs = [os.path.join(home, ".workbuddy", "skills"),
                os.path.join(home, ".claude", "skills"),
                os.path.join(home, ".codebuddy", "skills"),
                os.path.join(home, ".agent-autoloop", "skills")]
        for path in dirs:
            if os.path.isdir(path):
                QDesktopServices.openUrl(QUrl.fromLocalFile(path))
                return
        QMessageBox.information(self, "技能目录", "本机没找到常见技能目录，技能名可以直接手打。")

    # —— 步 4：提示词 ——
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
        go_skill = PushButton("← 去技能页")
        go_skill.clicked.connect(lambda: self._goto("skill"))
        box.addWidget(go_skill)
        return page

    def _insert_snippet(self):
        text = self.snippet_combo.currentData()
        if text:
            cursor = self.prompt_edit.textCursor()
            if self.prompt_edit.toPlainText() and not self.prompt_edit.toPlainText().endswith("\n"):
                cursor.insertText("\n")
            cursor.insertText(text)
            self.prompt_edit.setTextCursor(cursor)

    # —— 步 5：事件输出 ——
    def _page_output(self):
        page = QWidget()
        box = QVBoxLayout(page)
        form = QFormLayout()
        emits = self.node.get("emits") or {}
        self.emits_check = QCheckBox("这条规则跑完会发出事件，放行下游")
        self.emits_check.setChecked(bool(emits))
        self.emits_check.stateChanged.connect(lambda _: (self._refresh_visibility(), self._refresh_raw()))
        form.addRow("发事件", self.emits_check)

        self.emit_source_combo = _combo(self._source_items, emits.get("source", ""))
        source_row = QHBoxLayout()
        source_row.addWidget(self.emit_source_combo, 1)
        add_source = PushButton("＋Source")
        add_source.clicked.connect(lambda: self._open_definitions("sources"))
        source_row.addWidget(add_source)
        form.addRow("发出 source", source_row)

        self.emit_types_edit = QLineEdit(", ".join(rg._types(emits.get("types"))))
        self.emit_types_edit.setPlaceholderText("dev.setupped")
        self.emit_types_edit.textChanged.connect(self._refresh_raw)
        types_row = QHBoxLayout()
        types_row.addWidget(self.emit_types_edit, 1)
        find_event = PushButton("查事件目录")
        find_event.clicked.connect(lambda: self._open_definitions("events"))
        types_row.addWidget(find_event)
        form.addRow("发出 types", types_row)

        self.downstream_label = QLabel("")
        self.downstream_label.setWordWrap(True)
        self.downstream_label.setProperty("role", "secondary")
        form.addRow("下游会接到", self.downstream_label)
        box.addLayout(form)
        box.addStretch(1)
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

    # —— 步 6：通知 ——
    def _page_notify(self):
        page = QWidget()
        box = QVBoxLayout(page)
        form = QFormLayout()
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
        box.addLayout(form)
        row = QHBoxLayout()
        add_channel = PushButton("＋Channel")
        add_channel.clicked.connect(lambda: self._open_definitions("channels"))
        edit_ask = PushButton("设置 askFirst")
        edit_ask.setToolTip("askFirst 是全局配置，不属于单个节点")
        edit_ask.clicked.connect(self._edit_askfirst)
        row.addWidget(add_channel)
        row.addWidget(edit_ask)
        row.addStretch(1)
        box.addLayout(row)
        box.addStretch(1)
        return page

    # —— 可见性、步骤状态与关联入口 ——
    def _on_step_changed(self, row):
        if row < 0:
            return
        self.stack.setCurrentIndex(int(self.step_list.item(row).data(Qt.UserRole)))

    def _goto(self, key):
        for row in range(self.step_list.count()):
            item = self.step_list.item(row)
            if item.data(Qt.UserRole + 1) == key and not self.step_list.isRowHidden(row):
                self.step_list.setCurrentRow(row)
                return

    def _agent_definition(self):
        agent_id = _selected_key(self.agent_combo)
        value = (self.data.get("agents") or {}).get(agent_id)
        return (agent_id, value if isinstance(value, dict) else {})

    def _refresh_visibility(self):
        if self._loading:
            return
        _, agent = self._agent_definition()
        use = str(agent.get("use") or "")
        if use == "command":
            command = agent.get("command") or []
            if isinstance(command, str):
                command = [command]
            takes_prompt = any("{prompt}" in str(part) for part in command)
            self._show_skill = False
            self._show_prompt = takes_prompt
        else:
            self._show_skill = True
            self._show_prompt = True

        trigger = self.trigger_combo.currentData()
        self.cron_group.setVisible(trigger == "cron")
        self.event_group.setVisible(trigger == "event")
        self._show_output = trigger != "elsewhere"

        # 字段重新可见就等于撤销了之前的清理：控件里还留着原值，照常写回。
        for key, shown in (("skill", self._show_skill), ("prompt", self._show_prompt),
                           ("emits", self._show_output)):
            if shown:
                self._cleared.discard(key)

        visible = {"trigger": True, "execute": True, "skill": self._show_skill,
                   "prompt": self._show_prompt, "output": self._show_output, "notify": True}
        for row, (key, _) in enumerate(self.STEPS):
            self.step_list.setRowHidden(row, not visible[key])
        current = self.step_list.currentRow()
        if current >= 0 and self.step_list.isRowHidden(current):
            first = next((i for i in range(self.step_list.count())
                          if not self.step_list.isRowHidden(i)), 0)
            self.step_list.setCurrentRow(first)
        self._refresh_step_labels()
        self._refresh_badges()
        self._refresh_orphans()

    def _refresh_step_labels(self):
        checked_channels = any(self.channels_list.item(i).checkState() == Qt.Checked
                               for i in range(self.channels_list.count()))
        marks = {
            "trigger": bool(self.trigger_combo.currentData()),
            "execute": bool(_selected_key(self.agent_combo)),
            "skill": bool(_selected_key(self.skill_combo)),
            "prompt": bool(self.prompt_edit.toPlainText().strip()),
            "output": bool(self.emits_check.isChecked() and
                           [t.strip() for t in self.emit_types_edit.text().split(",") if t.strip()]),
            "notify": bool(self.tell_combo.currentData() or checked_channels),
        }
        for row, (key, label) in enumerate(self.STEPS):
            if self.step_list.isRowHidden(row):
                text = f"{label} · 不适用"
            else:
                text = f"{label}  {'✓' if marks[key] else '·'}"
            if self.step_list.item(row).text() != text:
                self.step_list.item(row).setText(text)

    def _refresh_badges(self):
        trigger = self.trigger_combo.currentData()
        self.trigger_badge.setText({"cron": "⏱ 定时", "event": "⚡ 事件",
                                    "elsewhere": "↗ 外部任务"}.get(trigger, ""))
        _, agent = self._agent_definition()
        use = str(agent.get("use") or "")
        if use:
            suffix = " · 固定脚本" if use == "command" else ""
            self.agent_badge.setText(f"Agent: {use}{suffix}")
        else:
            self.agent_badge.setText("Agent: 未选")

    def _rebuild_definition_controls(self):
        master = self.master or self.data
        agents = [(k, f"{k} — {(v.get('name') if isinstance(v, dict) else '') or ''}")
                  for k, v in ws.definition_items(master, self.state, "agents")]
        sources = [(k, f"{k} — {(v.get('name') if isinstance(v, dict) else '') or ''}")
                   for k, v in ws.definition_items(master, self.state, "sources")]
        channels = [(k, f"{k} — {(v.get('name') if isinstance(v, dict) else '') or ''}")
                    for k, v in ws.definition_items(master, self.state, "channels")]
        current_agent = _selected_key(self.agent_combo)
        current_source = _selected_key(self.source_combo)
        current_emit = _selected_key(self.emit_source_combo)
        _refill_combo(self.agent_combo, agents, current_agent)
        _refill_combo(self.source_combo, sources, current_source)
        _refill_combo(self.emit_source_combo, sources, current_emit)
        self._agent_items, self._source_items, self._channel_items = agents, sources, channels

        checked = {self.channels_list.item(i).data(Qt.UserRole)
                   for i in range(self.channels_list.count())
                   if self.channels_list.item(i).checkState() == Qt.Checked}
        self.channels_list.blockSignals(True)
        self.channels_list.clear()
        for key, label in channels:
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, key)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if key in checked else Qt.Unchecked)
            self.channels_list.addItem(item)
        self.channels_list.blockSignals(False)

    def _open_definitions(self, kind):
        from .definitions import DefinitionDrawer  # 局部 import，避开 PathField 的循环依赖
        drawer = DefinitionDrawer(self, self.master or self.data, self.state)
        if not drawer.exec():
            return
        self.state = drawer.values()
        if self._globals:
            self._globals("definitions", self.state)
        self._rebuild_definition_controls()
        chosen = drawer.chosen
        if not chosen:
            self._refresh_visibility()
            self._refresh_raw()
            return
        key, chosen_kind = chosen.get("id", ""), chosen.get("kind", "")
        if chosen_kind == "agents":
            index = self.agent_combo.findData(key)
            if index >= 0:
                self.agent_combo.setCurrentIndex(index)
            else:
                self.agent_combo.setEditText(key)
        elif chosen_kind == "channels":
            for i in range(self.channels_list.count()):
                if self.channels_list.item(i).data(Qt.UserRole) == key:
                    self.channels_list.item(i).setCheckState(Qt.Checked)
        elif chosen_kind == "sources":
            self.source_combo.setEditText(key)
            self.emit_source_combo.setEditText(key)
        elif chosen_kind == "events":
            source, event_type = (chosen.get("item") or {}).get("source", ""), \
                                (chosen.get("item") or {}).get("type", "")
            self.source_combo.setEditText(source)
            self.types_edit.setText(event_type)
            self.emit_source_combo.setEditText(source)
            self.emit_types_edit.setText(event_type)
            self.emits_check.setChecked(True)
        self._refresh_visibility()
        self._refresh_raw()

    def _edit_askfirst(self):
        current = self.data.get("askFirst") or []
        dialog = AskFirstDialog(self, current)
        if not dialog.exec():
            return
        values = dialog.values()
        self.data["askFirst"] = values
        if self._globals:
            self._globals("askFirst", values)
        self.status.setText(f"askFirst 已改成 {len(values)} 条（全局配置，随规则页保存）。")

    # —— 汇总 ——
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
            self.tell_hint.setText(rg.TELL_VALUES.get(self.tell_combo.currentData(), ""))
        self._refresh_visibility()

    def result_node(self):
        node = dict(self.node)
        node["name"] = self.name_edit.text().strip()
        node["to"] = _selected_key(self.agent_combo)
        node["cwd"] = self.cwd_edit.text().strip()
        # 隐藏的页不写回：原值原样带走，避免保存时静默清空。
        if self._show_skill:
            node["skill"] = _selected_key(self.skill_combo)
        if self._show_prompt:
            node["prompt"] = self.prompt_edit.toPlainText()
        # 显式清理的孤立字段才真的移除（只改副本，self.node 不动）。
        for key in self._cleared:
            node.pop(key, None)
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
        if self._show_output:
            if self.emits_check.isChecked():
                node["emits"] = {"source": _selected_key(self.emit_source_combo),
                                 "types": [t.strip() for t in self.emit_types_edit.text().split(",") if t.strip()]}
            else:
                node["emits"] = None
        node["tell"] = self.tell_combo.currentData() or ""
        node["channels"] = [self.channels_list.item(i).data(Qt.UserRole)
                            for i in range(self.channels_list.count())
                            if self.channels_list.item(i).checkState() == Qt.Checked]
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
        if node.get("emits") and not node["emits"].get("types"):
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
