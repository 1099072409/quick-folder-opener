"""主窗口：Edge 风格标签条 + 自适应平铺网格。"""

from __future__ import annotations

import os

from PySide6.QtCore import QByteArray, QDir, QEvent, QObject, QPoint, Qt, QTimer
from PySide6.QtGui import QAction, QFont, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QDockWidget,
    QFrame,
    QDialog,
    QButtonGroup,
    QFileSystemModel,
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

import autostart
import backup
import audit
import clipboard_win
import shortcuts
import fileops
from backup_dialog import BackupDialog
from folder_picker import pick_folders
from groups import GroupEditorDialog, GroupsDialog, normalize_groups
from properties import PropertiesDialog
from shortcut_panel import ShortcutPanel
import hotkey as hotkey_mod
import shellmenu
import shellops
import usage
from infopanel import InfoPanel
from transfer_queue import TransferQueue
import store
import undo
import theme
from store import save_state
from tabs import TabItem, TabStrip
from tile import FolderTile, normalize_dir


ROW_RATIO = 0.75  # 2 行起每张卡片的高度 = 视口高度 × 这个比例，其余靠滚动
# 列数按窗口宽度自然算，行数不限（超出滚动），所以这里没有「最多几张」的硬上限


class Workspace:
    """一个组：若干平铺的文件夹卡片 + 组内当前激活索引。"""

    def __init__(self, name: str) -> None:
        self.name = name
        self.tiles: list[FolderTile] = []
        self.active = 0
        self.unavailable: list[dict] = []


class _MouseNavFilter(QObject):
    """应用级鼠标事件：左键点卡片任意位置激活它；侧键 4/5 后退/前进。"""

    def __init__(self, window: "MainWindow") -> None:
        super().__init__(window)
        self.window = window

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        etype = event.type()
        if etype not in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
            return False
        button = event.button()

        # 左键按下：落在哪张卡片上就把蓝框切过去（含空白处、标题栏、地址栏）
        if etype == QEvent.Type.MouseButtonPress and button == Qt.MouseButton.LeftButton:
            tile = self.window._tile_at(event.globalPosition().toPoint(), fallback=False)
            if tile is not None and tile is not self.window._active_tile():
                tile.activated.emit(tile)
            return False

        if button not in (Qt.MouseButton.BackButton, Qt.MouseButton.ForwardButton):
            return False
        if etype == QEvent.Type.MouseButtonRelease:
            return True  # 吞掉配对的释放事件，别让它落到视图上
        if QApplication.activeModalWidget() is not None:
            return False  # 有模态对话框时别在背后偷偷导航
        if QApplication.activePopupWidget() is not None:
            return False  # 菜单/下拉打开时不导航
        tile = self.window._tile_at(event.globalPosition().toPoint())
        if tile is None:
            return False
        if tile is not self.window._active_tile():
            tile.activated.emit(tile)
        before = tile.current_path
        if button == Qt.MouseButton.BackButton:
            tile.go_back()
            if tile.current_path == before:
                self.window.status.showMessage("已经是最早的位置", 2000)
        else:
            tile.go_forward()
            if tile.current_path == before:
                self.window.status.showMessage("已经是最新的位置", 2000)
        return True


