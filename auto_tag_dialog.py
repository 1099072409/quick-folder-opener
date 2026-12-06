"""自动打标规则：按扩展名给文件上色标。"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

import tagging


class AutoTagDialog(QDialog):
    def __init__(self, rules: list[dict], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("自动打标规则")
        self.resize(560, 380)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        hint = QLabel("保存后立即对当前文件夹执行一次；扩展名写 .pdf 或 *（全部）", self)
        hint.setObjectName("Hint")
        layout.addWidget(hint)

        self.table = QTableWidget(0, 2, self)
        self.table.setHorizontalHeaderLabels(["扩展名", "颜色"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.table, 1)

        add = QPushButton("添加规则", self)
        add.clicked.connect(lambda: self._append(".pdf", "#e06c75"))
        layout.addWidget(add)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        for rule in rules or []:
            self._append(rule.get("ext", ""), rule.get("color", "#e06c75"))

    def _append(self, ext: str, color: str) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setItem(row, 0, QTableWidgetItem(ext))
        combo = QComboBox(self.table)
        for name, value in tagging.TAG_COLORS:
            combo.addItem(name, value)
        index = max(0, combo.findData(color))
        combo.setCurrentIndex(index)
        self.table.setCellWidget(row, 1, combo)

    def rules(self) -> list[dict]:
        result = []
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            combo = self.table.cellWidget(row, 1)
            if item is None or combo is None:
                continue
            ext = item.text().strip().lower()
            if not ext:
                continue
            result.append({"ext": ext, "color": combo.currentData()})
        return result
