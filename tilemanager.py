"""卡片批量管理：一次刷新 / 上锁 / 加书签 / 关闭好几张卡。

平铺布局下卡片一多，逐个点右上角很烦。这里把当前组的卡片列成一张表，
勾选后统一操作。范围限定在**当前组**——跨组关闭会牵动标签页状态，不值得。
"""

from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)


class TileManagerDialog(QDialog):
    def __init__(self, window: QWidget | None = None) -> None:
        super().__init__(window)
        self.window_ref = window
        self.setWindowTitle("卡片批量管理")
        self.resize(760, 460)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        self.info = QLabel("", self)
        self.info.setObjectName("Hint")
        self.info.setWordWrap(True)
        layout.addWidget(self.info)

        self.table = QTableWidget(0, 4, self)
        self.table.setHorizontalHeaderLabels(["卡片", "路径", "视图", "状态"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.table, 1)

        row = QHBoxLayout()
        for label, slot in (
            ("全选", lambda: self._check_all(True)),
            ("全不选", lambda: self._check_all(False)),
        ):
            button = QPushButton(label, self)
            button.clicked.connect(slot)
            row.addWidget(button)
        row.addStretch(1)
        layout.addLayout(row)

        row2 = QHBoxLayout()
        for label, slot in (
            ("刷新", self._refresh),
            ("上锁", lambda: self._lock(True)),
            ("解锁", lambda: self._lock(False)),
            ("加书签", self._bookmark),
            ("关闭", self._close),
        ):
            button = QPushButton(label, self)
            button.clicked.connect(slot)
            row2.addWidget(button)
        row2.addStretch(1)
        close_btn = QPushButton("完成", self)
        close_btn.clicked.connect(self.accept)
        row2.addWidget(close_btn)
        layout.addLayout(row2)

        self._reload()

    # ------------------------------------------------------------------
    def _tiles(self) -> list:
        window = self.window_ref
        return list(getattr(window, "tiles", []) or [])

    def _reload(self) -> None:
        tiles = self._tiles()
        self.table.setRowCount(0)
        for tile in tiles:
            row = self.table.rowCount()
            self.table.insertRow(row)
            check = QTableWidgetItem(os.path.basename(tile.root_path.rstrip("\\/")) or tile.root_path)
            check.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            check.setCheckState(Qt.CheckState.Unchecked)
            check.setData(Qt.ItemDataRole.UserRole, id(tile))
            self.table.setItem(row, 0, check)
            self.table.setItem(row, 1, QTableWidgetItem(tile.current_path))
            self.table.setItem(row, 2, QTableWidgetItem(tile.view_mode))
            state = []
            if getattr(tile, "locked", False):
                state.append("已上锁")
            archive = getattr(tile, "archive_view", None)
            if archive is not None and getattr(archive, "_path", ""):
                state.append("压缩包内")
            self.table.setItem(row, 3, QTableWidgetItem(" / ".join(state) or "正常"))
        self.info.setText(f"当前组共 {len(tiles)} 张卡片（只管理当前组）")

    def _check_all(self, checked: bool) -> None:
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is not None:
                item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)

    def _selected(self) -> list:
        wanted = set()
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is not None and item.checkState() == Qt.CheckState.Checked:
                wanted.add(item.data(Qt.ItemDataRole.UserRole))
        return [tile for tile in self._tiles() if id(tile) in wanted]

    # ------------------------------------------------------------------
    def _refresh(self) -> None:
        for tile in self._selected():
            tile.refresh()
        self._reload()

    def _lock(self, locked: bool) -> None:
        for tile in self._selected():
            tile.set_locked(locked)
        self._reload()

    def _bookmark(self) -> None:
        window = self.window_ref
        favorites = getattr(window, "favorites", None)
        if not isinstance(favorites, list):
            return
        added = 0
        for tile in self._selected():
            path = tile.current_path
            if path not in favorites:
                favorites.append(path)
                added += 1
        refresh = getattr(window, "_refresh_bookmarks", None)
        if callable(refresh):
            refresh()
        save = getattr(window, "_schedule_save", None)
        if callable(save):
            save()
        self.info.setText(f"已加 {added} 个书签（当前组共 {len(self._tiles())} 张卡片）")

    def _close(self) -> None:
        window = self.window_ref
        remover = getattr(window, "remove_tile", None)
        if not callable(remover):
            return
        tiles = self._selected()
        for tile in tiles:
            remover(tile)
        self._reload()
        self.info.setText(f"已关闭 {len(tiles)} 张卡片")
