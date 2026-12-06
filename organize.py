"""按规则整理：把当前目录的文件按扩展名移动到子文件夹。"""

from __future__ import annotations

import os
import shutil

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

DEFAULT_RULES = [
    ("图片", ".png .jpg .jpeg .gif .bmp .webp .svg .ico", "图片"),
    ("文档", ".doc .docx .pdf .txt .md .xls .xlsx .ppt .pptx", "文档"),
    ("压缩包", ".zip .7z .rar .tar .gz", "压缩包"),
    ("音视频", ".mp4 .mkv .avi .mov .mp3 .wav .flac", "音视频"),
    ("安装包", ".exe .msi", "安装包"),
]


class OrganizeDialog(QDialog):
    def __init__(self, folder: str, parent=None) -> None:
        super().__init__(parent)
        self.folder = folder
        self.setWindowTitle(f"按规则整理 — {os.path.basename(folder) or folder}")
        self.resize(760, 520)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        top = QHBoxLayout()
        self.info = QLabel("勾选要启用的规则；执行时把匹配文件移动到对应子文件夹", self)
        self.info.setObjectName("Hint")
        top.addWidget(self.info, 1)
        add_btn = QPushButton("添加规则", self)
        add_btn.clicked.connect(self._add_rule)
        top.addWidget(add_btn)
        layout.addLayout(top)

        self.table = QTableWidget(0, 4, self)
        self.table.setHorizontalHeaderLabels(["启用", "规则名", "扩展名", "目标文件夹"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.table, 1)

        self.preview = QLabel("", self)
        layout.addWidget(self.preview)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("执行整理")
        buttons.accepted.connect(self.execute)
        buttons.rejected.connect(self.reject)
        self.preview_btn = buttons.addButton("预览", QDialogButtonBox.ButtonRole.ActionRole)
        self.preview_btn.clicked.connect(self.refresh_preview)
        layout.addWidget(buttons)

        for name, exts, target in DEFAULT_RULES:
            self._append_row(name, exts, target)
        self.refresh_preview()

    # ------------------------------------------------------------------ 表格
    def _append_row(self, name: str, exts: str, target: str) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        enable = QTableWidgetItem()
        enable.setCheckState(Qt.CheckState.Checked)
        self.table.setItem(row, 0, enable)
        self.table.setItem(row, 1, QTableWidgetItem(name))
        self.table.setItem(row, 2, QTableWidgetItem(exts))
        self.table.setItem(row, 3, QTableWidgetItem(target))

    def _add_rule(self) -> None:
        self._append_row(f"规则 {self.table.rowCount() + 1}", "", "其它")

    def rules(self) -> list[tuple[set[str], str]]:
        result = []
        for row in range(self.table.rowCount()):
            if self.table.item(row, 0).checkState() != Qt.CheckState.Checked:
                continue
            exts = {
                ("." + token.strip().lstrip(".").lower())
                for token in (self.table.item(row, 2).text() or "").replace(",", " ").split()
                if token.strip()
            }
            target = (self.table.item(row, 3).text() or "").strip()
            if exts and target:
                result.append((exts, target))
        return result

    # ------------------------------------------------------------------ 预览/执行
    def plan(self) -> list[tuple[str, str]]:
        """[(源文件, 目标目录)]"""
        rules = self.rules()
        moves: list[tuple[str, str]] = []
        try:
            names = os.listdir(self.folder)
        except OSError:
            return moves
        for name in names:
            path = os.path.join(self.folder, name)
            if not os.path.isfile(path):
                continue
            ext = os.path.splitext(name)[1].lower()
            for exts, target in rules:
                if ext in exts:
                    moves.append((path, os.path.join(self.folder, target)))
                    break
        return moves

    def refresh_preview(self) -> None:
        moves = self.plan()
        if not moves:
            self.preview.setText("没有匹配的文件")
            return
        counts: dict[str, int] = {}
        for _src, target in moves:
            counts[os.path.basename(target)] = counts.get(os.path.basename(target), 0) + 1
        detail = " · ".join(f"{name} {count}" for name, count in counts.items())
        self.preview.setText(f"将移动 {len(moves)} 个文件：{detail}")

    def execute(self) -> None:
        moves = self.plan()
        if not moves:
            self.accept()
            return
        done = 0
        errors = 0
        for source, target_dir in moves:
            try:
                os.makedirs(target_dir, exist_ok=True)
                destination = os.path.join(target_dir, os.path.basename(source))
                index = 1
                while os.path.exists(destination):
                    stem, ext = os.path.splitext(os.path.basename(source))
                    destination = os.path.join(target_dir, f"{stem} ({index}){ext}")
                    index += 1
                shutil.move(source, destination)
                done += 1
            except OSError:
                errors += 1
        self.info.setText(f"已移动 {done} 个文件" + (f"，{errors} 个失败" if errors else ""))
        self.accept()
