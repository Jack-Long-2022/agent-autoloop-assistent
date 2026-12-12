# 手动验收用的截图脚本：起主窗口，依次切到指定 tab 各截一张图后退出。
# 用法：python tests/manual_shot.py [tab序号…]（默认 0-6 全部；保存到桌面）
import sys
import os
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
THEME = Path(__file__).resolve().parents[1] / "theme.qss"

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from qfluentwidgets import Theme, setTheme

from assistant.ui.main_window import MainWindow

OUT = os.path.join(os.path.expanduser("~"), "Desktop")


def main():
    wanted = [int(a) for a in sys.argv[1:]] or list(range(7))
    app = QApplication(sys.argv)
    setTheme(Theme.LIGHT)
    app.setStyleSheet(THEME.read_text(encoding="utf-8") if THEME.exists() else "")
    window = MainWindow()
    window.show()
    queue = list(wanted)

    def snap_next():
        if not queue:
            app.quit()
            return
        index = queue.pop(0)
        window.tabs.setCurrentIndex(index)
        label = window.tabs.tabText(index).replace("（", "_").replace("）", "")
        QTimer.singleShot(2500, lambda: (window.grab().save(f"{OUT}/assistant-tab{index}-{label}.png"),
                                         print(f"tab{index}-{label} 已截"),
                                         snap_next()))

    QTimer.singleShot(2500, snap_next)  # 先等首屏 state 加载
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
