"""Windows 原生多选文件夹对话框。

Qt 的 `QFileDialog` 在目录模式下强制单选，这里直接调 shell 的
`IFileOpenDialog`（`FOS_PICKFOLDERS | FOS_ALLOWMULTISELECT`），
也就是资源管理器里那个「选择文件夹」对话框，支持 Ctrl/Shift 多选、
地址栏输入、快速访问、搜索、网络位置。

COM 不可用或调用失败时返回 `None`，由调用方回退到自绘对话框。
"""

from __future__ import annotations

import ctypes
from ctypes import POINTER, byref, c_uint, c_ulong, c_void_p, c_wchar_p, wintypes

ole32 = ctypes.windll.ole32
shell32 = ctypes.windll.shell32

# FILEOPENDIALOGOPTIONS
FOS_PICKFOLDERS = 0x00000020
FOS_FORCEFILESYSTEM = 0x00000040
FOS_ALLOWMULTISELECT = 0x00000200
FOS_PATHMUSTEXIST = 0x00000800

CLSID_FileOpenDialog = "{DC1C5A9C-E88A-4dde-A5A1-60F82A20AEF7}"
IID_IFileOpenDialog = "{d57c7288-d4ad-4768-be02-9d969532d960}"
IID_IShellItem = "{43826d1e-e718-42ee-bc55-a1e261c37bfe}"

SIGDN_FILESYSPATH = 0x80058000
CLSCTX_INPROC_SERVER = 0x1
COINIT_APARTMENTTHREADED = 0x2
ERROR_CANCELLED = 0x800704C7


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


def _guid(text: str) -> GUID:
    value = GUID()
    ole32.CLSIDFromString(c_wchar_p(text), byref(value))
    return value


def _method(ptr: c_void_p, index: int, *argtypes):
    """取 COM 虚表第 index 个方法，绑定到 ptr。"""
    vtable = ctypes.cast(ptr, POINTER(POINTER(c_void_p)))[0]
    prototype = ctypes.WINFUNCTYPE(ctypes.c_long, c_void_p, *argtypes)
    function = prototype(vtable[index])

    def bound(*args):
        return function(ptr, *args)

    return bound


def _release(ptr: c_void_p) -> None:
    if ptr:
        try:
            _method(ptr, 2)()
        except Exception:  # noqa: BLE001
            pass


def _shell_item(path: str) -> c_void_p:
    item = c_void_p()
    iid = _guid(IID_IShellItem)
    hr = shell32.SHCreateItemFromParsingName(
        c_wchar_p(path), None, byref(iid), byref(item)
    )
    if hr < 0:
        return c_void_p()
    return item


def _item_path(item: c_void_p) -> str:
    name = c_wchar_p()
    hr = _method(item, 5, c_uint, POINTER(c_wchar_p))(SIGDN_FILESYSPATH, byref(name))
    if hr < 0 or not name.value:
        return ""
    value = name.value
    ole32.CoTaskMemFree(name)
    return value


def pick_folders_native(
    parent_hwnd: int = 0,
    start_dir: str | None = None,
    title: str = "选择文件夹（可多选）",
) -> list[str] | None:
    """弹原生多选文件夹对话框。

    返回选中的路径列表；用户取消返回 `[]`；COM 不可用返回 `None`。
    """
    hr_init = ole32.CoInitializeEx(None, COINIT_APARTMENTTHREADED)
    need_uninit = hr_init in (0, 1)
    dialog = c_void_p()
    results = c_void_p()
    folder_item = c_void_p()
    try:
        clsid = _guid(CLSID_FileOpenDialog)
        iid = _guid(IID_IFileOpenDialog)
        hr = ole32.CoCreateInstance(
            byref(clsid), None, CLSCTX_INPROC_SERVER, byref(iid), byref(dialog)
        )
        if hr < 0 or not dialog:
            return None

        options = c_ulong()
        if _method(dialog, 10, POINTER(c_ulong))(byref(options)) >= 0:
            flags = (
                options.value
                | FOS_PICKFOLDERS
                | FOS_FORCEFILESYSTEM
                | FOS_ALLOWMULTISELECT
                | FOS_PATHMUSTEXIST
            )
            _method(dialog, 9, c_ulong)(flags)

        if title:
            _method(dialog, 17, c_wchar_p)(title)

        if start_dir:
            folder_item = _shell_item(start_dir)
            if folder_item:
                _method(dialog, 12, c_void_p)(folder_item)

        hr = _method(dialog, 3, wintypes.HWND)(wintypes.HWND(parent_hwnd or 0))
        if hr < 0:
            return []  # 取消（含 ERROR_CANCELLED）

        if _method(dialog, 27, POINTER(c_void_p))(byref(results)) < 0 or not results:
            return []

        count = c_ulong()
        if _method(results, 7, POINTER(c_ulong))(byref(count)) < 0:
            return []

        paths: list[str] = []
        for index in range(count.value):
            item = c_void_p()
            if _method(results, 8, c_ulong, POINTER(c_void_p))(index, byref(item)) < 0:
                continue
            try:
                path = _item_path(item)
                if path:
                    paths.append(path)
            finally:
                _release(item)
        return paths
    except Exception:  # noqa: BLE001
        return None
    finally:
        _release(results)
        _release(folder_item)
        _release(dialog)
        if need_uninit:
            ole32.CoUninitialize()


def available() -> bool:
    """粗检：非 Windows 或 shell32 缺 IFileOpenDialog 时返回 False。"""
    try:
        return bool(shell32) and bool(ole32)
    except Exception:  # noqa: BLE001
        return False
