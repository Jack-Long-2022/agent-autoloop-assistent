# 中台 HTTP 客户端契约：URL 拼装、Bearer、三种身份、错误映射。
# mock urlopen，不发真实请求。
import io
import json
import unittest
import urllib.error
from unittest.mock import MagicMock, patch

from assistant import api


def _response(text):
    handle = MagicMock()
    handle.read.return_value = text.encode("utf-8")
    handle.__enter__ = MagicMock(return_value=handle)
    handle.__exit__ = MagicMock(return_value=False)
    return handle


class HubContract(unittest.TestCase):
    def setUp(self):
        self.hub = api.Hub("http://hub.local/")
        patcher = patch.object(api.urllib.request, "urlopen", return_value=_response("{}"))
        self.urlopen = patcher.start()
        self.addCleanup(patcher.stop)

    def _last_request(self):
        return self.urlopen.call_args.args[0]

    def test_state_is_bearer_get(self):
        self.hub.state("owner-key")
        request = self._last_request()
        self.assertEqual(request.full_url, "http://hub.local/v1/state")
        self.assertEqual(request.get_header("Authorization"), "Bearer owner-key")
        self.assertEqual(request.get_method(), "GET")
        self.assertEqual(self.urlopen.call_args.kwargs["timeout"], 15)

    def test_rule_action_quotes_name_and_posts_body(self):
        self.hub.rule_action("owner", "开发 拷问", "pause", {"x": 1})
        request = self._last_request()
        self.assertIn("/v1/rules/%E5%BC%80%E5%8F%91%20%E6%8B%B7%E9%97%AE/pause", request.full_url)
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(json.loads(request.data.decode()), {"x": 1})
        self.assertEqual(request.get_header("Content-type"), "application/json")

    def test_emit_uses_source_key_identity(self):
        self.hub.emit("source-key", {"type": "dev.start"})
        request = self._last_request()
        self.assertEqual(request.full_url, "http://hub.local/v1/events")
        self.assertEqual(request.get_header("Authorization"), "Bearer source-key")

    def test_answer_omits_empty_fields(self):
        self.hub.answer("channel-key", "card-1", text="好的")
        request = self._last_request()
        self.assertEqual(json.loads(request.data.decode()), {"text": "好的"})

    def test_answer_sends_channel_identity(self):
        # 通道 key 答题必须带 by/ref，否则中台 401「这个人不能回答这张卡片」。
        self.hub.answer("channel-key", 42, choice=0, by="assistant", ref="assistant-42")
        request = self._last_request()
        self.assertEqual(request.full_url, "http://hub.local/v1/cards/42/answer")
        self.assertEqual(json.loads(request.data.decode()),
                         {"choice": 0, "by": "assistant", "ref": "assistant-42"})

    def test_next_card_long_poll_timeout(self):
        self.hub.next_card("channel-key", wait=5)
        self.assertEqual(self.urlopen.call_args.kwargs["timeout"], 35)
        self.assertIn("wait=5", self._last_request().full_url)


class CallErrors(unittest.TestCase):
    def test_empty_body_returns_empty_dict(self):
        with patch.object(api.urllib.request, "urlopen", return_value=_response("")):
            self.assertEqual(api._call("http://h", "GET", "/x", "k"), {})

    def test_http_error_maps_to_api_error_with_server_message(self):
        body = json.dumps({"error": "参数错了"}, ensure_ascii=False).encode("utf-8")
        error = urllib.error.HTTPError("http://h/x", 400, "bad", {}, io.BytesIO(body))
        with patch.object(api.urllib.request, "urlopen", side_effect=error):
            with self.assertRaises(api.ApiError) as ctx:
                api._call("http://h", "GET", "/x", "k")
        self.assertEqual(ctx.exception.status, 400)
        self.assertEqual(ctx.exception.body, "参数错了")
        self.assertIn("HTTP 400", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
