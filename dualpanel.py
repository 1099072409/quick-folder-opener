"""双栏 Commander 模式：左边源、右边目标，F5 复制 F6 移动。

主窗口是"多卡片平铺"，适合同时看几个不相关的目录；但搬文件时真正需要的是
**一左一右 + 明确的方向**：左边选中，按 F5 就进右边当前目录。平铺布局里
"谁是源谁是目标"要靠眼睛判断，容易搬错地方。

这里不去改主窗口的布局（那会牵动整套平铺逻辑），而是开一个独立的双栏窗口，
沿用同一套文件操作和同名策略。
"""

from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

import fileops
from fileops import format_size


class _Pane(QWidget):
    def __init__(self, path: str, owner, title: str) -> None:
        super().__init__()
        self.owner = owner
        self.path = os.path.abspath(path) if os.path.isdir(path) else os.path.expanduser("~")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)

        head = QHBoxLayout()
        self.title = QLabel(title, self)
        self.title.setObjectName("PaneTitle")
        head.addWidget(self.title)
        up_btn = QPushButton("↑", self)
        up_btn.setFixedWidth(28)
        up_btn.clicked.connect(self.go_up)
        head.addWidget(up_btn)
        self.path_edit = QLineEdit(self.path, self)
        self.path_edit.returnPressed.connect(lambda: self.navigate(self.path_edit.text()))
        head.addWidget(self.path_edit, 1)
        layout.addLayout(head)

        self.table = QTableWidget(0, 3, self)
        self.table.setHorizontalHeaderLabels(["名称", "大小", "修改时间"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.cellDoubleClicked.connect(self._on_double_click)
        layout.addWidget(self.table, 1)

        self.status = QLabel("", self)
        self.status.setObjectName("TileStatus")
        layout.addWidget(self.status)

        self.refresh()

    # ------------------------------------------------------------------
    def navigate(self, path: str) -> None:
        path = os.path.normpath((path or "").strip())
        if not os.path.isdir(path):
            self.status.setText("路径不存在")
            return
        self.path = path
        self.path_edit.setText(path)
        self.refresh()
        self.owner._set_active(self)

    def go_up(self) -> None:
        parent = os.path.dirname(self.path.rstrip("\\/"))
        if parent and parent != self.path:
            self.navigate(parent)

    def refresh(self) -> None:
        self.table.setRowCount(0)
        try:
            entries = list(os.scandir(self.path))
        except OSError as exc:
            self.status.setText(f"读不了：{exc}")
            return
        dirs = []
        files = []
        for entry in entries:
            try:
                stat = entry.stat()
                is_dir = entry.is_dir()
            except OSError:
                continue
            (dirs if is_dir else files).append((entry.name, is_dir, stat))
        dirs.sort(key=lambda item: item[0].lower())
        files.sort(key=lambda item: item[0].lower())
        import time

        for name, is_dir, stat in dirs + files:
            row = self.table.rowCount()
            self.table.insertRow(row)
            label = QTableWidgetItem(("📁 " if is_dir else "") + name)
            label.setData(Qt.ItemDataRole.UserRole, os.path.join(self.path, name))
            size = QTableWidgetItem("" if is_dir else format_size(stat.st_size))
            size.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            stamp = QTableWidgetItem(time.strftime("%Y-%m-%d %H:%M", time.localtime(stat.st_mtime)))
            for column, cell in enumerate((label, size, stamp)):
                self.table.setItem(row, column, cell)
        self.status.setText(f"{len(dirs)} 个文件夹　·　{len(files)} 个文件")

    def _on_double_click(self, row: int, _column: int) -> None:
        path = self._row_path(row)
        if path and os.path.isdir(path):
            self.navigate(path)
        elif path:
            import shellops

            shellops.open_default(path)

    def _row_path(self, row: int) -> str:
        item = self.table.item(row, 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else ""

    def selected(self) -> list[str]:
        paths = []
        for index in self.table.selectionModel().selectedRows(0):
            path = self._row_path(index.row())
            if path:
                paths.append(path)
        return paths

    def set_active(self, active: bool) -> None:
        for widget in (self, self.table, self.title):
            widget.setProperty("active", active)
            widget.style().unpolish(widget)
            widget.style().polish(widget)


class DualPaneDialog(QWidget):
    """独立窗口，不挡主窗口操作。"""

    def __init__(self, left_path: str, right_path: str, window=None) -> None:
        super().__init__(window)
        self.window_ref = window
        # 有 parent 只为管生命周期；要独立成窗，必须显式加 Window 标志，
        # 否则 show() 会把它当成主窗口里的子控件，被裁在角落。
        self.setWindowFlag(Qt.WindowType.Window, True)
        self.setWindowTitle("双栏模式")
        self.resize(1180, 680)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.left = _Pane(left_path, self, "源")
        self.right = _Pane(right_path, self, "目标")
        splitter.addWidget(self.left)
        splitter.addWidget(self.right)
        splitter.setSizes([580, 580])
        layout.addWidget(splitter, 1)

        bar = QHBoxLayout()
        self.hint = QLabel(
            "F5 复制到另一栏　F6 移动到另一栏　Tab 切换栏　F2 重命名　Delete 删除　Ctrl+R 刷新", self
        )
        self.hint.setObjectName("TileStatus")
        bar.addWidget(self.hint, 1)
        copy_btn = QPushButton("复制 →", self)
        copy_btn.clicked.connect(lambda: self.transfer(False))
        bar.addWidget(copy_btn)
        move_btn = QPushButton("移动 →", self)
        move_btn.clicked.connect(lambda: self.transfer(True))
        bar.addWidget(move_btn)
        layout.addLayout(bar)

        self.active = self.left
        self._set_active(self.left)

        for keys, slot in (
            ("F5", lambda: self.transfer(False)),
            ("F6", lambda: self.transfer(True)),
            ("Tab", self.switch_pane),
            ("Ctrl+R", lambda: (self.active.refresh(), self.other().refresh())),
            ("Delete", self.delete_selected),
            ("F2", self.rename_selected),
            ("Backspace", lambda: self.active.go_up()),
        ):
            QShortcut(QKeySequence(keys), self, activated=slot)

    # ------------------------------------------------------------------
    def _set_active(self, pane: _Pane) -> None:
        self.active = pane
        self.left.set_active(pane is self.left)
        self.right.set_active(pane is self.right)
        self.left.title.setText("源（当前）" if pane is self.left else "源")
        self.right.title.setText("目标（当前）" if pane is self.right else "目标")

    def other(self) -> _Pane:
        return self.right if self.active is self.left else self.left

    def switch_pane(self) -> None:
        self._set_active(self.other())
        self.active.table.setFocus()

    def transfer(self, move: bool) -> None:
        paths = self.active.selected()
        if not paths:
            QMessageBox.information(self, "没有选中", "先在当前栏里选中要处理的文件。")
            return
        target = self.other().path
        if os.path.normcase(target) in {os.path.normcase(os.path.dirname(p)) for p in paths}:
            QMessageBox.information(self, "目标相同", "目标就是这些文件现在所在的目录。")
            return
        policy = "rename"
        resolver = getattr(self.window_ref, "_resolve_conflict", None)
        if callable(resolver):
            resolved = resolver(paths, target)
            if resolved is None:
                return
            policy = resolved
        progress = QProgressDialog(
            f"正在{'移动' if move else '复制'} {len(paths)} 项…", "", 0, len(paths), self
        )
        progress.setCancelButton(None)
        progress.setWindowTitle("文件操作")
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(200)

        def on_item(index: int, total: int) -> None:
            progress.setMaximum(total)
            progress.setValue(index)
            QApplication.processEvents()

        result = fileops.paste_paths(
            paths, target, cut=move, conflict=policy, on_item=on_item
        )
        progress.close()
        self.active.refresh()
        self.other().refresh()
        count = result["copied"] + result["moved"]
        verb = "移动" if move else "复制"
        text = f"已{verb} {count} 项到 {target}"
        if result["skipped"]:
            text += f"　·　跳过 {result['skipped']} 项"
        if result["errors"]:
            text += f"　·　{len(result['errors'])} 项失败"
        self.hint.setText(text)
        try:
            import audit

            audit.record(
                "移动" if move else "复制",
                list(result["mapping"].keys()),
                detail="双栏模式",
                target=target,
            )
        except Exception:  # noqa: BLE001
            pass

    def delete_selected(self) -> None:
        paths = self.active.selected()
        if not paths:
            return
        answer = QMessageBox.question(
            self, "移至回收站", f"把选中的 {len(paths)} 项移到回收站？"
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            fileops.move_to_trash(paths)
        except OSError as exc:
            QMessageBox.warning(self, "删除失败", str(exc))
            return
        self.active.refresh()

    def rename_selected(self) -> None:
        from PySide6.QtWidgets import QInputDialog

        paths = self.active.selected()
        if len(paths) != 1:
            QMessageBox.information(self, "重命名", "一次只能改一个。")
            return
        old = paths[0]
        new_name, ok = QInputDialog.getText(self, "重命名", "新名称：", text=os.path.basename(old))
        if not ok or not new_name.strip():
            return
        try:
            fileops.rename_item(old, new_name)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "重命名失败", str(exc))
            return
        self.active.refresh()
