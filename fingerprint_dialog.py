"""目录指纹对比：两个目录是不是完全一样。

比「目录对比」轻：不用逐项列差异，只回答一个问题——一样，还是不一样。
用来判断备份是否最新、两份拷贝有没有走样。
"""

from __future__ import annotations

import os

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

import fingerprint
from fileops import format_size


class _Worker(QThread):
    done = Signal(object, object)

    def __init__(self, left: str, right: str, parent=None) -> None:
        super().__init__(parent)
        self.left = left
        self.right = right

    def run(self) -> None:  # noqa: D102
        self.done.emit(fingerprint.folder_fingerprint(self.left), fingerprint.folder_fingerprint(self.right))


class FingerprintDialog(QDialog):
    def __init__(self, left: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("目录指纹对比")
        self.resize(640, 300)
        self._worker: _Worker | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        row = QHBoxLayout()
        row.addWidget(QLabel("左：", self))
        self.left_edit = QLineEdit(left, self)
        self.left_edit.setReadOnly(True)
        row.addWidget(self.left_edit, 1)
        layout.addLayout(row)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("右：", self))
        self.right_edit = QLineEdit("", self)
        self.right_edit.setPlaceholderText("选一个目录来比")
        row2.addWidget(self.right_edit, 1)
        pick = QPushButton("选择…", self)
        pick.clicked.connect(self._pick)
        row2.addWidget(pick)
        layout.addLayout(row2)

        self.result = QLabel("选好右边的目录，点「开始比对」。", self)
        self.result.setObjectName("Hint")
        self.result.setWordWrap(True)
        layout.addWidget(self.result)

        self.detail = QLabel("", self)
        self.detail.setObjectName("TileStatus")
        self.detail.setWordWrap(True)
        layout.addWidget(self.detail, 1)

        foot = QHBoxLayout()
        foot.addStretch(1)
        self.go_btn = QPushButton("开始比对", self)
        self.go_btn.setDefault(True)
        self.go_btn.clicked.connect(self.start)
        foot.addWidget(self.go_btn)
        close_btn = QPushButton("关闭", self)
        close_btn.clicked.connect(self.accept)
        foot.addWidget(close_btn)
        layout.addLayout(foot)

    # ------------------------------------------------------------------
    def _pick(self) -> None:
        start = self.right_edit.text() or os.path.dirname(self.left_edit.text())
        chosen = QFileDialog.getExistingDirectory(self, "选择要对比的目录", start)
        if chosen:
            self.right_edit.setText(os.path.normpath(chosen))

    def start(self) -> None:
        left = self.left_edit.text().strip()
        right = self.right_edit.text().strip()
        if not (os.path.isdir(left) and os.path.isdir(right)):
            self.result.setText("两边都要是存在的目录。")
            return
        if self._worker is not None:
            return
        self.go_btn.setEnabled(False)
        self.result.setText("正在算指纹…（大目录要一会儿）")
        self.detail.setText("")
        self._worker = _Worker(left, right, self)
        self._worker.done.connect(self._on_done)
        self._worker.start()

    def _on_done(self, first: dict, second: dict) -> None:
        self._worker = None
        self.go_btn.setEnabled(True)
        same = first["hash"] == second["hash"]
        if same:
            self.result.setText("✅ 两个目录内容完全一致")
        else:
            self.result.setText("❌ 两个目录内容不同")
        self.detail.setText(
            f"左：{first['files']} 个文件 · {format_size(first['size'])} · {first['hash'][:16]}…\n"
            f"右：{second['files']} 个文件 · {format_size(second['size'])} · {second['hash'][:16]}…"
        )
