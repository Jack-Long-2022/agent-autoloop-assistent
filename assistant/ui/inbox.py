# 收件箱：通道线程推来的开卡等你拍板（选项 / 自己的话 / 结案）；答完的进「最近处理」。
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QInputDialog, QLabel,
                               QScrollArea, QTableWidgetItem, QVBoxLayout, QWidget)
from qfluentwidgets import FluentIcon, LineEdit, PrimaryPushButton, PushButton

from .. import env
from .compact_table import CompactTable
from .dashboard import when

DEFAULT_RESOLVE_REASON = "不需要关注了"


class CardFrame(QFrame):
    def __init__(self, window, card):
        super().__init__()
        self.window = window
        self.card = card
        self.setProperty("role", "card")
        self._answered = False
        self._resolving = False
        self.option_buttons = []
        self._option_labels = []
        box = QVBoxLayout(self)
        box.setContentsMargins(8, 6, 8, 6)
        box.setSpacing(4)

        head = QLabel(f"<b>{card.get('title', '')}</b>"
                      f" 来源：{card.get('rule') or ''} · {when(card.get('createdAt'))}")
        head.setWordWrap(True)
        box.addWidget(head)
        text = QLabel(card.get("text", ""))
        text.setWordWrap(True)
        box.addWidget(text)
        if card.get("result"):
            result = QLabel(f"已处理：{card['result']}")
            result.setProperty("role", "secondary")
            result.setWordWrap(True)
            box.addWidget(result)

        options = card.get("options") or []
        if options:
            row = QHBoxLayout()
            for index, option in enumerate(options):
                label = f"{option}（推荐）" if index == card.get("recommend") else option
                button = PushButton(label)
                button.setCheckable(True)
                button.clicked.connect(lambda _=False, i=index: self.answer(choice=i))
                row.addWidget(button)
                self.option_buttons.append(button)
                self._option_labels.append(label)
            row.addStretch()
            box.addLayout(row)
            free = QHBoxLayout()
            self.free_input = LineEdit()
            self.free_input.setPlaceholderText("或者写你自己的话")
            self.free_input.returnPressed.connect(lambda: self.answer(text=self.free_input.text().strip()))
            self.send_button = PrimaryPushButton(FluentIcon.SEND, "发送")
            self.send_button.clicked.connect(lambda: self.answer(text=self.free_input.text().strip()))
            free.addWidget(self.free_input, 1)
            free.addWidget(self.send_button)
            box.addLayout(free)

        self.error_label = QLabel("")
        self.error_label.setProperty("role", "bad")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        box.addWidget(self.error_label)

        close_row = QHBoxLayout()
        self.resolve_button = PushButton(FluentIcon.ACCEPT, "结案")
        self.resolve_button.clicked.connect(self.resolve)
        close_row.addWidget(self.resolve_button)
        close_row.addStretch()
        box.addLayout(close_row)

    def _show_pressed(self, choice):
        """点中的选项立刻呈现按下态；其余入口锁住，防止重复提交。"""
        for index, button in enumerate(self.option_buttons):
            if index == choice:
                button.setChecked(True)
                button.setDown(True)
                button.setText(f"✓ {self._option_labels[index]}")
                button.setProperty("chosen", True)
                button.style().unpolish(button)
                button.style().polish(button)
            else:
                button.setEnabled(False)
        self.resolve_button.setEnabled(False)
        if hasattr(self, "free_input"):
            self.free_input.setEnabled(False)
            self.send_button.setEnabled(False)

    def _reset_pressed(self):
        """发送失败时把卡片恢复成可重试。"""
        for index, button in enumerate(self.option_buttons):
            button.setDown(False)
            button.setChecked(False)
            button.setText(self._option_labels[index])
            button.setProperty("chosen", False)
            button.setEnabled(True)
            button.style().unpolish(button)
            button.style().polish(button)
        self.resolve_button.setEnabled(True)
        if hasattr(self, "free_input"):
            self.free_input.setEnabled(True)
            self.send_button.setEnabled(True)
        self._answered = False

    def answer(self, choice=None, text=None):
        if self._answered:
            # 再点已选中的按钮时把按下态补回来，但不重复发送。
            if choice is not None:
                self._show_pressed(choice)
            return
        if choice is None and not text:
            return
        self._answered = True
        if choice is not None:
            self._show_pressed(choice)
        else:
            for button in self.option_buttons:
                button.setEnabled(False)
            self.resolve_button.setEnabled(False)
            if hasattr(self, "free_input"):
                self.free_input.setEnabled(False)
                self.send_button.setEnabled(False)

        window = self.window
        card_id = self.card["id"]
        key = window.channel_key()
        # 通道身份答题必须自报 by/ref：by 要在通道 answerers 里，ref 要和送达时登记的一致。
        secret = env.assistant_secret() or {}
        by = secret.get("channel") or env.CHANNEL
        ref = self.card.get("ref") or f"{env.CHANNEL}-{card_id}"

        def do():
            return window.hub.answer(key, card_id, choice=choice, text=text, by=by, ref=ref)

        def done(_):
            self.setDisabled(True)
            self.setProperty("role", "card-answered")
            self.window.flash(f"已答卡片 #{card_id}")
            window.in_background(window.refresh_state)
            self.deleteLater()

        def failed(message):
            self._reset_pressed()
            self.error_label.setText(f"没发出去：{message}")
            self.error_label.show()
            window.flash(f"没发出去：{message}")

        window.in_background(do, on_done=done, on_error=failed)

    def resolve(self):
        if self._resolving:
            return
        reason, ok = QInputDialog.getText(
            self, "结案", f"结案理由（可不填，默认「{DEFAULT_RESOLVE_REASON}」）：")
        if not ok:
            return
        reason = reason.strip() or DEFAULT_RESOLVE_REASON
        self._resolving = True
        self.resolve_button.setEnabled(False)
        window = self.window
        card_id = self.card["id"]

        def do():
            return window.hub.resolve(window.config["owner"], card_id, reason)

        def done(_):
            window.flash(f"卡片 #{card_id} 已结案")
            window.in_background(window.refresh_state)
            self.deleteLater()

        def failed(message):
            self._resolving = False
            self.resolve_button.setEnabled(True)
            self.error_label.setText(f"没结案：{message}")
            self.error_label.show()
            window.flash(f"没结案：{message}")

        window.in_background(do, on_done=done, on_error=failed)


