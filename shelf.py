"""暂存架：先攒着，最后一起处理。

从五个目录里各挑几个文件、最后统一丢进一个地方——这种活儿用"复制一次、切目录、
粘贴一次"来回做很容易漏。暂存架只记路径、不动原件，攒够了再一次性复制/移动/删除。

可以拖进来（从卡片里拖出、从资源管理器拖进来都行），也可以右键「加入暂存架」。
"""

from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from fileops import format_size, move_to_trash


class ShelfWindow(QWidget):
    def __init__(self, window: QWidget | None = None) -> None:
        super().__init__(window, Qt.WindowType.Window)
        self.window_ref = window
        self.setWindowTitle("暂存架")
        self.resize(460, 420)
        self.setAcceptDrops(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        self.hint = QLabel("把文件或文件夹拖进来先攒着（只记路径，不移动原件）", self)
        self.hint.setObjectName("Hint")
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)

        self.list = QListWidget(self)
        self.list.setObjectName("ShelfList")
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setAlternatingRowColors(True)
        self.list.setWordWrap(False)
        self.list.itemDoubleClicked.connect(lambda _item: self._reveal())
        layout.addWidget(self.list, 1)

        row = QHBoxLayout()
        self.count_label = QLabel("0 项", self)
        self.count_label.setObjectName("TileStatus")
        row.addWidget(self.count_label, 1)
        for label, slot in (
            ("复制到…", lambda: self._transfer(False)),
            ("移动到…", lambda: self._transfer(True)),
            ("删除", self._delete),
            ("清空", self.clear),
        ):
            button = QPushButton(label, self)
            button.clicked.connect(slot)
            row.addWidget(button)
        layout.addLayout(row)

        row2 = QHBoxLayout()
        row2.addStretch(1)
        self.group_btn = QPushButton("打包成一个新组", self)
        self.group_btn.setToolTip("把暂存架里的文件夹做成一组卡片")
        self.group_btn.clicked.connect(self._make_group)
        row2.addWidget(self.group_btn)
        close_btn = QPushButton("收起", self)
        close_btn.clicked.connect(self.hide)
        row2.addWidget(close_btn)
        layout.addLayout(row2)

        self._load()

    # ------------------------------------------------------------------ 数据
    def _state(self) -> dict:
        state = getattr(self.window_ref, "_state", None)
        return state if isinstance(state, dict) else {}

    def _load(self) -> None:
        saved = [p for p in (self._state().get("shelf") or []) if isinstance(p, str)]
        self._paths = [p for p in saved if os.path.exists(p)]
        self._refresh()

    def _save(self) -> None:
        state = getattr(self.window_ref, "_state", None)
        if isinstance(state, dict):
            state["shelf"] = list(self._paths)
            saver = getattr(self.window_ref, "_schedule_save", None)
            if callable(saver):
                saver()

    def paths(self) -> list[str]:
        return list(self._paths)

    def add(self, paths: list[str]) -> None:
        added = 0
        for path in paths:
            if not path or not os.path.exists(path):
                continue
            if os.path.normcase(path) in {os.path.normcase(p) for p in self._paths}:
                continue
            self._paths.append(path)
            added += 1
        if added:
            self._refresh()
            self._save()
            self.show()
            self.raise_()

    def clear(self) -> None:
        if not self._paths:
            return
        self._paths.clear()
        self._refresh()
        self._save()

    # ------------------------------------------------------------------ 显示
    def _refresh(self) -> None:
        self.list.clear()
        for path in self._paths:
            name = os.path.basename(path.rstrip("\\/")) or path
            prefix = "📁 " if os.path.isdir(path) else ""
            try:
                size = "" if os.path.isdir(path) else format_size(os.path.getsize(path))
            except OSError:
                size = ""
            item = QListWidgetItem(f"{prefix}{name}")
            item.setToolTip(path)
            item.setData(Qt.ItemDataRole.UserRole, path)
            if size:
                item.setToolTip(f"{path}\n{size}")
            self.list.addItem(item)
        self.count_label.setText(f"{len(self._paths)} 项")
        empty = not self._paths
        self.list.setVisible(not empty)
        self.hint.setVisible(empty)

    def _selected(self) -> list[str]:
        return [
            item.data(Qt.ItemDataRole.UserRole)
            for item in self.list.selectedItems()
            if item.data(Qt.ItemDataRole.UserRole)
        ]

    def _drop_targets(self) -> list[str]:
        chosen = self._selected()
        return chosen or list(self._paths)

    # ------------------------------------------------------------------ 动作
    def _transfer(self, move: bool) -> None:
        paths = self._drop_targets()
        if not paths:
            return
        copier = getattr(self.window_ref, "copy_or_move_to", None)
        if not callable(copier):
            return
        copier(paths, move)
        if move:
            # 移动完原路径就没了，刷新时自动掉出去
            self._paths = [p for p in self._paths if os.path.exists(p)]
            self._refresh()
            self._save()

    def _delete(self) -> None:
        paths = self._drop_targets()
        if not paths:
            return
        answer = QMessageBox.question(
            self, "从磁盘删除", f"把暂存架里的 {len(paths)} 项移到回收站？"
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            move_to_trash(paths)
        except OSError as exc:
            QMessageBox.warning(self, "删除失败", str(exc))
            return
        self._paths = [p for p in self._paths if os.path.exists(p)]
        self._refresh()
        self._save()

    def _reveal(self) -> None:
        paths = self._selected()
        if not paths:
            return
        opener = getattr(self.window_ref, "reveal_in_tile", None)
        if callable(opener):
            opener(paths[0])

    def _make_group(self) -> None:
        dirs = [p for p in self._paths if os.path.isdir(p)]
        if not dirs:
            QMessageBox.information(self, "没有文件夹", "暂存架里没有文件夹可以做成一组。")
            return
        opener = getattr(self.window_ref, "open_paths_as_new_group", None)
        if callable(opener):
            opener("暂存架", dirs)
            self.hide()

    # ------------------------------------------------------------------ 拖放
    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        if paths:
            self.add(paths)
            event.acceptProposedAction()
