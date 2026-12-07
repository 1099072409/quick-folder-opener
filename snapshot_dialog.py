"""目录快照时间线窗口。

左边是这个目录历次快照，右边是「选中的快照 vs 现在」的差异。
双击差异行可以直接跳到那个文件（如果它还在）。
"""

from __future__ import annotations

import os

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

import snapshot
from fileops import format_size


class _Take(QThread):
    done = Signal(object, str)

    def __init__(self, path: str, parent=None) -> None:
        super().__init__(parent)
        self.path = path

    def run(self) -> None:  # noqa: D102
        record, target = snapshot.take(self.path)
        self.done.emit(record, target)


class SnapshotDialog(QDialog):
    def __init__(self, path: str, window: QWidget | None = None) -> None:
        super().__init__(window)
        self.window_ref = window
        self.path = os.path.normpath(path)
        self._worker: _Take | None = None
        self._rows: list[tuple[str, str]] = []

        self.setWindowTitle(f"目录时间线 — {os.path.basename(self.path) or self.path}")
        self.resize(900, 560)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        head = QLabel(f"目录：{self.path}", self)
        head.setObjectName("Hint")
        head.setWordWrap(True)
        layout.addWidget(head)

        body = QHBoxLayout()
        body.setSpacing(10)

        left = QVBoxLayout()
        left.setSpacing(6)
        self.table = QTableWidget(0, 3, self)
        self.table.setHorizontalHeaderLabels(["拍摄时间", "文件数", "总大小"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemSelectionChanged.connect(self._on_pick)
        left.addWidget(self.table, 1)

        self.auto_check = QCheckBox("每小时自动拍一次快照", self)
        self.auto_check.setToolTip("只对这个目录生效；程序开着的时候每小时一次")
        self.auto_check.toggled.connect(self._toggle_auto)
        left.addWidget(self.auto_check)
        body.addLayout(left, 1)

        right = QVBoxLayout()
        right.setSpacing(6)
        self.diff_title = QLabel("选一个快照，看它和现在的差别", self)
        self.diff_title.setObjectName("Hint")
        right.addWidget(self.diff_title)
        self.diff_table = QTableWidget(0, 2, self)
        self.diff_table.setHorizontalHeaderLabels(["变化", "相对路径"])
        self.diff_table.verticalHeader().setVisible(False)
        self.diff_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.diff_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.diff_table.setWordWrap(False)
        dheader = self.diff_table.horizontalHeader()
        dheader.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        dheader.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.diff_table.cellDoubleClicked.connect(self._reveal_row)
        right.addWidget(self.diff_table, 1)
        body.addLayout(right, 1)
        layout.addLayout(body, 1)

        foot = QHBoxLayout()
        note = QLabel("快照只记清单（路径/大小/时间），不存文件内容；要还原内容用「备份与恢复」。", self)
        note.setObjectName("TileStatus")
        foot.addWidget(note, 1)
        self.take_btn = QPushButton("立即拍快照", self)
        self.take_btn.clicked.connect(self._take_now)
        foot.addWidget(self.take_btn)
        self.only_btn = QPushButton("在卡片里只显示这些", self)
        self.only_btn.setToolTip("把当前差异项筛到卡片里，右键「清除筛选」恢复")
        self.only_btn.setEnabled(False)
        self.only_btn.clicked.connect(self._show_only)
        foot.addWidget(self.only_btn)
        self.del_btn = QPushButton("删除此快照", self)
        self.del_btn.clicked.connect(self._delete_current)
        foot.addWidget(self.del_btn)
        close_btn = QPushButton("关闭", self)
        close_btn.clicked.connect(self.accept)
        foot.addWidget(close_btn)
        layout.addLayout(foot)

        self._reload()

    # ------------------------------------------------------------------
    def _reload(self, select_file: str = "") -> None:
        rows = snapshot.list_snapshots(self.path)
        self.table.setRowCount(0)
        self._snapshots = rows
        for record in rows:
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setItem(row, 0, QTableWidgetItem(snapshot.time_text(record["time"])))
            self.table.setItem(row, 1, QTableWidgetItem(str(record["count"])))
            self.table.setItem(row, 2, QTableWidgetItem(format_size(record["size"])))
            self.table.item(row, 0).setData(Qt.ItemDataRole.UserRole, record["file"])
        self.diff_table.setRowCount(0)
        self._rows.clear()
        if rows:
            target = 0
            if select_file:
                for index, record in enumerate(rows):
                    if record["file"] == select_file:
                        target = index
                        break
            # 先把提示写好再选中：selectRow 会触发 _on_pick 去算差异并改写标题，
            # 反过来写就会把算出来的结果覆盖掉
            self.diff_title.setText("已选快照与「现在」对比：")
            self.table.selectRow(target)
        else:
            self.diff_title.setText("还没有快照，点右下「立即拍快照」")
        self._refresh_auto()

    def _current(self) -> dict | None:
        row = self.table.currentRow()
        if 0 <= row < len(getattr(self, "_snapshots", [])):
            return self._snapshots[row]
        return None

    def _on_pick(self) -> None:
        record = self._current()
        if record is None:
            return
        base = snapshot.load(record["file"])
        if base is None:
            return
        current = snapshot.scan(self.path)
        result = snapshot.diff(base, current)
        self._last_diff = result
        self._fill_diff(result)
        self.only_btn.setEnabled(bool(result["added"] or result["changed"]))
        self.diff_title.setText(
            f"{snapshot.time_text(record['time'])} → 现在："
            f"新增 {len(result['added'])} · 消失 {len(result['removed'])} · 变化 {len(result['changed'])}"
        )

    def _fill_diff(self, result: dict) -> None:
        self.diff_table.setRowCount(0)
        self._rows.clear()
        for label, key in (("新增", "added"), ("消失", "removed"), ("变化", "changed")):
            for rel in result[key]:
                row = self.diff_table.rowCount()
                self.diff_table.insertRow(row)
                self.diff_table.setItem(row, 0, QTableWidgetItem(label))
                self.diff_table.setItem(row, 1, QTableWidgetItem(rel))
                self._rows.append((label, rel))

    def _show_only(self) -> None:
        """把差异项筛进卡片：新增 + 变化（消失的项已经不在了，没法显示）。"""
        result = getattr(self, "_last_diff", None) or {}
        paths = [
            os.path.join(self.path, *rel.split("/"))
            for rel in list(result.get("added") or []) + list(result.get("changed") or [])
        ]
        if not paths:
            return
        window = self.window_ref
        opener = getattr(window, "show_only_paths", None)
        if callable(opener):
            opener(paths, self.path)
            self.accept()

    def _reveal_row(self, row: int, _column: int) -> None:
        if not (0 <= row < len(self._rows)):
            return
        _label, rel = self._rows[row]
        full = os.path.join(self.path, *rel.split("/"))
        if not os.path.exists(full):
            QMessageBox.information(self, "已经不在了", "这个文件现在不存在，只能在快照里看到记录。")
            return
        window = self.window_ref
        opener = getattr(window, "reveal_in_tile", None)
        if callable(opener):
            opener(full)
            self.accept()

    # ------------------------------------------------------------------
    def _take_now(self) -> None:
        if self._worker is not None:
            return
        self.take_btn.setEnabled(False)
        self.take_btn.setText("正在扫描…")
        self._worker = _Take(self.path, self)
        self._worker.done.connect(self._on_taken)
        self._worker.start()

    def _on_taken(self, record, target: str) -> None:
        self._worker = None
        self.take_btn.setEnabled(True)
        self.take_btn.setText("立即拍快照")
        if record is None:
            QMessageBox.warning(self, "没拍成", "这个目录现在读不了。")
            return
        self._reload(select_file=target)

    def _delete_current(self) -> None:
        record = self._current()
        if record is None:
            return
        answer = QMessageBox.question(
            self, "删除快照", f"删除 {snapshot.time_text(record['time'])} 这一份快照？"
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        snapshot.delete(record["file"])
        self._reload()

    # ------------------------------------------------------------------
    def _auto_paths(self) -> list[str]:
        state = getattr(self.window_ref, "_state", None)
        if not isinstance(state, dict):
            return []
        return list(state.get("snapshot_auto") or [])

    def _refresh_auto(self) -> None:
        current = os.path.normcase(self.path)
        enabled = any(os.path.normcase(p) == current for p in self._auto_paths())
        self.auto_check.blockSignals(True)
        self.auto_check.setChecked(enabled)
        self.auto_check.blockSignals(False)

    def _toggle_auto(self, checked: bool) -> None:
        state = getattr(self.window_ref, "_state", None)
        if not isinstance(state, dict):
            return
        paths = [
            p for p in self._auto_paths() if os.path.normcase(p) != os.path.normcase(self.path)
        ]
        if checked:
            paths.append(self.path)
        state["snapshot_auto"] = paths
        refresher = getattr(self.window_ref, "_refresh_snapshot_timer", None)
        if callable(refresher):
            refresher()
        QApplication.processEvents()
