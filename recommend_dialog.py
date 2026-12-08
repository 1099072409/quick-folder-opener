"""文件夹组合推荐：常打开 + 和当前这几个常一起开的。

数据来自 `usage.py`（`userdata/usage.json`），不动窗口配置。
两个动作：把选中的加到当前组，或者直接把推荐存成常用组合。
"""

from __future__ import annotations

import os
import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)

import usage


def _ago(stamp: float) -> str:
    if not stamp:
        return "还没记过"
    delta = time.time() - stamp
    if delta < 3600:
        return f"{max(1, int(delta // 60))} 分钟前"
    if delta < 86400:
        return f"{int(delta // 3600)} 小时前"
    return f"{int(delta // 86400)} 天前"


def _short(path: str) -> str:
    """只留最后两级，路径太长会把条目撑成三行。"""
    parts = [part for part in path.rstrip("\\/").split("\\") if part]
    if len(parts) <= 2:
        return path
    return "…\\" + "\\".join(parts[-2:])


def _label(row: dict) -> str:
    name = os.path.basename(row["path"].rstrip("\\/")) or row["path"]
    return f"{name}　·　{row['count']} 次 · {_ago(row['last'])}\n{_short(row['path'])}"


class RecommendDialog(QDialog):
    def __init__(self, window, current: list[str], parent=None) -> None:
        super().__init__(parent or window)
        self.window_ref = window
        self.current = [p for p in current if p]
        self.setWindowTitle("文件夹组合推荐")
        self.resize(760, 620)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        tip = QLabel(
            "「常打开」按次数和最近使用排序；「推荐」是和当前这组常一起开的文件夹。"
            f"（{usage.summary()}）",
            self,
        )
        tip.setObjectName("Hint")
        tip.setWordWrap(True)
        layout.addWidget(tip)

        layout.addWidget(QLabel("常打开的文件夹", self))
        self.top_list = QListWidget(self)
        self.top_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.top_list.setWordWrap(True)
        layout.addWidget(self.top_list, 1)

        layout.addWidget(QLabel("推荐（和当前这组一起用得多）", self))
        self.suggest_list = QListWidget(self)
        self.suggest_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.suggest_list.setWordWrap(True)
        layout.addWidget(self.suggest_list, 1)

        foot = QHBoxLayout()
        self.refresh_btn = QPushButton("换一组推荐", self)
        self.refresh_btn.setToolTip("按共现关系重新凑一组，不限于当前打开的这几个")
        self.refresh_btn.clicked.connect(self.fill_auto_group)
        self.add_btn = QPushButton("加入当前组", self)
        self.add_btn.clicked.connect(self.add_to_current)
        self.group_btn = QPushButton("存为常用组合…", self)
        self.group_btn.clicked.connect(self.save_as_group)
        self.close_btn = QPushButton("关闭", self)
        self.close_btn.clicked.connect(self.reject)
        foot.addWidget(self.refresh_btn)
        foot.addStretch(1)
        foot.addWidget(self.add_btn)
        foot.addWidget(self.group_btn)
        foot.addWidget(self.close_btn)
        layout.addLayout(foot)

        self.fill()

    # ------------------------------------------------------------------ 填表
    def fill(self) -> None:
        self.top_list.clear()
        for row in usage.top(limit=12):
            item = QListWidgetItem(_label(row))
            item.setData(Qt.ItemDataRole.UserRole, row["path"])
            item.setToolTip(row["path"])
            self.top_list.addItem(item)

        self.suggest_list.clear()
        rows = usage.suggest(self.current, limit=6)
        if not rows:
            rows = usage.auto_group(4)
            if rows:
                self.suggest_list.addItem(
                    QListWidgetItem("（没有共现记录，先按最常用的凑一组）")
                )
                self.suggest_list.item(0).setFlags(Qt.ItemFlag.NoItemFlags)
        for row in rows:
            item = QListWidgetItem(_label(row))
            item.setData(Qt.ItemDataRole.UserRole, row["path"])
            item.setToolTip(row["path"])
            self.suggest_list.addItem(item)

    def fill_auto_group(self) -> None:
        self.suggest_list.clear()
        rows = usage.auto_group(4)
        if not rows:
            self.suggest_list.addItem(QListWidgetItem("还没有足够的记录，先用几天再来看看"))
            return
        for row in rows:
            item = QListWidgetItem(_label(row))
            item.setData(Qt.ItemDataRole.UserRole, row["path"])
            item.setToolTip(row["path"])
            self.suggest_list.addItem(item)

    # ------------------------------------------------------------------ 动作
    def _selected(self, widget: QListWidget) -> list[str]:
        return [
            item.data(Qt.ItemDataRole.UserRole)
            for item in widget.selectedItems()
            if item.data(Qt.ItemDataRole.UserRole)
        ]

    def add_to_current(self) -> None:
        paths = self._selected(self.top_list) + self._selected(self.suggest_list)
        if not paths:
            return
        window = self.window_ref
        added = 0
        for path in paths:
            if path in self.current:
                continue
            add = getattr(window, "add_folder", None)
            if callable(add):
                add(path, activate=False)
                added += 1
        if added:
            window.status.showMessage(f"已加入 {added} 个文件夹", 3000)
            self.current = list(self.current) + paths
            self.fill()

    def save_as_group(self) -> None:
        paths = self._selected(self.suggest_list) or [
            self.suggest_list.item(i).data(Qt.ItemDataRole.UserRole)
            for i in range(self.suggest_list.count())
            if self.suggest_list.item(i).data(Qt.ItemDataRole.UserRole)
        ]
        if not paths:
            return
        window = self.window_ref
        from groups import GroupEditorDialog

        dialog = GroupEditorDialog(window, "存为常用组合", "推荐组合", paths)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        window.groups.append(dialog.result_group())
        saver = getattr(window, "_schedule_save", None)
        if callable(saver):
            saver()
        window.status.showMessage(f"已存为「{window.groups[-1]['name']}」", 4000)
        self.accept()
