# 设置/安装：体检本机 agent-autoloop、一键安装（登记通道+密钥+写规则）、启动/重启中台。
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from .. import env, installer


class Setup(QWidget):
    log_line = Signal(str)

    def __init__(self, window):
        super().__init__()
        self.window = window
        self.log_line.connect(lambda line: self.output.appendPlainText(line))
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("本机体检"))
        self.checks = QTableWidget(0, 3)
        self.checks.setHorizontalHeaderLabels(["检查项", "状态", "说明"])
        self.checks.setEditTriggers(QTableWidget.NoEditTriggers)
        self.checks.verticalHeader().setVisible(False)
        self.checks.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.checks)

        actions = QHBoxLayout()
        recheck = QPushButton("重新体检")
        recheck.clicked.connect(self.preflight)
        install = QPushButton("安装 / 修复助手通道")
        install.setStyleSheet("font-weight:600;")
        install.clicked.connect(self.install)
        restart = QPushButton("重启中台")
        restart.clicked.connect(self.restart_hub)
        start = QPushButton("启动中台")
        start.clicked.connect(self.start_hub)
        for button in (recheck, install, restart, start):
            actions.addWidget(button)
        actions.addStretch()
        layout.addLayout(actions)

        layout.addWidget(QLabel("操作记录"))
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        layout.addWidget(self.output, 1)
        layout.addWidget(QLabel(f"本机安装：{env.HOME}\n工具目录里的 README 有交付和使用说明。"))
        self.preflight()

    def preflight(self):
        def do():
            return installer.preflight()

        def done(checks):
            self.checks.setRowCount(len(checks))
            for row, (item, ok, note) in enumerate(checks):
                for col, text in enumerate([item, "OK" if ok else "缺", note]):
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
