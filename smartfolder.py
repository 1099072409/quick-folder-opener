"""智能文件夹：把一组搜索条件存成"虚拟文件夹"，随时一键重跑。

为什么要它：真实目录是有边界的，"我所有大于 100M 的视频"、"这周改过的表格"
这种东西散落在好几个盘里，建快捷方式也解决不了。智能文件夹存的是**条件**，
不是路径，所以每次打开看到的都是当前最新的结果。

存储：userdata/smart_folders.json
    {"version": 1, "items": [{"name":..., "root":..., "query":..., "content": false}]}

界面：左侧是智能文件夹列表（可增删改），右侧是结果表。搜索复用
search_dialog 的 _ScanWorker，条件语法完全一致（大小>10M 修改<7d 类型:pdf）。
"""

from __future__ import annotations

import json
import os
import time

from PySide6.QtCore import QThread, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from fileops import format_size
from search_dialog import _ScanWorker

DATA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "userdata", "smart_folders.json")

# 内置示例：第一次打开时给两条能立刻用的，用户知道该怎么写条件
BUILTIN = [
    {
        "name": "最近一周改过的文档",
        "root": os.path.expanduser("~"),
        "query": "修改<7d 类型:docx",
        "content": False,
    },
    {
        "name": "大于 100MB 的文件",
        "root": os.path.expanduser("~"),
        "query": "大小>100M",
        "content": False,
    },
]


# ---------------------------------------------------------------- 存取
def load() -> list[dict]:
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        items = data.get("items") if isinstance(data, dict) else data
        if isinstance(items, list):
            return [it for it in items if isinstance(it, dict) and it.get("query")]
    except (OSError, ValueError):
        pass
    return [dict(it) for it in BUILTIN]


def save(items: list[dict]) -> bool:
    try:
        os.makedirs(os.path.dirname(DATA_FILE), exist_ok=True)
        with open(DATA_FILE, "w", encoding="utf-8") as handle:
            json.dump({"version": 1, "items": items}, handle, ensure_ascii=False, indent=2)
        return True
    except OSError:
        return False


# ---------------------------------------------------------------- 编辑对话框
class SmartFolderEdit(QDialog):
    def __init__(self, parent=None, item: dict | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("智能文件夹")
        self.resize(520, 220)
        item = dict(item or {})

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        row = QHBoxLayout()
        row.addWidget(QLabel("名称", self))
        self.name_edit = QLineEdit(item.get("name", ""), self)
        self.name_edit.setPlaceholderText("例如：这周改过的表格")
        row.addWidget(self.name_edit, 1)
        layout.addLayout(row)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("范围", self))
        self.root_edit = QLineEdit(item.get("root", os.path.expanduser("~")), self)
        row2.addWidget(self.root_edit, 1)
        browse = QPushButton("选择…", self)
        browse.clicked.connect(self._pick_root)
        row2.addWidget(browse)
        layout.addLayout(row2)

        row3 = QHBoxLayout()
        row3.addWidget(QLabel("条件", self))
        self.query_edit = QLineEdit(item.get("query", ""), self)
        self.query_edit.setPlaceholderText("大小>10M　修改<7d　类型:pdf　关键字")
        row3.addWidget(self.query_edit, 1)
        layout.addLayout(row3)

        self.content_check = QCheckBox("同时搜索文件内容（txt/docx/xlsx/pdf，较慢）", self)
        self.content_check.setChecked(bool(item.get("content", False)))
        layout.addWidget(self.content_check)

        layout.addStretch(1)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _pick_root(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "选择搜索范围", self.root_edit.text())
        if path:
            self.root_edit.setText(os.path.normpath(path))

    def _accept(self) -> None:
        if not self.query_edit.text().strip():
            QMessageBox.information(self, "还差点东西", "条件不能为空，比如写个关键字或者 大小>10M。")
            return
        if not os.path.isdir(self.root_edit.text().strip()):
            QMessageBox.information(self, "路径不存在", "范围得是一个存在的文件夹。")
            return
        self.accept()

    def result_item(self) -> dict:
        name = self.name_edit.text().strip() or self.query_edit.text().strip()
        return {
            "name": name,
            "root": os.path.normpath(self.root_edit.text().strip()),
            "query": self.query_edit.text().strip(),
            "content": self.content_check.isChecked(),
        }


