"""可编辑地址栏：显示当前完整路径，也能直接输入路径回车跳转。"""

from __future__ import annotations

import os

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QCompleter,
    QMenu,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSizePolicy,
    QStyle,
    QToolButton,
    QWidget,
)


class PathEdit(QLineEdit):
    escapePressed = Signal()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.escapePressed.emit()
            event.accept()
            return
        super().keyPressEvent(event)


MAX_CRUMBS = 2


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

        # 面包屑：平时显示可点击的层级，双击/聚焦时切成输入框
        self.crumbs = QWidget(self)
        self.crumb_row = QHBoxLayout(self.crumbs)
        self.crumb_row.setContentsMargins(0, 0, 0, 0)
        self.crumb_row.setSpacing(1)
        self.crumbs.mouseDoubleClickEvent = self._on_crumbs_double_click  # type: ignore[assignment]

        self.edit.setVisible(False)
        self.edit.installEventFilter(self)

        row.addWidget(self.icon)
        row.addWidget(self.crumbs, 1)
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
        self._rebuild_crumbs(path)

    def _rebuild_crumbs(self, path: str) -> None:
        while self.crumb_row.count():
            item = self.crumb_row.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()

        parts: list[tuple[str, str]] = []
        current = path
        while True:
            name = os.path.basename(current.rstrip("\\/"))
            parent = os.path.dirname(current.rstrip("\\/"))
            if not name:
                name = current.rstrip("\\/") or current
                parts.append((name, current))
                break
            parts.append((name, current))
            if not parent or parent == current:
                parts.append((parent or current, parent or current))
                break
            current = parent
        parts.reverse()

        # 只显示最后 MAX_CRUMBS 级，前面的收进「…」菜单，避免长路径吃掉整个头部
        hidden = parts[:-MAX_CRUMBS] if len(parts) > MAX_CRUMBS else []
        parts = parts[-MAX_CRUMBS:] if hidden else parts

        if hidden:
            more = QToolButton(self.crumbs)
            more.setObjectName("Crumb")
            more.setText("…")
            more.setToolTip("显示上层路径")
            more.setCursor(Qt.CursorShape.PointingHandCursor)
            more.setAutoRaise(True)
            more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            menu = QMenu(more)
            for name, full in hidden:
                action = menu.addAction(name)
                action.setToolTip(full)
                action.triggered.connect(
                    lambda _c=False, p=full: self.navigateRequested.emit(p)
                )
            more.setMenu(menu)
            self.crumb_row.addWidget(more)
            sep = QLabel("›", self.crumbs)
            sep.setObjectName("CrumbSep")
            self.crumb_row.addWidget(sep)

        for index, (name, full) in enumerate(parts):
            if index:
                sep = QLabel("›", self.crumbs)
                sep.setObjectName("CrumbSep")
                self.crumb_row.addWidget(sep)
            button = QToolButton(self.crumbs)
            button.setObjectName("Crumb")
            display = name if len(name) <= 16 else name[:7] + "…" + name[-6:]
            button.setText(display)
            button.setToolTip(full)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setAutoRaise(True)
            button.clicked.connect(lambda _c=False, p=full: self.navigateRequested.emit(p))
            self.crumb_row.addWidget(button)
        self.crumb_row.addStretch(1)

    def _on_crumbs_double_click(self, event) -> None:  # noqa: N802
        self.enter_edit_mode()
        event.accept()

    def enter_edit_mode(self) -> None:
        self.crumbs.setVisible(False)
        self.edit.setVisible(True)
        self.edit.setText(self._path)
        self.edit.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.edit.selectAll()

    def exit_edit_mode(self) -> None:
        self.edit.setVisible(False)
        self.crumbs.setVisible(True)
        self._rebuild_crumbs(self._path)

    def eventFilter(self, obj, event):  # noqa: N802
        if obj is self.edit and event.type() == event.Type.FocusOut:
            if not self.edit.text().strip() or self.edit.text().strip() == self._path:
                self.exit_edit_mode()
        return super().eventFilter(obj, event)

    def focus_address(self) -> None:
        self.enter_edit_mode()

    def _commit(self) -> None:
        self.exit_edit_mode()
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