class MainWindow(QMainWindow):
    def __init__(self, state: dict) -> None:
        super().__init__()
        self._state = state
        self.workspaces: list[Workspace] = []
        self._ws_index = -1
        self._active = -1
        self.mode = state.get("mode", "tile")
        self.cols_lock = int(state.get("layout_cols", 0) or 0)
        # 布局模板：auto / cols:N / top1（上一下二）；预设只是给模式起个名字
        self.layout_mode = str(state.get("layout_mode") or "")
        if not self.layout_mode:
            self.layout_mode = f"cols:{self.cols_lock}" if self.cols_lock else "auto"
        self.layout_presets: list[dict] = [
            item for item in (state.get("layout_presets") or []) if isinstance(item, dict)
        ]
        self.groups: list[dict] = normalize_groups(state.get("groups"))
        self.transfer_tasks: list = []  # task_panel.TransferTask
        self.search_history: list[str] = list(state.get("search_history") or [])
        self.auto_tags: list[dict] = list(state.get("auto_tags") or [])
        self.column_widths: dict[str, list[int]] = {
            k: v for k, v in (state.get("column_widths") or {}).items() if isinstance(v, list)
        }
        self.thumb_size = int(state.get("thumb_size", 96) or 96)
        self.density = str(state.get("density", "cozy"))
        self.transfer_queue = TransferQueue(self)
        self.transfer_queue.changed.connect(self._on_queue_changed)
        self.tray: object | None = None
        self.minimize_to_tray = bool(state.get("minimize_to_tray", False))
        self.hotkey = hotkey_mod.GlobalHotkey(self)
        self._hotkey_enabled = bool(state.get("hotkey", False))
        self.undo_stack = undo.UndoStack()
        self.notes: dict[str, str] = {
            k: v for k, v in (state.get("notes") or {}).items() if isinstance(v, str)
        }
        self.columns: dict[str, bool] = {
            "size": True, "type": False, "date": True,
            **{k: bool(v) for k, v in (state.get("columns") or {}).items() if k in ("size", "type", "date")},
        }
        self.scenes: list[dict] = [
            scene for scene in (state.get("scenes") or []) if isinstance(scene, dict)
        ]
        self.tags: dict[str, dict] = {
            k: v for k, v in (state.get("tags") or {}).items() if isinstance(v, dict)
        }
        self.favorites = [p for p in (state.get("favorites") or []) if isinstance(p, str)]
        # 大小警戒线：{normcase 路径: {"bytes": n, "items": n}}
        self.link_nav = bool(state.get("link_nav", False))
        self.carousel_on = bool(state.get("carousel_on", False))
        self.carousel_seconds = int(state.get("carousel_seconds", 60) or 60)
        self.carousel_mode = str(state.get("carousel_mode") or "refresh")
        self._carousel_timer = QTimer(self)
        self._carousel_timer.timeout.connect(self._carousel_tick)
        self.size_alerts = {
            str(key): value
            for key, value in (state.get("size_alerts") or {}).items()
            if isinstance(value, dict)
        }
        self._recent_paths = [p for p in (state.get("recent_paths") or []) if isinstance(p, str)]
        self.sync_scroll = bool(state.get("sync_scroll", False))
        self._scroll_memory: dict[str, int] = dict(state.get("scroll_positions") or {})
        self._syncing_scroll = False
        self.sort_key = state.get("sort_key", "name")
        self.sort_desc = bool(state.get("sort_desc", False))
        self.default_view_mode = state.get("view_mode", "list")
        self._shortcuts: dict[str, QShortcut] = {}
        self._clipboard_paths: list[str] = []
        self._clipboard_cut = False
        self._closed_workspaces: list[dict] = []
        self._shortcut_panel: ShortcutPanel | None = None
        self._detached: list = []
        self._shelf = None
        self._help_dialog = None
        self.min_tile_width = int(state.get("min_tile_width", 340))
        self._max_cols = 1
        self._last_layout_key = None

        self.setWindowTitle("快捷文件夹打开")
        self.setWindowIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_DirIcon))
        self.setStyleSheet(
            theme.build_qss(
                self._state.get("style", "gruvbox-material"),
                self._state.get("font_size", 10),
            )
        )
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

        self._snapshot_timer = QTimer(self)
        self._snapshot_timer.setInterval(3600 * 1000)
        self._snapshot_timer.timeout.connect(self._auto_snapshot)

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(500)
        self._save_timer.timeout.connect(self._persist)

        self._build_ui()
        self._build_shortcuts()
        self._apply_open_mode()
        self._restore_session()
        self._refresh_bookmarks()
        self._refresh_snapshot_timer()
        self._refresh_carousel_timer()

        # 鼠标侧键（4 后退 / 5 前进）走应用级过滤器，卡片视图里任何位置都能触发
        self._mouse_nav = _MouseNavFilter(self)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self._mouse_nav)

    # ================================================================== 组
    @property
    def current_workspace(self) -> Workspace | None:
        if 0 <= self._ws_index < len(self.workspaces):
            return self.workspaces[self._ws_index]
        return None

    @property
    def tiles(self) -> list[FolderTile]:
        workspace = self.current_workspace
        return workspace.tiles if workspace else []

    # ================================================================== 构建
    def _build_ui(self) -> None:
        central = QWidget(self)
        central.setObjectName("Root")
        outer = QVBoxLayout(central)
        outer.setContentsMargins(8, 6, 8, 6)
        outer.setSpacing(6)

        # ---------- 标签条 ----------
        self.tab_strip = TabStrip(central)
        self.tab_strip.orderChanged.connect(self._on_tab_order_changed)
        self.tab_strip.activated.connect(self._on_group_tab_activated)
        self.tab_strip.closeRequested.connect(self._on_group_tab_close)
        self.tab_strip.contextRequested.connect(self._show_group_tab_menu)
        self.tab_strip.addRequested.connect(self.new_group_dialog)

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
        self.tool_scroll.setFixedHeight(34)
        self._tool_viewport = self.tool_scroll.viewport()
        self._tool_viewport.installEventFilter(self)
        self.tool_host = QWidget()
        self.tool_host.setObjectName("ToolHost")
        tool_row = QHBoxLayout(self.tool_host)
        tool_row.setContentsMargins(0, 0, 0, 0)
        tool_row.setSpacing(6)
        self.tool_scroll.setWidget(self.tool_host)

        btn_add = self._tool_button("＋  添加文件夹", "选择要打开的文件夹（Ctrl+T）")
        btn_add.setObjectName("Primary")
        btn_add.clicked.connect(self.add_folder_dialog)
        self.groups_btn = self._tool_button("★ 常用", "固定的文件夹组合，点一下全部打开")
        self.groups_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.groups_menu = QMenu(self.groups_btn)
        self.groups_menu.aboutToShow.connect(self._rebuild_groups_menu)
        self.groups_btn.setMenu(self.groups_menu)

        btn_backup = self._tool_button("⇅ 备份", "本地快照 + WebDAV 在线备份 / 恢复")
        btn_backup.clicked.connect(self.open_backup_dialog)
        btn_refresh = self._tool_button("↻", "刷新所有卡片（F5）")
        btn_refresh.clicked.connect(self.refresh_all)
        btn_close_all = self._tool_button("✕", "关闭所有已打开的文件夹")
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
        for label, value in (
            ("自动（按窗口宽度）", 0),
            ("1 列", 1),
            ("2 列", 2),
            ("3 列", 3),
            ("4 列", 4),
            ("5 列", 5),
        ):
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

        self.settings_btn = self._tool_button("设置", "开机启动 / 配置目录")
        self.settings_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.settings_menu = QMenu(self.settings_btn)
        self.settings_menu.aboutToShow.connect(self._rebuild_settings_menu)
        self.settings_btn.setMenu(self.settings_menu)

        self.shortcut_btn = self._tool_button("?", "点开：使用说明（F1）　悬停：快捷键一览")
        # #Tool 的 padding 是 5px 10px，24px 宽的按钮会把「?」挤掉，这里单独归零
        self.shortcut_btn.setStyleSheet("QToolButton { padding: 0px; }")
        self.shortcut_btn.setFixedSize(24, 26)
        self.shortcut_btn.setCursor(Qt.CursorShape.ArrowCursor)
        self.shortcut_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.shortcut_btn.installEventFilter(self)

        self.counter = QLabel("已打开 0 个文件夹", bar)
        self.counter.setObjectName("Counter")

        def separator() -> QFrame:
            line = QFrame(self.tool_host)
            line.setObjectName("ToolSep")
            line.setFixedHeight(18)
            return line

        tool_row.addWidget(btn_add)
        tool_row.addWidget(separator())
        tool_row.addWidget(self.groups_btn)
        tool_row.addWidget(btn_backup)
        tool_row.addWidget(separator())
        tool_row.addWidget(btn_refresh)
        tool_row.addWidget(btn_close_all)
        tool_row.addWidget(separator())
        tool_row.addWidget(self.btn_tile)
        tool_row.addWidget(self.btn_single)
        tool_row.addWidget(separator())
        tool_row.addWidget(self.cols_btn)
        tool_row.addWidget(self.sort_btn)
        tool_row.addStretch(1)

        bar_layout.addWidget(self.tool_scroll, 1)
        # 「设置」「?」不放进可横向滚动的工具条：窗口窄的时候滚出去就点不到了
        bar_layout.addWidget(self.settings_btn, 0)
        bar_layout.addWidget(self.shortcut_btn, 0)
        bar_layout.addWidget(self.counter, 0)

        # ---------- 右侧信息栏 ----------
        self.info_panel = InfoPanel(self)
        self.info_dock = QDockWidget("信息", self)
        self.info_dock.setObjectName("InfoDock")
        self.info_dock.setWidget(self.info_panel)
        self.info_dock.setAllowedAreas(
            Qt.DockWidgetArea.RightDockWidgetArea | Qt.DockWidgetArea.LeftDockWidgetArea
        )
        self.info_dock.hide()
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.info_dock)

        # ---------- 内容区 ----------
        self.stack = QStackedWidget(central)
        self.scroll = QScrollArea(self.stack)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._content_viewport = self.scroll.viewport()
        self._content_viewport.installEventFilter(self)

        # 卡片画布：没有 QGridLayout，位置由 cardlayout 按列数流式算，
        # 大小由用户拖右下角抓手定；这样「改大小」不会和布局打架。
        self.grid_host = QWidget()
        self.grid_host.setObjectName("GridHost")
        self.scroll.setWidget(self.grid_host)

        import cardlayout

        self.card_layout = cardlayout.CardLayout(self, self.grid_host)

        self.empty_page = self._build_empty_page()
        self.stack.addWidget(self.scroll)
        self.stack.addWidget(self.empty_page)

        outer.addWidget(self.tab_strip)
        outer.addWidget(bar)

        # ---------- 书签栏（没有收藏时自动隐藏） ----------
        from bookmark_bar import BookmarkBar

        self.bookmark_bar = BookmarkBar(central)
        self.bookmark_bar.openPath.connect(lambda path: self.add_folder(path, activate=True))
        self.bookmark_bar.removePath.connect(self._remove_bookmark)
        outer.addWidget(self.bookmark_bar)
        outer.addWidget(self.stack, 1)
        self.setCentralWidget(central)

        self.status = self.statusBar()
        self.status.setSizeGripEnabled(False)
        # 常驻、定高：以前「有提示才显示」，一来一去把内容区高度挤得变来变去，
        # 卡片跟着重排，最后一行文件就时有时无。
        self.status.setFixedHeight(24)
        self.status.messageChanged.connect(self._on_status_message)
        self.status.setVisible(True)
        self.status.showMessage("拖入文件夹，或点击 ＋ 添加", 4000)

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

    def _shortcut_targets(self) -> dict:
        """键位表 → 真正的动作。key 与 shortcuts.DEFAULTS 对应。"""
        return {
            "new_group": self.new_group_dialog,
            "add_folder": self.add_folder_dialog,
            "reopen_group": self.reopen_last_closed_group,
            "close_group": self.close_active,
            "close_all": self.close_all,
            "next_group": self.next_tab,
            "prev_group": self.prev_tab,
            "refresh": self.refresh_active,
            "refresh_all": self.refresh_all,
            "search": lambda: self.open_search_dialog(None),
            "everything": self.open_smart_folders,
            "palette": self.open_command_palette,
            "filter": self.focus_active_filter,
            "address": self.focus_active_address,
            "back": lambda: self._active_call("go_back"),
            "forward": lambda: self._active_call("go_forward"),
            "up": lambda: self._active_call("go_up"),
            "new_folder": lambda: self._file_shortcut("new_folder"),
            "properties": lambda: self._file_shortcut("properties"),
            "info_panel": self.toggle_info_panel,
            "help": self.open_help,
            "sibling_prev": lambda: self._active_call("jump_sibling", -1),
            "sibling_next": lambda: self._active_call("jump_sibling", 1),
        }

    def _build_shortcuts(self) -> None:
        """按 shortcuts.py 里的表建 QShortcut，用户改过的键位会覆盖默认值。"""
        mapping = shortcuts.load(self._state)
        targets = self._shortcut_targets()
        for key, sequence in mapping.items():
            action = targets.get(key)
            if action is None or not sequence:
                continue
            try:
                shortcut = QShortcut(QKeySequence(sequence), self)
            except Exception:  # noqa: BLE001  非法组合直接跳过
                continue
            shortcut.activated.connect(action)
            self._shortcuts[key] = shortcut

        # 组跳转固定 Ctrl+1…9，不开放修改（改坏了没法用键盘切组）
        for i in range(1, 10):
            shortcut = QShortcut(QKeySequence(f"Ctrl+{i}"), self)
            shortcut.activated.connect(lambda idx=i - 1: self._jump_to(idx))
            self._shortcuts[f"jump_{i}"] = shortcut

    def apply_shortcuts(self, mapping: dict[str, str]) -> None:
        """保存新键位并立刻生效，不用重启。"""
        for shortcut in self._shortcuts.values():
            try:
                shortcut.setEnabled(False)
                shortcut.deleteLater()
            except RuntimeError:
                pass
        self._shortcuts.clear()
        shortcuts.store(self._state, mapping)
        self._persist_now()
        self._build_shortcuts()
        self.status.showMessage("快捷键已更新", 3000)

    def open_shortcuts_dialog(self) -> None:
        from shortcuts_dialog import ShortcutsDialog

        ShortcutsDialog(self._state, self).exec()

    def open_help(self, topic_id: str | None = None) -> None:
        """使用说明窗口。非模态，可以一边看一边回主窗口点。"""
        from helpdialog import HelpDialog

        dialog = getattr(self, "_help_dialog", None)
        if dialog is None:
            dialog = HelpDialog(self, topic_id)
            self._help_dialog = dialog
        elif topic_id:
            dialog.show_topic(topic_id)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        dialog.focus_search()

    # ================================================================== 组
    @property
    def _next_group_name(self) -> str:
        existing = {ws.name for ws in self.workspaces}
        index = 1
        while f"组 {index}" in existing:
            index += 1
        return f"组 {index}"

    def _unique_group_name(self, base: str) -> str:
        existing = {ws.name for ws in self.workspaces}
        base = (base or "组").strip() or "组"
        if base not in existing:
            return base
        index = 2
        while f"{base} ({index})" in existing:
            index += 1
        return f"{base} ({index})"

    def _create_workspace(self, name: str, switch: bool = True) -> Workspace:
        workspace = Workspace(name)
        self.workspaces.append(workspace)
        self.tab_strip.add_tab(workspace)
        if switch:
            self._ws_index = len(self.workspaces) - 1
            self._active = -1
            self.tab_strip.set_active(self._ws_index)
            self._last_layout_key = None
            self._reflow()
            self._update_counter()
            self._schedule_save()
        return workspace

    def _switch_workspace(self, index: int, force: bool = False) -> None:
        if not (0 <= index < len(self.workspaces)):
            return
        if index == self._ws_index and not force:
            if self.tiles:
                self._set_active(self._active, scroll=False)
            return
        previous = self.current_workspace
        if previous is not None:
            for tile in previous.tiles:
                tile.hide()
        self._ws_index = index
        workspace = self.workspaces[index]
        if workspace.tiles:
            self._active = max(0, min(workspace.active, len(workspace.tiles) - 1))
        else:
            self._active = -1
        self.tab_strip.set_active(index)
        self._last_layout_key = None
        self._reflow()
        if workspace.tiles:
            for i, tile in enumerate(workspace.tiles):
                tile.set_active(i == self._active)
        elif workspace.unavailable:
            self.status.showMessage(f"「{workspace.name}」里的文件夹当前都不可用", 5000)
        self._update_counter()
        self._schedule_save()

    def _update_tab_tooltip(self, workspace: Workspace) -> None:
        try:
            index = self.workspaces.index(workspace)
        except ValueError:
            return
        if 0 <= index < len(self.tab_strip.items):
            self.tab_strip.update_title(self.tab_strip.items[index])

    def _connect_tile(self, tile: FolderTile) -> None:
        tile.closeRequested.connect(self.remove_tile)
        tile.activated.connect(self._on_tile_activated)
        tile.pathChanged.connect(self._on_tile_path_changed)
        tile.operationRequested.connect(lambda op, t=tile: self._run_file_op(op, t))
        tile.path_bar.moveRequested.connect(self._move_paths_to)
        tile.path_bar.treeRequested.connect(lambda t=tile: self.open_dir_tree(t))
        tile.navigated.connect(lambda new, old, t=tile: self._on_tile_navigated(t, new, old))
        tile.sortRequested.connect(lambda key, desc, t=tile: t.set_sort(key, desc))
        tile.viewModeChanged.connect(self._on_tile_view_mode_changed)
        tile.notice.connect(lambda message: self.status.showMessage(message, 4500))
        tile.searchRequested.connect(self.open_search_dialog)
        tile.openGroupRequested.connect(self._open_in_new_group)
        tile.view.selectionModel().selectionChanged.connect(lambda *_: self._refresh_info_panel())
        tile.view.verticalScrollBar().valueChanged.connect(
            lambda _value, t=tile: self._on_tile_scrolled(t)
        )

    def open_folders_as_new_group(self, paths: list[str]) -> Workspace | None:
        return self.open_paths_as_new_group(self._next_group_name(), paths)

    def new_group_dialog(self) -> None:
        tile = self._active_tile()
        start = tile.current_path if tile else QDir.homePath()
        paths = pick_folders(self, start, "新建组：选择文件夹（可多选）")
        if paths:
            self.open_paths_as_new_group(self._next_group_name(), paths)

    def open_paths_as_new_group(self, name: str, paths: list[str]) -> Workspace | None:
        folders = [normalize_dir(p) for p in paths if p and os.path.isdir(p)]
        if not folders:
            self.status.showMessage("没有可打开的文件夹", 3000)
            return None
        workspace = self._create_workspace(self._unique_group_name(name), switch=False)
        self._ws_index = len(self.workspaces) - 1
        self._active = -1
        self.tab_strip.set_active(self._ws_index)
        self._last_layout_key = None
        self._reflow()
        first = True
        for folder in folders:
            self.add_folder(folder, activate=first)
            first = False
        if not workspace.tiles:
            self._remove_workspace(self._ws_index)
            return None
        return workspace

    # ================================================================== 增删
    def add_folder_dialog(self) -> None:
        tile = self._active_tile()
        start = tile.current_path if tile else QDir.homePath()
        paths = pick_folders(self, start, "添加文件夹到当前组（可多选）")
        if not paths:
            return
        added = 0
        for path in paths:
            if self.add_folder(path, activate=added == 0):
                added += 1
        if len(paths) > 1:
            self.status.showMessage(f"已添加 {added} 个文件夹", 3500)

    def add_folder(self, path: str, activate: bool = True) -> bool:
        if not path or not os.path.isdir(path):
            self.status.showMessage(f"不是有效文件夹：{path}", 4000)
            return False

        norm = normalize_dir(path)
        workspace = self.current_workspace
        if workspace is None:
            workspace = self._create_workspace(self._next_group_name(), switch=False)
            self._ws_index = len(self.workspaces) - 1
            self._active = -1
            self.tab_strip.set_active(self._ws_index)

        # 同一路径允许重复打开（比如同一目录的两个子目录对照看），不做去重
        same_count = sum(
            1
            for tile in workspace.tiles
            if os.path.normcase(tile.root_path) == os.path.normcase(norm)
        )

        tile = FolderTile(
            norm,
            self.model,
            self.grid_host,
            sort_key=self.sort_key,
            sort_desc=self.sort_desc,
            view_mode=self.default_view_mode,
        )
        self._connect_tile(tile)
        workspace.tiles.append(tile)
        workspace.unavailable = [
            entry
            for entry in workspace.unavailable
            if self._tab_key(entry) != os.path.normcase(norm)
        ]
        self._update_tab_tooltip(workspace)
        # QFileSystemModel 只有 setRootPath 之后才会真正扫描并监听该目录
        self.model.setRootPath(norm)

        if activate:
            self._set_active(len(workspace.tiles) - 1)
        self._last_layout_key = None
        self._schedule_reflow()
        self._apply_tile_skin(tile)  # 新卡片也要吃到形态描边/行高
        self._apply_preview_scale(tile)
        self._apply_notes(tile)
        tile.set_visible_columns(self.columns)
        tile.set_thumb_size(self.thumb_size)
        tile.set_show_folder_size(bool(self._state.get("show_folder_size", True)))
        QTimer.singleShot(700, lambda t=tile: self._restore_scroll(t))
        self._schedule_save()
        usage.record(norm)   # 记「常打开」，推荐组合要用
        if same_count:
            self.status.showMessage(
                f"已再次打开（同路径第 {same_count + 1} 张）：{norm}", 3000
            )
        else:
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
        # 列表视图和缩略图视图各有一个拖放过滤器，哪个在传都算忙
        filters = getattr(tile, "_dnd_filters", None) or []
        single = getattr(tile, "_dnd_filter", None)
        if single is not None and single not in filters:
            filters = list(filters) + [single]
        for drop_filter in filters:
            try:
                if drop_filter is not None and drop_filter._busy():
                    return True
            except RuntimeError:
                continue
        return False

    def remove_tile(self, tile: FolderTile) -> None:
        workspace = self.current_workspace
        if workspace is None or tile not in workspace.tiles:
            return
        if self._tile_busy(tile):
            self.status.showMessage("该卡片正在复制/移动文件，请等完成后再关闭", 4000)
            return
        index = workspace.tiles.index(tile)
        workspace.tiles.pop(index)

        tile.setParent(None)
        tile.deleteLater()

        if workspace.tiles:
            workspace.active = min(index, len(workspace.tiles) - 1)
            self._active = workspace.active
            self._set_active(workspace.active, scroll=False)
            self._update_tab_tooltip(workspace)
            # 卡片数变了必须重排：否则剩下的卡片还停在原来的列宽上
            self._last_layout_key = None
            self._schedule_reflow()
            self._schedule_save()
        else:
            self._active = -1
            if workspace.unavailable:
                self.status.showMessage(f"「{workspace.name}」里的文件夹当前都不可用", 5000)
                self._last_layout_key = None
                self._schedule_reflow()
                self._update_counter()
                self._update_tab_tooltip(workspace)
                self._schedule_save()
            else:
                self._remove_workspace(self._ws_index, delete_tiles=False, remember=False)

    def _workspace_snapshot(self, workspace: Workspace) -> dict:
        tabs = [
            {
                "root": tile.root_path,
                "path": tile.current_path,
                "view_mode": tile.view_mode,
            }
            for tile in workspace.tiles
        ]
        seen = {os.path.normcase(tab["path"]) for tab in tabs}
        for entry in workspace.unavailable:
            key = self._tab_key(entry)
            if key and key not in seen:
                tabs.append(entry)
                seen.add(key)
        return {
            "name": workspace.name,
            "active": (
                max(0, min(workspace.active, len(workspace.tiles) - 1))
                if workspace.tiles
                else 0
            ),
            "tabs": tabs,
        }

    def _remove_workspace(
        self, index: int, delete_tiles: bool = True, remember: bool = True
    ) -> None:
        if not (0 <= index < len(self.workspaces)):
            return
        workspace = self.workspaces[index]
        if delete_tiles:
            if any(self._tile_busy(tile) for tile in workspace.tiles):
                self.status.showMessage("该组有卡片正在复制/移动文件，请等完成后再关闭", 4000)
                return
            if remember:
                snapshot = self._workspace_snapshot(workspace)
                if snapshot["tabs"]:
                    self._closed_workspaces.append(snapshot)
                    self._closed_workspaces = self._closed_workspaces[-10:]
            for tile in list(workspace.tiles):
                tile.setParent(None)
                tile.deleteLater()
            workspace.tiles.clear()

        if 0 <= index < len(self.tab_strip.items):
            self.tab_strip.remove_tab(self.tab_strip.items[index])
        self.workspaces.pop(index)

        if not self.workspaces:
            self._ws_index = -1
            self._active = -1
            self._last_layout_key = None
            self._reflow()
            self._update_counter()
            self._schedule_save()
            self.status.showMessage("已全部关闭，拖入文件夹或点击 ＋ 继续", 4000)
            return

        if index < self._ws_index:
            self._ws_index -= 1
        elif index == self._ws_index:
            self._ws_index = min(index, len(self.workspaces) - 1)
        self._switch_workspace(self._ws_index, force=True)

    def close_active(self) -> None:
        if self.current_workspace is not None:
            self._remove_workspace(self._ws_index)

    def close_others(self) -> None:
        keep = self.current_workspace
        if keep is None:
            return
        others = [ws for ws in self.workspaces if ws is not keep]
        if any(self._tile_busy(tile) for ws in others for tile in ws.tiles):
            self.status.showMessage("有组正在复制/移动文件，请等完成后再关闭", 4000)
            return
        for workspace in list(self.workspaces):
            if workspace is not keep:
                self._remove_workspace(self.workspaces.index(workspace))
        if keep in self.workspaces:
            self._ws_index = self.workspaces.index(keep)
            self._switch_workspace(self._ws_index, force=True)

    def close_all(self) -> None:
        if any(self._tile_busy(tile) for ws in self.workspaces for tile in ws.tiles):
            self.status.showMessage("有组正在复制/移动文件，请等完成后再全部关闭", 4000)
            return
        for workspace in self.workspaces:
            snapshot = self._workspace_snapshot(workspace)
            if snapshot["tabs"]:
                self._closed_workspaces.append(snapshot)
        self._closed_workspaces = self._closed_workspaces[-10:]
        for workspace in self.workspaces:
            for tile in list(workspace.tiles):
                tile.setParent(None)
                tile.deleteLater()
            workspace.tiles.clear()
        self.workspaces.clear()
        self.tab_strip.clear()
        self._ws_index = -1
        self._active = -1
        self._last_layout_key = None
        self._reflow()
        self._update_counter()
        self._schedule_save()
        self.status.showMessage("已全部关闭，拖入文件夹或点击 ＋ 继续", 4000)

    def reopen_last_closed_group(self) -> None:
        if not self._closed_workspaces:
            self.status.showMessage("没有可重新打开的组", 3000)
            return
        snapshot = self._closed_workspaces.pop()
        entries = [e for e in snapshot.get("tabs", []) if isinstance(e, dict)]
        paths: list[str] = []
        missing: list[dict] = []
        for entry in entries:
            path = entry.get("path") or entry.get("root")
            if isinstance(path, str) and os.path.isdir(path):
                paths.append(path)
            else:
                missing.append(entry)
        if not paths:
            self.status.showMessage("上次关闭的组里的文件夹都不在了", 4000)
            return
        workspace = self.open_paths_as_new_group(snapshot.get("name", "组"), paths)
        if workspace is None:
            return
        for entry in entries:
            path = entry.get("path") or entry.get("root")
            if not isinstance(path, str):
                continue
            key = os.path.normcase(path)
            for tile in workspace.tiles:
                if os.path.normcase(tile.root_path) == key:
                    if entry.get("view_mode") in ("list", "details"):
                        tile.set_view_mode(entry["view_mode"])
                    break
        for entry in missing:
            key = self._tab_key(entry)
            if key and all(self._tab_key(item) != key for item in workspace.unavailable):
                workspace.unavailable.append(entry)
        try:
            active = int(snapshot.get("active", 0) or 0)
        except (TypeError, ValueError):
            active = 0
        if workspace.tiles:
            workspace.active = max(0, min(active, len(workspace.tiles) - 1))
            self._set_active(workspace.active, scroll=False)
        self._update_tab_tooltip(workspace)
        self.status.showMessage(f"已重新打开「{workspace.name}」", 3000)

    # ================================================================== 激活
    def _on_group_tab_activated(self, item: TabItem) -> None:
        index = self.tab_strip.index_of(item)
        if index >= 0:
            self._switch_workspace(index)

    def _on_group_tab_close(self, item: TabItem) -> None:
        index = self.tab_strip.index_of(item)
        if index >= 0:
            self._remove_workspace(index)

    def _on_tile_path_changed(self, tile: FolderTile) -> None:
        workspace = self.current_workspace
        if workspace and tile in workspace.tiles:
            self._update_tab_tooltip(workspace)

    def _on_tile_activated(self, tile: FolderTile) -> None:
        workspace = self.current_workspace
        if workspace and tile in workspace.tiles:
            self._set_active(workspace.tiles.index(tile))

    def _set_active(self, index: int, scroll: bool = True) -> None:
        workspace = self.current_workspace
        if workspace is None or not workspace.tiles:
            self._active = -1
            return
        index = max(0, min(index, len(workspace.tiles) - 1))
        workspace.active = index
        self._active = index
        for i, tile in enumerate(workspace.tiles):
            tile.set_active(i == index)
        self.tab_strip.set_active(self._ws_index)

        tile = workspace.tiles[index]
        self._update_counter()
        if self.mode == "single":
            self._last_layout_key = None
            self._schedule_reflow()
        # 故意不自动滚动：点哪张卡片就停在哪，不把整张卡片"拽"进视口
        self._schedule_save()

    def _on_tile_scrolled(self, tile) -> None:
        value = tile.view.verticalScrollBar().value()
        self._scroll_memory[os.path.normcase(tile.current_path)] = value
        if not self.sync_scroll or self._syncing_scroll:
            return
        self._syncing_scroll = True
        try:
            for other in self.tiles:
                if other is tile:
                    continue
                bar = other.view.verticalScrollBar()
                bar.setValue(min(value, bar.maximum()))
        finally:
            self._syncing_scroll = False

    def _restore_scroll(self, tile) -> None:
        value = self._scroll_memory.get(os.path.normcase(tile.current_path), 0)
        if value:
            bar = tile.view.verticalScrollBar()
            bar.setValue(min(value, bar.maximum()))

    def _set_sync_scroll(self, enabled: bool) -> None:
        self.sync_scroll = bool(enabled)
        self._schedule_save()
        self.status.showMessage(
            "已开启：滚动任意一张卡片，其它卡片跟着走" if enabled else "已关闭同步滚动",
            3000,
        )

    def _new_text_file(self) -> None:
        tile = self._active_tile()
        if tile is None:
            self.status.showMessage("先打开一个文件夹", 2500)
            return
        path = fileops.new_file(tile.current_path)
        self.undo_stack.push(undo.new_folder_action(path))
        tile.refresh()
        QTimer.singleShot(400, lambda: self._select_after_refresh(tile, [path]))
        self.status.showMessage(f"已新建：{os.path.basename(path)}", 2500)

    def set_thumb_size(self, size: int) -> None:
        self.thumb_size = int(size)
        for workspace in self.workspaces:
            for tile in workspace.tiles:
                tile.set_thumb_size(self.thumb_size)
        self._schedule_save()
        self.status.showMessage(f"缩略图尺寸：{size}px", 2000)

    def set_density(self, mode: str) -> None:
        self.density = "compact" if mode == "compact" else "cozy"
        for workspace in self.workspaces:
            for tile in workspace.tiles:
                self._apply_tile_skin(tile)
        self._schedule_save()
        self.status.showMessage(
            "密度：紧凑" if self.density == "compact" else "密度：舒适", 2000
        )

    def _permanent_delete(self) -> None:
        from PySide6.QtWidgets import QMessageBox

        tile = self._active_tile()
        paths = tile.selected_paths() if tile else []
        if not paths:
            self.status.showMessage("先选中要删除的项目", 2500)
            return
        confirm = QMessageBox.warning(
            self,
            "永久删除",
            f"将永久删除 {len(paths)} 项，不进回收站、无法撤销：\n\n"
            + "\n".join(os.path.basename(p) for p in paths[:8])
            + ("\n…" if len(paths) > 8 else ""),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return
        import shutil

        done = 0
        errors = []
        for path in paths:
            try:
                if os.path.isdir(path) and not os.path.islink(path):
                    shutil.rmtree(path)
                else:
                    os.remove(path)
                done += 1
            except OSError as exc:
                errors.append(f"{os.path.basename(path)}：{exc}")
        tile.refresh()
        tail = f"，{len(errors)} 项失败" if errors else ""
        self.status.showMessage(f"已永久删除 {done} 项{tail}", 4000)

    def undo_last(self) -> None:
        action = self.undo_stack.pop()
        if action is None:
            self.status.showMessage("没有可撤销的操作", 2500)
            return
        ok, message, paths = action.undo()
        self.refresh_all()
        if paths:
            tile = self._active_tile()
            if tile is not None:
                QTimer.singleShot(450, lambda: self._select_after_refresh(tile, paths))
        self.status.showMessage(message, 5000)
        if not ok:
            return

    def _on_tab_order_changed(self) -> None:
        """标签被拖动后，按标签顺序重排组，并保持当前组不变。"""
        order = [item.workspace for item in self.tab_strip.items]
        if len(order) != len(self.workspaces):
            return
        current = self.current_workspace
        self.workspaces = order
        self._ws_index = self.workspaces.index(current) if current in self.workspaces else 0
        self.tab_strip.set_active(self._ws_index)
        self._schedule_save()

    def _jump_to(self, index: int) -> None:
        if 0 <= index < len(self.workspaces):
            self._switch_workspace(index)

    def next_tab(self) -> None:
        if len(self.workspaces) > 1:
            self._switch_workspace((self._ws_index + 1) % len(self.workspaces))

    def prev_tab(self) -> None:
        if len(self.workspaces) > 1:
            self._switch_workspace((self._ws_index - 1) % len(self.workspaces))

    def _tile_at(self, global_pos, fallback: bool = True) -> FolderTile | None:
        """屏幕坐标下的卡片；fallback=True 时找不到就退回当前激活卡片。"""
        widget = QApplication.widgetAt(global_pos)
        while widget is not None:
            if isinstance(widget, FolderTile):
                return widget
            widget = widget.parentWidget()
        return self._active_tile() if fallback else None

    def _active_call(self, method: str, *args) -> None:
        if self._text_edit_has_focus():
            return
        if 0 <= self._active < len(self.tiles):
            getattr(self.tiles[self._active], method)(*args)

    def focus_active_filter(self) -> None:
        if 0 <= self._active < len(self.tiles):
            self.tiles[self._active].filter_edit.setFocus(Qt.FocusReason.ShortcutFocusReason)
            self.tiles[self._active].filter_edit.selectAll()

    def focus_active_address(self) -> None:
        tile = self._active_tile()
        if tile:
            tile.focus_address()

    def _on_tile_navigated(self, tile, new: str, old: str) -> None:
        """联动导航：一张卡片进了子目录，下一张跟到同名子目录。"""
        if new and new != old:
            usage.record(new)
        if not self.link_nav or getattr(self, "_linking", False):
            return
        tiles = list(self.tiles)
        if tile not in tiles:
            return
        index = tiles.index(tile)
        if index + 1 >= len(tiles):
            return
        partner = tiles[index + 1]
        try:
            rel = os.path.relpath(new, old)
        except ValueError:
            return
        if rel.startswith("..") or os.path.isabs(rel):
            return
        candidate = os.path.normpath(os.path.join(partner.current_path, rel))
        if not os.path.isdir(candidate):
            return
        self._linking = True
        try:
            partner.navigate(candidate)
        finally:
            self._linking = False

    def toggle_link_nav(self, enabled: bool) -> None:
        self.link_nav = bool(enabled)
        self._state["link_nav"] = self.link_nav
        self._persist_now()
        self.status.showMessage(
            "联动导航：开（A 进子目录，下一张跟到同名子目录）" if enabled else "联动导航：关",
            3000,
        )

    def show_only_paths(self, paths: list[str], root: str = "") -> None:
        """让某张卡片只显示这些路径（快照对比的「只看变化」）。"""
        target = None
        for candidate in self.tiles:
            if root and os.path.normcase(candidate.current_path) == os.path.normcase(root):
                target = candidate
                break
        if target is None:
            target = self._active_tile()
        if target is None:
            return
        target.set_only_paths(paths)
        self.status.showMessage(f"已只显示 {len(paths)} 项，右键「清除筛选」恢复", 4000)

    def open_today_changes(self) -> None:
        from report_dialogs import TodayDialog

        roots = []
        for workspace in self.workspaces:
            for tile in workspace.tiles:
                roots.append(tile.current_path)
        TodayDialog(roots, self).exec()

    def open_size_trend(self) -> None:
        from report_dialogs import SizeTrendDialog

        tile = self._active_tile()
        if tile is None:
            self.status.showMessage("先打开一个文件夹", 2500)
            return
        SizeTrendDialog(tile.current_path, self).exec()

    def open_export_list(self) -> None:
        from report_dialogs import ExportListDialog

        tile = self._active_tile()
        if tile is None:
            self.status.showMessage("先打开一个文件夹", 2500)
            return
        ExportListDialog(tile.current_path, self).exec()

    def open_checkup(self) -> None:
        from report_dialogs import CheckupDialog

        tile = self._active_tile()
        if tile is None:
            self.status.showMessage("先打开一个文件夹", 2500)
            return
        CheckupDialog(tile.current_path, self).exec()

    def open_net_place(self) -> None:
        from netplaces import NetPlaceDialog

        dialog = NetPlaceDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.target:
            return
        self.add_folder(dialog.target, activate=True)

    def open_bulk_folders(self) -> None:
        from bulkfolder import BulkFolderDialog

        tile = self._active_tile()
        if tile is None:
            self.status.showMessage("先打开一个文件夹", 2500)
            return
        dialog = BulkFolderDialog(tile.current_path, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        tile.refresh()
        if dialog.created:
            QTimer.singleShot(400, lambda: self._select_after_refresh(tile, dialog.created))
        self.status.showMessage(f"已创建 {len(dialog.created)} 个文件夹", 3000)

    def open_dir_tree(self, tile=None) -> None:
        """地址栏 ▾：弹出目录树，选一个就跳过去。"""
        from dirpicker import DirTreePopup

        tile = tile or self._active_tile()
        if tile is None:
            return
        popup = DirTreePopup(tile.current_path, self)
        button = tile.path_bar.tree_btn
        origin = button.mapToGlobal(button.rect().bottomLeft())
        popup.move(origin)
        if popup.exec() == QDialog.DialogCode.Accepted and popup.target:
            tile.navigate(popup.target)

    def open_undo_history(self) -> None:
        from undohistory import UndoHistoryDialog

        UndoHistoryDialog(self).exec()

    def open_tile_manager(self) -> None:
        from tilemanager import TileManagerDialog

        TileManagerDialog(self).exec()

    def open_link_dialog(self) -> None:
        from linkscan import LinkDialog

        tile = self._active_tile()
        if tile is None:
            self.status.showMessage("先打开一个文件夹", 2500)
            return
        LinkDialog(tile.current_path, self).exec()

    # ------------------------------------------------------------------ 轮播
    def toggle_carousel(self, enabled: bool, seconds: int = 0) -> None:
        """看板轮播：定时刷新所有卡片，或按顺序轮播单页。"""
        self.carousel_on = bool(enabled)
        self._state["carousel_on"] = self.carousel_on
        if seconds:
            self.carousel_seconds = max(5, int(seconds))
            self._state["carousel_seconds"] = self.carousel_seconds
        self._state["carousel_mode"] = self.carousel_mode
        self._refresh_carousel_timer()
        self._persist_now()
        if self.carousel_on:
            self.status.showMessage(
                f"轮播已开：每 {self.carousel_seconds} 秒"
                + ("轮换单页" if self.carousel_mode == "cycle" else "刷新全部卡片"),
                4000,
            )
        else:
            self.status.showMessage("轮播已关", 2500)

    def _refresh_carousel_timer(self) -> None:
        if not getattr(self, "_carousel_timer", None):
            return
        if self.carousel_on:
            self._carousel_timer.setInterval(max(5, int(self.carousel_seconds)) * 1000)
            self._carousel_timer.start()
        else:
            self._carousel_timer.stop()

    def _carousel_tick(self) -> None:
        if self.carousel_mode == "cycle" and len(self.tiles) > 1:
            if self.mode != "single":
                self._set_mode("single")
            self._set_active((self._active + 1) % len(self.tiles))
        else:
            self.refresh_all()

    def set_carousel_options(self) -> None:
        from PySide6.QtWidgets import QInputDialog

        seconds, ok = QInputDialog.getInt(
            self, "轮播间隔", "每隔多少秒：", self.carousel_seconds, 5, 3600, 5
        )
        if ok:
            self.toggle_carousel(self.carousel_on, seconds)

    # ------------------------------------------------------------------ 通知
    def notify(self, title: str, message: str) -> None:
        """有托盘就冒气泡，没有就走状态栏——别为了通知强行塞个托盘图标。"""
        tray = getattr(self, "tray", None)
        if tray is not None:
            try:
                tray.notify(title, message)
                return
            except Exception:  # noqa: BLE001
                pass
        self.status.showMessage(f"{title}：{message}", 5000)

    def detach_tile(self, tile=None) -> None:
        """把一张卡片弹成独立窗口（多屏对照用）。"""
        from tilewindow import TileWindow

        tile = tile or self._active_tile()
        if tile is None:
            return
        alive = [w for w in getattr(self, "_detached", []) if w.isVisible()]
        window = TileWindow(
            tile.current_path,
            self.model,
            self,
            self.sort_key,
            self.sort_desc,
            tile.view_mode,
        )
        window.show()
        window.raise_()
        alive.append(window)
        self._detached = alive
        self.status.showMessage("已弹出独立窗口，可拖到另一块屏幕", 3000)

    def open_shelf(self) -> None:
        """暂存架：只记路径，攒够了统一处理。"""
        from shelf import ShelfWindow

        if getattr(self, "_shelf", None) is None:
            self._shelf = ShelfWindow(self)
        self._shelf.show()
        self._shelf.raise_()
        self._shelf.activateWindow()

    def shelf_add(self, paths: list[str]) -> None:
        self.open_shelf()
        self._shelf.add(paths)
        self.status.showMessage(f"已加入暂存架：{len(paths)} 项", 2500)

    def open_size_alert_dialog(self) -> None:
        """给当前目录设一条大小警戒线。"""
        from sizealert_dialog import SizeAlertDialog, key as alert_key

        tile = self._active_tile()
        if tile is None:
            self.status.showMessage("先打开一个文件夹", 2500)
            return
        path = tile.current_path
        dialog = SizeAlertDialog(path, self.size_alerts.get(alert_key(path)), self)
        if dialog.exec() != QDialog.DialogCode.Accepted or dialog.result is None:
            return
        result = dialog.result
        if not result.get("bytes") and not result.get("items"):
            self.size_alerts.pop(alert_key(path), None)
            self.status.showMessage("已清除这条警戒线", 2500)
        else:
            self.size_alerts[alert_key(path)] = result
            self.status.showMessage(
                f"已设警戒线：{path}（超了会提醒）", 3000
            )
        self._persist_now()
        tile.schedule_size_scan()

    def open_fingerprint_dialog(self) -> None:
        """目录指纹：秒判两个目录是否完全一致。"""
        from fingerprint_dialog import FingerprintDialog

        tile = self._active_tile()
        if tile is None:
            self.status.showMessage("先打开一个文件夹", 2500)
            return
        FingerprintDialog(tile.current_path, self).exec()

    def open_folder_dupes(self) -> None:
        from folderdupes_dialog import FolderDupesDialog

        tile = self._active_tile()
        root = tile.current_path if tile else os.path.expanduser("~")
        FolderDupesDialog(root, self).exec()

    def open_snapshot_dialog(self) -> None:
        """目录时间线：看这个文件夹过去长什么样。"""
        from snapshot_dialog import SnapshotDialog

        tile = self._active_tile()
        if tile is None:
            self.status.showMessage("先打开一个文件夹", 2500)
            return
        SnapshotDialog(tile.current_path, self).exec()

    def reveal_in_tile(self, path: str) -> None:
        """在卡片里定位某个文件（搜索、快照这些窗口都用它跳回来）。"""
        tile = self._active_tile()
        if tile is None:
            return
        folder = path if os.path.isdir(path) else os.path.dirname(path)
        if os.path.isdir(folder):
            tile.navigate(folder)
            if not os.path.isdir(path):
                QTimer.singleShot(320, lambda: tile.select_paths([path]))
        self.raise_()
        self.activateWindow()

    def _refresh_snapshot_timer(self) -> None:
        """有目录勾了「每小时自动快照」就开着定时器，没有就停。"""
        paths = [p for p in (self._state.get("snapshot_auto") or []) if os.path.isdir(p)]
        if paths and not self._snapshot_timer.isActive():
            self._snapshot_timer.start()
        elif not paths and self._snapshot_timer.isActive():
            self._snapshot_timer.stop()

    def _auto_snapshot(self) -> None:
        import snapshot

        paths = [p for p in (self._state.get("snapshot_auto") or []) if os.path.isdir(p)]
        self._refresh_snapshot_timer()
        done = 0
        for path in paths:
            _record, target = snapshot.take(path)
            if target:
                done += 1
        if done:
            self.status.showMessage(f"自动快照：{done} 个目录已记录", 4000)

    def open_folder_template(self, root: str | None = None) -> None:
        """按模板建目录骨架。root 为空时用当前卡片。"""
        from foldertemplate_dialog import FolderTemplateDialog

        tile = self._active_tile()
        base = root or (tile.current_path if tile else "")
        if not base or not os.path.isdir(base):
            self.status.showMessage("先打开一个文件夹", 2500)
            return
        dialog = FolderTemplateDialog(base, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if tile is not None:
            tile.refresh()
            if dialog.created:
                QTimer.singleShot(400, lambda: self._select_after_refresh(tile, dialog.created))
        self.status.showMessage(f"已创建 {len(dialog.created)} 个目录", 3000)

    def _set_show_folder_size(self, enabled: bool) -> None:
        """全局开关：目录行显示递归大小（走后台缓存，关掉就不触发统计）。"""
        self._state["show_folder_size"] = bool(enabled)
        for tile in self.tiles:
            tile.set_show_folder_size(bool(enabled))
        self._persist_now()
        self.status.showMessage(
            "目录大小：显示（后台统计，算过的会缓存）" if enabled else "目录大小：不显示",
            3000,
        )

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

    def _move_paths_to(self, paths: list[str], target: str) -> None:
        """拖到地址栏上：直接移动到这张卡片正在看的目录。"""
        if not paths or not os.path.isdir(target):
            return
        if os.path.normcase(target) in {os.path.normcase(os.path.dirname(p)) for p in paths}:
            self.status.showMessage("目标就是这些文件现在所在的目录", 2500)
            return
        policy = self._resolve_conflict(paths, target)
        if policy is None:
            return
        tile = self._active_tile()
        drop_filter = getattr(tile, "_dnd_filter", None) if tile else None
        if drop_filter is not None:
            drop_filter._start_transfer(paths, target, Qt.DropAction.MoveAction, conflict=policy)
        else:
            import fileops

            fileops.paste_paths(paths, target, cut=True, conflict=policy)
            if tile is not None:
                tile.refresh()
        self.status.showMessage(f"已移动到 {target}", 3000)

    def copy_or_move_to(self, paths: list[str], move: bool) -> None:
        """「复制到…/移动到…」：先选目录，再走统一的传输通道。"""
        from moveto import MoveToDialog

        if not paths:
            self.status.showMessage("先选中要处理的项目", 2500)
            return
        recent = list(self._state.get("recent_targets") or [])
        dialog = MoveToDialog(paths, recent, move, self)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.target:
            return
        target = dialog.target
        if os.path.normcase(target) in {os.path.normcase(os.path.dirname(p)) for p in paths}:
            self.status.showMessage("目标就是这些文件当前所在的目录", 3000)
            return
        policy = self._resolve_conflict(paths, target)
        if policy is None:
            return
        tile = self._active_tile()
        drop_filter = getattr(tile, "_dnd_filter", None) if tile else None
        if drop_filter is not None:
            drop_filter._start_transfer(
                paths,
                target,
                Qt.DropAction.MoveAction if move else Qt.DropAction.CopyAction,
                conflict=policy,
            )
        else:
            fileops.paste_paths(paths, target, cut=move, conflict=policy)
            if tile:
                tile.refresh()
        recent = [target] + [p for p in recent if os.path.normcase(p) != os.path.normcase(target)]
        self._state["recent_targets"] = recent[:12]
        self._persist_now()

    def _resolve_conflict(self, paths: list[str], target: str) -> str | None:
        """决定同名项怎么处理。返回策略；用户取消返回 None。"""
        policy = self._state.get("conflict_policy", "ask")
        if policy not in ("rename", "overwrite", "skip", "ask"):
            policy = "ask"
        if policy != "ask":
            return policy
        names = fileops.find_conflicts(paths, target)
        if not names:
            return "rename"
        from conflict_dialog import ConflictDialog

        dialog = ConflictDialog(names, target, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        if dialog.remember:
            self._state["conflict_policy"] = dialog.policy
            self._persist_now()
            self.status.showMessage(
                "已记住同名处理方式，可在 文件 → 同名文件处理 里改回来", 5000
            )
        return dialog.policy

    def _set_conflict_policy(self, policy: str) -> None:
        self._state["conflict_policy"] = policy
        self._persist_now()
        label = dict(fileops.CONFLICT_POLICIES).get(policy, policy)
        self.status.showMessage(f"同名文件处理：{label}", 3000)

    _LOCKED_VERBS = {
        "new_folder": "新建文件夹",
        "rename": "重命名",
        "delete": "删除",
        "cut": "剪切",
        "paste": "粘贴",
        "properties": "改属性",
    }

    def _run_file_op(self, operation: str, tile=None) -> None:
        tile = tile or self._active_tile()
        if tile is None:
            self.status.showMessage("先打开一个文件夹", 3000)
            return
        verb = self._LOCKED_VERBS.get(operation)
        if verb and hasattr(tile, "ensure_unlocked") and not tile.ensure_unlocked(verb):
            return
        paths = tile.selected_paths()
        try:
            if operation == "new_folder":
                new_path = fileops.new_folder(tile.current_path)
                audit.record("新建", [new_path], target=tile.current_path)
                self.undo_stack.push(undo.new_folder_action(new_path))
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
                audit.record("重命名", [old_path], detail=f"→ {os.path.basename(new_path)}")
                self.undo_stack.push(undo.rename_action(old_path, new_path))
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
                audit.record("删除", paths, detail="移至回收站")
                tile.refresh()
                self.status.showMessage(f"已将 {len(paths)} 个项目移至回收站", 3500)

            elif operation in ("copy", "cut"):
                if not paths:
                    self.status.showMessage("先选中要复制/剪切的文件", 3000)
                    return
                cut = operation == "cut"
                self._clipboard_paths = list(paths)
                self._clipboard_cut = cut
                verb = "剪切" if cut else "复制"
                if clipboard_win.set_file_clipboard(paths, cut=cut):
                    self.status.showMessage(
                        f"已{verb} {len(paths)} 项，可在资源管理器或本程序粘贴", 4000
                    )
                else:
                    self.status.showMessage(
                        f"已{verb} {len(paths)} 项（系统剪贴板不可用，仅本程序内可粘贴）",
                        4500,
                    )

            elif operation == "paste":
                system_paths, system_cut = clipboard_win.get_file_clipboard()
                if system_paths and not any(os.path.exists(p) for p in system_paths):
                    system_paths = []
                from_system = bool(system_paths)
                if from_system:
                    paths = list(system_paths)
                    cut = bool(system_cut)
                else:
                    existing = [p for p in self._clipboard_paths if os.path.exists(p)]
                    if not existing:
                        if self._clipboard_paths:
                            self._clipboard_paths = []
                            self._clipboard_cut = False
                            self.status.showMessage("剪贴板里的文件已经不在原位置了", 4000)
                        else:
                            self.status.showMessage(
                                "剪贴板里没有文件（本程序或资源管理器都可以先复制）", 4000
                            )
                        return
                    paths = existing
                    cut = self._clipboard_cut
                drop_filter = getattr(tile, "_dnd_filter", None)
                policy = self._resolve_conflict(paths, tile.current_path)
                if policy is None:
                    return
                if drop_filter is not None:
                    # 复用拖拽的后台传输：大文件夹不会卡界面，带进度与取消
                    started = drop_filter._start_transfer(
                        paths,
                        tile.current_path,
                        Qt.DropAction.MoveAction if cut else Qt.DropAction.CopyAction,
                        clear_clipboard=from_system and cut,
                        conflict=policy,
                    )
                    if not started:
                        return
                    self.status.showMessage(
                        f"已开始{'移动' if cut else '复制'} {len(paths)} 项…", 3000
                    )
                else:
                    result = fileops.paste_paths(
                        paths, tile.current_path, cut, conflict=policy
                    )
                    if result["mapping"]:
                        audit.record(
                            "移动" if cut else "复制",
                            list(result["mapping"].keys()),
                            detail=(
                                f"跳过 {result['skipped']} 项"
                                if result["skipped"]
                                else (f"覆盖 {result['overwritten']} 项" if result["overwritten"] else "")
                            ),
                            target=tile.current_path,
                        )
                    tile.refresh()
                    QTimer.singleShot(
                        450,
                        lambda: self._select_after_refresh(
                            tile, list(result["mapping"].values())
                        ),
                    )
                    count = result["moved"] + result["copied"]
                    verb = "移动" if cut else "复制"
                    tail = f"，跳过 {result['skipped']} 项" if result["skipped"] else ""
                    self.status.showMessage(f"已{verb} {count} 项到当前文件夹{tail}", 3500)
                    for error in result["errors"][:5]:
                        self.status.showMessage(error, 6000)
                    if from_system and cut and not result["errors"]:
                        clipboard_win.clear_if_unchanged(paths)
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
        for workspace in self.workspaces:
            for tile in workspace.tiles:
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
        menu.addAction("把当前打开的文件夹存为组合…", self.save_current_as_group)
        menu.addAction("新建组合…", self.new_group)
        menu.addAction("管理组合…", self.manage_groups)

    def open_group(self, group: dict) -> None:
        """点一下组合：**总是新开一个组**，不动当前组（顶栏多一个标签）。"""
        raw = list(group.get("folders", []))
        folders = [p for p in raw if os.path.isdir(p)]
        if not folders:
            self.status.showMessage(f"组合「{group['name']}」里的文件夹都不存在了", 5000)
            return
        workspace = self.open_paths_as_new_group(group["name"], folders)
        if workspace is None:
            return
        missing = len(raw) - len(folders)
        message = f"已打开「{group['name']}」：{len(folders)} 个文件夹"
        if missing:
            message += f"（{missing} 个已不存在，已跳过）"
        self.status.showMessage(message, 4000)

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
        """工具栏的排序：改默认值并应用到**所有**卡片。"""
        self.sort_key = key
        self.sort_desc = desc
        for (k, d), action in self._sort_actions.items():
            action.setChecked(k == key and d == desc)
        arrow = "↑" if not desc else "↓"
        self.sort_btn.setText(f"排序：{'名称' if key == 'name' else '日期'} {arrow}")
        for workspace in self.workspaces:
            for tile in workspace.tiles:
                tile.set_sort(key, desc)
        self._schedule_save()

    def _set_cols_lock(self, value: int) -> None:
        self.cols_lock = value
        self.layout_mode = f"cols:{value}" if value else "auto"
        self._state["layout_mode"] = self.layout_mode
        for key, action in self._cols_actions.items():
            action.setChecked(key == value)
        self.cols_btn.setText(f"列数：{value}" if value else "列数：自动")
        self._last_layout_key = None
        self._schedule_reflow()
        self._schedule_save()

    # ------------------------------------------------------------------ 布局模板
    def _apply_layout(self, mode: str) -> None:
        """切换平铺布局。mode: auto / cols:N / top1。"""
        self.layout_mode = mode
        self._state["layout_mode"] = mode
        if mode.startswith("cols:"):
            self.cols_lock = int(mode.split(":", 1)[1])
        elif mode == "auto":
            self.cols_lock = 0
        for key, action in self._cols_actions.items():
            action.setChecked(key == self.cols_lock)
        self.cols_btn.setText(f"列数：{self.cols_lock}" if self.cols_lock else "列数：自动")
        self._last_layout_key = None
        self._schedule_reflow()
        self._persist_now()
        self.status.showMessage(f"布局：{self._layout_label(mode)}", 2500)

    @staticmethod
    def _layout_label(mode: str) -> str:
        if mode == "top1":
            return "上一下二"
        if mode.startswith("cols:"):
            return f"{mode.split(':', 1)[1]} 列"
        return "自动"

    def _save_layout_preset(self) -> None:
        """把当前布局存成命名模板，之后在菜单里一键切回来。"""
        name, ok = QInputDialog.getText(
            self, "保存布局模板", "模板名称：", text=self._layout_label(self.layout_mode)
        )
        if not ok or not name.strip():
            return
        name = name.strip()
        preset = {"name": name, "mode": self.layout_mode}
        self.layout_presets = [
            item for item in self.layout_presets if item.get("name") != name
        ] + [preset]
        self._state["layout_presets"] = self.layout_presets
        self._persist_now()
        self.status.showMessage(f"已保存布局模板：{name}", 2500)

    def _delete_layout_preset(self, name: str) -> None:
        self.layout_presets = [
            item for item in self.layout_presets if item.get("name") != name
        ]
        self._state["layout_presets"] = self.layout_presets
        self._persist_now()
        self.status.showMessage(f"已删除布局模板：{name}", 2500)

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
            self._active_call("go_back")
            event.accept()
            return
        if ctrl and key == Qt.Key.Key_D and not shift:
            self.favorite_active_path()
            event.accept()
            return
        if key == Qt.Key.Key_Delete and shift:
            self._permanent_delete()
            event.accept()
            return
        if ctrl and key == Qt.Key.Key_Z and not shift:
            self.undo_last()
            event.accept()
            return
        if ctrl and shift and key == Qt.Key.Key_C:
            tile = self._active_tile()
            paths = tile.selected_paths() if tile else []
            if paths:
                QApplication.clipboard().setText("\n".join(paths))
                self.status.showMessage(f"已复制 {len(paths)} 条路径", 2500)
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
        if self._shortcut_panel is not None:
            self._shortcut_panel.hide()
        super().resizeEvent(event)
        self._schedule_reflow()

    def changeEvent(self, event) -> None:  # noqa: N802
        if event.type() == QEvent.Type.ActivationChange and not self.isActiveWindow():
            if self._shortcut_panel is not None:
                self._shortcut_panel.hide()
        super().changeEvent(event)

    def eventFilter(self, obj, event):  # noqa: N802
        if event.type() == event.Type.Wheel and (
            event.modifiers() & Qt.KeyboardModifier.ControlModifier
        ):
            step = 1 if event.angleDelta().y() > 0 else -1
            size = int(self._state.get("font_size", 10) or 10)
            target = max(9, min(12, size + step))
            if target != size:
                self._set_font_size(target)
            return True
        if obj is getattr(self, "shortcut_btn", None):
            if event.type() == QEvent.Type.Enter:
                if self._shortcut_panel is None:
                    self._shortcut_panel = ShortcutPanel(self)
                self._shortcut_panel.show_below(self.shortcut_btn)
            elif event.type() == QEvent.Type.Leave:
                if self._shortcut_panel is not None:
                    self._shortcut_panel.hide()
            elif event.type() == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
                # 悬停 = 快速看键位；点开 = 完整使用说明
                if self._shortcut_panel is not None:
                    self._shortcut_panel.hide()
                self.open_help()
                return True
            return False
        if obj is getattr(self, "_content_viewport", None) and event.type() == QEvent.Type.Resize:
            self._schedule_reflow()
        if obj is getattr(self, "_tool_viewport", None) and event.type() == QEvent.Type.Wheel:
            bar = self.tool_scroll.horizontalScrollBar()
            bar.setValue(bar.value() - event.angleDelta().y())
            return True
        return super().eventFilter(obj, event)

    def _columns_for(self, width: int, count: int) -> int:
        """这一屏摆几列：单页恒 1，固定列数优先，否则按最小卡片宽度自动算。"""
        import cardlayout

        if self.mode == "single":
            return 1
        fixed = self.cols_lock
        if self.layout_mode.startswith("cols:"):
            try:
                fixed = int(self.layout_mode.split(":", 1)[1])
            except ValueError:
                fixed = 0
        auto = max(1, (width + cardlayout.GAP) // (self.min_tile_width + cardlayout.GAP))
        return max(1, min(count, fixed or auto))

    def _reflow(self) -> None:
        """核心自适应：算列数 → 卡片按列流式摆放；每张的大小由用户拖出来的尺寸决定。"""
        active_ids = {id(tile) for tile in self.tiles}
        for workspace in self.workspaces:
            for tile in workspace.tiles:
                if id(tile) not in active_ids:
                    tile.hide()
        count = len(self.tiles)
        self.stack.setCurrentIndex(0 if count else 1)
        self._update_counter()
        if count == 0:
            self._last_layout_key = None
            return

        viewport = self.scroll.viewport().size()
        avail_w = max(160, viewport.width())
        avail_h = max(120, viewport.height())
        columns = self._columns_for(avail_w, count)
        first_full = self.layout_mode == "top1" and count > 1
        rows = 1 if self.mode == "single" else (count + columns - 1) // columns
        if self.mode == "single":
            height = avail_h
        elif rows <= 1:
            height = avail_h            # 一行铺满，和以前一样
        else:
            height = max(160, int(avail_h * ROW_RATIO))
        key = (count, columns, avail_w, avail_h, self.mode, self.layout_mode)
        if key == self._last_layout_key:
            return
        self._last_layout_key = key

        self.card_layout.apply(
            self.tiles, columns=columns, first_full=first_full, default_height=height
        )
        if self.mode == "single":
            for index, tile in enumerate(self.tiles):
                tile.setVisible(index == self._active)

    def _on_status_message(self, text: str) -> None:
        """状态栏常驻，只换文字：高度不变，卡片就不会跟着提示闪烁重排。"""
        if not text:
            self.status.showMessage(" ", 0)

    def _update_counter(self) -> None:
        total = sum(len(workspace.tiles) for workspace in self.workspaces)
        self.counter.setText(f"{len(self.workspaces)} 组 · {total} 个文件夹")
        # 窗口窄的时候把计数让位给按钮，避免工具栏被挤爆
        self.counter.setVisible(self.width() >= 880)

    # ================================================================== 菜单
    def open_recommend_dialog(self) -> None:
        """按使用记录推荐文件夹组合。"""
        from recommend_dialog import RecommendDialog

        dialog = RecommendDialog(self, [tile.current_path for tile in self.tiles], self)
        dialog.exec()

    def _toggle_image_open(self, checked: bool) -> None:
        """图片双击：内置查看器（能翻页）还是系统默认程序（照片）。

        Windows「照片」只有在资源管理器自己的视图里打开才会带上同目录文件，
        第三方进程怎么调都拿不到，所以默认用内置查看器。
        """
        self._state["image_open"] = "system" if checked else "viewer"
        self._schedule_save()
        self.status.showMessage(
            "图片双击改用系统默认程序（照片不能翻页）"
            if checked
            else "图片双击改用内置查看器（← → 翻页）",
            3200,
        )

    def _toggle_open_via_explorer(self, checked: bool) -> None:
        """默认用 explorer.exe 代打开：只有这条路「照片」才认得出同目录的图。

        关掉就退回 ShellExecuteEx（开得更直接，但照片不能翻上下张）。
        """
        self._state["open_via_explorer"] = bool(checked)
        shellops.set_via_explorer(bool(checked))
        self._schedule_save()
        self.status.showMessage(
            "已改用资源管理器代打开（图片能翻页）" if checked else "已改回直接打开",
            3000,
        )

    def _rebuild_settings_menu(self) -> None:
        """设置菜单：按「文件 / 工具 / 收藏 / 外观 / 系统」分组，别把入口堆成一条长列表。"""
        menu = self.settings_menu
        menu.clear()

        # ---------- 文件 ----------
        file_menu = menu.addMenu("文件")
        undo_text = (
            f"撤销：{self.undo_stack.peek_label()}"
            if len(self.undo_stack)
            else "撤销（暂无可撤销）"
        )
        undo_action = file_menu.addAction(undo_text)
        undo_action.setShortcut("Ctrl+Z")
        undo_action.triggered.connect(self.undo_last)
        file_menu.addSeparator()
        file_menu.addAction("新建文件夹", lambda: self._file_shortcut("new_folder"))
        file_menu.addAction("新建文本文档", self._new_text_file)
        file_menu.addAction("从模板新建文件夹结构…", lambda: self.open_folder_template(None))
        file_menu.addAction("批量新建文件夹…", self.open_bulk_folders)
        file_menu.addAction("撤销历史…", self.open_undo_history)
        file_menu.addAction("重命名", lambda: self._file_shortcut("rename"))
        file_menu.addAction("删除到回收站", lambda: self._file_shortcut("delete"))
        file_menu.addSeparator()
        file_menu.addAction("在终端中打开此处", self.open_terminal_here)
        conflict_menu = file_menu.addMenu("同名文件处理")
        current_policy = self._state.get("conflict_policy", "ask")
        for key, label in fileops.CONFLICT_POLICIES:
            action = conflict_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(current_policy == key)
            action.triggered.connect(lambda _c=False, k=key: self._set_conflict_policy(k))
        file_menu.addSeparator()
        file_menu.addSeparator()
        via = file_menu.addAction("用资源管理器代打开（图片可翻页）")
        via.setCheckable(True)
        via.setChecked(bool(self._state.get("open_via_explorer", True)))
        via.triggered.connect(self._toggle_open_via_explorer)
        system_images = file_menu.addAction("图片用系统默认程序打开（关掉 = 内置查看器）")
        system_images.setCheckable(True)
        system_images.setChecked(str(self._state.get("image_open", "viewer")) == "system")
        system_images.triggered.connect(self._toggle_image_open)
        file_menu.addAction("备份与恢复…", self.open_backup_dialog)

        # ---------- 工具 ----------
        tools_menu = menu.addMenu("工具")
        tools_menu.addAction("文件夹组合推荐…", self.open_recommend_dialog)
        tools_menu.addSeparator()
        tools_menu.addAction("目录对比（当前组前两张卡片）…", self.open_compare_dialog)
        tools_menu.addAction("查找重复文件…", self.open_dupes_dialog)
        tools_menu.addAction("搜索子目录…", lambda: self.open_search_dialog(None))
        tools_menu.addAction("全盘搜（Everything）…", self.open_everything_search)
        tools_menu.addAction("智能文件夹…", self.open_smart_folders)
        tools_menu.addAction("终端面板…", self.open_terminal_panel)
        info_action = tools_menu.addAction("显示信息侧栏")
        info_action.setCheckable(True)
        info_action.setChecked(self.info_dock.isVisible())
        info_action.triggered.connect(self._toggle_info_panel)
        tools_menu.addAction("磁盘占用（treemap）…", self.open_treemap)
        tools_menu.addAction("标签视图…", self.open_tag_view)
        tools_menu.addAction("自动打标规则…", self.open_auto_tag_dialog)
        tools_menu.addAction("版本历史…", self.open_versions_dialog)
        tools_menu.addAction("操作日志…", self.open_audit_dialog)
        tools_menu.addAction("目录快照时间线…", self.open_snapshot_dialog)
        tools_menu.addAction("暂存架（先攒着，再一起处理）…", self.open_shelf)
        tools_menu.addAction("重复文件夹检测…", self.open_folder_dupes)
        tools_menu.addAction("大小警戒线…", self.open_size_alert_dialog)
        tools_menu.addAction("目录指纹（比较两个目录）…", self.open_fingerprint_dialog)
        tools_menu.addAction("今日变更汇总…", self.open_today_changes)
        tools_menu.addAction("目录体积趋势…", self.open_size_trend)
        tools_menu.addAction("导出目录清单…", self.open_export_list)
        tools_menu.addAction("目录体检…", self.open_checkup)
        tools_menu.addAction("添加网络位置 / WSL…", self.open_net_place)
        tools_menu.addAction("卡片批量管理…", self.open_tile_manager)
        tools_menu.addAction("链接检测…", self.open_link_dialog)
        carousel_action = tools_menu.addAction("看板轮播（定时刷新/轮换）")
        carousel_action.setCheckable(True)
        carousel_action.setChecked(self.carousel_on)
        carousel_action.triggered.connect(self.toggle_carousel)
        tools_menu.addAction("轮播间隔…", self.set_carousel_options)
        link_action = tools_menu.addAction("联动导航（两张卡片跟同名子目录）")
        link_action.setCheckable(True)
        link_action.setChecked(self.link_nav)
        link_action.triggered.connect(self.toggle_link_nav)
        tools_menu.addAction("按拍摄日期重命名照片…", self.open_photo_rename)
        tools_menu.addAction("大文件清单…", self.open_big_files)
        tools_menu.addAction("空文件夹清理…", self.open_empty_dirs)
        tools_menu.addAction("相似图片查找…", self.open_similar_images)
        tools_menu.addSeparator()
        tools_menu.addAction("回收站…", self.open_recycle_bin)
        tools_menu.addAction("双栏模式…", self.open_dual_pane)
        tools_menu.addSeparator()
        tools_menu.addAction("按规则整理当前文件夹…", self.open_organize_dialog)
        tools_menu.addAction("计划同步…", self.open_schedule_dialog)
        tools_menu.addAction("传输任务…", self.open_task_panel)
        pause_label = "继续传输队列" if self.transfer_queue.paused else "暂停传输队列"
        tools_menu.addAction(pause_label, self.toggle_transfer_pause)
        preview_menu = tools_menu.addMenu("空格预览大小")
        current_scale = self._preview_scale()
        for label, value in (
            ("1 倍（原始）", 1.0),
            ("1.25 倍", 1.25),
            ("1.5 倍（默认）", 1.5),
            ("2 倍", 2.0),
        ):
            action = preview_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(abs(current_scale - value) < 0.01)
            action.triggered.connect(lambda _c=False, v=value: self.set_preview_scale(v))
        tools_menu.addSeparator()
        thumb_menu = tools_menu.addMenu("缩略图大小")
        for size, label in ((80, "小 80px"), (96, "中 96px"), (128, "大 128px")):
            action = thumb_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(self.thumb_size == size)
            action.triggered.connect(lambda _c=False, s=size: self.set_thumb_size(s))
        density_menu = tools_menu.addMenu("行高密度")
        for mode, label in (("cozy", "舒适"), ("compact", "紧凑")):
            action = density_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(self.density == mode)
            action.triggered.connect(lambda _c=False, m=mode: self.set_density(m))
        columns_menu = tools_menu.addMenu("显示列")
        for key, label in (("size", "大小"), ("type", "类型"), ("date", "修改时间")):
            action = columns_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(self.columns.get(key, False))
            action.triggered.connect(lambda checked, k=key: self.set_column_visible(k, checked))
        size_action = tools_menu.addAction("显示文件夹大小（递归统计，较慢）")
        size_action.setCheckable(True)
        size_action.setChecked(bool(self._state.get("show_folder_size", True)))
        size_action.triggered.connect(self._set_show_folder_size)
        scene_menu = menu.addMenu("场景")
        scene_menu.addAction("保存当前场景…", self.save_scene)
        if self.scenes:
            scene_menu.addSeparator()
            for index, scene in enumerate(self.scenes):
                action = scene_menu.addAction(scene.get("name", f"场景 {index + 1}"))
                action.triggered.connect(lambda _c=False, i=index: self.load_scene(i))
            scene_menu.addSeparator()
            remove_menu = scene_menu.addMenu("删除场景")
            for index, scene in enumerate(self.scenes):
                action = remove_menu.addAction(scene.get("name", f"场景 {index + 1}"))
                action.triggered.connect(lambda _c=False, i=index: self.delete_scene(i))
        tools_menu.addSeparator()
        sync_action = tools_menu.addAction("双栏同步滚动")
        sync_action.setCheckable(True)
        sync_action.setChecked(self.sync_scroll)
        sync_action.triggered.connect(self._set_sync_scroll)

        # ---------- 收藏路径 ----------
        fav_menu = menu.addMenu("收藏路径")
        fav_menu.addAction("收藏当前路径", self.favorite_active_path)
        if self.favorites:
            fav_menu.addSeparator()
            for path in self.favorites[-15:]:
                action = fav_menu.addAction(os.path.basename(path) or path)
                action.setToolTip(path)
                action.triggered.connect(lambda _c=False, p=path: self._open_favorite(p))
            fav_menu.addSeparator()
            fav_menu.addAction("清空收藏", self._clear_favorites)

        # ---------- 外观 ----------
        style_menu = menu.addMenu("外观")
        current = self._state.get("style", "gruvbox-material")

        def add_style_actions(target_menu, keys):
            for key in keys:
                action = target_menu.addAction(theme.STYLE_LABELS[key])
                action.setCheckable(True)
                action.setChecked(key == current)
                action.triggered.connect(lambda _checked=False, k=key: self._set_style(k))

        add_style_actions(style_menu.addMenu("深色（常用）"), theme.DARK_STYLES)
        add_style_actions(style_menu.addMenu("浅色（常用）"), theme.LIGHT_STYLES)
        form_menu = style_menu.addMenu("形态")
        current_form = self._state.get("form", "classic")
        for key in theme.FORM_ORDER:
            action = form_menu.addAction(theme.FORM_LABELS[key])
            action.setCheckable(True)
            action.setChecked(key == current_form)
            action.triggered.connect(lambda _checked=False, k=key: self._set_form(k))

        layout_menu = style_menu.addMenu("自动网格的列数")
        for label, mode in (
            ("自动（按窗口宽度）", "auto"),
            ("2 列", "cols:2"),
            ("3 列", "cols:3"),
            ("4 列", "cols:4"),
            ("上一下二（第一张横跨整行）", "top1"),
        ):
            action = layout_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(self.layout_mode == mode)
            action.triggered.connect(lambda _checked=False, m=mode: self._apply_layout(m))
        if self.layout_presets:
            layout_menu.addSeparator()
            for preset in self.layout_presets:
                name = preset.get("name", "未命名")
                mode = preset.get("mode", "auto")
                action = layout_menu.addAction(name)
                action.setCheckable(True)
                action.setChecked(self.layout_mode == mode)
                action.triggered.connect(lambda _checked=False, m=mode: self._apply_layout(m))
        layout_menu.addSeparator()
        layout_menu.addAction("保存当前布局为模板…", self._save_layout_preset)
        if self.layout_presets:
            remove_menu = layout_menu.addMenu("删除模板")
            for preset in self.layout_presets:
                name = preset.get("name", "未命名")
                remove_menu.addAction(
                    name, lambda _checked=False, n=name: self._delete_layout_preset(n)
                )

        style_menu.addSeparator()
        style_menu.addAction(
            f"更多配色…（{len(theme.ALL_DARK) + len(theme.ALL_LIGHT)} 套）",
            self.open_palette_dialog,
        )
        style_menu.addSeparator()
        size_menu = style_menu.addMenu("字体大小")
        current_size = int(self._state.get("font_size", 10) or 10)
        for size, label in ((9, "小 9pt"), (10, "标准 10pt"), (11, "大 11pt"), (12, "特大 12pt")):
            action = size_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(size == current_size)
            action.triggered.connect(lambda _checked=False, s=size: self._set_font_size(s))

        # ---------- 系统 ----------
        sys_menu = menu.addMenu("系统")
        boot = sys_menu.addAction("开机启动（登录后自动打开）")
        boot.setCheckable(True)
        boot.setChecked(autostart.enabled())
        boot.setToolTip(autostart.command())
        boot.triggered.connect(self._toggle_autostart)
        hotkey_action = sys_menu.addAction("全局热键唤出（Ctrl+Alt+Space）")
        hotkey_action.setCheckable(True)
        hotkey_action.setChecked(self._hotkey_enabled)
        hotkey_action.triggered.connect(self._toggle_hotkey)
        shell_action = sys_menu.addAction("资源管理器右键菜单")
        shell_action.setCheckable(True)
        shell_action.setChecked(shellmenu.is_installed())
        shell_action.triggered.connect(self._toggle_shell_menu)
        sys_menu.addAction("使用说明…（F1）", self.open_help)
        sys_menu.addAction("快捷键…", self.open_shortcuts_dialog)
        tray_action = sys_menu.addAction("关闭时最小化到托盘")
        tray_action.setCheckable(True)
        tray_action.setChecked(self.minimize_to_tray)
        tray_action.triggered.connect(self._toggle_tray)
        sys_menu.addAction("打开配置目录", self._open_userdata)
        sys_menu.addSeparator()
        sys_menu.addAction("关于…", self.show_about)

    def edit_note(self, tile=None) -> None:
        from PySide6.QtWidgets import QInputDialog

        target = tile or self._active_tile()
        if target is None:
            self.status.showMessage("先打开一个文件夹", 2500)
            return
        key = os.path.normcase(target.root_path)
        current = self.notes.get(key, "")
        text, ok = QInputDialog.getMultiLineText(
            self, "文件夹备注", f"{target.root_path}\n\n写一行备注（留空＝删除）：", current
        )
        if not ok:
            return
        text = text.strip()
        if text:
            self.notes[key] = text
        else:
            self.notes.pop(key, None)
        target.set_note(text)
        self._schedule_save()
        self.status.showMessage("备注已更新" if text else "备注已删除", 2500)

    def _apply_notes(self, tile) -> None:
        tile.set_note(self.notes.get(os.path.normcase(tile.root_path), ""))

    # ---------- 列 ----------
    def set_column_visible(self, column: str, visible: bool) -> None:
        self.columns[column] = bool(visible)
        for workspace in self.workspaces:
            for tile in workspace.tiles:
                tile.set_visible_columns(self.columns)
        tile.set_thumb_size(self.thumb_size)
        self._schedule_save()

    # ---------- 场景 ----------
    def save_scene(self) -> None:
        from PySide6.QtWidgets import QInputDialog

        if not self.workspaces:
            self.status.showMessage("当前没有打开任何组", 2500)
            return
        name, ok = QInputDialog.getText(self, "保存场景", "场景名称：", text=f"场景 {len(self.scenes) + 1}")
        if not ok or not name.strip():
            return
        groups = [
            {"name": ws.name, "folders": [tile.root_path for tile in ws.tiles]}
            for ws in self.workspaces
        ]
        self.scenes = [scene for scene in self.scenes if scene.get("name") != name.strip()]
        self.scenes.append({"name": name.strip(), "groups": groups, "active": max(0, self._ws_index)})
        self._schedule_save()
        self.status.showMessage(f"已保存场景：{name.strip()}", 3000)

    def load_scene(self, index: int) -> None:
        from PySide6.QtWidgets import QMessageBox

        if not (0 <= index < len(self.scenes)):
            return
        scene = self.scenes[index]
        if self.workspaces:
            confirm = QMessageBox.question(
                self,
                "载入场景",
                f"载入「{scene.get('name')}」会关闭当前所有组，继续？",
            )
            if confirm != QMessageBox.StandardButton.Yes:
                return
            self.close_all()
        for group in scene.get("groups", []):
            folders = [p for p in group.get("folders", []) if isinstance(p, str) and os.path.isdir(p)]
            if folders:
                self.open_paths_as_new_group(group.get("name") or "组", folders)
        active = int(scene.get("active", 0) or 0)
        if 0 <= active < len(self.workspaces):
            self._jump_to(active)
        self.status.showMessage(f"已载入场景：{scene.get('name')}", 3000)

    def delete_scene(self, index: int) -> None:
        if 0 <= index < len(self.scenes):
            name = self.scenes.pop(index).get("name", "")
            self._schedule_save()
            self.status.showMessage(f"已删除场景：{name}", 2500)

    def set_tag(self, paths: list[str], color: str | None = None, star: bool | None = None) -> None:
        """给文件打标签 / 星标；color 传空串表示清除颜色。"""
        import tagging

        for path in paths:
            key = tagging.norm(path)
            spec = dict(self.tags.get(key, {}))
            if color is not None:
                if color:
                    spec["c"] = color
                else:
                    spec.pop("c", None)
            if star is not None:
                if star:
                    spec["s"] = True
                else:
                    spec.pop("s", None)
            if spec:
                self.tags[key] = spec
            else:
                self.tags.pop(key, None)
        for workspace in self.workspaces:
            for tile in workspace.tiles:
                try:
                    tile.view.viewport().update()
                    if hasattr(tile, "grid_view"):
                        tile.grid_view.viewport().update()
                except RuntimeError:
                    continue
        self._schedule_save()
        label = "已更新标记"
        if len(paths) == 1:
            label = f"已标记：{os.path.basename(paths[0])}"
        self.status.showMessage(f"{label}（{len(paths)} 项）", 2500)

    def open_terminal_here(self) -> None:
        import subprocess

        tile = self._active_tile()
        if tile is None:
            self.status.showMessage("先打开一个文件夹", 2500)
            return
        path = tile.current_path
        candidates = [
            (["wt.exe", "-d", path], None),
            (["powershell.exe", "-NoExit", "-Command", "Set-Location -LiteralPath ."], path),
            (["cmd.exe", "/k", "cd /d ."], path),
        ]
        for command, cwd in candidates:
            try:
                subprocess.Popen(command, cwd=cwd or path)
                self.status.showMessage(f"已在此处打开终端：{path}", 2500)
                return
            except (FileNotFoundError, OSError):
                continue
        self.status.showMessage("没找到可用的终端程序", 3000)

    def show_about(self) -> None:
        from PySide6.QtWidgets import QMessageBox

        QMessageBox.information(
            self,
            "关于",
            "快捷文件夹打开\n\n"
            "一个窗口同时看多个文件夹：多卡片平铺、拖拽即复制、"
            "递归搜索、空格预览、310 套配色 × 10 种形态。\n\n"
            "开源地址：github.com/1099072409/quick-folder-opener",
        )

    def _apply_tile_skin(self, tile) -> None:
        style = self._state.get("style", "gruvbox-material")
        form = self._state.get("form", "classic")
        outline = theme.form_outline(style, form)
        if outline:
            width, color = outline
            # 上锁用虚线描边：形态给的实线是卡片级样式表，全局 QSS 压不住它，
            # 所以锁定规则也得写进这张卡片自己的样式表里
            tile.setStyleSheet(
                'QFrame#FolderTile, QFrame#FolderTile[active="true"]'
                " { border: %dpx solid %s; }"
                'QFrame#FolderTile[locked="true"] { border: %dpx dashed %s; }'
                % (width, color, max(2, width + 1), color)
            )
        else:
            tile.setStyleSheet("")
        base = 22 if self.density == "compact" else 26
        tile.view.verticalHeader().setDefaultSectionSize(
            int(round(base * theme.form_density(form)))
        )

    def _apply_look(self) -> None:
        style = self._state.get("style", "gruvbox-material")
        size = int(self._state.get("font_size", 10) or 10)
        form = self._state.get("form", "classic")
        qss = theme.build_qss(style, size, form)
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(qss)
            app.setPalette(theme.build_palette(style))
            app.setFont(QFont("Microsoft YaHei UI", size))
        self.setStyleSheet(qss)
        for tile in self.tiles:
            self._apply_tile_skin(tile)
            for widget in (tile, tile.view.viewport()):
                widget.style().unpolish(widget)
                widget.style().polish(widget)
                widget.update()
        self.update()

    def register_transfer(self, label: str, target: str, total: int, cancel=None):
        from task_panel import TransferTask

        task = TransferTask(label=label, target=target, total=max(1, total), cancel=cancel)
        self.transfer_tasks.append(task)
        del self.transfer_tasks[:-30]
        return task

    def _open_in_new_group(self, path: str) -> None:
        self.open_paths_as_new_group(self._next_group_name(), [path])

    def _on_queue_changed(self) -> None:
        dialog = getattr(self, "_task_dialog", None)
        if dialog is not None and dialog.isVisible():
            dialog.reload()

    def toggle_transfer_pause(self) -> None:
        if self.transfer_queue.paused:
            self.transfer_queue.resume()
            self.status.showMessage("传输队列已继续", 2500)
        else:
            self.transfer_queue.pause()
            self.status.showMessage("已暂停：正在跑的任务会做完，后面的排队等待", 3500)

    def _ensure_tray(self) -> None:
        if self.tray is None:
            from tray import TrayIcon

            self.tray = TrayIcon(self)
            self.tray.show()

    def _toggle_tray(self, enabled: bool) -> None:
        self.minimize_to_tray = bool(enabled)
        if enabled:
            self._ensure_tray()
            self.status.showMessage("关闭窗口时会缩到托盘，双击托盘图标回来", 3500)
        elif self.tray is not None:
            self.tray.hide()
        self._schedule_save()

    def _quit_app(self) -> None:
        self._persist_now()
        if self.tray is not None:
            self.tray.hide()
        QApplication.quit()

    def _persist_now(self) -> None:
        try:
            self._persist()
        except Exception:  # noqa: BLE001
            pass

    def _toggle_shell_menu(self, enabled: bool) -> None:
        ok = shellmenu.install() if enabled else shellmenu.uninstall()
        if not ok:
            self.status.showMessage("写入注册表失败，可能被安全软件拦截", 4000)
            self._rebuild_settings_menu()
            return
        self.status.showMessage(
            "已加入资源管理器右键菜单（文件夹上右键可见）" if enabled else "已从右键菜单移除",
            3500,
        )
        self._rebuild_settings_menu()

    def _toggle_hotkey(self, enabled: bool) -> None:
        if enabled:
            ok = self.hotkey.register(self._summon)
            if not ok:
                self._hotkey_enabled = False
                self.status.showMessage(
                    "注册全局热键失败：Ctrl+Alt+Space 可能已被其它程序占用", 5000
                )
                self._rebuild_settings_menu()
                return
            self._hotkey_enabled = True
            self.status.showMessage("已启用：Ctrl+Alt+Space 唤出窗口", 3000)
        else:
            self.hotkey.unregister()
            self._hotkey_enabled = False
            self.status.showMessage("已关闭全局热键", 2500)
        self._schedule_save()

    def _summon(self) -> None:
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()

    def open_task_panel(self) -> None:
        from task_panel import TaskListDialog

        dialog = getattr(self, "_task_dialog", None)
        if dialog is None or not dialog.isVisible():
            dialog = TaskListDialog(self, self)
            dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
            self._task_dialog = dialog
        dialog.reload()
        dialog.show()
        dialog.raise_()

    def open_terminal_panel(self) -> None:
        from terminal_panel import TerminalPanel

        tile = self._active_tile()
        cwd = tile.current_path if tile else os.path.expanduser("~")
        dialog = getattr(self, "_terminal", None)
        if dialog is None or not dialog.isVisible():
            dialog = TerminalPanel(cwd, self)
            dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
            self._terminal = dialog
        else:
            dialog.set_cwd(cwd)
        dialog.show()
        dialog.raise_()

    def apply_auto_tags(self, tile, rules: list[dict]) -> int:
        """按规则给当前目录的文件打色标，返回命中数量。"""
        if tile is None or not rules:
            return 0
        import tagging

        try:
            names = os.listdir(tile.current_path)
        except OSError:
            return 0
        hits = 0
        for name in names:
            path = os.path.join(tile.current_path, name)
            if not os.path.isfile(path):
                continue
            ext = os.path.splitext(name)[1].lower()
            for rule in rules:
                pattern = str(rule.get("ext", "")).lower().strip()
                color = rule.get("color")
                if not pattern or not color:
                    continue
                if pattern == ext or pattern == "*":
                    key = tagging.norm(path)
                    spec = dict(self.tags.get(key, {}))
                    spec["c"] = color
                    self.tags[key] = spec
                    hits += 1
                    break
        if hits:
            for workspace in self.workspaces:
                for t in workspace.tiles:
                    try:
                        t.view.viewport().update()
                    except RuntimeError:
                        continue
            self._schedule_save()
        return hits

    def open_auto_tag_dialog(self) -> None:
        from auto_tag_dialog import AutoTagDialog

        dialog = AutoTagDialog(self.auto_tags, self)
        if dialog.exec() == AutoTagDialog.DialogCode.Accepted:
            self.auto_tags = dialog.rules()
            tile = self._active_tile()
            hits = self.apply_auto_tags(tile, self.auto_tags)
            self.status.showMessage(f"规则已保存，本次给 {hits} 个文件打了标", 3500)

    def _toggle_info_panel(self, enabled: bool) -> None:
        self.info_dock.setVisible(bool(enabled))
        if enabled:
            self._refresh_info_panel()

    def toggle_info_panel(self) -> None:
        self._toggle_info_panel(not self.info_dock.isVisible())

    def _refresh_info_panel(self) -> None:
        if not self.info_dock.isVisible():
            return
        tile = self._active_tile()
        paths = tile.selected_paths() if tile else []
        if paths:
            self.info_panel.show_path(paths[0])
        else:
            self.info_panel.show_path(tile.current_path if tile else "")

    def open_treemap(self) -> None:
        from treemap import TreemapDialog

        tile = self._active_tile()
        if tile is None:
            self.status.showMessage("先打开一个文件夹", 2500)
            return
        TreemapDialog(tile.current_path, self).exec()

    def open_tag_view(self) -> None:
        from tagview import TagViewDialog

        TagViewDialog(self, self).exec()

    def open_big_files(self) -> None:
        from diskclean import BigFileDialog

        tile = self._active_tile()
        BigFileDialog(tile.current_path if tile else os.path.expanduser("~"), self).exec()

    def open_empty_dirs(self) -> None:
        from diskclean import EmptyDirDialog

        tile = self._active_tile()
        EmptyDirDialog(tile.current_path if tile else os.path.expanduser("~"), self).exec()

    def open_similar_images(self) -> None:
        from similar import SimilarImageDialog

        tile = self._active_tile()
        SimilarImageDialog(tile.current_path if tile else os.path.expanduser("~"), self).exec()

    def open_recycle_bin(self) -> None:
        from recyclebin_dialog import RecycleBinDialog

        RecycleBinDialog(self).exec()

    def open_dual_pane(self) -> None:
        from dualpanel import DualPaneDialog

        tiles = self.tiles
        left = tiles[0].current_path if tiles else os.path.expanduser("~")
        right = tiles[1].current_path if len(tiles) > 1 else left
        pane = getattr(self, "_dual_pane", None)
        if pane is None:
            pane = DualPaneDialog(left, right, self)
            self._dual_pane = pane
        else:
            pane.left.navigate(left)
            pane.right.navigate(right)
        pane.show()
        pane.raise_()
        pane.activateWindow()
        self._dual_pane.activateWindow()

    def open_photo_rename(self) -> None:
        from photo_rename import PHOTO_EXTS, PhotoRenameDialog

        tile = self._active_tile()
        if tile is None:
            return
        paths = [p for p in tile.selected_paths() if os.path.splitext(p)[1].lower() in PHOTO_EXTS]
        if not paths:
            folder = tile.current_path
            try:
                paths = [
                    os.path.join(folder, name)
                    for name in os.listdir(folder)
                    if os.path.splitext(name)[1].lower() in PHOTO_EXTS
                ]
            except OSError:
                paths = []
        if not paths:
            self.status.showMessage("这个文件夹里没找到照片", 3000)
            return
        dialog = PhotoRenameDialog(paths, self)
        dialog.exec()
        if dialog.done_count:
            tile.refresh()

    def open_audit_dialog(self) -> None:
        from audit_dialog import AuditDialog

        AuditDialog(self).exec()

    def open_smart_folders(self) -> None:
        from smartfolder import SmartFolderDialog

        SmartFolderDialog(self, self, notes=getattr(self, "notes", None)).exec()

    def open_versions_dialog(self) -> None:
        from versions_dialog import VersionsDialog

        tile = self._active_tile()
        paths = tile.selected_paths() if tile else []
        if len(paths) != 1:
            self.status.showMessage("先选中一个文件再查看版本历史", 2500)
            return
        VersionsDialog(paths[0], self).exec()

    def open_organize_dialog(self) -> None:
        from organize import OrganizeDialog

        tile = self._active_tile()
        if tile is None:
            self.status.showMessage("先打开一个文件夹", 2500)
            return
        dialog = OrganizeDialog(tile.current_path, self)
        dialog.exec()
        tile.refresh()

    def open_schedule_dialog(self) -> None:
        from scheduler import SyncScheduleDialog

        SyncScheduleDialog(self).exec()

    def open_compare_dialog(self) -> None:
        from compare_dialog import CompareDialog

        tiles = list(self.tiles)
        if len(tiles) < 2:
            self.status.showMessage("需要至少两张卡片才能对比", 3000)
            return
        left, right = tiles[0], tiles[1]
        active = self._active_tile()
        if active is not None and active in tiles:
            left = active
            right = next(tile for tile in tiles if tile is not active)
        dialog = CompareDialog(left, right, self)
        dialog.exec()

    def open_dupes_dialog(self) -> None:
        from dupes_dialog import DupesDialog

        if not self.tiles:
            self.status.showMessage("先打开文件夹再查找重复文件", 3000)
            return
        dialog = DupesDialog(list(self.tiles), self)
        dialog.exec()

    def _open_favorite(self, path: str) -> None:
        tile = self._active_tile()
        if tile is not None and os.path.isdir(path):
            tile.navigate(path)
        else:
            self.add_folder(path, activate=True)

    def _clear_favorites(self) -> None:
        self.favorites.clear()
        self._update_completions()
        self._refresh_bookmarks()
        self._schedule_save()
        self.status.showMessage("已清空收藏路径", 2500)

    def _refresh_bookmarks(self) -> None:
        bar = getattr(self, "bookmark_bar", None)
        if bar is not None:
            bar.set_paths(self.favorites)

    def _remove_bookmark(self, path: str) -> None:
        if path in self.favorites:
            self.favorites.remove(path)
            self._update_completions()
            self._refresh_bookmarks()
            self._schedule_save()
            self.status.showMessage(f"已从书签移除：{os.path.basename(path) or path}", 2500)

    def favorite_active_path(self) -> None:
        tile = self._active_tile()
        if tile is None:
            self.status.showMessage("先打开一个文件夹", 2500)
            return
        path = tile.current_path
        if path in self.favorites:
            self.favorites.remove(path)
            self.status.showMessage(f"已取消收藏：{path}", 3000)
        else:
            self.favorites.append(path)
            self.status.showMessage(f"已收藏：{path}（顶栏书签里可见）", 3500)
        self._update_completions()
        self._refresh_bookmarks()
        self._schedule_save()

    def _update_completions(self) -> None:
        items = list(dict.fromkeys(self.favorites + self._recent_paths))
        tile = self._active_tile()
        if tile is not None:
            try:
                entries = sorted(os.listdir(tile.current_path))[:400]
                items += [
                    os.path.join(tile.current_path, name)
                    for name in entries
                    if os.path.isdir(os.path.join(tile.current_path, name))
                ]
            except OSError:
                pass
        seen = []
        for item in items:
            if item not in seen:
                seen.append(item)
        for workspace in self.workspaces:
            for tile in workspace.tiles:
                try:
                    tile.path_bar.set_completions(seen)
                except (RuntimeError, AttributeError):
                    continue

    def _command_list(self) -> list[tuple[str, str, object]]:
        """命令面板的条目：标题 / 快捷键提示 / 回调。"""
        tile = self._active_tile()
        return [
            ("添加文件夹", "Ctrl+O", self.add_folder_dialog),
            ("新建组", "Ctrl+T", self.new_group_dialog),
            ("关闭当前组", "Ctrl+W", self.close_active),
            ("刷新当前卡片", "Ctrl+R", lambda: self._active_call("refresh")),
            ("刷新全部", "Ctrl+Shift+R", self.refresh_all),
            ("搜索子目录", "Ctrl+Shift+F", lambda: self.open_search_dialog(None)),
            ("全盘搜 Everything", "", self.open_everything_search),
            ("智能文件夹", "Ctrl+Alt+F", self.open_smart_folders),
            ("快速预览选中文件", "空格", lambda: self._preview_active()),
            ("撤销上一步", "Ctrl+Z", self.undo_last),
            ("收藏当前路径", "Ctrl+D", self.favorite_active_path),
            ("目录对比", "", self.open_compare_dialog),
            ("目录同步", "", self.open_compare_dialog),
            ("查找重复文件", "", self.open_dupes_dialog),
            ("按规则整理当前文件夹", "", self.open_organize_dialog),
            ("从模板新建文件夹结构", "", lambda: self.open_folder_template(None)),
            ("磁盘占用 treemap", "", self.open_treemap),
            ("标签视图", "", self.open_tag_view),
            ("版本历史", "", self.open_versions_dialog),
            ("操作日志", "", self.open_audit_dialog),
            ("目录快照时间线", "", self.open_snapshot_dialog),
            ("暂存架", "", self.open_shelf),
            ("弹出为独立窗口", "", self.detach_tile),
            ("重复文件夹检测", "", self.open_folder_dupes),
            ("大小警戒线", "", self.open_size_alert_dialog),
            ("目录指纹对比", "", self.open_fingerprint_dialog),
            ("今日变更汇总", "", self.open_today_changes),
            ("目录体积趋势", "", self.open_size_trend),
            ("导出目录清单", "", self.open_export_list),
            ("目录体检", "", self.open_checkup),
            ("添加网络位置", "", self.open_net_place),
            ("批量新建文件夹", "", self.open_bulk_folders),
            ("联动导航（开/关）", "", lambda: self.toggle_link_nav(not self.link_nav)),
            ("撤销历史", "", self.open_undo_history),
            ("卡片批量管理", "", self.open_tile_manager),
            ("链接检测", "", self.open_link_dialog),
            ("展开目录树", "", lambda: self.open_dir_tree(None)),
            ("看板轮播（开/关）", "", lambda: self.toggle_carousel(not self.carousel_on)),
            ("轮播间隔", "", self.set_carousel_options),
            ("按拍摄日期重命名照片", "", self.open_photo_rename),
            ("大文件清单", "", self.open_big_files),
            ("空文件夹清理", "", self.open_empty_dirs),
            ("相似图片查找", "", self.open_similar_images),
            ("回收站", "", self.open_recycle_bin),
            ("双栏模式", "", self.open_dual_pane),
            ("自动打标规则", "", self.open_auto_tag_dialog),
            ("传输任务", "", self.open_task_panel),
            ("终端面板", "", self.open_terminal_panel),
            ("在终端中打开此处", "", self.open_terminal_here),
            ("计划同步", "", self.open_schedule_dialog),
            ("编辑文件夹备注", "", lambda: self.edit_note(tile)),
            ("保存当前场景", "", self.save_scene),
            ("备份与恢复", "", self.open_backup_dialog),
            ("更多配色", "", self.open_palette_dialog),
            ("打开配置目录", "", self._open_userdata),
            ("双栏同步滚动开关", "", lambda: self._set_sync_scroll(not self.sync_scroll)),
            ("暂停/继续传输队列", "", self.toggle_transfer_pause),
        ]

    def open_command_palette(self) -> None:
        from command_palette import CommandPalette

        dialog = CommandPalette(self._command_list(), self)
        dialog.exec()

    def _preview_active(self) -> None:
        tile = self._active_tile()
        if tile is not None:
            tile._preview.toggle()

    def _remember_search(self, keyword: str) -> None:
        keyword = keyword.strip()
        if not keyword:
            return
        self.search_history = [k for k in self.search_history if k != keyword]
        self.search_history.insert(0, keyword)
        del self.search_history[30:]
        self._schedule_save()

    def _add_to_jump_list(self, path: str) -> None:
        try:
            import ctypes

            ctypes.windll.shell32.SHAddToRecentDocs(3, ctypes.c_wchar_p(path))
        except Exception:  # noqa: BLE001
            pass

    def _remember_recent(self, path: str) -> None:
        key = os.path.normcase(path)
        self._recent_paths = [
            item for item in self._recent_paths if os.path.normcase(item) != key
        ]
        self._recent_paths.insert(0, path)
        del self._recent_paths[60:]
        self._add_to_jump_list(path)
        self._update_completions()

    def open_search_dialog(self, tile=None) -> None:
        from search_dialog import SearchDialog

        target = tile or self._active_tile()
        if target is None:
            self.status.showMessage("先添加一个文件夹再搜索", 3000)
            return
        dialog = SearchDialog(target, self, notes=self.notes, history=self.search_history)
        dialog._history_cb = self._remember_search
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        dialog.input.setFocus()

    def open_everything_search(self) -> None:
        """全盘搜：问一个关键字，直接用 Everything 查，结果落到搜索窗口里。"""
        from PySide6.QtWidgets import QInputDialog
        from search_dialog import SearchDialog

        target = self._active_tile()
        if target is None:
            self.status.showMessage("先添加一个文件夹再搜索", 3000)
            return
        keyword, ok = QInputDialog.getText(self, "全盘搜（Everything）", "关键字（支持 Everything 语法）：")
        keyword = (keyword or "").strip()
        if not ok or not keyword:
            return
        dialog = SearchDialog(target, self, notes=self.notes, history=self.search_history)
        dialog._history_cb = self._remember_search
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        dialog.run_everything(keyword)

    def open_palette_dialog(self) -> None:
        from palette_dialog import PaletteDialog

        current = self._state.get("style", "gruvbox-material")
        dialog = PaletteDialog(current, self._preview_style, self)
        result = dialog.exec()
        if result and dialog.accepted_with_selection:
            self._set_style(dialog.selected_style())
        else:
            self._set_style(current)  # 取消：退回原来的

    def _preview_style(self, key: str) -> None:
        self._state["style"] = key
        self._apply_look()

    def _set_form(self, key: str) -> None:
        self._state["form"] = key
        self._apply_look()
        self._schedule_save()
        self.status.showMessage(f"形态：{theme.FORM_LABELS.get(key, key)}", 3000)

    def _set_font_size(self, size: int) -> None:
        self._state["font_size"] = int(size)
        self._apply_look()
        self._schedule_save()
        self.status.showMessage(f"字体大小：{size}pt", 3000)

    def _set_style(self, key: str) -> None:
        self._state["style"] = key
        self._apply_look()
        self._schedule_save()
        self.status.showMessage(f"外观：{theme.STYLE_LABELS.get(key, key)}", 3000)

    def _toggle_autostart(self, checked: bool) -> None:
        ok, message = autostart.set_enabled(bool(checked))
        self.status.showMessage(message, 4000)

    def _open_userdata(self) -> None:
        try:
            os.startfile(str(store.DATA_DIR))  # noqa: S606
        except Exception:  # noqa: BLE001
            self.status.showMessage("打不开配置目录", 3000)

    def open_backup_dialog(self) -> None:
        dialog = BackupDialog(self)
        dialog.exec()
        if dialog.restored:
            QMessageBox.information(
                self,
                "备份与恢复",
                "配置已恢复，重启程序（关闭后重新双击启动脚本）后生效。",
            )

    def _show_group_tab_menu(self, item: TabItem, global_pos: QPoint) -> None:
        index = self.tab_strip.index_of(item)
        if index < 0:
            return
        menu = QMenu(self)
        act_activate = QAction("切换到该组", menu)
        act_activate.triggered.connect(lambda: self._switch_workspace(index))
        act_rename = QAction("重命名组…", menu)
        act_rename.triggered.connect(lambda: self._rename_workspace(index))
        act_add = QAction("添加文件夹到该组…", menu)
        act_add.triggered.connect(
            lambda: (self._switch_workspace(index), self.add_folder_dialog())
        )
        act_save = QAction("存为常用组合…", menu)
        act_save.triggered.connect(lambda: self._save_workspace_as_group(index))
        combo_index = self._find_group(self.workspaces[index].name)
        act_update = None
        if combo_index is not None:
            act_update = QAction(f"用当前文件夹更新「{self.groups[combo_index]['name']}」", menu)
            act_update.triggered.connect(lambda: self._update_workspace_group(index))
        act_close = QAction("关闭该组", menu)
        act_close.triggered.connect(lambda: self._remove_workspace(index))
        act_others = QAction("关闭其他组", menu)
        act_others.triggered.connect(
            lambda: (self._switch_workspace(index), self.close_others())
        )
        act_all = QAction("全部关闭", menu)
        act_all.triggered.connect(self.close_all)

        menu.addAction(act_activate)
        menu.addAction(act_rename)
        menu.addAction(act_add)
        menu.addSeparator()
        menu.addAction(act_save)
        if act_update is not None:
            menu.addAction(act_update)
        menu.addSeparator()
        menu.addAction(act_close)
        menu.addAction(act_others)
        menu.addAction(act_all)
        menu.exec(global_pos)

    def _rename_workspace(self, index: int) -> None:
        if not (0 <= index < len(self.workspaces)):
            return
        workspace = self.workspaces[index]
        name, ok = QInputDialog.getText(self, "重命名组", "组名：", text=workspace.name)
        if ok and name.strip():
            workspace.name = name.strip()
            if 0 <= index < len(self.tab_strip.items):
                self.tab_strip.update_title(self.tab_strip.items[index])
            self._schedule_save()

    def _find_group(self, name: str) -> int | None:
        """按名字找常用组合（组名和组合名对得上，才谈得上「更新」）。"""
        wanted = (name or "").strip()
        if not wanted:
            return None
        for index, group in enumerate(self.groups):
            if str(group.get("name", "")).strip() == wanted:
                return index
        return None

    def _update_workspace_group(self, index: int) -> None:
        """把这一组现在开着的文件夹写回同名的常用组合。"""
        if not (0 <= index < len(self.workspaces)):
            return
        workspace = self.workspaces[index]
        combo_index = self._find_group(workspace.name)
        if combo_index is None:
            self.status.showMessage(f"没有名为「{workspace.name}」的常用组合", 3000)
            return

        paths: list[str] = []
        for tile in workspace.tiles:
            path = tile.current_path
            if path and path not in paths:
                paths.append(path)
        if not paths:
            self.status.showMessage("该组没有文件夹，没法更新", 3000)
            return

        group = self.groups[combo_index]
        old = list(group.get("folders") or [])
        if old == paths:
            self.status.showMessage(f"「{group['name']}」没有变化", 3000)
            return
        group["folders"] = paths
        self._schedule_save()
        added = len([p for p in paths if p not in old])
        removed = len([p for p in old if p not in paths])
        detail = []
        if added:
            detail.append(f"新增 {added}")
        if removed:
            detail.append(f"去掉 {removed}")
        self.status.showMessage(
            f"已更新「{group['name']}」：{len(paths)} 个文件夹"
            + (f"（{'，'.join(detail)}）" if detail else ""),
            4500,
        )

    def _save_workspace_as_group(self, index: int) -> None:
        if not (0 <= index < len(self.workspaces)):
            return
        workspace = self.workspaces[index]
        paths = [tile.current_path for tile in workspace.tiles]
        if not paths:
            self.status.showMessage("该组没有可保存的文件夹", 3000)
            return
        dialog = GroupEditorDialog(self, "把该组存为常用组合", workspace.name, paths)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self.groups.append(dialog.result_group())
        self._schedule_save()
        self.status.showMessage(f"已固定「{self.groups[-1]['name']}」", 4000)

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
        # 画布模式已经去掉，旧版本留下的键顺手清掉，别让配置文件越积越乱
        for stale in ("free_layout", "free_geo"):
            self._state.pop(stale, None)
        geometry = bytes(self.saveGeometry().toBase64()).decode("ascii")
        workspaces: list[dict] = []
        all_tabs: list[dict] = []
        all_folders: list[str] = []
        for workspace in self.workspaces:
            tabs = [
                {
                    "root": tile.root_path,
                    "path": tile.current_path,
                    "view_mode": tile.view_mode,
                }
                for tile in workspace.tiles
            ]
            seen = {os.path.normcase(tab["path"]) for tab in tabs}
            for entry in workspace.unavailable:
                key = self._tab_key(entry)
                if key and key not in seen:
                    tabs.append(entry)
                    seen.add(key)
            if not tabs:
                continue
            workspaces.append(
                {
                    "name": workspace.name,
                    "active": (
                        max(0, min(workspace.active, len(workspace.tiles) - 1))
                        if workspace.tiles
                        else 0
                    ),
                    "tabs": tabs,
                }
            )
            all_tabs.extend(tabs)
            all_folders.extend(tile.root_path for tile in workspace.tiles)

        active_workspace = (
            self._ws_index if 0 <= self._ws_index < len(workspaces) else 0
        )
        save_state(
            {
                "folders": all_folders,
                "tabs": all_tabs,
                "workspaces": workspaces,
                "active_workspace": active_workspace,
                "minimize_to_tray": bool(self.minimize_to_tray),
                "hotkey": bool(self._hotkey_enabled),
                "search_history": list(self.search_history[:30]),
                "auto_tags": list(self.auto_tags),
                "column_widths": dict(list(self.column_widths.items())[-200:]),
                "thumb_size": self.thumb_size,
                "density": self.density,
                "notes": dict(self.notes),
                "columns": dict(self.columns),
                "scenes": list(self.scenes),
                "tags": dict(self.tags),
                "favorites": list(self.favorites),
                "size_alerts": dict(self.size_alerts),
                "link_nav": bool(self.link_nav),
                "recent_paths": list(self._recent_paths[:60]),
                "sync_scroll": self.sync_scroll,
                "scroll_positions": dict(list(self._scroll_memory.items())[-300:]),
                "sort_key": self.sort_key,
                "sort_desc": self.sort_desc,
                "view_mode": self.default_view_mode,
                "active": max(0, self._active),
                "mode": self.mode,
                "min_tile_width": self.min_tile_width,
                "layout_cols": self.cols_lock,
                "groups": self.groups,
                "geometry": geometry,
                "maximized": self.isMaximized(),
            }
        )

    def _restore_tile(self, workspace: Workspace, entry: dict) -> FolderTile | None:
        root = entry.get("root")
        path = entry.get("path") or root
        target = path if isinstance(path, str) and os.path.isdir(path) else None
        if target is None and isinstance(root, str) and os.path.isdir(root):
            target = root
        if target is None:
            return None
        norm = normalize_dir(target)
        tile = FolderTile(
            norm,
            self.model,
            self.grid_host,
            sort_key=self.sort_key,
            sort_desc=self.sort_desc,
            view_mode=self.default_view_mode,
        )
        self._connect_tile(tile)
        workspace.tiles.append(tile)
        self._apply_preview_scale(tile)
        tile.set_show_folder_size(bool(self._state.get("show_folder_size", True)))
        view_mode = entry.get("view_mode")
        if view_mode in ("list", "details"):
            tile.set_view_mode(view_mode)
        self.model.setRootPath(norm)
        return tile

    def _preview_scale(self) -> float:
        try:
            return float(self._state.get("preview_scale", 1.5) or 1.5)
        except (TypeError, ValueError):
            return 1.5

    def _apply_preview_scale(self, tile) -> None:
        """空格预览的显示倍率：默认 1.5，设置里可调。"""
        scale = self._preview_scale()
        for name in ("_preview", "_preview_grid"):
            controller = getattr(tile, name, None)
            if controller is not None:
                try:
                    controller.set_scale(scale)
                except Exception:  # noqa: BLE001
                    pass

    def set_preview_scale(self, scale: float) -> None:
        self._state["preview_scale"] = float(scale)
        for tile in self.tiles:
            self._apply_preview_scale(tile)
        self._schedule_save()
        self.status.showMessage(f"空格预览大小：{scale:g} 倍", 3000)

    def _apply_open_mode(self) -> None:
        shellops.set_via_explorer(bool(self._state.get("open_via_explorer", True)))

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

        raw_workspaces = self._state.get("workspaces")
        if not isinstance(raw_workspaces, list) or not raw_workspaces:
            entries = self._state.get("tabs")
            if not isinstance(entries, list) or not entries:
                entries = [
                    {"root": p, "path": p} for p in self._state.get("folders", [])
                ]
            raw_workspaces = (
                [
                    {
                        "name": "组 1",
                        "active": self._state.get("active", 0),
                        "tabs": entries,
                    }
                ]
                if entries
                else []
            )

        unavailable_count = 0
        for ws_entry in raw_workspaces:
            if not isinstance(ws_entry, dict):
                continue
            name = str(ws_entry.get("name") or "").strip() or self._next_group_name()
            workspace = Workspace(name)
            self.workspaces.append(workspace)
            tabs = ws_entry.get("tabs")
            if not isinstance(tabs, list):
                tabs = []
            if not tabs:
                continue
            for entry in tabs:
                if not isinstance(entry, dict):
                    continue
                tile = self._restore_tile(workspace, entry)
                if tile is not None:
                    continue
                key = self._tab_key(entry)
                if key and all(
                    self._tab_key(item) != key for item in workspace.unavailable
                ):
                    workspace.unavailable.append(
                        {
                            "root": (
                                entry.get("root")
                                if isinstance(entry.get("root"), str)
                                else ""
                            ),
                            "path": (
                                entry.get("path")
                                if isinstance(entry.get("path"), str)
                                else ""
                            ),
                            "view_mode": entry.get("view_mode", "list"),
                        }
                    )
                    unavailable_count += 1
            try:
                active = int(ws_entry.get("active", 0) or 0)
            except (TypeError, ValueError):
                active = 0
            workspace.active = (
                max(0, min(active, len(workspace.tiles) - 1))
                if workspace.tiles
                else 0
            )
            self.tab_strip.add_tab(workspace)
            self._update_tab_tooltip(workspace)

        if self.workspaces:
            try:
                active_ws = int(self._state.get("active_workspace", 0) or 0)
            except (TypeError, ValueError):
                active_ws = 0
            self._ws_index = max(0, min(active_ws, len(self.workspaces) - 1))
            workspace = self.workspaces[self._ws_index]
            self._active = workspace.active if workspace.tiles else -1
            self.tab_strip.set_active(self._ws_index)
            if workspace.tiles:
                for i, tile in enumerate(workspace.tiles):
                    tile.set_active(i == self._active)
        else:
            self._ws_index = -1
            self._active = -1

        self.cols_btn.setText(f"列数：{self.cols_lock}" if self.cols_lock else "列数：自动")
        arrow = "↑" if not self.sort_desc else "↓"
        self.sort_btn.setText(f"排序：{'名称' if self.sort_key == 'name' else '日期'} {arrow}")
        self._schedule_reflow()
        if unavailable_count:
            self.status.showMessage(
                f"{unavailable_count} 个上次打开的文件夹当前不可用，已保留记录",
                6000,
            )
        elif self.workspaces:
            self.status.clearMessage()
        if self._state.get("maximized"):
            self.showMaximized()

    def _auto_backup(self) -> None:
        """退出时按设置做本地快照，必要时上传云端；任何失败都静默，不挡关窗。"""
        try:
            settings = backup.load_settings()
        except Exception:  # noqa: BLE001
            return
        if settings.get("auto_local"):
            try:
                backup.local_backup("exit")
                backup.prune(int(settings.get("keep") or backup.DEFAULT_KEEP))
            except Exception:  # noqa: BLE001
                pass
        if not settings.get("auto_upload"):
            return
        webdav = settings.get("webdav") or {}
        if not webdav.get("url"):
            return
        try:
            client = backup.WebDav(
                webdav.get("url", ""),
                webdav.get("user", ""),
                webdav.get("password", ""),
                webdav.get("dir", ""),
                timeout=10,
            )
            client.upload(store.STATE_FILE)
        except Exception:  # noqa: BLE001
            pass

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.minimize_to_tray and self.tray is not None:
            event.ignore()
            self.hide()
            return
        usage.record_session([tile.current_path for tile in self.tiles])
        self._persist()
        self._auto_backup()
        app = QApplication.instance()
        if app is not None and getattr(self, "_mouse_nav", None) is not None:
            app.removeEventFilter(self._mouse_nav)
        super().closeEvent(event)
