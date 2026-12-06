"""重复文件查找：先按大小分组，再对候选做哈希比对。"""

from __future__ import annotations

import hashlib
import os

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from fileops import format_size

CHUNK = 1 << 20


def _hash_file(path: str) -> str:
    digest = hashlib.md5()
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(CHUNK)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


class _ScanWorker(QThread):
    progress = Signal(str)
    done = Signal(list)  # [[(path, size), ...], ...]

    def __init__(self, roots: list[str], parent=None) -> None:
        super().__init__(parent)
        self.roots = roots
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def run(self) -> None:  # noqa: D102
        by_size: dict[int, list[str]] = {}
        scanned = 0
        for root in self.roots:
            for current, _dirs, files in os.walk(root):
                if self._stop:
                    return
                for name in files:
                    if self._stop:
                        return
                    path = os.path.join(current, name)
                    try:
                        size = os.path.getsize(path)
                    except OSError:
                        continue
                    if size <= 0:
                        continue
                    by_size.setdefault(size, []).append(path)
                    scanned += 1
                    if scanned % 200 == 0:
                        self.progress.emit(f"已扫描 {scanned} 个文件…")

        groups: list[list[tuple[str, int]]] = []
        for size, paths in by_size.items():
            if len(paths) < 2:
                continue
            by_hash: dict[str, list[str]] = {}
            for path in paths:
                if self._stop:
                    return
                try:
                    digest = _hash_file(path)
                except OSError:
                    continue
                by_hash.setdefault(digest, []).append(path)
            for same in by_hash.values():
                if len(same) > 1:
                    groups.append([(p, size) for p in same])

        groups.sort(key=lambda group: -group[0][1] * len(group))
        self.progress.emit(f"完成：扫描 {scanned} 个文件")
        self.done.emit(groups)


class DupesDialog(QDialog):
    def __init__(self, tiles: list, parent=None) -> None:
        super().__init__(parent)
        self.tiles = [tile for tile in tiles if tile is not None]
        self.worker: _ScanWorker | None = None
        self.groups: list[list[tuple[str, int]]] = []
        self.setWindowTitle("查找重复文件")
        self.resize(900, 620)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        top = QHBoxLayout()
        self.scope = QComboBox(self)
        self.scope.addItems(["当前卡片（递归）", "所有卡片（递归）"])
        top.addWidget(QLabel("范围", self))
        top.addWidget(self.scope)
        self.scan_btn = QPushButton("开始查找", self)
        self.scan_btn.clicked.connect(self.start_scan)
        top.addWidget(self.scan_btn)
        top.addStretch(1)
        self.info = QLabel("", self)
        self.info.setObjectName("Hint")
        top.addWidget(self.info)
        layout.addLayout(top)

        self.tree = QTreeWidget(self)
        self.tree.setHeaderLabels(["文件", "大小", "完整路径"])
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.header().setStretchLastSection(True)
        self.tree.setColumnWidth(0, 300)
        layout.addWidget(self.tree, 1)

        bottom = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        bottom.rejected.connect(self.reject)
        bottom.accepted.connect(self.reject)
        self.delete_btn = bottom.addButton(
            "删除选中的副本（回收站）", QDialogButtonBox.ButtonRole.DestructiveRole
        )
        self.delete_btn.clicked.connect(self.delete_selected)
        layout.addWidget(bottom)

    # ------------------------------------------------------------------ 扫描
    def start_scan(self) -> None:
        if self.worker is not None and self.worker.isRunning():
            return
        roots = []
        if self.scope.currentIndex() == 0:
            roots = [self.tiles[0].current_path] if self.tiles else []
        else:
            seen = set()
            for tile in self.tiles:
                path = tile.current_path
                if os.path.normcase(path) not in seen:
                    seen.add(os.path.normcase(path))
                    roots.append(path)
        if not roots:
            self.info.setText("没有可扫描的文件夹")
            return

        self.tree.clear()
        self.groups = []
        self.info.setText("扫描中…")
        self.scan_btn.setEnabled(False)
        self.worker = _ScanWorker(roots, self)
        self.worker.progress.connect(self.info.setText)
        self.worker.done.connect(self._on_done)
        self.worker.start()

    def _on_done(self, groups: list) -> None:
        self.scan_btn.setEnabled(True)
        self.groups = groups
        self.tree.clear()
        total_waste = 0
        for index, group in enumerate(groups, 1):
            size = group[0][1]
            total_waste += size * (len(group) - 1)
            root = QTreeWidgetItem(self.tree)
            root.setText(0, f"第 {index} 组 · {len(group)} 个相同文件")
            root.setText(1, format_size(size))
            root.setText(2, "")
            root.setFirstColumnSpanned(False)
            for position, (path, _size) in enumerate(group):
                child = QTreeWidgetItem(root)
                child.setText(0, os.path.basename(path) + ("（保留）" if position == 0 else ""))
                child.setText(1, format_size(size))
                child.setText(2, path)
                child.setData(0, Qt.ItemDataRole.UserRole, path)
                if position == 0:
                    child.setFlags(child.flags() & ~Qt.ItemFlag.ItemIsUserCheckable)
            root.setExpanded(index <= 5)
        self.tree.expandAll() if len(groups) <= 5 else None
        self.info.setText(
            f"找到 {len(groups)} 组重复，可省 {format_size(total_waste)}"
            if groups
            else "没有发现重复文件"
        )

    # ------------------------------------------------------------------ 删除
    def delete_selected(self) -> None:
        paths = []
        for item in self.tree.selectedItems():
            path = item.data(0, Qt.ItemDataRole.UserRole)
            if path:
                paths.append(path)
        if not paths:
            self.info.setText("先在列表里选中要删除的副本")
            return
        from PySide6.QtWidgets import QMessageBox

        confirm = QMessageBox.question(
            self,
            "删除副本",
            f"把选中的 {len(paths)} 个文件移至回收站？\n每组里标「保留」的那个不会被删。",
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return
        try:
            from send2trash import send2trash

            for path in paths:
                send2trash(path)
        except Exception as exc:  # noqa: BLE001
            self.info.setText(f"删除失败：{exc}")
            return
        self.info.setText(f"已删除 {len(paths)} 个副本，点「开始查找」可重新扫描")
        for item in self.tree.selectedItems():
            parent = item.parent()
            if parent is not None:
                parent.removeChild(item)

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.worker is not None:
            self.worker.stop()
            self.worker.wait(1200)
        super().closeEvent(event)
