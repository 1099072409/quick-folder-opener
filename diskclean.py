"""磁盘清理两件套：大文件清单 + 空文件夹清理。

两者共用一次递归遍历的思路，但目的不同：
- 大文件：**别按目录看，按文件看**。treemap 告诉你哪个目录胖，这个告诉你
  具体是哪几个文件把盘吃满了。
- 空文件夹：项目收尾、解压残留、删完素材之后留下的一堆空壳。

扫描都放后台线程，边扫边回传；大目录不会把界面卡住。
"""

from __future__ import annotations

import os

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from fileops import format_size, move_to_trash

MAX_SCAN = 400_000


# ---------------------------------------------------------------- 扫描线程
class _Scanner(QThread):
    batch = Signal(list)
    finished_scan = Signal(int, bool)  # (扫描条目数, 是否被上限截断)

    def __init__(self, root: str, mode: str, min_bytes: int = 0, parent=None) -> None:
        super().__init__(parent)
        self.root = root
        self.mode = mode  # "big" | "empty"
        self.min_bytes = min_bytes
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def run(self) -> None:  # noqa: D102
        scanned = 0
        truncated = False
        if self.mode == "big":
            found: list[tuple[str, int, float]] = []
            for current, dirs, files in os.walk(self.root):
                if self._stop:
                    break
                dirs[:] = [d for d in dirs if not d.startswith(".")]
                for name in files:
                    scanned += 1
                    if scanned > MAX_SCAN:
                        truncated = True
                        break
                    path = os.path.join(current, name)
                    try:
                        stat = os.stat(path)
                    except OSError:
                        continue
                    if stat.st_size < self.min_bytes:
                        continue
                    found.append((path, stat.st_size, stat.st_mtime))
                    if len(found) % 40 == 0:
                        self.batch.emit(list(found[-40:]))
                if truncated or self._stop:
                    break
            rest = found[-(len(found) % 40):] if found else []
            if rest and not self._stop:
                self.batch.emit(rest)
            self.finished_scan.emit(scanned, truncated)
            return

        # 空目录：后序遍历，子目录先判，再判父目录
        empty: list[str] = []
        emptied: set[str] = set()
        for current, dirs, files in os.walk(self.root, topdown=False):
            if self._stop:
                break
            scanned += 1
            if scanned > MAX_SCAN:
                truncated = True
                break
            if current == self.root:
                continue
            try:
                entries = os.listdir(current)
            except OSError:
                continue
            # 只装着空子目录的目录，删掉子目录之后自己也就空了
            remaining = [e for e in entries if os.path.join(current, e) not in emptied]
            if not remaining:
                empty.append(current)
                emptied.add(current)
                self.batch.emit([current])
        self.finished_scan.emit(scanned, truncated)


# ---------------------------------------------------------------- 大文件
SIZE_CHOICES = (
    (100 * 1024 * 1024, "大于 100 MB"),
    (500 * 1024 * 1024, "大于 500 MB"),
    (1024 ** 3, "大于 1 GB"),
    (10 * 1024 * 1024, "大于 10 MB"),
)


