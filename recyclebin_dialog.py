"""回收站查看器：列出内容、还原、彻底删除。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

import recyclebin
from fileops import format_size


class RecycleBinDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.rows: list[dict] = []
        self.setWindowTitle("回收站")
        self.resize(980, 600)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        top = QHBoxLayout()
        self.filter_edit = QLineEdit(self)
        self.filter_edit.setPlaceholderText("按名称或原位置筛选")
        self.filter_edit.setClearButtonEnabled(True)
        self.filter_edit.textChanged.connect(self.refill)
        top.addWidget(self.filter_edit, 1)
        refresh_btn = QPushButton("刷新", self)
        refresh_btn.clicked.connect(self.reload)
        top.addWidget(refresh_btn)
        layout.addLayout(top)

        self.table = QTableWidget(0, 4, self)
        self.table.setHorizontalHeaderLabels(["名称", "原位置", "大小", "删除时间"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.table.setSortingEnabled(True)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.table, 1)

        bottom = QHBoxLayout()
        self.status = QLabel("", self)
        self.status.setObjectName("TileStatus")
        bottom.addWidget(self.status, 1)
        restore_btn = QPushButton("还原选中", self)
        restore_btn.clicked.connect(self.restore)
        bottom.addWidget(restore_btn)
        purge_btn = QPushButton("彻底删除", self)
        purge_btn.clicked.connect(self.purge)
        bottom.addWidget(purge_btn)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        box.rejected.connect(self.reject)
        bottom.addWidget(box)
        layout.addLayout(bottom)

        self.reload()

    # ------------------------------------------------------------------
    def reload(self) -> None:
        self.status.setText("正在读取回收站…")
        self.rows = recyclebin.entries()
        self.refill()

    def refill(self) -> None:
        keyword = self.filter_edit.text().strip().lower()
        shown = [
            row
            for row in self.rows
            if not keyword
            or keyword in row["name"].lower()
            or keyword in row["original"].lower()
        ]
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)
        for row in shown:
            index = self.table.rowCount()
            self.table.insertRow(index)
            name = QTableWidgetItem(row["name"])
            name.setData(Qt.ItemDataRole.UserRole, row["original"])
            size = QTableWidgetItem(format_size(row["size"]))
            size.setData(Qt.ItemDataRole.EditRole, row["size"])
            size.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            stamp = QTableWidgetItem(recyclebin.deleted_text(row["deleted"]))
            origin = QTableWidgetItem(row["original"])
            origin.setToolTip(row["original"])
            for column, cell in enumerate((name, origin, size, stamp)):
                self.table.setItem(index, column, cell)
        self.table.setSortingEnabled(True)
        self.status.setText(
            f"{len(shown)} 项"
            + (f"（共 {len(self.rows)} 项）" if len(shown) != len(self.rows) else "")
            + f"　·　合计 {format_size(recyclebin.total_size(shown))}"
        )

    def _selected(self) -> list[dict]:
        originals = []
        for index in self.table.selectionModel().selectedRows(0):
            item = self.table.item(index.row(), 0)
            if item is not None:
                originals.append(item.data(Qt.ItemDataRole.UserRole))
        wanted = {o for o in originals if o}
        return [row for row in self.rows if row["original"] in wanted]

    def restore(self) -> None:
        rows = self._selected()
        if not rows:
            QMessageBox.information(self, "没有选中", "先选中要还原的项目。")
            return
        done, errors = recyclebin.restore(rows)
        try:
            import audit

            audit.record("还原", [r["original"] for r in rows], detail=f"成功 {done} 项")
        except Exception:  # noqa: BLE001
            pass
        if errors:
            QMessageBox.warning(
                self, "部分失败", f"还原 {done} 项，失败 {len(errors)} 项：\n" + "\n".join(errors[:5])
            )
        else:
            self.status.setText(f"已还原 {done} 项到原位置")
        self.reload()

    def purge(self) -> None:
        rows = self._selected()
        if not rows:
            QMessageBox.information(self, "没有选中", "先选中要删除的项目。")
            return
        answer = QMessageBox.question(
            self,
            "彻底删除",
            f"把选中的 {len(rows)} 项从回收站彻底删除？\n"
            f"合计 {format_size(recyclebin.total_size(rows))}，**不可恢复**。",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        done, errors = recyclebin.purge(rows)
        try:
            import audit

            audit.record("删除", [r["original"] for r in rows], detail=f"回收站彻底删除 {done} 项")
        except Exception:  # noqa: BLE001
            pass
        if errors:
            QMessageBox.warning(self, "部分失败", "\n".join(errors[:5]))
        self.reload()
