# 中台 HTTP 客户端：owner / source / channel 三种身份都是 Bearer，一份调用逻辑。
# 密钥由调用方传入（见 env.hub_config / env.assistant_secret），本模块不读文件。
import json
import urllib.error
import urllib.request
from urllib.parse import quote


class ApiError(Exception):
    def __init__(self, status, body):
        super().__init__(f"HTTP {status}：{body}")
        self.status = status
        self.body = body


def _call(url, method, path, key, body=None, timeout=30):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    request = urllib.request.Request(url.rstrip("/") + path, data=data, method=method)
    request.add_header("authorization", f"Bearer {key}")
    if data is not None:
        request.add_header("content-type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            text = response.read().decode("utf-8")
            return json.loads(text) if text else {}
    except urllib.error.HTTPError as error:
        text = error.read().decode("utf-8", "replace")
        try:
            text = json.loads(text).get("error", text)
        except ValueError:
            pass
        raise ApiError(error.code, text) from None


class Hub:
    def __init__(self, url):
        self.url = url

    # —— 本人（owner）——
    def state(self, owner):
        return _call(self.url, "GET", "/v1/state", owner, timeout=15)

    def why(self, owner, run_id):
        return _call(self.url, "GET", f"/v1/runs/{run_id}/why", owner)

    def rule_action(self, owner, name, action, body=None):
        return _call(self.url, "POST", f"/v1/rules/{quote(name)}/{action}", owner, body or {})

    def stop_run(self, owner, run_id):
        # 中台协议是 /cancel（见 protocol.md 与 protocol/client.ts），/stop 会 404。
        return _call(self.url, "POST", f"/v1/runs/{run_id}/cancel", owner, {})

    def resolve(self, owner, card_id, reason):
        return _call(self.url, "POST", f"/v1/cards/{card_id}/resolve", owner, {"reason": reason})

    # —— 来源（source）——
    def emit(self, source_key, event):
        return _call(self.url, "POST", "/v1/events", source_key, event)

    # —— 通道（channel）——
    def next_card(self, channel_key, wait=50):
        # 官方客户端用 wait+30 的超时，给长轮询留够余量。
        return _call(self.url, "GET", f"/v1/cards/next?wait={wait}", channel_key, timeout=wait + 30)

    def delivered(self, channel_key, card_id, version, ref):
        return _call(self.url, "POST", f"/v1/cards/{card_id}/delivered", channel_key,
                    {"version": version, "ref": ref})

    def answer(self, channel_key, card_id, choice=None, text=None, by=None, ref=None):
        body = {}
        if choice is not None:
            body["choice"] = choice
        if text:
            body["text"] = text
        # 通道身份答题必须自报 by/ref：中台会核对 answerers 和送达时登记的 ref，
        # 缺了就 401（界面上只闪一行状态栏，看起来像「点了没反应」）。
        if by:
            body["by"] = by
        if ref:
            body["ref"] = ref
        return _call(self.url, "POST", f"/v1/cards/{card_id}/answer", channel_key, body)
