"""内置图片查看器：滚轮缩放、拖动平移、左右键翻页。"""

from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QImageReader, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QGraphicsView,
    QLabel,
    QVBoxLayout,
)

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".ico", ".tif", ".tiff"}


def is_image(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in IMAGE_EXTS


class _View(QGraphicsView):
    """滚轮缩放 + 拖动平移。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setRenderHint(self.renderHints().SmoothPixmapTransform)
        self.setFrameShape(QGraphicsView.Shape.NoFrame)
        self.setBackgroundBrush(Qt.GlobalColor.black)
        self.zoom = 1.0

    def wheelEvent(self, event) -> None:  # noqa: N802
        factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        self.zoom = max(0.05, min(20.0, self.zoom * factor))
        self.scale(factor, factor)
        event.accept()

    def reset_zoom(self) -> None:
        self.resetTransform()
        self.zoom = 1.0


class ImageViewer(QDialog):
    def __init__(self, paths: list[str], start: int = 0, parent=None) -> None:
        super().__init__(parent)
        self.paths = [p for p in paths if is_image(p)]
        self.index = max(0, min(start, len(self.paths) - 1)) if self.paths else 0
        self.setWindowTitle("图片查看")
        self.resize(980, 720)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.scene = QGraphicsScene(self)
        self.item = QGraphicsPixmapItem()
        self.scene.addItem(self.item)
        self.view = _View(self)
        self.view.setScene(self.scene)
        layout.addWidget(self.view, 1)

        self.status = QLabel("", self)
        self.status.setObjectName("Hint")
        self.status.setContentsMargins(10, 6, 10, 6)
        layout.addWidget(self.status)

        self.load_current()

    # ------------------------------------------------------------------ 显示
    def load_current(self) -> None:
        if not self.paths:
            self.status.setText("没有可显示的图片")
            return
        path = self.paths[self.index]
        reader = QImageReader(path)
        reader.setAutoTransform(True)
        image = reader.read()
        if image.isNull():
            self.status.setText(f"{os.path.basename(path)}：无法读取")
            return
        pixmap = QPixmap.fromImage(image)
        self.item.setPixmap(pixmap)
        self.scene.setSceneRect(pixmap.rect())
        self._fit_if_needed()
        size_kb = os.path.getsize(path) / 1024 if os.path.exists(path) else 0
        self.setWindowTitle(f"{os.path.basename(path)} — 图片查看")
        self.status.setText(
            f"{self.index + 1}/{len(self.paths)} · {pixmap.width()}×{pixmap.height()} · "
            f"{size_kb:.0f} KB · ← → 翻页，滚轮缩放，0 适应窗口，Esc 关闭"
        )

    def next_image(self, step: int) -> None:
        if not self.paths:
            return
        self.index = (self.index + step) % len(self.paths)
        self.load_current()

    # ------------------------------------------------------------------ 事件
    def keyPressEvent(self, event) -> None:  # noqa: N802
        key = event.key()
        if key in (Qt.Key.Key_Right, Qt.Key.Key_Space, Qt.Key.Key_PageDown):
            self.next_image(1)
            event.accept()
            return
        if key in (Qt.Key.Key_Left, Qt.Key.Key_PageUp):
            self.next_image(-1)
            event.accept()
            return
        if key in (Qt.Key.Key_0, Qt.Key.Key_Home):
            self.view.fitInView(self.item, Qt.AspectRatioMode.KeepAspectRatio)
            event.accept()
            return
        if key in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self.view.scale(1.2, 1.2)
            event.accept()
            return
        if key == Qt.Key.Key_Minus:
            self.view.scale(1 / 1.2, 1 / 1.2)
            event.accept()
            return
        if key == Qt.Key.Key_Escape:
            self.close()
            event.accept()
            return
        super().keyPressEvent(event)

    def _fit_if_needed(self) -> None:
        """只有图片比视口大时才缩到适应；小图保持 100%，不硬拉伸。"""
        pixmap = self.item.pixmap()
        if pixmap.isNull():
            return
        viewport = self.view.viewport().size()
        self.view.reset_zoom()
        if pixmap.width() > viewport.width() or pixmap.height() > viewport.height():
            self.view.fitInView(self.item, Qt.AspectRatioMode.KeepAspectRatio)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit_if_needed()
