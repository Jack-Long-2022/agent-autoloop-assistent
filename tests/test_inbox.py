# 收件箱交互契约：点选项即按下并自动发送（带 by/ref）、失败可重试、结案理由可留空。
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication(sys.argv)

from assistant.ui import inbox  # noqa: E402


class StubWindow:
    config = {"owner": "owner-key"}
    state = {}

    def __init__(self, auto_done=True):
        self.hub = MagicMock()
        self.auto_done = auto_done  # False 用来停在「已点下、网络还没回」的中间态

    def channel_key(self):
        return "channel-key"

    def in_background(self, fn, on_done=None, on_error=None):
        if not self.auto_done:
            fn()
            return None
        try:
            result = fn()
        except Exception as error:
            if on_error:
                on_error(str(error))
            return None
        if on_done:
            on_done(result)
        return result

    def flash(self, *args, **kwargs):
        pass

    def refresh_state(self):
        return {}


CARD = {
    "id": 7,
    "title": "试跑：选一个颜色",
    "text": "选哪个都行",
    "options": ["蓝色", "绿色"],
    "ref": None,  # 首次投递时卡片里还没有 ref，要用通道约定补上
}


class CardInteractions(unittest.TestCase):
    def setUp(self):
        self.window = StubWindow()
        patcher = patch.object(inbox.env, "assistant_secret",
                               return_value={"channel": "assistant", "key": "channel-key"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.frame = inbox.CardFrame(self.window, dict(CARD))

    def test_option_click_shows_pressed_and_sends_immediately(self):
        self.window.auto_done = False  # 停在请求在途的瞬间，此时按下态应该可见
        blue, green = self.frame.option_buttons
        blue.click()
        self.window.hub.answer.assert_called_once_with(
            "channel-key", 7, choice=0, text=None, by="assistant", ref="assistant-7")
        self.assertTrue(blue.isChecked())
        self.assertTrue(blue.isDown())
        self.assertIn("蓝色", blue.text())
        self.assertIn("✓", blue.text())
        self.assertFalse(green.isEnabled())
        self.assertFalse(self.frame.free_input.isEnabled())

    def test_second_click_does_not_send_twice_but_keeps_pressed(self):
        blue, green = self.frame.option_buttons
        blue.click()
        green.setEnabled(True)  # 模拟外部重新启用，界面仍要挡住第二次提交
        green.click()
        self.assertEqual(self.window.hub.answer.call_count, 1)

    def test_failed_send_restores_buttons_and_shows_error(self):
        self.window.hub.answer.side_effect = RuntimeError("HTTP 401：这个人不能回答这张卡片")
        blue, green = self.frame.option_buttons
        blue.click()
        self.assertFalse(blue.isChecked())
        self.assertFalse(blue.isDown())
        self.assertNotIn("✓", blue.text())
        self.assertTrue(green.isEnabled())
        self.assertTrue(self.frame.free_input.isEnabled())
        self.assertIn("HTTP 401", self.frame.error_label.text())

    def test_free_text_send_uses_same_channel_identity(self):
        self.frame.free_input.setText("都不选，换个思路")
        self.frame.send_button.click()
        self.window.hub.answer.assert_called_once_with(
            "channel-key", 7, choice=None, text="都不选，换个思路",
            by="assistant", ref="assistant-7")

    def test_resolve_with_blank_reason_uses_default(self):
        with patch.object(inbox.QInputDialog, "getText", return_value=("", True)):
            self.frame.resolve()
        self.window.hub.resolve.assert_called_once_with("owner-key", 7, inbox.DEFAULT_RESOLVE_REASON)

    def test_resolve_with_typed_reason_keeps_it(self):
        with patch.object(inbox.QInputDialog, "getText", return_value=("  先收着  ", True)):
            self.frame.resolve()
        self.window.hub.resolve.assert_called_once_with("owner-key", 7, "先收着")

    def test_resolve_cancel_does_nothing(self):
        with patch.object(inbox.QInputDialog, "getText", return_value=("", False)):
            self.frame.resolve()
        self.window.hub.resolve.assert_not_called()


if __name__ == "__main__":
    unittest.main()
