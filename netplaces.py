"""网络位置 / WSL：把 `\\\\wsl$\\Ubuntu\\home\\你` 这类路径加成卡片。

Windows 本来就能访问 UNC 和 WSL 路径，麻烦的是"每次都要手打一遍"。
这里把能自动发现的列出来（WSL 发行版、映射的网络驱动器），
也可以直接粘一个 UNC 路径。

不做 FTP/SFTP——那要引入整套网络栈，和"文件夹工具"的定位不搭。
"""

from __future__ import annotations

import os
import string

from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

WSL_ROOT = "\\\\wsl$"


def wsl_distros() -> list[str]:
    """列出已安装的 WSL 发行版（\\wsl$ 下的一级目录）。"""
    try:
        return sorted(
            os.path.join(WSL_ROOT, name)
            for name in os.listdir(WSL_ROOT)
            if os.path.isdir(os.path.join(WSL_ROOT, name))
        )
    except OSError:
        return []


def mapped_drives() -> list[str]:
    """映射的网络驱动器（有 UNC 目标的盘符）。"""
    result: list[str] = []
    try:
        import win32api  # type: ignore

        for drive in win32api.GetLogicalDriveStrings().split("\x00"):
            if not drive.strip():
                continue
            try:
                remote = win32api.GetDriveName(drive)
            except Exception:  # noqa: BLE001
                remote = ""
            if remote:
                result.append(drive)
    except ImportError:
        for letter in string.ascii_uppercase:
            path = f"{letter}:\\"
            if os.path.exists(path) and path.startswith("\\\\"):
                result.append(path)
    return result


class NetPlaceDialog(QDialog):
    """选一个位置；`target` 就是选中的目录。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.target = ""
        self.setWindowTitle("添加网络位置 / WSL")
        self.resize(560, 420)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        layout.addWidget(QLabel("路径（UNC 或 \\\\wsl$\\发行版\\…）：", self))
        row = QHBoxLayout()
        self.path_edit = QLineEdit(self)
        self.path_edit.setPlaceholderText("\\\\服务器\\共享  或  \\\\wsl$\\Ubuntu\\home\\你")
        row.addWidget(self.path_edit, 1)
        browse = QPushButton("浏览…", self)
        browse.clicked.connect(self._browse)
        row.addWidget(browse)
        layout.addLayout(row)

        self.list = QListWidget(self)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.itemDoubleClicked.connect(lambda _item: self._accept_item())
        layout.addWidget(self.list, 1)

        self.hint = QLabel("", self)
        self.hint.setObjectName("TileStatus")
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)

        foot = QHBoxLayout()
        foot.addStretch(1)
        cancel = QPushButton("取消", self)
        cancel.clicked.connect(self.reject)
        foot.addWidget(cancel)
        ok = QPushButton("添加", self)
        ok.setDefault(True)
        ok.clicked.connect(self._accept_item)
        foot.addWidget(ok)
        layout.addLayout(foot)

        self._fill()

    def _fill(self) -> None:
        found = 0
        for path in wsl_distros():
            item = QListWidgetItem(f"WSL · {os.path.basename(path)}")
            item.setData(0x0100, path)
            item.setToolTip(path)
            self.list.addItem(item)
            found += 1
        for drive in mapped_drives():
            item = QListWidgetItem(f"网络驱动器 · {drive}")
            item.setData(0x0100, drive)
            item.setToolTip(drive)
            self.list.addItem(item)
            found += 1
        self.hint.setText(
            "双击上面的项直接添加；也可以手动粘一个 UNC 路径。"
            if found
            else "没检测到 WSL 发行版或映射的网络驱动器，手动填路径也行。"
        )

    def _browse(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "选择目录")
        if chosen:
            self.path_edit.setText(os.path.normpath(chosen))

    def _accept_item(self) -> None:
        item = self.list.currentItem()
        text = self.path_edit.text().strip().strip('"')
        if item is not None and not text:
            text = item.data(0x0100) or ""
        text = os.path.normpath(text) if text else ""
        if not text or not os.path.isdir(text):
            self.hint.setText("这个路径现在打不开（网络没连上 / 路径写错）。")
            return
        self.target = text
        self.accept()
