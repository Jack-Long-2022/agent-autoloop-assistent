# 收件箱：通道线程推来的开卡等你拍板（选项 / 自己的话 / 结案）；答完的进「最近处理」。
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QPlainTextEdit, QPushButton, QScrollArea, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from .dashboard import when


class CardFrame(QFrame):
    def __init__(self, window, card):
        super().__init__()
        self.window = window
        self.card = card
        self.setStyleSheet("QFrame { border: 1px solid #ddd; border-radius: 8px; }")
        box = QVBoxLayout(self)

        head = QLabel(f"<b>{card.get('title', '')}</b>"
                      f" <span style='color:#888'>来源：{card.get('rule') or ''} · {when(card.get('createdAt'))}</span>")
        head.setWordWrap(True)
        box.addWidget(head)
        text = QLabel(card.get("text", ""))
        text.setWordWrap(True)
        box.addWidget(text)
        if card.get("result"):
            result = QLabel(f"已处理：{card['result']}")
            result.setStyleSheet("color:#888;")
            result.setWordWrap(True)
            box.addWidget(result)

        options = card.get("options") or []
        if options:
            row = QHBoxLayout()
            for index, option in enumerate(options):
                button = QPushButton(f"{option}（推荐）" if index == card.get("recommend") else option)
                button.clicked.connect(lambda _=False, i=index: self.answer(choice=i))
                row.addWidget(button)
            row.addStretch()
            box.addLayout(row)
            free = QHBoxLayout()
            self.free_input = QLineEdit()
            self.free_input.setPlaceholderText("或者写你自己的话")
            self.free_input.returnPressed.connect(lambda: self.answer(text=self.free_input.text().strip()))
            send = QPushButton("发送")
            send.clicked.connect(lambda: self.answer(text=self.free_input.text().strip()))
            free.addWidget(self.free_input, 1)
            free.addWidget(send)
            box.addLayout(free)

        close_row = QHBoxLayout()
        resolve = QPushButton("结案")
        resolve.clicked.connect(self.resolve)
        close_row.addWidget(resolve)
        close_row.addStretch()
        box.addLayout(close_row)

    def answer(self, choice=None, text=None):
        if choice is None and not text:
            return
        window = self.window
        card_id = self.card["id"]
        key = window.channel_key()

        def do():
            return window.hub.answer(key, card_id, choice=choice, text=text)

        def done(_):
            self.setDisabled(True)
            self.setStyleSheet("QFrame { border: 1px solid #ccc; border-radius: 8px; background:#f7f7f7; }")
            self.window.flash(f"已答卡片 #{card_id}")
            window.in_background(window.refresh_state)
            self.deleteLater()

        window.in_background(do, on_done=done)

    def resolve(self):
        reason, ok = QInputDialog.getText(self, "结案", "结案理由（必填）：")
        if not ok or not reason.strip():
            return
        window = self.window
        card_id = self.card["id"]

        def do():
            return window.hub.resolve(window.config["owner"], card_id, reason.strip())

        def done(_):
            window.flash(f"卡片 #{card_id} 已结案")
            window.in_background(window.refresh_state)
            self.deleteLater()

        window.in_background(do, on_done=done)


class Inbox(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.known = set()
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("等你拍板（点选项，或写你自己的话）"))
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.cards_host = QWidget()
        self.cards_layout = QVBoxLayout(self.cards_host)
        self.cards_layout.addStretch()
        self.scroll.setWidget(self.cards_host)
        layout.addWidget(self.scroll, 3)
        layout.addWidget(QLabel("最近处理"))
        self.recent = QTableWidget(0, 3)
        self.recent.setHorizontalHeaderLabels(["标题", "状态", "时间"])
        self.recent.setEditTriggers(QTableWidget.NoEditTriggers)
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
