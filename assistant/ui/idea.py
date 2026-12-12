# 想法表单：把一条想法作为事件发给中台。预演走官方 `emit --dry-run`（纯本地），发出走 /v1/events。
import datetime
import uuid

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import (QCompleter, QFormLayout, QHBoxLayout, QLabel,
                               QPlainTextEdit, QVBoxLayout, QWidget)
from qfluentwidgets import FluentIcon, LineEdit, PrimaryPushButton, PushButton

from .. import cli

IDENT = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-"


def subject_ok(value):
    return bool(value) and all(c in IDENT for c in value)


class Idea(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)
        layout.addWidget(QLabel("发一条想法给中台（类型和对象必填；对象同一件事用同一个，后续并进同一事项）"))
        self.settings = QSettings("agent-autoloop", "assistant")
        form = QFormLayout()
        form.setVerticalSpacing(4)
        self.type_input = LineEdit()
        self.type_input.setPlaceholderText("比如 try.idea（候选来自规则的匹配模式，把 * 换成你的词）")
        self.type_input.setCompleter(QCompleter([], self))
        form.addRow("类型", self.type_input)
        self.subject_input = LineEdit()
        self.subject_input.setText(self.next_subject())
        form.addRow("对象", self.subject_input)
        self.summary_input = LineEdit()
        self.summary_input.setPlaceholderText("比如：登录页加图形验证码")
        form.addRow("一句话", self.summary_input)
        self.detail_input = QPlainTextEdit()
        self.detail_input.setFixedHeight(88)
        form.addRow("详情（可选）", self.detail_input)
        self.link_input = LineEdit()
        self.link_input.setPlaceholderText("https://…")
        form.addRow("链接（可选）", self.link_input)
        layout.addLayout(form)

        actions = QHBoxLayout()
        dry = PushButton(FluentIcon.SEARCH, "预演")
        dry.clicked.connect(lambda: self.submit(True))
        send = PrimaryPushButton(FluentIcon.SEND, "发出")
        send.clicked.connect(lambda: self.submit(False))
        actions.addWidget(dry)
        actions.addWidget(send)
        actions.addStretch()
        layout.addLayout(actions)

        layout.addWidget(QLabel("结果（发出后等价命令也在这里，照着学）"))
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        layout.addWidget(self.output, 1)

    def next_subject(self):
        """日期-序号：序号按天记，一天一个起点。"""
        today = datetime.date.today().strftime("%Y%m%d")
        seen_date = self.settings.value("subject/date", "")
        number = int(self.settings.value("subject/n", 0)) + 1 if seen_date == today else 1
        self.settings.setValue("subject/date", today)
        self.settings.setValue("subject/n", number)
        return f"{today}-{number:02d}"

    def refresh_candidates(self, state):
        types = []
        for line in state.get("lines", []):
            if line.get("source") and line.get("types"):
                types += [t[:-1] + "…" if t.endswith("*") else t for t in line["types"]]
        self.type_input.completer().model().setStringList(sorted(set(types)))

    def collect(self):
        event = {
            "type": self.type_input.text().strip(),
            "subject": self.subject_input.text().strip(),
            "summary": self.summary_input.text().strip(),
            "detail": self.detail_input.toPlainText().strip(),
            "link": self.link_input.text().strip(),
        }
        for field in ("type", "subject"):
            if not subject_ok(event[field]):
                self.output.setPlainText(f"「{'类型' if field == 'type' else '对象'}」必填，"
                                         "只能用字母、数字、点、下划线、连字符。")
                return None
        return event

    def submit(self, dry_run):
        event = self.collect()
        if not event:
            return
        self.output.setPlainText("…" if dry_run else "发送中…")
        if dry_run:
            def do():
                return cli.emit_dry_run(event)

            self.window.in_background(do, on_done=lambda pair: self.show_result(event, pair[0], pair[1], True))
        else:
            window = self.window

            def do():
                payload = {"id": str(uuid.uuid4()), "type": event["type"], "subject": event["subject"]}
                for field in ("summary", "detail", "link"):
                    if event[field]:
                        payload[field] = event[field]
                return window.hub.emit(window.config["source_key"], payload)

            def done(result):
                routed = result.get("routed", [])
                paused = result.get("paused", [])
                if routed:
                    text = f"交给了：{'、'.join(routed)}"
                else:
                    text = "记下了，没有规则接它" + (f"；暂停中没接：{'、'.join(paused)}" if paused else "")
                self.show_result(event, text, "", False)
                window.in_background(window.refresh_state)

            self.window.in_background(do, on_done=done)

    def show_result(self, event, text, error, dry_run):
        command = "agent-autoloop emit " + event["type"]
        if event["subject"]:
            command += f" --subject {event['subject']}"
        for field, flag in (("summary", "--summary"), ("detail", "--detail"), ("link", "--link")):
            if event[field]:
                value = event[field] if " " not in event[field] and '"' not in event[field] else f'"{event[field]}"'
                command += f" {flag} {value}"
        lines = [("预演结果：\n" + text if text else "") + (f"\n{error}" if error else "")] if dry_run \
            else [text or ""]
        lines.append(f"等价命令：{command}{' --dry-run' if dry_run else ''}")
        self.output.setPlainText("\n".join(line for line in lines if line))
