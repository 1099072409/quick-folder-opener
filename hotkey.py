"""全局热键：Ctrl+Alt+Space 从任意程序唤出窗口。

用 Win32 RegisterHotKey + QAbstractNativeEventFilter 收 WM_HOTKEY。
注册失败（被别的程序占用）时返回 False，调用方给出提示。
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter, QObject

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
VK_SPACE = 0x20

user32 = ctypes.windll.user32


class HotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, hotkey_id: int, callback) -> None:
        super().__init__()
        self.hotkey_id = hotkey_id
        self.callback = callback

    def nativeEventFilter(self, event_type, message):  # noqa: N802
        try:
            msg = wintypes.MSG.from_address(int(message))
        except (TypeError, ValueError):
            return False, 0
        if msg.message == WM_HOTKEY and msg.wParam == self.hotkey_id:
            self.callback()
            return True, 0
        return False, 0


class GlobalHotkey(QObject):
    HOTKEY_ID = 0xB001

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._filter: HotkeyFilter | None = None
        self._registered = False

    def register(self, callback) -> bool:
        from PySide6.QtWidgets import QApplication

        self.unregister()
        ok = user32.RegisterHotKey(
            None, self.HOTKEY_ID, MOD_CONTROL | MOD_ALT, VK_SPACE
        )
        if not ok:
            return False
        self._filter = HotkeyFilter(self.HOTKEY_ID, callback)
        QApplication.instance().installNativeEventFilter(self._filter)
        self._registered = True
        return True

    def unregister(self) -> None:
        from PySide6.QtWidgets import QApplication

        if self._registered:
            user32.UnregisterHotKey(None, self.HOTKEY_ID)
            if self._filter is not None:
                QApplication.instance().removeNativeEventFilter(self._filter)
            self._registered = False
        self._filter = None

    @property
    def registered(self) -> bool:
        return self._registered
