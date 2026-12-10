# agent-autoloop 助手：独立的单人图形操作台。拷到任何装了 agent-autoloop 的电脑，
# 装好 Python 3.9+ 和 PySide6（pip install -r requirements.txt）后 python main.py 即用。
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication
from qfluentwidgets import Theme, setTheme

from assistant.ui.main_window import MainWindow


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("agent-autoloop 助手")
    # Fluent 形态必须在 QSS 语义色之前装载，顺序反了样式会被覆盖。
    setTheme(Theme.LIGHT)
    theme = Path(__file__).resolve().parent / "theme.qss"
    if theme.exists():
        app.setStyleSheet(theme.read_text(encoding="utf-8"))
    window = MainWindow()
    window.setObjectName("app")
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
