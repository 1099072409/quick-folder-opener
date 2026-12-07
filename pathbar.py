"""可编辑地址栏：一行显示完整路径，随时 Ctrl+V 粘贴，回车跳转。"""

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
    QToolButton,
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
    """整条就是一个输入框：点进去就能全选/粘贴，不用先双击切成编辑态。"""

    navigateRequested = Signal(str)
    invalidPath = Signal(str)
    activated = Signal()
    moveRequested = Signal(list, str)   # (要搬的路径, 目标目录) —— 拖文件到地址栏 = 搬到当前目录
    treeRequested = Signal()            # 展开目录树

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

        # 目录树：比"退回上一级再进另一个"快
        self.tree_btn = QToolButton(self)
        self.tree_btn.setObjectName("Crumb")
        self.tree_btn.setText("▾")
        self.tree_btn.setToolTip("展开目录树，直接跳到任意层级")
        self.tree_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tree_btn.setAutoRaise(True)
        self.tree_btn.setFixedWidth(16)
        self.tree_btn.clicked.connect(lambda _checked=False: self.treeRequested.emit())

        self.edit = PathEdit(self)
        self.edit.setObjectName("PathEdit")
        self.edit.setReadOnly(False)
        self.edit.setFrame(False)
        self.edit.setPlaceholderText("输入或粘贴完整路径后回车…")
        self.edit.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.edit.returnPressed.connect(self._commit)
        self.edit.escapePressed.connect(self._revert)
        self.edit.textChanged.connect(lambda _text: self.activated.emit())
        # 文件拖到地址栏时交给外层处理（否则 QLineEdit 会把路径当文字插进来）
        self.edit.setAcceptDrops(False)

        row.addWidget(self.icon)
        row.addWidget(self.tree_btn)
        row.addWidget(self.edit, 1)
        self.setFixedHeight(24)
        self.setAcceptDrops(True)
        self.set_path(path)

    # ---- 拖文件到地址栏 = 移动到当前目录 ---------------------------------
    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        if paths and self._path:
            event.acceptProposedAction()
            self.moveRequested.emit(paths, self._path)

    # ---- 路径与补全 ------------------------------------------------------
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
        # 光标放末尾：长路径时露出的是当前文件夹名，而不是盘符
        self.edit.setCursorPosition(len(self.edit.text()))

    def focus_address(self) -> None:
        self.edit.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.edit.selectAll()

    # 兼容旧调用：以前有面包屑/输入框两种态，现在始终是输入框
    def enter_edit_mode(self) -> None:
        self.focus_address()

    def exit_edit_mode(self) -> None:
        self.edit.clearFocus()

    def _commit(self) -> None:
        text = self.edit.text().strip().strip('"')
        if not text:
            self._revert()
            return
        path = os.path.expanduser(text)
        if not os.path.isdir(path):
            # 别名：dl → 下载，dl/2026 → 下载下的 2026
            import aliases

            resolved = aliases.resolve(text)
            if resolved:
                path = resolved
        if os.path.isdir(path):
            self.navigateRequested.emit(path)
            self.edit.clearFocus()
        else:
            self.invalidPath.emit(text)
            self._revert()

    def _revert(self) -> None:
        self.edit.setText(self._path)
        self.edit.setCursorPosition(len(self._path))
        self.edit.clearFocus()
