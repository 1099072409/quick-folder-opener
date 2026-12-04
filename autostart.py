"""开机启动：写当前用户的 Run 注册表项，登录后由 pythonw 静默打开本程序。

用 `pythonw.exe` 而不是 `python.exe`，启动时不会弹出黑色控制台窗口；
路径都用绝对路径，开机时的工作目录是 system32，相对路径会找不到文件。
"""

from __future__ import annotations

import sys
from pathlib import Path

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "QuickFolderOpener"


def command() -> str:
    """开机启动实际执行的命令行。"""
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    if not pythonw.is_file():
        pythonw = exe
    main = Path(__file__).resolve().parent / "main.py"
    return f'"{pythonw}" "{main}"'


def enabled() -> bool:
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            value, _ = winreg.QueryValueEx(key, NAME)
            return bool(value)
    except (FileNotFoundError, OSError, ImportError):
        return False


def set_enabled(flag: bool) -> tuple[bool, str]:
    try:
        import winreg
    except ImportError:
        return False, "当前系统不支持注册表启动项"
    try:
        if flag:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, command())
            return True, "已设置开机启动（登录 Windows 后自动打开）"
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE
        ) as key:
            try:
                winreg.DeleteValue(key, NAME)
            except FileNotFoundError:
                pass
        return True, "已取消开机启动"
    except OSError as exc:
        return False, f"写入注册表失败：{exc}"
