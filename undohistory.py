"""撤销历史：看得见、退得回。

`Ctrl+Z` 一次退一步，但退之前你并不知道栈里还有什么。这个窗口把每一步
列出来，可以只退一步，也可以"退到某一步为止"（把它之后的都退掉）。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class UndoHistoryDialog(QDialog):
    def __init__(self, window: QWidget | None = None) -> None:
        super().__init__(window)
        self.window_ref = window
        self.setWindowTitle("撤销历史")
        self.resize(560, 420)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        self.hint = QLabel("最近的排在最上面。选中一步可以连它之后的都退掉。", self)
        self.hint.setObjectName("Hint")
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)

        self.list = QListWidget(self)
        self.list.setObjectName("UndoList")
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        layout.addWidget(self.list, 1)

        foot = QHBoxLayout()
        self.step_btn = QPushButton("撤销这一步", self)
        self.step_btn.clicked.connect(self._undo_one)
        foot.addWidget(self.step_btn)
        self.to_btn = QPushButton("退到选中这一步之前", self)
        self.to_btn.clicked.connect(self._undo_to)
        foot.addWidget(self.to_btn)
        foot.addStretch(1)
        close_btn = QPushButton("关闭", self)
        close_btn.clicked.connect(self.accept)
        foot.addWidget(close_btn)
        layout.addLayout(foot)

        self._reload()

    # ------------------------------------------------------------------
    def _stack(self):
        return getattr(self.window_ref, "undo_stack", None)

    def _reload(self) -> None:
        self.list.clear()
        stack = self._stack()
        labels = stack.labels() if stack is not None else []
        for index, label in enumerate(labels):
            item = QListWidgetItem(f"{index + 1}. {label}")
            item.setData(Qt.ItemDataRole.UserRole, index)
            self.list.addItem(item)
        if labels:
            self.list.setCurrentRow(0)
        else:
            self.hint.setText("没有可撤销的操作。")
        self.step_btn.setEnabled(bool(labels))
        self.to_btn.setEnabled(bool(labels))

    def _undo_one(self) -> None:
        undo = getattr(self.window_ref, "undo_last", None)
        if not callable(undo):
            return
        undo()
        self._reload()

    def _undo_to(self) -> None:
        """把选中这一步**及之后**的都退掉（列表是倒序，所以是 index+1 次）。"""
        row = self.list.currentRow()
        if row < 0:
            return
        undo = getattr(self.window_ref, "undo_last", None)
        if not callable(undo):
            return
        count = row + 1
        answer = QMessageBox.question(
            self, "连续撤销", f"退掉最近 {count} 步？\n\n顺序是从最新往回退，中途失败会停下来。"
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        for _ in range(count):
            undo()
        self._reload()
