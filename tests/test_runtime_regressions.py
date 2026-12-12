# 启动/点击/编码的回归测试：不连中台、不写用户数据。
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QListView, QTableView, QTreeView  # noqa: E402

from assistant import api  # noqa: E402
from assistant.ui.dashboard import readable  # noqa: E402


class RuntimeRegressions(unittest.TestCase):
    def test_focus_filter_never_repolishes_table_or_tree_views(self):
        # PySide6 6.12 + qfluentwidgets 的 TableWidget 在焦点事件里 unpolish/polish
        # 会原生段错误；焦点态只给文本输入类做。
        import main
        self.assertFalse(any(issubclass(view, main._FOCUSABLE)
                             for view in (QTableView, QTreeView, QListView)))

    def test_generated_theme_has_no_unknown_qss_properties(self):
        text = (ROOT / "theme.qss").read_text(encoding="utf-8")
        self.assertNotIn("show-drop-indicator", text)
        self.assertIn("[focused=\"true\"]", text)

    def test_pipeline_prints_utf8_when_stdout_is_redirected(self):
        script = ROOT / "tools" / "wechat_article" / "pipeline.py"
        with tempfile.TemporaryDirectory() as directory:
            article = Path(directory) / "article.md"
            article.write_text("# 测试标题\n\n这是一段正文，用来验证输出编码。\n", encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(script), "blocks", "--path", str(article)],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True,
            )
            self.assertIn("验证输出编码".encode("utf-8"), result.stdout)
            result.stdout.decode("utf-8")  # 必须是合法 UTF-8，不能是 GBK

    def test_unrecoverable_mojibake_shows_a_hint_instead_of_black_boxes(self):
        self.assertIn("编码异常", readable("û\ufffd\ufffd"))
        self.assertEqual(readable("扫到 0 个文件"), "扫到 0 个文件")

    def test_stop_run_calls_cancel_endpoint(self):
        calls = []
        with patch.object(api, "_call", side_effect=lambda *args: calls.append(args) or {}):
            api.Hub("http://example.test").stop_run("owner", 42)
        self.assertEqual(calls[0][1:4], ("POST", "/v1/runs/42/cancel", "owner"))


if __name__ == "__main__":
    unittest.main()
