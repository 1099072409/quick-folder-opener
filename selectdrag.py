"""左键框选 + 拖出卡片。

Qt 的 `QTableView` 只有在 `dragEnabled=False` 时才会在**任意位置**（包括文件行上）
用左键拖拽做框选；一旦打开内置拖拽，拖文件行就变成"拖文件"，框选只能在空白处起手，
列表装满时根本没地方下手。

所以这里关掉内置拖拽、自己接管：左键拖动 = 框选；只有指针**拖出卡片视图**时才
发起一次 QDrag（保持拖到别的卡片/资源管理器仍然可用）。
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QMimeData, QObject, Qt, QUrl
from PySide6.QtGui import QDrag

OUTSIDE_MARGIN = 18  # 指针离开视图边缘多少像素才算"拖出去"


class SelectDragFilter(QObject):
    def __init__(self, tile) -> None:
        super().__init__(tile)
        self.tile = tile
        self._press = None
        self._press_index = None
        self._dragging = False

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        etype = event.type()

        if etype == QEvent.Type.MouseButtonPress:
            if event.button() == Qt.MouseButton.LeftButton:
                self._press = event.position().toPoint()
                self._press_index = self.tile.view.indexAt(self._press)
                self._dragging = False
            return False

        if etype == QEvent.Type.MouseMove:
            if self._press is None or self._dragging:
                return False
            if not (event.buttons() & Qt.MouseButton.LeftButton):
                return False
            if self._press_index is None or not self._press_index.isValid():
                return False  # 空白处起手：交给 Qt 自己框选
            pos = event.position().toPoint()
            if obj.rect().adjusted(
                -OUTSIDE_MARGIN, -OUTSIDE_MARGIN, OUTSIDE_MARGIN, OUTSIDE_MARGIN
            ).contains(pos):
                return False  # 还在视图里：继续框选
            self._start_drag()
            return True

        if etype == QEvent.Type.MouseButtonRelease:
            self._press = None
            self._press_index = None
            self._dragging = False
        return False

    def _start_drag(self) -> None:
        self._dragging = True
        paths = self.tile.selected_paths()
        if not paths:
            self._reset()
            return
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(path) for path in paths])
        drag = QDrag(self.tile.view)
        drag.setMimeData(mime)
        try:
            drag.exec(Qt.DropAction.CopyAction | Qt.DropAction.MoveAction)
        finally:
            self._reset()

    def _reset(self) -> None:
        self._press = None
        self._press_index = None
        self._dragging = False
