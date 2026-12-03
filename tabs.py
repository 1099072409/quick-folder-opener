"""自绘标签条：仿 Edge 的圆角标签 + 关闭按钮 + 溢出横向滚动。

不用 QTabBar 是为了完全掌控尺寸/悬停/关闭行为，避免平台差异。
"""

from __future__ import annotations

import os

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QStyle,
    QToolButton,
    QWidget,
)

from tile import FolderTile, dir_display_name

TAB_WIDTH = 174
TAB_HEIGHT = 30
STRIP_HEIGHT = 36


class ElidedText(QLabel):
    """按宽度省略的标签。"""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__("", parent)
        self._full = ""
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setFullText(text)

    def setFullText(self, text: str) -> None:
        self._full = text or ""
        self.setToolTip(self._full)
        self._apply()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._apply()

    def _apply(self) -> None:
        fm = self.fontMetrics()
        super().setText(fm.elidedText(self._full, Qt.TextElideMode.ElideRight, max(24, self.width())))


class TabItem(QFrame):
    """一个标签：文件夹图标 + 名称 + 关闭按钮。"""

    activated = Signal(object)
    closeRequested = Signal(object)
    contextRequested = Signal(object, QPoint)

    def __init__(self, tile: FolderTile, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.tile = tile
        self.setObjectName("TabItem")
        self.setProperty("active", False)
        self.setFixedSize(TAB_WIDTH, TAB_HEIGHT)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_context)

        row = QHBoxLayout(self)
        row.setContentsMargins(9, 0, 5, 0)
        row.setSpacing(6)

        self.icon = QLabel(self)
        self.icon.setPixmap(
            self.style().standardIcon(QStyle.StandardPixmap.SP_DirIcon).pixmap(16, 16)
        )
        self.title = ElidedText(dir_display_name(tile.root_path), self)
        self.title.setObjectName("TabTitle")

        self.close_btn = QToolButton(self)
        self.close_btn.setObjectName("TabClose")
        self.close_btn.setText("✕")
        self.close_btn.setFixedSize(17, 17)
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.setToolTip("关闭该标签（Ctrl+W）")
        self.close_btn.clicked.connect(lambda: self.closeRequested.emit(self))

        row.addWidget(self.icon)
        row.addWidget(self.title, 1)
        row.addWidget(self.close_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        self.setToolTip(tile.root_path)

    def set_active(self, active: bool) -> None:
        if self.property("active") == active:
            return
        self.setProperty("active", active)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.activated.emit(self)
        elif event.button() == Qt.MouseButton.MiddleButton:
            self.closeRequested.emit(self)
        super().mousePressEvent(event)

    def _on_context(self, pos: QPoint) -> None:
        self.contextRequested.emit(self, self.mapToGlobal(pos))


class TabStrip(QWidget):
    """标签条容器：标签横向排布，超出宽度可横向滚动。"""

    activated = Signal(object)        # TabItem
    closeRequested = Signal(object)   # TabItem
    contextRequested = Signal(object, QPoint)
    addRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(STRIP_HEIGHT)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("QScrollArea{background:transparent;}")

        self.container = QWidget()
        self.container.setObjectName("TabStripHost")
        self.row = QHBoxLayout(self.container)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(3)
        self.row.setAlignment(Qt.AlignmentFlag.AlignBottom)
        self.row.addStretch(1)
        self.scroll.setWidget(self.container)
        outer.addWidget(self.scroll, 1)

        self.items: list[TabItem] = []

        self.add_btn = QToolButton(self.container)
        self.add_btn.setObjectName("AddTab")
        self.add_btn.setText("＋")
        self.add_btn.setToolTip("添加文件夹（Ctrl+T），也可以直接把文件夹拖进窗口")
        self.add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_btn.setFixedSize(34, TAB_HEIGHT)
        self.add_btn.clicked.connect(self.addRequested)
        self.row.insertWidget(self.row.count() - 1, self.add_btn)

        # 让标签条自身可接收滚轮（横向滚动）
        self.scroll.viewport().installEventFilter(self)

    # ------------------------------------------------------------------ 操作
    def add_tab(self, tile: FolderTile) -> TabItem:
        item = TabItem(tile, self.container)
        item.activated.connect(self.activated)
        item.closeRequested.connect(self.closeRequested)
        item.contextRequested.connect(self.contextRequested)
        self.row.insertWidget(max(0, self.row.count() - 2), item)  # 插到「＋」之前
        self.items.append(item)
        self._update_min_width()
        self._ensure_visible()
        return item

    def remove_tab(self, item: TabItem) -> None:
        if item not in self.items:
            return
        self.items.remove(item)
        self.row.removeWidget(item)
        item.setParent(None)
        item.deleteLater()
        self._update_min_width()

    def clear(self) -> None:
        for item in list(self.items):
            self.remove_tab(item)

    def set_active(self, index: int) -> None:
        for i, item in enumerate(self.items):
            item.set_active(i == index)
        if 0 <= index < len(self.items):
            self.scroll.ensureWidgetVisible(self.items[index], 0, 0)

    def update_title(self, item: TabItem) -> None:
        tile = item.tile
        item.title.setFullText(dir_display_name(tile.current_path))
        if os.path.normcase(tile.current_path) != os.path.normcase(tile.root_path):
            item.setToolTip(f"当前：{tile.current_path}\n打开自：{tile.root_path}")
        else:
            item.setToolTip(tile.current_path)

    def index_of(self, item: TabItem) -> int:
        return self.items.index(item) if item in self.items else -1

    # ------------------------------------------------------------------ 内部
    def _update_min_width(self) -> None:
        width = len(self.items) * (TAB_WIDTH + self.row.spacing()) + self.add_btn.width() + 8
        self.container.setMinimumWidth(width)

    def _ensure_visible(self) -> None:
        if self.items:
            self.scroll.ensureWidgetVisible(self.items[-1], 0, 0)

    def wheelEvent(self, event) -> None:  # noqa: N802
        bar = self.scroll.horizontalScrollBar()
        bar.setValue(bar.value() - event.angleDelta().y())
        event.accept()

    def eventFilter(self, obj, event):  # noqa: N802
        if obj is self.scroll.viewport() and event.type() == event.Type.Wheel:
            self.wheelEvent(event)
            return True
        return super().eventFilter(obj, event)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
