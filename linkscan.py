"""链接检测：符号链接 / 目录联接 / 硬链接。

为什么要标出来：
- **符号链接和 Junction** 只是"指路牌"，删它不删数据；但如果你以为它是真目录、
  对它做了递归删除，就可能删到目标里。
- **硬链接** 是两个名字指向同一份数据，删一个不丢数据、但"两个文件各占一份大小"
  是错觉。
列表里用 `↪` 标出来，另外提供一个窗口看指向哪里。
"""

from __future__ import annotations

import os
import stat

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

import ignore
from fileops import format_size

_FILE_ATTRIBUTE_REPARSE_POINT = 0x400

KIND_LABELS = {
    "symlink": "符号链接",
    "junction": "目录联接",
    "hardlink": "硬链接",
}


def link_kind(path: str) -> str:
    """返回 symlink / junction / hardlink / ""（普通项）。"""
    try:
        info = os.lstat(path)
    except OSError:
        return ""
    if stat.S_ISLNK(info.st_mode):
        return "symlink"
    attributes = getattr(info, "st_file_attributes", 0)
    if attributes & _FILE_ATTRIBUTE_REPARSE_POINT:
        # 目录形式的 reparse point 基本都是 Junction
        return "junction" if stat.S_ISDIR(info.st_mode) else "symlink"
    if getattr(info, "st_nlink", 1) > 1 and not stat.S_ISDIR(info.st_mode):
        return "hardlink"
    return ""


def target_of(path: str) -> str:
    try:
        return os.readlink(path)
    except (OSError, ValueError, AttributeError):
        return ""


def scan(root: str, max_items: int = 100_000) -> list[dict]:
    rows: list[dict] = []
    try:
        for current, dirs, files in os.walk(root, topdown=True):
            dirs[:] = ignore.prune(dirs)
            for name in dirs + files:
                full = os.path.join(current, name)
                kind = link_kind(full)
                if not kind:
                    continue
                try:
                    size = 0 if os.path.isdir(full) else os.stat(full).st_size
                except OSError:
                    size = 0
                rows.append(
                    {
                        "path": full,
                        "kind": kind,
                        "target": target_of(full),
                        "size": size,
                        "rel": os.path.relpath(full, root).replace("\\", "/"),
                    }
                )
                if len(rows) >= max_items:
                    return rows
    except OSError:
        pass
    return rows


class LinkDialog(QDialog):
    def __init__(self, root: str, window: QWidget | None = None) -> None:
        super().__init__(window)
        self.window_ref = window
        self.root = root
        self.setWindowTitle("链接检测")
        self.resize(880, 520)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        head = QLabel(root, self)
        head.setObjectName("Hint")
        head.setWordWrap(True)
        layout.addWidget(head)

        self.table = QTableWidget(0, 4, self)
        self.table.setHorizontalHeaderLabels(["类型", "相对路径", "指向", "大小"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.cellDoubleClicked.connect(self._reveal)
        layout.addWidget(self.table, 1)

        self.info = QLabel("", self)
        self.info.setObjectName("Hint")
        self.info.setWordWrap(True)
        layout.addWidget(self.info)

        foot = QHBoxLayout()
        foot.addStretch(1)
        close_btn = QPushButton("关闭", self)
        close_btn.clicked.connect(self.accept)
        foot.addWidget(close_btn)
        layout.addLayout(foot)

        self._scan()

    def _scan(self) -> None:
        rows = scan(self.root)
        for row in rows:
            index = self.table.rowCount()
            self.table.insertRow(index)
            self.table.setItem(index, 0, QTableWidgetItem(KIND_LABELS.get(row["kind"], row["kind"])))
            item = QTableWidgetItem(row["rel"])
            item.setData(Qt.ItemDataRole.UserRole, row["path"])
            self.table.setItem(index, 1, item)
            self.table.setItem(index, 2, QTableWidgetItem(row["target"]))
            self.table.setItem(
                index, 3, QTableWidgetItem(format_size(row["size"]) if row["size"] else "")
            )
        if rows:
            counts = {}
            for row in rows:
                counts[row["kind"]] = counts.get(row["kind"], 0) + 1
            detail = " · ".join(f"{KIND_LABELS.get(k, k)} {v}" for k, v in counts.items())
            self.info.setText(f"共 {len(rows)} 个链接：{detail}。删链接不会删目标数据（硬链接除外）。")
        else:
            self.info.setText("这个目录树里没有符号链接、Junction 或硬链接。")

    def _reveal(self, row: int, _column: int) -> None:
        item = self.table.item(row, 1)
        if item is None:
            return
        path = item.data(Qt.ItemDataRole.UserRole)
        opener = getattr(self.window_ref, "reveal_in_tile", None)
        if callable(opener) and path:
            opener(path)
            self.accept()
