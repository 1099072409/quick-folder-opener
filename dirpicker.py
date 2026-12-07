"""目录树弹层：从地址栏那个 ▾ 展开，直接跳到任意层级。

为什么不做常驻侧栏：这个程序的立身之本是"平铺卡片"，左边再挂一棵树会把
宽度吃掉，而且和卡片自己的导航重复。做成弹层——需要时展开，选完就消失。
"""

from __future__ import annotations

import os

from PySide6.QtCore import QDir, QModelIndex, Qt
from PySide6.QtWidgets import (
    QDialog,
    QFileSystemModel,
    QTreeView,
    QVBoxLayout,
    QWidget,
)


class DirTreePopup(QDialog):
    def __init__(self, start_path: str, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Popup)
        self.target = ""
        self.setFixedSize(420, 480)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)

        self.model = QFileSystemModel(self)
        self.model.setFilter(QDir.Filter.AllDirs | QDir.Filter.NoDotAndDotDot)
        self.model.setRootPath("")

        self.tree = QTreeView(self)
        self.tree.setModel(self.model)
        self.tree.setHeaderHidden(True)
        for column in range(1, 4):
            self.tree.setColumnHidden(column, True)
        self.tree.setAnimated(False)
        self.tree.setIndentation(14)
        self.tree.doubleClicked.connect(self._on_double_click)
        layout.addWidget(self.tree, 1)

        start = os.path.normpath(start_path) if start_path else ""
        if start:
            index = self.model.index(start)
            if index.isValid():
                self.tree.setCurrentIndex(index)
                self.tree.expand(index)
                self.tree.scrollTo(index)

    # ------------------------------------------------------------------
    def _on_double_click(self, index: QModelIndex) -> None:
        path = self.model.filePath(index)
        if os.path.isdir(path):
            self.target = path
            self.accept()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            path = self.model.filePath(self.tree.currentIndex())
            if os.path.isdir(path):
                self.target = path
                self.accept()
                return
        if event.key() == Qt.Key.Key_Escape:
            self.reject()
            return
        super().keyPressEvent(event)
