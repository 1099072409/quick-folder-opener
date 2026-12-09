"""卡片大小：位置还是自动排（按列数流动），但每张卡片能自己拖大小。

为什么不做自由画布：卡片能随便拖以后，窗口一改大小就得自己重新摆，反而累。
所以这里只管大小——宽度、高度按文件夹路径记住，位置由 `flow()` 重新算：
一行排满就换行，每行高度取该行最高的那张。

右下角那个斜纹抓手是唯一的交互入口，拖它改宽高，最小 260×170。
"""

from __future__ import annotations

import os

from PySide6.QtCore import QObject, Qt
from PySide6.QtWidgets import QWidget

MIN_W, MIN_H = 260, 170
DEFAULT_H = 360     # 新卡片默认高度：比这高就一屏放不下第二张
GAP = 10            # 卡片间距
PAD = 8             # 画布留白
GRIP = 16           # 右下角抓手边长


class _Grip(QWidget):
    """右下角改大小的抓手。"""

    def __init__(self, tile, controller: "CardLayout") -> None:
        super().__init__(tile)
        self.tile = tile
        self.controller = controller
        self.setFixedSize(GRIP, GRIP)
        self.setCursor(Qt.CursorShape.SizeFDiagCursor)
        self.setObjectName("TileGrip")
        self.setToolTip("拖这里改卡片大小")
        self.show()

    def paintEvent(self, event) -> None:  # noqa: N802
        """画三道斜纹，不然抓手是透明的，看不出来能拖。"""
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


class CardLayout(QObject):
    def __init__(self, window, host: QWidget) -> None:
        super().__init__(window)
        self.window = window
        self.host = host
        self._tiles: list = []
        self._resizing = None      # (tile, 按下点, 原始宽高)
        self._defaults = (MIN_W, DEFAULT_H)   # 最近一次排布用的「一格」尺寸，存比例要用

    # ------------------------------------------------------------------ 挂载
    def attach(self, tile) -> None:
        if tile not in self._tiles:
            self._tiles.append(tile)
        if getattr(tile, "_grip", None) is None:
            tile._grip = _Grip(tile, self)
        self._place_grip(tile)

    def detach(self, tile) -> None:
        grip = getattr(tile, "_grip", None)
        if grip is not None:
            grip.hide()
        if tile in self._tiles:
            self._tiles.remove(tile)

    def _place_grip(self, tile) -> None:
        grip = getattr(tile, "_grip", None)
        if grip is not None and grip.isVisible():
            grip.move(tile.width() - GRIP, tile.height() - GRIP)
            grip.raise_()

    # ------------------------------------------------------------------ 排布
    def apply(
        self,
        tiles: list,
        columns: int = 1,
        first_full: bool = False,
        default_height: int = DEFAULT_H,
    ) -> None:
        """按列数流式摆放；每张卡片用自己的宽高（存过的优先）。

        `default_height` 由窗口按视口高度算好传进来——「没拖过」的卡片要和
        原来的自动排布一样铺满一屏，不要固定成一个比窗口矮很多的高度。
        """
        for stale in [tile for tile in self._tiles if tile not in tiles]:
            self.detach(stale)
        for tile in tiles:
            self.attach(tile)
        self._tiles = list(tiles)

        # 列宽按**视口**算：画布会随卡片变宽而变大，拿画布尺寸当基准会让卡片越排越宽
        area = self.window.scroll.viewport().size()
        columns = max(1, int(columns or 1))
        full_w = max(MIN_W, area.width() - PAD * 2)
        col_w = max(MIN_W, (area.width() - PAD * 2 - GAP * (columns - 1)) // columns)

        self._defaults = (col_w, max(MIN_H, default_height))
        x, y, row_h = PAD, PAD, 0
        for index, tile in enumerate(tiles):
            width, height = self.size_of(tile, col_w, default_height)
            width = min(width, max(MIN_W, area.width() - PAD * 2))
            if first_full and index == 0:
                width = full_w
            if x > PAD and x + width > area.width() - PAD:
                x = PAD
                y += row_h + GAP
                row_h = 0
            tile.setMinimumSize(MIN_W, MIN_H)
            tile.setMaximumSize(16777215, 16777215)
            tile.setGeometry(x, y, width, height)
            tile.show()
            self._place_grip(tile)
            x += width + GAP
            row_h = max(row_h, height)
        self._update_host(tiles)

    def size_of(self, tile, default_w: int, default_h: int = DEFAULT_H) -> tuple[int, int]:
        """存的是**比例**（宽 = 一格的几倍、高 = 默认高的几倍），窗口变大变小都跟着走。

        老版本存的是绝对像素（>12 的值），读到就按像素用一次，下次拖动会自动改成比例。
        """
        store = getattr(self.window, "_state", {}).get("card_size") or {}
        value = store.get(self._key(tile))
        if isinstance(value, (list, tuple)) and len(value) == 2:
            try:
                first, second = float(value[0]), float(value[1])
            except (TypeError, ValueError):
                first = second = 0
            if 0 < first <= 12 and 0 < second <= 12:
                return (
                    max(MIN_W, int(round(default_w * first))),
                    max(MIN_H, int(round(default_h * second))),
                )
            if first > 12 and second > 12:
                return max(MIN_W, int(first)), max(MIN_H, int(second))
        return max(MIN_W, default_w), max(MIN_H, default_h)

    def _update_host(self, tiles=None) -> None:
        from PySide6.QtCore import QSize

        tiles = tiles if tiles is not None else self._tiles
        width = height = 0
        for tile in tiles:
            geometry = tile.geometry()
            width = max(width, geometry.right() + PAD + 1)
            height = max(height, geometry.bottom() + PAD + 1)
        viewport = self.window.scroll.viewport().size()
        self.host.setMinimumSize(
            QSize(max(width, viewport.width()), max(height, viewport.height()))
        )

    # ------------------------------------------------------------------ 改大小
    def begin_resize(self, tile, global_pos) -> None:
        self._resizing = (tile, global_pos, tile.width(), tile.height())
        tile.raise_()

    def resize_to(self, global_pos) -> None:
        if self._resizing is None:
            return
        tile, start, width, height = self._resizing
        delta = global_pos - start
        tile.resize(max(MIN_W, width + delta.x()), max(MIN_H, height + delta.y()))
        self._place_grip(tile)

    def end_resize(self) -> None:
        if self._resizing is None:
            return
        tile = self._resizing[0]
        self._resizing = None
        self._update_host()
        self._save(tile)
        # 改完宽度重新流一次，别和右边的卡片叠在一起
        reflow = getattr(self.window, "_reflow", None)
        if callable(reflow):
            self.window._last_layout_key = None
            reflow()

    # ------------------------------------------------------------------ 存取
    def _key(self, tile) -> str:
        return os.path.normcase(getattr(tile, "current_path", "") or "")

    def _save(self, tile) -> None:
        state = getattr(self.window, "_state", None)
        if state is None:
            return
        base_w, base_h = self._defaults
        store = state.setdefault("card_size", {})
        store[self._key(tile)] = [
            round(tile.width() / max(1, base_w), 3),
            round(tile.height() / max(1, base_h), 3),
        ]
        saver = getattr(self.window, "_schedule_save", None)
        if callable(saver):
            saver()
