# 命令台：白名单运行器（只跑 agent-autoloop 开头）+ 可搜索的命令手册（从 CLI 源码自动提取）。
from PySide6.QtCore import QProcess
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QListWidgetItem, QPlainTextEdit,
                               QVBoxLayout, QWidget)
from qfluentwidgets import LineEdit, ListWidget, SearchLineEdit, setCustomStyleSheet

from .. import cli
from ..manual import manual

from .collapsible import Collapsible
from .log_panel import LogPanel


class Desk(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.process = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)
        self.sections = []

        def make_section(title):
            section = Collapsible(title)
            section.toggled.connect(self._rebalance)
            layout.addWidget(section)
            self.sections.append(section)
            return section

        self.run_section = make_section("试命令（输入 agent-autoloop 命令，回车跑，输出原样显示；交互式的去真终端）")
        self.input = LineEdit()
        self.input.setPlaceholderText("agent-autoloop status")
        self.input.setProperty("role", "mono")
        self.input.returnPressed.connect(self.run)
        self.run_section.content_layout().addWidget(self.input)
        self.log = LogPanel()
        self.output = self.log.output
        self.log.analysis_requested.connect(self.on_analysis)
        self.run_section.content_layout().addWidget(self.log, 1)

        self.manual_section = make_section("命令手册（从 CLI 源码自动提取，升级后自动更新；双击一条把用法首行填进输入框）")
        self.search = SearchLineEdit()
        self.search.setPlaceholderText("搜索命令或用法…")
        self.search.textChanged.connect(self.draw_manual)
        self.manual_section.content_layout().addWidget(self.search)
        bottom = QHBoxLayout()
        bottom.setContentsMargins(0, 4, 0, 0)
        bottom.setSpacing(4)
        self.list = ListWidget()
        list_style = """
            ListWidget::item { height: 24px; padding: 0 6px; }
            ListWidget::item:selected { color: palette(text); }
        """
        setCustomStyleSheet(self.list, list_style, list_style)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        bottom.addWidget(self.list, 3)
        bottom.addWidget(self.detail, 7)
        holder = QWidget()
        holder.setLayout(bottom)
        self.manual_section.content_layout().addWidget(holder, 1)
        self._rebalance()
        self.commands = manual()
        self.list.itemClicked.connect(self.show_usage)
        self.list.itemDoubleClicked.connect(self.fill_input)
        self.draw_manual("")

    def _rebalance(self):
        layout = self.layout()
        for section in self.sections:
            layout.setStretch(layout.indexOf(section), 1 if section.is_expanded() else 0)

    def draw_manual(self, query):
        query = query.strip()
        self.list.clear()
        for command in self.commands:
            if query and query not in command["name"] and query not in command["usage"]:
                continue
            flags = " ".join(f"--{f}" for f in command["flags"])
            item = QListWidgetItem(f"{command['name']}   {flags}".rstrip())
            item.setData(0x0100, command)  # Qt.UserRole
            self.list.addItem(item)

    def show_usage(self, item):
        command = item.data(0x0100)
        self.detail.setPlainText(f"{command['name']}\n\n{command['usage']}")

    def fill_input(self, item):
        command = item.data(0x0100)
        first = command["usage"].split("\n")[0]
        first = first.replace("用法：", "").replace("用法:", "").strip()
        self.input.setText(first)

    def run(self):
        line = self.input.text()
        try:
            argv = cli.check_command(line)
        except ValueError as error:
            self.append(str(error))
            return
        if self.process and self.process.state() != QProcess.NotRunning:
            self.append("上一条还在跑，等它结束。")
            return
        self.process = QProcess(self)
        self.process.setProcessChannelMode(QProcess.MergedChannels)
        self.process.readyReadStandardOutput.connect(self.on_output)
        self.process.finished.connect(self.on_finished)
        self.append(f"$ {line}")
        full = cli.command_argv(argv)
        self.process.start(full[0], full[1:])

    def on_output(self):
        data = self.process.readAllStandardOutput().data().decode("utf-8", "replace")
        self.append(data)

    def on_finished(self, code, _status):
        self.append(f"[退出码 {code}]")

    def append(self, text):
        self.output.moveCursor(QTextCursor.End)
        self.output.insertPlainText(text if text.endswith("\n") else text + "\n")
        self.output.ensureCursorVisible()

    def on_analysis(self, _text):
        self.input.setText("agent-autoloop ask --text ")
        self.input.setCursorPosition(len(self.input.text()))
        self.window.flash("日志已复制，粘贴到光标处后回车")

