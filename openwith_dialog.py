"""「打开方式」：自己列应用，不再依赖系统那个飘到主屏的选择框。

Windows 11 的「选取应用」是 explorer.exe 里的 XAML 岛，窗口拿不到也挪不动
（日志里只能看到 `Open With Dummy Window Class For Interim Dialog` 这种离屏占位窗），
所以之前怎么调都只能落在主屏。这里直接从注册表把「这类文件能用的程序」列出来，
用我们自己的对话框选——位置跟着主窗口走，也不会等 2 秒。
"""

from __future__ import annotations

import os
import subprocess
import sys

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)


def _reg():
    import winreg

    return winreg


def _read(hive, path: str, name: str = "") -> str:
    try:
        winreg = _reg()
        with winreg.OpenKey(hive, path) as key:
            value, _kind = winreg.QueryValueEx(key, name)
            return str(value)
    except Exception:  # noqa: BLE001
        return ""


def _exe_from_command(command: str) -> str:
    """从 `"C:\\x\\a.exe" "%1"` 里把 exe 抠出来。"""
    text = (command or "").strip()
    if not text:
        return ""
    if text.startswith('"'):
        end = text.find('"', 1)
        return text[1:end] if end > 0 else ""
    return text.split(" ")[0]


def _app_path(exe_name: str) -> str:
    """按文件名在 App Paths 里找完整路径。"""
    winreg = _reg()
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        base = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"
        path = _read(hive, f"{base}\\{exe_name}", "")
        if path and os.path.isfile(path):
            return path
    return ""


def _app_name(exe: str) -> str:
    """程序自己登记的名字（ApplicationName / FriendlyAppName），没有就用文件名。"""
    winreg = _reg()
    base = os.path.basename(exe)
    for sub in ("Application\\ApplicationName", "FriendlyAppName"):
        for hive in (winreg.HKEY_CLASSES_ROOT, winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            root = "Applications" if hive == winreg.HKEY_CLASSES_ROOT else (
                r"SOFTWARE\Classes\Applications"
            )
            name = _read(hive, f"{root}\\{base}\\{sub}".replace("\\\\", "\\"), "")
            if name:
                return name
    return os.path.splitext(base)[0]


def handlers_for(ext: str) -> list[dict]:
    """这类扩展名能用哪些程序打开：按注册表里的 OpenWith 列表。"""
    winreg = _reg()
    ext = (ext or "").lower()
    if not ext:
        return []
    if not ext.startswith("."):
        ext = "." + ext
    found: dict[str, dict] = {}

    def add(exe: str, name: str = "") -> None:
        if not exe or not os.path.isfile(exe):
            return
        key = os.path.normcase(exe)
        if key in found:
            return
        found[key] = {"exe": exe, "name": _app_name(exe) or name}

    # ① 打开方式里的「推荐应用」：.ext\OpenWithProgids → progid → command
    progids = []
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, f"{ext}\\OpenWithProgids") as key:
            index = 0
            while True:
                try:
                    name, _value, _kind = winreg.EnumValue(key, index)
                except OSError:
                    break
                progids.append(name)
                index += 1
    except Exception:  # noqa: BLE001
        pass

    for progid in progids:
        command = _read(winreg.HKEY_CLASSES_ROOT, f"{progid}\\shell\\open\\command")
        name = _read(winreg.HKEY_CLASSES_ROOT, progid, "")
        add(_exe_from_command(command), name)

    # ② 老式的 OpenWithList：里面只有 exe 名，去 App Paths 找路径
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, f"{ext}\\OpenWithList") as key:
            index = 0
            while True:
                try:
                    name, _value, _kind = winreg.EnumValue(key, index)
                except OSError:
                    break
                index += 1
                if name.lower() in ("mrulist", "default"):
                    continue
                add(_app_path(name))
    except Exception:  # noqa: BLE001
        pass

    rows = list(found.values())
    rows.sort(key=lambda row: row["name"].lower())
    return rows


def launch(exe: str, path: str) -> bool:
    """用指定程序打开某个文件。"""
    try:
        if sys.platform.startswith("win"):
            subprocess.Popen([exe, os.path.normpath(path)], close_fds=True)
        else:
            subprocess.Popen([exe, path])
        return True
    except Exception:  # noqa: BLE001
        return False


class OpenWithDialog(QDialog):
    """挑一个程序打开这个文件。"""

    def __init__(self, path: str, parent=None) -> None:
        super().__init__(parent)
        self.path = os.path.normpath(path)
        self.chosen = ""
        self.use_shell = False
        ext = os.path.splitext(self.path)[1].lower()

        self.setWindowTitle(f"打开方式 — {os.path.basename(self.path)}")
        self.resize(560, 460)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        tip = QLabel(f"{ext or '这个文件'} 可以用下面这些程序打开（双击即打开）", self)
        tip.setObjectName("Hint")
        layout.addWidget(tip)

        self.list = QListWidget(self)
        self.list.setIconSize(QSize(20, 20))
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.itemDoubleClicked.connect(lambda _item: self._accept_current())
        layout.addWidget(self.list, 1)

        for row in handlers_for(ext):
            item = QListWidgetItem(QIcon(row["exe"]), row["name"])
            item.setData(Qt.ItemDataRole.UserRole, row["exe"])
            item.setToolTip(row["exe"])
            self.list.addItem(item)
        if self.list.count():
            self.list.setCurrentRow(0)
        else:
            placeholder = QListWidgetItem("没有登记过的程序，点「浏览其他程序…」自己挑一个")
            placeholder.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list.addItem(placeholder)

        foot = QHBoxLayout()
        self.browse_btn = QPushButton("浏览其他程序…", self)
        self.browse_btn.clicked.connect(self._browse)
        self.shell_btn = QPushButton("用系统的选择框…", self)
        self.shell_btn.setToolTip("系统的「选取应用」可能出现在主屏，且会慢一点")
        self.shell_btn.clicked.connect(self._use_shell)
        self.ok_btn = QPushButton("打开", self)
        self.ok_btn.setDefault(True)
        self.ok_btn.clicked.connect(self._accept_current)
        cancel = QPushButton("取消", self)
        cancel.clicked.connect(self.reject)
        foot.addWidget(self.browse_btn)
        foot.addWidget(self.shell_btn)
        foot.addStretch(1)
        foot.addWidget(self.ok_btn)
        foot.addWidget(cancel)
        layout.addLayout(foot)

    # ------------------------------------------------------------------ 动作
    def _accept_current(self) -> None:
        item = self.list.currentItem()
        if item is None:
            return
        exe = item.data(Qt.ItemDataRole.UserRole)
        if exe:
            self.chosen = exe
            self.accept()

    def _browse(self) -> None:
        path, _filter = QFileDialog.getOpenFileName(
            self, "选择用来打开的程序", "", "程序 (*.exe)"
        )
        if not path:
            return
        item = QListWidgetItem(QIcon(path), os.path.basename(path))
        item.setData(Qt.ItemDataRole.UserRole, path)
        item.setToolTip(path)
        self.list.insertItem(0, item)
        self.list.setCurrentRow(0)

    def _use_shell(self) -> None:
        """交给系统那个选择框（可能落在主屏，所以只当备选）。"""
        self.use_shell = True
        self.chosen = ""
        self.accept()
