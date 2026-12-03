"""Windows shell 集成：系统的「打开方式」对话框、WinRAR 解压。

- `open_with_dialog()` 调 `ShellExecuteW(..., "openas", ...)`，就是资源管理器
  右键「打开方式」那个系统对话框。
- 解压优先用 WinRAR.exe（GUI，无控制台窗口），找不到就退回 UnRAR.exe；
  两者都没有时返回 None，由调用方提示用户。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtCore import QProcess

ARCHIVE_EXTS = {
    ".rar", ".zip", ".7z", ".tar", ".gz", ".tgz", ".bz2", ".tbz", ".xz", ".txz",
    ".iso", ".cab", ".arj", ".lzh", ".z", ".001",
}
MULTI_SUFFIXES = (".tar.gz", ".tar.bz2", ".tar.xz")


def is_archive(path: str) -> bool:
    name = os.path.basename(path).lower()
    if any(name.endswith(suffix) for suffix in MULTI_SUFFIXES):
        return True
    return os.path.splitext(name)[1] in ARCHIVE_EXTS


def archive_stem(path: str) -> str:
    """`a.tar.gz` → `a`，`b.rar` → `b`。"""
    name = os.path.basename(path)
    lower = name.lower()
    for suffix in MULTI_SUFFIXES:
        if lower.endswith(suffix):
            return name[: -len(suffix)]
    return os.path.splitext(name)[0]


def open_with_dialog(path: str) -> bool:
    """弹出系统「打开方式」对话框；失败返回 False。"""
    if not sys.platform.startswith("win"):
        return False
    try:
        import ctypes
        from ctypes import wintypes

        shell32 = ctypes.windll.shell32
        shell32.ShellExecuteW.restype = ctypes.c_void_p
        result = shell32.ShellExecuteW(
            None, "openas", wintypes.LPCWSTR(path), None, None, 1
        )
        return bool(result) and int(result) > 32
    except Exception:  # noqa: BLE001
        return False


def _registry_winrar() -> str:
    try:
        import winreg
    except ImportError:
        return ""
    keys = (
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WinRAR"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\WinRAR"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\WinRAR"),
    )
    for root, key in keys:
        try:
            with winreg.OpenKey(root, key) as handle:
                for name in ("exe64", "exe32"):
                    try:
                        value, _ = winreg.QueryValueEx(handle, name)
                    except FileNotFoundError:
                        continue
                    if value and Path(str(value)).is_file():
                        return str(value)
        except OSError:
            continue
    return ""


def find_winrar() -> Path | None:
    candidates = [
        _registry_winrar(),
        r"C:\Program Files\WinRAR\WinRAR.exe",
        r"C:\Program Files (x86)\WinRAR\WinRAR.exe",
    ]
    for item in candidates:
        if item and Path(item).is_file():
            return Path(item)
    return None


def find_unrar() -> Path | None:
    winrar = find_winrar()
    if winrar is not None:
        candidate = winrar.with_name("UnRAR.exe")
        if candidate.is_file():
            return candidate
    for item in (
        r"C:\Program Files\WinRAR\UnRAR.exe",
        r"C:\Program Files (x86)\WinRAR\UnRAR.exe",
    ):
        if Path(item).is_file():
            return Path(item)
    return None


def extract_command(archive: str, dest: str) -> list[str] | None:
    """返回解压命令行；没有 WinRAR / UnRAR 时返回 None。"""
    exe = find_winrar() or find_unrar()
    if exe is None:
        return None
    # WinRAR 认反斜杠，统一成 Windows 风格，避免 C:/a/b\ 这种混写
    target = os.path.normpath(dest) + os.sep
    return [str(exe), "x", "-y", "-o+", os.path.normpath(archive), target]


def start_extract(archive: str, dest: str, parent=None) -> QProcess | None:
    """后台解压；返回 QProcess（连接 finished 可知道何时结束），失败返回 None。"""
    command = extract_command(archive, dest)
    if command is None:
        return None
    try:
        os.makedirs(dest, exist_ok=True)
    except OSError:
        return None
    process = QProcess(parent)
    process.setProgram(command[0])
    process.setArguments(command[1:])
    process.start()
    return process
