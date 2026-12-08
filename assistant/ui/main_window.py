# 主窗口：装配七个视图、后台线程（SSE / 通道）和状态条。网络调用一律进后台线程，UI 永不卡。
import threading

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QLabel, QMainWindow, QStatusBar, QTabWidget

from .. import api, env
from . import dashboard, desk, idea, inbox, keys, rule_config, rules, setup
from .threads import ChannelWorker, StreamWorker


class MainWindow(QMainWindow):
    state_loaded = Signal(dict)
    conn_changed = Signal(bool)
    _done = Signal(int, object)
    _fail = Signal(int, str)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("agent-autoloop 助手")
        self.resize(1150, 760)
        self.jobs = {}
        self._job = 0

        self.config = env.hub_config() or {}
        self.hub = api.Hub(self.config.get("url", "http://127.0.0.1:3350"))
        self.state = None
        self.stream = StreamWorker()
        self.channel = ChannelWorker()

        self.tabs = QTabWidget()
        self.dashboard = dashboard.Dashboard(self)
        self.inbox = inbox.Inbox(self)
        self.idea = idea.Idea(self)
        self.rules = rules.Rules(self)
        self.rule_config = rule_config.RuleConfigPage(self)
        self.keys = keys.Keys(self)
        self.desk = desk.Desk(self)
        self.setup = setup.Setup(self)
        for view, label in [(self.dashboard, "看板"), (self.inbox, "收件箱"), (self.idea, "想法"),
                            (self.rules, "规则"), (self.rule_config, "规则调试"),
                            (self.keys, "密钥"), (self.desk, "命令台"), (self.setup, "设置")]:
            self.tabs.addTab(view, label)
        self.setCentralWidget(self.tabs)

        self.status = QStatusBar()
        self.setStatusBar(self.status)
        self.conn_label = QLabel("连接中…")
        self.status.addWidget(self.conn_label)

        self._done.connect(self._dispatch)
        self._fail.connect(self._dispatch_fail)
        self.state_loaded.connect(self.on_state)
        self.conn_changed.connect(self.set_conn)

        # 事实流只是闹钟：防抖 800ms 后重拉全量 state（页面以 state 为准）。
        self.debounce = QTimer(self, interval=800, singleShot=True)
        self.debounce.timeout.connect(lambda: self.in_background(self.refresh_state))
        self.stream.tick.connect(self.debounce.start)
        self.stream.alive.connect(self.set_conn)
        self.channel.card.connect(self.inbox.add_card)
        self.channel.auth_failed.connect(lambda message: self.flash(message))

        if not self.config.get("owner"):
            self.conn_label.setText("config.json 里没有 owner 密钥——去「设置」体检")
        else:
            self.in_background(self.refresh_state)
        self.start_channel()

    # —— 后台线程跑网络，结果经信号回 UI 线程 ——
    def in_background(self, fn, on_done=None, on_error=None):
        self._job += 1
        job = self._job
        self.jobs[job] = (on_done, on_error)

        def run():
            try:
                self._done.emit(job, fn())
            except Exception as error:  # 后台线程里任何错都要活着报到 UI
                self._fail.emit(job, str(error))

        threading.Thread(target=run, daemon=True).start()
        return job

    def _dispatch(self, job, result):
        on_done, _ = self.jobs.pop(job, (None, None))
        if on_done:
            on_done(result)

    def _dispatch_fail(self, job, message):
        _, on_error = self.jobs.pop(job, (None, None))
        if on_error:
            on_error(message)
        else:
            self.flash(f"没做成：{message}")

    def flash(self, text, seconds=10):
        self.status.showMessage(text, seconds * 1000)

    # —— 状态刷新 ——
    def refresh_state(self):
        state = self.hub.state(self.config["owner"])
        self.state_loaded.emit(state)

    def on_state(self, state):
        first = self.state is None
        self.state = state
        self.set_conn(True)
        self.conn_label.setText(f"已连接 · 事实序号 {state.get('seq', '')}")
        self.dashboard.refresh(state)
        self.inbox.refresh_recent(state)
        self.idea.refresh_candidates(state)
        if first:
            self.stream.start(self.hub.url, self.config["owner"], state.get("seq", 0))

    def set_conn(self, ok):
        if not ok:
            self.conn_label.setText("连不上中台，重连中…（去「设置」体检或重启）")

    # —— 通道身份 ——
    def channel_key(self):
        secret = env.assistant_secret()
        return secret["key"] if secret else None

    def start_channel(self):
        key = self.channel_key()
        if key:
            self.channel.start(self.hub, key)
