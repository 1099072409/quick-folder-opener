"""文件夹卡片：地址栏 + 导航历史 + 筛选/排序 + 列表/详情 + 文件操作入口。"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import icons
from archive_view import ArchiveView, looks_like_archive
from groupview import GroupView
from image_viewer import ImageViewer, is_image
from preview import PreviewController
from sizestat import SizeWorker, human_size
from tagging import TagDelegate
from thumbgrid import ThumbCache, ThumbDelegate
from typeahead import TypeAhead
from watch import DirWatcher
import shellops
from fileops import format_size, selected_summary
from pathbar import PathBar
from PySide6.QtCore import (
    QEvent,
    QItemSelectionModel,
    QModelIndex,
    QObject,
    QPoint,
    QSize,
    QSortFilterProxyModel,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QAction, QCursor
from PySide6.QtWidgets import (
    QListView,
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QDialog,
    QFileSystemModel,
    QFrame,
    QHeaderView,
    QToolTip,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QStackedLayout,
    QToolButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)


def open_in_explorer(path: str) -> None:
    try:
        if sys.platform.startswith("win"):
            subprocess.Popen(["explorer", os.path.normpath(path)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", path])
        else:
            subprocess.Popen(["xdg-open", os.path.dirname(path) or path])
    except Exception:
        pass


def open_with_default(path: str) -> None:
    """默认程序打开。Windows 上走带 IDList 的 ShellExecuteEx，
    这样「照片」才认得同目录的其它图片，能用左右键翻页。"""
    import shellops

    if shellops.open_default(path):
        return
    try:
        if sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception:
        pass


def normalize_dir(path: str) -> str:
    p = Path(path).expanduser()
    try:
        p = p.resolve()
    except Exception:
        p = Path(os.path.abspath(str(p)))
    text = str(p)
    if len(text) > 3 and text.endswith(("\\", "/")):
        text = text.rstrip("\\/")
    return text


def dir_display_name(path: str) -> str:
    p = Path(path)
    return p.name or p.anchor.rstrip("\\/") or path


RUNNABLE_EXTS = {
    ".exe", ".bat", ".cmd", ".com", ".msi", ".ps1", ".vbs", ".vbe", ".js", ".jse",
    ".wsf", ".wsh", ".lnk", ".reg", ".inf", ".msc", ".cpl", ".scr", ".jar",
}


def _is_runnable(path: str) -> bool:
    """能不能「以管理员身份运行」：可执行类文件才给这一项。"""
    return os.path.splitext(path)[1].lower() in RUNNABLE_EXTS


class _HoverTip(QObject):
    """鼠标停 0.2 秒就弹出完整文件名。Qt 默认要 0.7 秒，太慢。"""

    DELAY_MS = 200

    def __init__(self, tile, view) -> None:
        super().__init__(tile)
        self.tile = tile
        self.view = view
        self._index = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(self.DELAY_MS)
        self._timer.timeout.connect(self._show)
        view.viewport().installEventFilter(self)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        kind = event.type()
        if kind == QEvent.Type.MouseMove:
            index = self.view.indexAt(event.position().toPoint())
            if index != self._index:
                self._index = index
                QToolTip.hideText()
                if index.isValid():
                    self._timer.start()
        elif kind in (QEvent.Type.Leave, QEvent.Type.MouseButtonPress, QEvent.Type.Wheel):
            self._timer.stop()
            QToolTip.hideText()
            self._index = None
        return False

    def _show(self) -> None:
        if self._index is None or not self._index.isValid():
            return
        text = self.tile._proxy.data(self._index, Qt.ItemDataRole.ToolTipRole)
        if text:
            QToolTip.showText(QCursor.pos(), text, self.view)


class FileSortProxy(QSortFilterProxyModel):
    """目录永远在前，组内按名称/修改日期排序。

    顺带承担两件事（都在 `data()` 里，避免再套一层代理）：
    - 目录行的大小列：走后台统计的缓存，没算完显示「…」
    - 新文件高亮：外部改动后被监控标出来的项，用强调底色画几秒
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._key = "name"
        self._desc = False
        self._text = ""
        self._tag_spec = None
        self._tags: dict = {}
        self._model_ref = None
        self._new_paths: set[str] = set()
        self._show_size = True
        self.setDynamicSortFilter(True)
        self.setFilterKeyColumn(0)
        self.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)

    # ---------------------------------------------------------------- 目录大小
    def set_show_size(self, enabled: bool) -> None:
        self._show_size = bool(enabled)
        self.invalidate()

    def set_new_paths(self, paths: set[str]) -> None:
        self._new_paths = {os.path.normcase(p) for p in paths}
        if self.rowCount():
            top = self.index(0, 0)
            bottom = self.index(self.rowCount() - 1, 3)
            self.dataChanged.emit(top, bottom)

    def _link_mark(self, path: str) -> str:
        cache = self.__dict__.setdefault("_link_cache", {})
        if path not in cache:
            try:
                import linkscan

                cache[path] = linkscan.link_kind(path)
            except Exception:  # noqa: BLE001
                cache[path] = ""
        return cache[path]

    def clear_link_cache(self) -> None:
        self._link_cache = {}

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):  # noqa: N802
        # 名字被列宽截断时，鼠标停上去看全名（不改变现有列宽）
        if index.isValid() and role == Qt.ItemDataRole.ToolTipRole:
            source = self.mapToSource(index)
            model = self.sourceModel()
            path = model.filePath(source) if model is not None else ""
            if path:
                name = os.path.basename(path) or path
                return name if index.column() != 0 else f"{name}\n{path}"
            return None
        if index.isValid() and index.column() == 0 and role == Qt.ItemDataRole.DisplayRole:
            src = self.mapToSource(index)
            path = self.sourceModel().filePath(src) if src.isValid() else ""
            if path and self._link_mark(path):
                return "↪ " + str(super().data(index, role))
        if index.isValid() and self._new_paths:
            if role == Qt.ItemDataRole.BackgroundRole and index.column() == 0:
                src = self.mapToSource(index)
                path = self.sourceModel().filePath(src) if src.isValid() else ""
                if path and os.path.normcase(path) in self._new_paths:
                    from PySide6.QtGui import QColor

                    return QColor(120, 150, 60, 70)
        if (
            self._show_size
            and index.isValid()
            and index.column() == 1
            and role == Qt.ItemDataRole.DisplayRole
        ):
            src = self.mapToSource(index)
            model = self.sourceModel()
            if src.isValid() and model.isDir(src):
                import foldersize

                cached = foldersize.get_cache().lookup(model.filePath(src))
                if cached is None:
                    return "…"
                size, count = cached
                return f"{format_size(size)} · {count} 项"
        return super().data(index, role)

    def bind_model(self, model) -> None:
        """记住源模型，用于按路径查标签。"""
        self._model_ref = model

    def set_sort(self, key: str, desc: bool) -> None:
        self._key = key if key in ("name", "date") else "name"
        self._desc = bool(desc)
        self.invalidate()
        self.sort(0, Qt.SortOrder.AscendingOrder)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = int(Qt.ItemDataRole.DisplayRole)):  # noqa: N802
        if orientation == Qt.Orientation.Horizontal and role == int(Qt.ItemDataRole.DisplayRole):
            labels = ("名称", "大小", "类型", "修改日期")
            if 0 <= section < len(labels):
                return labels[section]
        return super().headerData(section, orientation, role)

    def lessThan(self, left: QModelIndex, right: QModelIndex) -> bool:  # noqa: N802
        model = self.sourceModel()
        left_dir = model.isDir(left)
        right_dir = model.isDir(right)
        if left_dir != right_dir:
            return left_dir
        if self._key == "date":
            left_time = model.fileInfo(left).lastModified()
            right_time = model.fileInfo(right).lastModified()
            if left_time != right_time:
                return left_time > right_time if self._desc else left_time < right_time
        left_name = model.fileName(left).lower()
        right_name = model.fileName(right).lower()
        if left_name == right_name:
            return False
        return left_name > right_name if self._desc else left_name < right_name


