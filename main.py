# agent-autoloop 助手：独立的单人图形操作台。拷到任何装了 agent-autoloop 的电脑，
# 装好 Python 3.9+ 和 PySide6（pip install -r requirements.txt）后 python main.py 即用。
import sys
from pathlib import Path

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import (QApplication, QComboBox, QDoubleSpinBox, QLineEdit,
                               QPlainTextEdit, QSpinBox, QTextEdit)
from qfluentwidgets import Theme, setTheme
from shiboken6 import isValid

from assistant.ui.main_window import MainWindow

# Qt 的 QSS 不支持 :focus 伪状态（实测写了不生效），改用动态属性把焦点态交给 QSS。
# 只对文本输入类重刷样式：PySide6 6.12 + Fluent TableWidget/TreeView 在焦点事件里
# unpolish/polish 会触发原生段错误（点「看规则」再切页可稳定复现）。
_FOCUSABLE = (QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QTextEdit)


class FocusIndicator(QObject):
    def eventFilter(self, obj, event):
        if isinstance(obj, _FOCUSABLE) and event.type() in (QEvent.FocusIn, QEvent.FocusOut):
            obj.setProperty("focused", "true" if event.type() == QEvent.FocusIn else "false")
            if isValid(obj):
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
