"""书签栏：把收藏的目录摆成可见的一排，点一下开一张卡片。

以前收藏只在「设置 → 收藏路径」菜单里，等于藏起来了。这一排的目的很直白：
常去的目录要**一眼看到、一下点到**，而不是先想"它在哪个菜单"。

没有收藏时整条隐藏，不占地方。
"""

from __future__ import annotations

import os

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QScrollArea,
    QToolButton,
    QWidget,
)


class BookmarkBar(QFrame):
    openPath = Signal(str)
    removePath = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("BookmarkBar")
        self.setFixedHeight(30)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(8, 0, 8, 0)
        outer.setSpacing(6)

        title = QLabel("书签", self)
        title.setObjectName("BookmarkTitle")
        outer.addWidget(title)

        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._host = QWidget()
        self._host.setObjectName("BookmarkHost")
        self._row = QHBoxLayout(self._host)
        self._row.setContentsMargins(0, 0, 0, 0)
        self._row.setSpacing(4)
        self.scroll.setWidget(self._host)
        outer.addWidget(self.scroll, 1)

        self.set_paths([])

    # ------------------------------------------------------------------
    def set_paths(self, paths: list[str]) -> None:
        while self._row.count():
            item = self._row.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        existing = [path for path in paths if isinstance(path, str) and os.path.isdir(path)]
        for path in existing:
            self._row.addWidget(self._make_button(path))
        self._row.addStretch(1)
        self.setVisible(bool(existing))

    def _make_button(self, path: str) -> QToolButton:
        name = os.path.basename(path.rstrip("\\/")) or path
        button = QToolButton(self._host)
        button.setObjectName("BookmarkBtn")
        button.setText(name)
        button.setToolTip(path)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        button.clicked.connect(lambda _checked=False, p=path: self.openPath.emit(p))
        button.customContextMenuRequested.connect(
            lambda pos, p=path, b=button: self._show_menu(pos, p, b)
        )
        return button

    def _show_menu(self, pos, path: str, button: QToolButton) -> None:
        menu = QMenu(button)
        menu.addAction("在新卡片里打开", lambda: self.openPath.emit(path))
        menu.addAction("从书签里移除", lambda: self.removePath.emit(path))
        menu.exec(button.mapToGlobal(pos))
