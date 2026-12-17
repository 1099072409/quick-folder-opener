"""空格快速预览：选中文件按空格，弹出浮层预览图片/文本/文件夹概要。

只做「看一眼」这件事：图片按窗口大小缩放，文本读前 300 行，其它类型给基本信息。
再按空格或 Esc 关闭。
"""

from __future__ import annotations

import os
import time

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, QSize, QTimer, Qt
from PySide6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QGuiApplication,
    QImageReader,
    QPainter,
    QPixmap,
)
from PySide6.QtWidgets import (
    QFrame,
    QLabel,
    QPlainTextEdit,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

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
# 预览框最大显示区域（逻辑像素）；滚轮缩放以此为 100%
FIT_WIDTH, FIT_HEIGHT = 760, 520
DEFAULT_SCALE = 2.0   # 默认放大到 2 倍，设置里可调
CHECKER = 14          # 透明图片底下的棋盘格边长
ZOOM_MIN, ZOOM_MAX, ZOOM_STEP = 0.2, 8.0, 1.15
# Qt 默认只让 QImageReader 分配 256MB，13000×13000 这种大图直接读失败。
# 放宽到 2GB；再大的（>16 亿像素）就别硬解了，交给系统缩略图。
ALLOCATION_LIMIT_MB = 2048
DIRECT_DECODE_PIXELS = 400_000_000


class _ImageLabel(QLabel):
    """图片标签：sizeHint 报小一点，别让滚动区被图片撑成不可缩小。"""

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(80, 60)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(80, 60)


class _SizeGrip(QWidget):
    """右下角抓手：自己算尺寸，不走 QSizeGrip（那个会被布局最小尺寸卡住）。"""

    SIZE = 16

    def __init__(self, panel) -> None:
        super().__init__(panel)
        self.popup = panel.parent()
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setCursor(Qt.CursorShape.SizeFDiagCursor)
        self.setToolTip("拖这里改预览框大小")
        self._start: tuple[QPoint, int, int] | None = None

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        # 垫一层半透明深底，压在亮图上也看得见
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 120))
        painter.drawRoundedRect(self.rect(), 4, 4)
        painter.setPen(QColor(255, 255, 255, 220))
        size = self.SIZE
        for offset in (4, 8, 12):
            painter.drawLine(size - offset, size - 1, size - 1, size - offset)
        painter.end()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._start = (event.globalPosition().toPoint(), self.popup.width(), self.popup.height())
            event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._start is None:
            return
        start, width, height = self._start
        delta = event.globalPosition().toPoint() - start
        self.popup.resize_manual(width + delta.x(), height + delta.y())
        event.accept()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._start = None
        event.accept()


