# 密钥管家：四类访问密钥的增删查，全走官方 CLI（key list / key new / key remove）。
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout,
                               QLabel, QMessageBox,
                               QTableWidgetItem, QVBoxLayout, QWidget)
from qfluentwidgets import FluentIcon, LineEdit, PrimaryPushButton, PushButton

from .. import cli
from .compact_table import CompactTable

KINDS = ["source", "worker", "channel", "owner"]


class Keys(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)
        layout.addWidget(QLabel("访问密钥（secrets.env 和外部系统凭据不在这里，改那些用命令行；新发的密钥只显示这一次，存好）"))
        self.table = CompactTable()
        self.table.setColumnCount(4)
        self.table.setHorizontalHeaderLabels(["种类", "名字", "创建时间", ""])
        self.table.setEditTriggers(CompactTable.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        layout.addWidget(self.table, 1)
        actions = QHBoxLayout()
        refresh = PushButton(FluentIcon.BRUSH, "刷新")
        refresh.clicked.connect(self.refresh)
        new_key = PrimaryPushButton(FluentIcon.ADD, "新发一把")
        new_key.clicked.connect(self.new_key)
        actions.addWidget(refresh)
        actions.addWidget(new_key)
        actions.addStretch()
        layout.addLayout(actions)
        self.refresh()

    def refresh(self):
        def do():
            return cli.capture(["agent-autoloop", "key", "list"])

        def done(pair):
            code, out, err = pair
            rows = []
            if code == 0:
                for line in out.splitlines():
                    parts = line.split()
                    if len(parts) >= 2:
                        rows.append((parts[0], parts[1], " ".join(parts[2:])))
            else:
                self.window.flash(f"读不到密钥清单：{err or out}")
            self.table.setRowCount(len(rows))
            for row, values in enumerate(rows):
                for col, text in enumerate(values):
                    self.table.setItem(row, col, QTableWidgetItem(text))
                remove = PushButton(FluentIcon.DELETE, "作废")
                remove.clicked.connect(lambda _=False, kind=values[0], name=values[1]: self.remove(kind, name))
                self.table.setCellWidget(row, 3, remove)

        self.window.in_background(do, on_done=done)

    def new_key(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("新发一把密钥")
        form = QFormLayout(dialog)
        kind = QComboBox()
        kind.addItems(KINDS)
        name = LineEdit()
        name.setPlaceholderText("小写字母、数字、连字符，比如 gitee2")
        form.addRow("种类", kind)
        form.addRow("名字", name)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QDialog.Accepted or not name.text().strip():
            return
        self.window.in_background(
            lambda: cli.key_new(kind.currentText(), name.text().strip()),
            on_done=lambda pair: self.show_new_key(kind.currentText(), name.text().strip(), pair))

    def show_new_key(self, kind, name, pair):
        key, error = pair
        self.refresh()
        if not key:
            self.window.flash(f"没发成：{error}")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(f"新密钥 {kind}:{name}")
        form = QFormLayout(dialog)
        box = LineEdit(key)
        box.setReadOnly(True)
        form.addRow("只显示这一次，存好：", box)
        copy = PushButton(FluentIcon.COPY, "复制")
        def do_copy():
            QGuiApplication.clipboard().setText(key)
            copy.setText("已复制")
        copy.clicked.connect(do_copy)
        form.addRow(copy)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok)
        buttons.accepted.connect(dialog.accept)
        form.addRow(buttons)
        dialog.exec()

    def remove(self, kind, name):
        if QMessageBox.question(self, "作废密钥", f"作废 {kind}「{name}」？用它的一切立即失效。"
                              ) != QMessageBox.Yes:
            return

        def do():
            return cli.capture(["agent-autoloop", "key", "remove", kind, name])

        def done(pair):
            code, out, err = pair
            self.window.flash("已作废。" if code == 0 else f"没作废：{err or out}")
            self.refresh()

        self.window.in_background(do, on_done=done)
