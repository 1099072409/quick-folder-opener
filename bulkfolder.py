"""批量新建文件夹：贴一份名单，或者直接生成 1..20。

比模板灵活（模板是固定的骨架），比手点快。名字里可以用 `{YYYY}` `{MM}` `{DD}`，
也可以给所有名字加日期前缀。
"""

from __future__ import annotations

import os
import time

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

import foldertemplate


def parse_names(text: str) -> list[str]:
    """一行一个；去空、去重，保持顺序。"""
    seen: set[str] = set()
    names: list[str] = []
    for line in (text or "").splitlines():
        name = line.strip()
        if not name or name in seen:
            continue
        seen.add(name)
        names.append(name)
    return names


def sequence(prefix: str, start: int, end: int, pad: int = 2) -> list[str]:
    """生成 前缀01…前缀20；倒序区间也支持。"""
    if end < start:
        start, end = end, start
    width = max(1, int(pad))
    return [f"{prefix}{index:0{width}d}" for index in range(start, end + 1)]


class BulkFolderDialog(QDialog):
    def __init__(self, root: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.root = root
        self.created: list[str] = []
        self.setWindowTitle("批量新建文件夹")
        self.resize(560, 460)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        head = QLabel(f"建在：{root}", self)
        head.setObjectName("Hint")
        head.setWordWrap(True)
        layout.addWidget(head)

        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(QLabel("前缀", self))
        self.prefix_edit = QLineEdit(self)
        self.prefix_edit.setPlaceholderText("比如 第")
        self.prefix_edit.setFixedWidth(110)
        row.addWidget(self.prefix_edit)
        self.start_spin = QSpinBox(self)
        self.start_spin.setRange(1, 9999)
        self.start_spin.setValue(1)
        row.addWidget(self.start_spin)
        row.addWidget(QLabel("到", self))
        self.end_spin = QSpinBox(self)
        self.end_spin.setRange(1, 9999)
        self.end_spin.setValue(10)
        row.addWidget(self.end_spin)
        row.addWidget(QLabel("位数", self))
        self.pad_combo = QComboBox(self)
        for pad in (1, 2, 3):
            self.pad_combo.addItem(str(pad), pad)
        self.pad_combo.setCurrentIndex(1)
        row.addWidget(self.pad_combo)
        gen = QPushButton("生成", self)
        gen.clicked.connect(self._generate)
        row.addWidget(gen)
        row.addStretch(1)
        layout.addLayout(row)

        self.text = QPlainTextEdit(self)
        self.text.setPlaceholderText("一行一个名字；也可以点上面的「生成」填进来")
        layout.addWidget(self.text, 1)

        opts = QHBoxLayout()
        self.date_check = QCheckBox("名字前加今天日期（YYYYMMDD_）", self)
        opts.addWidget(self.date_check)
        opts.addStretch(1)
        layout.addLayout(opts)

        self.hint = QLabel("", self)
        self.hint.setObjectName("TileStatus")
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)

        foot = QHBoxLayout()
        foot.addStretch(1)
        cancel = QPushButton("取消", self)
        cancel.clicked.connect(self.reject)
        foot.addWidget(cancel)
        self.go_btn = QPushButton("创建", self)
        self.go_btn.setDefault(True)
        self.go_btn.clicked.connect(self._create)
        foot.addWidget(self.go_btn)
        layout.addLayout(foot)

        self.text.textChanged.connect(self._preview)

    # ------------------------------------------------------------------
    def _generate(self) -> None:
        names = sequence(
            self.prefix_edit.text().strip(),
            self.start_spin.value(),
            self.end_spin.value(),
            self.pad_combo.currentData() or 2,
        )
        self.text.setPlainText("\n".join(names))

    def _names(self) -> list[str]:
        names = [foldertemplate.expand(name) for name in parse_names(self.text.toPlainText())]
        if self.date_check.isChecked():
            stamp = time.strftime("%Y%m%d_")
            names = [stamp + name for name in names]
        return names

    def _preview(self) -> None:
        names = self._names()
        existing = sum(
            1 for name in names if os.path.exists(os.path.join(self.root, name))
        )
        tail = f"，其中 {existing} 个已存在会跳过" if existing else ""
        self.hint.setText(f"将创建 {len(names)} 个文件夹{tail}" if names else "还没有名字")
        self.go_btn.setEnabled(bool(names))

    def _create(self) -> None:
        names = self._names()
        if not names:
            return
        created = []
        for name in names:
            target = os.path.join(self.root, name)
            if os.path.exists(target):
                continue
            try:
                os.makedirs(target)
            except OSError:
                continue
            created.append(target)
        self.created = created
        if not created:
            QMessageBox.information(self, "没建", "这些名字都已经存在了。")
            return
        self.accept()
