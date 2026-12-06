"""用 Windows 自带的缩略图接口取图（PDF / Office / 视频等）。

走 `IShellItemImageFactory::GetImage`——资源管理器显示缩略图用的就是它，
所以 PDF 只要系统装了 Edge 或 Adobe 的缩略图处理器就能出图，不用额外依赖。
"""

from __future__ import annotations

import ctypes
import os
from ctypes import POINTER, byref, c_void_p, wintypes

from PySide6.QtGui import QImage, QPixmap

ole32 = ctypes.windll.ole32
shell32 = ctypes.windll.shell32

SIIGBF_RESIZETOFIT = 0x00
SIIGBF_BIGGERSIZEOK = 0x01
SIIGBF_THUMBNAILONLY = 0x08
SIIGBF_INCACHEONLY = 0x10


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_ulong),
        ("Data2", ctypes.c_ushort),
        ("Data3", ctypes.c_ushort),
        ("Data4", ctypes.c_ubyte * 8),
    ]


def _guid(text: str) -> GUID:
    import uuid

    raw = uuid.UUID(text)
    return GUID(
        raw.time_low,
        raw.time_mid,
        raw.time_hi_version,
        (ctypes.c_ubyte * 8)(*raw.bytes[8:]),
    )


IID_ISHELLITEMIMAGEFACTORY = _guid("bcc18b79-ba16-442f-80c4-8a59c30c463b")


class _ImageFactory(ctypes.Structure):
    pass


def shell_thumbnail(path: str, size: int = 1024) -> QPixmap | None:
    """取系统缩略图；取不到返回 None（不抛异常）。"""
    if not os.path.exists(path):
        return None
    try:
        ole32.CoInitialize(None)
    except Exception:  # noqa: BLE001
        pass

    factory = c_void_p()
    try:
        hr = shell32.SHCreateItemFromParsingName(
            ctypes.c_wchar_p(path),
            None,
            byref(IID_ISHELLITEMIMAGEFACTORY),
            byref(factory),
        )
        if hr != 0 or not factory:
            return None

        vtable = ctypes.cast(
            factory, POINTER(POINTER(c_void_p))
        ).contents
        # IShellItemImageFactory: IUnknown(3) + GetImage(1)
        get_image = ctypes.WINFUNCTYPE(
            ctypes.c_long, c_void_p, wintypes.SIZE, ctypes.c_int, POINTER(wintypes.HBITMAP)
        )(vtable[3])

        bitmap = wintypes.HBITMAP()
        flags = SIIGBF_BIGGERSIZEOK | SIIGBF_THUMBNAILONLY
        hr = get_image(factory, wintypes.SIZE(size, size), flags, byref(bitmap))
        if hr != 0 or not bitmap:
            return None
        try:
            image = QImage.fromHbitmap(int(bitmap.value))
        finally:
            ctypes.windll.gdi32.DeleteObject(bitmap)
        if image.isNull():
            return None
        return QPixmap.fromImage(image)
    except Exception:  # noqa: BLE001
        return None
    finally:
        if factory:
            try:
                vtable = ctypes.cast(factory, POINTER(POINTER(c_void_p))).contents
                release = ctypes.WINFUNCTYPE(ctypes.c_ulong, c_void_p)(vtable[2])
                release(factory)
            except Exception:  # noqa: BLE001
                pass


DOC_EXTS = {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".mp4", ".mov", ".mkv", ".avi", ".psd"}
