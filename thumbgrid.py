"""缩略图网格：QListView 图标模式 + 图片缩略图委托。

缩略图按需加载并缓存（按修改时间失效），只处理常见图片格式，其它类型用系统图标。
"""

from __future__ import annotations

import hashlib
import os

from PySide6.QtCore import QModelIndex, QRect, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QImageReader, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QFileIconProvider, QStyle, QStyledItemDelegate

import pdfthumb

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".ico", ".tif", ".tiff"}
THUMB_SIZE = 96
CACHE_LIMIT = 400


class ThumbCache:
    """路径 → (mtime, 缩略图)；内存 LRU + 落盘缓存（重启后秒出图）。"""

    def __init__(self, disk_dir: str | None = None) -> None:
        self._items: dict[str, tuple[float, QPixmap]] = {}
        self.disk_dir = disk_dir or os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "userdata", "thumbs"
        )
        try:
            os.makedirs(self.disk_dir, exist_ok=True)
        except OSError:
            self.disk_dir = ""

    def _disk_path(self, path: str, mtime: float, size: int) -> str:
        if not self.disk_dir:
            return ""
        key = hashlib.md5(f"{path}|{int(mtime)}|{size}".encode("utf-8")).hexdigest()
        return os.path.join(self.disk_dir, key + ".png")

    def get(self, path: str, size: int = THUMB_SIZE) -> QPixmap | None:
        ext = os.path.splitext(path)[1].lower()
        if ext not in IMAGE_EXTS and ext != ".pdf":
            return None
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            return None
        cached = self._items.get(path)
        if cached and cached[0] == mtime:
            return cached[1]

        disk = self._disk_path(path, mtime, size)
        if disk and os.path.exists(disk):
            pixmap = QPixmap(disk)
            if not pixmap.isNull():
                self._items[path] = (mtime, pixmap)
                return pixmap

        if ext == ".pdf":
            pixmap = pdfthumb.render_page(path, max(160, size * 2))
            if pixmap is None:
                return None
            if len(self._items) >= CACHE_LIMIT:
                self._items.pop(next(iter(self._items)), None)
            self._items[path] = (mtime, pixmap)
            return pixmap

        reader = QImageReader(path)
        reader.setAutoTransform(True)
        source = reader.size()
        if source.isValid() and (source.width() > size or source.height() > size):
            reader.setScaledSize(
                source.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio)
            )
        image = reader.read()
        if image.isNull():
            return None
        pixmap = QPixmap.fromImage(image)
        if disk:
            try:
                pixmap.save(disk, "PNG")
            except Exception:  # noqa: BLE001
                pass
        if len(self._items) >= CACHE_LIMIT:
            self._items.pop(next(iter(self._items)), None)
        self._items[path] = (mtime, pixmap)
        return pixmap

    def clear(self) -> None:
        self._items.clear()


class ThumbDelegate(QStyledItemDelegate):
    """图标模式下的绘制：选中底色 + 缩略图 + 文件名。"""

    def __init__(self, tile, cache: ThumbCache) -> None:
        super().__init__(tile)
        self.tile = tile
        self.cache = cache
        self.icons = QFileIconProvider()

    def sizeHint(self, option, index: QModelIndex) -> QSize:  # noqa: N802
        size = getattr(self.tile, "_thumb_size", THUMB_SIZE)
        return QSize(size + 20, size + 40)

    def paint(self, painter: QPainter, option, index: QModelIndex) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = option.rect.adjusted(3, 3, -3, -3)

        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        if selected or hovered:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, 22 if hovered and not selected else 0))
            if selected:
                painter.setBrush(QColor(self._selection_color()))
            painter.drawRoundedRect(rect, 8, 8)

        path = self._path_of(index)
        thumb = self.cache.get(path) if path else None
        side = getattr(self.tile, "_thumb_size", THUMB_SIZE)
        box = QRect(rect.left() + (rect.width() - side) // 2, rect.top() + 8, side, side)
        if thumb is not None:
            scaled = thumb.scaled(
                side, side,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            target = QRect(
                box.left() + (side - scaled.width()) // 2,
                box.top() + (side - scaled.height()) // 2,
                scaled.width(),
                scaled.height(),
            )
            painter.drawPixmap(target, scaled)
        else:
            icon: QIcon = index.data(Qt.ItemDataRole.DecorationRole)
            if icon is None or icon.isNull():
                icon = self.icons.icon(QFileIconProvider.IconType.File)
            icon.paint(painter, box, Qt.AlignmentFlag.AlignCenter)

        name = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        text_rect = QRect(rect.left() + 4, box.bottom() + 6, rect.width() - 8, rect.bottom() - box.bottom() - 8)
        painter.setPen(QPen(QColor(self._text_color())))
        metrics = painter.fontMetrics()
        elided = metrics.elidedText(name, Qt.TextElideMode.ElideMiddle, text_rect.width())
        painter.drawText(text_rect, int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop), elided)
        painter.restore()

    def _path_of(self, index: QModelIndex) -> str:
        proxy = self.tile._proxy
        source = proxy.mapToSource(index)
        return self.tile._model.filePath(source)

    def _selection_color(self) -> QColor:
        color = self.tile.palette().color(self.tile.palette().ColorRole.Highlight)
        return QColor(color.red(), color.green(), color.blue(), 200)

    def _text_color(self) -> QColor:
        return self.tile.palette().color(self.tile.palette().ColorRole.Text)
