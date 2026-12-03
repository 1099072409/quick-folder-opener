"""Windows 系统剪贴板文件格式（CF_HDROP）互操作。

让本程序的复制/剪切能粘贴到资源管理器，也能读取资源管理器复制/剪切的文件。
只在 Windows 下生效；其他平台返回空/False，程序会回退到内部剪贴板。
"""

from __future__ import annotations

import ctypes
import os
import struct
import sys
import time
from ctypes import wintypes

CF_HDROP = 15
GMEM_MOVEABLE = 0x0002
DROPEFFECT_COPY = 1
DROPEFFECT_MOVE = 2
_PREFERRED_DROPEFFECT = "Preferred DropEffect"

if sys.platform.startswith("win"):
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class _DROPFILES(ctypes.Structure):
        _fields_ = [
            ("pFiles", wintypes.DWORD),
            ("pt", wintypes.POINT),
            ("fNC", wintypes.BOOL),
            ("fWide", wintypes.BOOL),
        ]

    _user32.OpenClipboard.argtypes = [wintypes.HWND]
    _user32.OpenClipboard.restype = wintypes.BOOL
    _user32.EmptyClipboard.restype = wintypes.BOOL
    _user32.CloseClipboard.restype = wintypes.BOOL
    _user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    _user32.SetClipboardData.restype = wintypes.HANDLE
    _user32.GetClipboardData.argtypes = [wintypes.UINT]
    _user32.GetClipboardData.restype = wintypes.HANDLE
    _user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
    _user32.IsClipboardFormatAvailable.restype = wintypes.BOOL
    _user32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
    _user32.RegisterClipboardFormatW.restype = wintypes.UINT

    _kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    _kernel32.GlobalAlloc.restype = wintypes.HANDLE
    _kernel32.GlobalLock.argtypes = [wintypes.HANDLE]
    _kernel32.GlobalLock.restype = ctypes.c_void_p
    _kernel32.GlobalUnlock.argtypes = [wintypes.HANDLE]
    _kernel32.GlobalUnlock.restype = wintypes.BOOL
    _kernel32.GlobalFree.argtypes = [wintypes.HANDLE]
    _kernel32.GlobalFree.restype = wintypes.HANDLE

    _shell32.DragQueryFileW.argtypes = [
        wintypes.HANDLE,
        wintypes.UINT,
        wintypes.LPWSTR,
        wintypes.UINT,
    ]
    _shell32.DragQueryFileW.restype = wintypes.UINT
else:
    _user32 = _shell32 = _kernel32 = None


def _open_clipboard(retries: int = 6) -> bool:
    for _ in range(retries):
        if _user32.OpenClipboard(None):
            return True
        time.sleep(0.02)
    return False


def _make_hglobal(data: bytes):
    handle = _kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not handle:
        return None
    pointer = _kernel32.GlobalLock(handle)
    if not pointer:
        _kernel32.GlobalFree(handle)
        return None
    ctypes.memmove(pointer, data, len(data))
    _kernel32.GlobalUnlock(handle)
    return handle


def set_file_clipboard(paths: list[str], cut: bool = False) -> bool:
    """把文件/文件夹放到系统剪贴板；cut=True 时资源管理器粘贴为“移动”。"""
    if _user32 is None:
        return False
    normalized = [os.path.normpath(os.path.abspath(p)) for p in paths if p]
    if not normalized:
        return False

    payload = "\0".join(normalized) + "\0\0"
    header = _DROPFILES()
    header.pFiles = ctypes.sizeof(_DROPFILES)
    header.fWide = True
    blob = bytes(header) + payload.encode("utf-16-le")

    if not _open_clipboard():
        return False
    try:
        _user32.EmptyClipboard()
        drop_handle = _make_hglobal(blob)
        if not drop_handle:
            return False
        if not _user32.SetClipboardData(CF_HDROP, drop_handle):
            _kernel32.GlobalFree(drop_handle)
            return False

        effect_format = _user32.RegisterClipboardFormatW(_PREFERRED_DROPEFFECT)
        if effect_format:
            effect = DROPEFFECT_MOVE if cut else DROPEFFECT_COPY
            effect_handle = _make_hglobal(struct.pack("<I", effect))
            if effect_handle and not _user32.SetClipboardData(effect_format, effect_handle):
                _kernel32.GlobalFree(effect_handle)
        return True
    finally:
        _user32.CloseClipboard()


def get_file_clipboard() -> tuple[list[str], bool]:
    """读取系统剪贴板里的文件列表和“是否剪切”。没有文件时返回 ([], False)。"""
    if _user32 is None or not _user32.IsClipboardFormatAvailable(CF_HDROP):
        return [], False
    if not _open_clipboard():
        return [], False
    try:
        drop_handle = _user32.GetClipboardData(CF_HDROP)
        if not drop_handle:
            return [], False
        count = _shell32.DragQueryFileW(drop_handle, 0xFFFFFFFF, None, 0)
        paths: list[str] = []
        for index in range(count):
            length = _shell32.DragQueryFileW(drop_handle, index, None, 0)
            buffer = ctypes.create_unicode_buffer(length + 1)
            _shell32.DragQueryFileW(drop_handle, index, buffer, length + 1)
            if buffer.value:
                paths.append(buffer.value)

        cut = False
        effect_format = _user32.RegisterClipboardFormatW(_PREFERRED_DROPEFFECT)
        if effect_format:
            effect_handle = _user32.GetClipboardData(effect_format)
            if effect_handle:
                pointer = _kernel32.GlobalLock(effect_handle)
                if pointer:
                    effect = ctypes.c_uint32.from_address(pointer).value
                    cut = bool(effect & DROPEFFECT_MOVE)
                    _kernel32.GlobalUnlock(effect_handle)
        return paths, cut
    finally:
        _user32.CloseClipboard()


def clear_if_unchanged(paths: list[str], cut: bool = True) -> bool:
    """只有剪贴板里仍是这批文件时才清空，避免误删用户新复制的内容。"""
    current, current_cut = get_file_clipboard()
    if not current:
        return False
    if cut and not current_cut:
        return False

    def key(value: str) -> str:
        return os.path.normcase(os.path.abspath(value))

    if {key(p) for p in current} != {key(p) for p in paths}:
        return False
    clear_file_clipboard()
    return True


def clear_file_clipboard() -> None:
    """剪切粘贴完成后清空系统剪贴板（与资源管理器一致）。"""
    if _user32 is None:
        return
    if _open_clipboard():
        try:
            _user32.EmptyClipboard()
        finally:
            _user32.CloseClipboard()
