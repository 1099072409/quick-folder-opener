"""文本文件对比：difflib 行级差异，左右并排 + 统一 diff。"""

from __future__ import annotations

import difflib
import os

from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QPlainTextEdit,
    QSplitter,
    QVBoxLayout,
)

MAX_BYTES = 2_000_000


def _read(path: str) -> list[str]:
    with open(path, "rb") as handle:
        raw = handle.read(MAX_BYTES)
    for encoding in ("utf-8", "gbk", "utf-16"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        text = raw.decode("utf-8", "replace")
    return text.splitlines()


class DiffDialog(QDialog):
    def __init__(self, left: str, right: str, parent=None) -> None:
        super().__init__(parent)
        self.left_path = left
        self.right_path = right
        self.setWindowTitle(f"文本对比 — {os.path.basename(left)} ↔ {os.path.basename(right)}")
        self.resize(1080, 700)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        self.summary = QLabel("", self)
        self.summary.setObjectName("Hint")
        layout.addWidget(self.summary)

        splitter = QSplitter(self)
        self.left_view = self._make_view()
        self.right_view = self._make_view()
        splitter.addWidget(self.left_view)
        splitter.addWidget(self.right_view)
        splitter.setSizes([520, 520])
        layout.addWidget(splitter, 1)

        layout.addWidget(QLabel("统一 diff（- 左侧独有，+ 右侧独有）", self))
        self.diff_view = self._make_view()
        self.diff_view.setMaximumHeight(240)
        layout.addWidget(self.diff_view)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.load()

    def _make_view(self) -> QPlainTextEdit:
        view = QPlainTextEdit(self)
        view.setReadOnly(True)
        view.setFont(QFont("Cascadia Mono", 10))
        view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        return view

    def load(self) -> None:
        try:
            left_lines = _read(self.left_path)
            right_lines = _read(self.right_path)
        except OSError as exc:
            self.summary.setText(f"读取失败：{exc}")
            return

        self.left_view.setPlainText("\n".join(left_lines))
        self.right_view.setPlainText("\n".join(right_lines))

        diff = list(
            difflib.unified_diff(
                left_lines, right_lines,
                fromfile=os.path.basename(self.left_path),
                tofile=os.path.basename(self.right_path),
                lineterm="",
            )
        )
        added = sum(1 for line in diff if line.startswith("+") and not line.startswith("+++"))
        removed = sum(1 for line in diff if line.startswith("-") and not line.startswith("---"))
        if diff:
            self.diff_view.setPlainText("\n".join(diff))
            self.summary.setText(
                f"共 {len(left_lines)} / {len(right_lines)} 行 · 新增 {added} 行 · 删除 {removed} 行"
            )
        else:
            self.diff_view.setPlainText("（两个文件内容完全相同）")
            self.summary.setText(f"共 {len(left_lines)} 行 · 内容完全相同")