class BigFileDialog(QDialog):
    def __init__(self, root: str, parent=None) -> None:
        super().__init__(parent)
        self.root = root
        self.rows: list[tuple[str, int, float]] = []
        self._thread: QThread | None = None
        self.setWindowTitle("大文件清单")
        self.resize(920, 600)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        top = QHBoxLayout()
        self.path_edit = QLineEdit(root, self)
        top.addWidget(self.path_edit, 1)
        self.size_box = QComboBox(self)
        for value, label in SIZE_CHOICES:
            self.size_box.addItem(label, value)
        self.size_box.currentIndexChanged.connect(self.start)
        top.addWidget(self.size_box)
        scan_btn = QPushButton("重新扫描", self)
        scan_btn.clicked.connect(self.start)
        top.addWidget(scan_btn)
        layout.addLayout(top)

        self.table = QTableWidget(0, 3, self)
        self.table.setHorizontalHeaderLabels(["文件", "大小", "所在目录"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(False)
        self.table.setSortingEnabled(True)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.doubleClicked.connect(self.reveal)
        layout.addWidget(self.table, 1)

        bottom = QHBoxLayout()
        self.status = QLabel("", self)
        self.status.setObjectName("TileStatus")
        bottom.addWidget(self.status, 1)
        reveal_btn = QPushButton("打开所在文件夹", self)
        reveal_btn.clicked.connect(self.reveal)
        bottom.addWidget(reveal_btn)
        trash_btn = QPushButton("删除到回收站", self)
        trash_btn.clicked.connect(self.trash)
        bottom.addWidget(trash_btn)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        box.rejected.connect(self.reject)
        bottom.addWidget(box)
        layout.addLayout(bottom)

        self.start()

    def start(self) -> None:
        self.stop()
        self.table.setRowCount(0)
        self.rows = []
        self.root = self.path_edit.text().strip()
        if not os.path.isdir(self.root):
            self.status.setText("路径不存在")
            return
        self.status.setText("扫描中…")
        thread = _Scanner(self.root, "big", self.size_box.currentData(), self)
        thread.batch.connect(self._on_batch)
        thread.finished_scan.connect(self._on_done)
        self._thread = thread
        thread.start()

    def stop(self) -> None:
        if self._thread is not None:
            try:
                self._thread.stop()
                self._thread.wait(1200)
            except RuntimeError:
                pass
            self._thread = None

    def _on_batch(self, items: list) -> None:
        self.table.setSortingEnabled(False)
        for path, size, mtime in items:
            self.rows.append((path, size, mtime))
            row = self.table.rowCount()
            self.table.insertRow(row)
            name = QTableWidgetItem(os.path.basename(path))
            name.setData(Qt.ItemDataRole.UserRole, path)
            size_item = QTableWidgetItem(format_size(size))
            size_item.setData(Qt.ItemDataRole.EditRole, size)  # 让排序按数字走
            size_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            folder = QTableWidgetItem(os.path.dirname(path))
            self.table.setItem(row, 0, name)
            self.table.setItem(row, 1, size_item)
            self.table.setItem(row, 2, folder)
        self.table.setSortingEnabled(True)
        self.status.setText(f"已找到 {len(self.rows)} 个，共 {format_size(sum(r[1] for r in self.rows))}")

    def _on_done(self, scanned: int, truncated: bool) -> None:
        total = sum(r[1] for r in self.rows)
        text = f"{len(self.rows)} 个文件　·　合计 {format_size(total)}　·　扫描 {scanned} 个文件"
        if truncated:
            text += "　·　已达扫描上限，结果可能不全"
        self.status.setText(text)
        self.table.sortItems(1, Qt.SortOrder.DescendingOrder)

    def _selected_paths(self) -> list[str]:
        paths = []
        for index in self.table.selectionModel().selectedRows(0):
            item = self.table.item(index.row(), 0)
            if item is not None:
                path = item.data(Qt.ItemDataRole.UserRole)
                if path:
                    paths.append(path)
        return paths

    def reveal(self, *_args) -> None:
        paths = self._selected_paths()
        if not paths:
            return
        target = os.path.dirname(paths[0])
        window = self.parent()
        opener = getattr(window, "add_folder", None)
        if opener:
            opener(target)
            self.accept()
        else:
            os.startfile(target)  # noqa: S606

    def trash(self) -> None:
        paths = self._selected_paths()
        if not paths:
            QMessageBox.information(self, "没有选中", "先选中要删的文件。")
            return
        answer = QMessageBox.question(
            self,
            "删除到回收站",
            f"把选中的 {len(paths)} 个文件移到回收站？\n合计 {format_size(sum(os.path.getsize(p) for p in paths if os.path.exists(p)))}",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            move_to_trash(paths)
        except OSError as exc:
            QMessageBox.warning(self, "删除失败", str(exc))
            return
        try:
            import audit

            audit.record("删除", paths, detail="大文件清理")
        except Exception:  # noqa: BLE001
            pass
        self.start()

    def closeEvent(self, event) -> None:  # noqa: N802
        self.stop()
        super().closeEvent(event)


# ---------------------------------------------------------------- 空文件夹
class EmptyDirDialog(QDialog):
    def __init__(self, root: str, parent=None) -> None:
        super().__init__(parent)
        self.root = root
        self.found: list[str] = []
        self._thread: QThread | None = None
        self.setWindowTitle("空文件夹清理")
        self.resize(760, 540)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        top = QHBoxLayout()
        top.addWidget(QLabel("扫描范围", self))
        self.path_edit = QLineEdit(root, self)
        top.addWidget(self.path_edit, 1)
        scan_btn = QPushButton("扫描", self)
        scan_btn.clicked.connect(self.start)
        top.addWidget(scan_btn)
        layout.addLayout(top)

        self.list = QTableWidget(0, 1, self)
        self.list.setHorizontalHeaderLabels(["空文件夹"])
        self.list.verticalHeader().setVisible(False)
        self.list.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.list.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.list, 1)

        bottom = QHBoxLayout()
        self.status = QLabel("", self)
        self.status.setObjectName("TileStatus")
        bottom.addWidget(self.status, 1)
        select_btn = QPushButton("全选", self)
        select_btn.clicked.connect(self.list.selectAll)
        bottom.addWidget(select_btn)
        del_btn = QPushButton("删除选中", self)
        del_btn.clicked.connect(self.delete_selected)
        bottom.addWidget(del_btn)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        box.rejected.connect(self.reject)
        bottom.addWidget(box)
        layout.addLayout(bottom)

        self.start()

    def start(self) -> None:
        if self._thread is not None:
            try:
                self._thread.stop()
                self._thread.wait(1200)
            except RuntimeError:
                pass
            self._thread = None
        self.found = []
        self.list.setRowCount(0)
        self.root = self.path_edit.text().strip()
        if not os.path.isdir(self.root):
            self.status.setText("路径不存在")
            return
        self.status.setText("扫描中…")
        thread = _Scanner(self.root, "empty", 0, self)
        thread.batch.connect(self._on_batch)
        thread.finished_scan.connect(self._on_done)
        self._thread = thread
        thread.start()

    def _on_batch(self, items: list) -> None:
        for path in items:
            if path in self.found:
                continue
            self.found.append(path)
            row = self.list.rowCount()
            self.list.insertRow(row)
            item = QTableWidgetItem(os.path.relpath(path, self.root))
            item.setData(Qt.ItemDataRole.UserRole, path)
            self.list.setItem(row, 0, item)
        self.status.setText(f"已找到 {len(self.found)} 个空文件夹")

    def _on_done(self, scanned: int, truncated: bool) -> None:
        text = f"{len(self.found)} 个空文件夹　·　扫描 {scanned} 个目录"
        if truncated:
            text += "　·　已达上限"
        self.status.setText(text)

    def delete_selected(self) -> None:
        paths = []
        for index in self.list.selectionModel().selectedRows(0):
            item = self.list.item(index.row(), 0)
            if item is not None:
                paths.append(item.data(Qt.ItemDataRole.UserRole))
        if not paths:
            QMessageBox.information(self, "没有选中", "先选中要删的空文件夹。")
            return
        answer = QMessageBox.question(
            self, "删除空文件夹", f"把选中的 {len(paths)} 个空文件夹移到回收站？"
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            move_to_trash(paths)
        except OSError as exc:
            QMessageBox.warning(self, "删除失败", str(exc))
            return
        try:
            import audit

            audit.record("删除", paths, detail="空文件夹清理")
        except Exception:  # noqa: BLE001
            pass
        self.start()

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._thread is not None:
            try:
                self._thread.stop()
                self._thread.wait(1200)
            except RuntimeError:
                pass
        super().closeEvent(event)
