"""操作日志查看器：按时间倒序列出，可按操作类型过滤，可导出 CSV。"""

from __future__ import annotations

import os
import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

import audit


class AuditDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("操作日志")
        self.resize(960, 580)
        self.rows: list[dict] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        top = QHBoxLayout()
        top.addWidget(QLabel("操作类型", self))
        self.filter_box = QComboBox(self)
        self.filter_box.addItem("全部", "")
        for name in audit.ACTIONS:
            self.filter_box.addItem(name, name)
        self.filter_box.currentIndexChanged.connect(self.reload)
        top.addWidget(self.filter_box)
        top.addStretch(1)
        self.count_label = QLabel("", self)
        self.count_label.setObjectName("TileStatus")
        top.addWidget(self.count_label)
        refresh_btn = QPushButton("刷新", self)
        refresh_btn.clicked.connect(self.reload)
        top.addWidget(refresh_btn)
        export_btn = QPushButton("导出 CSV…", self)
        export_btn.clicked.connect(self.export)
        top.addWidget(export_btn)
        clear_btn = QPushButton("清空日志", self)
        clear_btn.clicked.connect(self.clear)
        top.addWidget(clear_btn)
        layout.addLayout(top)

        self.table = QTableWidget(0, 4, self)
        self.table.setHorizontalHeaderLabels(["时间", "操作", "对象", "目标 / 说明"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.reload()

    def reload(self) -> None:
        action = self.filter_box.currentData() or ""
        self.rows = audit.load(1000, action)
        self.table.setRowCount(0)
        for entry in self.rows:
            row = self.table.rowCount()
            self.table.insertRow(row)
            stamp = time.strftime("%m-%d %H:%M:%S", time.localtime(entry.get("t", 0)))
            items = entry.get("items", [])
            shown = "、".join(os.path.basename(p) for p in items[:3])
            if len(items) > 3:
                shown += f" 等 {len(items)} 项"
            target = entry.get("target", "")
            detail = entry.get("detail", "")
            tail = target or ""
            if detail:
                tail = f"{tail}　{detail}".strip()
            for column, text in enumerate((stamp, entry.get("action", ""), shown, tail)):
                cell = QTableWidgetItem(text)
                cell.setToolTip(" | ".join(items) if column == 2 else text)
                self.table.setItem(row, column, cell)
        self.count_label.setText(f"共 {len(self.rows)} 条（最多显示 1000 条）")

    def export(self) -> None:
        if not self.rows:
            QMessageBox.information(self, "没有内容", "当前筛选下没有记录。")
            return
        default = os.path.join(
            os.path.expanduser("~"), f"操作日志_{time.strftime('%Y%m%d_%H%M')}.csv"
        )
        path, _filter = QFileDialog.getSaveFileName(self, "导出 CSV", default, "CSV (*.csv)")
        if not path:
            return
        if audit.export_csv(path, self.rows):
            QMessageBox.information(self, "已导出", path)
        else:
            QMessageBox.warning(self, "导出失败", "写不了这个位置，换个目录试试。")

    def clear(self) -> None:
        answer = QMessageBox.question(self, "清空日志", "确定清空全部操作日志？此操作不可恢复。")
        if answer != QMessageBox.StandardButton.Yes:
            return
        audit.clear()
        self.reload()
