# 设置/安装：体检本机 agent-autoloop、一键安装（登记通道+密钥+写规则）、启动/重启中台。
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QPlainTextEdit,
                               QTableWidgetItem, QVBoxLayout, QWidget)
from qfluentwidgets import FluentIcon, PrimaryPushButton, PushButton

from .. import env, installer

from .collapsible import Collapsible
from .compact_table import CompactTable
from .log_panel import LogPanel


class Setup(QWidget):
    log_line = Signal(str)

    def __init__(self, window):
        super().__init__()
        self.window = window
        self.log_line.connect(lambda line: self.output.appendPlainText(line))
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

        self.checks_section = make_section("本机体检")
        self.checks = CompactTable()
        self.checks.setColumnCount(3)
        self.checks.setHorizontalHeaderLabels(["检查项", "状态", "说明"])
        self.checks.setEditTriggers(CompactTable.NoEditTriggers)
        self.checks.verticalHeader().setVisible(False)
        self.checks.horizontalHeader().setStretchLastSection(True)
        self.checks_section.content_layout().addWidget(self.checks)

        actions = QHBoxLayout()
        recheck = PushButton(FluentIcon.BRUSH, "重新体检")
        recheck.clicked.connect(self.preflight)
        install = PrimaryPushButton(FluentIcon.DOCUMENT, "安装 / 修复助手通道")
        install.clicked.connect(self.install)
        restart = PushButton(FluentIcon.HISTORY, "重启中台")
        restart.clicked.connect(self.restart_hub)
        start = PushButton(FluentIcon.PLAY, "启动中台")
        start.clicked.connect(self.start_hub)
        for button in (recheck, install, restart, start):
            actions.addWidget(button)
        actions.addStretch()
        self.checks_section.content_layout().addLayout(actions)

        self.log_section = make_section("操作记录")
        self.log = LogPanel()
        self.output = self.log.output
        self.log.analysis_requested.connect(self.on_analysis)
        self.log_section.content_layout().addWidget(self.log, 1)
        self.log_section.content_layout().addWidget(
            QLabel(f"本机安装：{env.HOME}\n工具目录里的 README 有交付和使用说明。"))
        self._rebalance()
        self.preflight()

    def _rebalance(self):
        layout = self.layout()
        for section in self.sections:
            layout.setStretch(layout.indexOf(section), 1 if section.is_expanded() else 0)

    def preflight(self):
        def do():
            return installer.preflight()

        def done(checks):
            self.checks.setRowCount(len(checks))
            for row, (item, ok, note) in enumerate(checks):
                for col, text in enumerate([item, "OK" if ok else "缺", note]):
                    if col == 1:
                        badge = QLabel(text)
                        badge.setProperty("role", "ok" if ok else "bad")
                        badge.setAlignment(Qt.AlignCenter)
                        self.checks.setCellWidget(row, col, badge)
                    else:
                        self.checks.setItem(row, col, QTableWidgetItem(text))

        self.window.in_background(do, on_done=done)

    def install(self):
        self.output.setPlainText("")

        def log(line):
            self.log_line.emit(line)

        def do():
            return installer.install(log)

        def done(ok):
            self.log_line.emit("— 完成 —" if ok else "— 没成 —")
            if ok:
                self.window.start_channel()
                self.window.in_background(self.window.refresh_state)
            self.preflight()

        self.window.in_background(do, on_done=done)

    def restart_hub(self):
        self.output.setPlainText("重启中台 …（等登录服务自动拉回，可能要十几秒）")

        def log(line):
            self.log_line.emit(line)

        def do():
            return installer.restart_hub(log)

        def done(ok):
            self.log_line.emit("好了。" if ok else "没成。")
            if ok:
                self.window.in_background(self.window.refresh_state)

        self.window.in_background(do, on_done=done)

    def start_hub(self):
        self.output.setPlainText("启动中台 …")

        def log(line):
            self.log_line.emit(line)

        self.window.in_background(lambda: installer.start_hub(log),
                                  on_done=lambda ok: self.log_line.emit("好了。" if ok else "没成。"))

    def on_analysis(self, _text):
        self.window.tabs.setCurrentIndex(self.window.tabs.indexOf(self.window.desk))
        desk = self.window.desk
        desk.input.setText("agent-autoloop ask --text ")
        desk.input.setCursorPosition(len(desk.input.text()))
        self.window.flash("日志已复制，已切到命令台，粘贴后回车")
