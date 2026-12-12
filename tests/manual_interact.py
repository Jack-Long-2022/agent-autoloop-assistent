# 手动验收的交互脚本：起主窗口，模拟「命令台跑 status」和「想法预演」，截图后退出。
# 只做只读操作（status 不碰库；emit --dry-run 纯本地不连中台）。
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
THEME = Path(__file__).resolve().parents[1] / "theme.qss"

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from qfluentwidgets import Theme, setTheme

from assistant.ui.main_window import MainWindow

OUT = os.path.join(os.path.expanduser("~"), "Desktop")


def main():
    app = QApplication(sys.argv)
    setTheme(Theme.LIGHT)
    app.setStyleSheet(THEME.read_text(encoding="utf-8") if THEME.exists() else "")
    window = MainWindow()
    window.show()

    def run_status():
        window.tabs.setCurrentIndex(5)
        window.desk.input.setText("agent-autoloop status")
        window.desk.run()
        QTimer.singleShot(9000, shot_desk)

    def shot_desk():
        window.grab().save(f"{OUT}/assistant-desk-status.png")
        print("desk-status 已截")
        QTimer.singleShot(300, run_idea)

    def run_idea():
        window.tabs.setCurrentIndex(2)
        window.idea.type_input.setText("try.idea")
        window.idea.summary_input.setText("图形工具验收：预演一次")
        window.idea.submit(True)
        QTimer.singleShot(9000, shot_idea)

    def shot_idea():
        window.grab().save(f"{OUT}/assistant-idea-dry.png")
        print("idea-dry 已截")
        app.quit()

    QTimer.singleShot(3000, run_status)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
