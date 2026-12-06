"""递归搜索：在当前文件夹下（含子目录）按名称查找，结果可跳转。

用后台线程遍历，边找边回传，避免大目录卡界面；结果数量与扫描量都有上限。
"""

from __future__ import annotations

import os
import time

from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

MAX_RESULTS = 5000
MAX_SCAN = 200_000


class _ScanWorker(QObject):
    batch = Signal(list)
    finished = Signal(int, bool)  # (扫描条目数, 是否被上限截断)

    def __init__(self, root: str, keyword: str) -> None:
        super().__init__()
        self.root = root
        self.keyword = keyword.lower()
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def run(self) -> None:
        matches: list[tuple[str, str, int, float, bool]] = []
        scanned = 0
        truncated = False
        try:
            for current, dirs, files in os.walk(self.root):
                if self._stop:
                    break
                dirs[:] = [d for d in dirs if not d.startswith(".")]
                for name in dirs + files:
                    if self._stop:
                        break
                    scanned += 1
                    if scanned > MAX_SCAN:
                        truncated = True
                        break
                    if self.keyword not in name.lower():
                        continue
                    full = os.path.join(current, name)
                    try:
                        stat = os.stat(full)
                        size = stat.st_size
                        mtime = stat.st_mtime
                    except OSError:
                        size, mtime = 0, 0.0
                    is_dir = os.path.isdir(full)
                    matches.append((name, current, size, mtime, is_dir))
                    if len(matches) >= MAX_RESULTS:
                        truncated = True
                        break
                    if len(matches) % 50 == 0:
                        self.batch.emit(list(matches[-50:]))
                if truncated or self._stop:
                    break
                if len(matches) % 50:
                    pass
        finally:
            rest = matches[-(len(matches) % 50) :] if matches else []
            if rest:
                self.batch.emit(rest)
            self.finished.emit(scanned, truncated)


class SearchDialog(QDialog):
    """搜索窗口：输入即搜，双击结果跳到所在目录。"""

    def __init__(self, tile, parent=None) -> None:
        super().__init__(parent)
        self.tile = tile
        self.root = tile.current_path
        self._thread: QThread | None = None
        self._worker: _ScanWorker | None = None
        self._rows: list[tuple[str, str, bool]] = []
        self._started_at = 0.0

        self.setWindowTitle("搜索文件夹")
        self.resize(880, 560)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(8)
        self.input = QLineEdit(self)
        self.input.setPlaceholderText("输入文件名关键字（含子目录，回车开始）…")
        self.input.setClearButtonEnabled(True)
        self.input.returnPressed.connect(self.start_search)
        self.input.textChanged.connect(self._on_text_changed)
        top.addWidget(self.input, 1)
        layout.addLayout(top)

        self.info = QLabel("范围：" + self.root, self)
        self.info.setObjectName("Hint")
        layout.addWidget(self.info)

        self.table = QTableWidget(0, 4, self)
        self.table.setHorizontalHeaderLabels(["名称", "所在目录", "大小", "修改时间"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.cellDoubleClicked.connect(lambda *_: self.open_selected())
        layout.addWidget(self.table, 1)

        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(280)
        self.timer.timeout.connect(self.start_search)

    # ------------------------------------------------------------------ 搜索
    def _on_text_changed(self, _text: str) -> None:
        self.timer.start()

    def start_search(self) -> None:
        keyword = self.input.text().strip()
        self.stop_scan()
        self.table.setRowCount(0)
        self._rows.clear()
        if not keyword:
            self.info.setText("范围：" + self.root)
            return
        self._started_at = time.time()
        self.info.setText(f"搜索中…　范围：{self.root}")

        self._thread = QThread(self)
        self._worker = _ScanWorker(self.root, keyword)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.batch.connect(self._append)
        self._worker.finished.connect(self._done)
        self._thread.start()

    def stop_scan(self) -> None:
        if self._worker is not None:
            self._worker.stop()
        if self._thread is not None:
            self._thread.quit()
            self._thread.wait(1500)
        self._thread = None
        self._worker = None

    def _append(self, rows: list) -> None:
        start = self.table.rowCount()
        self.table.setRowCount(start + len(rows))
        for offset, (name, folder, size, mtime, is_dir) in enumerate(rows):
            row = start + offset
            item = QTableWidgetItem(("📁 " if is_dir else "") + name)
            item.setData(Qt.ItemDataRole.UserRole, os.path.join(folder, name))
            self.table.setItem(row, 0, item)
            self.table.setItem(row, 1, QTableWidgetItem(folder))
            self.table.setItem(
                row, 2, QTableWidgetItem("" if is_dir else _human_size(size))
            )
            self.table.setItem(
                row,
                3,
                QTableWidgetItem(
                    time.strftime("%Y-%m-%d %H:%M", time.localtime(mtime)) if mtime else ""
                ),
            )
            self._rows.append((name, folder, is_dir))

    def _done(self, scanned: int, truncated: bool) -> None:
        elapsed = time.time() - self._started_at
        found = self.table.rowCount()
        tail = "（已达上限，结果被截断）" if truncated else ""
        self.info.setText(
            f"找到 {found} 项 · 扫描 {scanned} 个条目 · 用时 {elapsed:.1f}s{tail}"
        )

    # ------------------------------------------------------------------ 跳转
    def open_selected(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            return
        item = self.table.item(row, 0)
        path = item.data(Qt.ItemDataRole.UserRole) if item else ""
        if not path:
            return
        folder = path if os.path.isdir(path) else os.path.dirname(path)
        self.tile.navigate(folder)
        if not os.path.isdir(path):
            QTimer.singleShot(260, lambda: self.tile.select_paths([path]))
        self.close()

    def closeEvent(self, event) -> None:  # noqa: N802
        self.stop_scan()
        super().closeEvent(event)


def _human_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"
