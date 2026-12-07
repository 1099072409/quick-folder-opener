"""递归搜索：在当前文件夹下（含子目录）按名称查找，结果可跳转。

用后台线程遍历，边找边回传，避免大目录卡界面；结果数量与扫描量都有上限。
"""

from __future__ import annotations

import os
import time

from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QCompleter,
    QPushButton,
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

MAX_RESULTS = 5000

_SIZE_UNITS = {"k": 1024, "m": 1024 ** 2, "g": 1024 ** 3, "kb": 1024, "mb": 1024 ** 2, "gb": 1024 ** 3}


def find_es() -> str:
    """找 Everything 的命令行工具 es.exe（转调 everything 模块）。"""
    import everything

    return everything.find_es()


def parse_query(text: str) -> dict:
    """把 `报告 大小>10M 修改<7d 类型:pdf` 拆成结构化条件。"""
    keywords: list[str] = []
    spec: dict = {"keywords": keywords, "ext": None, "size_min": None,
                  "size_max": None, "days_max": None, "days_min": None}
    for token in text.split():
        low = token.lower()
        if low.startswith(("大小>", "size>")):
            spec["size_min"] = _parse_size(low.split(">", 1)[1])
        elif low.startswith(("大小<", "size<")):
            spec["size_max"] = _parse_size(low.split("<", 1)[1])
        elif low.startswith(("修改<", "date<")):
            spec["days_max"] = _parse_days(low.split("<", 1)[1])
        elif low.startswith(("修改>", "date>")):
            spec["days_min"] = _parse_days(low.split(">", 1)[1])
        elif low.startswith(("类型:", "ext:")):
            spec["ext"] = "." + low.split(":", 1)[1].lstrip(".")
        elif low.startswith("*."):
            spec["ext"] = low[1:]
        else:
            keywords.append(low)
    return spec


def _parse_size(text: str) -> int | None:
    text = text.strip()
    for unit, factor in sorted(_SIZE_UNITS.items(), key=lambda kv: -len(kv[0])):
        if text.endswith(unit):
            try:
                return int(float(text[: -len(unit)]) * factor)
            except ValueError:
                return None
    try:
        return int(float(text))
    except ValueError:
        return None


def _parse_days(text: str) -> float | None:
    text = text.strip()
    for unit, factor in (("d", 1.0), ("天", 1.0), ("h", 1 / 24), ("m", 30.0), ("月", 30.0), ("y", 365.0)):
        if text.endswith(unit):
            try:
                return float(text[: -len(unit)]) * factor
            except ValueError:
                return None
    try:
        return float(text)
    except ValueError:
        return None


def matches_spec(spec: dict, name: str, size: int, mtime: float) -> bool:
    lowered = name.lower()
    for keyword in spec["keywords"]:
        if keyword not in lowered:
            return False
    if spec["ext"] and not lowered.endswith(spec["ext"]):
        return False
    if spec["size_min"] is not None and size < spec["size_min"]:
        return False
    if spec["size_max"] is not None and size > spec["size_max"]:
        return False
    if spec["days_max"] is not None or spec["days_min"] is not None:
        age_days = max(0.0, (time.time() - mtime) / 86400.0) if mtime else 9999
        if spec["days_max"] is not None and age_days > spec["days_max"]:
            return False
        if spec["days_min"] is not None and age_days < spec["days_min"]:
            return False
    return True
MAX_SCAN = 200_000


