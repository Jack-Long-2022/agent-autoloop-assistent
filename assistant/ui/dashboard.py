# 看板：tiles + 规则表（跑一轮/暂停/恢复）+ 轮次表（停/看时间线）+ 谁在线。数据来自 /v1/state。
import json

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QHeaderView, QLabel,
                               QPlainTextEdit, QTableWidgetItem,
                               QVBoxLayout, QWidget)
from qfluentwidgets import FluentIcon, PrimaryPushButton, PushButton

from .collapsible import Collapsible
from .compact_table import CompactTable
from .log_panel import LogPanel
from .rule_forms import PauseDialog


def when(iso):
    if not iso:
        return ""
    text = str(iso).replace("T", " ").split(".")[0].replace("Z", "")
    return text


def money(n):
    return f"${n:.2f}" if isinstance(n, (int, float)) else "—"


def readable(text):
    """历史回执若已被 GBK/UTF-8 错解码写坏，U+FFFD 不可逆；别在表里摆黑方块。"""
    text = text or ""
    return "（历史摘要编码异常，原文不可恢复）" if "\ufffd" in text else text


def status_role(state):
    if state in ("done", "success", "ok"):
        return "ok"
    if state in ("error", "failed", "fail"):
        return "bad"
    return "idle"


class Dashboard(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)

        self.tiles = QHBoxLayout()
        layout.addLayout(self.tiles)

        self.sections = []

        def make_section(title):
            section = Collapsible(title)
            section.toggled.connect(self._rebalance)
            layout.addWidget(section)
            self.sections.append(section)
            return section

        self.rules_section = make_section("规则")
        self.rules_table = CompactTable(row_height=36)
        self.rules_table.setColumnCount(8)
        self.rules_table.setHorizontalHeaderLabels(["规则", "Agent", "接什么", "排队", "在跑", "今天做完", "花费", "操作"])
        self.rules_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.rules_table.horizontalHeader().setStretchLastSection(True)
        self.rules_table.setEditTriggers(CompactTable.NoEditTriggers)
        self.rules_table.verticalHeader().setVisible(False)
        self.rules_section.content_layout().addWidget(self.rules_table)

        self.runs_section = make_section("最近轮次（点一行看时间线）")
        self.runs_table = CompactTable(row_height=36)
        self.runs_table.setColumnCount(6)
        self.runs_table.setHorizontalHeaderLabels(["#", "规则", "状态", "什么时候", "结果 / 原因", "操作"])
        self.runs_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.runs_table.horizontalHeader().setStretchLastSection(True)
        self.runs_table.setEditTriggers(CompactTable.NoEditTriggers)
        self.runs_table.verticalHeader().setVisible(False)
        self.runs_table.cellClicked.connect(self.on_run_clicked)
        self.runs_section.content_layout().addWidget(self.runs_table)

        self.agents_section = make_section("谁在线")
        self.agents_table = CompactTable()
        self.agents_table.setColumnCount(3)
        self.agents_table.setHorizontalHeaderLabels(["名字", "身份", "今日做完"])
        self.agents_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.agents_table.horizontalHeader().setStretchLastSection(True)
        self.agents_table.setEditTriggers(CompactTable.NoEditTriggers)
        self.agents_table.verticalHeader().setVisible(False)
        self.agents_section.content_layout().addWidget(self.agents_table)
        self._rebalance()

    def _rebalance(self):
        layout = self.layout()
        for section in self.sections:
            layout.setStretch(layout.indexOf(section), 1 if section.is_expanded() else 0)

    def _tile(self, num, label, big=False, tone="metric"):
        frame = QFrame()
        frame.setProperty("role", "tile")
        box = QVBoxLayout(frame)
        box.setContentsMargins(6, 4, 6, 4)
        box.setSpacing(2)
        number = QLabel(str(num))
        role = "big" if big else "number"
        number.setProperty("role", role if tone == "metric" else f"{role}-{tone}")
        caption = QLabel(label)
        caption.setProperty("role", "secondary")
        box.addWidget(number)
        box.addWidget(caption)
        return frame

    def refresh(self, state):
        while self.tiles.count():
            item = self.tiles.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        lines = state.get("lines", [])
        spend = state.get("spending", {}).get("today") or {}
        run_total = sum(l.get("totals", {}).get("running", 0) for l in lines)
        queue_total = sum(l.get("totals", {}).get("queued", 0) + l.get("totals", {}).get("retrying", 0)
                          for l in lines)
        open_count = len([c for c in state.get("cards", []) if c.get("state") == "open"])
        pauses = len(state.get("pauses", []))
        tiles = [
            (open_count, f"开着等你" + (f"（{pauses} 条规则暂停中）" if pauses else ""), "metric"),
            (run_total, "在跑的轮次", "metric"),
            (queue_total, "排队 / 等重试", "warn"),
            (spend.get("rounds", "—"), "今日完成轮次", "success"),
            (money(spend.get("cost")), f"今日花费（{spend.get('tokens', 0)} tokens）", "metric"),
        ]
        for num, label, tone in tiles:
            self.tiles.addWidget(self._tile(num, label, tone=tone))
        self.tiles.addStretch()

        self.rules_table.setRowCount(len(lines))
        for row, line in enumerate(lines):
            totals = line.get("totals", {})
            takes = (f"定时 {line['every']}" if line.get("every")
                     else f"{line.get('source', '')} {' '.join(line.get('types', []))}")
            name = line.get("name", "") + ("（暂停中）" if line.get("paused") else "")
            for col, text in enumerate([name, line.get("agent", ""), takes,
                                        str(totals.get("queued", 0) + totals.get("retrying", 0)),
                                        str(totals.get("running", 0)), str(totals.get("doneToday", 0)),
                                        money(totals.get("usage", {}).get("cost"))]):
                self.rules_table.setItem(row, col, QTableWidgetItem(text))
            self.rules_table.setCellWidget(row, 7, self._rule_ops(line))

        runs = state.get("runs", [])[:20]
        self.runs_table.setRowCount(len(runs))
        for row, run in enumerate(runs):
            state_text = run.get("state", "")
            if run.get("attempts"):
                state_text += f" ×{run['attempts']}"
            if run.get("manual"):
                state_text += " 手动"
            result = readable((run.get("error") or run.get("summary") or "")[:120])
            for col, text in enumerate([str(run.get("id", "")), run.get("rule", ""), state_text,
                                        when(run.get("finishedAt") or run.get("createdAt")), result]):
                if col == 2:
                    badge = QLabel(text)
                    badge.setProperty("role", status_role(run.get("state")))
                    self.runs_table.setCellWidget(row, col, badge)
                else:
                    self.runs_table.setItem(row, col, QTableWidgetItem(text))
            live = run.get("state") in ("queued", "claimed", "unknown")
            stop = PushButton("停")
            stop.setEnabled(live)
            stop.clicked.connect(lambda _=False, run_id=run.get("id"), b=stop: self.stop_run(run_id, b))
            view = PushButton("看规则")
            view.clicked.connect(lambda _=False, name=run.get("rule", ""):
                                 self.goto_rule(name))
            cell = QWidget()
            cell_box = QHBoxLayout(cell)
            cell_box.setContentsMargins(2, 1, 2, 1)
            cell_box.addWidget(stop)
            cell_box.addWidget(view)
            cell_box.addStretch()
            self.runs_table.setCellWidget(row, 5, cell)

        rows = []
        for agent in state.get("agents", []):
            note = "到量上限" if agent.get("limited") else ""
            rows.append((agent.get("name", ""), f"Agent {note}",
                         str(agent.get("totals", {}).get("doneToday", 0))))
        for channel in state.get("channels", []):
            rows.append((channel.get("name", ""), "通道", ""))
        self.agents_table.setRowCount(len(rows))
        for row, values in enumerate(rows):
            for col, text in enumerate(values):
                self.agents_table.setItem(row, col, QTableWidgetItem(text))

    def _rule_ops(self, line):
        widget = QWidget()
        box = QHBoxLayout(widget)
        box.setContentsMargins(4, 2, 4, 2)
        name = line.get("name", "")
        run = PrimaryPushButton(FluentIcon.PLAY, "跑一轮")
        run.clicked.connect(lambda _=False, name=name, b=run: self.rule_action(name, "run", b))
        box.addWidget(run)
        pause_or_resume = PushButton(FluentIcon.PLAY, "恢复") if line.get("paused") else PushButton(FluentIcon.PAUSE, "暂停")
        if line.get("paused"):
            pause_or_resume.clicked.connect(lambda _=False, name=name, b=pause_or_resume:
                                            self.rule_action(name, "resume", b))
        else:
            pause_or_resume.clicked.connect(lambda _=False, name=name, b=pause_or_resume:
                                            self.pause_with_reason(name, b))
        view = PushButton("看规则")
        view.clicked.connect(lambda _=False, name=name: self.goto_rule(name))
        box.addWidget(view)
        box.addStretch()
        return widget

    def goto_rule(self, name):
        if name and hasattr(self.window, "focus_rule"):
            self.window.focus_rule(name)

    def pause_with_reason(self, name, button=None):
        """暂停时填原因和自动恢复时间（引擎支持 reason / until）。"""
        dialog = PauseDialog(self, name)
        if not dialog.exec():
            return
        payload = dialog.payload()
        window = self.window

        def do():
            return window.hub.rule_action(window.config["owner"], name, "pause", payload)

        self._guard(button, do, on_done=lambda _: window.in_background(window.refresh_state))

    def _guard(self, button, fn, on_done=None):
        """点一下就锁住按钮并显示处理中，完成/失败都恢复（参照收件箱的按下态做法）。

        只在动作粒度上做，不做全局 busy 计数：事实流刷新很频繁，全局计数会闪烁。
        """
        window = self.window
        label = button.text() if button is not None else ""
        if button is not None:
            button.setEnabled(False)
            button.setText("处理中…")

        def restore():
            if button is not None:
                button.setEnabled(True)
                button.setText(label)

        def done(result):
            restore()
            if on_done:
                on_done(result)

        def failed(message):
            restore()
            window.flash(f"没做成：{message}")

        window.in_background(fn, on_done=done, on_error=failed)

    def rule_action(self, name, action, button=None):
        window = self.window

        def do():
            return window.hub.rule_action(window.config["owner"], name, action, {})

        self._guard(button, do, on_done=lambda _: window.in_background(window.refresh_state))

    def stop_run(self, run_id, button=None):
        window = self.window

        def do():
            return window.hub.stop_run(window.config["owner"], run_id)

        self._guard(button, do, on_done=lambda _: window.in_background(window.refresh_state))

    def on_run_clicked(self, row, _col):
        item = self.runs_table.item(row, 0)
        if not item:
            return
        run_id = item.text()
        window = self.window

        def do():
            return window.hub.why(window.config["owner"], run_id)

        window.in_background(do, on_done=lambda facts: self.show_why(run_id, facts))

    def show_why(self, run_id, facts):
        dialog = QDialog(self)
        dialog.setWindowTitle(f"轮次 #{run_id} 的时间线")
        dialog.resize(720, 480)
        box = QVBoxLayout(dialog)
        lines = []
        for fact in facts if isinstance(facts, list) else []:
            words = readable(json.dumps(
                {k: v for k, v in fact.items() if k not in ("seq", "at", "kind", "version")},
                ensure_ascii=False))
            lines.append(f"{when(fact.get('at'))} · #{fact.get('seq')} · {fact.get('kind')}\n"
                         f"{words[:240]}{'…' if len(words) > 240 else ''}")
        log = LogPanel()
        log.set_text("\n\n".join(lines) or "（没有事实）")
        box.addWidget(log)
        actions = QHBoxLayout()
        run_name = next((r.get("rule", "") for r in ((getattr(self.window, "state", None) or {}).get("runs") or [])
                         if str(r.get("id")) == str(run_id)), "")
        if run_name:
            open_rule = PushButton("打开规则节点")
            open_rule.clicked.connect(lambda _=False, name=run_name: (self.goto_rule(name), dialog.accept()))
            actions.addWidget(open_rule)
        actions.addStretch()
        close = PushButton("关")
        close.clicked.connect(dialog.accept)
        actions.addWidget(close)
        box.addLayout(actions)
        dialog.exec()
