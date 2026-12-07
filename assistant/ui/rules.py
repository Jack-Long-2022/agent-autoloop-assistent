# 规则编辑：rules.json 全文（等宽编辑器），保存 = 解析 → 备份 → 引擎 check → 不过恢复。改完重启中台生效。
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)

from .. import env, installer


class Rules(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("rules.json 全文（保存前自动备份并跑 agent-autoloop check，不过就拒存）"))
        self.editor = QPlainTextEdit()
        self.editor.setStyleSheet("font-family: Consolas, 'Courier New', monospace; font-size: 13px;")
        layout.addWidget(self.editor, 1)

        actions = QHBoxLayout()
        reload_button = QPushButton("重读")
        reload_button.clicked.connect(self.reload)
        check_button = QPushButton("校验")
        check_button.clicked.connect(self.check)
        save_button = QPushButton("校验并保存")
        save_button.setStyleSheet("font-weight:600;")
        save_button.clicked.connect(self.save)
        restart_button = QPushButton("重启中台生效")
        restart_button.clicked.connect(self.restart)
        for button in (reload_button, check_button, save_button, restart_button):
            actions.addWidget(button)
        actions.addStretch()
        layout.addLayout(actions)

        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setFixedHeight(140)
        layout.addWidget(self.output)
        self.reload()

    def reload(self):
        try:
            with open(env.rules_file(), encoding="utf-8") as f:
                self.editor.setPlainText(f.read())
            self.output.setPlainText("")
        except OSError as error:
            self.editor.setPlainText("")
            self.output.setPlainText(f"读不到 rules.json：{error}")

    def check(self):
        self.output.setPlainText("跑 agent-autoloop check …")

        def do():
            return installer.cli.capture(["agent-autoloop", "check"])

        def done(pair):
            code, out, err = pair
            self.output.setPlainText(out + err + (f"\n[退出码 {code}]" if code else ""))

        self.window.in_background(do, on_done=done)

    def save(self):
        text = self.editor.toPlainText()

        def do():
            return installer.save_rules_text(text)

        def done(pair):
            ok, message = pair
            self.output.setPlainText(message)
            if ok:
                self.window.flash("规则已保存，重启中台后生效")

        self.window.in_background(do, on_done=done)

    def restart(self):
        self.output.setPlainText("重启中台 …（等登录服务自动拉回，可能要十几秒）")

        def log(line):
            self.output.appendPlainText(line)

        def do():
            messages = []

            def collect(line):
                messages.append(line)

            ok = installer.restart_hub(collect)
            return ok, "\n".join(messages)

        def done(pair):
            ok, text = pair
            self.output.setPlainText(text + ("\n好了。" if ok else "\n没成。"))
            if ok:
                self.window.in_background(self.window.refresh_state)

        self.window.in_background(do, on_done=done)
