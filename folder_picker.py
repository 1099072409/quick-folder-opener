"""多选文件夹对话框。

优先用 Windows 原生 `IFileOpenDialog`（资源管理器那个「选择文件夹」，
支持 Ctrl/Shift 多选、地址栏、快速访问、搜索）；COM 不可用时回退到
下面自绘的目录树对话框。
"""

from __future__ import annotations

import os

from PySide6.QtCore import QDir, QModelIndex, Qt
from native_folder_picker import pick_folders_native
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QFileSystemModel,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTreeView,
    QVBoxLayout,
    QWidget,
)


class FolderPickerDialog(QDialog):
    """返回一组文件夹路径；`selected_paths()` 给出最终结果。"""

    def __init__(
        self,
        parent: QWidget | None = None,
        start_dir: str | None = None,
        title: str = "选择文件夹（可多选）",
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumSize(760, 540)
        self.setModal(True)

        self._chosen: list[str] = []
        self._root = ""

        self.model = QFileSystemModel(self)
        self.model.setFilter(
            QDir.Filter.AllDirs | QDir.Filter.NoDotAndDotDot | QDir.Filter.Drives
        )
        self.model.setReadOnly(True)

        self.view = QTreeView(self)
        self.view.setModel(self.model)
        for column in range(1, self.model.columnCount()):
            self.view.hideColumn(column)
        self.view.setHeaderHidden(True)
        self.view.setUniformRowHeights(True)
        self.view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.view.setAlternatingRowColors(True)
        self.view.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.view.doubleClicked.connect(self._enter_index)

        self.up_btn = QPushButton("↑ 上一级", self)
        self.up_btn.clicked.connect(self.go_up)
        self.path_edit = QLineEdit(self)
        self.path_edit.returnPressed.connect(self._jump_from_edit)

        top = QHBoxLayout()
        top.setSpacing(6)
        top.addWidget(self.up_btn)
        top.addWidget(self.path_edit, 1)

        self.picked_list = QListWidget(self)
        self.picked_list.setMinimumWidth(240)
        self.picked_list.setWordWrap(False)
        self.picked_list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.picked_list.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.picked_list.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection
        )

        picked_box = QVBoxLayout()
        picked_box.setSpacing(4)
        self.picked_label = QLabel("已选 0 个", self)
        picked_box.addWidget(self.picked_label)
        picked_box.addWidget(self.picked_list, 1)

        body = QHBoxLayout()
        body.setSpacing(8)
        body.addWidget(self.view, 3)
        body.addLayout(picked_box, 2)

        add_btn = QPushButton("添加选中 →", self)
        add_btn.clicked.connect(self.add_selected)
        add_here = QPushButton("添加当前目录", self)
        add_here.clicked.connect(self.add_current)
        remove_btn = QPushButton("移除", self)
        remove_btn.clicked.connect(self.remove_chosen)
        clear_btn = QPushButton("清空", self)
        clear_btn.clicked.connect(self.clear_chosen)

        actions = QHBoxLayout()
        actions.setSpacing(6)
        actions.addWidget(add_btn)
        actions.addWidget(add_here)
        actions.addStretch(1)
        actions.addWidget(remove_btn)
        actions.addWidget(clear_btn)

        self.hint = QLabel(
            "双击进入文件夹 · Ctrl / Shift 多选 · 选好后点「添加选中」，可以把不同目录下的文件夹攒到一起",
            self,
        )
        self.hint.setObjectName("PickerHint")
        self.hint.setWordWrap(True)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText("确定")
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        layout.addLayout(top)
        layout.addLayout(body, 1)
        layout.addLayout(actions)
        layout.addWidget(self.hint)
        layout.addWidget(self.buttons)

        self.set_dir(start_dir or QDir.homePath())
        self._refresh_picked()

    # ------------------------------------------------------------------ 目录
    def set_dir(self, path: str) -> None:
        target = path if path and os.path.isdir(path) else QDir.homePath()
        target = os.path.abspath(target)
        self._root = target
        self.model.setRootPath(target)
        self.view.setRootIndex(self.model.index(target))
        self.path_edit.setText(target)
        self.view.clearSelection()
        self.up_btn.setEnabled(os.path.dirname(target) != target)

    def go_up(self) -> None:
        parent = os.path.dirname(self._root.rstrip("\\/"))
        if parent and parent != self._root:
            self.set_dir(parent)

    def _enter_index(self, index: QModelIndex) -> None:
        if not index.isValid():
            return
        path = self.model.filePath(index)
        if os.path.isdir(path):
            self.set_dir(path)

    def _jump_from_edit(self) -> None:
        text = self.path_edit.text().strip().strip('"')
        if text and os.path.isdir(text):
            self.set_dir(text)

    # ------------------------------------------------------------------ 已选
    def add_selected(self) -> None:
        rows = self.view.selectionModel().selectedRows(0)
        if not rows:
            self.add_current()
            return
        for index in rows:
            self._add_path(self.model.filePath(index))

    def add_current(self) -> None:
        self._add_path(self._root)

    def _add_path(self, path: str) -> None:
        if not path or not os.path.isdir(path):
            return
        key = os.path.normcase(os.path.abspath(path))
        if any(os.path.normcase(p) == key for p in self._chosen):
            return
        self._chosen.append(os.path.abspath(path))
        self._refresh_picked()

    def remove_chosen(self) -> None:
        rows = sorted(
            (self.picked_list.row(item) for item in self.picked_list.selectedItems()),
            reverse=True,
        )
        for row in rows:
            if 0 <= row < len(self._chosen):
                self._chosen.pop(row)
        self._refresh_picked()

    def clear_chosen(self) -> None:
        self._chosen.clear()
        self._refresh_picked()

    def _refresh_picked(self) -> None:
        self.picked_list.clear()
        for path in self._chosen:
            item = QListWidgetItem(path)
            item.setToolTip(path)
            self.picked_list.addItem(item)
        self.picked_label.setText(f"已选 {len(self._chosen)} 个")

    # ------------------------------------------------------------------ 结果
    def selected_paths(self) -> list[str]:
        return list(self._chosen)

    def _accept(self) -> None:
        if not self._chosen:
            self._add_path(self._root)
        if not self._chosen:
            return
        self.accept()


def pick_folders(
    parent: QWidget | None = None,
    start_dir: str | None = None,
    title: str = "选择文件夹（可多选）",
) -> list[str]:
    """弹窗选文件夹；取消返回空列表。

    先走 Windows 原生对话框（体验与资源管理器一致），COM 不可用时
    回退到自绘的 `FolderPickerDialog`。
    """
    hwnd = 0
    if parent is not None:
        try:
            hwnd = int(parent.winId())
        except Exception:  # noqa: BLE001
            hwnd = 0
    native = pick_folders_native(hwnd, start_dir, title)
    if native is not None:
        return native

    dialog = FolderPickerDialog(parent, start_dir=start_dir, title=title)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return []
    return dialog.selected_paths()
