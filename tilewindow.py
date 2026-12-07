"""把一张卡片弹成独立窗口。

多屏时最有用：主窗口留着总览，某个要盯的目录弹到副屏单独占一块。
独立窗口里是一张完整的卡片（导航、筛选、右键菜单都在），不是只读快照。
"""

from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QVBoxLayout, QWidget

from tile import FolderTile


class TileWindow(QWidget):
    def __init__(
        self,
        path: str,
        model,
        window: QWidget | None = None,
        sort_key: str = "name",
        sort_desc: bool = False,
        view_mode: str = "list",
    ) -> None:
        super().__init__(window, Qt.WindowType.Window)
        self.window_ref = window
        name = os.path.basename(os.path.normpath(path)) or path
        self.setWindowTitle(f"{name} — 独立窗口")
        self.resize(820, 600)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(0)

        self.tile = FolderTile(
            path,
            model,
            self,
            sort_key=sort_key,
            sort_desc=sort_desc,
            view_mode=view_mode,
        )
        layout.addWidget(self.tile)
        self._wire()

    # ------------------------------------------------------------------
    def _wire(self) -> None:
        window = self.window_ref
        self.tile.closeRequested.connect(self.close)
        self.tile.notice.connect(
            lambda message: window.status.showMessage(message, 4500)
            if window is not None
            else None
        )
        if window is None:
            return
        self.tile.operationRequested.connect(
            lambda op: window._run_file_op(op, self.tile)
        )
        self.tile.path_bar.moveRequested.connect(window._move_paths_to)
        self.tile.searchRequested.connect(window.open_search_dialog)
        self.tile.openGroupRequested.connect(window._open_in_new_group)
        # 跟主窗口保持同一套显示设置
        self.tile.set_visible_columns(getattr(window, "columns", {}) or {})
        self.tile.set_thumb_size(int(getattr(window, "thumb_size", 96) or 96))
        state = getattr(window, "_state", {}) or {}
        self.tile.set_show_folder_size(bool(state.get("show_folder_size", True)))
        skin = getattr(window, "_apply_tile_skin", None)
        if callable(skin):
            skin(self.tile)
        notes = getattr(window, "_apply_notes", None)
        if callable(notes):
            notes(self.tile)