class PreviewPopup(QWidget):
    def __init__(self, scale: float = DEFAULT_SCALE, parent=None) -> None:
        # 用 Tool 而不是 ToolTip：ToolTip 会一直压在所有窗口上面，
        # Tool 只浮在自己的主窗口之上，切到别的程序就自然退到后面。
        super().__init__(
            parent,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self._scale = max(0.6, min(3.0, float(scale or DEFAULT_SCALE)))
        self._last: tuple[str, QPoint] | None = None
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

        # 图片放进滚动区：放大后能拖着看，不放大时居中显示
        self.image = _ImageLabel()
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image_scroll = QScrollArea(self.panel)
        self.image_scroll.setObjectName("PreviewScroll")
        self.image_scroll.setWidget(self.image)
        self.image_scroll.setWidgetResizable(False)
        self.image_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.image_scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        # Ignored 策略：让布局不要拿图片尺寸当最小尺寸，否则浮层压不小
        self.image_scroll.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored
        )
        self.image_scroll.setFixedSize(320, 220)
        self.image_scroll.viewport().installEventFilter(self)
        self.image_scroll.installEventFilter(self)
        self.close_btn = QToolButton(self.panel)
        self.close_btn.setObjectName("PreviewClose")
        self.close_btn.setText("×")
        self.close_btn.setToolTip("关闭预览（Esc）")
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.setFixedSize(22, 22)
        self.close_btn.clicked.connect(self.hide)
        self.grip = _SizeGrip(self.panel)
        self.grip.setToolTip("拖这里改预览框大小")
        self._manual = False
        self._user_size: tuple[int, int] | None = None   # 手动拖出来的尺寸，本次会话内记住
        self._drag: tuple[QPoint, QPoint, int, int] | None = None
        self.image.installEventFilter(self)
        self._source: QPixmap | None = None
        self._base: QPixmap | None = None
        self._zoom = 1.0
        self._meta_text = ""

        self.text = QPlainTextEdit(self.panel)
        self.text.setReadOnly(True)
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.text.setMinimumSize(int(560 * self._scale), int(360 * self._scale))

        inner.addWidget(self.title)
        inner.addWidget(self.meta)
        inner.addWidget(self.image_scroll, 1)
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
            QToolButton#PreviewClose {
                color: #d8cdb8; border: none; border-radius: 11px;
                font-size: 16px; background: rgba(255, 255, 255, 0.08);
            }
            QToolButton#PreviewClose:hover { background: rgba(255, 255, 255, 0.22); }
            QScrollArea#PreviewScroll, QScrollArea#PreviewScroll > QWidget > QWidget {
                background: transparent; border: none;
            }
            QPlainTextEdit {
                background: transparent; border: none; color: #e8e2d6;
                font-family: "Cascadia Mono", "Consolas", monospace;
            }
            """
        )
        self.text.hide()
        for widget in (self.panel, self.title, self.meta):
            widget.installEventFilter(self)
        self.hide()

    # ------------------------------------------------------------------ 内容
    def show_path(self, path: str, anchor: QPoint) -> None:
        if self._last is not None and self._last[0] != path:
            self._user_size = None   # 手动尺寸只对当时那个文件有效
            self._manual = False
        self._last = (path, anchor)
        # 渲染发生在 show() 之前，那时控件的 devicePixelRatioF() 还是 1，
        # 所以要提前从目标屏幕取，否则高 DPI 屏上会糊
        screen = QGuiApplication.screenAt(anchor) or QGuiApplication.primaryScreen()
        self._dpr = float(screen.devicePixelRatio() if screen else 1.0)
        name = os.path.basename(path)
        self.title.setText(name)
        ext = os.path.splitext(path)[1].lower()
        try:
            stat = os.stat(path)
            size = stat.st_size
            mtime = time.strftime("%Y-%m-%d %H:%M", time.localtime(stat.st_mtime))
        except OSError:
            size, mtime = 0, ""

        self.image_scroll.hide()
        self.text.hide()
        self.text.setMinimumSize(0, 0)   # 文本区隐藏时不要撑大布局
        self.image.clear()
        self._source = None
        self._base = None
        self._zoom = 1.0
        self._meta_text = ""

        if os.path.isdir(path):
            try:
                count = len(os.listdir(path))
            except OSError:
                count = 0
            self._set_meta(f"文件夹 · {count} 项 · {mtime}")
            self._show_pixmap(self._folder_pixmap(), zoomable=False)
        elif ext in IMAGE_EXTS:
            pixmap = self._load_image(path)
            if pixmap is None:
                # 自己解不了（太大 / 格式怪）：退一步问系统要缩略图
                pixmap = shellthumb.shell_thumbnail(path, 1600)
            if pixmap is not None:
                # 显示的是缩过的图，尺寸要写原图大小
                orig = getattr(self, "_orig_size", None)
                dims = f"{orig.width()}×{orig.height()}" if orig else f"{pixmap.width()}×{pixmap.height()}"
                self._set_meta(f"{dims} · {_human(size)} · {mtime}")
                self._show_pixmap(pixmap)
            else:
                self._set_meta(f"图片太大或读不了 · {_human(size)} · {mtime}")
        elif ext == ".pdf":
            pages = pdfthumb.page_count(path)
            box = self.screen_box()
            pixmap = pdfthumb.render_page(path, min(box[0], 2400))
            if pixmap is None:
                pixmap = shellthumb.shell_thumbnail(path, min(box[0], 1600))
            if pixmap is not None:
                page_text = f"{pages} 页 · " if pages else ""
                self._set_meta(f"PDF · {page_text}{_human(size)} · {mtime}")
                self._show_pixmap(pixmap, box=box)
            else:
                self._set_meta(f"PDF · {_human(size)} · {mtime}（无法生成预览）")
        elif ext in shellthumb.DOC_EXTS:
            box = self.screen_box()
            pixmap = shellthumb.shell_thumbnail(path, min(box[0], 1600))
            if pixmap is not None:
                self._set_meta(f"{ext.lstrip('.').upper()} · {_human(size)} · {mtime}")
                self._show_pixmap(pixmap, box=box)
            else:
                self._set_meta(f"{ext.lstrip('.').upper()} · {_human(size)} · {mtime}")
                self._show_pixmap(self._file_pixmap(name), zoomable=False)
        elif ext in TEXT_EXTS:
            self._set_meta(f"{_human(size)} · {mtime}")
            body = _read_text(path)
            self.text.setPlainText(body)
            self._size_text_box(body)
            self.text.show()
        else:
            self._set_meta(f"{ext or '文件'} · {_human(size)} · {mtime}")
            self._show_pixmap(self._file_pixmap(name), zoomable=False)

        self._settle(anchor)
        # 布局有两层（外层 + panel 内层），一次 activate 常常还不够：
        # 下一轮事件循环再收一次，确保窗口尺寸等于内容尺寸
        QTimer.singleShot(0, lambda: self._settle(anchor, log=(path, anchor)))
        self.show()
        self.raise_()

    # ------------------------------------------------------------------ 缩放
    def screen_box(self) -> tuple[int, int]:
        """整块屏幕能给的区域：PDF / Office 这种「要读的」按这个来，别挤在小框里。"""
        screen = None
        if self._last is not None:
            screen = QGuiApplication.screenAt(self._last[1])
        screen = screen or QGuiApplication.primaryScreen()
        if screen is None:
            return self.fit_box()
        area = screen.availableGeometry()
        return max(400, int(area.width() * 0.95)), max(320, int(area.height() * 0.9))

    def fit_box(self) -> tuple[int, int]:
        """100% 时的显示区域，随设置里的倍率变；同时不超过当前屏幕。"""
        width, height = int(FIT_WIDTH * self._scale), int(FIT_HEIGHT * self._scale)
        screen = None
        if self._last is not None:
            screen = QGuiApplication.screenAt(self._last[1])
        screen = screen or QGuiApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            width = min(width, int(area.width() * 0.95))
            height = min(height, int(area.height() * 0.9))
        return max(320, width), max(220, height)

    def set_scale(self, scale: float) -> None:
        """改倍率：当前正开着的话，按新尺寸重画一遍。"""
        value = max(0.6, min(3.0, float(scale or DEFAULT_SCALE)))
        if abs(value - self._scale) < 1e-3:
            return
        self._scale = value
        self.text.setMinimumSize(int(560 * value), int(360 * value))
        if self._last is not None and self.isVisible():
            self.show_path(*self._last)

    def _settle(self, anchor: QPoint, log: tuple | None = None) -> None:
        """按内容定窗口尺寸：两层布局都激活再 adjustSize，最后重新摆位置。"""
        try:
            self.panel.layout().activate()
        except Exception:  # noqa: BLE001
            pass
        self.layout().activate()
        self.adjustSize()
        self._place(anchor)
        if log is not None:
            _log_show(self, log[0], log[1])

    def _size_text_box(self, body: str) -> None:
        """文本也按内容给尺寸：长行宽的给宽，短行的别撑成一片黑。"""
        screen = QGuiApplication.screenAt(self._last[1]) if self._last else None
        screen = screen or QGuiApplication.primaryScreen()
        avail = screen.availableGeometry() if screen else None
        max_w = (avail.width() - 80) if avail else int(760 * self._scale)
        max_h = (avail.height() - 200) if avail else int(520 * self._scale)

        metrics = self.text.fontMetrics()
        lines = body.splitlines() or [""]
        longest = 0
        for line in lines[:2000]:
            longest = max(longest, metrics.horizontalAdvance(line))
        width = min(max(420, longest + 48), max_w)
        height = min(max(240, len(lines[:2000]) * metrics.lineSpacing() + 40), max_h)
        self.text.setMinimumSize(int(width), int(height))

    def _set_meta(self, text: str) -> None:
        self._meta_text = text
        self.meta.setText(text)

    def _with_backdrop(self, pixmap: QPixmap) -> QPixmap:
        """带透明的图铺一层浅色棋盘格：透明 PNG 里的黑字在深色底上才看得见。"""
        if not pixmap.hasAlphaChannel():
            return pixmap
        canvas = QPixmap(pixmap.size())
        painter = QPainter(canvas)
        painter.fillRect(canvas.rect(), QColor("#f5f5f5"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#dcdcdc"))
        for y in range(0, canvas.height(), CHECKER):
            for x in range(0, canvas.width(), CHECKER):
                if (x // CHECKER + y // CHECKER) % 2:
                    painter.drawRect(x, y, CHECKER, CHECKER)
        painter.drawPixmap(0, 0, pixmap)
        painter.end()
        return canvas

    def _show_pixmap(
        self, pixmap: QPixmap, zoomable: bool = True, box: tuple[int, int] | None = None
    ) -> None:
        """装进预览框：先按 100% 缩到框里，滚轮再在此基础上缩放。"""
        pixmap = self._with_backdrop(pixmap)
        self._zoomable = zoomable
        self._zoom = 1.0
        self._source = pixmap
        box_w, box_h = box or self.fit_box()
        box_w, box_h = self._clamp_box(box_w, box_h)
        # 屏幕有缩放（比如 175%）时，按逻辑像素缩出来的图会被系统再放大一次 → 糊。
        # 所以按**物理像素**缩放，再把 dpr 设回去，显示尺寸不变但像素够了。
        dpr = float(getattr(self, "_dpr", 0) or self.devicePixelRatioF() or 1.0)
        self._dpr = dpr
        if pixmap.width() > box_w or pixmap.height() > box_h:
            scaled = pixmap.scaled(
                max(1, int(box_w * dpr)),
                max(1, int(box_h * dpr)),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        else:
            scaled = pixmap
        scaled.setDevicePixelRatio(dpr)
        self._base = scaled
        self._manual = False
        self.image_scroll.setMinimumSize(0, 0)
        self.image_scroll.setMaximumSize(16777215, 16777215)
        if self._user_size and box is None:
            # 手动尺寸当**上限**：先算这张图在那个框里实际能占多大，再按「图 + 边框」收框，
            # 不然竖图/横图一切换就留一圈黑边
            inner_w = max(120, self._user_size[0] - self._chrome_w())
            inner_h = max(120, self._user_size[1] - self._chrome_h())
            ratio = min(inner_w / max(1, pixmap.width()), inner_h / max(1, pixmap.height()), 1.0)
            fitted_w = max(1, int(pixmap.width() * ratio))
            fitted_h = max(1, int(pixmap.height() * ratio))
            width = min(self._user_size[0], max(360, fitted_w + self._chrome_w()))
            height = min(self._user_size[1], max(300, fitted_h + self._chrome_h()))
            self._manual = True
            self.image_scroll.setFixedSize(
                max(160, width - self._chrome_w()), max(140, height - self._chrome_h())
            )
            self.setMinimumSize(360, 300)
            self.resize(width, height)
            viewport = self.image_scroll.viewport().size()
            self._render(pixmap, max(120, viewport.width()), max(120, viewport.height()))
        else:
            # 尺寸就按图来，别再给一个比图还大的最小宽度——那会变成左右黑边
            self.image_scroll.setFixedSize(
                max(160, self._logical_width(self._base)),
                max(120, self._logical_height(self._base)),
            )
        self.image_scroll.show()
        self._apply_zoom()

    def _render(self, pixmap: QPixmap, box_w: int, box_h: int) -> None:
        """把图画到给定的框里（不改变控件尺寸），手动缩放时反复调用。"""
        dpr = float(getattr(self, "_dpr", 0) or self.devicePixelRatioF() or 1.0)
        self._dpr = dpr
        scaled = pixmap.scaled(
            max(1, int(box_w * dpr)),
            max(1, int(box_h * dpr)),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        scaled.setDevicePixelRatio(dpr)
        self._base = scaled
        self._apply_zoom()

    def _logical_width(self, pixmap: QPixmap) -> int:
        dpr = float(pixmap.devicePixelRatio() or 1.0)
        return int(round(pixmap.width() / dpr))

    def _logical_height(self, pixmap: QPixmap) -> int:
        dpr = float(pixmap.devicePixelRatio() or 1.0)
        return int(round(pixmap.height() / dpr))

    def _apply_zoom(self) -> None:
        if self._base is None:
            return
        dpr = float(self._base.devicePixelRatio() or 1.0)
        if abs(self._zoom - 1.0) < 1e-3:
            shown = self._base
        else:
            shown = self._base.scaled(
                max(1, int(self._base.width() * self._zoom)),
                max(1, int(self._base.height() * self._zoom)),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            shown.setDevicePixelRatio(dpr)
        self.image.setPixmap(shown)
        logical_w = self._logical_width(shown)
        logical_h = self._logical_height(shown)
        self.image.resize(QSize(logical_w, logical_h))
        # 缩小到 100% 以下时把框也收回来，否则四周全是黑边
        if not self._manual and self._zoom < 1.0:
            self.image_scroll.setFixedSize(max(160, logical_w), max(120, logical_h))
            # 当场 adjustSize 拿到的是旧 sizeHint，等这一轮事件处理完再收
            QTimer.singleShot(0, self._shrink_to_content)
        if self._zoomable and abs(self._zoom - 1.0) >= 1e-3:
            self.meta.setText(f"{self._meta_text} · {int(round(self._zoom * 100))}%")
        else:
            self.meta.setText(self._meta_text)

    def _shrink_to_content(self) -> None:
        if self._manual or self._base is None:
            return
        self.layout().activate()
        self.adjustSize()
        if self._last is not None:
            self._place(self._last[1])

    def set_zoom(self, zoom: float) -> None:
        if self._base is None or not getattr(self, "_zoomable", True):
            return
        zoom = max(ZOOM_MIN, min(ZOOM_MAX, float(zoom)))
        if abs(zoom - self._zoom) < 1e-3:
            return
        self._zoom = zoom
        self._apply_zoom()

    def wheelEvent(self, event) -> None:  # noqa: N802
        if self._base is None or not getattr(self, "_zoomable", True):
            return super().wheelEvent(event)
        delta = event.angleDelta().y()
        if not delta:
            return super().wheelEvent(event)
        self.set_zoom(self._zoom * (ZOOM_STEP if delta > 0 else 1 / ZOOM_STEP))
        event.accept()

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        """图片上按住左键：能滚就平移，不能滚就挪浮层；滚轮照旧是缩放。"""
        # 点标题/信息/空白处 = 关掉浮层（Tool 窗口不会像 ToolTip 那样自己消失，会挡住列表）
        if obj in (self.panel, self.title, self.meta) and event.type() == QEvent.Type.MouseButtonPress:
            self.hide()
            return True
        if obj is getattr(self, "image", None):
            kind = event.type()
            if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                bar_h = self.image_scroll.horizontalScrollBar()
                bar_v = self.image_scroll.verticalScrollBar()
                self._drag = (
                    event.globalPosition().toPoint(),
                    self.pos(),
                    bar_h.value(),
                    bar_v.value(),
                )
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
                return True
            if kind == QEvent.Type.MouseMove and self._drag is not None:
                start, origin, value_h, value_v = self._drag
                delta = event.globalPosition().toPoint() - start
                bar_h = self.image_scroll.horizontalScrollBar()
                bar_v = self.image_scroll.verticalScrollBar()
                if bar_h.maximum() > bar_h.minimum() or bar_v.maximum() > bar_v.minimum():
                    bar_h.setValue(value_h - delta.x())
                    bar_v.setValue(value_v - delta.y())
                else:
                    self.move(origin + delta)   # 图不溢出就整块挪走
                return True
            if kind == QEvent.Type.MouseButtonRelease and self._drag is not None:
                self._drag = None
                self.unsetCursor()
                return True
        # 滚轮落在图片/滚动区上也要缩放，不能让它变成滚动
        if event.type() == QEvent.Type.Wheel and obj in (
            self.image_scroll,
            self.image_scroll.viewport(),
            self.image,
        ):
            self.wheelEvent(event)
            return True
        return super().eventFilter(obj, event)

    def _load_image(self, path: str) -> QPixmap | None:
        try:
            QImageReader.setAllocationLimit(ALLOCATION_LIMIT_MB)
        except Exception:  # noqa: BLE001
            pass
        reader = QImageReader(path)
        reader.setAutoTransform(True)
        size = reader.size()
        self._orig_size = size if size.isValid() else None
        if size.isValid() and size.width() * size.height() > DIRECT_DECODE_PIXELS:
            return None   # 太大，交给系统缩略图，别把内存吃爆
        box_w, box_h = self.fit_box()
        dpr = float(self.devicePixelRatioF() or 1.0)
        limit_w, limit_h = max(2000, box_w * 2) * dpr, max(1600, box_h * 2) * dpr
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

    def _clamp_box(self, width: int, height: int) -> tuple[int, int]:
        """框再大也不能超出屏幕：否则浮层比屏幕还高，只能看到一角（PDF 那张就是这样）。"""
        screen = None
        if self._last is not None:
            screen = QGuiApplication.screenAt(self._last[1])
        screen = screen or QGuiApplication.primaryScreen()
        if screen is None:
            return width, height
        area = screen.availableGeometry()
        # 边框宽度按常数算：布局还没跑时 _chrome_w() 会算出离谱的值（比如 320）
        return (
            max(200, min(width, area.width() - 48)),
            max(150, min(height, area.height() - 110)),
        )

    def _chrome_w(self) -> int:
        return max(0, self.width() - self.image_scroll.width())

    def _chrome_h(self) -> int:
        return max(0, self.height() - self.image_scroll.height())

    def resize_manual(self, width: int, height: int) -> None:
        """手动拖出来的尺寸：同步把图片区撑开，再改窗口。"""
        self._manual = True
        width = max(480, int(width))
        height = max(360, int(height))
        self._user_size = (width, height)
        chrome_w = self._chrome_w()
        chrome_h = self._chrome_h()
        self.image_scroll.setFixedSize(max(160, width - chrome_w), max(140, height - chrome_h))
        # 显式给一个下限，否则布局会拿图片尺寸当最小尺寸、窗口压不下去
        self.setMinimumSize(480, 360)
        self.resize(width, height)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if getattr(self, "grip", None) is not None:
            self.grip.move(
                self.width() - self.grip.width() - 6, self.height() - self.grip.height() - 6
            )
            self.grip.raise_()
        if getattr(self, "close_btn", None) is not None:
            self.close_btn.move(self.width() - self.close_btn.width() - 10, 8)
            self.close_btn.raise_()
        if self._manual and self._source is not None and self.image_scroll.isVisible():
            if not getattr(self, "_resizing", False):
                self._resizing = True
                try:
                    # 窗口被拖小/拖大时，滚动区跟着变，否则内容被裁掉（只看到一角）
                    inner_w = max(120, self.width() - self._chrome_w())
                    inner_h = max(120, self.height() - self._chrome_h())
                    if (
                        abs(self.image_scroll.width() - inner_w) > 1
                        or abs(self.image_scroll.height() - inner_h) > 1
                    ):
                        self.image_scroll.setFixedSize(inner_w, inner_h)
                    self._render(self._source, inner_w, inner_h)
                finally:
                    self._resizing = False

    def _place(self, anchor: QPoint) -> None:
        screen = QGuiApplication.screenAt(anchor) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry() if screen else None
        width = max(self.width(), 360)
        height = max(self.height(), 240)
        if area is not None:
            # 最后一道保险：窗口绝不超过屏幕，否则会跨到另一块屏幕上
            width = min(width, area.width() - 16)
            height = min(height, area.height() - 16)
        x = anchor.x() + 18
        y = anchor.y() - height // 2
        if area is not None:
            x = min(x, area.right() - width - 8)
            y = max(area.top() + 8, min(y, area.bottom() - height - 8))
        # 注意：窗口（含 Tool 子窗口）的 setGeometry 用的是**屏幕坐标**，
        # 不能按父窗口坐标换算，否则主窗口在副屏（负坐标）时浮层会被推到主屏
        self.setGeometry(int(x), int(y), int(width), int(height))

    def global_rect(self) -> QRect:
        """浮层在屏幕上的位置（父坐标换算回全局）。"""
        point = self.mapToGlobal(QPoint(0, 0))
        return QRect(point, self.size())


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


def _log_show(popup, path: str, anchor: QPoint) -> None:
    """把每次预览的屏幕/尺寸写一行日志，跨屏这类问题只能靠它查。"""
    try:
        screen = QGuiApplication.screenAt(anchor) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry() if screen else None
        line = (
            f"{time.strftime('%H:%M:%S')} {os.path.basename(path)} "
            f"anchor=({anchor.x()},{anchor.y()}) "
            f"screen={screen.name() if screen else '?'} "
            f"area={area.x()},{area.y()},{area.width()}x{area.height()} "
            f"dpr={screen.devicePixelRatio() if screen else 0} "
            f"geom={popup.x()},{popup.y()},{popup.width()}x{popup.height()} "
            f"scroll={popup.image_scroll.width()}x{popup.image_scroll.height()} "
            f"text_min={popup.text.minimumWidth()}x{popup.text.minimumHeight()}"
        )
        data_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "userdata")
        os.makedirs(data_dir, exist_ok=True)
        log_path = os.path.join(data_dir, "preview.log")
        # 只留最近 300 行，别让它无限长
        try:
            if os.path.getsize(log_path) > 200_000:
                with open(log_path, encoding="utf-8") as handle:
                    tail = handle.readlines()[-300:]
                with open(log_path, "w", encoding="utf-8") as handle:
                    handle.writelines(tail)
        except OSError:
            pass
        with open(log_path, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except Exception:  # noqa: BLE001
        pass


def _human(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"


class PreviewController(QObject):
    """给某张卡片的文件列表装上「空格预览」。"""

    def __init__(self, tile, view=None, scale: float = DEFAULT_SCALE) -> None:
        super().__init__(tile)
        self.tile = tile
        self.view = view or tile.view
        self.scale = scale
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
                if pos is None or not self.popup.global_rect().contains(pos):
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
            self.popup = PreviewPopup(self.scale)
        else:
            self.popup.set_scale(self.scale)
        self._anchor = self.tile.mapToGlobal(self.tile.rect().center())
        self.popup.show_path(paths[0], self._anchor)

    def _on_selection_changed(self, *_args) -> None:
        """预览开着时，方向键换选中项，内容跟着换。

        一次换选会连发好几条 selectionChanged，直接重画会反复渲染同一个文件
        （看起来像「把文件全量过了一遍」），所以攒 60ms 只画最后一次。
        """
        if self.popup is None or not self.popup.isVisible():
            return
        timer = getattr(self, "_sel_timer", None)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(60)
            timer.timeout.connect(self._apply_selection)
            self._sel_timer = timer
        timer.start()

    def _apply_selection(self) -> None:
        if self.popup is None or not self.popup.isVisible():
            return
        paths = self.tile.selected_paths()
        if paths and self._anchor is not None:
            self.popup.show_path(paths[0], self._anchor)

    def show_for(self, path: str) -> None:
        """直接给某个文件弹预览（双击图片走这里）。"""
        if not path:
            return
        if self.popup is None:
            self.popup = PreviewPopup(self.scale)
        else:
            self.popup.set_scale(self.scale)
        anchor = QCursor.pos()
        self._anchor = anchor
        self.popup.show_path(path, anchor)

    def set_scale(self, scale: float) -> None:
        self.scale = scale
        if self.popup is not None:
            self.popup.set_scale(scale)

    def hide(self) -> None:
        if self.popup is not None:
            self.popup.hide()
