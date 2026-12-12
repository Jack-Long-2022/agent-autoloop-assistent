# 手动验收：把优化后的规则画布截一张图，看分页/折叠/面板是否真的画对。
# 用法：QT_QPA_PLATFORM=offscreen python tests/manual_rule_canvas_shot.py
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ROOT = Path(__file__).resolve().parents[1]
THEME = ROOT / "theme.qss"
OUT = ROOT / "docs" / "screenshots" / "assistant-rule-canvas-optimized.png"

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtGui import QFont  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from qfluentwidgets import Theme, setTheme  # noqa: E402

from assistant.ui.main_window import MainWindow  # noqa: E402


def run(tmp):
    app = QApplication(sys.argv)
    app.setFont(QFont("Microsoft YaHei", 12))
    setTheme(Theme.LIGHT)
    if THEME.exists():
        app.setStyleSheet(THEME.read_text(encoding="utf-8"))
    with patch("assistant.workspaces.workspaces_file",
               return_value=str(Path(tmp) / "rules.workspaces.json")):
        window = MainWindow()
        window.setObjectName("app")
        window.resize(1600, 1000)
        window.tabs.setCurrentIndex(3)
        window.rules.load_sample()
        if window.rules.group_tabs.count() > 1:
            window.rules.group_tabs.setCurrentIndex(1)
        window.show()

        def snap():
            window.rules.fit_all()
            app.processEvents()
            OUT.parent.mkdir(parents=True, exist_ok=True)
            window.grab().save(str(OUT))
            print(f"画布截图已存：{OUT}")
            app.quit()

        QTimer.singleShot(1800, snap)
        app.exec()


def main():
    with tempfile.TemporaryDirectory() as tmp:
        run(tmp)


if __name__ == "__main__":
    main()