class _ScanWorker(QObject):
    batch = Signal(list)
    finished = Signal(int, bool)  # (扫描条目数, 是否被上限截断)

    def __init__(self, root: str, keyword: str, notes: dict | None = None,
                 content: bool = False) -> None:
        super().__init__()
        self.root = root
        self.notes = notes or {}
        self.content = content
        self.spec = parse_query(keyword)
        self.keyword = keyword.lower()
        self._stop = False

    def _content_matches(self, path: str) -> bool:
        import filetools

        if os.path.isdir(path):
            return False
        keywords = self.spec["keywords"]
        if not keywords:
            return False
        text = filetools.extract_text(path)
        if not text:
            return False
        lowered = text.lower()
        return all(keyword in lowered for keyword in keywords)

    def _name_ok(self, name: str) -> bool:
        lowered = name.lower()
        if any(keyword not in lowered for keyword in self.spec["keywords"]):
            return False
        if self.spec["ext"] and not lowered.endswith(self.spec["ext"]):
            return False
        return True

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
                    full = os.path.join(current, name)
                    # 备注命中优先：文件夹备注里有关键字也算找到
                    note_hit = False
                    if self.notes:
                        note = self.notes.get(os.path.normcase(full), "")
                        if note:
                            note_hit = any(
                                keyword in note.lower() for keyword in self.spec["keywords"]
                            )
                    if not note_hit and not self._name_ok(name):
                        # 开了内容搜索就不能按文件名提前筛掉
                        if not (self.content and not os.path.isdir(full)):
                            continue
                    try:
                        stat = os.stat(full)
                        size = stat.st_size
                        mtime = stat.st_mtime
                    except OSError:
                        size, mtime = 0, 0.0
                    spec_hit = matches_spec(self.spec, name, size, mtime)
                    content_hit = False
                    if not spec_hit and self.content and not note_hit:
                        content_hit = self._content_matches(full)
                    if not spec_hit and not note_hit and not content_hit:
                        continue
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

    def __init__(self, tile, parent=None, notes: dict | None = None, history=None) -> None:
        super().__init__(parent)
        self.tile = tile
        self.notes = notes or {}
        self.history = list(history or [])
        self._history_cb = None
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
        self.input.setPlaceholderText(
            "文件名关键字，可加条件：大小>10M  修改<7d  类型:pdf  *.xlsx（回车搜索）"
        )
        self.input.setClearButtonEnabled(True)
        self.input.returnPressed.connect(self.start_search)
        if self.history:
            completer = QCompleter(self.history, self)
            completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
            completer.setFilterMode(Qt.MatchFlag.MatchContains)
            self.input.setCompleter(completer)
        self.input.textChanged.connect(self._on_text_changed)
        top.addWidget(self.input, 1)
        self.everything_btn = QPushButton("全盘搜（Everything）", self)
        self.everything_btn.clicked.connect(self.search_everything)
        self._refresh_everything_btn()
        top.addWidget(self.everything_btn)
        self.save_smart_btn = QPushButton("存为智能文件夹", self)
        self.save_smart_btn.setToolTip("把这套条件存下来，以后在「工具 → 智能文件夹」里一键重跑")
        self.save_smart_btn.clicked.connect(self.save_as_smart_folder)
        top.addWidget(self.save_smart_btn)
        layout.addLayout(top)

        self.content_check = QCheckBox("同时搜索文件内容（txt/docx/xlsx/pdf，较慢）", self)
        layout.addWidget(self.content_check)

        scope_row = QHBoxLayout()
        scope_row.setSpacing(8)
        scope_row.addWidget(QLabel("全盘搜类型：", self))
        self.scope_combo = QComboBox(self)
        self.scope_combo.addItem("文件 + 文件夹", "any")
        self.scope_combo.addItem("只搜文件夹", "folder")
        self.scope_combo.addItem("只搜文件", "file")
        self.scope_combo.setToolTip("只影响「全盘搜」；本地递归搜索两种都会列出来")
        scope_row.addWidget(self.scope_combo)
        self.everything_hint = QLabel("", self)
        self.everything_hint.setObjectName("Hint")
        self.everything_hint.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        scope_row.addWidget(self.everything_hint, 1)
        layout.addLayout(scope_row)

        self.info = QLabel("本地搜索范围：" + self.root, self)
        self.info.setObjectName("Hint")
        layout.addWidget(self.info)

        self.table = QTableWidget(0, 4, self)
        self.table.setHorizontalHeaderLabels(["名称", "所在目录", "大小", "修改时间"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)          # 长路径不换行，一行一条更好扫
        self.table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(0, 240)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.cellDoubleClicked.connect(lambda *_: self.open_selected())
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._table_menu)
        layout.addWidget(self.table, 1)

        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(280)
        self.timer.timeout.connect(self.start_search)

    # ------------------------------------------------------------------ 搜索
    def _on_text_changed(self, _text: str) -> None:
        self.timer.start()

    def save_as_smart_folder(self) -> None:
        """把当前条件存成一个智能文件夹，下次不用再敲一遍。"""
        import smartfolder

        query = self.input.text().strip()
        if not query:
            self.info.setText("先写点条件再存，比如 大小>10M 修改<7d")
            return
        item = {
            "name": query,
            "root": self.root,
            "query": query,
            "content": self.content_check.isChecked(),
        }
        dialog = smartfolder.SmartFolderEdit(self, item)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        items = smartfolder.load()
        items.append(dialog.result_item())
        if smartfolder.save(items):
            self.info.setText(f"已存为智能文件夹「{dialog.result_item()['name']}」")
        else:
            self.info.setText("保存失败，检查 userdata 目录是否可写")

    def run_everything(self, keyword: str) -> None:
        """外部调用：直接拿这个关键字去全盘搜（菜单「全盘搜」用）。"""
        self.input.setText(keyword)
        self.search_everything()

    def _refresh_everything_btn(self) -> None:
        """按钮状态跟着 Everything 的真实情况走，而不是"有没有 es.exe"。"""
        import everything

        status = everything.status_text()
        installed = bool(everything.find_everything_exe())
        self.everything_btn.setEnabled(installed)
        if not installed:
            self.everything_btn.setToolTip("没检测到 Everything 本体，装好后再用")
        else:
            self.everything_btn.setToolTip(
                f"{status}　——　点击直接全盘搜；缺 es.exe 会问你要不要下载，"
                "Everything 没开会自动在后台拉起来"
            )

    def search_everything(self) -> None:
        import everything

        keyword = self.input.text().strip()
        if not keyword:
            self.info.setText("先输入关键字，再点全盘搜")
            return

        if not everything.find_es():
            answer = QMessageBox.question(
                self,
                "需要 es.exe",
                "全盘搜要用 Everything 的命令行工具 es.exe。\n"
                "Everything 本体不自带它，需要单独下载（官方包 85KB）。\n\n"
                "现在从 voidtools 官方下载并放到本程序的 tools\\es.exe 吗？",
            )
            if answer != QMessageBox.StandardButton.Yes:
                self.info.setText("已取消：全盘搜需要 es.exe")
                return

        self.info.setText("正在准备 Everything…")
        QApplication.processEvents()
        ok, note = everything.ensure_ready()
        self._refresh_everything_btn()
        if not ok:
            self.info.setText(f"全盘搜不可用：{note}")
            return

        # 本程序的「大小>10M 修改<7d 类型:pdf」在这里翻成 Everything 语法，
        # 用户不用记 size: / dm: / ext:
        spec = parse_query(keyword)
        only = self.scope_combo.currentData() or "any"
        query, _switches = everything.build_query(spec, only)
        if not query:
            self.info.setText("这些条件里没有能搜的内容")
            return
        self.everything_hint.setText("Everything 查询：" + query)

        self.info.setText("Everything 查询中…")
        QApplication.processEvents()
        rows, note = everything.search(query, limit=300, only=only)
        if not rows:
            self.info.setText(note)
            return
        self.table.setRowCount(0)
        self._rows.clear()
        self._append(
            [
                (row["name"], row["dir"], row["size"], row["mtime"], row["is_dir"])
                for row in rows
            ]
        )
        scope_text = {"folder": "只要文件夹", "file": "只要文件"}.get(only, "文件+文件夹")
        self.info.setText(f"{note}（全盘 · {scope_text} · 最多 300 条）")

    def start_search(self) -> None:
        keyword = self.input.text().strip()
        self.stop_scan()
        self.table.setRowCount(0)
        self._rows.clear()
        if not keyword:
            self.info.setText("范围：" + self.root)
            return
        self._started_at = time.time()
        if self._history_cb is not None:
            self._history_cb(keyword)
        self.info.setText(f"搜索中…　范围：{self.root}")

        self._thread = QThread(self)
        self._worker = _ScanWorker(self.root, keyword, self.notes, self.content_check.isChecked())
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
    # ------------------------------------------------------------------ 结果就地操作
    def _selected_paths(self) -> list[str]:
        rows = sorted({index.row() for index in self.table.selectedIndexes()})
        paths = []
        for row in rows:
            item = self.table.item(row, 0)
            path = item.data(Qt.ItemDataRole.UserRole) if item else ""
            if path:
                paths.append(path)
        return paths

    def _build_result_menu(self) -> QMenu | None:
        """把右键菜单搭好返回，便于测试时不真的弹窗。"""
        paths = self._selected_paths()
        if not paths:
            return None
        first = paths[0]
        is_dir = os.path.isdir(first)
        folder = first if is_dir else os.path.dirname(first)
        menu = QMenu(self)
        if len(paths) == 1:
            menu.addAction("在卡片中定位", lambda: self._reveal(first))
            menu.addAction("打开所在文件夹", lambda: self._open_folder(folder))
            if not is_dir:
                menu.addAction("用默认程序打开", lambda: self._open_default(first))
            menu.addSeparator()
        menu.addAction(f"复制路径（{len(paths)} 项）", self._copy_paths)
        menu.addAction(f"加入当前组（{len(paths)} 项）", self._add_to_group)
        if hasattr(self.tile.window(), "shelf_add"):
            menu.addAction(
                f"加入暂存架（{len(paths)} 项）",
                lambda: self.tile.window().shelf_add(self._selected_paths()),
            )
        menu.addSeparator()
        menu.addAction(f"删除到回收站（{len(paths)} 项）", self._trash_paths)
        return menu

    def _table_menu(self, pos) -> None:
        menu = self._build_result_menu()
        if menu is not None:
            menu.exec(self.table.viewport().mapToGlobal(pos))

    def _reveal(self, path: str) -> None:
        folder = path if os.path.isdir(path) else os.path.dirname(path)
        self.tile.navigate(folder)
        if not os.path.isdir(path):
            QTimer.singleShot(260, lambda: self.tile.select_paths([path]))
        self.close()

    def _open_folder(self, folder: str) -> None:
        self.tile.navigate(folder)
        self.close()

    def _open_default(self, path: str) -> None:
        try:
            os.startfile(path)  # noqa: S606
        except OSError as exc:
            self.info.setText(f"打不开：{exc}")

    def _copy_paths(self) -> None:
        paths = self._selected_paths()
        if not paths:
            return
        QApplication.clipboard().setText("\n".join(paths))
        self.info.setText(f"已复制 {len(paths)} 条路径")

    def _add_to_group(self) -> None:
        """把结果所在的目录加进当前组——搜索找到的东西就地能继续看。"""
        window = self.tile.window()
        adder = getattr(window, "add_folder", None)
        if not callable(adder):
            return
        folders: list[str] = []
        seen: set[str] = set()
        for path in self._selected_paths():
            folder = path if os.path.isdir(path) else os.path.dirname(path)
            key = os.path.normcase(folder)
            if key and key not in seen:
                seen.add(key)
                folders.append(folder)
        added = sum(1 for folder in folders if adder(folder, activate=False))
        self.info.setText(f"已把 {added} 个文件夹加进当前组")

    def _trash_paths(self) -> None:
        import fileops

        paths = self._selected_paths()
        if not paths:
            return
        answer = QMessageBox.question(
            self, "删除到回收站", f"把选中的 {len(paths)} 项移到回收站？"
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            fileops.move_to_trash(paths)
        except OSError as exc:
            self.info.setText(f"删除失败：{exc}")
            return
        self._remove_rows(paths)
        self.info.setText(f"已把 {len(paths)} 项移到回收站")

    def _remove_rows(self, paths: list[str]) -> None:
        wanted = {os.path.normcase(path) for path in paths}
        for row in range(self.table.rowCount() - 1, -1, -1):
            item = self.table.item(row, 0)
            path = item.data(Qt.ItemDataRole.UserRole) if item else ""
            if path and os.path.normcase(path) in wanted:
                self.table.removeRow(row)
                if row < len(self._rows):
                    self._rows.pop(row)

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
