"""压缩包内浏览：把 zip 当文件夹看，双击文件解压到临时目录并打开。

只做「看」和「取出单个文件」，压缩与整包解压仍交给 WinRAR。
7z/rar 未装对应库时给出提示，不静默失败。
"""

from __future__ import annotations

import os
import tempfile
import time
import zipfile

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

ARCHIVE_EXTS = {".zip"}
OPTIONAL_EXTS = {".7z": "py7zr", ".rar": "rarfile"}


def is_archive(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in ARCHIVE_EXTS


def looks_like_archive(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in (ARCHIVE_EXTS | set(OPTIONAL_EXTS))


def human(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"


class ArchiveView(QWidget):
    """卡片里替换文件列表的那一屏。"""

    def __init__(self, tile) -> None:
        super().__init__(tile)
        self.tile = tile
        self.archive_path = ""
        self._temp_dir = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.info = QLabel("", self)
        self.info.setObjectName("Hint")
        self.back_btn = QPushButton("← 退出压缩包", self)
        self.back_btn.clicked.connect(self.close_archive)
        bar.addWidget(self.back_btn)
        bar.addWidget(self.info, 1)
        layout.addLayout(bar)

        self.tree = QTreeWidget(self)
        self.tree.setHeaderLabels(["名称", "大小", "压缩后", "修改时间"])
        self.tree.setRootIsDecorated(True)
        self.tree.setAlternatingRowColors(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in (1, 2, 3):
            self.tree.header().setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.itemDoubleClicked.connect(self._on_double_click)
        layout.addWidget(self.tree, 1)

        self.hint = QLabel("双击文件＝解压到临时目录并打开；双击文件夹＝展开", self)
        self.hint.setObjectName("Hint")
        layout.addWidget(self.hint)

    # ------------------------------------------------------------------ 打开
    def open_archive(self, path: str) -> bool:
        ext = os.path.splitext(path)[1].lower()
        if ext not in ARCHIVE_EXTS:
            module = OPTIONAL_EXTS.get(ext, "")
            self.tile.notice.emit(
                f"{ext} 暂不支持内嵌浏览，请用 WinRAR 打开"
                + (f"（可 pip install {module} 后支持）" if module else "")
            )
            return False
        try:
            with zipfile.ZipFile(path) as archive:
                entries = archive.infolist()
        except (OSError, zipfile.BadZipFile) as exc:
            self.tile.notice.emit(f"打不开压缩包：{exc}")
            return False

        self.archive_path = path
        self.tree.clear()
        nodes: dict[str, QTreeWidgetItem] = {}
        total = 0
        for info in entries:
            parts = [part for part in info.filename.replace("\\", "/").split("/") if part]
            if not parts:
                continue
            parent = self.tree.invisibleRootItem()
            prefix = ""
            for part in parts[:-1]:
                prefix = f"{prefix}{part}/"
                node = nodes.get(prefix)
                if node is None:
                    node = QTreeWidgetItem(parent)
                    node.setText(0, part)
                    node.setText(1, "")
                    nodes[prefix] = node
                parent = node
            leaf = QTreeWidgetItem(parent)
            leaf.setText(0, parts[-1])
            if not info.is_dir():
                total += info.file_size
                leaf.setText(1, human(info.file_size))
                leaf.setText(2, human(info.compress_size))
            try:
                stamp = time.mktime(tuple(info.date_time) + (0, 0, -1))
                leaf.setText(3, time.strftime("%Y-%m-%d %H:%M", time.localtime(stamp)))
            except (ValueError, OverflowError):
                leaf.setText(3, "")
            leaf.setData(0, Qt.ItemDataRole.UserRole, info.filename)

        self.info.setText(f"{os.path.basename(path)} · {len(entries)} 项 · 解压后 {human(total)}")
        return True

    def close_archive(self) -> None:
        self.archive_path = ""
        self.tree.clear()
        self.tile.exit_archive()

    # ------------------------------------------------------------------ 交互
    def _on_double_click(self, item: QTreeWidgetItem, _column: int) -> None:
        name = item.data(0, Qt.ItemDataRole.UserRole)
        if not name:
            item.setExpanded(not item.isExpanded())
            return
        self._extract_and_open(name)

    def _extract_and_open(self, member: str) -> None:
        if not self.archive_path:
            return
        if not self._temp_dir:
            self._temp_dir = tempfile.mkdtemp(prefix="qfo_zip_")
        target = os.path.join(self._temp_dir, os.path.basename(member))
        try:
            with zipfile.ZipFile(self.archive_path) as archive:
                with archive.open(member) as source, open(target, "wb") as sink:
                    sink.write(source.read())
        except (OSError, KeyError, zipfile.BadZipFile) as exc:
            self.tile.notice.emit(f"解压失败：{exc}")
            return
        from shellops import open_with_default

        open_with_default(target)
        self.tile.notice.emit(f"已解压到临时目录并打开：{os.path.basename(target)}")

    def cleanup(self) -> None:
        if self._temp_dir and os.path.isdir(self._temp_dir):
            import shutil

            shutil.rmtree(self._temp_dir, ignore_errors=True)
        self._temp_dir = ""
