"""磁盘占用 treemap：方块面积＝目录大小，点方块进入下一层。"""

from __future__ import annotations

import os

from PySide6.QtCore import QRectF, Qt, QThread, Signal
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from sizestat import human_size

PALETTE = ["#fe8019", "#8ec07c", "#83a598", "#d3869b", "#fabd2f", "#b8bb26", "#fb4934", "#b16286"]


class _Scan(QThread):
    done = Signal(list)  # [(name, size)]

    def __init__(self, folder: str, parent=None) -> None:
        super().__init__(parent)
        self.folder = folder
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def run(self) -> None:  # noqa: D102
        items: list[tuple[str, int]] = []
        try:
            entries = list(os.scandir(self.folder))
        except OSError:
            self.done.emit([])
            return
        for entry in entries:
            if self._stop:
                return
            try:
                if entry.is_dir(follow_symlinks=False):
                    items.append((entry.name, _dir_size(entry.path, lambda: self._stop)))
                elif entry.is_file(follow_symlinks=False):
                    items.append((entry.name, entry.stat(follow_symlinks=False).st_size))
            except OSError:
                continue
        items.sort(key=lambda item: item[1], reverse=True)
        self.done.emit(items[:60])


def _dir_size(path: str, stop) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        if stop():
            return total
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                continue
    return total


class _Treemap(QWidget):
    clicked = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.items: list[tuple[str, int]] = []
        self.rects: list[tuple[QRectF, str, int]] = []
        self.setMinimumSize(400, 300)

    def set_items(self, items: list[tuple[str, int]]) -> None:
        self.items = items
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor("#141210"))
        self.rects = []
        if not self.items:
            painter.setPen(QColor("#8a8070"))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "没有可显示的内容")
            return
        total = sum(size for _name, size in self.items) or 1
        area = QRectF(self.rect()).adjusted(4, 4, -4, -4)
        self._layout(area, list(self.items), total, painter)

    def _layout(self, area: QRectF, items: list, total: int, painter: QPainter) -> None:
        """简化的切片式布局：按面积比例横竖交替切。"""
        if not items or area.width() < 6 or area.height() < 6:
            return
        remaining = total
        x, y, width, height = area.x(), area.y(), area.width(), area.height()
        horizontal = width >= height
        for index, (name, size) in enumerate(items):
            ratio = size / remaining if remaining else 0
            if index == len(items) - 1:
                cell = QRectF(x, y, width, height)
            elif horizontal:
                cell = QRectF(x, y, width * ratio, height)
                x += cell.width()
                width -= cell.width()
            else:
                cell = QRectF(x, y, width, height * ratio)
                y += cell.height()
                height -= cell.height()
            remaining -= size
            if cell.width() < 2 or cell.height() < 2:
                continue
            color = QColor(PALETTE[index % len(PALETTE)])
            painter.setPen(QColor("#141210"))
            painter.setBrush(color)
            painter.drawRect(cell)
            if cell.width() > 60 and cell.height() > 28:
                painter.setPen(QColor("#141210"))
                font = QFont("Microsoft YaHei UI", 8)
                painter.setFont(font)
                text = f"{name}\n{human_size(size)}"
                painter.drawText(cell.adjusted(4, 2, -4, -2), Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap, text)
            self.rects.append((cell, name, size))

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        pos = event.position()
        for cell, name, _size in self.rects:
            if cell.contains(pos):
                self.clicked.emit(name)
                return


class TreemapDialog(QDialog):
    def __init__(self, folder: str, parent=None) -> None:
        super().__init__(parent)
        self.folder = folder
        self.history: list[str] = []
        self.worker: _Scan | None = None
        self.setWindowTitle("磁盘占用")
        self.resize(880, 620)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)

        bar = QHBoxLayout()
        self.path_label = QLabel(folder, self)
        self.path_label.setObjectName("Hint")
        self.back_btn = QPushButton("← 返回", self)
        self.back_btn.clicked.connect(self.go_back)
        self.info = QLabel("", self)
        self.info.setObjectName("Hint")
        bar.addWidget(self.back_btn)
        bar.addWidget(self.path_label, 1)
        bar.addWidget(self.info)
        layout.addLayout(bar)

        self.view = _Treemap(self)
        self.view.clicked.connect(self.drill)
        layout.addWidget(self.view, 1)

        self.scan()

    def scan(self) -> None:
        self.path_label.setText(self.folder)
        self.info.setText("统计中…")
        self.view.set_items([])
        self.worker = _Scan(self.folder, self)
        self.worker.done.connect(self._on_done)
        self.worker.start()

    def _on_done(self, items: list) -> None:
        total = sum(size for _name, size in items)
        self.info.setText(f"{len(items)} 项 · 共 {human_size(total)}")
        self.view.set_items(items)

    def drill(self, name: str) -> None:
        target = os.path.join(self.folder, name)
        if not os.path.isdir(target):
            return
        self.history.append(self.folder)
        self.folder = target
        self.scan()

    def go_back(self) -> None:
        if self.history:
            self.folder = self.history.pop()
            self.scan()

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.worker is not None:
            self.worker.stop()
            self.worker.wait(1200)
        super().closeEvent(event)
