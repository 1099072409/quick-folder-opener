"""版本历史对话框：查看某个文件的快照并回滚。"""

from __future__ import annotations

import os
import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QLabel,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

import versions
from fileops import format_size


class VersionsDialog(QDialog):
    def __init__(self, path: str, parent=None) -> None:
        super().__init__(parent)
        self.path = path
        self.setWindowTitle(f"版本历史 — {os.path.basename(path)}")
        self.resize(620, 420)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        self.info = QLabel("", self)
        self.info.setObjectName("Hint")
        layout.addWidget(self.info)

        self.table = QTableWidget(0, 3, self)
        self.table.setHorizontalHeaderLabels(["时间", "大小", "快照文件"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.rejected.connect(self.reject)
        self.restore_btn = buttons.addButton("恢复这一版", QDialogButtonBox.ButtonRole.ApplyRole)
        self.restore_btn.clicked.connect(self.restore_selected)
        layout.addWidget(buttons)

        self.reload()

    def reload(self) -> None:
        items = versions.versions_of(self.path)
        self.table.setRowCount(len(items))
        for row, (full, stamp, size) in enumerate(items):
            self.table.setItem(
                row, 0, QTableWidgetItem(time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(stamp)))
            )
            self.table.setItem(row, 1, QTableWidgetItem(format_size(size)))
            cell = QTableWidgetItem(os.path.basename(full))
            cell.setData(Qt.ItemDataRole.UserRole, full)
            self.table.setItem(row, 2, cell)
        if items:
            self.info.setText(f"共 {len(items)} 个快照（同步覆盖前自动生成）")
        else:
            self.info.setText("没有快照。目录同步覆盖目标文件时会自动留一份。")

    def restore_selected(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            return
        cell = self.table.item(row, 2)
        snapshot = cell.data(Qt.ItemDataRole.UserRole) if cell else None
        if not snapshot:
            return
        confirm = QMessageBox.question(
            self,
            "恢复版本",
            f"用这个快照覆盖当前文件？\\n\\n{os.path.basename(snapshot)}",
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return
        if versions.restore(snapshot, self.path):
            QMessageBox.information(self, "恢复成功", "已用快照覆盖当前文件。")
            self.accept()
        else:
            QMessageBox.warning(self, "恢复失败", "写入失败，可能文件只读或被占用。")
