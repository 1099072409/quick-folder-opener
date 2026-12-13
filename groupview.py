"""分组视图：把当前目录的内容按 类型 / 修改日期 / 首字母 / 大小 分堆显示。

普通列表是按行平铺的，一屏几十个文件很难看出"这里面到底都是些什么"。
分组视图把同一类的东西收进一个可折叠的堆里，并给出每堆的数量和总大小。

对外接口（供 tile.py 使用）::

    view = GroupView(parent)
    view.set_path("D:/某目录")
    view.set_mode("type")          # type / date / alpha / size
    view.refresh()
    view.openPath.connect(...)     # 双击文件或目录时发出路径
    view.paths()                   # 当前选中的路径
"""

from __future__ import annotations

import os
import time

from PySide6.QtCore import QMimeData, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QDrag, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileIconProvider,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from fileops import format_size

# 分组方式的显示名
MODES: list[tuple[str, str]] = [
    ("type", "按类型"),
    ("date", "按修改日期"),
    ("alpha", "按首字母"),
    ("size", "按大小"),
]

# 类型分堆的固定顺序（越靠前越常见）
_TYPE_ORDER = ["文件夹", "图片", "视频", "音频", "文档", "表格", "幻灯片", "压缩包", "代码", "其它"]

_TYPE_EXT = {
    "图片": {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tif", ".tiff", ".ico", ".svg", ".heic"},
    "视频": {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".m4v", ".ts", ".rmvb"},
    "音频": {".mp3", ".flac", ".wav", ".m4a", ".aac", ".ogg", ".wma", ".ape"},
    "文档": {".txt", ".md", ".doc", ".docx", ".pdf", ".rtf", ".odt", ".epub", ".mobi", ".wps"},
    "表格": {".xls", ".xlsx", ".csv", ".tsv", ".et", ".ods"},
    "幻灯片": {".ppt", ".pptx", ".dps", ".odp", ".key"},
    "压缩包": {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".iso", ".cab"},
    "代码": {
        ".py", ".js", ".ts", ".tsx", ".jsx", ".json", ".html", ".htm", ".css", ".scss",
        ".c", ".h", ".cpp", ".hpp", ".cs", ".java", ".go", ".rs", ".rb", ".php", ".sh",
        ".bat", ".ps1", ".yml", ".yaml", ".toml", ".ini", ".sql", ".lua", ".m", ".r",
    },
}

_SIZE_ORDER = ["空文件", "小于 1 MB", "1 – 10 MB", "10 – 100 MB", "100 MB 以上"]


def _type_label(path: str, is_dir: bool) -> str:
    if is_dir:
        return "文件夹"
    ext = os.path.splitext(path)[1].lower()
    for label, exts in _TYPE_EXT.items():
        if ext in exts:
            return label
    return "其它"


def _date_label(mtime: float) -> str:
    now = time.localtime()
    today = time.mktime((now.tm_year, now.tm_mon, now.tm_mday, 0, 0, 0, 0, 0, -1))
    if mtime >= today:
        return "今天"
    if mtime >= today - 86400:
        return "昨天"
    if mtime >= today - 86400 * 7:
        return "最近一周"
    if mtime >= today - 86400 * 30:
        return "最近一月"
    if time.localtime(mtime).tm_year == now.tm_year:
        return "今年"
    return "更早"


_DATE_ORDER = ["今天", "昨天", "最近一周", "最近一月", "今年", "更早"]


def _alpha_label(name: str, is_dir: bool) -> str:
    if is_dir:
        return "文件夹"
    first = name[:1]
    if not first:
        return "其它"
    if first.isdigit():
        return "0 – 9"
    upper = first.upper()
    if "A" <= upper <= "Z":
        return f"{upper}"
    if "\u4e00" <= first <= "\u9fff":
        return "中文"
    return "其它"


def _size_label(size: int) -> str:
    if size <= 0:
        return "空文件"
    mb = size / (1024 * 1024)
    if mb < 1:
        return "小于 1 MB"
    if mb < 10:
        return "1 – 10 MB"
    if mb < 100:
        return "10 – 100 MB"
    return "100 MB 以上"


def build_groups(entries: list[dict], mode: str) -> list[tuple[str, list[dict]]]:
    """entries: [{"path","name","is_dir","size","mtime"}] -> [(组名, [条目])]"""
    buckets: dict[str, list[dict]] = {}
    for item in entries:
        if mode == "date":
            key = _date_label(item["mtime"])
        elif mode == "alpha":
            key = _alpha_label(item["name"], item["is_dir"])
        elif mode == "size":
            key = _size_label(item["size"])
        else:
            key = _type_label(item["path"], item["is_dir"])
        buckets.setdefault(key, []).append(item)

    if mode == "date":
        order = {name: i for i, name in enumerate(_DATE_ORDER)}
    elif mode == "type":
        order = {name: i for i, name in enumerate(_TYPE_ORDER)}
    elif mode == "size":
        order = {name: i for i, name in enumerate(_SIZE_ORDER)}
    else:
        order = {}

    def sort_key(name: str):
        if name in order:
            return (0, order[name], name)
        return (1, 0, name)

    groups = sorted(buckets.items(), key=lambda kv: sort_key(kv[0]))
    for _name, items in groups:
        items.sort(key=lambda it: (not it["is_dir"], it["name"].lower()))
    return groups


class _DragTree(QTreeWidget):
    """分组视图的树：拖出去要带上文件 URL。

    QTreeWidget 默认的 mimeData 只有内部 model 数据，拖到别的卡片 / 资源管理器
    什么都不会发生，所以这里自己拼 QMimeData。
    """

    def mimeData(self, items):  # noqa: N802
        paths = [
            item.data(0, Qt.ItemDataRole.UserRole)
            for item in items
            if item.data(0, Qt.ItemDataRole.UserRole)
        ]
        mime = QMimeData()
        if paths:
            mime.setUrls([QUrl.fromLocalFile(path) for path in paths])
        return mime

    def startDrag(self, actions) -> None:  # noqa: N802
        mime = self.mimeData(self.selectedItems())
        if not mime.hasUrls():
            return
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.CopyAction | Qt.DropAction.MoveAction)


