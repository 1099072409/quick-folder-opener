"""常用组合（收藏夹）：把若干文件夹打包成一个可一键打开的项目。

设计对应「固定常用文件夹」：一个组合可以是 1 个文件夹，也可以是几个文件夹，
点一下就把这组文件夹全部铺进主窗口。
"""

from __future__ import annotations

import os

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from tile import normalize_dir


def _clean_paths(paths, require_exists: bool = True) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for raw in paths or []:
        if not isinstance(raw, str):
            continue
        try:
            path = normalize_dir(raw)
        except Exception:
            continue
        if require_exists and not os.path.isdir(path):
            continue
        key = os.path.normcase(path)
        if key in seen:
            continue
        seen.add(key)
        result.append(path)
    return result


def normalize_groups(raw) -> list[dict]:
    """把 state.json 里的组合数据清洗成 [{name, folders}]。

    保留暂时离线的路径（网络盘/U 盘），打开组合时再跳过不存在的目录，
    避免一次离线就把收藏项里的路径永久删掉。
    """
    groups: list[dict] = []
    if not isinstance(raw, list):
        return groups
    for item in raw:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip() or "未命名组合"
        folders = _clean_paths(item.get("folders"), require_exists=False)
        if folders:
            groups.append({"name": name, "folders": folders})
    return groups


class GroupEditorDialog(QDialog):
    """新建/编辑一个组合：名字 + 文件夹清单。"""

    def __init__(
        self,
        parent: QWidget | None,
        title: str,
        name: str = "",
        folders: list[str] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.resize(560, 420)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 12)
        layout.setSpacing(8)

        layout.addWidget(QLabel("组合名称"))
        self.name_edit = QLineEdit(self)
        self.name_edit.setPlaceholderText("例如：工作 / 项目资料 / 每天要看的")
        self.name_edit.setText(name)
        layout.addWidget(self.name_edit)

        layout.addWidget(QLabel("包含的文件夹（点一下组合就全部打开）"))
        self.list = QListWidget(self)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setIconSize(QSize(16, 16))
        layout.addWidget(self.list, 1)

        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        add_btn = QPushButton("＋ 添加文件夹…", self)
        add_btn.setAutoDefault(False)
        add_btn.clicked.connect(self._add_folder)
        remove_btn = QPushButton("移除选中", self)
        remove_btn.setAutoDefault(False)
        remove_btn.clicked.connect(self._remove_selected)
        buttons.addWidget(add_btn)
        buttons.addWidget(remove_btn)
        buttons.addStretch(1)
        layout.addLayout(buttons)

        self.box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        self.box.button(QDialogButtonBox.StandardButton.Ok).setText("保存")
        self.box.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        self.box.accepted.connect(self.accept)
        self.box.rejected.connect(self.reject)
        layout.addWidget(self.box)

        self._folder_icon = self.style().standardIcon(QStyle.StandardPixmap.SP_DirIcon)
        for path in _clean_paths(folders, require_exists=False):
            self._append(path)
        self.name_edit.setFocus()

    # ------------------------------------------------------------------ 内部
    def _append(self, path: str) -> None:
        item = QListWidgetItem(self._folder_icon, path)
        item.setToolTip(path)
        item.setData(Qt.ItemDataRole.UserRole, path)
        self.list.addItem(item)

    def _add_folder(self) -> None:
        start = ""
        if self.list.count():
            start = self.list.item(self.list.count() - 1).data(Qt.ItemDataRole.UserRole)
        path = QFileDialog.getExistingDirectory(
            self,
            "选择要加入组合的文件夹",
            start,
            QFileDialog.Option.ShowDirsOnly | QFileDialog.Option.DontResolveSymlinks,
        )
        if not path:
            return
        path = normalize_dir(path)
        existing = {
            os.path.normcase(self.list.item(i).data(Qt.ItemDataRole.UserRole))
            for i in range(self.list.count())
        }
        if os.path.normcase(path) in existing:
            return
        self._append(path)

    def _remove_selected(self) -> None:
        for item in self.list.selectedItems():
            self.list.takeItem(self.list.row(item))

    def folders(self) -> list[str]:
        return [self.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.list.count())]

    def accept(self) -> None:  # noqa: D102
        if not self.folders():
            QMessageBox.warning(self, "还差一步", "请至少添加一个文件夹。")
            return
        if not self.name_edit.text().strip():
            self.name_edit.setText("未命名组合")
        super().accept()

    def result_group(self) -> dict:
        return {"name": self.name_edit.text().strip() or "未命名组合", "folders": self.folders()}


class GroupsDialog(QDialog):
    """管理已有组合：编辑、删除、调整顺序。"""

    def __init__(self, parent: QWidget | None, groups: list[dict]) -> None:
        super().__init__(parent)
        self.setWindowTitle("管理常用组合")
        self.setModal(True)
        self.resize(560, 420)
        self.groups = [{"name": g["name"], "folders": list(g["folders"])} for g in groups]
        self.changed = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 12)
        layout.setSpacing(8)
        layout.addWidget(QLabel("双击可编辑；顺序即菜单顺序"))

        self.list = QListWidget(self)
        self.list.setIconSize(QSize(16, 16))
        self.list.itemDoubleClicked.connect(lambda _item: self._edit())
        layout.addWidget(self.list, 1)

        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        edit_btn = QPushButton("编辑…", self)
        edit_btn.clicked.connect(self._edit)
        delete_btn = QPushButton("删除", self)
        delete_btn.clicked.connect(self._delete)
        up_btn = QPushButton("上移", self)
        up_btn.clicked.connect(lambda: self._move(-1))
        down_btn = QPushButton("下移", self)
        down_btn.clicked.connect(lambda: self._move(1))
        close_btn = QPushButton("完成", self)
        close_btn.clicked.connect(self.accept)
        for btn in (edit_btn, delete_btn, up_btn, down_btn):
            btn.setAutoDefault(False)
            buttons.addWidget(btn)
        close_btn.setDefault(True)
        buttons.addStretch(1)
        buttons.addWidget(close_btn)
        layout.addLayout(buttons)

        self._icon = self.style().standardIcon(QStyle.StandardPixmap.SP_DirIcon)
        self._reload()

    def _reload(self, keep_row: int = 0) -> None:
        self.list.clear()
        for group in self.groups:
            text = f"{group['name']}    ·  {len(group['folders'])} 个文件夹"
            item = QListWidgetItem(self._icon, text)
            item.setToolTip("\n".join(group["folders"]))
            self.list.addItem(item)
        if self.groups:
            self.list.setCurrentRow(min(keep_row, len(self.groups) - 1))

    def _current_row(self) -> int:
        return self.list.currentRow()

    def _edit(self) -> None:
        row = self._current_row()
        if row < 0:
            return
        group = self.groups[row]
        dialog = GroupEditorDialog(self, "编辑组合", group["name"], group["folders"])
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.groups[row] = dialog.result_group()
            self.changed = True
            self._reload(row)

    def _delete(self) -> None:
        row = self._current_row()
        if row < 0:
            return
        name = self.groups[row]["name"]
        confirm = QMessageBox.question(
            self,
            "删除组合",
            f"确定删除组合「{name}」？\n（只会删掉这个组合，不会动文件夹本身）",
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return
        self.groups.pop(row)
        self.changed = True
        self._reload(row)

    def _move(self, delta: int) -> None:
        row = self._current_row()
        target = row + delta
        if row < 0 or not (0 <= target < len(self.groups)):
            return
        self.groups[row], self.groups[target] = self.groups[target], self.groups[row]
        self.changed = True
        self._reload(target)
