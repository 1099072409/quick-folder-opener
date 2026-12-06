"""PDF 首页渲染：用 pypdfium2（自带 PDFium，无需外部程序）。

只渲染第一页，按目标宽度缩放，供预览浮层和缩略图网格使用。
没装 pypdfium2 时返回 None，调用方再退回系统缩略图接口。
"""

from __future__ import annotations

import os

from PySide6.QtGui import QImage, QPixmap

try:  # 可选依赖
    import pypdfium2 as pdfium
except Exception:  # noqa: BLE001
    pdfium = None


def available() -> bool:
    return pdfium is not None


def page_count(path: str) -> int:
    if pdfium is None:
        return 0
    try:
        document = pdfium.PdfDocument(path)
    except Exception:  # noqa: BLE001
        return 0
    try:
        return len(document)
    finally:
        try:
            document.close()
        except Exception:  # noqa: BLE001
            pass


def render_page(path: str, width: int = 760, index: int = 0) -> QPixmap | None:
    """渲染第 index 页，宽度约等于 width 像素。"""
    if pdfium is None or not os.path.exists(path):
        return None
    document = None
    try:
        document = pdfium.PdfDocument(path)
        if index < 0 or index >= len(document):
            return None
        page = document[index]
        page_w, page_h = page.get_size()
        if page_w <= 0:
            return None
        scale = max(0.15, min(4.0, float(width) / float(page_w)))
        bitmap = page.render(scale=scale)
        mode = getattr(bitmap, "mode", "BGR")
        fmt = QImage.Format.Format_RGB888 if mode == "BGR" else QImage.Format.Format_RGB32
        image = QImage(
            bytes(bitmap.buffer), bitmap.width, bitmap.height, bitmap.stride, fmt
        ).copy()
        if image.isNull():
            return None
        return QPixmap.fromImage(image)
    except Exception:  # noqa: BLE001
        return None
    finally:
        if document is not None:
            try:
                document.close()
            except Exception:  # noqa: BLE001
                pass
