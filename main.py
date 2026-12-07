# agent-autoloop 助手：独立的单人图形操作台。拷到任何装了 agent-autoloop 的电脑，
# 装好 Python 3.9+ 和 PySide6（pip install -r requirements.txt）后 python main.py 即用。
import sys

from PySide6.QtWidgets import QApplication

from assistant.ui.main_window import MainWindow


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("agent-autoloop 助手")
    app.setStyleSheet("""
        QWidget { font-size: 13px; }
        QPlainTextEdit { font-family: Consolas, 'Courier New', monospace; }
    """)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
