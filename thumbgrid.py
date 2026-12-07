"""缩略图网格：QListView 图标模式 + 图片缩略图委托。

缩略图按需加载并缓存（按修改时间失效），只处理常见图片格式，其它类型用系统图标。
"""

from __future__ import annotations

import hashlib
import os

from PySide6.QtCore import QModelIndex, QObject, QRect, QRunnable, QSize, Qt, QThreadPool, Signal
from PySide6.QtGui import QColor, QIcon, QImageReader, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QFileIconProvider, QStyle, QStyledItemDelegate

import pdfthumb
import vidthumb

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".ico", ".tif", ".tiff"}
VIDEO_EXTS = {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".m4v", ".mpg", ".mpeg", ".ts"}
THUMB_SIZE = 96
CACHE_LIMIT = 400


class _VideoJob(QRunnable):
    """后台抽帧。只写 PNG 文件，QPixmap 留给界面线程加载（跨线程建 QPixmap 不安全）。"""

    def __init__(self, cache, path: str, mtime: float, size: int) -> None:
        super().__init__()
        self.cache = cache
        self.path = path
        self.mtime = mtime
        self.size = size

    def run(self) -> None:  # noqa: D102
        disk = self.cache._disk_path(self.path, self.mtime, self.size)
        try:
            if disk:
                vidthumb.render_to(self.path, disk, max(160, self.size * 2))
        finally:
            self.cache._pending.discard(self.path)
            try:
                self.cache.ready.emit()
            except RuntimeError:
                pass


class ThumbCache(QObject):
    """路径 → (mtime, 缩略图)；内存 LRU + 落盘缓存（重启后秒出图）。

    视频是异步的：第一次拿不到图，后台抽帧完成后发 ready 信号让视图重绘。
    """

    ready = Signal()

    def __init__(self, disk_dir: str | None = None) -> None:
        super().__init__()
        self._items: dict[str, tuple[float, QPixmap]] = {}
        self._pending: set[str] = set()
        self._pool = QThreadPool.globalInstance()
        self.disk_dir = disk_dir or os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "userdata", "thumbs"
        )
        try:
            os.makedirs(self.disk_dir, exist_ok=True)
        except OSError:
            self.disk_dir = ""

    def _remember(self, path: str, mtime: float, pixmap) -> None:
        """放进内存缓存，顺带做近似 LRU 淘汰。

        以前只有两条路径检查上限，从磁盘缓存命中的分支不受限——
        一个图多的目录翻久了，内存会一直涨。
        """
        self._items.pop(path, None)
        while len(self._items) >= CACHE_LIMIT:
            try:
                self._items.pop(next(iter(self._items)))
            except StopIteration:
                break
        self._items[path] = (mtime, pixmap)

    def _disk_path(self, path: str, mtime: float, size: int) -> str:
        if not self.disk_dir:
            return ""
        key = hashlib.md5(f"{path}|{int(mtime)}|{size}".encode("utf-8")).hexdigest()
        return os.path.join(self.disk_dir, key + ".png")

    def get(self, path: str, size: int = THUMB_SIZE) -> QPixmap | None:
        ext = os.path.splitext(path)[1].lower()
        if ext not in IMAGE_EXTS and ext not in VIDEO_EXTS and ext != ".pdf":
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
                self._remember(path, mtime, pixmap)
                return pixmap

        if ext in VIDEO_EXTS:
            disk_v = self._disk_path(path, mtime, size)
            if disk_v and os.path.exists(disk_v):
                pixmap = QPixmap(disk_v)
                if not pixmap.isNull():
                    self._remember(path, mtime, pixmap)
                    return pixmap
            if path not in self._pending:
                self._pending.add(path)
                self._pool.start(_VideoJob(self, path, mtime, size))
            return None

        if ext == ".pdf":
            pixmap = pdfthumb.render_page(path, max(160, size * 2))
            if pixmap is None:
                return None
            self._remember(path, mtime, pixmap)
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
        self._remember(path, mtime, pixmap)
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
