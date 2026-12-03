"""主窗口：Edge 风格标签条 + 自适应平铺网格。"""

from __future__ import annotations

import os

from PySide6.QtCore import QByteArray, QDir, QEvent, QPoint, Qt, QTimer
from PySide6.QtGui import QAction, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QButtonGroup,
    QFileDialog,
    QFileSystemModel,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QScrollArea,
    QStackedWidget,
    QStyle,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

import fileops
from groups import GroupEditorDialog, GroupsDialog, normalize_groups
from properties import PropertiesDialog
from store import save_state
from tabs import TabItem, TabStrip
from tile import FolderTile, normalize_dir, open_in_explorer
from theme import QSS


class MainWindow(QMainWindow):
    def __init__(self, state: dict) -> None:
        super().__init__()
        self._state = state
        self.tiles: list[FolderTile] = []
        self._active = -1
        self.mode = state.get("mode", "tile")
        self.cols_lock = int(state.get("layout_cols", 0) or 0)
        self.groups: list[dict] = normalize_groups(state.get("groups"))
        self.group_replace = bool(state.get("group_replace", False))
        self.sort_key = state.get("sort_key", "name")
        self.sort_desc = bool(state.get("sort_desc", False))
        self.default_view_mode = state.get("view_mode", "list")
        self._clipboard_paths: list[str] = []
        self._clipboard_cut = False
        self._unavailable_tabs: list[dict] = []
        self.min_tile_width = int(state.get("min_tile_width", 340))
        self._max_cols = 1
        self._last_layout_key = None

        self.setWindowTitle("快捷文件夹打开")
        self.setWindowIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_DirIcon))
        self.setStyleSheet(QSS)
        self.setAcceptDrops(True)
        self.setMinimumSize(780, 460)  # 低于这个宽度工具栏就挤了（仍可滚轮横向滚动）

        # 所有卡片共享一个文件系统模型，仅切换 rootIndex，内存与扫描开销更小
        self.model = QFileSystemModel(self)
        self.model.setReadOnly(True)
        self.model.setFilter(QDir.Filter.AllEntries | QDir.Filter.NoDotAndDotDot)
        for column, label in enumerate(("名称", "大小", "类型", "修改日期")):
            self.model.setHeaderData(column, Qt.Orientation.Horizontal, label)

        self._reflow_timer = QTimer(self)
        self._reflow_timer.setSingleShot(True)
        self._reflow_timer.setInterval(40)
        self._reflow_timer.timeout.connect(self._reflow)

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(500)
        self._save_timer.timeout.connect(self._persist)

        self._build_ui()
        self._build_shortcuts()
        self._restore_session()

    # ================================================================== 构建
    def _build_ui(self) -> None:
        central = QWidget(self)
        central.setObjectName("Root")
        outer = QVBoxLayout(central)
        outer.setContentsMargins(10, 6, 10, 6)
        outer.setSpacing(6)

        # ---------- 标签条 ----------
        self.tab_strip = TabStrip(central)
        self.tab_strip.activated.connect(self._on_tab_activated)
        self.tab_strip.closeRequested.connect(self._on_tab_close)
        self.tab_strip.contextRequested.connect(self._show_tab_menu)
        self.tab_strip.addRequested.connect(self.add_folder_dialog)

        # ---------- 工具栏 ----------
        bar = QWidget(central)
        bar.setObjectName("Toolbar")
        bar_layout = QHBoxLayout(bar)
        bar_layout.setContentsMargins(2, 0, 2, 0)
        bar_layout.setSpacing(6)

        # 窗口很窄时按钮不挤压，改为横向滚动
        self.tool_scroll = QScrollArea(bar)
        self.tool_scroll.setWidgetResizable(True)
        self.tool_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.tool_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tool_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tool_scroll.setFixedHeight(32)
        self._tool_viewport = self.tool_scroll.viewport()
        self._tool_viewport.installEventFilter(self)
        self.tool_host = QWidget()
        self.tool_host.setObjectName("ToolHost")
        tool_row = QHBoxLayout(self.tool_host)
        tool_row.setContentsMargins(0, 0, 0, 0)
        tool_row.setSpacing(4)
        self.tool_scroll.setWidget(self.tool_host)

        btn_add = self._tool_button("＋ 添加文件夹", "选择要打开的文件夹（Ctrl+T）")
        btn_add.clicked.connect(self.add_folder_dialog)
        self.groups_btn = self._tool_button("★ 常用", "固定的文件夹组合，点一下全部打开")
        self.groups_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.groups_menu = QMenu(self.groups_btn)
        self.groups_menu.aboutToShow.connect(self._rebuild_groups_menu)
        self.groups_btn.setMenu(self.groups_menu)

        btn_refresh = self._tool_button("刷新", "刷新所有卡片的文件列表")
        btn_refresh.clicked.connect(self.refresh_all)
        btn_close_all = self._tool_button("✕ 全部关闭", "关闭所有已打开的文件夹")
        btn_close_all.clicked.connect(self.close_all)

        self.btn_tile = self._tool_button("▦ 平铺", "所有文件夹同时平铺显示")
        self.btn_single = self._tool_button("▣ 单页", "只显示当前标签页")
        for btn in (self.btn_tile, self.btn_single):
            btn.setCheckable(True)
        group = QButtonGroup(self)
        group.setExclusive(True)
        group.addButton(self.btn_tile)
        group.addButton(self.btn_single)
        self.btn_tile.clicked.connect(lambda: self._set_mode("tile"))
        self.btn_single.clicked.connect(lambda: self._set_mode("single"))
        (self.btn_tile if self.mode == "tile" else self.btn_single).setChecked(True)

        self.cols_btn = self._tool_button("列数：自动", "锁定平铺列数（参照 Q-Dir 的多窗格布局）")
        self.cols_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.cols_menu = QMenu(self.cols_btn)
        self._cols_actions = {}
        for label, value in (("自动（按窗口宽度）", 0), ("1 列", 1), ("2 列", 2), ("3 列", 3), ("4 列", 4)):
            action = QAction(label, self.cols_menu)
            action.setCheckable(True)
            action.setChecked(value == self.cols_lock)
            action.triggered.connect(lambda _checked=False, v=value: self._set_cols_lock(v))
            self.cols_menu.addAction(action)
            self._cols_actions[value] = action
        self.cols_btn.setMenu(self.cols_menu)

        self.sort_btn = self._tool_button("排序：名称 ↑", "按名称或修改日期排序（目录始终在前）")
        self.sort_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.sort_menu = QMenu(self.sort_btn)
        self._sort_actions = {}
        for label, key, desc in (
            ("名称（A→Z）", "name", False),
            ("名称（Z→A）", "name", True),
            ("修改日期（新→旧）", "date", True),
            ("修改日期（旧→新）", "date", False),
        ):
            action = QAction(label, self.sort_menu)
            action.setCheckable(True)
            action.setChecked(key == self.sort_key and desc == self.sort_desc)
            action.triggered.connect(
                lambda _checked=False, k=key, d=desc: self._set_sort(k, d)
            )
            self.sort_menu.addAction(action)
            self._sort_actions[(key, desc)] = action
        self.sort_btn.setMenu(self.sort_menu)

        self.counter = QLabel("已打开 0 个文件夹", bar)
        self.counter.setObjectName("Counter")

        tool_row.addWidget(btn_add)
        tool_row.addWidget(self.groups_btn)
        tool_row.addWidget(btn_refresh)
        tool_row.addWidget(btn_close_all)
        tool_row.addSpacing(10)
        tool_row.addWidget(self.btn_tile)
        tool_row.addWidget(self.btn_single)
        tool_row.addSpacing(10)
        tool_row.addWidget(self.cols_btn)
        tool_row.addWidget(self.sort_btn)
        tool_row.addStretch(1)

        bar_layout.addWidget(self.tool_scroll, 1)
        bar_layout.addWidget(self.counter, 0)

        # ---------- 内容区 ----------
        self.stack = QStackedWidget(central)
        self.scroll = QScrollArea(self.stack)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._content_viewport = self.scroll.viewport()
        self._content_viewport.installEventFilter(self)

        self.grid_host = QWidget()
        self.grid_host.setObjectName("GridHost")
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(12)
        self.scroll.setWidget(self.grid_host)

        self.empty_page = self._build_empty_page()
        self.stack.addWidget(self.scroll)
        self.stack.addWidget(self.empty_page)

        outer.addWidget(self.tab_strip)
        outer.addWidget(bar)
        outer.addWidget(self.stack, 1)
        self.setCentralWidget(central)

        self.status = self.statusBar()
        self.status.showMessage("拖入文件夹，或点击 ＋ 添加")

    def _tool_button(self, text: str, tip: str) -> QToolButton:
        btn = QToolButton(self)
        btn.setObjectName("Tool")
        btn.setText(text)
        btn.setToolTip(tip)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        return btn

    def _build_empty_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(40, 40, 40, 40)
        layout.setSpacing(10)
        layout.addStretch(1)

        icon = QLabel("🗂")
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon.setStyleSheet("font-size: 42pt;")
        title = QLabel("还没有打开任何文件夹")
        title.setObjectName("EmptyTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint = QLabel(
            "点击右上角 ＋ 选择文件夹，或把文件夹直接拖进这个窗口\n"
            "可一次拖入多个，自动平铺排列；窗口缩放时自动重排列数"
        )
        hint.setObjectName("EmptyHint")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)

        layout.addWidget(icon)
        layout.addWidget(title)
        layout.addWidget(hint)
        layout.addStretch(1)
        return page

    def _build_shortcuts(self) -> None:
        def sc(seq: str, slot) -> None:
            QShortcut(QKeySequence(seq), self, activated=slot)

        sc("Ctrl+T", self.add_folder_dialog)
        sc("Ctrl+W", self.close_active)
        sc("Ctrl+R", self.refresh_active)
        sc("Ctrl+Shift+R", self.refresh_all)
        sc("Ctrl+Shift+W", self.close_all)
        sc("Ctrl+Tab", self.next_tab)
        sc("Ctrl+Shift+Tab", self.prev_tab)
        sc("Alt+Left", lambda: self._active_call("go_back"))
        sc("Alt+Right", lambda: self._active_call("go_forward"))
        sc("Ctrl+F", self.focus_active_filter)
        sc("Ctrl+L", self.focus_active_address)
        sc("F5", self.refresh_active)
        sc("Ctrl+Shift+N", lambda: self._file_shortcut("new_folder"))
        sc("Alt+Enter", lambda: self._file_shortcut("properties"))
        for i in range(1, 10):
            sc(f"Ctrl+{i}", lambda idx=i - 1: self._jump_to(idx))

    # ================================================================== 增删
    def add_folder_dialog(self) -> None:
        if 0 <= self._active < len(self.tiles):
            start = self.tiles[self._active].current_path
        else:
            start = QDir.homePath()
        path = QFileDialog.getExistingDirectory(
            self,
            "选择要打开的文件夹",
            start,
            QFileDialog.Option.ShowDirsOnly | QFileDialog.Option.DontResolveSymlinks,
        )
        if path:
            self.add_folder(path)

    def add_folder(self, path: str, activate: bool = True) -> bool:
        if not path or not os.path.isdir(path):
            self.status.showMessage(f"不是有效文件夹：{path}", 4000)
            return False

        norm = normalize_dir(path)
        for i, tile in enumerate(self.tiles):
            if os.path.normcase(tile.root_path) == os.path.normcase(norm):
                if activate:
                    self._set_active(i)
                self.status.showMessage(f"该文件夹已打开：{norm}", 3000)
                return False

        tile = FolderTile(
            norm,
            self.model,
            self.grid_host,
            sort_key=self.sort_key,
            sort_desc=self.sort_desc,
            view_mode=self.default_view_mode,
        )
        tile.closeRequested.connect(self.remove_tile)
        tile.activated.connect(self._on_tile_activated)
        tile.pathChanged.connect(self._on_tile_path_changed)
        tile.operationRequested.connect(self._run_file_op)
        tile.sortRequested.connect(self._set_sort)
        tile.viewModeChanged.connect(self._on_tile_view_mode_changed)
        tile.notice.connect(lambda message: self.status.showMessage(message, 4500))
        self.tiles.append(tile)
        self.tab_strip.add_tab(tile)
        self._unavailable_tabs = [
            entry
            for entry in self._unavailable_tabs
            if self._tab_key(entry) != os.path.normcase(norm)
        ]
        # QFileSystemModel 只有 setRootPath 之后才会真正扫描并监听该目录
        self.model.setRootPath(norm)

        if activate:
            self._set_active(len(self.tiles) - 1)
        self._last_layout_key = None
        self._schedule_reflow()
        self._schedule_save()
        self.status.showMessage(f"已添加：{norm}", 3000)
        return True

    def add_from_clipboard(self) -> None:
        text = QApplication.clipboard().text() or ""
        candidates = [line.strip().strip('"').strip("'") for line in text.splitlines()]
        candidates = [c for c in candidates if c]
        added = 0
        for path in candidates:
            if os.path.isdir(path) and self.add_folder(path, activate=added == 0):
                added += 1
        self.status.showMessage(
            f"从剪贴板添加了 {added} 个文件夹" if added else "剪贴板里没有有效的文件夹路径",
            4000,
        )

    @staticmethod
    def _tile_busy(tile: FolderTile) -> bool:
        drop_filter = getattr(tile, "_dnd_filter", None)
        try:
            return bool(drop_filter is not None and drop_filter._busy())
        except RuntimeError:
            return False

    def remove_tile(self, tile: FolderTile) -> None:
        if tile not in self.tiles:
            return
        if self._tile_busy(tile):
            self.status.showMessage("该卡片正在复制/移动文件，请等完成后再关闭", 4000)
            return
        index = self.tiles.index(tile)
        self.tiles.pop(index)

        item = self.tab_strip.items[index] if index < len(self.tab_strip.items) else None
        if item is not None:
            self.tab_strip.remove_tab(item)

        self.grid.removeWidget(tile)
        tile.setParent(None)
        tile.deleteLater()

        if self.tiles:
            self._active = min(index, len(self.tiles) - 1)
            self._set_active(self._active, scroll=False)
        else:
            self._active = -1
            self.status.showMessage("已全部关闭，拖入文件夹或点击 ＋ 继续", 4000)

        self._last_layout_key = None
        self._schedule_reflow()
        self._schedule_save()

    def close_active(self) -> None:
        if 0 <= self._active < len(self.tiles):
            self.remove_tile(self.tiles[self._active])

    def close_others(self) -> None:
        if not (0 <= self._active < len(self.tiles)):
            return
        keep = self.tiles[self._active]
        if any(self._tile_busy(tile) for tile in self.tiles if tile is not keep):
            self.status.showMessage("有卡片正在复制/移动文件，请等完成后再关闭", 4000)
            return
        for tile in list(self.tiles):
            if tile is not keep:
                self.remove_tile(tile)

    def close_all(self) -> None:
        if any(self._tile_busy(tile) for tile in self.tiles):
            self.status.showMessage("有卡片正在复制/移动文件，请等完成后再全部关闭", 4000)
            return
        self._unavailable_tabs.clear()
        for tile in list(self.tiles):
            self.remove_tile(tile)

    # ================================================================== 激活
    def _on_tab_activated(self, item: TabItem) -> None:
        index = self.tab_strip.index_of(item)
        if index >= 0:
            self._set_active(index)

    def _on_tab_close(self, item: TabItem) -> None:
        index = self.tab_strip.index_of(item)
        if 0 <= index < len(self.tiles):
            self.remove_tile(self.tiles[index])

    def _on_tile_path_changed(self, tile: FolderTile) -> None:
        index = self.tiles.index(tile) if tile in self.tiles else -1
        if 0 <= index < len(self.tab_strip.items):
            self.tab_strip.update_title(self.tab_strip.items[index])
        if index == self._active:
            self.status.showMessage(tile.current_path)

    def _on_tile_activated(self, tile: FolderTile) -> None:
        if tile in self.tiles:
            self._set_active(self.tiles.index(tile))

    def _set_active(self, index: int, scroll: bool = True) -> None:
        if not self.tiles:
            self._active = -1
            return
        index = max(0, min(index, len(self.tiles) - 1))
        self._active = index
        for i, tile in enumerate(self.tiles):
            tile.set_active(i == index)
        self.tab_strip.set_active(index)

        tile = self.tiles[index]
        self.status.showMessage(tile.current_path)
        self._update_counter()
        if self.mode == "single":
            self._last_layout_key = None
            self._schedule_reflow()
        elif scroll:
            QTimer.singleShot(0, lambda: self.scroll.ensureWidgetVisible(tile, 12, 12))
        self._schedule_save()

    def _jump_to(self, index: int) -> None:
        if 0 <= index < len(self.tiles):
            self._set_active(index)

    def next_tab(self) -> None:
        if self.tiles:
            self._set_active((self._active + 1) % len(self.tiles))

    def prev_tab(self) -> None:
        if self.tiles:
            self._set_active((self._active - 1) % len(self.tiles))

    def _active_call(self, method: str) -> None:
        if self._text_edit_has_focus():
            return
        if 0 <= self._active < len(self.tiles):
            getattr(self.tiles[self._active], method)()

    def focus_active_filter(self) -> None:
        if 0 <= self._active < len(self.tiles):
            self.tiles[self._active].filter_edit.setFocus(Qt.FocusReason.ShortcutFocusReason)
            self.tiles[self._active].filter_edit.selectAll()

    def focus_active_address(self) -> None:
        tile = self._active_tile()
        if tile:
            tile.focus_address()

    def _active_tile(self) -> FolderTile | None:
        if 0 <= self._active < len(self.tiles):
            return self.tiles[self._active]
        return None

    def _text_edit_has_focus(self) -> bool:
        return isinstance(QApplication.focusWidget(), QLineEdit)

    def _file_shortcut(self, operation: str) -> None:
        if self._text_edit_has_focus():
            return
        self._run_file_op(operation)

    def _run_file_op(self, operation: str) -> None:
        tile = self._active_tile()
        if tile is None:
            self.status.showMessage("先打开一个文件夹", 3000)
            return
        paths = tile.selected_paths()
        try:
            if operation == "new_folder":
                new_path = fileops.new_folder(tile.current_path)
                tile.refresh()
                QTimer.singleShot(400, lambda: self._select_after_refresh(tile, [new_path]))
                self.status.showMessage(f"已新建：{new_path}", 3000)

            elif operation == "rename":
                if len(paths) != 1:
                    self.status.showMessage("重命名需要选中一个项目", 3000)
                    return
                old_path = paths[0]
                new_name, ok = QInputDialog.getText(
                    self,
                    "重命名",
                    "新名称：",
                    text=os.path.basename(old_path),
                )
                if not ok:
                    return
                new_path = fileops.rename_item(old_path, new_name)
                tile.refresh()
                QTimer.singleShot(400, lambda: self._select_after_refresh(tile, [new_path]))
                self.status.showMessage(f"已重命名为：{os.path.basename(new_path)}", 3000)

            elif operation == "delete":
                if not paths:
                    self.status.showMessage("先选中要删除的项目", 3000)
                    return
                confirm = QMessageBox.question(
                    self,
                    "移至回收站",
                    f"确定把选中的 {len(paths)} 个项目移至回收站吗？\n\n"
                    + "\n".join(os.path.basename(p) for p in paths[:8])
                    + ("\n…" if len(paths) > 8 else ""),
                )
                if confirm != QMessageBox.StandardButton.Yes:
                    return
                fileops.move_to_trash(paths)
                tile.refresh()
                self.status.showMessage(f"已将 {len(paths)} 个项目移至回收站", 3500)

            elif operation in ("copy", "cut"):
                if not paths:
                    self.status.showMessage("先选中要复制/剪切的文件", 3000)
                    return
                self._clipboard_paths = list(paths)
                self._clipboard_cut = operation == "cut"
                verb = "剪切" if self._clipboard_cut else "复制"
                self.status.showMessage(f"已{verb} {len(paths)} 项，打开目标卡片后按 Ctrl+V 粘贴", 3500)

            elif operation == "paste":
                if not self._clipboard_paths:
                    self.status.showMessage("文件剪贴板是空的（先用 Ctrl+C / Ctrl+X）", 3500)
                    return
                paths = list(self._clipboard_paths)
                cut = self._clipboard_cut
                drop_filter = getattr(tile, "_dnd_filter", None)
                if drop_filter is not None:
                    # 复用拖拽的后台传输：大文件夹不会卡界面，带进度与取消
                    started = drop_filter._start_transfer(
                        paths,
                        tile.current_path,
                        Qt.DropAction.MoveAction if cut else Qt.DropAction.CopyAction,
                    )
                    if not started:
                        return
                    self.status.showMessage(
                        f"已开始{'移动' if cut else '复制'} {len(paths)} 项…", 3000
                    )
                else:
                    result = fileops.paste_paths(paths, tile.current_path, cut)
                    tile.refresh()
                    QTimer.singleShot(
                        450,
                        lambda: self._select_after_refresh(
                            tile, list(result["mapping"].values())
                        ),
                    )
                    count = result["moved"] + result["copied"]
                    verb = "移动" if cut else "复制"
                    self.status.showMessage(f"已{verb} {count} 项到当前文件夹", 3500)
                    for error in result["errors"][:5]:
                        self.status.showMessage(error, 6000)
                if cut:
                    self._clipboard_paths = []
                    self._clipboard_cut = False

            elif operation == "properties":
                target = paths[0] if len(paths) == 1 else tile.current_path
                PropertiesDialog(target, self).exec()

            elif operation == "select_all":
                tile.view.selectAll()

        except Exception as exc:
            QMessageBox.warning(self, "操作失败", str(exc))

    def _select_after_refresh(self, tile: FolderTile, paths: list[str]) -> None:
        try:
            tile.select_paths(paths)
        except RuntimeError:
            pass

    def _on_tile_view_mode_changed(self, tile: FolderTile, mode: str) -> None:
        self.default_view_mode = mode
        self._schedule_save()

    def refresh_active(self) -> None:
        if 0 <= self._active < len(self.tiles):
            self.tiles[self._active].refresh()

    def refresh_all(self) -> None:
        for tile in self.tiles:
            tile.refresh()
        self.status.showMessage("已刷新全部文件夹", 2500)

    # ================================================================== 布局
    def _set_mode(self, mode: str) -> None:
        self.mode = mode
        self.btn_tile.setChecked(mode == "tile")
        self.btn_single.setChecked(mode == "single")
        self._last_layout_key = None
        self._schedule_reflow()
        self._schedule_save()

    # ================================================================== 常用组合
    def _rebuild_groups_menu(self) -> None:
        menu = self.groups_menu
        menu.clear()
        if not self.groups:
            placeholder = menu.addAction("（还没有固定组合）")
            placeholder.setEnabled(False)
        else:
            for group in self.groups:
                action = menu.addAction(
                    f"{group['name']}    ·  {len(group['folders'])} 个文件夹"
                )
                action.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_DirIcon))
                action.setToolTip("\n".join(group["folders"]))
                action.triggered.connect(
                    lambda _checked=False, g=group: self.open_group(g)
                )
        menu.addSeparator()
        replace_action = menu.addAction("打开组合前先关闭当前文件夹")
        replace_action.setCheckable(True)
        replace_action.setChecked(self.group_replace)
        replace_action.triggered.connect(self._toggle_group_replace)
        menu.addSeparator()
        menu.addAction("把当前打开的文件夹存为组合…", self.save_current_as_group)
        menu.addAction("新建组合…", self.new_group)
        menu.addAction("管理组合…", self.manage_groups)

    def open_group(self, group: dict) -> None:
        """点一下组合：把组内文件夹全部铺进窗口。"""
        raw = list(group.get("folders", []))
        folders = [p for p in raw if os.path.isdir(p)]
        if not folders:
            self.status.showMessage(f"组合「{group['name']}」里的文件夹都不存在了", 5000)
            return
        if self.group_replace and self.tiles:
            self.close_all()
        first = True
        for path in folders:
            self.add_folder(path, activate=first)
            first = False
        missing = len(raw) - len(folders)
        message = f"已打开「{group['name']}」：{len(folders)} 个文件夹"
        if missing:
            message += f"（{missing} 个已不存在，已跳过）"
        self.status.showMessage(message, 4000)

    def _toggle_group_replace(self, checked: bool) -> None:
        self.group_replace = bool(checked)
        self._schedule_save()

    def save_current_as_group(self) -> None:
        if not self.tiles:
            self.status.showMessage("先打开几个文件夹，再存为组合", 4000)
            return
        dialog = GroupEditorDialog(
            self,
            "把当前文件夹存为组合",
            f"组合 {len(self.groups) + 1}",
            [tile.current_path for tile in self.tiles],
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self.groups.append(dialog.result_group())
        self._schedule_save()
        self.status.showMessage(f"已固定「{self.groups[-1]['name']}」", 4000)

    def new_group(self) -> None:
        dialog = GroupEditorDialog(self, "新建常用组合", f"组合 {len(self.groups) + 1}")
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self.groups.append(dialog.result_group())
        self._schedule_save()
        self.status.showMessage(f"已固定「{self.groups[-1]['name']}」", 4000)

    def manage_groups(self) -> None:
        dialog = GroupsDialog(self, self.groups)
        dialog.exec()
        if dialog.changed:
            self.groups = dialog.groups
            self._schedule_save()
            self.status.showMessage(f"常用组合已更新，共 {len(self.groups)} 个", 3000)

    def _set_sort(self, key: str, desc: bool) -> None:
        self.sort_key = key
        self.sort_desc = desc
        for (k, d), action in self._sort_actions.items():
            action.setChecked(k == key and d == desc)
        arrow = "↑" if not desc else "↓"
        self.sort_btn.setText(f"排序：{'名称' if key == 'name' else '日期'} {arrow}")
        for tile in self.tiles:
            tile.set_sort(key, desc)
        self._schedule_save()

    def _set_cols_lock(self, value: int) -> None:
        self.cols_lock = value
        for key, action in self._cols_actions.items():
            action.setChecked(key == value)
        self.cols_btn.setText(f"列数：{value}" if value else "列数：自动")
        self._last_layout_key = None
        self._schedule_reflow()
        self._schedule_save()

    def _schedule_reflow(self) -> None:
        self._reflow_timer.start()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        """文件快捷键走 keyPressEvent，避免 QShortcut 抢掉地址栏/筛选框的编辑按键。"""
        if isinstance(QApplication.focusWidget(), QLineEdit):
            super().keyPressEvent(event)
            return
        key = event.key()
        ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if key == Qt.Key.Key_Backspace and not ctrl and not shift:
            self._active_call("go_up")
            event.accept()
            return
        if ctrl and shift and key == Qt.Key.Key_V:
            self.add_from_clipboard()
            event.accept()
            return
        operation = None
        if key == Qt.Key.Key_Delete and not ctrl:
            operation = "delete"
        elif key == Qt.Key.Key_F2:
            operation = "rename"
        elif ctrl and key == Qt.Key.Key_C:
            operation = "copy"
        elif ctrl and key == Qt.Key.Key_X:
            operation = "cut"
        elif ctrl and key == Qt.Key.Key_V and not shift:
            operation = "paste"
        elif ctrl and key == Qt.Key.Key_A:
            operation = "select_all"
        if operation:
            self._file_shortcut(operation)
            event.accept()
            return
        super().keyPressEvent(event)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._schedule_reflow()

    def eventFilter(self, obj, event):  # noqa: N802
        if obj is getattr(self, "_content_viewport", None) and event.type() == QEvent.Type.Resize:
            self._schedule_reflow()
        if obj is getattr(self, "_tool_viewport", None) and event.type() == QEvent.Type.Wheel:
            bar = self.tool_scroll.horizontalScrollBar()
            bar.setValue(bar.value() - event.angleDelta().y())
            return True
        return super().eventFilter(obj, event)

    def _reflow(self) -> None:
        """核心自适应：按视口宽度算列数，按视口高度算卡片高度。"""
        count = len(self.tiles)
        self.stack.setCurrentIndex(0 if count else 1)
        self._update_counter()
        if count == 0:
            self._last_layout_key = None
            return

        viewport = self.scroll.viewport().size()
        gap = self.grid.spacing()
        avail_w = max(160, viewport.width())
        avail_h = max(120, viewport.height())

        if self.mode == "single":
            cols, rows = 1, 1
            height = avail_h
        else:
            auto_cols = max(1, min(count, (avail_w + gap) // (self.min_tile_width + gap)))
            cols = min(count, self.cols_lock) if self.cols_lock else auto_cols
            rows = (count + cols - 1) // cols
            min_h = 250
            if rows * min_h + gap * (rows - 1) <= avail_h:
                height = (avail_h - gap * (rows - 1)) // rows
            else:
                height = min_h

        key = (count, cols, rows, height, self.mode, self._active, avail_w)
        if key == self._last_layout_key:
            return
        self._last_layout_key = key

        # 列拉伸先归零再按当前列数分配，保证每列等宽
        self._max_cols = max(self._max_cols, cols)
        for c in range(self._max_cols):
            self.grid.setColumnStretch(c, 0)
        for c in range(cols):
            self.grid.setColumnStretch(c, 1)

        for tile in self.tiles:
            self.grid.removeWidget(tile)

        for i, tile in enumerate(self.tiles):
            if self.mode == "single" and i != self._active:
                tile.hide()
                continue
            tile.show()
            if self.mode == "single":
                row, col = 0, 0
            else:
                row, col = divmod(i, cols)
            self.grid.addWidget(tile, row, col)
            tile.setFixedHeight(height)

        total_h = rows * height + gap * (rows - 1)
        self.grid_host.setMinimumHeight(total_h)

    def _update_counter(self) -> None:
        self.counter.setText(f"已打开 {len(self.tiles)} 个文件夹")
        # 窗口窄的时候把计数让位给按钮，避免工具栏被挤爆
        self.counter.setVisible(self.width() >= 880)

    # ================================================================== 菜单
    def _show_tab_menu(self, item: TabItem, global_pos: QPoint) -> None:
        index = self.tab_strip.index_of(item)
        menu = QMenu(self)
        if index >= 0:
            tile = self.tiles[index]
            act_activate = QAction("切换到该文件夹", menu)
            act_activate.triggered.connect(lambda: self._set_active(index))
            act_explorer = QAction("在资源管理器中打开", menu)
            act_explorer.triggered.connect(lambda: open_in_explorer(tile.current_path))
            act_copy = QAction("复制路径", menu)
            act_copy.triggered.connect(
                lambda: QApplication.clipboard().setText(tile.current_path)
            )
            act_close = QAction("关闭", menu)
            act_close.triggered.connect(lambda: self.remove_tile(tile))
            act_others = QAction("关闭其他", menu)
            act_others.triggered.connect(
                lambda: (self._set_active(index), self.close_others())
            )
            menu.addAction(act_activate)
            menu.addAction(act_explorer)
            menu.addAction(act_copy)
            menu.addSeparator()
            menu.addAction(act_close)
            menu.addAction(act_others)
            menu.addSeparator()

        act_add = QAction("添加文件夹…", menu)
        act_add.triggered.connect(self.add_folder_dialog)
        act_paste = QAction("从剪贴板批量添加路径", menu)
        act_paste.triggered.connect(self.add_from_clipboard)
        act_all = QAction("全部关闭", menu)
        act_all.triggered.connect(self.close_all)
        menu.addAction(act_add)
        menu.addAction(act_paste)
        menu.addAction(act_all)
        menu.exec(global_pos)

    # ================================================================== 拖拽
    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        paths: list[str] = []
        for url in event.mimeData().urls():
            local = url.toLocalFile()
            if not local:
                continue
            if os.path.isdir(local):
                paths.append(local)
            elif os.path.isfile(local):
                paths.append(os.path.dirname(local))
        seen: set[str] = set()
        added = 0
        for path in paths:
            key = os.path.normcase(path)
            if key in seen:
                continue
            seen.add(key)
            if self.add_folder(path, activate=added == 0):
                added += 1
        if added:
            self.status.showMessage(f"已添加 {added} 个文件夹", 3000)
        event.acceptProposedAction()

    # ================================================================== 持久化
    def _schedule_save(self) -> None:
        self._save_timer.start()

    @staticmethod
    def _tab_key(entry: dict) -> str:
        value = entry.get("path") or entry.get("root") or ""
        return os.path.normcase(value) if isinstance(value, str) else ""

    def _persist(self) -> None:
        geometry = bytes(self.saveGeometry().toBase64()).decode("ascii")
        tabs = [
            {
                "root": tile.root_path,
                "path": tile.current_path,
                "view_mode": tile.view_mode,
            }
            for tile in self.tiles
        ]
        seen = {os.path.normcase(tab["path"]) for tab in tabs}
        for entry in self._unavailable_tabs:
            key = self._tab_key(entry)
            if key and key not in seen:
                tabs.append(entry)
                seen.add(key)
        save_state(
            {
                "folders": [tile.root_path for tile in self.tiles],
                "tabs": tabs,
                "sort_key": self.sort_key,
                "sort_desc": self.sort_desc,
                "view_mode": self.default_view_mode,
                "active": max(0, self._active),
                "mode": self.mode,
                "min_tile_width": self.min_tile_width,
                "layout_cols": self.cols_lock,
                "groups": self.groups,
                "group_replace": self.group_replace,
                "geometry": geometry,
                "maximized": self.isMaximized(),
            }
        )

    def _restore_session(self) -> None:
        geometry = self._state.get("geometry") or ""
        if geometry:
            self.restoreGeometry(QByteArray.fromBase64(geometry.encode("ascii")))
        else:
            screen = QGuiApplication.primaryScreen()
            width, height = 1280, 800
            if screen is not None:
                rect = screen.availableGeometry()
                width = min(1280, int(rect.width() * 0.78))
                height = min(820, int(rect.height() * 0.78))
            self.resize(width, height)

        entries = self._state.get("tabs")
        if not isinstance(entries, list) or not entries:
            entries = [
                {"root": p, "path": p} for p in self._state.get("folders", [])
            ]
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            root = entry.get("root")
            path = entry.get("path") or root
            target = path if isinstance(path, str) and os.path.isdir(path) else None
            if target is None and isinstance(root, str) and os.path.isdir(root):
                target = root
            if target:
                if self.add_folder(target, activate=False):
                    view_mode = entry.get("view_mode")
                    if view_mode in ("list", "details"):
                        self.tiles[-1].set_view_mode(view_mode)
            else:
                key = self._tab_key(entry)
                if key and all(self._tab_key(item) != key for item in self._unavailable_tabs):
                    self._unavailable_tabs.append(
                        {
                            "root": root if isinstance(root, str) else "",
                            "path": path if isinstance(path, str) else "",
                            "view_mode": entry.get("view_mode", "list"),
                        }
                    )

        self.cols_btn.setText(f"列数：{self.cols_lock}" if self.cols_lock else "列数：自动")
        arrow = "↑" if not self.sort_desc else "↓"
        self.sort_btn.setText(f"排序：{'名称' if self.sort_key == 'name' else '日期'} {arrow}")
        if self.tiles:
            active = int(self._state.get("active", 0) or 0)
            self._set_active(min(active, len(self.tiles) - 1), scroll=False)
        self._schedule_reflow()
        if self._unavailable_tabs:
            self.status.showMessage(
                f"{len(self._unavailable_tabs)} 个上次打开的文件夹当前不可用，已保留记录",
                6000,
            )
        if self._state.get("maximized"):
            self.showMaximized()

    def closeEvent(self, event) -> None:  # noqa: N802
        self._persist()
        super().closeEvent(event)
