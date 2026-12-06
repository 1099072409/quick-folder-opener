"""空格快速预览：选中文件按空格，弹出浮层预览图片/文本/文件夹概要。

只做「看一眼」这件事：图片按窗口大小缩放，文本读前 300 行，其它类型给基本信息。
再按空格或 Esc 关闭。
"""

from __future__ import annotations

import os
import time

from PySide6.QtCore import QEvent, QObject, QPoint, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImageReader, QPainter, QPixmap
from PySide6.QtWidgets import QLabel, QPlainTextEdit, QVBoxLayout, QWidget

import pdfthumb
import shellthumb

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".ico", ".tif", ".tiff"}
TEXT_EXTS = {
    ".txt", ".md", ".markdown", ".log", ".ini", ".cfg", ".conf", ".json", ".yml", ".yaml",
    ".xml", ".html", ".htm", ".css", ".js", ".ts", ".py", ".ps1", ".bat", ".cmd", ".sh",
    ".sql", ".csv", ".toml",
}
MAX_TEXT_BYTES = 300_000
MAX_LINES = 300


class PreviewPopup(QWidget):
    def __init__(self) -> None:
        super().__init__(None, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self.panel = QWidget(self)
        self.panel.setObjectName("PreviewPanel")
        self.panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.panel)

        inner = QVBoxLayout(self.panel)
        inner.setContentsMargins(12, 10, 12, 10)
        inner.setSpacing(6)

        self.title = QLabel(self.panel)
        self.title.setObjectName("PreviewTitle")
        self.meta = QLabel(self.panel)
        self.meta.setObjectName("PreviewMeta")

        self.image = QLabel(self.panel)
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image.setMinimumSize(320, 220)

        self.text = QPlainTextEdit(self.panel)
        self.text.setReadOnly(True)
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.text.setMinimumSize(560, 360)

        inner.addWidget(self.title)
        inner.addWidget(self.meta)
        inner.addWidget(self.image, 1)
        inner.addWidget(self.text, 1)

        self.setStyleSheet(
            """
            QWidget#PreviewPanel {
                background: #1b1815;
                border: 1px solid rgba(255, 255, 255, 0.16);
                border-radius: 12px;
            }
            QLabel#PreviewTitle { color: #f2e9d8; font-weight: 600; }
            QLabel#PreviewMeta { color: #a99c86; }
            QPlainTextEdit {
                background: transparent; border: none; color: #e8e2d6;
                font-family: "Cascadia Mono", "Consolas", monospace;
            }
            """
        )
        self.text.hide()
        self.hide()

    # ------------------------------------------------------------------ 内容
    def show_path(self, path: str, anchor: QPoint) -> None:
        name = os.path.basename(path)
        self.title.setText(name)
        ext = os.path.splitext(path)[1].lower()
        try:
            stat = os.stat(path)
            size = stat.st_size
            mtime = time.strftime("%Y-%m-%d %H:%M", time.localtime(stat.st_mtime))
        except OSError:
            size, mtime = 0, ""

        self.image.hide()
        self.text.hide()
        self.image.clear()

        if os.path.isdir(path):
            try:
                count = len(os.listdir(path))
            except OSError:
                count = 0
            self.meta.setText(f"文件夹 · {count} 项 · {mtime}")
            self.image.setPixmap(self._folder_pixmap())
            self.image.show()
        elif ext in IMAGE_EXTS:
            pixmap = self._load_image(path)
            if pixmap is not None:
                self.meta.setText(f"{pixmap.width()}×{pixmap.height()} · {_human(size)} · {mtime}")
                self.image.setPixmap(pixmap)
                self.image.show()
            else:
                self.meta.setText(f"图片读取失败 · {_human(size)}")
        elif ext == ".pdf":
            pages = pdfthumb.page_count(path)
            pixmap = pdfthumb.render_page(path, 760)
            if pixmap is None:
                pixmap = shellthumb.shell_thumbnail(path, 900)
            if pixmap is not None:
                page_text = f"{pages} 页 · " if pages else ""
                self.meta.setText(f"PDF · {page_text}{_human(size)} · {mtime}")
                self.image.setPixmap(pixmap)
                self.image.show()
            else:
                self.meta.setText(f"PDF · {_human(size)} · {mtime}（无法生成预览）")
        elif ext in shellthumb.DOC_EXTS:
            pixmap = shellthumb.shell_thumbnail(path, 900)
            if pixmap is not None:
                self.meta.setText(f"{ext.lstrip('.').upper()} · {_human(size)} · {mtime}")
                self.image.setPixmap(pixmap)
                self.image.show()
            else:
                self.meta.setText(f"{ext.lstrip('.').upper()} · {_human(size)} · {mtime}")
                self.image.setPixmap(self._file_pixmap(name))
                self.image.show()
        elif ext in TEXT_EXTS:
            self.meta.setText(f"{_human(size)} · {mtime}")
            self.text.setPlainText(_read_text(path))
            self.text.show()
        else:
            self.meta.setText(f"{ext or '文件'} · {_human(size)} · {mtime}")
            self.image.setPixmap(self._file_pixmap(name))
            self.image.show()

        self.adjustSize()
        self._place(anchor)
        self.show()
        self.raise_()

    def _load_image(self, path: str) -> QPixmap | None:
        reader = QImageReader(path)
        reader.setAutoTransform(True)
        size = reader.size()
        limit_w, limit_h = 760, 520
        if size.isValid() and (size.width() > limit_w or size.height() > limit_h):
            reader.setScaledSize(size.scaled(limit_w, limit_h, Qt.AspectRatioMode.KeepAspectRatio))
        image = reader.read()
        if image.isNull():
            return None
        return QPixmap.fromImage(image)

    def _folder_pixmap(self) -> QPixmap:
        pixmap = QPixmap(96, 96)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QColor("#fe8019"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(QRectF(8, 26, 80, 56), 8, 8)
        painter.setBrush(QColor("#ffb066"))
        painter.drawRoundedRect(QRectF(8, 18, 40, 18), 6, 6)
        painter.end()
        return pixmap

    def _file_pixmap(self, name: str) -> QPixmap:
        pixmap = QPixmap(120, 140)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QColor("#3a352d"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(QRectF(14, 8, 92, 124), 10, 10)
        painter.setPen(QColor("#c9bda8"))
        font = QFont("Microsoft YaHei UI", 11)
        font.setBold(True)
        painter.setFont(font)
        ext = os.path.splitext(name)[1].upper().lstrip(".") or "FILE"
        painter.drawText(QRectF(14, 8, 92, 124), Qt.AlignmentFlag.AlignCenter, ext[:6])
        painter.end()
        return pixmap

    def _place(self, anchor: QPoint) -> None:
        screen = QGuiApplication.screenAt(anchor) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry() if screen else None
        width = max(self.width(), 360)
        height = max(self.height(), 240)
        x = anchor.x() + 18
        y = anchor.y() - height // 2
        if area is not None:
            x = min(x, area.right() - width - 8)
            y = max(area.top() + 8, min(y, area.bottom() - height - 8))
        self.setGeometry(int(x), int(y), int(width), int(height))


def _read_text(path: str) -> str:
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_TEXT_BYTES)
    except OSError as exc:
        return f"读取失败：{exc}"
    for encoding in ("utf-8", "gbk", "utf-16"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        text = raw.decode("utf-8", "replace")
    lines = text.splitlines()
    if len(lines) > MAX_LINES:
        lines = lines[:MAX_LINES] + [f"…（仅显示前 {MAX_LINES} 行）"]
    return "\n".join(lines)


def _human(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"


class PreviewController(QObject):
    """给某张卡片的文件列表装上「空格预览」。"""

    def __init__(self, tile, view=None) -> None:
        super().__init__(tile)
        self.tile = tile
        self.view = view or tile.view
        self.popup: PreviewPopup | None = None
        self._anchor = None
        self.view.installEventFilter(self)
        self.view.viewport().installEventFilter(self)
        try:
            self.view.selectionModel().selectionChanged.connect(self._on_selection_changed)
        except Exception:  # noqa: BLE001
            pass

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.KeyPress:
            if event.key() == Qt.Key.Key_Space:
                self.toggle()
                return True
            if event.key() == Qt.Key.Key_Escape and self.popup is not None:
                self.hide()
                return True
        if event.type() in (QEvent.Type.Wheel, QEvent.Type.MouseButtonPress):
            # 点/滚在列表里 = 换文件或滚走，预览跟着收起；点浮层自己不算
            if self.popup is not None and self.popup.isVisible():
                pos = event.globalPosition().toPoint() if hasattr(event, "globalPosition") else None
                if pos is None or not self.popup.geometry().contains(pos):
                    self.hide()
        return super().eventFilter(obj, event)

    def toggle(self) -> None:
        if self.popup is not None and self.popup.isVisible():
            self.hide()
            return
        paths = self.tile.selected_paths()
        if not paths:
            return
        if self.popup is None:
            self.popup = PreviewPopup()
        self._anchor = self.tile.mapToGlobal(self.tile.rect().center())
        self.popup.show_path(paths[0], self._anchor)

    def _on_selection_changed(self, *_args) -> None:
        """预览开着时，方向键换选中项，内容跟着换。"""
        if self.popup is None or not self.popup.isVisible():
            return
        paths = self.tile.selected_paths()
        if paths and self._anchor is not None:
            self.popup.show_path(paths[0], self._anchor)

    def hide(self) -> None:
        if self.popup is not None:
            self.popup.hide()
