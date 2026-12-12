# 本机环境读取：路径派生、config/密钥解析、healthz 判定。
# 全部把 HOME 指到临时目录、mock 掉网络，不读用户真实配置。
import json
import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from assistant import env


class EnvPaths(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = patch.object(env, "HOME", self.tmp.name)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_paths_derive_from_home(self):
        self.assertEqual(env.config_file(), os.path.join(self.tmp.name, "config.json"))
        self.assertEqual(env.rules_file(), os.path.join(self.tmp.name, "rules.json"))
        self.assertEqual(env.secret_file(), os.path.join(self.tmp.name, "assistant.json"))
        self.assertIn("agent-autoloop.cmd", env.cli_entry())
        self.assertTrue(env.cli_main().endswith(os.path.join("cli", "main.ts")))

    def _write_config(self, data):
        with open(env.config_file(), "w", encoding="utf-8") as handle:
            json.dump(data, handle)

    def test_hub_config_with_url_and_source(self):
        self._write_config({
            "url": "http://127.0.0.1:8787", "owner": "me",
            "source": {"name": "gitee", "key": "sk-1"},
        })
        self.assertEqual(env.hub_config(), {
            "url": "http://127.0.0.1:8787", "owner": "me",
            "source_name": "gitee", "source_key": "sk-1",
        })

    def test_hub_config_falls_back_to_listen_and_defaults(self):
        self._write_config({"hub": {"listen": "0.0.0.0:9999"}})
        cfg = env.hub_config()
        self.assertEqual(cfg["url"], "http://0.0.0.0:9999")
        self.assertEqual(cfg["source_name"], "local")
        self.assertIsNone(cfg["source_key"])

    def test_hub_config_missing_or_broken_returns_none(self):
        self.assertIsNone(env.hub_config())  # 文件不存在
        self._write_config({"owner": "me"})  # 没 url
        self.assertIsNone(env.hub_config())
        with open(env.config_file(), "w", encoding="utf-8") as handle:
            handle.write("{bad")
        self.assertIsNone(env.hub_config())

    def test_assistant_secret(self):
        self.assertIsNone(env.assistant_secret())
        with open(env.secret_file(), "w", encoding="utf-8") as handle:
            json.dump({"channel": "assistant", "key": "kk"}, handle)
        self.assertEqual(env.assistant_secret()["key"], "kk")


class Healthz(unittest.TestCase):
    def _response(self, text):
        cm = MagicMock()
        cm.__enter__.return_value.read.return_value = text.encode("utf-8")
        return cm

    def test_ok_true_only(self):
        with patch.object(env.urllib.request, "urlopen",
                          return_value=self._response('{"ok": true}')) as call:
            self.assertTrue(env.healthz("http://h/"))
        self.assertEqual(call.call_args.args[0], "http://h/healthz")

        with patch.object(env.urllib.request, "urlopen",
                          return_value=self._response('{"ok": false}')):
            self.assertFalse(env.healthz("http://h"))

    def test_network_error_is_false(self):
        with patch.object(env.urllib.request, "urlopen", side_effect=OSError("down")):
            self.assertFalse(env.healthz("http://h"))


if __name__ == "__main__":
    unittest.main()
