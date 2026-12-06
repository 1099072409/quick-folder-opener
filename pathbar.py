"""可编辑地址栏：显示当前完整路径，也能直接输入路径回车跳转。"""

from __future__ import annotations

import os

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QCompleter,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSizePolicy,
    QStyle,
)


class PathEdit(QLineEdit):
    escapePressed = Signal()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.escapePressed.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class PathBar(QFrame):
    navigateRequested = Signal(str)
    invalidPath = Signal(str)
    activated = Signal()

    def __init__(self, path: str, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("PathBar")
        self._path = path

        row = QHBoxLayout(self)
        row.setContentsMargins(6, 0, 6, 0)
        row.setSpacing(5)

        self.icon = QLabel(self)
        self.icon.setPixmap(
            self.style().standardIcon(QStyle.StandardPixmap.SP_DirIcon).pixmap(14, 14)
        )
        self.edit = PathEdit(self)
        self.edit.setObjectName("PathEdit")
        self.edit.setReadOnly(False)
        self.edit.setFrame(False)
        self.edit.setPlaceholderText("输入完整路径后回车…")
        self.edit.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.edit.returnPressed.connect(self._commit)
        self.edit.escapePressed.connect(self._revert)
        self.edit.textChanged.connect(lambda _text: self.activated.emit())

        row.addWidget(self.icon)
        row.addWidget(self.edit, 1)
        self.setFixedHeight(24)
        self.set_path(path)

    def set_completions(self, items: list[str]) -> None:
        """地址栏补全：收藏路径 + 最近访问 + 当前目录的子文件夹。"""
        self._completions = list(items)
        completer = QCompleter(self._completions, self)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        completer.setMaxVisibleItems(12)
        self.edit.setCompleter(completer)

    def set_path(self, path: str) -> None:
        self._path = path
        if not self.edit.hasFocus():
            self.edit.setText(path)
        self.edit.setToolTip(path)
        self.edit.setCursorPosition(0)

    def focus_address(self) -> None:
        self.edit.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.edit.selectAll()

    def _commit(self) -> None:
        text = self.edit.text().strip().strip('"')
        if not text:
            self._revert()
            return
        path = os.path.expanduser(text)
        if os.path.isdir(path):
            self.navigateRequested.emit(path)
            self.edit.clearFocus()
        else:
            self.invalidPath.emit(text)
            self._revert()

    def _revert(self) -> None:
        self.edit.setText(self._path)
        self.edit.setCursorPosition(0)
        self.edit.clearFocus()
