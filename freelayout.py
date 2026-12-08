"""自由布局：卡片像面板一样随便拖、拖右下角改大小，靠近边缘会吸附。

默认还是网格排布（自动算列数）；这里只在打开「自由布局」时接管：
把卡片从 QGridLayout 里挪到一个没有布局的画布上，位置和大小写进 state.json，
下次开窗照原样摆回去。

吸附（贴边）分两种：贴着画布左 / 右 / 上 / 下边，或者贴着另一张卡片的边。
吸附瞬间会亮一条高亮线，告诉你对齐到哪了。
"""

from __future__ import annotations

import os

from PySide6.QtCore import QEvent, QObject, QPoint, Qt
from PySide6.QtWidgets import QFrame, QWidget

SNAP = 12          # 吸附距离（像素）
MIN_W, MIN_H = 260, 170
DEFAULT_H = 360    # 新卡片默认高度：比这高就一屏放不下第二张了
GRIP = 16          # 右下角抓手边长


class _Grip(QWidget):
    """右下角改大小的抓手。"""

    def __init__(self, tile, controller: "FreeLayout") -> None:
        super().__init__(tile)
        self.tile = tile
        self.controller = controller
        self.setFixedSize(GRIP, GRIP)
        self.setCursor(Qt.CursorShape.SizeFDiagCursor)
        self.setObjectName("TileGrip")
        self.setToolTip("拖这里改大小")
        self.show()

    def paintEvent(self, event) -> None:  # noqa: N802
        """画三道斜纹，不然抓手是透明的，用户不知道能拖。"""
        from PySide6.QtGui import QColor, QPainter, QPen

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor(255, 255, 255, 150), 1.6))
        size = self.width()
        for offset in (4, 8, 12):
            painter.drawLine(size - offset, size - 1, size - 1, size - offset)
        painter.end()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.controller.begin_resize(self.tile, event.globalPosition().toPoint())
            event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        self.controller.resize_to(event.globalPosition().toPoint())
        event.accept()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self.controller.end_resize()
        event.accept()


