"""快捷键设置：改键位、恢复默认、导入导出。

冲突只提示不阻止——有人就喜欢让两个动作共用一个键（按谁先响应算），
但会把冲突的行标红，避免改完发现"按了没反应"却不知道原因。
"""

from __future__ import annotations

import os

from PySide6.QtGui import QColor, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QKeySequenceEdit,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

import shortcuts


class ShortcutsDialog(QDialog):
    def __init__(self, state: dict, window, parent=None) -> None:
        super().__init__(parent or window)
        self.state = state
        self.window = window
        self.mapping = shortcuts.load(state)
        self.editors: dict[str, QKeySequenceEdit] = {}

        self.setWindowTitle("快捷键")
        self.resize(720, 620)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        hint = QLabel(
            "点右边的输入框，直接按新的组合键即可。清空表示解绑。Ctrl+1…9 切组固定不可改。", self
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.table = QTableWidget(0, 2, self)
        self.table.setHorizontalHeaderLabels(["动作", "键位"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(1, 240)
        layout.addWidget(self.table, 1)

        self.conflict_label = QLabel("", self)
        self.conflict_label.setWordWrap(True)
        layout.addWidget(self.conflict_label)

        buttons = QHBoxLayout()
        reset_btn = QPushButton("恢复默认", self)
        reset_btn.clicked.connect(self.reset)
        buttons.addWidget(reset_btn)
        export_btn = QPushButton("导出…", self)
        export_btn.clicked.connect(self.export)
        buttons.addWidget(export_btn)
        import_btn = QPushButton("导入…", self)
        import_btn.clicked.connect(self.import_)
        buttons.addWidget(import_btn)
        buttons.addStretch(1)
        cancel_btn = QPushButton("取消", self)
        cancel_btn.clicked.connect(self.reject)
        buttons.addWidget(cancel_btn)
        save_btn = QPushButton("保存并生效", self)
        save_btn.setDefault(True)
        save_btn.clicked.connect(self.save)
        buttons.addWidget(save_btn)
        layout.addLayout(buttons)

        self._build_rows()

    def _build_rows(self) -> None:
        self.table.setRowCount(0)
        self.editors.clear()
        for key, _seq, label in shortcuts.DEFAULTS:
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setItem(row, 0, QTableWidgetItem(label))
            editor = QKeySequenceEdit(QKeySequence(self.mapping.get(key, "")), self)
            editor.keySequenceChanged.connect(self._check_conflicts)
            self.table.setCellWidget(row, 1, editor)
            self.editors[key] = editor
        self._check_conflicts()

    def _collect(self) -> dict[str, str]:
        result = {}
        for key, editor in self.editors.items():
            result[key] = editor.keySequence().toString()
        return result

    def _check_conflicts(self, *_args) -> None:
        mapping = self._collect()
        found = shortcuts.conflicts(mapping)
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is not None:
                item.setForeground(QColor(220, 120, 120) if found else QColor())
        if not found:
            self.conflict_label.setText("")
            return
        names = []
        for seq, keys in found.items():
            labels = " / ".join(shortcuts.LABELS.get(k, k) for k in keys)
            names.append(f"{seq.upper()} → {labels}")
        self.conflict_label.setText("有冲突：" + "；".join(names))

    def reset(self) -> None:
        self.mapping = dict(shortcuts.DEFAULT_MAP)
        self._build_rows()

    def export(self) -> None:
        default = os.path.join(os.path.expanduser("~"), "快捷键.json")
        path, _f = QFileDialog.getSaveFileName(self, "导出快捷键", default, "JSON (*.json)")
        if not path:
            return
        if shortcuts.export(path, self._collect()):
            QMessageBox.information(self, "已导出", path)
        else:
            QMessageBox.warning(self, "导出失败", "写不了这个位置。")

    def import_(self) -> None:
        path, _f = QFileDialog.getOpenFileName(self, "导入快捷键", "", "JSON (*.json)")
        if not path:
            return
        data = shortcuts.import_(path)
        if not data:
            QMessageBox.warning(self, "导入失败", "文件格式不对，或者里面没有认识的键位。")
            return
        self.mapping.update(data)
        self._build_rows()

    def save(self) -> None:
        mapping = self._collect()
        if shortcuts.conflicts(mapping):
            answer = QMessageBox.question(
                self, "有冲突", "有动作共用同一个键位，继续保存吗？"
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.window.apply_shortcuts(mapping)
        self.accept()