class FolderTile(QFrame):
    closeRequested = Signal(object)
    activated = Signal(object)
    pathChanged = Signal(object)
    operationRequested = Signal(str)
    sortRequested = Signal(str, bool)
    searchRequested = Signal(object)
    openGroupRequested = Signal(str)   # 中键：在新组里打开该文件夹
    viewModeChanged = Signal(object, str)
    notice = Signal(str)
    navigated = Signal(str, str)   # (新路径, 旧路径)，联动导航用

    def __init__(
        self,
        path: str,
        model: QFileSystemModel,
        parent: QWidget | None = None,
        sort_key: str = "name",
        sort_desc: bool = False,
        view_mode: str = "list",
    ) -> None:
        super().__init__(parent)
        self.setObjectName("FolderTile")
        self.setProperty("active", False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_background_menu)

        self.root_path = normalize_dir(path)
        self.current_path = self.root_path
        self._model = model
        self._proxy = FileSortProxy(self)
        self._proxy.setSourceModel(model)
        self._proxy.set_sort(sort_key, sort_desc)
        self._history: list[str] = [self.root_path]
        self._hist_index = 0
        # 每个目录上次滚到哪：返回 / 前进时滚回原位，而不是每次都回到顶部
        self._hist_scroll: dict[str, int] = {}
        self._pending_scroll: tuple[str, int, int] | None = None
        self._scroll_timer: QTimer | None = None
        self._up_child = ""      # 刚「上一级」上来的那个子目录，给「前进」用
        self.view_mode = (
            view_mode if view_mode in ("list", "details", "grid", "group") else "list"
        )
        self.sort_key = sort_key
        self.sort_desc = sort_desc
        self.locked = False
        self._new_paths: set[str] = set()

        # 外部改动监听：别处动了这个目录，自己刷新并闪一下新增项
        self._watcher = DirWatcher(self)
        self._watcher.changed.connect(self._on_external_change)
        self._new_timer = QTimer(self)
        self._new_timer.setSingleShot(True)
        self._new_timer.setInterval(6000)
        self._new_timer.timeout.connect(self._clear_new_marks)

        # 目录大小算完就重画这一格（只关心自己目录下的）
        import foldersize

        self._size_cache = foldersize.get_cache()
        self._size_cache.ready.connect(self._on_size_ready)

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(5)

        # ---------- 头部：导航 + 地址栏 ----------
        header = QWidget(self)
        header.setObjectName("TileHeader")
        self.header = header  # 自由布局里靠它拖动整张卡片
        head = QHBoxLayout(header)
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(3)

        self.back_btn = self._nav_button(icons.back_icon(), "后退（Alt+←）", self.go_back)
        self.fwd_btn = self._nav_button(icons.forward_icon(), "前进（Alt+→）", self.go_forward)
        self.up_btn = self._nav_button(icons.up_icon(), "上一级（Backspace）", self.go_up)

        self.path_bar = PathBar(self.current_path)
        self.path_bar.navigateRequested.connect(self.navigate)
        self.path_bar.invalidPath.connect(lambda p: self.notice.emit(f"路径不存在：{p}"))
        self.path_bar.activated.connect(lambda: self.activated.emit(self))

        self.view_btn = self._nav_button(
            icons.list_icon() if self.view_mode == "list" else icons.details_icon(),
            "切换 列表 / 详情视图",
            self.toggle_view,
        )
        self.sort_btn = QToolButton(self)
        self.sort_btn.setObjectName("TileBtn")
        self.sort_btn.setText("⇅")
        self.sort_btn.setToolTip("这张卡片的排序方式（只影响本卡片）")
        self.sort_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sort_btn.setFixedSize(22, 22)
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
                lambda _checked=False, k=key, d=desc: self.set_sort(k, d)
            )
            self.sort_menu.addAction(action)
            self._sort_actions[(key, desc)] = action
        self.sort_btn.setMenu(self.sort_menu)

        self.tag_btn = QToolButton(self)
        self.tag_btn.setObjectName("TileBtn")
        self.tag_btn.setText("标签")
        self.tag_btn.setToolTip("按颜色标签 / 星标筛选")
        self.tag_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tag_btn.setFixedHeight(22)
        self.tag_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.tag_menu = QMenu(self.tag_btn)
        self._build_tag_menu()
        self.tag_btn.setMenu(self.tag_menu)

        self.search_btn = QToolButton(self)
        self.search_btn.setObjectName("TileBtn")
        self.search_btn.setText("搜")
        self.search_btn.setToolTip("搜索子目录（Ctrl+Shift+F）")
        self.search_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.search_btn.setFixedSize(24, 22)
        self.search_btn.clicked.connect(lambda: self.searchRequested.emit(self))

        self.refresh_btn = self._nav_button(icons.refresh_icon(), "刷新（F5）", self.refresh)
        self.refresh_btn.setIconSize(QSize(15, 15))
        self.close_btn = self._nav_button(icons.close_icon(), "移除此文件夹", self._emit_close)
        self.close_btn.setIconSize(QSize(14, 14))

        head.addWidget(self.back_btn)
        head.addWidget(self.fwd_btn)
        head.addWidget(self.up_btn)
        self.more_btn = QToolButton(self)
        self.more_btn.setObjectName("TileBtn")
        self.more_btn.setText("⋯")
        self.more_btn.setToolTip("更多：搜索 / 排序 / 标签筛选 / 备注")
        self.more_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.more_btn.setFixedSize(22, 22)
        self.more_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.more_menu = QMenu(self.more_btn)
        self.more_menu.addAction("搜索子目录…", lambda: self.searchRequested.emit(self))
        self.more_menu.addSeparator()
        self.sort_menu.setTitle("排序")
        self.more_menu.addMenu(self.sort_menu)
        self.tag_menu.setTitle("标签筛选")
        self.more_menu.addMenu(self.tag_menu)
        self.more_menu.addSeparator()
        self.more_menu.addAction("编辑备注…", self._edit_note)
        self.more_menu.addAction("刷新（F5）", self.refresh)
        self.more_menu.addSeparator()
        self.more_menu.addAction("关闭此卡片", self._emit_close)
        self.more_btn.setMenu(self.more_menu)

        # 标签 / 搜索 / 排序 三个按钮只作为菜单容器，不再直接摆在头部
        for hidden in (getattr(self, "tag_btn", None), getattr(self, "search_btn", None),
                       getattr(self, "sort_btn", None), getattr(self, "refresh_btn", None),
                       getattr(self, "close_btn", None)):
            if hidden is not None:
                hidden.hide()

        head.addWidget(self.path_bar, 1)
        self.lock_btn = QToolButton(self)
        self.lock_btn.setObjectName("TileBtn")
        self.lock_btn.setText("🔓")
        self.lock_btn.setToolTip("上锁：删除 / 重命名 / 移动前要先解锁（防手滑）")
        self.lock_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.lock_btn.setFixedSize(22, 22)
        self.lock_btn.clicked.connect(self.toggle_lock)
        head.addWidget(self.lock_btn)
        head.addWidget(self.view_btn)
        head.addWidget(self.more_btn)

        # ---------- 筛选框 ----------
        self.filter_edit = QLineEdit(self)
        self.filter_edit.setObjectName("TileFilter")
        self.filter_edit.setPlaceholderText("筛选当前文件夹…")
        self.filter_edit.setClearButtonEnabled(True)
        self.filter_edit.setFixedHeight(26)
        self.filter_edit.setMaximumWidth(280)
        self.filter_edit.textChanged.connect(self._on_filter_changed)

        # ---------- 快筛条：一键只看某类 ----------
        self.quick_filter = "all"
        self.quick_bar = QWidget(self)
        self.quick_bar.setObjectName("QuickBar")
        quick_row = QHBoxLayout(self.quick_bar)
        quick_row.setContentsMargins(0, 0, 0, 0)
        quick_row.setSpacing(4)
        self._quick_group = QButtonGroup(self)
        self._quick_group.setExclusive(True)
        for kind, label, tip in (
            ("all", "全部", "不筛"),
            ("dir", "文件夹", "只看文件夹"),
            ("file", "文件", "只看文件"),
            ("today", "今天", "只看今天改过的"),
            ("week", "7 天", "只看最近 7 天改过的"),
            ("big", ">10M", "只看大于 10MB 的文件"),
        ):
            chip = QToolButton(self.quick_bar)
            chip.setObjectName("Chip")
            chip.setText(label)
            chip.setToolTip(tip)
            chip.setCheckable(True)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.setChecked(kind == "all")
            chip.clicked.connect(lambda _checked=False, k=kind: self._set_quick_filter(k))
            self._quick_group.addButton(chip)
            quick_row.addWidget(chip)
        quick_row.addStretch(1)
        self._quick_group.buttonClicked.connect(self._on_quick_clicked)

        # ---------- 文件列表（QTreeView 同时承担列表/详情） ----------
        self.view = QTableView(self)
        self.view.setObjectName("FileView")
        self.view.setModel(self._proxy)
        self.view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.view.setDragEnabled(False)
        self.view.setAcceptDrops(False)
        self.view.setDropIndicatorShown(False)
        self.view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.view.setIconSize(QSize(17, 17))
        self.view.setSortingEnabled(False)
        self.view.setFrameShape(QFrame.Shape.NoFrame)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.view.doubleClicked.connect(self._on_item_activated)
        self.view.customContextMenuRequested.connect(self._show_item_menu)
        self.view.clicked.connect(lambda _idx: self.activated.emit(self))
        self.view.selectionModel().selectionChanged.connect(self._update_status)
        self._preview = PreviewController(self)
        self._hover_tip = _HoverTip(self, self.view)
        self._size_worker: SizeWorker | None = None
        self._size_total = 0
        self._size_timer = QTimer(self)
        self._size_timer.setSingleShot(True)
        self._size_timer.setInterval(900)
        self._size_timer.timeout.connect(self._start_size_scan)

        self._header = self.view.horizontalHeader()
        self._header.setStretchLastSection(False)
        self._header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in (1, 2, 3):
            self._header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
        self.view.setColumnWidth(1, 75)
        self.view.setColumnWidth(2, 90)
        self.view.setColumnWidth(3, 125)
        self.view.verticalHeader().setVisible(False)
        self.view.verticalHeader().setDefaultSectionSize(26)
        self._header.sectionClicked.connect(self._on_header_clicked)
        self._header.sectionResized.connect(self._remember_columns)
        self.view.setItemDelegate(TagDelegate(self))
        self.tag_filter = None  # None | ("c", "#xxx") | ("s", True)

        self.empty_label = QLabel("此文件夹为空", self)
        self.empty_label.setObjectName("TileEmpty")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        # ---------- 缩略图网格（与列表共用同一个代理模型） ----------
        self._thumb_cache = ThumbCache()
        self.grid_view = QListView(self)
        self.grid_view.setObjectName("ThumbGrid")
        self.grid_view.setModel(self._proxy)
        self.grid_view.setViewMode(QListView.ViewMode.IconMode)
        self.grid_view.setResizeMode(QListView.ResizeMode.Adjust)
        self.grid_view.setMovement(QListView.Movement.Static)
        self.grid_view.setFlow(QListView.Flow.LeftToRight)
        self.grid_view.setWrapping(True)
        self.grid_view.setUniformItemSizes(True)
        self.grid_view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.grid_view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._thumb_size = 96
        self.grid_view.setIconSize(QSize(96, 96))
        self.grid_view.setGridSize(QSize(116, 136))
        self.grid_view.setSpacing(2)
        self.grid_view.setFrameShape(QFrame.Shape.NoFrame)
        self.grid_view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.grid_view.setItemDelegate(ThumbDelegate(self, self._thumb_cache))
        self._thumb_cache.ready.connect(self.grid_view.viewport().update)
        self.grid_view.doubleClicked.connect(self._on_item_activated)
        self.grid_view.clicked.connect(lambda _idx: self.activated.emit(self))
        self.grid_view.customContextMenuRequested.connect(self._show_item_menu)
        self.grid_view.selectionModel().selectionChanged.connect(self._update_status)
        self._preview_grid = PreviewController(self, view=self.grid_view)
        self._hover_tip_grid = _HoverTip(self, self.grid_view)

        self._stack_host = QWidget(self)
        self._stack = QStackedLayout(self._stack_host)
        self._stack.setContentsMargins(0, 0, 0, 0)
        self._stack.addWidget(self.view)
        self._stack.addWidget(self.empty_label)
        self._stack.addWidget(self.grid_view)
        self.archive_view = ArchiveView(self)
        self._stack.addWidget(self.archive_view)

        # ---------- 分组视图（按类型/日期/首字母/大小分堆） ----------
        self.group_view = GroupView(self)
        self.group_view.openPath.connect(self._open_grouped_path)
        self.group_view.newGroupRequested.connect(self.openGroupRequested.emit)
        self._stack.addWidget(self.group_view)

        # ---------- 卡片底部状态栏 ----------
        self.status_label = QLabel("0 项", self)
        self.status_label.setObjectName("TileStatus")

        self.note_label = QLabel("", self)
        self.note_label.setObjectName("TileNote")
        self.note_label.setVisible(False)

        root.addWidget(header)
        root.addWidget(self.note_label)
        root.addWidget(self.filter_edit)
        root.addWidget(self.quick_bar)
        root.addWidget(self._stack_host, 1)
        root.addWidget(self.status_label)

        for widget in (header, self.path_bar, self.status_label):
            widget.installEventFilter(self)
        self.view.viewport().installEventFilter(self)
        self.view.installEventFilter(self)
        if hasattr(self, "grid_view"):
            self.grid_view.installEventFilter(self)
        self._typeahead = TypeAhead()
        self._ta_index: list[tuple[str, str, str, int]] | None = None
        self._ta_path = ""

        self._model.directoryLoaded.connect(self._on_directory_loaded)
        self._model.rowsInserted.connect(self._on_rows_changed)
        self._model.rowsRemoved.connect(self._on_rows_changed)

        self._empty_timer = QTimer(self)
        self._empty_timer.setSingleShot(True)
        self._empty_timer.setInterval(120)
        self._empty_timer.timeout.connect(self._update_empty_hint)

        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(150)
        self._filter_timer.timeout.connect(self._apply_filter)

        self._apply_view_mode()
        self.navigate(self.root_path, emit=False)

    # ------------------------------------------------------------------ 构建
    def _nav_button(self, icon, tip: str, slot) -> QToolButton:
        btn = QToolButton(self)
        btn.setObjectName("TileBtn")
        btn.setIcon(icon)
        btn.setIconSize(QSize(16, 16))
        btn.setFixedSize(22, 22)
        btn.setToolTip(tip)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(slot)
        return btn

    def _edit_note(self) -> None:
        window = self.window()
        if hasattr(window, "edit_note"):
            window.edit_note(self)

    def set_note(self, text: str) -> None:
        text = (text or "").strip()
        self._note = text
        if not text:
            self.note_label.setVisible(False)
            self.note_label.setText("")
            return
        metrics = self.note_label.fontMetrics()
        elided = metrics.elidedText(text, Qt.TextElideMode.ElideRight, max(120, self.width() - 40))
        self.note_label.setText("📝 " + elided)
        self.note_label.setToolTip(text)
        self.note_label.setVisible(True)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if getattr(self, "_note", ""):
            self.set_note(self._note)
        # 卡片宽度变了，底栏里省略的长度也要跟着重算
        if hasattr(self, "status_label"):
            self._update_status()

    def _emit_close(self) -> None:
        self.closeRequested.emit(self)

    # ------------------------------------------------------------------ 锁
    def toggle_lock(self) -> None:
        self.set_locked(not self.locked)

    def set_locked(self, locked: bool) -> None:
        self.locked = bool(locked)
        if hasattr(self, "lock_btn"):
            self.lock_btn.setText("🔒" if self.locked else "🔓")
            self.lock_btn.setToolTip(
                "已上锁：删除 / 重命名 / 移动前要先解锁（点一下解锁）"
                if self.locked
                else "上锁：删除 / 重命名 / 移动前要先解锁（防手滑）"
            )
        self.setProperty("locked", self.locked)
        self.style().unpolish(self)
        self.style().polish(self)
        self.notice.emit("这张卡片已上锁" if self.locked else "这张卡片已解锁")

    def ensure_unlocked(self, action: str = "操作") -> bool:
        if not self.locked:
            return True
        self.notice.emit(f"卡片已上锁，先点 🔒 解锁再{action}")
        return False

    # ------------------------------------------------------------------ 外部改动
    def _on_external_change(self, added: set) -> None:
        paths = {os.path.join(self.current_path, name) for name in added}
        self.refresh()
        if paths:
            self._new_paths |= paths
            self._proxy.set_new_paths(self._new_paths)
            self._new_timer.start()
            self.notice.emit(f"外部改动：新增 {len(paths)} 项")

    def _clear_new_marks(self) -> None:
        if not self._new_paths:
            return
        self._new_paths.clear()
        self._proxy.set_new_paths(set())

    def _on_size_ready(self, path: str) -> None:
        if os.path.normcase(os.path.dirname(path)) == os.path.normcase(self.current_path):
            self.view.viewport().update()

    def set_show_folder_size(self, enabled: bool) -> None:
        """目录行要不要显示递归大小（算大小要遍历磁盘，可整体关掉）。"""
        self._proxy.set_show_size(enabled)

    def set_active(self, active: bool) -> None:
        if self.property("active") == active:
            return
        self.setProperty("active", active)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def eventFilter(self, obj, event):  # noqa: N802
        if obj in (self.view, getattr(self, "grid_view", None)) and event.type() == event.Type.KeyPress:
            if self._typeahead_key(event):
                return True
        if event.type() == event.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            self.activated.emit(self)
        if obj is self.view.viewport():
            if event.type() == event.Type.MouseButtonPress and event.button() == Qt.MouseButton.MiddleButton:
                index = self.view.indexAt(event.position().toPoint())
                if index.isValid():
                    path = self._model.filePath(self._proxy.mapToSource(index))
                    if path and os.path.isdir(path):
                        self.openGroupRequested.emit(path)
                        return True
            if event.type() == event.Type.MouseButtonDblClick:
                index = self.view.indexAt(event.position().toPoint())
                if not index.isValid():
                    self.go_up()
                    return True
        return super().eventFilter(obj, event)

    # ------------------------------------------------------------------ 敲字跳转
    def _build_ta_index(self) -> list[tuple[str, str, str, int]]:
        """把当前目录的名字 + 拼音首字母建成索引，只在目录或行数变化时重建。"""
        import typeahead as ta

        root = self.view.rootIndex()
        count = self._proxy.rowCount(root)
        if (
            self._ta_index is not None
            and self._ta_path == self.current_path
            and getattr(self, "_ta_count", -1) == count
        ):
            return self._ta_index
        entries: list[tuple[str, str, str, int]] = []
        for row in range(min(count, 20000)):
            index = self._proxy.index(row, 0, root)
            name = self._model.fileName(self._proxy.mapToSource(index))
            if not name:
                continue
            entries.append((name.lower(), ta.initials(os.path.splitext(name)[0]), "", row))
        self._ta_index = entries
        self._ta_path = self.current_path
        self._ta_count = count
        return entries

    def _typeahead_key(self, event) -> bool:
        """焦点在列表上时敲字母/汉字直接跳。返回 True 表示这次按键被吃掉。"""
        import typeahead as ta

        text = event.text()
        if not text or len(text) != 1 or not text.isprintable() or text == " ":
            return False
        blocked = (
            Qt.KeyboardModifier.ControlModifier
            | Qt.KeyboardModifier.AltModifier
            | Qt.KeyboardModifier.MetaModifier
        )
        if event.modifiers() & blocked:
            return False

        buffer = self._typeahead.push(text)
        hit = None
        for low, ini, full, row in self._build_ta_index():
            if ta.matches(buffer, low, ini, full):
                hit = row
                break
        if hit is None:
            return True

        root = self.view.rootIndex()
        index = self._proxy.index(hit, 0, root)
        if index.isValid():
            self.view.setCurrentIndex(index)
            self.view.selectRow(hit)
            self.view.scrollTo(index)
        if hasattr(self, "grid_view") and self.view_mode == "grid":
            self.grid_view.setCurrentIndex(index)
            self.grid_view.scrollTo(index)
        return True

    # ------------------------------------------------------------------ 占用统计
    def _start_size_scan(self) -> None:
        self._stop_size_scan()
        worker = SizeWorker(self.current_path, 8.0, self)
        worker.done.connect(self._on_size_done)
        worker.finished.connect(worker.deleteLater)
        self._size_worker = worker
        worker.start()

    def _stop_size_scan(self) -> None:
        if self._size_worker is not None:
            try:
                self._size_worker.stop()
                self._size_worker.wait(600)
            except RuntimeError:
                pass
            self._size_worker = None

    def _on_size_done(self, files: int, total: int, truncated: bool) -> None:
        self._size_total = total
        self._size_files = files
        self._size_truncated = truncated
        self._update_status()
        self._check_size_alert(total, files)

    def _check_size_alert(self, total: int, files: int) -> None:
        """目录超过警戒线：底部状态变色 + 提示一次。"""
        window = self.window()
        rules = getattr(window, "size_alerts", None)
        if not isinstance(rules, dict) or not rules:
            return
        rule = rules.get(os.path.normcase(os.path.normpath(self.current_path)))
        if not rule:
            return
        over = []
        if rule.get("bytes") and total > rule["bytes"]:
            over.append(f"大小 {human_size(total)} 已超过 {human_size(int(rule['bytes']))}")
        if rule.get("items") and files > rule["items"]:
            over.append(f"文件数 {files} 已超过 {rule['items']}")
        if not over:
            if self.status_label.property("alert"):
                self.status_label.setProperty("alert", False)
                self.status_label.setStyleSheet("")
            return
        if not self.status_label.property("alert"):
            self.status_label.setProperty("alert", True)
            accent = self._accent_color()
            self.status_label.setStyleSheet(f"color: {accent}; font-weight: 600;")
            self.notice.emit("⚠ " + "，".join(over))
            notifier = getattr(window, "notify", None)
            if callable(notifier) and not self.window().isActiveWindow():
                notifier("大小警戒线", f"{os.path.basename(self.current_path)}：" + "，".join(over))

    def _accent_color(self) -> str:
        window = self.window()
        state = getattr(window, "_state", {}) or {}
        try:
            import theme

            spec = theme.PALETTE_MAP.get(state.get("style", ""), {}) or {}
            return spec.get("acc") or "#e0a030"
        except Exception:  # noqa: BLE001
            return "#e0a030"

    def schedule_size_scan(self) -> None:
        self._size_timer.start()

    # ------------------------------------------------------------------ 视图
    def set_thumb_size(self, size: int) -> None:
        self._thumb_size = int(size)
        self.grid_view.setIconSize(QSize(self._thumb_size, self._thumb_size))
        self.grid_view.setGridSize(QSize(self._thumb_size + 20, self._thumb_size + 40))
        self.grid_view.doItemsLayout()

    def set_visible_columns(self, columns: dict) -> None:
        """columns: {"size": bool, "type": bool, "date": bool}"""
        self.columns = dict(columns)
        self._apply_view_mode()

    def _page_index(self) -> int:
        """当前视图模式对应的栈页号：0 列表/详情，2 缩略图，4 分组。"""
        if self.view_mode == "grid":
            return 2
        if self.view_mode == "group":
            return 4
        return 0

    def _apply_view_mode(self) -> None:
        details = self.view_mode == "details"
        grid = self.view_mode == "grid"
        group = self.view_mode == "group"
        if hasattr(self, "grid_view"):
            self.grid_view.setRootIndex(self.view.rootIndex())
            self.grid_view.setVisible(grid)
        if group:
            self._header.setVisible(False)
            self.view_btn.setIcon(icons.list_icon())
            self.view_btn.setToolTip("当前：分组视图（点击切列表）")
            self.group_view.set_path(self.current_path)
            self._stack.setCurrentIndex(4)
            return
        if grid:
            self._header.setVisible(False)
            self.view_btn.setToolTip("当前：缩略图（点击切换）")
            self._update_empty_hint()
            return
        self._header.setVisible(details)
        columns = getattr(self, "columns", {"size": True, "type": False, "date": True})
        self.view.setColumnHidden(1, not (details and columns.get("size", True)))
        self.view.setColumnHidden(2, not (details and columns.get("type", False)))
        self.view.setColumnHidden(3, not (details and columns.get("date", True)))
        self.view_btn.setIcon(icons.details_icon() if details else icons.list_icon())
        self.view_btn.setToolTip(
            "当前：详情视图（点击切列表）" if details else "当前：列表视图（点击切详情）"
        )
        if self._model.index(self.current_path).isValid():
            self._update_empty_hint()
        else:
            self._stack.setCurrentIndex(0)

    def set_view_mode(self, mode: str) -> None:
        self.view_mode = mode if mode in ("list", "details", "grid", "group") else "list"
        self._apply_view_mode()

    def toggle_view(self) -> None:
        order = ["list", "details", "grid", "group"]
        index = order.index(self.view_mode) if self.view_mode in order else 0
        self.set_view_mode(order[(index + 1) % len(order)])
        self.viewModeChanged.emit(self, self.view_mode)

    def _open_grouped_path(self, path: str) -> None:
        if not path:
            return
        if os.path.isdir(path):
            self.navigate(path)
        elif looks_like_archive(path) and self.enter_archive(path):
            return
        else:
            open_with_default(path)

    def _remember_columns(self, *_args) -> None:
        window = self.window()
        store = getattr(window, "column_widths", None)
        if store is None:
            return
        store[os.path.normcase(self.current_path)] = [
            self.view.columnWidth(c) for c in range(4)
        ]
        if hasattr(window, "_schedule_save"):
            window._schedule_save()

    def _restore_columns(self) -> None:
        window = self.window()
        widths = getattr(window, "column_widths", {}).get(
            os.path.normcase(self.current_path)
        )
        if not widths:
            return
        for column, width in enumerate(widths):
            if width > 0:
                self.view.setColumnWidth(column, width)

    def _on_header_clicked(self, column: int) -> None:
        if column == 0:
            self.set_sort("name", not self.sort_desc if self.sort_key == "name" else False)
        elif column == 3:
            self.set_sort("date", not self.sort_desc if self.sort_key == "date" else True)

    # ------------------------------------------------------------------ 导航
    def navigate(self, path: str, emit: bool = True, record: bool = True) -> bool:
        """跳到某个目录。返回是否真的跳过去了。

        返回布尔值是为了前进 / 后退：目标索引还没被 QFileSystemModel 加载出来时，
        以前是**静默 return**，用户看到的就是「按了前进没反应」。
        """
        target = normalize_dir(path)
        if not os.path.isdir(target):
            self.notice.emit(f"目录不在了：{target}")
            return False
        previous = self.current_path
        if previous and os.path.normcase(previous) != os.path.normcase(target):
            # 离开前先把当前位置记下来
            self._hist_scroll[os.path.normcase(previous)] = self._scroll_bar().value()
        self._up_child = ""      # 任何主动跳转都清掉「上一级」的来路
        index = self._model.index(target)
        if not index.isValid():
            # 模型是懒加载的：先让它把这个目录扫出来，再取一次
            self._model.setRootPath(target)
            index = self._model.index(target)
        if not index.isValid():
            self.notice.emit(f"打不开这个目录：{target}")
            return False
        self.current_path = target
        if getattr(self, "_watcher", None) is not None:
            self._watcher.watch(target)
            self._clear_new_marks()
        self.view.setRootIndex(self._proxy.mapFromSource(index))
        if hasattr(self, "grid_view"):
            self.grid_view.setRootIndex(self._proxy.mapFromSource(index))
        self._restore_scroll_for(target)
        QTimer.singleShot(260, self._restore_columns)
        self._size_total = 0
        self.schedule_size_scan()
        if record:
            self._history = self._history[: self._hist_index + 1]
            if not self._history or self._history[-1] != target:
                self._history.append(target)
            self._hist_index = len(self._history) - 1
        self._update_header()
        if previous and os.path.normcase(previous) != os.path.normcase(target):
            self.navigated.emit(target, previous)
        if self.view_mode == "group":
            self.group_view.set_path(target)
        self._empty_timer.start()
        self._filter_timer.start()
        self.pathChanged.emit(self)
        if emit:
            self.activated.emit(self)
        return True

    def _scroll_bar(self):
        """当前可见那个视图的纵向滚动条。"""
        if getattr(self, "view_mode", "list") == "grid" and hasattr(self, "grid_view"):
            return self.grid_view.verticalScrollBar()
        return self.view.verticalScrollBar()

    def _restore_scroll_for(self, target: str) -> None:
        """滚回这个目录上次的位置。

        模型是异步加载的：刚 setRootIndex 时滚动条范围还是 0，所以得等它长到够大再设值，
        否则设了也会被夹成 0（看起来就是「每次都回到顶部」）。
        """
        key = os.path.normcase(target)
        saved = self._hist_scroll.get(key, 0)
        if saved <= 0:
            self._pending_scroll = None
            if self._scroll_timer is not None:
                self._scroll_timer.stop()
            self._scroll_bar().setValue(0)
            return
        self._pending_scroll = (key, saved, 0)
        if self._scroll_timer is None:
            timer = QTimer(self)
            timer.setInterval(60)
            timer.timeout.connect(self._tick_scroll)
            self._scroll_timer = timer
        self._scroll_timer.start()

    def _tick_scroll(self) -> None:
        pending = self._pending_scroll
        if pending is None:
            if self._scroll_timer is not None:
                self._scroll_timer.stop()
            return
        key, saved, tries = pending
        if os.path.normcase(self.current_path) != key:
            self._pending_scroll = None
            if self._scroll_timer is not None:
                self._scroll_timer.stop()
            return
        bar = self._scroll_bar()
        if bar.maximum() >= saved or tries >= 25:
            bar.setValue(min(saved, bar.maximum()))
            self._pending_scroll = None
            if self._scroll_timer is not None:
                self._scroll_timer.stop()
            return
        self._pending_scroll = (key, saved, tries + 1)

    def go_back(self) -> None:
        """回退一步。跳不过去的条目直接从历史里剔掉，别让按钮一直亮着。"""
        while self._hist_index > 0:
            target = self._history[self._hist_index - 1]
            if self.navigate(target, record=False):
                self._hist_index -= 1
                self._update_header()   # 索引动了要重刷按钮，否则前进一直是灰的
                return
            self._history.pop(self._hist_index - 1)
            self._hist_index -= 1
        self._update_header()

    def go_forward(self) -> None:
        """前进。历史里没有下一步时，退回「刚上一级上来的那个子目录」。

        用户按「上一级」之后想再按「前进」回到原来的子目录，这在纯历史栈里是没有的
        （上去本身就是往前走），所以单独记一个来路。
        """
        while self._hist_index < len(self._history) - 1:
            target = self._history[self._hist_index + 1]
            if self.navigate(target, record=False):
                self._hist_index += 1
                self._update_header()
                return
            self._history.pop(self._hist_index + 1)
        child = self._up_child
        if child:
            self._up_child = ""
            if self.navigate(child):
                self._update_header()
                return
        self._update_header()

    def jump_sibling(self, step: int) -> None:
        """在同一个父目录的兄弟文件夹之间跳（step=±1）。"""
        current = os.path.normpath(self.current_path)
        parent = os.path.dirname(current)
        if not parent or parent == current:
            return
        try:
            names = sorted(
                name
                for name in os.listdir(parent)
                if os.path.isdir(os.path.join(parent, name))
            )
        except OSError:
            return
        here = os.path.basename(current)
        if here not in names:
            return
        index = names.index(here) + step
        if 0 <= index < len(names):
            self.navigate(os.path.join(parent, names[index]))
        else:
            self.notice.emit("已经是这个目录下最边上的文件夹了")

    def go_up(self) -> None:
        parent = os.path.dirname(self.current_path.rstrip("\\/"))
        if parent and parent != self.current_path:
            child = self.current_path
            if self.navigate(parent):
                self._up_child = child   # 记着从哪上来，按「前进」能回去
                self._update_header()

    def refresh(self) -> None:
        self.schedule_size_scan()
        if getattr(self, "_watcher", None) is not None:
            self._watcher.watch(self.current_path)
        self._proxy.clear_link_cache()
        self._model.setRootPath(self.current_path)
        self.view.setRootIndex(self._proxy.mapFromSource(self._model.index(self.current_path)))
        if self.view_mode == "group":
            self.group_view.refresh()
        self._empty_timer.start()
        self._filter_timer.start()

    def _update_header(self) -> None:
        self.path_bar.set_path(self.current_path)
        self.back_btn.setEnabled(self._hist_index > 0)
        self.fwd_btn.setEnabled(
            self._hist_index < len(self._history) - 1 or bool(self._up_child)
        )
        self.fwd_btn.setToolTip(
            "前进（Alt+→）" if self._hist_index < len(self._history) - 1
            else ("回到刚才的上一级之前的目录" if self._up_child else "没有可以前进的目录")
        )
        self.up_btn.setEnabled(bool(os.path.dirname(self.current_path.rstrip("\\/"))))

    def focus_address(self) -> None:
        self.path_bar.focus_address()

    # ------------------------------------------------------------------ 选择
    def selected_paths(self) -> list[str]:
        paths: list[str] = []
        seen: set[str] = set()
        if self.view_mode == "group":
            return self.group_view.paths()
        if self.view_mode == "grid" and hasattr(self, "grid_view"):
            for index in self.grid_view.selectionModel().selectedIndexes():
                if index.column() != 0:
                    continue
                path = self._model.filePath(self._proxy.mapToSource(index))
                key = os.path.normcase(path)
                if path and key not in seen:
                    seen.add(key)
                    paths.append(path)
            return paths
        for index in self.view.selectionModel().selectedRows(0):
            path = self._model.filePath(self._proxy.mapToSource(index))
            key = os.path.normcase(path)
            if path and key not in seen:
                seen.add(key)
                paths.append(path)
        return paths

    def select_paths(self, paths: list[str]) -> None:
        targets = {os.path.normcase(p) for p in paths}
        if not targets:
            return
        if self.view_mode == "grid" and hasattr(self, "grid_view"):
            model = self.grid_view.model()
            selection = self.grid_view.selectionModel()
            selection.clearSelection()
            root = self.grid_view.rootIndex()
            for row in range(model.rowCount(root)):
                index = model.index(row, 0, root)
                path = self._model.filePath(self._proxy.mapToSource(index))
                if os.path.normcase(path) in targets:
                    selection.select(index, selection.SelectionFlag.Select)
            return
        self.view.clearSelection()
        root = self.view.rootIndex()
        for row in range(self._proxy.rowCount(root)):
            index = self._proxy.index(row, 0, root)
            path = self._model.filePath(self._proxy.mapToSource(index))
            if os.path.normcase(path) in targets:
                self.view.selectionModel().select(
                    index,
                    QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows,
                )
                self.view.scrollTo(index)

    # ------------------------------------------------------------------ 筛选/排序
    def bind_model(self, model) -> None:
        """记住源模型，用于按路径查标签。"""
        self._model_ref = model

    def set_sort(self, key: str, desc: bool) -> None:
        self.sort_key = key
        self.sort_desc = desc
        for (k, d), action in getattr(self, "_sort_actions", {}).items():
            action.setChecked(k == key and d == desc)
        self._proxy.set_sort(key, desc)
        self._filter_timer.start()

    def _on_filter_changed(self, _text: str) -> None:
        self._filter_timer.start()

    def _on_quick_clicked(self, _button) -> None:
        self._apply_filter()

    def set_only_paths(self, paths: list[str]) -> None:
        """只显示这些路径（快照对比后「只看变化」用）。"""
        self._only_paths = {os.path.normcase(os.path.normpath(p)) for p in paths}
        self._apply_filter()

    def clear_only_paths(self) -> None:
        if getattr(self, "_only_paths", None):
            self._only_paths = set()
            self._apply_filter()

    def clear_filters(self) -> None:
        """一键清空：文字筛选 + 快筛 + 只显示指定项。"""
        self._only_paths = set()
        self.filter_edit.clear()
        self.quick_filter = "all"
        for button in self._quick_group.buttons():
            button.setChecked(button.text() == "全部")
        self._apply_filter()

    def _set_quick_filter(self, kind: str) -> None:
        self.quick_filter = kind if kind in ("all", "dir", "file", "today", "week", "big") else "all"
        for button in self._quick_group.buttons():
            button.setChecked(button.text() == {
                "all": "全部", "dir": "文件夹", "file": "文件",
                "today": "今天", "week": "7 天", "big": ">10M",
            }[self.quick_filter])
        self._apply_filter()

    def _quick_hides(self, index: QModelIndex) -> bool:
        """快筛条件：返回 True 表示这一行要藏起来。"""
        kind = getattr(self, "quick_filter", "all")
        if kind == "all":
            return False
        source = self._proxy.mapToSource(index)
        is_dir = self._model.isDir(source)
        if kind == "dir":
            return not is_dir
        if kind == "file":
            return is_dir
        info = self._model.fileInfo(source)
        if kind == "big":
            return is_dir or info.size() < 10 * 1024 * 1024
        stamp = info.lastModified().toSecsSinceEpoch()
        if kind == "today":
            return time.localtime(stamp)[:3] != time.localtime()[:3]
        if kind == "week":
            return time.time() - stamp > 7 * 86400
        return False

    def _apply_filter(self) -> None:
        """名称/标签过滤：逐行 setRowHidden。无过滤条件时直接跳过整轮循环。"""
        text = self.filter_edit.text().strip().lower()
        root = self.view.rootIndex()
        try:
            rows = self._proxy.rowCount(root)
        except Exception:  # noqa: BLE001
            return
        quick = getattr(self, "quick_filter", "all")
        only = getattr(self, "_only_paths", set())
        if not text and not self.tag_filter and quick == "all" and not only:
            if getattr(self, "_rows_hidden", False):
                for row in range(rows):
                    self.view.setRowHidden(row, False)
                self._rows_hidden = False
            self._empty_timer.start()
            self._update_status()
            return
        if rows > 30000:
            return
        import tagging

        window = self.window()
        tags = getattr(window, "tags", {}) or {}
        for row in range(rows):
            index = self._proxy.index(row, 0, root)
            name = str(index.data() or "").lower()
            hidden = bool(text) and text not in name
            if not hidden:
                hidden = self._quick_hides(index)
            if not hidden and only:
                path = self._model.filePath(self._proxy.mapToSource(index))
                hidden = os.path.normcase(path) not in only
            if not hidden and self.tag_filter:
                path = self._model.filePath(self._proxy.mapToSource(index))
                spec = tags.get(tagging.norm(path), {}) if path else {}
                kind, value = self.tag_filter
                hidden = spec.get("c") != value if kind == "c" else not spec.get("s")
            self.view.setRowHidden(row, hidden)
        self._rows_hidden = True
        self._empty_timer.start()
        self._update_status()

    def _on_rows_changed(self, *_args) -> None:
        if self.filter_edit.text().strip():
            self._filter_timer.start()
        self._empty_timer.start()
        self._update_status()

    def _on_directory_loaded(self, path: str) -> None:
        if os.path.normcase(path) == os.path.normcase(self.current_path):
            self._empty_timer.start()
            self._filter_timer.start()

    def _visible_row_count(self) -> int:
        total = self._proxy.rowCount(self.view.rootIndex())
        if not getattr(self, "_rows_hidden", False):
            return total
        hidden = sum(1 for row in range(total) if self.view.isRowHidden(row))
        return max(0, total - hidden)

    def _source_row_count(self) -> int:
        try:
            root = self._proxy.mapToSource(self.view.rootIndex())
            return self._model.rowCount(root)
        except Exception:  # noqa: BLE001
            return self._proxy.rowCount(self.view.rootIndex())

    def _unused_visible_row_count(self) -> int:
        total = self._proxy.rowCount(self.view.rootIndex())
        hidden = sum(1 for row in range(total) if self.view.isRowHidden(row))
        return max(0, total - hidden)

    def _update_empty_hint(self) -> None:
        if self.view_mode == "group":
            self._stack.setCurrentIndex(4)
            return
        try:
            rows = self._visible_row_count()
            total = self._source_row_count()
        except Exception:
            rows, total = 1, 1
        if total == 0:
            self.empty_label.setText("此文件夹为空")
            self._stack.setCurrentIndex(1)
        elif rows == 0:
            self.empty_label.setText("没有匹配的项目")
            self._stack.setCurrentIndex(1)
        else:
            self._stack.setCurrentIndex(self._page_index())

    def _update_status(self, *_args) -> None:
        try:
            visible = self._visible_row_count()
            total = self._proxy.rowCount(self.view.rootIndex())
        except Exception:
            visible, total = 0, 0
        selected = self.selected_paths()
        text = f"{visible} 项" if visible == total else f"{visible} / {total} 项"
        if getattr(self, "_size_total", 0):
            prefix = "≈" if getattr(self, "_size_truncated", False) else ""
            text += f" · {prefix}{human_size(self._size_total)}"
        if selected:
            _count, size = selected_summary(selected)
            tail = f" · 已选 {len(selected)} 项 · {format_size(size)}"
            if len(selected) == 1:
                # 只选了一个就把名字放最前面；按「统计文字占多少」精确算剩余宽度，
                # 后面的数字永远完整显示，名字中间省略
                full = os.path.basename(selected[0]) or selected[0]
                metrics = self.status_label.fontMetrics()
                sep = " · "
                # 留 10px 余量：省略号本身也占宽度，算太紧会正好差几个像素溢出
                room = max(60, self.status_label.width()
                           - metrics.horizontalAdvance(text + tail + sep) - 10)
                name = metrics.elidedText(full, Qt.TextElideMode.ElideMiddle, room)
                self.status_label.setToolTip(full)
                text = f"{name}{sep}" + text + tail
            else:
                self.status_label.setToolTip("")
                text += tail
        else:
            self.status_label.setToolTip("")
        self.status_label.setText(text)

    # ------------------------------------------------------------------ 操作
    def enter_archive(self, path: str) -> bool:
        if not self.archive_view.open_archive(path):
            return False
        self._archive_path = path
        self._stack.setCurrentIndex(3)
        self.status_label.setText(f"压缩包内浏览：{os.path.basename(path)}")
        return True

    def exit_archive(self) -> None:
        self._archive_path = ""
        self._stack.setCurrentIndex(self._page_index())
        self._update_status()

    def _on_item_activated(self, index: QModelIndex) -> None:
        path = self._model.filePath(self._proxy.mapToSource(index))
        if not path:
            return
        if os.path.isdir(path):
            self.navigate(path)
        elif looks_like_archive(path) and self.enter_archive(path):
            return
        elif is_image(path):
            # 双击图片 = 空格那种预览浮层，不再开内置看图窗口
            self._preview.show_for(path)
        else:
            open_with_default(path)

    def visible_images(self) -> list[str]:
        """当前列表里（已筛选、已排序）的所有图片，给查看器翻页用。"""
        paths: list[str] = []
        for row in range(self._proxy.rowCount()):
            index = self._proxy.index(row, 0)
            path = self._model.filePath(self._proxy.mapToSource(index))
            if path and os.path.isfile(path) and is_image(path):
                paths.append(path)
        return paths

    def open_viewer(self, path: str) -> None:
        """内置看图：← → 翻同一文件夹里的图，滚轮缩放。"""
        paths = self.visible_images()
        if path not in paths:
            paths.insert(0, path)
        try:
            start = paths.index(path)
        except ValueError:
            start = 0
        viewer = ImageViewer(paths, start, self.window())
        viewer.setWindowFlag(Qt.WindowType.Window, True)
        viewer.show()
        viewer.raise_()
        viewer.activateWindow()
        self._viewer = viewer

    def _show_item_menu(self, pos: QPoint) -> None:
        self.activated.emit(self)
        index = self.view.indexAt(pos)
        if index.isValid() and index not in self.view.selectionModel().selectedIndexes():
            self.view.clearSelection()
            self.view.selectionModel().select(
                index,
                QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows,
            )
        self._show_menu(self.view.viewport().mapToGlobal(pos), self.selected_paths())

    def _show_background_menu(self, pos: QPoint) -> None:
        self.activated.emit(self)
        self._show_menu(self.mapToGlobal(pos), [])

    def open_hex(self, path: str) -> None:
        from hexview import HexViewDialog

        HexViewDialog(path, self.window()).exec()

    def _create_shortcut(self, paths: list[str]) -> None:
        import filetools

        created = 0
        for path in paths:
            link = filetools.shortcut_name(path, self.current_path)
            if filetools.create_shortcut(path, link):
                created += 1
        self.refresh()
        self.notice.emit(f"已创建 {created} 个快捷方式" if created else "创建快捷方式失败")

    def _create_link(self, paths: list[str], hard: bool) -> None:
        import filetools

        created = 0
        for path in paths:
            base = os.path.basename(path.rstrip("\\/"))
            target = os.path.join(self.current_path, f"{base} - {'硬链接' if hard else '联接'}")
            index = 1
            while os.path.exists(target):
                target = os.path.join(
                    self.current_path,
                    f"{base} - {'硬链接' if hard else '联接'} ({index})",
                )
                index += 1
            ok = filetools.create_hardlink(path, target) if hard else filetools.create_junction(path, target)
            if ok:
                created += 1
        self.refresh()
        self.notice.emit(f"已创建 {created} 个链接" if created else "创建链接失败（可能跨盘或不支持）")

    def _who_locks(self, path: str) -> None:
        from PySide6.QtWidgets import QMessageBox

        import filelock

        names = filelock.who_locks(path)
        if names:
            QMessageBox.information(
                self.window(),
                "文件占用",
                f"{os.path.basename(path)}\n\n被以下程序占用：\n" + "\n".join(names),
            )
        else:
            QMessageBox.information(
                self.window(),
                "文件占用",
                f"{os.path.basename(path)}\n\n没有检测到占用（可能刚释放，或不是文件句柄锁）",
            )

    def _edit_meta(self, paths: list[str]) -> None:
        from meta_dialog import MetaDialog

        dialog = MetaDialog(paths, self.window())
        if dialog.exec() == MetaDialog.DialogCode.Accepted:
            self.refresh()
            self.notice.emit(f"已更新 {len(paths)} 项的时间戳/属性")

    def _mount_iso(self, path: str) -> None:
        import filetools

        ok = filetools.mount_iso(path)
        self.notice.emit("已挂载 ISO" if ok else "挂载失败（需要管理员或系统不支持）")

    def _unmount_iso(self, path: str) -> None:
        import filetools

        ok = filetools.unmount_iso(path)
        self.notice.emit("已卸载 ISO" if ok else "卸载失败")

    def _apply_tag(self, paths: list[str], color=None, star=None) -> None:
        window = self.window()
        if hasattr(window, "set_tag"):
            window.set_tag(paths, color=color, star=star)
            self._apply_filter()

    def _build_tag_menu(self) -> None:
        import tagging

        self.tag_menu.clear()
        all_action = self.tag_menu.addAction("全部")
        all_action.triggered.connect(lambda: self.set_tag_filter(None))
        star_action = self.tag_menu.addAction("★ 只看星标")
        star_action.triggered.connect(lambda: self.set_tag_filter(("s", True)))
        self.tag_menu.addSeparator()
        for name, value in tagging.TAG_COLORS:
            action = self.tag_menu.addAction(f"只看{name}色")
            action.triggered.connect(lambda _c=False, v=value: self.set_tag_filter(("c", v)))
        self.tag_menu.addSeparator()
        self.tag_menu.addAction("清除筛选", lambda: self.set_tag_filter(None))

    def set_tag_filter(self, spec) -> None:
        self.tag_filter = spec
        self._apply_filter()

    def _batch_rename(self, paths: list[str]) -> None:
        from batch_rename import BatchRenameDialog

        dialog = BatchRenameDialog(paths, self.window())
        if dialog.exec() != BatchRenameDialog.DialogCode.Accepted:
            return
        pairs = [
            (path, os.path.join(os.path.dirname(path), new_name))
            for path, new_name, status in dialog.preview()
            if status == "将重命名"
        ]
        done, errors = dialog.apply()
        window = self.window()
        if done:
            try:
                import audit

                audit.record("重命名", [p for p, _n in pairs[:done]], detail="批量重命名")
            except Exception:  # noqa: BLE001
                pass
        if done and pairs and hasattr(window, "undo_stack"):
            import undo

            window.undo_stack.push(undo.batch_rename_action(pairs[:done]))
        self.refresh()
        if errors:
            self.notice.emit(f"重命名 {done} 项，{len(errors)} 项失败：" + "；".join(errors[:2]))
        else:
            self.notice.emit(f"已重命名 {done} 项")

    def _open_with(self, path: str) -> None:
        """打开方式：先用自带的程序列表（跟着窗口走），需要时再叫系统选择框。"""
        from openwith_dialog import OpenWithDialog

        dialog = OpenWithDialog(path, self.window())
        if dialog.exec() != int(QDialog.DialogCode.Accepted):
            return
        if dialog.use_shell:
            self._open_with_shell(path)
            return
        if not dialog.chosen:
            return
        from openwith_dialog import launch

        if not launch(dialog.chosen, path):
            self.notice.emit(f"启动失败：{os.path.basename(dialog.chosen)}")

    def _run_as_admin(self, path: str) -> None:
        _ok, message = shellops.run_as_admin(path)
        self.notice.emit(message)

    def _open_with_shell(self, path: str) -> None:
        owner = 0
        try:
            owner = int(self.window().winId())
        except Exception:  # noqa: BLE001
            owner = 0
        if not shellops.open_with_dialog(path, owner):
            self.notice.emit("打不开「打开方式」对话框，可以改用「在资源管理器中打开此目录」")

    def _extract(self, archive: str, dest: str) -> None:
        process = shellops.start_extract(archive, dest, self)
        if process is None:
            self.notice.emit("没找到 WinRAR / UnRAR，可以先用「打开方式」挑一个解压工具")
            return
        self._extract_proc = process
        self.notice.emit(f"正在解压到 {dest}")

        def done(code: int, _status) -> None:
            QTimer.singleShot(800, self.refresh)
            if code == 0:
                self.notice.emit("解压完成")
            else:
                self.notice.emit(f"解压结束（退出码 {code}）")

        process.finished.connect(done)

    def _show_menu(self, global_pos: QPoint, paths: list[str]) -> None:
        self._build_menu(paths).exec(global_pos)

    def _build_menu(self, paths: list[str]) -> QMenu:
        """把右键菜单搭好返回，便于测试时不弹窗。"""
        menu = QMenu(self)
        if paths:
            first = paths[0]
            is_dir = os.path.isdir(first)
            copy_path_action = QAction("复制路径", menu)
            copy_path_action.triggered.connect(lambda: QApplication.clipboard().setText(first))
            # 文件不再给「用默认程序打开」：双击就是默认程序，右键留精简项
            if is_dir:
                open_action = QAction("打开", menu)
                open_action.triggered.connect(lambda: open_with_default(first))
                menu.addAction(open_action)
            tag_menu = menu.addMenu("标记")
            for name, value in __import__("tagging").TAG_COLORS:
                action = tag_menu.addAction(name)
                action.triggered.connect(
                    lambda _c=False, v=value: self._apply_tag(paths, color=v)
                )
            tag_menu.addSeparator()
            tag_menu.addAction("★ 星标", lambda: self._apply_tag(paths, star=True))
            tag_menu.addAction("取消星标", lambda: self._apply_tag(paths, star=False))
            tag_menu.addSeparator()
            tag_menu.addAction("清除颜色", lambda: self._apply_tag(paths, color=""))
            tag_menu.addAction("清除全部标记", lambda: self._apply_tag(paths, color="", star=False))
            if len(paths) > 1:
                rename_action = QAction(f"批量重命名 {len(paths)} 项…", menu)
                rename_action.triggered.connect(lambda: self._batch_rename(paths))
                menu.addAction(rename_action)
            window = self.window()
            if hasattr(window, "shelf_add"):
                menu.addAction(
                    "加入暂存架（先攒着）", lambda: window.shelf_add(list(paths))
                )
            if hasattr(window, "copy_or_move_to"):
                copy_to = QAction("复制到…", menu)
                copy_to.triggered.connect(lambda: window.copy_or_move_to(paths, False))
                move_to = QAction("移动到…", menu)
                move_to.triggered.connect(lambda: window.copy_or_move_to(paths, True))
                menu.addAction(copy_to)
                menu.addAction(move_to)
            tools_sub = menu.addMenu("更多操作")
            shortcut_action = QAction("创建快捷方式（.lnk）", tools_sub)
            shortcut_action.triggered.connect(lambda: self._create_shortcut(paths))
            tools_sub.addAction(shortcut_action)
            link_action = QAction("创建硬链接", tools_sub)
            link_action.triggered.connect(lambda: self._create_link(paths, hard=True))
            tools_sub.addAction(link_action)
            if is_dir:
                junction_action = QAction("创建目录联接（Junction）", tools_sub)
                junction_action.triggered.connect(lambda: self._create_link(paths, hard=False))
                tools_sub.addAction(junction_action)
            lock_action = QAction("谁占用了这个文件…", tools_sub)
            lock_action.triggered.connect(lambda: self._who_locks(first))
            tools_sub.addAction(lock_action)
            meta_action = QAction("时间戳与属性…", tools_sub)
            meta_action.triggered.connect(lambda: self._edit_meta(paths))
            tools_sub.addAction(meta_action)
            if not is_dir and first.lower().endswith(".iso"):
                mount_action = QAction("挂载 ISO", tools_sub)
                mount_action.triggered.connect(lambda: self._mount_iso(first))
                tools_sub.addAction(mount_action)
                unmount_action = QAction("卸载 ISO", tools_sub)
                unmount_action.triggered.connect(lambda: self._unmount_iso(first))
                tools_sub.addAction(unmount_action)
            if not is_dir and is_image(first):
                viewer_action = QAction("用内置查看器打开（← → 翻页）", menu)
                viewer_action.triggered.connect(lambda: self.open_viewer(first))
                menu.addAction(viewer_action)
            if not is_dir and len(paths) == 1 and _is_runnable(first):
                admin_action = QAction("以管理员身份运行", menu)
                admin_action.triggered.connect(lambda: self._run_as_admin(first))
                menu.addAction(admin_action)
            if not is_dir:
                openas_action = QAction("打开方式…", menu)
                openas_action.triggered.connect(lambda: self._open_with(first))
                menu.addAction(openas_action)
            if not is_dir and len(paths) == 1:
                hex_action = QAction("十六进制查看…", menu)
                hex_action.triggered.connect(lambda: self.open_hex(first))
                menu.addAction(hex_action)
            if not is_dir and looks_like_archive(first):
                browse_action = QAction("在压缩包内浏览", menu)
                browse_action.triggered.connect(lambda: self.enter_archive(first))
                menu.addAction(browse_action)
            if not is_dir and shellops.is_archive(first):
                stem = shellops.archive_stem(first)
                extract_here = QAction("用 WinRAR 解压到当前文件夹", menu)
                extract_here.triggered.connect(
                    lambda: self._extract(first, self.current_path)
                )
                extract_sub = QAction(f"用 WinRAR 解压到「{stem}」", menu)
                extract_sub.triggered.connect(
                    lambda: self._extract(first, os.path.join(self.current_path, stem))
                )
                menu.addAction(extract_here)
                menu.addAction(extract_sub)
            menu.addAction(copy_path_action)
            menu.addSeparator()
            for label, operation in (
                ("剪切　Ctrl+X", "cut"),
                ("复制　Ctrl+C", "copy"),
                ("重命名　F2", "rename"),
                ("删除到回收站　Delete", "delete"),
                ("属性　Alt+Enter", "properties"),
            ):
                action = QAction(label, menu)
                action.setEnabled(operation != "rename" or len(paths) == 1)
                action.triggered.connect(
                    lambda _checked=False, op=operation: self.operationRequested.emit(op)
                )
                menu.addAction(action)
            menu.addSeparator()
        else:
            for label, operation in (
                ("新建文件夹　Ctrl+Shift+N", "new_folder"),
                ("粘贴　Ctrl+V", "paste"),
            ):
                action = QAction(label, menu)
                action.triggered.connect(
                    lambda _checked=False, op=operation: self.operationRequested.emit(op)
                )
                menu.addAction(action)
            window = self.window()
            if hasattr(window, "open_folder_template"):
                menu.addAction(
                    "从模板新建文件夹结构…",
                    lambda: window.open_folder_template(self.current_path),
                )
            menu.addSeparator()

        for label, slot in (
            ("刷新　F5", self.refresh),
            ("在资源管理器中打开此目录", lambda: open_in_explorer(self.current_path)),
            ("复制当前目录路径", lambda: QApplication.clipboard().setText(self.current_path)),
            ("清除筛选", self.clear_filters),
        ):
            menu.addAction(label, slot)
        menu.addSeparator()
        view_menu = menu.addMenu("视图")
        for key, label in (
            ("list", "列表"),
            ("details", "详情"),
            ("grid", "缩略图"),
            ("group", "分组视图"),
        ):
            action = view_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(self.view_mode == key)
            action.triggered.connect(
                lambda _checked=False, m=key: (
                    self.set_view_mode(m),
                    self.viewModeChanged.emit(self, self.view_mode),
                )
            )
        window = self.window()
        if hasattr(window, "detach_tile"):
            menu.addSeparator()
            menu.addAction(
                "在新窗口打开（可拖到副屏）", lambda: window.detach_tile(self)
            )
        menu.addSeparator()
        menu.addAction("移除此文件夹", self._emit_close)
        return menu
