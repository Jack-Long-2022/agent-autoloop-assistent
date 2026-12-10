# 【已废弃】旧版规则页：rules.json 全文纯文本编辑器。
# 现在主窗口装配的是 rule_editor.RuleEditor（画布 / 源码 / 导入三模式），
# 本文件不再被引用，仅保留作历史参考；源码模式在 rule_editor.JsonSourceEditor 里。
# 规则编辑：rules.json 全文（等宽编辑器），保存 = 解析 → 备份 → 引擎 check → 不过恢复。改完重启中台生效。
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QPlainTextEdit, QVBoxLayout, QWidget)
from qfluentwidgets import FluentIcon, PrimaryPushButton, PushButton

from .. import env, installer


class Rules(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("rules.json 全文（保存前自动备份并跑 agent-autoloop check，不过就拒存）"))
        self.editor = QPlainTextEdit()
        self.editor.setProperty("role", "mono")
        layout.addWidget(self.editor, 1)

        actions = QHBoxLayout()
        reload_button = PushButton(FluentIcon.HISTORY, "重读")
        reload_button.clicked.connect(self.reload)
        check_button = PushButton(FluentIcon.SEARCH, "校验")
        check_button.clicked.connect(self.check)
        save_button = PrimaryPushButton(FluentIcon.SAVE, "校验并保存")
        save_button.clicked.connect(self.save)
        restart_button = PushButton(FluentIcon.PLAY, "重启中台生效")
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
