"""标签视图：把所有打过色标/星标的文件聚到一个窗口里看。"""

from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QLabel,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

import tagging


class TagViewDialog(QDialog):
    def __init__(self, window, parent=None) -> None:
        super().__init__(parent or window)
        self.window = window
        self.setWindowTitle("标签视图")
        self.resize(820, 560)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        self.info = QLabel("", self)
        self.info.setObjectName("Hint")
        layout.addWidget(self.info)

        self.tree = QTreeWidget(self)
        self.tree.setHeaderLabels(["文件", "所在目录"])
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tree.itemDoubleClicked.connect(self._open_item)
        layout.addWidget(self.tree, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.rejected.connect(self.reject)
        self.refresh_btn = buttons.addButton("刷新", QDialogButtonBox.ButtonRole.ActionRole)
        self.refresh_btn.clicked.connect(self.reload)
        self.clear_btn = buttons.addButton("清除选中标记", QDialogButtonBox.ButtonRole.DestructiveRole)
        self.clear_btn.clicked.connect(self.clear_selected)
        layout.addWidget(buttons)

        self.reload()

    # ------------------------------------------------------------------ 数据
    def reload(self) -> None:
        self.tree.clear()
        tags = getattr(self.window, "tags", {}) or {}
        buckets: dict[str, list[str]] = {}
        missing = 0
        for key, spec in tags.items():
            if not os.path.exists(key):
                missing += 1
                continue
            color = spec.get("c")
            label = "★ 星标" if spec.get("s") else None
            name = next((n for n, v in tagging.TAG_COLORS if v == color), None)
            bucket = label or (f"{name}色" if name else "未分类")
            buckets.setdefault(bucket, []).append(key)

        order = ["★ 星标"] + [f"{n}色" for n, _v in tagging.TAG_COLORS] + ["未分类"]
        total = 0
        for bucket in order:
            paths = buckets.get(bucket)
            if not paths:
                continue
            root = QTreeWidgetItem(self.tree)
            root.setText(0, f"{bucket}（{len(paths)}）")
            root.setFirstColumnSpanned(True)
            for path in sorted(paths):
                child = QTreeWidgetItem(root)
                child.setText(0, os.path.basename(path))
                child.setText(1, os.path.dirname(path))
                child.setData(0, Qt.ItemDataRole.UserRole, path)
                total += 1
            root.setExpanded(True)

        tail = f"，{missing} 项已不存在" if missing else ""
        self.info.setText(f"共 {total} 个带标记的项目{tail}" if total else "还没有任何标记（右键 → 标记）")

    # ------------------------------------------------------------------ 操作
    def _open_item(self, item: QTreeWidgetItem, _column: int) -> None:
        path = item.data(0, Qt.ItemDataRole.UserRole)
        if not path:
            return
        tile = self.window._active_tile()
        if tile is None:
            return
        folder = path if os.path.isdir(path) else os.path.dirname(path)
        tile.navigate(folder)
        if not os.path.isdir(path):
            tile.select_paths([path])
        self.window.raise_()

    def clear_selected(self) -> None:
        paths = []
        for item in self.tree.selectedItems():
            path = item.data(0, Qt.ItemDataRole.UserRole)
            if path:
                paths.append(path)
        if not paths:
            self.info.setText("先在列表里选中要清除的项")
            return
        self.window.set_tag(paths, color="", star=False)
        self.reload()