class GroupView(QWidget):
    openPath = Signal(str)
    newGroupRequested = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.path = ""
        self.mode = "type"
        self._icons = QFileIconProvider()
        self._icon_limit = 800

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        bar = QWidget(self)
        bar.setObjectName("GroupBar")
        bar_layout = QHBoxLayout(bar)
        bar_layout.setContentsMargins(8, 4, 8, 4)
        bar_layout.setSpacing(6)
        bar_layout.addWidget(QLabel("分组方式", bar))
        self.combo = QComboBox(bar)
        for key, label in MODES:
            self.combo.addItem(label, key)
        self.combo.currentIndexChanged.connect(self._on_mode_changed)
        bar_layout.addWidget(self.combo)
        bar_layout.addStretch(1)
        self.summary = QLabel("", bar)
        self.summary.setObjectName("GroupSummary")
        bar_layout.addWidget(self.summary)
        layout.addWidget(bar)

        self.tree = _DragTree(self)
        self.tree.setDragEnabled(True)
        self.tree.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        self.tree.setDefaultDropAction(Qt.DropAction.CopyAction)
        self.tree.setObjectName("GroupTree")
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["名称", "大小", "修改时间"])
        self.tree.setRootIsDecorated(True)
        self.tree.setAlternatingRowColors(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tree.setExpandsOnDoubleClick(False)
        self.tree.setFrameShape(QTreeWidget.Shape.NoFrame)
        header = self.tree.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.itemDoubleClicked.connect(self._on_double_click)
        self.tree.itemActivated.connect(self._on_activated)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._show_menu)
        layout.addWidget(self.tree, 1)

    # ------------------------------------------------------------------ 数据
    def set_mode(self, mode: str) -> None:
        if mode not in dict(MODES):
            mode = "type"
        self.mode = mode
        index = self.combo.findData(mode)
        if index >= 0 and index != self.combo.currentIndex():
            self.combo.blockSignals(True)
            self.combo.setCurrentIndex(index)
            self.combo.blockSignals(False)
        self.refresh()

    def set_path(self, path: str) -> None:
        self.path = path or ""
        self.refresh()

    def refresh(self) -> None:
        self.tree.clear()
        if not self.path or not os.path.isdir(self.path):
            self.summary.setText("")
            return
        try:
            with os.scandir(self.path) as it:
                entries = []
                for entry in it:
                    try:
                        is_dir = entry.is_dir()
                        stat = entry.stat()
                    except OSError:
                        continue
                    entries.append(
                        {
                            "path": entry.path,
                            "name": entry.name,
                            "is_dir": is_dir,
                            "size": 0 if is_dir else stat.st_size,
                            "mtime": stat.st_mtime,
                        }
                    )
        except OSError as exc:
            self.summary.setText(f"读取失败：{exc}")
            return

        groups = build_groups(entries, self.mode)
        use_icons = len(entries) <= self._icon_limit
        bold = QFont(self.font())
        bold.setBold(True)
        total_bytes = 0

        for name, items in groups:
            bytes_in_group = sum(item["size"] for item in items)
            total_bytes += bytes_in_group
            head = QTreeWidgetItem(self.tree, [f"{name}　·　{len(items)} 项　·　{format_size(bytes_in_group)}"])
            head.setFirstColumnSpanned(True)
            head.setFont(0, bold)
            head.setFlags(Qt.ItemFlag.ItemIsEnabled)
            head.setData(0, Qt.ItemDataRole.UserRole, None)
            for item in items:
                child = QTreeWidgetItem(
                    head,
                    [
                        item["name"],
                        "" if item["is_dir"] else format_size(item["size"]),
                        time.strftime("%Y-%m-%d %H:%M", time.localtime(item["mtime"])),
                    ],
                )
                child.setData(0, Qt.ItemDataRole.UserRole, item["path"])
                child.setToolTip(0, item["path"])
                if use_icons:
                    icon = self._icons.icon(
                        QFileIconProvider.IconType.Folder
                        if item["is_dir"]
                        else QFileIconProvider.IconType.File
                    )
                    child.setIcon(0, icon)
            head.setExpanded(True)

        self.summary.setText(f"{len(entries)} 项　·　{len(groups)} 组　·　{format_size(total_bytes)}")

    # ------------------------------------------------------------------ 交互
    def _on_mode_changed(self, _index: int) -> None:
        self.mode = self.combo.currentData() or "type"
        self.refresh()

    def paths(self) -> list[str]:
        result: list[str] = []
        for item in self.tree.selectedItems():
            path = item.data(0, Qt.ItemDataRole.UserRole)
            if path and path not in result:
                result.append(path)
        return result

    def _emit(self, item) -> None:
        if item is None:
            return
        path = item.data(0, Qt.ItemDataRole.UserRole)
        if path:
            self.openPath.emit(path)

    def _on_double_click(self, item, _column: int) -> None:
        if item is None:
            return
        path = item.data(0, Qt.ItemDataRole.UserRole)
        if not path:  # 组标题：折叠/展开
            item.setExpanded(not item.isExpanded())
            return
        self.openPath.emit(path)

    def _on_activated(self, item, _column: int) -> None:
        self._emit(item)

    def _show_menu(self, pos) -> None:
        item = self.tree.itemAt(pos)
        path = item.data(0, Qt.ItemDataRole.UserRole) if item else None
        menu = QMenu(self)
        if path:
            act_open = menu.addAction("打开")
            act_group = menu.addAction("用这个文件夹开新分组") if os.path.isdir(path) else None
            act_copy = menu.addAction("复制路径")
            chosen = menu.exec(self.tree.viewport().mapToGlobal(pos))
            if chosen is act_open:
                self.openPath.emit(path)
            elif act_group is not None and chosen is act_group:
                self.newGroupRequested.emit(path)
            elif chosen is act_copy:
                from PySide6.QtWidgets import QApplication

                QApplication.clipboard().setText(path)
            return
        act_expand = menu.addAction("全部展开")
        act_collapse = menu.addAction("全部折叠")
        chosen = menu.exec(self.tree.viewport().mapToGlobal(pos))
        for i in range(self.tree.topLevelItemCount()):
            head = self.tree.topLevelItem(i)
            if chosen is act_expand:
                head.setExpanded(True)
            elif chosen is act_collapse:
                head.setExpanded(False)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(420, 320)
