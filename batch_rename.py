"""批量重命名：模板或查找替换，带实时预览和冲突检查。"""

from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

TOKEN_HINT = "可用占位符：{name} 原名、{n} 序号、{ext} 扩展名（含点）"


class BatchRenameDialog(QDialog):
    def __init__(self, paths: list[str], parent=None) -> None:
        super().__init__(parent)
        self.paths = [p for p in paths if os.path.exists(p)]
        self.setWindowTitle(f"批量重命名（{len(self.paths)} 项）")
        self.resize(760, 520)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.mode = QComboBox(self)
        self.mode.addItems(["模板", "查找替换"])
        self.mode.currentIndexChanged.connect(self._refresh)
        row.addWidget(QLabel("方式", self))
        row.addWidget(self.mode)

        self.template = QLineEdit(self)
        self.template.setText("{name}")
        self.template.setPlaceholderText("例如 项目A_{n}{ext}")
        self.template.textChanged.connect(self._refresh)
        row.addWidget(self.template, 1)
        layout.addLayout(row)

        row2 = QHBoxLayout()
        row2.setSpacing(8)
        self.find_edit = QLineEdit(self)
        self.find_edit.setPlaceholderText("查找")
        self.find_edit.textChanged.connect(self._refresh)
        self.replace_edit = QLineEdit(self)
        self.replace_edit.setPlaceholderText("替换为")
        self.replace_edit.textChanged.connect(self._refresh)
        self.start_spin = QSpinBox(self)
        self.start_spin.setRange(0, 99999)
        self.start_spin.setValue(1)
        self.start_spin.valueChanged.connect(self._refresh)
        self.pad_spin = QSpinBox(self)
        self.pad_spin.setRange(1, 6)
        self.pad_spin.setValue(2)
        self.pad_spin.valueChanged.connect(self._refresh)
        row2.addWidget(self.find_edit, 1)
        row2.addWidget(self.replace_edit, 1)
        row2.addWidget(QLabel("起始", self))
        row2.addWidget(self.start_spin)
        row2.addWidget(QLabel("位数", self))
        row2.addWidget(self.pad_spin)
        layout.addLayout(row2)

        self.hint = QLabel(TOKEN_HINT, self)
        self.hint.setObjectName("Hint")
        layout.addWidget(self.hint)

        self.table = QTableWidget(0, 3, self)
        self.table.setHorizontalHeaderLabels(["原名", "新名", "状态"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table, 1)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

        self.mode.currentIndexChanged.connect(self._toggle_mode)
        self._toggle_mode()
        self._refresh()

    # ------------------------------------------------------------------ 预览
    def _toggle_mode(self) -> None:
        template_mode = self.mode.currentIndex() == 0
        self.template.setEnabled(template_mode)
        self.hint.setVisible(template_mode)
        self.find_edit.setEnabled(not template_mode)
        self.replace_edit.setEnabled(not template_mode)
        self.start_spin.setEnabled(template_mode)
        self.pad_spin.setEnabled(template_mode)

    def _target_name(self, path: str, index: int) -> str:
        name = os.path.basename(path)
        stem, ext = os.path.splitext(name)
        if os.path.isdir(path):
            stem, ext = name, ""
        if self.mode.currentIndex() == 0:
            text = self.template.text()
            if not text.strip():
                return name
            return (
                text.replace("{name}", stem)
                .replace("{n}", str(self.start_spin.value() + index).zfill(self.pad_spin.value()))
                .replace("{ext}", ext)
            )
        find = self.find_edit.text()
        if not find:
            return name
        return name.replace(find, self.replace_edit.text())

    def preview(self) -> list[tuple[str, str, str]]:
        """返回 [(原路径, 新名, 状态)]。"""
        rows = []
        used: dict[str, str] = {}
        for index, path in enumerate(self.paths):
            new_name = self._target_name(path, index)
            folder = os.path.dirname(path)
            target = os.path.join(folder, new_name)
            status = "不变"
            if new_name and new_name != os.path.basename(path):
                key = os.path.normcase(target)
                if key in used:
                    status = "与其它项重名"
                elif os.path.exists(target):
                    status = "已存在同名"
                elif any(ch in new_name for ch in '\\/:*?"<>|'):
                    status = "含非法字符"
                else:
                    status = "将重命名"
                    used[key] = new_name
            rows.append((path, new_name, status))
        return rows

    def _refresh(self) -> None:
        rows = self.preview()
        self.table.setRowCount(len(rows))
        for row, (path, new_name, status) in enumerate(rows):
            self.table.setItem(row, 0, QTableWidgetItem(os.path.basename(path)))
            self.table.setItem(row, 1, QTableWidgetItem(new_name))
            item = QTableWidgetItem(status)
            if status == "将重命名":
                item.setForeground(Qt.GlobalColor.green)
            elif status not in ("不变",):
                item.setForeground(Qt.GlobalColor.red)
            self.table.setItem(row, 2, item)
        self.table.resizeColumnsToContents()
        pending = sum(1 for _p, _n, s in rows if s == "将重命名")
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(pending > 0)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText(f"重命名 {pending} 项")

    # ------------------------------------------------------------------ 执行
    def apply(self) -> tuple[int, list[str]]:
        done = 0
        errors: list[str] = []
        for path, new_name, status in self.preview():
            if status != "将重命名":
                continue
            target = os.path.join(os.path.dirname(path), new_name)
            try:
                os.rename(path, target)
                done += 1
            except OSError as exc:
                errors.append(f"{os.path.basename(path)}：{exc}")
        return done, errors
