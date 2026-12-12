# 闭环验收：起主窗口（通道线程自动跑）→ 发一条 try.idea 测试事件 → 等卡片进收件箱
# → 截图 → 模拟点第一个选项 → 等 25 秒截看板看轮次收尾。全程只动「试一下」规则。
import os
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
THEME = Path(__file__).resolve().parents[1] / "theme.qss"

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from qfluentwidgets import Theme, setTheme

from assistant.ui.inbox import CardFrame
from assistant.ui.main_window import MainWindow

OUT = os.path.join(os.path.expanduser("~"), "Desktop")
DEADLINE = time.time() + 360  # 最多等 6 分钟出卡


def main():
    app = QApplication(sys.argv)
    setTheme(Theme.LIGHT)
    app.setStyleSheet(THEME.read_text(encoding="utf-8") if THEME.exists() else "")
    window = MainWindow()
    window.show()

    def send_event():
        event = {"id": str(uuid.uuid4()), "type": "try.idea", "subject": "20261206-06",
                 "summary": "图形工具验收：通道收卡闭环测试"}
        window.in_background(lambda: window.hub.emit(window.config["source_key"], event),
                             on_done=lambda r: print("事件已发：", r))
        QTimer.singleShot(5000, wait_card)

    def wait_card():
        if window.inbox.open_count() > 0:
            window.tabs.setCurrentIndex(1)
            QTimer.singleShot(800, shot_inbox)
        elif time.time() > DEADLINE:
            print("超时：没等到卡片")
            window.grab().save(f"{OUT}/assistant-inbox-timeout.png")
            app.quit()
        else:
            QTimer.singleShot(5000, wait_card)

    def shot_inbox():
        window.grab().save(f"{OUT}/assistant-inbox-card.png")
        print("inbox-card 已截")
        QTimer.singleShot(1200, click_choice)

    def click_choice():
        frame = window.inbox.cards_layout.itemAt(0).widget()
        if isinstance(frame, CardFrame):
            frame.answer(choice=0)
            print("已点第一个选项")
        QTimer.singleShot(25000, shot_dashboard)

    def shot_dashboard():
        window.tabs.setCurrentIndex(0)
        window.grab().save(f"{OUT}/assistant-after-answer.png")
        print("after-answer 已截")
        app.quit()

    QTimer.singleShot(4000, send_event)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
