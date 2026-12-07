# 后台线程：SSE 事实流（owner）+ 通道长轮询（channel）。
# 用 Python daemon 线程跑阻塞 IO，信号跨线程投递回 UI 线程；程序退出时线程直接被收掉。
import json
import threading
import time
import urllib.request

from PySide6.QtCore import QObject, Signal

from ..api import ApiError


class StreamWorker(QObject):
    """订阅 GET /v1/stream。事实流只当闹钟：UI 收到 tick 后防抖重拉全量 state。"""

    tick = Signal()
    alive = Signal(bool)

    def start(self, url, owner_key, after):
        threading.Thread(target=self._loop, args=(url, owner_key, after), daemon=True).start()

    def _loop(self, url, owner_key, after):
        while True:
            try:
                request = urllib.request.Request(f"{url.rstrip('/')}/v1/stream?after={after}")
                request.add_header("authorization", f"Bearer {owner_key}")
                # SSE 没有心跳，读超时 5 分钟：空闲到点就重连，用 after 续传不丢不重。
                with urllib.request.urlopen(request, timeout=300) as response:
                    self.alive.emit(True)
                    seq, data = None, ""
                    for raw in response:
                        line = raw.decode("utf-8", "replace").rstrip("\r\n")
                        if line.startswith("id:"):
                            seq = int(line[3:].strip())
                        elif line.startswith("data:"):
                            data = line[5:].strip()
                        elif not line and data:
                            self.tick.emit()
                            if seq is not None:
                                after = seq
                            seq, data = None, ""
            except Exception:
                self.alive.emit(False)
                time.sleep(3)


class ChannelWorker(QObject):
    """外部通道：长轮询领卡 → delivered → 推给收件箱。"""

    card = Signal(dict)
    auth_failed = Signal(str)

    def __init__(self):
        super().__init__()
        self._started = False

    def start(self, hub, channel_key):
        if self._started:
            return
        self._started = True
        threading.Thread(target=self._loop, args=(hub, channel_key), daemon=True).start()

    def _loop(self, hub, key):
        while True:
            try:
                card = hub.next_card(key, wait=50).get("card")
                if card:
                    hub.delivered(key, card["id"], card["version"], f"assistant-{card['id']}")
                    self.card.emit(card)
                    continue  # 马上再取，可能还有积压
                time.sleep(1)
            except ApiError as error:
                if error.status == 401:
                    self.auth_failed.emit(f"通道密钥无效（{error.body}）——去「设置」重装")
                    time.sleep(30)  # 没装好之前别刷爆日志
                else:
                    time.sleep(5)
            except Exception:
                time.sleep(5)  # 中台不在，稍后再试
