"""「复制到…/移动到…」：选目标目录，带最近用过的目标。

跨盘搬东西时拖拽容易失手（松早松晚差一个目录），这个对话框把
"选目标"和"确认动作"分开，还能记住最近去过的地方。
"""

from __future__ import annotations

import os

from PySide6.QtCore import Qt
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
)


class MoveToDialog(QDialog):
    def __init__(self, paths: list[str], recent: list[str], move: bool, parent=None) -> None:
        super().__init__(parent)
        self.paths = list(paths)
        self.move = move
        self.target = ""
        verb = "移动" if move else "复制"
        self.setWindowTitle(f"{verb}到…")
        self.resize(560, 420)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        head = QLabel(f"把 {len(self.paths)} 项{verb}到：", self)
        layout.addWidget(head)

        row = QHBoxLayout()
        self.path_edit = QLineEdit(self)
        self.path_edit.setPlaceholderText("目标文件夹路径")
        self.path_edit.returnPressed.connect(self.accept_with_text)
        row.addWidget(self.path_edit, 1)
        browse = QPushButton("浏览…", self)
        browse.clicked.connect(self.browse)
        row.addWidget(browse)
        layout.addLayout(row)

        if recent:
            layout.addWidget(QLabel("最近用过", self))
            self.list = QListWidget(self)
            self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            for path in recent:
                if os.path.isdir(path):
                    item = QListWidgetItem(path)
                    item.setData(Qt.ItemDataRole.UserRole, path)
                    self.list.addItem(item)
            self.list.itemDoubleClicked.connect(self._accept_item)
            self.list.itemClicked.connect(self._pick_item)
            layout.addWidget(self.list, 1)
        else:
            self.list = None
            layout.addStretch(1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("取消", self)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        ok = QPushButton(f"开始{verb}", self)
        ok.setDefault(True)
        ok.clicked.connect(self.accept_with_text)
        buttons.addWidget(ok)
        layout.addLayout(buttons)

    def browse(self) -> None:
        start = self.path_edit.text().strip() or os.path.expanduser("~")
        path = QFileDialog.getExistingDirectory(self, "选择目标文件夹", start)
        if path:
            self.path_edit.setText(os.path.normpath(path))

    def _pick_item(self, item: QListWidgetItem) -> None:
        self.path_edit.setText(item.data(Qt.ItemDataRole.UserRole) or item.text())

    def _accept_item(self, item: QListWidgetItem) -> None:
        self._pick_item(item)
        self.accept_with_text()

    def accept_with_text(self) -> None:
        path = self.path_edit.text().strip()
        if not path or not os.path.isdir(path):
            self.path_edit.setText("路径不存在，换一个")
            return
        self.target = os.path.normpath(path)
        self.accept()