# ---------------------------------------------------------------- 主窗口
class SmartFolderDialog(QDialog):
    """左边选智能文件夹，右边看结果，双击结果跳转。"""

    def __init__(self, window, parent=None, notes: dict | None = None) -> None:
        super().__init__(parent or window)
        self.window_ref = window
        self.notes = notes or {}
        self.items = load()
        self._thread: QThread | None = None
        self._worker = None
        self._rows: list[tuple[str, str, bool]] = []

        self.setWindowTitle("智能文件夹")
        self.resize(940, 600)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        splitter = QSplitter(Qt.Orientation.Horizontal, self)

        left = QWidget(splitter)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(6)
        self.list = QListWidget(left)
        self.list.setMinimumWidth(200)
        self.list.currentRowChanged.connect(self._on_select)
        left_layout.addWidget(self.list, 1)
        btn_row = QHBoxLayout()
        for label, slot in (
            ("新建", self._new_item),
            ("编辑", self._edit_item),
            ("删除", self._delete_item),
        ):
            button = QPushButton(label, left)
            button.clicked.connect(slot)
            btn_row.addWidget(button)
        left_layout.addLayout(btn_row)

        right = QWidget(splitter)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(6)
        self.head = QLabel("", right)
        self.head.setObjectName("SmartHead")
        self.head.setWordWrap(True)
        right_layout.addWidget(self.head)
        self.table = QTableWidget(0, 3, right)
        self.table.setHorizontalHeaderLabels(["名称", "大小", "位置"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSortingEnabled(True)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.doubleClicked.connect(self._open_row)
        right_layout.addWidget(self.table, 1)
        self.status = QLabel("", right)
        self.status.setObjectName("TileStatus")
        right_layout.addWidget(self.status)

        splitter.setSizes([240, 700])
        layout.addWidget(splitter, 1)

        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        close.rejected.connect(self.reject)
        layout.addWidget(close)

        self._reload_list()
        if self.list.count():
            self.list.setCurrentRow(0)

    # -------------------------------------------------------------- 列表
    def _reload_list(self) -> None:
        current = self.list.currentRow()
        self.list.blockSignals(True)
        self.list.clear()
        for item in self.items:
            entry = QListWidgetItem(item["name"])
            entry.setToolTip(f"{item['root']}\n{item['query']}")
            self.list.addItem(entry)
        self.list.blockSignals(False)
        if self.items:
            self.list.setCurrentRow(min(max(current, 0), len(self.items) - 1))

    def _current(self) -> dict | None:
        row = self.list.currentRow()
        if 0 <= row < len(self.items):
            return self.items[row]
        return None

    def _new_item(self) -> None:
        dialog = SmartFolderEdit(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.items.append(dialog.result_item())
            save(self.items)
            self._reload_list()
            self.list.setCurrentRow(len(self.items) - 1)

    def _edit_item(self) -> None:
        item = self._current()
        if item is None:
            return
        dialog = SmartFolderEdit(self, item)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.items[self.list.currentRow()] = dialog.result_item()
            save(self.items)
            self._reload_list()
            self._on_select(self.list.currentRow())

    def _delete_item(self) -> None:
        item = self._current()
        if item is None:
            return
        answer = QMessageBox.question(self, "删除智能文件夹", f"确定删除「{item['name']}」？")
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.items.pop(self.list.currentRow())
        save(self.items)
        self._reload_list()

    # -------------------------------------------------------------- 搜索
    def _stop_search(self, disconnect: bool = True) -> None:
        """停掉正在跑的扫描。disconnect=False 用于"自己就是 finished 回调"的场合。"""
        worker, thread = self._worker, self._thread
        self._worker = None
        self._thread = None
        if worker is not None:
            try:
                worker.stop()
            except RuntimeError:
                pass
            if disconnect:
                for signal in (worker.batch, worker.finished):
                    try:
                        signal.disconnect()
                    except (RuntimeError, TypeError):
                        pass
        if thread is not None:
            try:
                thread.quit()
                thread.wait(1500)
            except RuntimeError:
                pass

    def _on_select(self, _row: int) -> None:
        item = self._current()
        self.table.setRowCount(0)
        self._rows = []
        if item is None:
            self.head.setText("")
            self.status.setText("")
            return
        self.head.setText(f"「{item['name']}」　{item['root']}　条件：{item['query']}")
        self._start(item)

    def _start(self, item: dict) -> None:
        self._stop_search()
        self._rows = []
        self.table.setRowCount(0)
        if not os.path.isdir(item["root"]):
            self.status.setText("范围不存在，换个路径")
            return
        self.status.setText("搜索中…")
        self._started = time.time()
        worker = _ScanWorker(item["root"], item["query"], self.notes, bool(item.get("content")))
        thread = QThread(self)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.batch.connect(self._on_batch)
        worker.finished.connect(self._on_finished)
        self._worker = worker
        self._thread = thread
        thread.start()

    def _on_batch(self, rows: list) -> None:
        for name, folder, size, _mtime, is_dir in rows:
            if len(self._rows) >= 5000:
                break
            self._rows.append((os.path.join(folder, name), folder, is_dir))
            row = self.table.rowCount()
            self.table.insertRow(row)
            item_name = QTableWidgetItem(("📁 " if is_dir else "") + name)
            item_name.setData(Qt.ItemDataRole.UserRole, os.path.join(folder, name))
            item_size = QTableWidgetItem("" if is_dir else format_size(size))
            item_size.setTextAlignment(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )
            item_folder = QTableWidgetItem(folder)
            for column, cell in enumerate((item_name, item_size, item_folder)):
                self.table.setItem(row, column, cell)
        self.status.setText(f"已找到 {len(self._rows)} 项…")

    def _on_finished(self, scanned: int, truncated: bool) -> None:
        cost = time.time() - getattr(self, "_started", time.time())
        text = f"{len(self._rows)} 项　·　扫描 {scanned} 项　·　{cost:.1f}s"
        if truncated:
            text += "　·　已达上限，结果可能不全"
        self.status.setText(text)
        self._stop_search(disconnect=False)

    def _open_row(self, index) -> None:
        item = self.table.item(index.row(), 0)
        if item is None:
            return
        path = item.data(Qt.ItemDataRole.UserRole)
        if not path or not os.path.exists(path):
            return
        target = path if os.path.isdir(path) else os.path.dirname(path)
        opener = getattr(self.window_ref, "add_folder", None)
        if opener:
            opener(target)
            self.accept()
        else:
            os.startfile(target)  # noqa: S606

    def closeEvent(self, event) -> None:  # noqa: N802
        self._stop_search()
        super().closeEvent(event)
