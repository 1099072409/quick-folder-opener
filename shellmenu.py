"""把「用本程序打开」注册到资源管理器右键菜单（只写 HKCU，不需要管理员）。"""

from __future__ import annotations

import os
import sys
import winreg

ROOT = r"Software\Classes"
KEY_NAME = "QuickFolderOpener"
LABEL = "用「快捷文件夹打开」打开"


def _command() -> str:
    base = os.path.dirname(os.path.abspath(sys.argv[0]))
    pythonw = os.path.join(base, ".venv", "Scripts", "pythonw.exe")
    if not os.path.exists(pythonw):
        pythonw = sys.executable
    script = os.path.join(base, "main.py")
    return f'"{pythonw}" "{script}" --open "%1"'


def _command_background() -> str:
    base = os.path.dirname(os.path.abspath(sys.argv[0]))
    pythonw = os.path.join(base, ".venv", "Scripts", "pythonw.exe")
    if not os.path.exists(pythonw):
        pythonw = sys.executable
    script = os.path.join(base, "main.py")
    return f'"{pythonw}" "{script}" --open "%V"'


def _targets() -> list[tuple[str, str]]:
    return [
        (rf"{ROOT}\Directory\shell\{KEY_NAME}", _command()),
        (rf"{ROOT}\Directory\Background\shell\{KEY_NAME}", _command_background()),
    ]


def is_installed() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"{ROOT}\Directory\shell\{KEY_NAME}"):
            return True
    except OSError:
        return False


def install() -> bool:
    try:
        for path, command in _targets():
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, path) as key:
                winreg.SetValueEx(key, "", 0, winreg.REG_SZ, LABEL)
                winreg.SetValueEx(key, "Icon", 0, winreg.REG_SZ, sys.executable)
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, path + r"\command") as key:
                winreg.SetValueEx(key, "", 0, winreg.REG_SZ, command)
        return True
    except OSError:
        return False


def uninstall() -> bool:
    try:
        for path, _command in _targets():
            for sub in (path + r"\command", path):
                try:
                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sub)
                except FileNotFoundError:
                    continue
        return True
    except OSError:
        return False
