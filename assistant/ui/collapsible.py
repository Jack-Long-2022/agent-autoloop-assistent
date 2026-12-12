"""可折叠区块：点标题收起/展开，展开的那块自动吃满剩余空间。Fluent 版。"""
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QVBoxLayout, QWidget
from qfluentwidgets import FluentIcon, PushButton


class Collapsible(QWidget):
    toggled = Signal(bool)

    def __init__(self, title, expanded=True):
        super().__init__()
        self._title = title
        self.header = PushButton(title)
        self.header.setProperty("role", "section")
        self.header.setCheckable(True)
        self.header.setChecked(expanded)
        self.header.clicked.connect(self._on_clicked)

        body_box = QVBoxLayout()
        body_box.setContentsMargins(0, 0, 0, 0)
        body_box.setSpacing(0)
        self.body = QWidget()
        self.body.setLayout(body_box)

        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        box.addWidget(self.header)
        box.addWidget(self.body)

        self._on_clicked()

    def content_layout(self):
        return self.body.layout()

    def is_expanded(self):
        return self.header.isChecked()

    def _on_clicked(self):
        expanded = self.header.isChecked()
        # FluentIcon 是资源枚举，文字开关用 ▾/▸ 最稳；图标留给主按钮。
        self.header.setText(("▾ " if expanded else "▸ ") + self._title)
        self.body.setVisible(expanded)
        self.toggled.emit(expanded)
