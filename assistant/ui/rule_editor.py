# 规则编辑器：画布（默认）/ 源码 / 导入 三种模式，一个入口。
# 画布改的是同一份 rules.json，坐标单独存 sidecar；保存前 diff，保存后可一键重启生效。
import copy
import datetime
import json
import math
import os
import re
import shutil
import unicodedata

from PySide6.QtCore import QDateTime, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QPainter, QSyntaxHighlighter, QTextCharFormat,
                           QTextCursor, QTextFormat)
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QComboBox, QDialog, QFileDialog, QFrame,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
                               QScrollArea, QSplitter, QStackedWidget, QTableWidget, QTableWidgetItem, QTextEdit,
                               QVBoxLayout, QWidget, QDateTimeEdit, QSpinBox)
from qfluentwidgets import (FluentIcon, LineEdit, Pivot, PrimaryPushButton, PushButton,
                            TogglePushButton)

from .. import env, installer, jsonio, rule_graph as rg
from ..palette import color as pc
from .. import workspaces as ws
from . import rule_forms
from .definitions import DefinitionDrawer
from .rule_canvas import NODE_H, NODE_W, NodePalette, RuleCanvas
from .rule_config import RuleConfigPage
from .rule_wizard import RuleWizard

MODE_KEYS = ("canvas", "source", "import")
MODE_LABELS = {"canvas": "画布", "source": "源码", "import": "导入 / 调试"}


def _display_width(text: str) -> int:
    """全角字符算两格，用来估算 QLabel 折行后的行数。"""
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
               for ch in text)


class JsonHighlighter(QSyntaxHighlighter):
    def __init__(self, document):
        super().__init__(document)
        self.key_fmt = QTextCharFormat()
        self.key_fmt.setForeground(pc("source.key"))
        self.key_fmt.setFontWeight(QFont.Bold)
        self.str_fmt = QTextCharFormat()
        self.str_fmt.setForeground(pc("source.string"))
        self.num_fmt = QTextCharFormat()
        self.num_fmt.setForeground(pc("source.number"))
        self.lit_fmt = QTextCharFormat()
        self.lit_fmt.setForeground(pc("source.literal"))

    def highlightBlock(self, text):
        for match in re.finditer(r'"(?:[^"\\]|\\.)*"', text):
            tail = text[match.end():].lstrip()
            fmt = self.key_fmt if tail.startswith(":") else self.str_fmt
            self.setFormat(match.start(), match.end() - match.start(), fmt)
        for match in re.finditer(r"\b-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b", text):
            self.setFormat(match.start(), match.end() - match.start(), self.num_fmt)
        for match in re.finditer(r"\b(?:true|false|null)\b", text):
            self.setFormat(match.start(), match.end() - match.start(), self.lit_fmt)


