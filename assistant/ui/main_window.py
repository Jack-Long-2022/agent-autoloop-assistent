# 主窗口：装配七个视图、后台线程（SSE / 通道）和状态条。网络调用一律进后台线程，UI 永不卡。
import threading

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QLabel, QMainWindow, QStackedWidget, QStatusBar, QVBoxLayout, QWidget
from qfluentwidgets import FluentIcon, Pivot

from .. import api, env
from . import dashboard, desk, idea, inbox, keys, rule_editor, setup
from .threads import ChannelWorker, StreamWorker


def _set_role(label, role):
    """QSS 动态属性改了要重新 polish 才生效；状态栏连接态用红绿灰语义色。"""
    label.setProperty("role", role)
    label.style().unpolish(label)
    label.style().polish(label)


class TabStrip(QWidget):
    """Pivot + QStackedWidget 的外壳，保留 QTabWidget 的 count/indexOf/tabText/setCurrentIndex 接口，
    让已有页面和截图脚本不用改调用方式。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.nav = Pivot(self)
        self.stack = QStackedWidget(self)
        self.nav.currentItemChanged.connect(self._on_changed)
        self._keys = []
        self._labels = []
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(4)
        box.addWidget(self.nav)
        box.addWidget(self.stack, 1)

    def addTab(self, widget, label, icon=None):
        key = f"tab{len(self._keys)}"
        self._keys.append(key)
        self._labels.append(label)
        self.nav.addItem(key, label, icon=icon)
        self.stack.addWidget(widget)

    def count(self):
        return self.stack.count()

    def tabText(self, index):
        return self._labels[index]

    def setTabText(self, index, text):
        self._labels[index] = text
        self.nav.setItemText(self._keys[index], text)

    def indexOf(self, widget):
        return self.stack.indexOf(widget)

    def setCurrentIndex(self, index):
        self.nav.setCurrentItem(self._keys[index])

    def currentIndex(self):
        key = self.nav.currentRouteKey()
        return self._keys.index(key) if key in self._keys else 0

    def _on_changed(self, changed):
        # QFluentWidgets 版本差异：信号可能给 routeKey 字符串，也可能给 PivotItem。
        # 用信号参数定位，避免 currentRouteKey() 在信号里返回旧值。
        key = changed if isinstance(changed, str) else self.nav.currentRouteKey()
        if key in self._keys:
            self.stack.setCurrentIndex(self._keys.index(key))


class MainWindow(QMainWindow):
    state_loaded = Signal(dict)
    conn_changed = Signal(bool)
    _done = Signal(int, object)
    _fail = Signal(int, str)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("agent-autoloop 助手")
        self.resize(1150, 760)
        self.setMinimumSize(960, 640)  # 再窄两行工具栏就挤成不可读
        self.jobs = {}
        self._job = 0

        self.config = env.hub_config() or {}
        self.hub = api.Hub(self.config.get("url", "http://127.0.0.1:3350"))
        self.state = None
        self.stream = StreamWorker()
        self.channel = ChannelWorker()

        self.tabs = TabStrip(self)
        self.dashboard = dashboard.Dashboard(self)
        self.inbox = inbox.Inbox(self)
        self.idea = idea.Idea(self)
        self.rules = rule_editor.RuleEditor(self)
        self.keys = keys.Keys(self)
        self.desk = desk.Desk(self)
        self.setup = setup.Setup(self)
        for view, label, icon in [
            (self.dashboard, "看板", FluentIcon.HOME),
            (self.inbox, "收件箱", FluentIcon.MAIL),
            (self.idea, "想法", FluentIcon.BOOK_SHELF),
            (self.rules, "规则", FluentIcon.DOCUMENT),
            (self.keys, "密钥", FluentIcon.CERTIFICATE),
            (self.desk, "命令台", FluentIcon.COMMAND_PROMPT),
            (self.setup, "设置", FluentIcon.SETTING),
        ]:
            self.tabs.addTab(view, label, icon)
        self.setCentralWidget(self.tabs)

        self.status = QStatusBar()
        self.setStatusBar(self.status)
        self.conn_label = QLabel("连接中…")
        _set_role(self.conn_label, "idle")
        self.status.addPermanentWidget(self.conn_label)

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
            _set_role(self.conn_label, "bad")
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

    def focus_rule(self, name):
        """看板 / 轮次下钻：切到规则页并把画布聚焦到这条规则。"""
        index = self.tabs.indexOf(self.rules)
        if index >= 0:
            self.tabs.setCurrentIndex(index)
        return self.rules.focus_node(name)

    # —— 状态刷新 ——
    def refresh_state(self):
        state = self.hub.state(self.config["owner"])
        self.state_loaded.emit(state)

    def on_state(self, state):
        first = self.state is None
        self.state = state
        self.set_conn(True)
        self.conn_label.setText(f"已连接 · 事实序号 {state.get('seq', '')}")
        _set_role(self.conn_label, "ok")
        self.dashboard.refresh(state)
        self.inbox.refresh_recent(state)
        self.idea.refresh_candidates(state)
        if first:
            self.stream.start(self.hub.url, self.config["owner"], state.get("seq", 0))

    def set_conn(self, ok):
        if not ok:
            self.conn_label.setText("连不上中台，重连中…（去「设置」体检或重启）")
            _set_role(self.conn_label, "bad")

    # —— 通道身份 ——
    def channel_key(self):
        secret = env.assistant_secret()
        return secret["key"] if secret else None

    def start_channel(self):
        key = self.channel_key()
        if key:
            self.channel.start(self.hub, key)
