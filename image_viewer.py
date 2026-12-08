"""内置图片查看器：打开就铺满窗口，← → 翻同一文件夹的图，滚轮缩放。

为什么自己做一个：Windows「照片」的同目录列表（UWP NeighboringFiles）只在资源管理器
自己的视图里打开时才带，第三方程序怎么调都拿不到，所以从本程序打开的照片翻不了页。

交互：
- `← →` / `PgUp PgDn` / 空格：上一张、下一张（末尾绕回开头）
- 滚轮：以鼠标为中心缩放；按住拖动平移
- `0`：适应窗口；`1`：100%；`+ -`：放大缩小
- `Esc` 关闭
"""

from __future__ import annotations

import os

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QImageReader, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".ico", ".tif", ".tiff"}
STEP_KEYS = (Qt.Key.Key_Right, Qt.Key.Key_PageDown, Qt.Key.Key_Space)
BACK_KEYS = (Qt.Key.Key_Left, Qt.Key.Key_PageUp)


def is_image(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in IMAGE_EXTS


class _View(QGraphicsView):
    """滚轮缩放 + 拖动平移 + 方向键翻页。"""

    stepped = Signal(int)   # +1 下一张，-1 上一张
    zoomChanged = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setRenderHint(self.renderHints().SmoothPixmapTransform)
        self.setFrameShape(QGraphicsView.Shape.NoFrame)
        self.setBackgroundBrush(Qt.GlobalColor.black)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def wheelEvent(self, event) -> None:  # noqa: N802
        if not event.angleDelta().y():
            return super().wheelEvent(event)
        self.zoom_by(1.15 if event.angleDelta().y() > 0 else 1 / 1.15)
        event.accept()

    def zoom_by(self, factor: float) -> None:
        target = self.transform().m11() * factor
        if target < 0.02 or target > 40:
            return
        self.scale(factor, factor)
        self.zoomChanged.emit()

    def set_zoom(self, factor: float) -> None:
        current = self.transform().m11()
        if current <= 0:
            return
        self.scale(factor / current, factor / current)
        self.zoomChanged.emit()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        key = event.key()
        # 方向键默认被 QGraphicsView 拿去滚动了，必须先拦下来翻页
        if key in STEP_KEYS:
            self.stepped.emit(1)
            event.accept()
            return
        if key in BACK_KEYS:
            self.stepped.emit(-1)
            event.accept()
            return
        super().keyPressEvent(event)


class ImageViewer(QDialog):
    def __init__(self, paths: list[str], start: int = 0, parent=None) -> None:
        super().__init__(parent)
        self.paths = [p for p in paths if is_image(p)]
        self.index = max(0, min(start, len(self.paths) - 1)) if self.paths else 0
        self._auto_fit = True

        self.setWindowTitle("图片查看")
        self.resize(1000, 740)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.scene = QGraphicsScene(self)
        self.item = QGraphicsPixmapItem()
        self.scene.addItem(self.item)
        self.view = _View(self)
        self.view.setScene(self.scene)
        self.view.stepped.connect(self.next_image)
        self.view.zoomChanged.connect(self._on_zoom_changed)
        layout.addWidget(self.view, 1)

        foot = QHBoxLayout()
        foot.setContentsMargins(10, 6, 10, 6)
        foot.setSpacing(8)
        self.prev_btn = QPushButton("‹ 上一张", self)
        self.prev_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.prev_btn.clicked.connect(lambda: self.next_image(-1))
        self.next_btn = QPushButton("下一张 ›", self)
        self.next_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.next_btn.clicked.connect(lambda: self.next_image(1))
        self.fit_btn = QPushButton("适应窗口", self)
        self.fit_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.fit_btn.clicked.connect(self.fit_window)
        self.status = QLabel("", self)
        self.status.setObjectName("Hint")
        foot.addWidget(self.prev_btn)
        foot.addWidget(self.next_btn)
        foot.addWidget(self.fit_btn)
        foot.addWidget(self.status, 1)
        layout.addLayout(foot)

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
        self._auto_fit = True
        self._schedule_fit()
        size_kb = os.path.getsize(path) / 1024 if os.path.exists(path) else 0
        self.setWindowTitle(f"{os.path.basename(path)} — 图片查看")
        self._update_status(pixmap, size_kb)

    def _update_status(self, pixmap: QPixmap | None = None, size_kb: float | None = None) -> None:
        pixmap = pixmap or self.item.pixmap()
        if size_kb is None:
            path = self.paths[self.index] if self.paths else ""
            size_kb = os.path.getsize(path) / 1024 if path and os.path.exists(path) else 0
        zoom = int(round(self.view.transform().m11() * 100))
        self.status.setText(
            f"{self.index + 1}/{len(self.paths)} · {pixmap.width()}×{pixmap.height()} · "
            f"{size_kb:.0f} KB · {zoom}%　← → 翻页，滚轮缩放，0 适应窗口，Esc 关闭"
        )

    def _on_zoom_changed(self) -> None:
        self._auto_fit = False
        self._update_status()

    # ------------------------------------------------------------------ 缩放
    def _schedule_fit(self) -> None:
        """等这一轮布局结束再算：load 时控件还没拿到真实尺寸，直接 fitInView 会算成 2%。"""
        if self._auto_fit:
            QTimer.singleShot(0, self._deferred_fit)

    def _deferred_fit(self) -> None:
        if self._auto_fit:
            self.fit_window()

    def fit_window(self, emit: bool = True) -> None:
        pixmap = self.item.pixmap()
        if pixmap.isNull():
            return
        if self.view.viewport().width() < 50 or self.view.viewport().height() < 50:
            return  # 还没布局好，等 resize / 定时器再来
        self.view.resetTransform()
        self.view.fitInView(self.item, Qt.AspectRatioMode.KeepAspectRatio)
        self._auto_fit = True
        if emit:
            self._update_status()

    def actual_size(self) -> None:
        self.view.set_zoom(1.0)
        self._auto_fit = False

    # ------------------------------------------------------------------ 翻页
    def next_image(self, step: int) -> None:
        if not self.paths:
            return
        self.index = (self.index + step) % len(self.paths)
        self.load_current()

    # ------------------------------------------------------------------ 事件
    def keyPressEvent(self, event) -> None:  # noqa: N802
        key = event.key()
        if key in STEP_KEYS:
            self.next_image(1)
            event.accept()
            return
        if key in BACK_KEYS:
            self.next_image(-1)
            event.accept()
            return
        if key in (Qt.Key.Key_0, Qt.Key.Key_Home):
            self.fit_window()
            event.accept()
            return
        if key in (Qt.Key.Key_1, Qt.Key.Key_End):
            self.actual_size()
            event.accept()
            return
        if key in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self.view.zoom_by(1.2)
            event.accept()
            return
        if key == Qt.Key.Key_Minus:
            self.view.zoom_by(1 / 1.2)
            event.accept()
            return
        if key == Qt.Key.Key_Escape:
            self.close()
            event.accept()
            return
        super().keyPressEvent(event)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        # 没手动缩放过就跟着窗口走：每次打开都铺满，不用自己拉
        self._schedule_fit()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._schedule_fit()
        # 焦点必须落在看图区：否则方向键被主窗口接走，看着就像「翻不了页」
        self.view.setFocus(Qt.FocusReason.OtherFocusReason)
        QTimer.singleShot(0, self._grab_focus)
        QTimer.singleShot(120, self._deferred_fit)  # 布局彻底稳定后再算一次

    def _grab_focus(self) -> None:
        self.raise_()
        self.activateWindow()
        self.view.setFocus(Qt.FocusReason.OtherFocusReason)
