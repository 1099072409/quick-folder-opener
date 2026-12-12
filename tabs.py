"""自绘标签条：仿 Edge 的圆角标签 + 关闭按钮 + 溢出横向滚动。

不用 QTabBar 是为了完全掌控尺寸/悬停/关闭行为，避免平台差异。
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QTimer, Qt, Signal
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

TAB_WIDTH = 174
TAB_MIN_WIDTH = 96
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
    """一个组标签：组图标 + 组名 + 关闭按钮。"""

    activated = Signal(object)
    closeRequested = Signal(object)
    contextRequested = Signal(object, QPoint)
    dragMoved = Signal(object, QPoint)   # (self, 全局坐标)
    dragFinished = Signal(object)
    fileHovered = Signal(object)         # 有文件拖到标签上

    def __init__(self, workspace, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.workspace = workspace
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
        self.title = ElidedText(workspace.name, self)
        self.title.setObjectName("TabTitle")

        self.close_btn = QToolButton(self)
        self.close_btn.setObjectName("TabClose")
        self.close_btn.setText("✕")
        self.close_btn.setFixedSize(17, 17)
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.setToolTip("关闭该组（Ctrl+W）")
        self.close_btn.clicked.connect(lambda: self.closeRequested.emit(self))

        row.addWidget(self.icon)
        row.addWidget(self.title, 1)
        row.addWidget(self.close_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        self.setToolTip(self._tooltip())

    def _tooltip(self) -> str:
        paths = [tile.root_path for tile in self.workspace.tiles]
        if not paths:
            return self.workspace.name
        return self.workspace.name + "\n" + "\n".join(paths)

    def set_active(self, active: bool) -> None:
        if self.property("active") == active:
            return
        self.setProperty("active", active)
        # 子控件要单独 repolish：动态属性改了，父控件的 polish 不会重算
        # `QFrame#TabItem[active="true"] QLabel#TabTitle` 这种后代选择器，
        # 结果就是激活标签的名字一直是灰的（反而悬停的那个变白）
        for widget in (self, self.icon, self.title, self.close_btn):
            widget.style().unpolish(widget)
            widget.style().polish(widget)
            widget.update()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.position().toPoint()
            self._dragging = False
            self.activated.emit(self)
        elif event.button() == Qt.MouseButton.MiddleButton:
            self.closeRequested.emit(self)
        super().mousePressEvent(event)

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            if not getattr(self, "_hover_timer", None):
                self._hover_timer = QTimer(self)
                self._hover_timer.setSingleShot(True)
                self._hover_timer.setInterval(420)
                self._hover_timer.timeout.connect(lambda: self.fileHovered.emit(self))
            self._hover_timer.start()

    def dragLeaveEvent(self, event) -> None:  # noqa: N802
        timer = getattr(self, "_hover_timer", None)
        if timer is not None:
            timer.stop()

    def dropEvent(self, event) -> None:  # noqa: N802
        # 落在标签上不接管，交给卡片处理；这里只负责切组
        event.ignore()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if not (event.buttons() & Qt.MouseButton.LeftButton):
            return
        start = getattr(self, "_press_pos", None)
        if start is None:
            return
        moved = (event.position().toPoint() - start).manhattanLength()
        if moved < 8 and not getattr(self, "_dragging", False):
            return
        self._dragging = True
        self.dragMoved.emit(self, event.globalPosition().toPoint())
        event.accept()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if getattr(self, "_dragging", False):
            self._dragging = False
            self.dragFinished.emit(self)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _on_context(self, pos: QPoint) -> None:
        self.contextRequested.emit(self, self.mapToGlobal(pos))


class TabStrip(QWidget):
    """标签条容器：标签横向排布，超出宽度可横向滚动。"""

    activated = Signal(object)        # TabItem
    closeRequested = Signal(object)   # TabItem
    contextRequested = Signal(object, QPoint)
    addRequested = Signal()
    orderChanged = Signal()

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
        self.add_btn.setToolTip("新建组：选一个文件夹作为该组的第一项（Ctrl+T 是添加到当前组）")
        self.add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_btn.setFixedSize(34, TAB_HEIGHT)
        self.add_btn.clicked.connect(self.addRequested)
        self.row.insertWidget(self.row.count() - 1, self.add_btn)

        # 让标签条自身可接收滚轮（横向滚动）
        self.scroll.viewport().installEventFilter(self)

    # ------------------------------------------------------------------ 操作
    def add_tab(self, workspace) -> TabItem:
        item = TabItem(workspace, self.container)
        item.activated.connect(self.activated)
        item.closeRequested.connect(self.closeRequested)
        item.contextRequested.connect(self.contextRequested)
        item.dragMoved.connect(self._on_drag_moved)
        item.dragFinished.connect(lambda _item: self.orderChanged.emit())
        item.fileHovered.connect(self._on_file_hovered)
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
        item.title.setFullText(item.workspace.name)
        item.setToolTip(item._tooltip())

    def index_of(self, item: TabItem) -> int:
        return self.items.index(item) if item in self.items else -1

    # ------------------------------------------------------------------ 内部
    def _update_min_width(self) -> None:
        """标签宽度自适应：够宽就按内容给，挤不下才收缩，最窄 96px。

        以前只在增删标签时算一次，窗口变大也不会变宽，六个组就挤成「单…营…网…」。
        现在窗口尺寸一变就重算。
        """
        count = len(self.items)
        if not count:
            self.container.setMinimumWidth(self.add_btn.width() + 8)
            return
        spacing = self.row.spacing()
        available = self.scroll.viewport().width() - self.add_btn.width() - 8 - spacing * count
        if available <= 0:
            per = TAB_WIDTH
        else:
            # 内容需要多宽：图标 + 组名 + 关闭按钮 + 内边距
            wanted = 0
            for item in self.items:
                width = item.title.fontMetrics().horizontalAdvance(item.title.toolTip()) + 58
                wanted = max(wanted, width)
            per = min(TAB_WIDTH, max(TAB_MIN_WIDTH, wanted))
            per = min(per, max(TAB_MIN_WIDTH, available // count))
        for item in self.items:
            item.setFixedWidth(int(per))
        total = count * per + spacing * count + self.add_btn.width() + 8
        self.container.setMinimumWidth(int(total))

    def _on_file_hovered(self, item) -> None:
        index = self.index_of(item)
        if index >= 0:
            self.set_active(index)
            self.activated.emit(item)

    def _on_drag_moved(self, item, global_pos) -> None:
        """拖动中实时换位。"""
        if item not in self.items:
            return
        current = self.items.index(item)
        target = current
        for index, other in enumerate(self.items):
            if other is item:
                continue
            center = other.mapToGlobal(other.rect().center()).x()
            if index < current and global_pos.x() < center:
                target = min(target, index)
            elif index > current and global_pos.x() > center:
                target = max(target, index)
        if target != current:
            self.items.insert(target, self.items.pop(current))
            self.row.removeWidget(item)
            self.row.insertWidget(max(0, target), item)
            item.raise_()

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
        self._schedule_width_update()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._schedule_width_update()

    def _schedule_width_update(self) -> None:
        """延到下一轮事件循环再算：resizeEvent 里 viewport 还是旧宽度，
        当场算出来的 per 会一直偏小（六个组挤成「单…营…」就是这么来的）。"""
        timer = getattr(self, "_width_timer", None)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(0)
            timer.timeout.connect(self._update_min_width)
            self._width_timer = timer
        timer.start()
