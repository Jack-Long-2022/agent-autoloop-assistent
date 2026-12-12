# 规则配置文件选择页：选本地 JSON → 校验 / 预演 → 备份并加入当前 rules.json。
import os

from PySide6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QListWidget, QMessageBox,
                               QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)

from .. import env, rule_config


class RuleConfigPage(QWidget):
    def __init__(self, window=None, on_imported=None):
        super().__init__()
        self.window = window
        self.on_imported = on_imported
        self.data = None

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("选一个自己写的规则 JSON：校验 / 预演通过后，可备份并加入当前规则配置（重启中台生效）"))

        top = QHBoxLayout()
        top.addWidget(QLabel("规则目录"))
        self.directory = QLineEdit(os.path.join(env.HOME, "rules"))
        top.addWidget(self.directory, 1)
        browse_dir = QPushButton("浏览…")
        browse_dir.clicked.connect(self.pick_directory)
        refresh = QPushButton("刷新列表")
        refresh.clicked.connect(self.reload)
        top.addWidget(browse_dir)
        top.addWidget(refresh)
        layout.addLayout(top)

        body = QHBoxLayout()
        self.files = QListWidget()
        self.files.currentTextChanged.connect(self.open_file)
        body.addWidget(self.files, 1)
        self.editor = QPlainTextEdit()
        self.editor.setReadOnly(True)
        body.addWidget(self.editor, 2)
        layout.addLayout(body, 1)

        sample = QHBoxLayout()
        sample.addWidget(QLabel("预演事件"))
        sample.addWidget(QLabel("source"))
        self.source = QLineEdit("local")
        sample.addWidget(self.source)
        sample.addWidget(QLabel("types（逗号分隔）"))
        self.types = QLineEdit("try.*")
        sample.addWidget(self.types, 1)
        layout.addLayout(sample)

        actions = QHBoxLayout()
        check = QPushButton("校验")
        check.clicked.connect(self.check)
        dry_run = QPushButton("预演")
        dry_run.clicked.connect(self.preview)
        add = QPushButton("加入当前配置")
        add.clicked.connect(self.add_to_config)
        for button in (check, dry_run, add):
            actions.addWidget(button)
        actions.addStretch()
        layout.addLayout(actions)

        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setFixedHeight(140)
        layout.addWidget(self.output)
        self.reload()

    def _run(self, task, on_done):
        if self.window is not None and hasattr(self.window, "in_background"):
            self.window.in_background(task, on_done=on_done)
        else:
            on_done(task())

    def pick_directory(self):
        from PySide6.QtWidgets import QFileDialog
        chosen = QFileDialog.getExistingDirectory(self, "选择规则文件目录", self.directory.text())
        if chosen:
            self.directory.setText(chosen)
            self.reload()

    def reload(self):
        directory = self.directory.text().strip()
        self.files.clear()
        paths = rule_config.list_rule_files(directory)
        for path in paths:
            self.files.addItem(os.path.basename(path))
        if paths:
            self.files.setCurrentRow(0)
        else:
            self.editor.setPlainText("")
            self.output.setPlainText(f"{directory or '(空目录)'} 里没有规则 JSON" if directory else "先选一个规则目录")
        self.data = None

    def open_file(self, name):
        if not name:
            return
        path = os.path.join(self.directory.text().strip(), name)
        try:
            with open(path, encoding="utf-8") as handle:
                self.editor.setPlainText(handle.read())
        except OSError as error:
            self.editor.setPlainText("")
            self.output.setPlainText(f"读不到文件：{error}")
        self.data = None

    def _current_path(self):
        name = self.files.currentItem().text() if self.files.currentItem() else ""
        return os.path.join(self.directory.text().strip(), name) if name else ""

    def check(self):
        path = self._current_path()
        if not path:
            self.output.setPlainText("先选一个规则文件")
            return
        ok, message, data = rule_config.validate_rule_file(path)
        self.data = data if ok else None
        self.output.setPlainText(message)

    def preview(self):
        if self.data is None:
            self.check()
        if self.data is None:
            return
        types = [item.strip() for item in self.types.text().split(",") if item.strip()]
        _, message = rule_config.preview(self.data, {"source": self.source.text().strip(), "types": types})
        self.output.setPlainText(message)

    def add_to_config(self):
        path = self._current_path()
        if not path:
            self.output.setPlainText("先选一个规则文件")
            return
        conflict = "skip"
        clashes = rule_config.detect_conflicts(path)
        if clashes:
            box = QMessageBox(self)
            box.setWindowTitle("有同名规则")
            box.setText("这些规则当前已存在：\n" + "、".join(clashes) +
                        "\n\n要怎么处理？覆盖会替换现有配置，改名会追加为 xxx-2。")
            skip = box.addButton("跳过同名", QMessageBox.ActionRole)
            overwrite = box.addButton("覆盖同名", QMessageBox.ActionRole)
            rename = box.addButton("自动改名", QMessageBox.ActionRole)
            cancel = box.addButton("取消", QMessageBox.RejectRole)
            box.exec()
            clicked = box.clickedButton()
            if clicked is None or clicked is cancel:
                return
            conflict = "overwrite" if clicked is overwrite else \
                       "rename" if clicked is rename else "skip"
        self.output.setPlainText("校验并写入中 …")
        self._run(lambda: rule_config.import_rule_file(path, conflict=conflict), self._added)

    def _added(self, result):
        ok, message = result
        self.output.setPlainText(message)
        if ok:
            if self.window is not None and hasattr(self.window, "flash"):
                self.window.flash("规则已加入，重启中台后生效")
            if self.on_imported is not None:
                self.on_imported()
