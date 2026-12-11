# agent-autoloop 助手：独立的单人图形操作台。拷到任何装了 agent-autoloop 的电脑，
# 装好 Python 3.9+ 和 PySide6（pip install -r requirements.txt）后 python main.py 即用。
import sys
from pathlib import Path

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import (QApplication, QComboBox, QDoubleSpinBox, QLineEdit, QListView,
                               QPlainTextEdit, QSpinBox, QTableView, QTextEdit, QTreeView)
from qfluentwidgets import Theme, setTheme

from assistant.ui.main_window import MainWindow

# Qt 的 QSS 不支持 :focus 伪状态（实测写了不生效），改用动态属性把焦点态交给 QSS。
_FOCUSABLE = (QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QTextEdit,
              QTableView, QTreeView, QListView)


class FocusIndicator(QObject):
    def eventFilter(self, obj, event):
        if isinstance(obj, _FOCUSABLE) and event.type() in (QEvent.FocusIn, QEvent.FocusOut):
            obj.setProperty("focused", "true" if event.type() == QEvent.FocusIn else "false")
            obj.style().unpolish(obj)
            obj.style().polish(obj)
        return False


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("agent-autoloop 助手")
    # Fluent 形态必须在 QSS 语义色之前装载，顺序反了样式会被覆盖。
    setTheme(Theme.LIGHT)
    theme = Path(__file__).resolve().parent / "theme.qss"
    if theme.exists():
        app.setStyleSheet(theme.read_text(encoding="utf-8"))
    app.installEventFilter(FocusIndicator(app))
    window = MainWindow()
    window.setObjectName("app")
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
