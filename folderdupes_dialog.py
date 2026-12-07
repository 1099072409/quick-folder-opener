"""重复文件夹检测窗口。

结果是「组」：一组里几个目录内容完全一致。默认每组保留第一个，
其余可以一键进回收站——但**必须人工看一眼**，所以删除永远要二次确认。
"""

from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

import fileops
import folderdupes
from fileops import format_size


class FolderDupesDialog(QDialog):
    def __init__(self, root: str, window: QWidget | None = None) -> None:
        super().__init__(window)
        self.window_ref = window
        self.root = os.path.normpath(root)
        self._worker: folderdupes._Scan | None = None
        self._groups: list[list[dict]] = []

        self.setWindowTitle("重复文件夹检测")
        self.resize(860, 560)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        head = QLabel(f"范围：{self.root}", self)
        head.setObjectName("Hint")
        head.setWordWrap(True)
        layout.addWidget(head)

        self.tree = QTreeWidget(self)
        self.tree.setObjectName("DupesTree")
        self.tree.setHeaderHidden(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setUniformRowHeights(True)
        layout.addWidget(self.tree, 1)

        self.info = QLabel("点「开始扫描」。只比较目录，不碰文件内容。", self)
        self.info.setObjectName("Hint")
        self.info.setWordWrap(True)
        layout.addWidget(self.info)

        foot = QHBoxLayout()
        self.scan_btn = QPushButton("开始扫描", self)
        self.scan_btn.clicked.connect(self.start)
        foot.addWidget(self.scan_btn)
        self.keep_btn = QPushButton("保留每组第一个，其余进回收站", self)
        self.keep_btn.setEnabled(False)
        self.keep_btn.clicked.connect(self.keep_first)
        foot.addWidget(self.keep_btn)
        foot.addStretch(1)
        close_btn = QPushButton("关闭", self)
        close_btn.clicked.connect(self.accept)
        foot.addWidget(close_btn)
        layout.addLayout(foot)

    # ------------------------------------------------------------------
    def start(self) -> None:
        if self._worker is not None:
            return
        self.tree.clear()
        self.scan_btn.setEnabled(False)
        self.keep_btn.setEnabled(False)
        self.info.setText("扫描中…（目录多的话要一会儿）")
        self._worker = folderdupes._Scan(self.root, self)
        self._worker.progress.connect(self.info.setText)
        self._worker.done.connect(self._on_done)
        self._worker.start()

    def _on_done(self, groups: list, truncated: bool) -> None:
        self._worker = None
        self.scan_btn.setEnabled(True)
        self._groups = groups
        self.tree.clear()
        total = 0
        for group in groups:
            size = group[0]["size"]
            files = group[0]["files"]
            top = QTreeWidgetItem(
                self.tree,
                [f"{format_size(size)} · {files} 个文件 · {len(group)} 份重复"],
            )
            top.setFlags(Qt.ItemFlag.ItemIsEnabled)
            for info in group:
                child = QTreeWidgetItem(top, [info["path"]])
                child.setData(0, Qt.ItemDataRole.UserRole, info["path"])
                total += 1
            top.setExpanded(True)
        if groups:
            self.keep_btn.setEnabled(True)
            tail = "（目录太多，结果被截断）" if truncated else ""
            self.info.setText(f"找到 {len(groups)} 组重复目录，共 {total} 个目录{tail}")
        else:
            self.info.setText("没有发现内容完全相同的目录。")

    def keep_first(self) -> None:
        if not self._groups:
            return
        victims = [info["path"] for group in self._groups for info in group[1:]]
        if not victims:
            return
        answer = QMessageBox.question(
            self,
            "删除重复目录",
            f"每组保留第一个，把另外 {len(victims)} 个目录移到回收站？\n\n"
            "只删目录本身（连同里面的文件），建议先扫一眼列表。",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            fileops.move_to_trash(victims)
        except OSError as exc:
            QMessageBox.warning(self, "删除失败", str(exc))
            return
        self.info.setText(f"已把 {len(victims)} 个目录移到回收站")
        self.keep_btn.setEnabled(False)
        self.start()