class Inbox(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.known = set()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)
        layout.addWidget(QLabel("等你拍板（点选项，或写你自己的话）"))
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.cards_host = QWidget()
        self.cards_layout = QVBoxLayout(self.cards_host)
        self.cards_layout.setContentsMargins(4, 4, 4, 4)
        self.cards_layout.setSpacing(4)
        self.cards_layout.addStretch()
        self.scroll.setWidget(self.cards_host)
        layout.addWidget(self.scroll, 3)
        layout.addWidget(QLabel("最近处理"))
        self.recent = CompactTable()
        self.recent.setColumnCount(3)
        self.recent.setHorizontalHeaderLabels(["标题", "状态", "时间"])
        self.recent.setEditTriggers(CompactTable.NoEditTriggers)
        self.recent.verticalHeader().setVisible(False)
        layout.addWidget(self.recent, 2)

    def add_card(self, card):
        if card.get("id") in self.known:
            return
        self.known.add(card["id"])
        self.cards_layout.insertWidget(0, CardFrame(self.window, card))
        self.refresh_title()

    def open_count(self):
        return self.cards_layout.count() - 1  # 末尾有个 stretch

    def refresh_title(self):
        count = self.open_count()
        self.window.tabs.setTabText(1, f"收件箱（{count}）" if count else "收件箱")

    def refresh_recent(self, state):
        self.refresh_title()
        rows = [c for c in state.get("recentCards", []) if c.get("state") != "open"][:10]
        self.recent.setRowCount(len(rows))
        for row, card in enumerate(rows):
            if card.get("state") in ("decided", "done"):
                status = card.get("answer") or "已答"
            else:
                status = card.get("state", "")
            for col, text in enumerate([card.get("title", ""), status,
                                        when(card.get("closedAt") or card.get("decidedAt") or card.get("createdAt"))]):
                self.recent.setItem(row, col, QTableWidgetItem(text))