class FreeLayout(QObject):
    def __init__(self, window, host: QWidget) -> None:
        super().__init__(window)
        self.window = window
        self.host = host
        self.enabled = False
        self._tiles: list = []
        self._dragging = None      # (tile, 鼠标按下点, 卡片原始位置)
        self._resizing = None      # (tile, 按下点, 原始大小)
        self._guides: list[QFrame] = []
        self._build_guides()

    # ------------------------------------------------------------------ 开关
    def set_enabled(self, enabled: bool) -> None:
        self.enabled = bool(enabled)
        for tile in self._tiles:
            self._sync_tile(tile)

    def attach(self, tile) -> None:
        """可重复调用：抓手只在第一次建，事件过滤器重新装一次也无害。"""
        if tile not in self._tiles:
            self._tiles.append(tile)
        header = getattr(tile, "header", None)
        if header is not None:
            header.removeEventFilter(self)
            header.installEventFilter(self)
            header.setCursor(Qt.CursorShape.SizeAllCursor)
            header.setToolTip("拖动这张卡片")
        if getattr(tile, "_grip", None) is None:
            tile._grip = _Grip(tile, self)
        self._sync_tile(tile)

    def detach(self, tile) -> None:
        header = getattr(tile, "header", None)
        if header is not None:
            header.removeEventFilter(self)
            header.setCursor(Qt.CursorShape.ArrowCursor)
            header.setToolTip("")
        grip = getattr(tile, "_grip", None)
        if grip is not None:
            grip.hide()
        if tile in self._tiles:
            self._tiles.remove(tile)

    def _sync_tile(self, tile) -> None:
        grip = getattr(tile, "_grip", None)
        if grip is not None:
            grip.setVisible(self.enabled)
            if self.enabled:
                self._place_grip(tile)

    def _place_grip(self, tile) -> None:
        grip = getattr(tile, "_grip", None)
        if grip is not None:
            grip.move(tile.width() - GRIP, tile.height() - GRIP)
            grip.raise_()

    # ------------------------------------------------------------------ 排布
    def apply(self, tiles: list) -> None:
        """摆一遍：有存过的位置就用存的；没有的按「一行几张、卡片多高」算个初值。

        初值高度用 DEFAULT_H（约 360）而不是按视口高度取比例——
        卡片比窗口还高的话，一屏只看得见一张，还得滚，很别扭。
        """
        for stale in [tile for tile in self._tiles if tile not in tiles]:
            self.detach(stale)
        for tile in tiles:
            self.attach(tile)
        self._tiles = list(tiles)
        self.host.resize(self._canvas_size(tiles))
        area = self.host.size()

        columns = max(1, min(len(tiles), area.width() // (MIN_W + 24)))
        cell_w = max(MIN_W, (area.width() - 16 - 12 * (columns - 1)) // columns)
        height = min(DEFAULT_H, max(MIN_H, area.height() - 16))

        saved_map = {id(tile): self._saved_geometry(tile) for tile in tiles}
        any_saved = any(saved_map.values())

        bottom = 8
        if any_saved:
            for tile in tiles:
                saved = saved_map[id(tile)]
                if saved:
                    bottom = max(bottom, saved[1] + saved[3] + 12)

        for index, tile in enumerate(tiles):
            saved = saved_map[id(tile)]
            if saved:
                x, y, w, h = saved
                tile.setGeometry(
                    self._clamp(x, 0, max(0, area.width() - MIN_W)),
                    max(0, y),
                    max(MIN_W, w),
                    max(MIN_H, h),
                )
            elif any_saved:
                # 中途新加的卡片：放到现有卡片下面，别压在别人身上
                tile.setGeometry(8, bottom, cell_w, height)
                bottom += height + 12
            else:
                column = index % columns
                row = index // columns
                tile.setGeometry(
                    8 + column * (cell_w + 12),
                    8 + row * (height + 12),
                    cell_w,
                    height,
                )
            tile.setMinimumSize(MIN_W, MIN_H)
            tile.setMaximumSize(16777215, 16777215)
            tile.resize(tile.width(), tile.height())
            tile.show()
            self._place_grip(tile)
        self._update_host(tiles)

    def _canvas_size(self, tiles: list):
        from PySide6.QtCore import QSize

        viewport = self.window.scroll.viewport().size()
        width = max(viewport.width(), 600)
        height = max(viewport.height(), 400)
        for tile in tiles:
            geometry = tile.geometry()
            width = max(width, geometry.right() + 16)
            height = max(height, geometry.bottom() + 16)
        return QSize(width, height)

    def _update_host(self, tiles=None) -> None:
        from PySide6.QtCore import QSize

        tiles = tiles or self._tiles
        width = 0
        height = 0
        for tile in tiles:
            geometry = tile.geometry()
            width = max(width, geometry.right() + 16)
            height = max(height, geometry.bottom() + 16)
        viewport = self.window.scroll.viewport().size()
        self.host.setMinimumSize(QSize(max(width, viewport.width()), max(height, viewport.height())))

    # ------------------------------------------------------------------ 拖动
    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if not self.enabled:
            return super().eventFilter(obj, event)
        tile = self._tile_of_header(obj)
        if tile is None:
            return super().eventFilter(obj, event)
        kind = event.type()
        if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            if self._hits_child(tile, event.position().toPoint()):
                return False          # 按在按钮/输入框上，交还给控件
            self.begin_drag(tile, event.globalPosition().toPoint())
            return True
        if kind == QEvent.Type.MouseMove and self._dragging is not None:
            self.drag_to(event.globalPosition().toPoint())
            return True
        if kind == QEvent.Type.MouseButtonRelease and self._dragging is not None:
            self.end_drag()
            return True
        return super().eventFilter(obj, event)

    def _tile_of_header(self, obj):
        for tile in self._tiles:
            if getattr(tile, "header", None) is obj:
                return tile
        return None

    def _hits_child(self, tile, pos: QPoint) -> bool:
        """按下的点是不是落在头部的某个子控件（按钮、地址栏）上。"""
        header = getattr(tile, "header", None)
        if header is None:
            return False
        child = header.childAt(pos)
        return child is not None and child is not header

    def begin_drag(self, tile, global_pos: QPoint) -> None:
        self._dragging = (tile, global_pos, tile.pos())
        tile.raise_()

    def drag_to(self, global_pos: QPoint) -> None:
        if self._dragging is None:
            return
        tile, start, origin = self._dragging
        delta = global_pos - start
        x = origin.x() + delta.x()
        y = origin.y() + delta.y()
        x, y, guides_x, guides_y = self._snap(tile, x, y)
        tile.move(x, y)
        self._show_guides(guides_x, guides_y)

    def end_drag(self) -> None:
        if self._dragging is None:
            return
        tile = self._dragging[0]
        self._dragging = None
        self._hide_guides()
        self._place_grip(tile)
        self._update_host()
        self._save(tile)

    # ------------------------------------------------------------------ 改大小
    def begin_resize(self, tile, global_pos: QPoint) -> None:
        self._resizing = (tile, global_pos, tile.width(), tile.height())
        tile.raise_()

    def resize_to(self, global_pos: QPoint) -> None:
        if self._resizing is None:
            return
        tile, start, width, height = self._resizing
        delta = global_pos - start
        new_w = max(MIN_W, width + delta.x())
        new_h = max(MIN_H, height + delta.y())
        new_w, new_h, guides_x, guides_y = self._snap_size(tile, new_w, new_h)
        tile.resize(new_w, new_h)
        self._place_grip(tile)
        self._show_guides(guides_x, guides_y)

    def end_resize(self) -> None:
        if self._resizing is None:
            return
        tile = self._resizing[0]
        self._resizing = None
        self._hide_guides()
        self._update_host()
        self._save(tile)

    # ------------------------------------------------------------------ 吸附
    def _snap(self, tile, x: int, y: int):
        """返回吸附后的 x/y，以及要亮出来的对齐线（没有就是 None）。"""
        area = self.host.size()
        guide_x = guide_y = None
        # 贴画布左/右/上/下
        if abs(x) <= SNAP:
            x, guide_x = 0, 0
        elif abs(x + tile.width() - area.width()) <= SNAP:
            x, guide_x = area.width() - tile.width(), area.width()
        if abs(y) <= SNAP:
            y, guide_y = 0, 0
        elif abs(y + tile.height() - area.height()) <= SNAP:
            y, guide_y = area.height() - tile.height(), area.height()
        # 贴别的卡片
        for other in self._tiles:
            if other is tile or not other.isVisible():
                continue
            rect = other.geometry()
            for candidate in (rect.left(), rect.right() - tile.width()):
                if abs(x - candidate) <= SNAP:
                    x, guide_x = candidate, candidate
            for candidate in (rect.top(), rect.bottom() - tile.height()):
                if abs(y - candidate) <= SNAP:
                    y, guide_y = candidate, candidate
        x = max(-0, min(x, max(0, area.width() - tile.width())))
        y = max(0, min(y, max(0, area.height() - tile.height())))
        return x, y, guide_x, guide_y

    def _snap_size(self, tile, width: int, height: int):
        area = self.host.size()
        guide_x = guide_y = None
        if abs(tile.x() + width - area.width()) <= SNAP:
            width, guide_x = area.width() - tile.x(), area.width()
        if abs(tile.y() + height - area.height()) <= SNAP:
            height, guide_y = area.height() - tile.y(), area.height()
        for other in self._tiles:
            if other is tile or not other.isVisible():
                continue
            rect = other.geometry()
            for candidate in (rect.left(), rect.right()):
                if abs(tile.x() + width - candidate) <= SNAP:
                    width, guide_x = candidate - tile.x(), candidate
            for candidate in (rect.top(), rect.bottom()):
                if abs(tile.y() + height - candidate) <= SNAP:
                    height, guide_y = candidate - tile.y(), candidate
        return max(MIN_W, width), max(MIN_H, height), guide_x, guide_y

    # ------------------------------------------------------------------ 对齐线
    def _build_guides(self) -> None:
        for _ in range(2):
            line = QFrame(self.host)
            line.setObjectName("SnapGuide")
            line.setStyleSheet("background: #ff5c3d;")
            line.hide()
            self._guides.append(line)

    def _show_guides(self, guide_x, guide_y) -> None:
        vertical, horizontal = self._guides
        area = self.host.size()
        if guide_x is not None:
            vertical.setGeometry(int(guide_x), 0, 1, area.height())
            vertical.show()
            vertical.raise_()
        else:
            vertical.hide()
        if guide_y is not None:
            horizontal.setGeometry(0, int(guide_y), area.width(), 1)
            horizontal.show()
            horizontal.raise_()
        else:
            horizontal.hide()

    def _hide_guides(self) -> None:
        for line in self._guides:
            line.hide()

    # ------------------------------------------------------------------ 存取
    def _key(self, tile) -> str:
        return os.path.normcase(getattr(tile, "current_path", "") or "")

    def _saved_geometry(self, tile):
        store = getattr(self.window, "_state", {}).get("free_geo") or {}
        value = store.get(self._key(tile))
        if isinstance(value, (list, tuple)) and len(value) == 4:
            try:
                return [int(v) for v in value]
            except (TypeError, ValueError):
                return None
        return None

    def _save(self, tile) -> None:
        state = getattr(self.window, "_state", None)
        if state is None:
            return
        store = state.setdefault("free_geo", {})
        geometry = tile.geometry()
        store[self._key(tile)] = [geometry.x(), geometry.y(), geometry.width(), geometry.height()]
        saver = getattr(self.window, "_schedule_save", None)
        if callable(saver):
            saver()

    @staticmethod
    def _clamp(value: int, low: int, high: int) -> int:
        return max(low, min(value, high))
