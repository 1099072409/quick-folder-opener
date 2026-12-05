"""左键框选 + 拖出卡片。

Qt 的 `QTableView` 只有在 `dragEnabled=False` 时才会在**任意位置**（包括文件行上）
用左键拖拽做框选；一旦打开内置拖拽，拖文件行就变成"拖文件"，框选只能在空白处起手，
列表装满时根本没地方下手。

所以这里关掉内置拖拽、自己接管：左键拖动 = 框选；只有指针**拖出卡片视图**时才
发起一次 QDrag（保持拖到别的卡片/资源管理器仍然可用）。
"""

from __future__ import annotations

import os

from PySide6.QtCore import QEvent, QItemSelectionModel, QMimeData, QObject, Qt, QUrl
from PySide6.QtGui import QDrag
from PySide6.QtWidgets import QApplication

OUTSIDE_MARGIN = 18  # 指针离开视图边缘多少像素才算"拖出去"


class SelectDragFilter(QObject):
    def __init__(self, tile) -> None:
        super().__init__(tile)
        self.tile = tile
        self._press = None
        self._press_index = None
        self._dragging = False
        self._on_selected = False  # 按下的那一行本来就在选区里
        self._swallow_release = False
        self._after_drag = False  # 拖完到松开之间，屏蔽一切鼠标移动

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        etype = event.type()

        if etype == QEvent.Type.MouseButtonPress:
            if event.button() == Qt.MouseButton.LeftButton:
                self._press = event.position().toPoint()
                self._press_index = self.tile.view.indexAt(self._press)
                self._dragging = False
                self._on_selected = self._pressed_selected()
            return False

        if etype == QEvent.Type.MouseMove:
            if self._after_drag:
                return True  # 拖拽结束后到松手前，别让 Qt 再动选区
            if self._press is None or self._dragging:
                return False
            if not (event.buttons() & Qt.MouseButton.LeftButton):
                return False
            if self._press_index is None or not self._press_index.isValid():
                return False  # 空白处起手：交给 Qt 自己框选
            pos = event.position().toPoint()

            # 按在已选中的行上：稍微一动就开始拖（拖的是整片选区），
            # 否则 Qt 会重新框选、把多选塌成一行。
            if self._on_selected:
                moved = (pos - self._press).manhattanLength()
                if moved > QApplication.startDragDistance():
                    self._start_drag()
                # 一律吞掉：哪怕还没到拖拽阈值，也不能让 Qt 重新框选，
                # 否则选区会在拖起来之前就被清成一行
                return True

            if obj.rect().adjusted(
                -OUTSIDE_MARGIN, -OUTSIDE_MARGIN, OUTSIDE_MARGIN, OUTSIDE_MARGIN
            ).contains(pos):
                return False  # 还在视图里：继续框选
            self._start_drag()
            return True

        if etype == QEvent.Type.MouseButtonRelease:
            if self._swallow_release:
                # 拖完之后的这次释放不能再交给 Qt，否则它会把选区塌成按下的那一行
                self._swallow_release = False
                self._reset()
                return True
            self._reset()
        return False

    def _pressed_selected(self) -> bool:
        """按下的那一行是否已经在选区里。"""
        if self._press_index is None or not self._press_index.isValid():
            return False
        model = self.tile._proxy
        source = model.mapToSource(self._press_index)
        path = self.tile._model.filePath(source)
        return os.path.normcase(path) in {
            os.path.normcase(p) for p in self.tile.selected_paths()
        }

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
            self._swallow_release = True
            self._after_drag = True
            self._restore_selection(paths)

    def _restore_selection(self, paths) -> None:
        """拖完把选区恢复回去（Qt 的按下-释放逻辑会把它压成一行）。"""
        try:
            wanted = {os.path.normcase(path) for path in paths}
            view = self.tile.view
            model = self.tile._proxy
            selection = view.selectionModel()
            root = view.rootIndex()
            selection.clearSelection()
            for row in range(model.rowCount(root)):
                index = model.index(row, 0, root)
                path = self.tile._model.filePath(model.mapToSource(index))
                if os.path.normcase(path) in wanted:
                    selection.select(
                        index,
                        QItemSelectionModel.SelectionFlag.Select
                        | QItemSelectionModel.SelectionFlag.Rows,
                    )
        except Exception:  # noqa: BLE001
            pass

    def _reset(self) -> None:
        self._press = None
        self._press_index = None
        self._dragging = False
        self._on_selected = False
        self._after_drag = False
