"""目录对比：比较两个卡片当前目录的文件差异（只比一层）。"""

from __future__ import annotations

import os

import shutil

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from fileops import format_size


def _scan(folder: str) -> dict[str, tuple[bool, int]]:
    """{名称小写: (是否目录, 大小)}"""
    result: dict[str, tuple[bool, int]] = {}
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                try:
                    is_dir = entry.is_dir(follow_symlinks=False)
                    size = 0 if is_dir else entry.stat(follow_symlinks=False).st_size
                except OSError:
                    is_dir, size = False, 0
                result[entry.name.lower()] = (is_dir, size)
    except OSError:
        pass
    return result


class CompareDialog(QDialog):
    def __init__(self, left_tile, right_tile, parent=None) -> None:
        super().__init__(parent)
        self.left_tile = left_tile
        self.right_tile = right_tile
        self.setWindowTitle("目录对比")
        self.resize(880, 600)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        head = QHBoxLayout()
        self.left_label = QLabel(self)
        self.right_label = QLabel(self)
        self.left_label.setObjectName("Hint")
        self.right_label.setObjectName("Hint")
        head.addWidget(QLabel("左：", self))
        head.addWidget(self.left_label, 1)
        head.addWidget(QLabel("右：", self))
        head.addWidget(self.right_label, 1)
        layout.addLayout(head)

        self.table = QTableWidget(0, 4, self)
        self.table.setHorizontalHeaderLabels(["名称", "左侧", "右侧", "状态"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in (1, 2, 3):
            self.table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.table.cellDoubleClicked.connect(self._open_row)
        layout.addWidget(self.table, 1)

        self.summary = QLabel("", self)
        layout.addWidget(self.summary)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.reject)
        self.refresh_btn = buttons.addButton("重新对比", QDialogButtonBox.ButtonRole.ActionRole)
        self.refresh_btn.clicked.connect(self.refresh)
        self.swap_btn = buttons.addButton("交换左右", QDialogButtonBox.ButtonRole.ActionRole)
        self.swap_btn.clicked.connect(self._swap)
        self.sync_right_btn = buttons.addButton("同步到右侧 →", QDialogButtonBox.ButtonRole.ApplyRole)
        self.sync_right_btn.clicked.connect(lambda: self._sync("right"))
        self.sync_left_btn = buttons.addButton("← 同步到左侧", QDialogButtonBox.ButtonRole.ApplyRole)
        self.sync_left_btn.clicked.connect(lambda: self._sync("left"))
        layout.addWidget(buttons)

        self.refresh()

    def _swap(self) -> None:
        self.left_tile, self.right_tile = self.right_tile, self.left_tile
        self.refresh()

    def refresh(self) -> None:
        left_path = self.left_tile.current_path
        right_path = self.right_tile.current_path
        self.left_label.setText(left_path)
        self.right_label.setText(right_path)
        left = _scan(left_path)
        right = _scan(right_path)

        rows = []
        for name in sorted(set(left) | set(right)):
            l_info = left.get(name)
            r_info = right.get(name)
            if l_info and not r_info:
                status = "仅左侧"
            elif r_info and not l_info:
                status = "仅右侧"
            elif l_info and r_info:
                if l_info[0] or r_info[0]:
                    status = "一致" if l_info[0] == r_info[0] else "类型不同"
                else:
                    status = "一致" if l_info[1] == r_info[1] else "大小不同"
            else:
                status = "一致"
            rows.append((name, l_info, r_info, status))

        self.table.setRowCount(len(rows))
        for index, (name, l_info, r_info, status) in enumerate(rows):
            display = name
            self.table.setItem(index, 0, QTableWidgetItem(display))
            self.table.setItem(
                index, 1,
                QTableWidgetItem("—" if not l_info else ("文件夹" if l_info[0] else format_size(l_info[1]))),
            )
            self.table.setItem(
                index, 2,
                QTableWidgetItem("—" if not r_info else ("文件夹" if r_info[0] else format_size(r_info[1]))),
            )
            cell = QTableWidgetItem(status)
            if status.startswith("仅"):
                cell.setForeground(Qt.GlobalColor.yellow)
            elif status in ("大小不同", "类型不同"):
                cell.setForeground(Qt.GlobalColor.red)
            self.table.setItem(index, 3, cell)

        only_left = sum(1 for _n, l, r, s in rows if s == "仅左侧")
        only_right = sum(1 for _n, l, r, s in rows if s == "仅右侧")
        differ = sum(1 for _n, l, r, s in rows if s in ("大小不同", "类型不同"))
        self.summary.setText(
            f"共 {len(rows)} 项：仅左侧 {only_left} · 仅右侧 {only_right} · 内容不同 {differ}"
        )

    # ------------------------------------------------------------------ 同步
    def _plan(self, source: str, target: str) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
        """返回 (需要新建, 需要覆盖)。只做增量，不删除目标端多余文件。"""
        created: list[tuple[str, str]] = []
        replaced: list[tuple[str, str]] = []
        source_items = _scan(source)
        target_items = _scan(target)
        for name, (is_dir, size) in source_items.items():
            src = os.path.join(source, name)
            dst = os.path.join(target, name)
            if name not in target_items:
                created.append((src, dst))
            elif is_dir and target_items[name][0]:
                sub_created, sub_replaced = self._plan(src, dst)
                created.extend(sub_created)
                replaced.extend(sub_replaced)
            elif not is_dir and target_items[name][1] != size:
                replaced.append((src, dst))
        return created, replaced

    def _sync(self, direction: str) -> None:
        from PySide6.QtWidgets import QMessageBox

        if direction == "right":
            source, target = self.left_tile.current_path, self.right_tile.current_path
        else:
            source, target = self.right_tile.current_path, self.left_tile.current_path
        created, replaced = self._plan(source, target)
        if not created and not replaced:
            QMessageBox.information(self, "同步", "两边内容一致，不需要同步。")
            return

        confirm = QMessageBox.question(
            self,
            "确认同步",
            f"从\n{source}\n同步到\n{target}\n\n"
            f"将新建 {len(created)} 项、覆盖 {len(replaced)} 项。\n"
            "不会删除目标端多出来的文件。继续？",
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return

        done = {"count": 0, "errors": []}
        import versions

        for src, dst in created + replaced:
            try:
                if os.path.exists(dst) and os.path.isfile(dst):
                    versions.snapshot(dst)  # 覆盖前留一份，可回滚
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                if os.path.isdir(src):
                    shutil.copytree(src, dst, dirs_exist_ok=True)
                else:
                    shutil.copy2(src, dst)
                done["count"] += 1
            except Exception as exc:  # noqa: BLE001
                done["errors"].append(f"{os.path.basename(dst)}：{exc}")

        self.left_tile.refresh()
        self.right_tile.refresh()
        self.refresh()
        tail = f"，{len(done['errors'])} 项失败" if done["errors"] else ""
        self.summary.setText(f"已同步 {done['count']} 项{tail}")
        if done["errors"]:
            QMessageBox.warning(self, "同步完成（有失败）", "\n".join(done["errors"][:8]))

    def _open_row(self, row: int, _column: int) -> None:
        item = self.table.item(row, 0)
        if item is None:
            return
        name = item.text()
        left_path = os.path.join(self.left_tile.current_path, name)
        right_path = os.path.join(self.right_tile.current_path, name)
        if os.path.exists(left_path):
            self._reveal(self.left_tile, left_path)
        elif os.path.exists(right_path):
            self._reveal(self.right_tile, right_path)

    def _reveal(self, tile, path: str) -> None:
        if os.path.isdir(path):
            tile.navigate(path)
            return
        tile.navigate(os.path.dirname(path))
        tile.select_paths([path])