class _LineNumbers(QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(event.rect(), pc("source.gutter.bg"))
        block = self.editor.firstVisibleBlock()
        number = block.blockNumber()
        top = int(self.editor.blockBoundingGeometry(block).translated(self.editor.contentOffset()).top())
        bottom = top + int(self.editor.blockBoundingRect(block).height())
        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                painter.setPen(pc("source.gutter.text"))
                painter.drawText(0, top, self.width() - 8, self.editor.fontMetrics().height(),
                                 Qt.AlignRight, str(number + 1))
            block = block.next()
            top = bottom
            bottom = top + int(self.editor.blockBoundingRect(block).height())
            number += 1
        painter.end()


class JsonSourceEditor(QPlainTextEdit):
    """带行号、JSON 着色、错误行高亮的源码模式编辑器。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setProperty("role", "mono")
        self.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.numbers = _LineNumbers(self)
        self.blockCountChanged.connect(self._update_margin)
        self.updateRequest.connect(self._update_numbers)
        self.cursorPositionChanged.connect(self._highlight_current_line)
        self._update_margin()
        JsonHighlighter(self.document())
        self._error_line = None

    def _update_margin(self, _count=None):
        self.setViewportMargins(self._numbers_width(), 0, 0, 0)

    def _numbers_width(self):
        digits = max(2, len(str(max(1, self.blockCount()))))
        return 12 + self.fontMetrics().horizontalAdvance("9") * digits

    def _update_numbers(self, rect, _dy=0):
        if _dy:
            self.numbers.scroll(0, _dy)
        else:
            self.numbers.update(0, rect.y(), self.numbers.width(), rect.height())
        self._update_margin()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        cr = self.contentsRect()
        self.numbers.setGeometry(cr.left(), cr.top(), self._numbers_width(), cr.height())

    def _highlight_current_line(self):
        selection = QTextEdit.ExtraSelection()
        selection.format.setBackground(pc("source.current.line"))
        selection.format.setProperty(QTextFormat.FullWidthSelection, True)
        selection.cursor = self.textCursor()
        selection.cursor.clearSelection()
        self.setExtraSelections([selection] + self._error_selections())

    def _error_selections(self):
        if not self._error_line:
            return []
        block = self.document().findBlockByLineNumber(max(0, self._error_line - 1))
        if not block.isValid():
            return []
        selection = QTextEdit.ExtraSelection()
        selection.format.setBackground(pc("source.error.line"))
        selection.format.setProperty(QTextFormat.FullWidthSelection, True)
        selection.cursor = QTextCursor(block)
        selection.cursor.select(QTextCursor.LineUnderCursor)
        return [selection]

    def mark_error(self, line_no):
        self._error_line = line_no
        self._highlight_current_line()
        if line_no:
            block = self.document().findBlockByLineNumber(max(0, line_no - 1))
            cursor = QTextCursor(block)
            self.setTextCursor(cursor)
            self.centerCursor()


class DiffDialog(QDialog):
    def __init__(self, parent, changes):
        super().__init__(parent)
        self.setWindowTitle(f"保存前确认 · {len(changes)} 处改动")
        self.resize(660, 420)
        box = QVBoxLayout(self)
        box.addWidget(QLabel("下面这些会写进 rules.json；备份会自动留一份。"))
        editor = QPlainTextEdit()
        editor.setReadOnly(True)
        editor.setPlainText("\n".join(changes) or "（没有改动）")
        editor.setProperty("role", "mono")
        box.addWidget(editor, 1)
        actions = QHBoxLayout()
        actions.addStretch()
        cancel = PushButton("再改改")
        cancel.clicked.connect(self.reject)
        ok = PrimaryPushButton("确认保存")
        ok.clicked.connect(self.accept)
        actions.addWidget(cancel)
        actions.addWidget(ok)
        box.addLayout(actions)


class MergeDialog(QDialog):
    """合并前把冲突、路径错误和 diff 摆在同一屏，让用户逐条拍板。"""

    def __init__(self, parent, report, changes, path_issues):
        super().__init__(parent)
        self.setWindowTitle(f"合并到总规则 · {len(report.get('conflicts', []))} 处冲突")
        self.resize(980, 600)
        box = QVBoxLayout(self)
        box.addWidget(QLabel(
            "规则按【名称】匹配，定义按【id】匹配；同名不会静默覆盖，逐条选好再合并。\n"
            "规则不同名 → 追加（不管是否同一个 group）；"
            "skip=跳过、overwrite=覆盖、rename=改名后追加、delete=从总规则删除。"))
        self.table = QTableWidget()
        self.table.setColumnCount(4)
        self.table.setHorizontalHeaderLabels(
            ["类型", "键", "关键差异（总规则 → 草稿）", "怎么处理"])
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 70)
        self.table.setColumnWidth(1, 130)
        self.table.setColumnWidth(3, 96)
        self.table.verticalHeader().setVisible(False)
        conflicts = report.get("conflicts", [])
        self.table.setRowCount(len(conflicts))
        self.combos = []
        for row, conflict in enumerate(conflicts):
            self.table.setItem(row, 0, QTableWidgetItem(str(conflict.get("kind"))))
            self.table.setItem(row, 1, QTableWidgetItem(str(conflict.get("key"))))
            diffs = conflict.get("diff") or []
            text = ws.format_conflict_diff(diffs)
            label = QLabel(text)
            label.setWordWrap(True)
            label.setContentsMargins(6, 4, 6, 4)
            label.setProperty("role", "mono")
            label.setToolTip(text)
            if not diffs:
                label.setEnabled(False)
            self.table.setCellWidget(row, 2, label)
            # QLabel 会自动折行，行高按「全角算 2 格」估算，避免长提示词被压扁
            width = max(self.table.columnWidth(2),
                        self.width() - 70 - 130 - 96 - 40)
            per_line = max(12, max(1, width - 16) // 9)
            lines = sum(max(1, math.ceil(_display_width(part) / per_line))
                        for part in text.splitlines())
            self.table.setRowHeight(row, max(46, 19 * lines + 12))
            combo = QComboBox()
            options = ["skip", "overwrite", "rename"]
            if conflict.get("kind") in ("sources", "agents", "channels"):
                options.append("delete")
            combo.addItems(options)
            combo.setCurrentText(str(conflict.get("choice") or "skip"))
            self.table.setCellWidget(row, 3, combo)
            self.combos.append((conflict, combo))
        box.addWidget(self.table, 1)
        if path_issues:
            bad = "\n".join(f"· {p['where']}：{p['value']}" for p in path_issues if not p["exists"])
            box.addWidget(QLabel(f"⚠ 这些路径本机找不到，合并后要确认：\n{bad}"))
        detail = QPlainTextEdit()
        detail.setReadOnly(True)
        detail.setProperty("role", "mono")
        detail.setPlainText("\n".join(changes) or "（规则没有变化，只合并定义）")
        box.addWidget(detail, 1)
        actions = QHBoxLayout()
        actions.addStretch()
        cancel = PushButton("再改改")
        cancel.clicked.connect(self.reject)
        ok = PrimaryPushButton("确认合并")
        ok.clicked.connect(self.accept)
        actions.addWidget(cancel)
        actions.addWidget(ok)
        box.addLayout(actions)

    def choices(self):
        result = {}
        for conflict, combo in self.combos:
            result[ws.conflict_choice_key(conflict)] = combo.currentText()
        return result


class HistoryDialog(QDialog):
    def __init__(self, parent, rules_path):
        super().__init__(parent)
        self.rules_path = rules_path
        self.setWindowTitle("rules.json 版本历史")
        self.resize(620, 380)
        box = QVBoxLayout(self)
        box.addWidget(QLabel("每次保存都会自动备份。选中一个版本可以回滚；回滚前会先备份当前内容。"))
        self.list = QListWidget()
        self.backups = rg.list_backups(rules_path)
        for item in self.backups:
            self.list.addItem(f"{item['name']}  ·  {item['mtime']}  ·  {item['rules']} 条规则")
        if not self.backups:
            self.list.addItem("（还没有备份）")
        box.addWidget(self.list, 1)
        actions = QHBoxLayout()
        self.info = QLabel("")
        actions.addWidget(self.info, 1)
        close = PushButton("关")
        close.clicked.connect(self.reject)
        rollback = PrimaryPushButton("回滚到这个版本")
        rollback.clicked.connect(self._rollback)
        actions.addWidget(close)
        actions.addWidget(rollback)
        box.addLayout(actions)
        self.chosen = None

    def _rollback(self):
        row = self.list.currentRow()
        if row < 0 or row >= len(self.backups):
            self.info.setText("先选一个版本")
            return
        self.chosen = self.backups[row]["path"]
        self.accept()


class PreviewDialog(QDialog):
    """事件链路预演 + 定时模拟：把「会跑成什么样」摆出来，不只是命中几条。"""

    def __init__(self, parent, data, source="local", types="try.*"):
        super().__init__(parent)
        self.data = data
        self.setWindowTitle("预演：这一下会跑到哪")
        self.resize(760, 520)
        box = QVBoxLayout(self)
        form = QHBoxLayout()
        form.addWidget(QLabel("source"))
        self.source = QLineEdit(source)
        form.addWidget(self.source, 1)
        form.addWidget(QLabel("types（逗号分隔）"))
        self.types = QLineEdit(types)
        form.addWidget(self.types, 2)
        box.addLayout(form)
        buttons = QHBoxLayout()
        chain = PrimaryPushButton("事件链路预演")
        chain.clicked.connect(self._chain)
        buttons.addWidget(chain)
        buttons.addWidget(QLabel("模拟时刻"))
        self.at = QDateTimeEdit(QDateTime.currentDateTime())
        self.at.setDisplayFormat("yyyy-MM-dd HH:mm")
        self.at.setCalendarPopup(True)
        buttons.addWidget(self.at)
        cron = PushButton("看哪些定时规则会触发")
        cron.clicked.connect(self._cron)
        buttons.addStretch()
        box.addLayout(buttons)
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setProperty("role", "mono")
        box.addWidget(self.output, 1)
        note = QLabel("链路预演纯本地推演，不连中台、不派活、不花钱。回环最多跟 8 跳。")
        note.setProperty("role", "secondary")
        box.addWidget(note)
        self._chain()

    def _chain(self):
        types = [t.strip() for t in self.types.text().split(",") if t.strip()]
        event = {"source": self.source.text().strip(), "types": types}
        result = rg.preview_chain(self.data, event)
        self.output.setPlainText(rg.preview_chain_text(result))

    def _cron(self):
        qdt = self.at.dateTime()
        at = datetime.datetime(qdt.date().year(), qdt.date().month(), qdt.date().day(),
                               qdt.time().hour(), qdt.time().minute())
        result = rg.preview_cron(self.data, at)
        lines = [f"模拟时刻 {result['at']}，会触发 {len(result['hits'])} 条定时规则："]
        for hit in result["hits"]:
            lines.append(f"  • {hit['name']}  ·  {hit['cron']}  →  {hit['to'] or '(没选 Agent)'}")
        if not result["hits"]:
            lines.append("  （没有）")
        self.output.setPlainText("\n".join(lines))


class RunsDialog(QDialog):
    """从节点下钻到它的最近轮次，点一行看时间线。"""

    def __init__(self, parent, window, name):
        super().__init__(parent)
        self.window = window
        self.setWindowTitle(f"最近轮次 · {name}")
        self.resize(720, 420)
        box = QVBoxLayout(self)
        self.table = QTableWidget()
        self.table.setColumnCount(6)
        self.table.setHorizontalHeaderLabels(["#", "状态", "重试", "什么时候", "结果 / 原因", "操作"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        state = getattr(window, "state", None) or {}
        runs = [r for r in (state.get("runs") or []) if r.get("rule") == name][:20]
        self.table.setRowCount(len(runs))
        self.run_ids = []
        for row, run in enumerate(runs):
            self.run_ids.append(run.get("id"))
            values = [str(run.get("id", "")), run.get("state", ""),
                      str(run.get("attempts") or 0),
                      str(run.get("finishedAt") or run.get("createdAt") or ""),
                      (run.get("error") or run.get("summary") or "")[:100]]
            for col, text in enumerate(values):
                self.table.setItem(row, col, QTableWidgetItem(text))
            btn = PushButton("看时间线")
            btn.clicked.connect(lambda _=False, rid=run.get("id"): self._why(rid))
            self.table.setCellWidget(row, 5, btn)
        box.addWidget(self.table, 1)
        if not runs:
            box.addWidget(QLabel("中台没连上，或者这条规则最近没有轮次。"))
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setFixedHeight(120)
        self.detail.setProperty("role", "mono")
        box.addWidget(self.detail)
        close = PushButton("关")
        close.clicked.connect(self.accept)
        box.addWidget(close)

    def _why(self, run_id):
        owner = (self.window.config or {}).get("owner")
        if not owner:
            self.detail.setPlainText("没有 owner 密钥，看不了时间线")
            return
        self.window.in_background(
            lambda: self.window.hub.why(owner, run_id),
            on_done=lambda facts: self.detail.setPlainText(
                "\n".join(f"{f.get('at')} · #{f.get('seq')} · {f.get('kind')} · "
                          f"{json.dumps({k: v for k, v in f.items() if k not in ('seq', 'at', 'kind', 'version')}, ensure_ascii=False)[:200]}"
                          for f in (facts if isinstance(facts, list) else [])) or "（没有事实）"))


class CanvasHost(QWidget):
    """画布占满空间；节点栏和详情栏是按需浮层，不挤压画布。"""

    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.canvas = RuleCanvas()
        layout.addWidget(self.canvas, 1)
        self.palette = None
        self.inspector = None

    def attach(self, palette, inspector):
        self.palette = palette
        self.inspector = inspector
        palette.setParent(self)
        palette.setFixedWidth(152)
        palette.hide()
        inspector.setParent(self)
        inspector.setFixedWidth(268)
        inspector.hide()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        height = self.height()
        if self.palette is not None:
            self.palette.setGeometry(0, 0, self.palette.width(), height)
        if self.inspector is not None:
            self.inspector.setGeometry(self.width() - self.inspector.width(), 0,
                                       self.inspector.width(), height)


class GroupTabBar(QWidget):
    """一排平铺的分组页签，替代原来的下拉框。

    对外保留 QComboBox 的接口（count / addItems / setCurrentText /
    currentText / setCurrentIndex / currentTextChanged），这样分页逻辑和
    既有调用不用改；区别是每项都是一个真正看得见、点得到的标签。
    """

    currentTextChanged = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        row.setAlignment(Qt.AlignLeft)
        self._buttons = []
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._group.buttonClicked.connect(self._on_clicked)

    def _on_clicked(self, button):
        self.currentTextChanged.emit(button.text())

    def addItem(self, text):
        text = str(text)
        button = TogglePushButton(text)
        button.setToolTip(text)
        button.setProperty("role", "tab")
        button.ensurePolished()
        button.setMinimumWidth(max(56, button.sizeHint().width()))
        self._group.addButton(button)
        self.layout().addWidget(button)
        self._buttons.append(button)
        return button

    def addItems(self, texts):
        for text in texts:
            self.addItem(text)

    def clear(self):
        for button in list(self._buttons):
            self._group.removeButton(button)
            self.layout().removeWidget(button)
            button.deleteLater()
        self._buttons.clear()

    def count(self):
        return len(self._buttons)

    def currentIndex(self):
        checked = self._group.checkedButton()
        return self._buttons.index(checked) if checked in self._buttons else -1

    def currentText(self):
        checked = self._group.checkedButton()
        return checked.text() if checked else ""

    def setCurrentIndex(self, index):
        if 0 <= index < len(self._buttons):
            self._buttons[index].setChecked(True)
            self.currentTextChanged.emit(self._buttons[index].text())

    def setCurrentText(self, text):
        for button in self._buttons:
            if button.text() == text:
                button.setChecked(True)
                self.currentTextChanged.emit(text)
                return


class RuleEditor(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.rules_path = env.rules_file()
        self.original = {}
        self.data = {}
        self.graph = None
        self.dirty = False
        self.pending_restart = False
        self._selected_id = None
        self._loading_source = False
        self._skills = rg.detect_skills()
        self.workspaces = ws.load()
        self.scope = "master"
        self.current_draft_id = None
        self.current_page = "全部"
        self.readonly = False

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(4)
        header = QHBoxLayout()
        title = QLabel("规则编排")
        title.setProperty("role", "section")
        header.addWidget(title)
        self.status_label = QLabel("")
        header.addWidget(self.status_label, 1)
        root.addLayout(header)

        # 第一行：模式 / 数据范围 / 组页 / 搜索 / 新建
        bar1 = QHBoxLayout()
        bar1.setSpacing(6)
        self.pivot = Pivot(self)
        for key in MODE_KEYS:
            self.pivot.addItem(key, MODE_LABELS[key])
        self.pivot.currentItemChanged.connect(self._on_mode_changed)
        bar1.addWidget(self.pivot)
        self.scope_combo = QComboBox()
        self.scope_combo.addItem("总规则（可编辑）", "master")
        self.scope_combo.addItem("工作画布（草稿）", "draft")
        self.scope_combo.currentIndexChanged.connect(self._on_scope_changed)
        bar1.addWidget(self.scope_combo)
        self.group_tabs = GroupTabBar()
        self.group_tabs.setToolTip("按 group 分页；点标签只看这一组，点「全部」看整张图")
        self.group_tabs.currentTextChanged.connect(self._on_page_changed)
        group_scroll = QScrollArea()
        group_scroll.setObjectName("ruleGroupScroll")
        group_scroll.setFrameShape(QFrame.NoFrame)
        group_scroll.setWidgetResizable(True)
        group_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        group_scroll.setFixedHeight(38)
        group_scroll.setWidget(self.group_tabs)
        bar1.addWidget(group_scroll, 1)
        self.search = LineEdit()
        self.search.setPlaceholderText("搜索规则 / Agent / 事件类型")
        self.search.setMinimumWidth(156)
        self.search.setMaximumWidth(190)
        self.search.textChanged.connect(self.canvas_filter)
        bar1.addWidget(self.search)
        self.new_button = PushButton(FluentIcon.ADD, "＋ 新建")
        self.new_button.clicked.connect(self.open_wizard)
        menu = QMenu(self.new_button)
        for kind, info in rg.KINDS.items():
            action = menu.addAction(info["label"] + " · " + info["hint"])
            action.triggered.connect(lambda _=False, k=kind: self.new_node(k))
        self.new_button.setMenu(menu)
        bar1.addWidget(self.new_button)
        self.adapt_canvas_button = PushButton(FluentIcon.FIT_PAGE, "适应画布")
        self.adapt_canvas_button.setToolTip("按触发关系整理当前页并缩放至内容可见")
        self.adapt_canvas_button.clicked.connect(self.adapt_canvas)
        bar1.addWidget(self.adapt_canvas_button)
        # 视图开关是低频动作，收进一个下拉，把宽度让给组页标签。
        self.view_menu = QMenu(self)
        self.palette_toggle = self.view_menu.addAction("节点栏")
        self.palette_toggle.setCheckable(True)
        self.palette_toggle.triggered.connect(self._toggle_palette)
        self.inspector_toggle = self.view_menu.addAction("详情")
        self.inspector_toggle.setCheckable(True)
        self.inspector_toggle.triggered.connect(self._toggle_inspector)
        self.view_menu.addAction("仅缩放", lambda: self.fit_all())
        self.view_btn = PushButton("视图 ▾")
        self.view_btn.setMenu(self.view_menu)
        self.view_btn.setToolTip("节点栏 / 详情栏 / 缩放")
        bar1.addWidget(self.view_btn)
        bar1.addStretch()
        root.addLayout(bar1)

        # 第二行：只留高频动作；草稿 / 定义 / 历史等低频动作收进「操作 ▾」，避免一上来 21 个控件。
        bar2 = QHBoxLayout()
        bar2.setSpacing(6)
        check = PushButton(FluentIcon.SEARCH, "校验")
        check.clicked.connect(self.check)
        bar2.addWidget(check)
        preview = PushButton("预演")
        preview.clicked.connect(self.open_preview)
        bar2.addWidget(preview)

        self.action_menu = QMenu(self)
        self.draft_actions = {}
        self.action_menu.addSection("草稿 / 定义")
        for label, fn in (
            ("定义抽屉", self.open_definitions),
            ("派生画布", self.derive_current_group),
            ("载入草稿文件 ▾", self._open_recent_menu),
            ("合并草稿", lambda: self.merge_current_draft(False)),
            ("合并并生效", lambda: self.merge_current_draft(True)),
        ):
            self.draft_actions[label] = self.action_menu.addAction(label, lambda f=fn: f())
        self.action_menu.addSection("其它")
        for label, fn in (
            ("askFirst", self.edit_askfirst),
            ("版本历史", self.open_history),
            ("载入样例", self.load_sample),
            ("重读", self.load),
        ):
            self.action_menu.addAction(label, lambda f=fn: f())
        self.more_btn = PushButton("操作 ▾")
        self.more_btn.setMenu(self.action_menu)
        self.more_btn.setToolTip("草稿、定义、版本历史等低频动作都在这里")
        bar2.addWidget(self.more_btn)
        bar2.addStretch()

        self.save_as_toggle = PushButton("另存")
        self.save_as_toggle.setCheckable(True)
        self.save_as_toggle.setToolTip(
            "打开后：保存会把当前规则另存到你选的新文件，不覆盖正在使用的 rules.json，"
            "也不会重启中台。适合先留一份副本再改。")
        self.save_as_toggle.toggled.connect(self._on_save_as_toggled)
        bar2.addWidget(self.save_as_toggle)
        self.save_only_btn = PushButton("仅保存")
        self.save_only_btn.clicked.connect(lambda: self.save(False))
        bar2.addWidget(self.save_only_btn)
        self.save_button = PrimaryPushButton(FluentIcon.SAVE, "保存并生效")
        self.save_button.clicked.connect(lambda: self.save(True))
        bar2.addWidget(self.save_button)
        root.addLayout(bar2)

        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)
        self.stack.addWidget(self._build_canvas_page())
        self.stack.addWidget(self._build_source_page())
        self.import_page = RuleConfigPage(window, on_imported=self.load)
        self.stack.addWidget(self.import_page)
        self.stack.currentChanged.connect(lambda index: self.adapt_canvas_button.setEnabled(index == 0))

        self.bottom_toggle = PushButton("问题 / 日志 ▾")
        self.bottom_toggle.setCheckable(True)
        self.bottom_toggle.clicked.connect(self._toggle_bottom)
        root.addWidget(self.bottom_toggle)
        self.bottom_drawer = QWidget()
        drawer_box = QVBoxLayout(self.bottom_drawer)
        drawer_box.setContentsMargins(0, 0, 0, 0)
        bottom = QSplitter(Qt.Vertical)
        self.issues = QTableWidget()
        self.issues.setColumnCount(5)
        self.issues.setHorizontalHeaderLabels(["级别", "节点", "字段", "说明", "怎么修"])
        self.issues.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.issues.horizontalHeader().setStretchLastSection(True)
        self.issues.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.issues.cellClicked.connect(self._issue_clicked)
        self.issues.setMaximumHeight(170)
        bottom.addWidget(self.issues)
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setPlaceholderText("校验结果、预演输出、保存日志都在这里")
        self.output.setProperty("role", "terminal")
        self.output.setMaximumHeight(180)
        bottom.addWidget(self.output)
        bottom.setSizes([110, 90])
        drawer_box.addWidget(bottom)
        self.bottom_drawer.setVisible(False)
        root.addWidget(self.bottom_drawer)

        self._wire_canvas()
        self.load()

    # —— 三个页面 ——
    def _build_canvas_page(self):
        page = CanvasHost()
        self.canvas = page.canvas
        self.palette = NodePalette(page)
        self.inspector = self._build_inspector()
        page.attach(self.palette, self.inspector)
        return page

    def _build_inspector(self):
        panel = QWidget()
        panel.setFixedWidth(268)
        box = QVBoxLayout(panel)
        box.addWidget(QLabel("节点详情"))
        self.insp_name = QLabel("（点画布上一个节点）")
        self.insp_name.setWordWrap(True)
        self.insp_name.setProperty("role", "section")
        box.addWidget(self.insp_name)
        self.insp_type = QLabel("")
        box.addWidget(self.insp_type)
        self.insp_json = QPlainTextEdit()
        self.insp_json.setReadOnly(True)
        self.insp_json.setProperty("role", "mono")
        box.addWidget(self.insp_json, 1)
        self.insp_issues = QLabel("")
        self.insp_issues.setWordWrap(True)
        box.addWidget(self.insp_issues)
        grid = QHBoxLayout()
        self.btn_edit = QPushButton("编辑")
        self.btn_edit.clicked.connect(lambda: self.edit_node(self._selected_id))
        self.btn_dup = QPushButton("复制")
        self.btn_dup.clicked.connect(lambda: self.node_action(self._selected_id, "duplicate"))
        self.btn_del = QPushButton("删除")
        self.btn_del.clicked.connect(lambda: self.node_action(self._selected_id, "delete"))
        for b in (self.btn_edit, self.btn_dup, self.btn_del):
            grid.addWidget(b)
        box.addLayout(grid)
        grid2 = QHBoxLayout()
        self.btn_preview = QPushButton("试跑")
        self.btn_preview.clicked.connect(lambda: self.node_action(self._selected_id, "preview"))
        self.btn_pause = QPushButton("暂停/恢复")
        self.btn_pause.clicked.connect(lambda: self.node_action(self._selected_id, "pause"))
        self.btn_runs = QPushButton("看轮次")
        self.btn_runs.clicked.connect(lambda: self.node_action(self._selected_id, "runs"))
        for b in (self.btn_preview, self.btn_pause, self.btn_runs):
            grid2.addWidget(b)
        box.addLayout(grid2)
        line = QLabel("全局配置")
        line.setProperty("role", "section")
        box.addWidget(line)
        self.global_info = QLabel("")
        self.global_info.setWordWrap(True)
        box.addWidget(self.global_info)
        return panel

    def _build_source_page(self):
        page = QWidget()
        box = QVBoxLayout(page)
        bar = QHBoxLayout()
        format_btn = PushButton("格式化")
        format_btn.clicked.connect(self.format_source)
        bar.addWidget(format_btn)
        apply_btn = PrimaryPushButton("应用到画布")
        apply_btn.clicked.connect(self.apply_source)
        bar.addWidget(apply_btn)
        bar.addStretch()
        self.source_status = QLabel("")
        bar.addWidget(self.source_status)
        box.addLayout(bar)
        self.source_editor = JsonSourceEditor()
        self.source_editor.textChanged.connect(self._source_changed)
        box.addWidget(self.source_editor, 1)
        note = QLabel("源码模式只是「查看 / 批量改」的高级入口；日常请留在画布。"
                      "改完点「应用到画布」，保存前一样会 diff + 校验。")
        note.setWordWrap(True)
        note.setProperty("role", "secondary")
        box.addWidget(note)
        return page

    # —— 信号 ——
    def _wire_canvas(self):
        scene = self.canvas.scene
        scene.nodeDropped.connect(self.on_node_dropped)
        scene.linkMade.connect(self.on_link_made)
        scene.editRequested.connect(self.edit_node)
        scene.actionRequested.connect(self.node_action)
        scene.nodeSelected.connect(self.show_inspector)
        scene.nodeMoved.connect(lambda *_: self.mark_dirty())

    # —— 画布空间与分页 ——
    def _toggle_bottom(self, checked):
        self.bottom_drawer.setVisible(bool(checked))
        self.bottom_toggle.setText("问题 / 日志 ▾" if checked else "问题 / 日志 ▸")

    def _toggle_palette(self, checked):
        self.palette.setVisible(bool(checked))

    def _toggle_inspector(self, checked):
        self.inspector.setVisible(bool(checked))

    def _active_draft(self):
        if not self.current_draft_id:
            return None
        return next((d for d in ws.active_drafts(self.workspaces)
                     if d.get("id") == self.current_draft_id), None)

    def _current_rules(self):
        return self.data.get("rules") or []

    def _refresh_pages(self):
        pages = ws.display_pages(self._current_rules())
        self.page_meta = {p["name"]: p for p in pages}
        names = ["全部"] + list(self.page_meta)
        if self.current_page not in names:
            self.current_page = names[0]
        self.group_tabs.blockSignals(True)
        self.group_tabs.clear()
        self.group_tabs.addItems(names)
        self.group_tabs.setCurrentText(self.current_page)
        self.group_tabs.blockSignals(False)

    def _on_page_changed(self, text):
        if not text or text == self.current_page:
            return
        self.current_page = text
        self._apply_view()

    def _on_scope_changed(self, _index=None):
        key = self.scope_combo.currentData()
        if key == "master":
            self.scope = "master"
            self.current_draft_id = None
            self.readonly = False
            self.current_page = "全部"
            self.load()
            self.output.setPlainText("总规则可以直接编辑：双击节点改配置，拖动改位置，连线改事件。"
                                     "保存前会校验、备份并跑引擎 check；想先留副本就打开「另存」。")
            return
        draft = self._active_draft()
        if not draft:
            self.derive_current_group()
            return
        self.scope = "draft"
        self.readonly = False
        self.data = copy.deepcopy(draft.get("data") or {})
        positions = draft.get("positions") or {}
        self.graph = rg.parse_rules(self.data, positions)
        rg.ensure_layout(self.graph, positions)
        self.current_page = "全部"
        self._selected_id = None
        self._recompute()

    def _view_graph(self):
        if self.graph is None:
            return None
        if self.current_page in ("", "全部"):
            return self.graph
        meta = getattr(self, "page_meta", {}).get(self.current_page) or {}
        visible_names = {r.get("name") for r in (meta.get("rules") or [])}
        visible = [n for n in self.graph["nodes"] if n.get("name") in visible_names]
        ids = {n["id"] for n in visible}
        view = dict(self.graph)
        view["nodes"] = visible
        view["edges"] = [e for e in self.graph["edges"]
                         if e["from"] in ids and e["to"] in ids]
        view["dangling"] = [d for d in self.graph["dangling"] if d["node"] in ids]
        view["loops"] = rg.find_cycles(visible, view["edges"])
        return view

    def _apply_view(self):
        if self.graph is None:
            return
        view = self._view_graph()
        self.canvas.scene.set_graph(view, getattr(self, "current_issues", []))
        self.canvas.scene.set_filter(self.search.text())
        self.show_inspector(self._selected_id)

    def _sync_draft(self):
        draft = self._active_draft()
        if not draft or self.graph is None:
            return
        draft["data"] = rg.build_data(self.data, self.graph)
        draft["positions"] = {n["name"]: {"x": n["x"], "y": n["y"]}
                              for n in self.graph["nodes"]}
        ws.save(self.workspaces)

    # —— 草稿 / 定义 / 向导 ——
    def derive_current_group(self):
        meta = getattr(self, "page_meta", {}).get(self.current_page) or {}
        group = meta.get("group") or ("未分组" if self.current_page in ("", "全部") else self.current_page)
        draft = ws.new_draft(self.data, group, language=(self.workspaces.get("language") or ""))
        self.workspaces.setdefault("drafts", []).append(draft)
        self.current_draft_id = draft["id"]
        self.scope = "draft"
        self.readonly = False
        self.data = copy.deepcopy(draft["data"])
        positions = {}
        self.graph = rg.parse_rules(self.data, positions)
        rg.ensure_layout(self.graph, positions)
        self.current_page = "全部"
        self._selected_id = None
        self.scope_combo.blockSignals(True)
        self.scope_combo.setCurrentIndex(1)
        self.scope_combo.blockSignals(False)
        self._sync_draft()
        self._recompute()
        self.output.setPlainText(f"已从「{group}」派生工作画布。这里随便改，合并前不碰总规则。")

    def open_definitions(self):
        dialog = DefinitionDrawer(self, self.data if self.scope == "draft" else self.original,
                                  self.workspaces)
        if not dialog.exec():
            return
        self.workspaces = dialog.values()
        ws.save(self.workspaces)
        applied = self._apply_chosen(dialog.chosen)
        self._recompute()
        if applied:
            self.mark_dirty()
            where = ("已存进工作草稿，点「合并草稿」才写总规则。" if self.scope == "draft"
                     else "还没写总规则，点「保存」才会写。")
            self.output.setPlainText(f"已把「{dialog.chosen['id']}」用到当前节点；改动{where}")
        elif dialog.chosen:
            self.output.setPlainText("定义登记了，但没选中节点，用不到；先在画布上选一个节点再点「用到」。")
        else:
            self.output.setPlainText("定义已更新。新增 / 删除先在工作草稿里，合并时才写总规则。")

    def _apply_chosen(self, chosen):
        if not chosen or self.graph is None:
            return False
        node = self._find(self._selected_id)
        if not node:
            return False
        kind, item = chosen["kind"], chosen["item"]
        if kind == "agents":
            node["to"] = chosen["id"]
        elif kind == "channels":
            channels = list(node.get("channels") or [])
            if chosen["id"] not in channels:
                channels.append(chosen["id"])
            node["channels"] = channels
        elif kind == "sources":
            if node.get("trigger") == "cron":
                node["when"] = {"source": chosen["id"], "types": ["new.*"]}
                node["trigger"] = "event"
            else:
                node.setdefault("when", {})["source"] = chosen["id"]
        elif kind == "events":
            source, _, type_name = chosen["id"].partition("|")
            if node.get("emits"):
                node["emits"] = {"source": source, "types": [type_name]}
            else:
                node["when"] = {"source": source, "types": [type_name]}
                node["trigger"] = "event"
        return True

    def open_wizard(self):
        language = (self._active_draft() or {}).get("language") or self.workspaces.get("language") or ""
        dialog = RuleWizard(self, self.data, self.workspaces,
                            group=self.current_page if self.current_page not in ("", "全部") else "未分组",
                            language=language)
        if not dialog.exec():
            return
        self.workspaces = dialog.values()
        node = dialog.result_node()
        node["id"] = f"r{len(self.graph['nodes'])}_{len(self.graph['nodes'])}"
        self.graph["nodes"].append(node)
        self._selected_id = node["id"]
        self._sync_draft()
        self._recompute()
        self.mark_dirty()
        self.canvas.focus_node(node["name"])
        self.output.setPlainText(f"已把「{node['name']}」放进工作画布。")

    def _on_mode_changed(self, changed):
        key = changed if isinstance(changed, str) else self.pivot.currentRouteKey()
        if key in MODE_KEYS:
            self.stack.setCurrentIndex(MODE_KEYS.index(key))

    def _on_save_as_toggled(self, checked):
        """另存开关：打开后两个保存按钮都改写副本，不碰正在使用的 rules.json。"""
        if checked:
            self.save_only_btn.setText("另存副本")
            self.save_button.setText("另存副本")
            self.output.setPlainText(
                "已打开「另存」：点保存会让你选一个文件，把当前规则写过去；"
                "正在使用的 rules.json 不会动，中台也不会重启。")
        else:
            self.save_only_btn.setText("仅保存")
            self.save_button.setText("保存并生效")
            self.output.setPlainText("已关掉「另存」：保存会写回正在使用的 rules.json。")

    def set_mode(self, key):
        self.pivot.setCurrentItem(key)
        self.stack.setCurrentIndex(MODE_KEYS.index(key))

    def canvas_filter(self, text):
        if self.canvas is not None:
            self.canvas.scene.set_filter(text)

    def fit_all(self):
        if self.stack.currentIndex() == 0:
            self.canvas.fit_all()

    def adapt_canvas(self):
        scene = self.canvas.scene
        if self.stack.currentIndex() != 0 or not any(item.isVisible() for item in scene.node_items.values()):
            return
        nodes = scene.graph["nodes"]
        positions = rg.arrange_by_trigger(scene.graph, NODE_W + 128, NODE_H + 88)
        offset_x = offset_y = 0
        if self.current_page != "全部":
            offset_x = min(node["x"] for node in nodes)
            offset_y = min(node["y"] for node in nodes)
        changed = False
        for node in nodes:
            x, y = positions[node["id"]]
            x, y = x + offset_x, y + offset_y
            if (node["x"], node["y"]) != (x, y):
                node["x"], node["y"] = x, y
                changed = True
        if changed:
            scene.rebuild_edges()
            self.mark_dirty()
        self.canvas.fit_all()

    # —— 载入与同步 ——
    def load(self):
        try:
            data = jsonio.load(self.rules_path)
        except (OSError, ValueError) as error:
            self.output.setPlainText(f"读不到 {self.rules_path}：{error}\n先去「设置」体检或安装。")
            data = {"timezone": "Asia/Shanghai", "askFirst": [], "sources": {},
                    "agents": {}, "channels": {}, "rules": [], "elsewhere": []}
        self.original = json.loads(json.dumps(data))
        self.data = data
        self.scope = "master"
        self.readonly = False
        self.current_draft_id = None
        self.current_page = "全部"
        self.scope_combo.blockSignals(True)
        self.scope_combo.setCurrentIndex(0)
        self.scope_combo.blockSignals(False)
        positions = rg.load_layout(self.rules_path)
        self.graph = rg.parse_rules(data, positions)
        rg.ensure_layout(self.graph, positions)
        self._saved_positions = rg.layout_positions(self.graph)
        self.dirty = False
        self.pending_restart = False
        self._recompute()
        self._saved_canvas_data = copy.deepcopy(self.data)
        self._loading_source = True
        self.source_editor.setPlainText(jsonio.dump(self.data))
        self.source_editor.mark_error(None)
        self._loading_source = False
        self.source_status.setText("✓ 与画布同步")
        self._update_status()

    def _open_recent_menu(self, _checked=False):
        """「操作 ▾ → 载入草稿文件」：优先弹最近文件菜单，没有记录时直接走文件选择框。"""
        recent = [p for p in self.workspaces.get("recentFiles", [])
                  if isinstance(p, str) and p]
        menu = QMenu(self)
        if recent:
            for path in recent:
                exists = os.path.exists(path)
                label = os.path.basename(path) + ("" if exists else "（文件已不在，移除）")
                action = menu.addAction(label)
                action.setData(path)
                action.triggered.connect(lambda _c=False, p=path: self.load_draft_file(p))
            menu.addSeparator()
        choose = menu.addAction("从磁盘选文件…")
        choose.triggered.connect(lambda _c=False: self.load_draft_file())
        menu.exec(self.more_btn.mapToGlobal(self.more_btn.rect().bottomLeft()))

    def load_draft_file(self, path=None):
        """载入一份已有的规则 json 作为独立草稿编辑，不碰正在使用的 rules.json。

        path 为空时弹文件选择框；给定时直接载入（便于测试/复用）。
        """
        if not path:
            folder = os.path.dirname(self.rules_path) if self.rules_path else ""
            path, _ = QFileDialog.getOpenFileName(
                self, "载入草稿文件", folder, "规则文件 (*.json);;所有文件 (*)")
        if not path:
            return
        try:
            data = jsonio.load(path)
        except (OSError, ValueError) as error:
            self.output.setPlainText(f"读不到这个文件：{error}")
            # 最近文件里失效的条目顺手清掉，别让用户反复点到坏项
            before = self.workspaces.get("recentFiles", [])
            self.workspaces["recentFiles"] = [
                p for p in before if os.path.abspath(p) != os.path.abspath(path)]
            ws.save(self.workspaces)
            self.window.flash("载入失败：文件读不了", 12)
            return
        if not isinstance(data, dict) or not isinstance(data.get("rules"), list):
            self.output.setPlainText("这不像规则文件：缺少 rules 列表。换个文件试试。")
            self.window.flash("载入失败：格式不对", 12)
            return
        # 同一份文件重复载入：复用已有草稿、刷新内容，避免越点越多张
        existing = next((d for d in self.workspaces.get("drafts", [])
                         if d.get("sourceFile") and
                         os.path.abspath(d["sourceFile"]) == os.path.abspath(path)
                         and not d.get("mergedAt")), None)
        if existing:
            existing["data"] = copy.deepcopy(data)
            existing["name"] = os.path.splitext(os.path.basename(path))[0] + " · 工作草稿"
            draft = existing
            reused = True
        else:
            name = os.path.splitext(os.path.basename(path))[0]
            draft = ws.new_draft(self.original, "载入", name=f"{name} · 工作草稿",
                                 language=(self.workspaces.get("language") or ""))
            draft["data"] = copy.deepcopy(data)
            draft["sourceFile"] = path
            self.workspaces.setdefault("drafts", []).append(draft)
            reused = False
        ws.remember_recent_file(self.workspaces, path)
        ws.save(self.workspaces)
        self._open_draft(draft)
        self.set_mode("canvas")
        verb = "已刷新" if reused else "已载入"
        self.output.setPlainText(
            f"{verb} {path}（{len(data['rules'])} 条规则）到独立工作草稿。\n"
            "改完点「合并草稿」才会写进总规则；源文件本身不会被改动。")
        self.window.flash("草稿已载入", 8)

    def _open_draft(self, draft):
        """把一个草稿对象切到前台编辑；载入文件与派生共用这一段。"""
        self.current_draft_id = draft["id"]
        self.scope = "draft"
        self.readonly = False
        self.data = copy.deepcopy(draft.get("data") or {})
        positions = draft.get("positions") or {}
        self.graph = rg.parse_rules(self.data, positions)
        rg.ensure_layout(self.graph, positions)
        self.current_page = "全部"
        self._selected_id = None
        self.scope_combo.blockSignals(True)
        self.scope_combo.setCurrentIndex(1)
        self.scope_combo.blockSignals(False)
        self._recompute()
        self._loading_source = True
        self.source_editor.setPlainText(jsonio.dump(self.data))
        self.source_editor.mark_error(None)
        self._loading_source = False
        self.source_status.setText("✓ 草稿源码与画布同步")

    def load_sample(self):
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
                            "rules", "rules.dev-pipeline.json")
        try:
            data = jsonio.load(path)
        except (OSError, ValueError) as error:
            self.output.setPlainText(f"读不到样例：{error}")
            return
        draft = ws.new_draft(self.original, "样例", name="样例草稿")
        draft["data"] = copy.deepcopy(data)
        # 样例规则名和当前画布不一样，不能套当前坐标；交给自动布局排
        positions = {}
        self.workspaces.setdefault("drafts", []).append(draft)
        self.current_draft_id = draft["id"]
        self.scope = "draft"
        self.readonly = False
        self.current_page = "全部"
        self.data = copy.deepcopy(data)
        self.graph = rg.parse_rules(self.data, positions)
        rg.ensure_layout(self.graph, positions)
        self.scope_combo.blockSignals(True)
        self.scope_combo.setCurrentIndex(1)
        self.scope_combo.blockSignals(False)
        self._sync_draft()
        self._recompute()
        self.mark_dirty()
        self.set_mode("canvas")
        self.output.setPlainText("已载入仓库里的 17 条样例规则，放在独立工作草稿里。"
                                "没合并前，你本机 rules.json 一个字都没动。")
        self.window.flash("载入的是样例草稿，别直接合并覆盖本机规则", 12)

    def _recompute(self):
        if self.graph is None:
            return
        self.data = rg.build_data(self.data, self.graph)
        self.graph.update(rg.derive_edges(self.graph["nodes"], self.graph["sources"]))
        self.graph["agents"] = self.data.get("agents") or {}
        self.graph["channels"] = self.data.get("channels") or {}
        self.graph["sources"] = list((self.data.get("sources") or {}).keys())
        self.graph["askFirst"] = self.data.get("askFirst") or []
        issues = rg.validate(self.data, self.graph, check_fs=True)
        self.current_issues = issues
        self._refresh_pages()
        self._apply_view()
        self._show_issues(issues)
        self._update_status()
        self.show_inspector(self._selected_id)
        return issues

    def _collect_data(self):
        if self.stack.currentIndex() == 1:
            text = self.source_editor.toPlainText()
            try:
                return json.loads(text)
            except ValueError as error:
                line = getattr(error, "lineno", 0)
                self.source_editor.mark_error(line)
                self.output.setPlainText(f"源码不是合法 JSON：{error}\n（第 {line} 行已标红）")
                self.set_mode("source")
                return None
        return rg.build_data(self.data, self.graph)

    def mark_dirty(self):
        self.dirty = True
        if self.scope == "draft":
            self._sync_draft()
        self._update_status()

    def _update_status(self):
        if self.graph is None:
            return
        scope = "工作草稿" if self.scope == "draft" else "总规则（可编辑）"
        page = f" · 当前页：{self.current_page}" if self.current_page else ""
        text = f"{scope}{page} · {len(self.graph['nodes'])} 个节点 · {len(self.graph['edges'])} 条连线"
        if self.graph["dangling"]:
            text += f" · ⚠ {len(self.graph['dangling'])} 条发出的事件没人接"
        if self.pending_restart:
            text += " · 已保存，但还没重启生效"
            role = "bad"
        elif self.dirty:
            text += " · 有未保存改动"
            role = "bad"
        else:
            text += " · 已生效"
            role = "ok"
        self.status_label.setText(text)
        self.status_label.setProperty("role", role)
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)
        if hasattr(self, "global_info"):
            self.global_info.setText(
                f"时区 {self.data.get('timezone') or '未设'} · "
                f"askFirst {len(self.data.get('askFirst') or [])} 条 · "
                f"agents {len(self.data.get('agents') or {})} 个 · "
                f"通道 {len(self.data.get('channels') or {})} 个\n"
                "画布：拖左侧节点新建；从节点右侧圆点拖到另一个节点 = 连线。"
                "滚轮缩放，中键平移。")

    def _show_issues(self, issues):
        self.issues.setRowCount(len(issues))
        colors = {"error": pc("issue.error"), "warn": pc("issue.warn"),
                  "info": pc("issue.info")}
        for row, issue in enumerate(issues):
            values = [issue["level"], issue["name"], issue["field"],
                      issue["message"], issue.get("fix", "")]
            for col, text in enumerate(values):
                item = QTableWidgetItem(text)
                item.setBackground(colors.get(issue["level"], pc("issue.default")))
                self.issues.setItem(row, col, item)
        self.issues.resizeRowsToContents()

    def _issue_clicked(self, row, _col):
        item = self.issues.item(row, 1)
        if item:
            self.focus_node(item.text())

    def show_inspector(self, nid):
        self._selected_id = nid
        node = next((n for n in self.graph["nodes"] if n["id"] == nid), None) if self.graph else None
        buttons = (self.btn_edit, self.btn_dup, self.btn_del, self.btn_preview,
                   self.btn_pause, self.btn_runs)
        for button in buttons:
            button.setEnabled(node is not None)
        if node:
            self.inspector.show()
            self.inspector.raise_()
            self.inspector_toggle.setChecked(True)
        if not node:
            self.insp_name.setText("（点画布上一个节点）")
            self.insp_type.setText("")
            self.insp_json.setPlainText("")
            self.insp_issues.setText("")
            return
        self.insp_name.setText(node["name"])
        trigger = rg.TRIGGERS.get(node["trigger"], rg.TRIGGERS["event"])["label"]
        self.insp_type.setText(f"{trigger} · → {node.get('to') or '（没选 Agent）'}")
        self.insp_json.setPlainText(json.dumps(rg.rule_from_node(node), ensure_ascii=False, indent=2))
        related = [i for i in rg.validate(self.data, self.graph, check_fs=True)
                   if i["node"] == nid]
        self.insp_issues.setText("\n".join(f"[{i['level']}] {i['message']}" for i in related)
                                 or "✓ 这个节点没查出问题")

    def focus_node(self, name):
        self.set_mode("canvas")
        item = self.canvas.focus_node(name)
        if item:
            self.show_inspector(item.node["id"])
        return item

    # —— 节点操作 ——
    def _find(self, nid):
        return next((n for n in self.graph["nodes"] if n["id"] == nid), None)

    def new_node(self, kind):
        center = self.canvas.mapToScene(self.canvas.viewport().rect().center())
        node = rg.new_node(kind, index=len(self.graph["nodes"]) + 1)
        node["x"] = center.x() - NODE_W / 2
        node["y"] = center.y() - NODE_H / 2
        self._open_form(node, is_new=True, then_append=True)

    def on_node_dropped(self, kind, pos):
        node = rg.new_node(kind, index=len(self.graph["nodes"]) + 1)
        node["x"], node["y"] = pos.x() - NODE_W / 2, pos.y() - NODE_H / 2
        self._open_form(node, is_new=True, then_append=True)

    def edit_node(self, nid):
        node = self._find(nid)
        if node:
            self._open_form(dict(node), is_new=False)

    def _open_form(self, node, is_new=False, then_append=False):
        dialog = rule_forms.RuleDialog(
            self, node, self.data, skills=self._skills, is_new=is_new,
            state=self.workspaces,
            master=(self.data if self.scope == "draft" else self.original),
            on_global_change=self._on_dialog_global_change)
        if not dialog.exec():
            return
        result = dialog.result_node()
        if then_append:
            result["id"] = f"r{len(self.graph['nodes'])}_{len(self.graph['nodes'])}"
            self.graph["nodes"].append(result)
            self._selected_id = result["id"]
        else:
            for i, existing in enumerate(self.graph["nodes"]):
                if existing["id"] == result["id"]:
                    self.graph["nodes"][i] = result
                    self._selected_id = result["id"]
                    break
        self._recompute()
        self.mark_dirty()
        self.canvas.focus_node(result["name"])

    def _on_dialog_global_change(self, kind, value):
        """节点弹窗里改了全局定义 / askFirst 时接住，不把草稿写进 rules.json。"""
        if kind == "definitions":
            self.workspaces = value
            ws.save(self.workspaces)
            self.output.setPlainText("定义已更新到本机账本；点「保存节点」把引用写进规则。")
        elif kind == "askFirst":
            self.data["askFirst"] = value
            self._recompute()
            self.mark_dirty()
            self.output.setPlainText(f"askFirst 已改成 {len(value)} 条，记得保存。")

    def on_link_made(self, src_id, dst_id):
        src, dst = self._find(src_id), self._find(dst_id)
        if not src or not dst or src is dst:
            return
        dialog = rule_forms.LinkDialog(self, src, dst, self.data)
        if not dialog.exec():
            return
        source, types = dialog.values()
        src["emits"] = {"source": source, "types": types}
        dst["when"] = {"source": source, "types": types}
        dst["trigger"] = "event"
        dst["is_elsewhere"] = False
        self._recompute()
        self.mark_dirty()
        self.output.setPlainText(f"已连线：{src['name']} 发出 {', '.join(types)} → {dst['name']} 接住。"
                                f"\n上游写入了 emits，下游 when 已自动对齐。")
        self.window.flash("连线已写进规则，别忘了保存")

    def node_action(self, nid, action):
        node = self._find(nid)
        if not node:
            return
        if action == "edit":
            self.edit_node(nid)
        elif action == "duplicate":
            copy = json.loads(json.dumps(node))
            copy["id"] = f"r{len(self.graph['nodes'])}_{len(self.graph['nodes'])}"
            copy["name"] = node["name"] + " 副本"
            copy["x"], copy["y"] = node["x"] + 40, node["y"] + 40
            self._open_form(copy, is_new=True, then_append=True)
        elif action == "delete":
            answer = QMessageBox.question(self, "删节点", f"删掉「{node['name']}」？还没保存，可以重读撤回来。",
                                          QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer == QMessageBox.Yes:
                self.graph["nodes"] = [n for n in self.graph["nodes"] if n["id"] != nid]
                self._selected_id = None
                self._recompute()
                self.mark_dirty()
        elif action == "preview":
            when = node.get("when") or {}
            self.open_preview(when.get("source", "local"),
                              ", ".join(rg._types(when.get("types"))) or "try.*")
        elif action == "pause":
            state = getattr(self.window, "state", None) or {}
            paused = any(p.get("name") == node["name"] for p in (state.get("pauses") or []))
            dialog = rule_forms.PauseDialog(self, node["name"], resume=paused)
            if not dialog.exec():
                return
            owner = (self.window.config or {}).get("owner")
            if not owner:
                self.output.setPlainText("没有 owner 密钥，暂停/恢复要连上中台")
                return
            action_name = "resume" if paused else "pause"
            payload = dialog.payload()
            self.window.in_background(
                lambda: self.window.hub.rule_action(owner, node["name"], action_name, payload),
                on_done=lambda _: self.window.in_background(self.window.refresh_state))
            self.output.setPlainText(f"已发 {action_name}：{node['name']} · {payload}")
        elif action == "runs":
            RunsDialog(self, self.window, node["name"]).exec()

    # —— 校验 / 预演 ——
    def _validation_graph(self, data):
        """源码模式下画布是旧的，校验要用源码重新解析出来的图。"""
        if self.stack.currentIndex() == 1:
            positions = {n["name"]: {"x": n["x"], "y": n["y"]} for n in self.graph["nodes"]}
            return rg.parse_rules(data, positions)
        return self.graph

    def check(self):
        data = self._collect_data()
        if data is None:
            return
        issues = rg.validate(data, self._validation_graph(data), check_fs=True)
        self._show_issues(issues)
        errors = [i for i in issues if i["level"] == "error"]
        warns = [i for i in issues if i["level"] == "warn"]
        self.output.setPlainText(f"本地校验：{len(errors)} 个错误、{len(warns)} 个警告。"
                                f"\n错误会拦住保存；警告只提示。点结果表任一行可跳到对应节点。")
        if self.window is not None:
            def do():
                return installer.cli.capture(["agent-autoloop", "check"])
            self.window.in_background(do, on_done=lambda pair: self.output.appendPlainText(
                "\n引擎 check：\n" + pair[1] + pair[2] + (f"\n[退出码 {pair[0]}]" if pair[0] else "")))
        if errors:
            self.window.flash(f"有 {len(errors)} 个错误，先修再保存", 12)

    def open_preview(self, source="local", types="try.*"):
        data = self._collect_data()
        if data is not None:
            PreviewDialog(self, data, source, types).exec()

    def edit_askfirst(self):
        dialog = rule_forms.AskFirstDialog(self, self.data.get("askFirst") or [])
        if dialog.exec():
            self.data["askFirst"] = dialog.values()
            self._recompute()
            self.mark_dirty()
            self.output.setPlainText(f"askFirst 已改成 {len(self.data['askFirst'])} 条，记得保存。")

    # —— 源码模式 ——
    def _source_changed(self):
        if self._loading_source:
            return
        text = self.source_editor.toPlainText()
        try:
            json.loads(text)
            self.source_status.setText("✓ JSON 合法，点「应用到画布」")
            self.source_status.setProperty("role", "ok")
            self.source_editor.mark_error(None)
        except ValueError as error:
            line = getattr(error, "lineno", 0)
            self.source_status.setText(f"✗ 第 {line} 行：{error.msg}")
            self.source_status.setProperty("role", "bad")
            self.source_editor.mark_error(line)
        self.source_status.style().unpolish(self.source_status)
        self.source_status.style().polish(self.source_status)

    def format_source(self):
        try:
            data = json.loads(self.source_editor.toPlainText())
        except ValueError as error:
            self.output.setPlainText(f"格式化失败，JSON 不合法：{error}")
            return
        self._loading_source = True
        self.source_editor.setPlainText(jsonio.dump(data))
        self._loading_source = False
        self.source_editor.mark_error(None)
        self.source_status.setText("✓ 已格式化")

    def apply_source(self):
        text = self.source_editor.toPlainText()
        try:
            data = json.loads(text)
        except ValueError as error:
            self.output.setPlainText(f"不是合法 JSON：{error}")
            return
        positions = {n["name"]: {"x": n["x"], "y": n["y"]} for n in self.graph["nodes"]}
        self.data = data
        self.graph = rg.parse_rules(data, positions)
        rg.ensure_layout(self.graph, positions)
        self._selected_id = None
        self._recompute()
        self.mark_dirty()
        self.set_mode("canvas")
        self.output.setPlainText("源码已应用到画布；连线按新的 emits / when 重算过了。")

    # —— 保存 / 历史 ——
    def _guard(self, widgets, fn, on_done=None):
        """按动作粒度锁住入口，完成/失败都恢复；widgets 可以是 QAction 或按钮。

        不做全局 busy 计数：事实流刷新很频繁，全局计数会闪烁。
        """
        widgets = [w for w in widgets if w is not None]
        labels = [(w, w.text()) for w in widgets]
        for w in widgets:
            w.setEnabled(False)
            w.setText(w.text() + "…")

        def restore():
            for w, label in labels:
                try:
                    w.setEnabled(True)
                    w.setText(label)
                except RuntimeError:  # 表格刷新可能已经把控件删了
                    pass

        def done(result):
            restore()
            if on_done:
                on_done(result)

        def failed(message):
            restore()
            self.output.appendPlainText(f"没做成：{message}")
            self.window.flash(f"没做成：{message}")

        self.window.in_background(fn, on_done=done, on_error=failed)

    def _save_canvas_layout(self, positions):
        try:
            rg.save_layout(self.rules_path, self.graph)
        except OSError as error:
            self.output.setPlainText(f"画布布局保存失败：{error}")
            return False
        self._saved_positions = positions
        return True

    def save(self, and_restart=True):
        if getattr(self, "save_as_toggle", None) is not None and self.save_as_toggle.isChecked():
            self.save_as()
            return
        if self.scope == "draft":
            data = self._collect_data()
            if data is None:
                return
            self.data = data
            self._sync_draft()
            self.dirty = False
            self._update_status()
            self.output.setPlainText("草稿已存到本机旁路文件；总规则没动。要生效请点「合并草稿」。")
            return
        data = self._collect_data()
        if data is None:
            return
        positions = rg.layout_positions(self.graph)
        if positions != self._saved_positions and (data == self._saved_canvas_data or data == self.original):
            if self._save_canvas_layout(positions):
                self.dirty = False
                self._update_status()
                self.output.setPlainText("画布布局已保存。")
                self.window.flash("画布布局已保存", 8)
            return
        issues = rg.validate(data, self._validation_graph(data), check_fs=True)
        errors = [i for i in issues if i["level"] == "error"]
        self._show_issues(issues)
        if errors:
            self.output.setPlainText("没保存。先修这些错误：\n" +
                                    "\n".join(f"· {e['name']} · {e['field']}：{e['message']}" for e in errors))
            self.window.flash("有错误，没保存", 12)
            return
        changes = rg.diff_rules(self.original, data)
        if not changes:
            self.output.setPlainText("跟已保存的版本一样，没有改动。" +
                                    ("（要生效可以点一次保存并生效）" if self.pending_restart else ""))
            if and_restart and self.pending_restart:
                self._restart()
            return
        if not DiffDialog(self, changes).exec():
            return
        if self.stack.currentIndex() == 0 and not self._save_canvas_layout(positions):
            return
        text = jsonio.dump(data)
        self.output.setPlainText("保存中（自动备份 → 写盘 → 引擎 check）…")
        self._guard([self.save_button, self.save_only_btn],
                    lambda: installer.save_rules_text(text),
                    on_done=lambda pair: self._on_saved(pair, data, and_restart))

    def save_as(self):
        """另存副本：校验后写到用户选的文件，不碰 rules.json，也不重启中台。"""
        data = self._collect_data()
        if data is None:
            return
        issues = rg.validate(data, self._validation_graph(data), check_fs=True)
        errors = [i for i in issues if i["level"] == "error"]
        self._show_issues(issues)
        if errors:
            self.output.setPlainText("没另存。先修这些错误：\n" +
                                    "\n".join(f"· {e['name']} · {e['field']}：{e['message']}"
                                              for e in errors))
            self.window.flash("有错误，没另存", 12)
            return

        folder = os.path.dirname(self.rules_path)
        suggested = os.path.join(folder, "rules-copy.json")
        path, _ = QFileDialog.getSaveFileName(self, "另存规则副本", suggested, "JSON 文件 (*.json)")
        if not path:
            return
        path = path if path.lower().endswith(".json") else path + ".json"
        if os.path.abspath(path) == os.path.abspath(self.rules_path):
            self.output.setPlainText("另存不能覆盖正在使用的 rules.json。请换个文件名。")
            return
        try:
            backup = jsonio.save_with_backup(path, data)
        except OSError as error:
            self.output.setPlainText(f"另存失败：{error}")
            self.window.flash("另存失败", 12)
            return
        note = f"（目标已存在，旧版备份在 {os.path.basename(backup)}）" if backup and os.path.exists(backup) else ""
        self.output.setPlainText(
            f"已另存到 {path}{note}\n"
            "正在使用的 rules.json 一个字没动，中台也不重启；"
            "要让这份副本生效，得先把它换回 rules.json 再保存并生效。")
        self.window.flash("副本已另存", 8)

    def _on_saved(self, pair, data, and_restart):
        ok, message = pair
        self.output.appendPlainText(message)
        if not ok:
            self.window.flash("保存失败，已自动恢复原文件", 12)
            return
        self.original = json.loads(json.dumps(data))
        self._saved_canvas_data = copy.deepcopy(data)
        self.dirty = False
        self.pending_restart = True
        self._update_status()
        self.window.flash("规则已保存", 8)
        if and_restart:
            self._restart()
        else:
            self.output.appendPlainText("⚠ 只是存盘，中台还在用旧规则。点「保存并生效」或重启中台才生效。")

    def _restart(self):
        self.output.appendPlainText("重启中台让规则生效 …（等登录服务拉回，十几秒）")

        def do():
            messages = []
            ok = installer.restart_hub(messages.append)
            return ok, "\n".join(messages)

        self.window.in_background(do, on_done=self._on_restarted)

    def _on_restarted(self, pair):
        ok, text = pair
        self.output.appendPlainText(text + ("\n中台已恢复，规则生效。\n好了。" if ok else "\n没成。"))
        self.pending_restart = not ok
        self._update_status()
        if ok:
            self.window.in_background(self.window.refresh_state)
            self.window.flash("规则已生效", 8)

    def merge_current_draft(self, and_restart=False):
        action = getattr(self, "draft_actions", {}).get("合并并生效" if and_restart else "合并草稿")
        draft = self._active_draft()
        if not draft:
            self.output.setPlainText("当前没有可合并的工作草稿。先「派生画布」或「新建」。")
            return
        self._sync_draft()
        master = jsonio.load(self.rules_path)
        probe, report = ws.merge_draft(master, draft)
        changes = rg.diff_rules(master, probe)
        path_issues = ws.path_fields(probe)
        dialog = MergeDialog(self, report, changes, path_issues)
        if not dialog.exec():
            return
        merged, final_report = ws.merge_draft(master, draft, dialog.choices())
        issues = rg.validate(merged, rg.parse_rules(merged, rg.load_layout(self.rules_path)),
                             check_fs=False)
        errors = [i for i in issues if i["level"] == "error"]
        if errors:
            self.output.setPlainText("没合并。先修这些错误：\n" +
                                     "\n".join(f"· {e['name']} · {e['field']}：{e['message']}"
                                               for e in errors))
            return
        text = jsonio.dump(merged)
        draft_id = draft["id"]
        self.output.setPlainText("合并中（备份 → 写盘 → 引擎 check）…")

        def done(pair):
            ok, message = pair
            self.output.appendPlainText(message)
            if not ok:
                self.window.flash("合并失败，已自动恢复原文件", 12)
                return
            for item in self.workspaces.get("drafts", []):
                if item.get("id") == draft_id:
                    item["mergedAt"] = datetime.datetime.now().isoformat(timespec="seconds")
            ws.save(self.workspaces)
            self.load()
            self.pending_restart = True
            self._update_status()
            defs_added = sum(len(v) for v in final_report["definitions_added"].values())
            defs_deleted = sum(len(v) for v in final_report["definitions_deleted"].values())
            self.output.appendPlainText(
                f"已合并：新增 {len(final_report['rules_added'])} 条规则，"
                f"跳过 {len(final_report['rules_skipped'])} 条；"
                f"定义新增 {defs_added} 条、删除 {defs_deleted} 条。中台还在跑旧规则。")
            if and_restart:
                self._restart()

        self._guard([action], lambda: installer.save_rules_text(text), on_done=done)

    def open_history(self):
        dialog = HistoryDialog(self, self.rules_path)
        if not dialog.exec() or not dialog.chosen:
            return
        try:
            current = jsonio.load(self.rules_path)
            jsonio.save_with_backup(self.rules_path, current)  # 回滚前先留一份当前
            shutil.copy2(dialog.chosen, self.rules_path)
        except (OSError, ValueError) as error:
            self.output.setPlainText(f"回滚失败：{error}")
            return
        self.load()
        self.pending_restart = True
        self._update_status()
        self.output.setPlainText("已回滚到选中的版本。规则还没生效，点「保存并生效」重启中台。")
