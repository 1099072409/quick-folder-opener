"""深色主题样式表（仿 Edge 标签栏的视觉语言）。"""

ACCENT = "#4cc2ff"

QSS = """
* { outline: 0; }

QWidget {
    font-family: "Microsoft YaHei UI", "Segoe UI", "PingFang SC", sans-serif;
    font-size: 9pt;
    color: #e6e6e6;
}

#Root { background: #1b1b1b; }
#GridHost { background: transparent; }
QScrollArea > QWidget > QWidget { background: transparent; }

/* ---------- 顶部标签条 ---------- */
#TabStripHost { background: transparent; }

QFrame#TabItem {
    background: #242424;
    border: 1px solid #303030;
    border-bottom: none;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
}
QFrame#TabItem:hover { background: #2c2c2c; border-color: #3a3a3a; }
QFrame#TabItem[active="true"] {
    background: #363636;
    border-color: #4a4a4a;
    border-top: 2px solid #4cc2ff;
}
QLabel#TabTitle { color: #a9a9a9; }
QFrame#TabItem:hover QLabel#TabTitle { color: #e2e2e2; }
QFrame#TabItem[active="true"] QLabel#TabTitle { color: #ffffff; }

QToolButton#TabClose {
    border: none;
    border-radius: 4px;
    color: #9a9a9a;
    font-size: 10pt;
    padding: 0px;
    margin: 0px;
}
QToolButton#TabClose:hover { background: #4a4a4a; color: #ffffff; }

QToolButton#AddTab {
    border: none;
    border-radius: 6px;
    color: #c9c9c9;
    font-size: 13pt;
    padding: 0px 8px;
    margin-top: 3px;
}
QToolButton#AddTab:hover { background: #2e2e2e; color: #ffffff; }

/* ---------- 工具栏 ---------- */
#Toolbar { background: transparent; }

QToolButton#Tool {
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 4px 10px;
    color: #cfcfcf;
    background: transparent;
}
QToolButton#Tool:hover { background: #2a2a2a; color: #ffffff; }
QToolButton#Tool:pressed { background: #333333; }
QToolButton#Tool:checked {
    background: #26384a;
    border-color: #3b6a8f;
    color: #ffffff;
}
QToolButton#Tool:disabled { color: #5a5a5a; }

QLabel#Hint { color: #7d7d7d; }
QLabel#Counter { color: #9a9a9a; }

/* ---------- 文件夹平铺卡片 ---------- */
QFrame#FolderTile {
    background: #232323;
    border: 1px solid #333333;
    border-radius: 10px;
}
QFrame#FolderTile[active="true"] {
    background: #262626;
    border: 1px solid __ACCENT__;
}

QLabel#TileTitle { color: #f1f1f1; font-weight: 600; }
QLabel#TilePath { color: #868686; font-size: 8pt; }
QLabel#TileEmpty { color: #6d6d6d; }

QToolButton#TileBtn {
    border: none;
    border-radius: 5px;
    color: #a0a0a0;
    padding: 0px 4px;
}
QToolButton#TileBtn:hover { background: #383838; color: #ffffff; }

QLineEdit#TileFilter {
    background: #1d1d1d;
    border: 1px solid #313131;
    border-radius: 6px;
    padding: 1px 7px;
    color: #dcdcdc;
    selection-background-color: #2b4a63;
}
QLineEdit#TileFilter:hover { border-color: #3d3d3d; }
QLineEdit#TileFilter:focus { border-color: __ACCENT__; background: #1f1f1f; }

/* ---------- 备份对话框 ---------- */
QGroupBox {
    border: 1px solid #333333;
    border-radius: 8px;
    margin-top: 14px;
    padding: 12px 10px 8px 10px;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 10px;
    padding: 0 4px;
    color: #e8e8e8;
    font-weight: 600;
}
QLabel#BackupNote, QLabel#BackupHint { color: #909090; font-size: 8pt; }

/* ---------- 快捷键浮层 ---------- */
QFrame#ShortcutPanel {
    background: #1f1f1f;
    border: 1px solid #3d3d3d;
    border-radius: 10px;
}
QLabel#ShortcutTitle { color: #f0f0f0; font-size: 10pt; font-weight: 600; }
QLabel#ShortcutSection { color: __ACCENT__; font-size: 8pt; padding-top: 4px; }
QLabel#ShortcutKey {
    color: #dcdcdc;
    font-family: Consolas, "Cascadia Mono", monospace;
    font-size: 9pt;
}
QLabel#ShortcutAction { color: #a9a9a9; font-size: 9pt; }
QLabel#ShortcutNote { color: #7d7d7d; font-size: 8pt; }

/* ---------- 地址栏 ---------- */
QFrame#PathBar {
    background: #1d1d1d;
    border: 1px solid #313131;
    border-radius: 6px;
}
QLineEdit#PathEdit {
    background: transparent;
    border: none;
    color: #c9c9c9;
    padding: 0px;
}

/* ---------- 文件列表 ---------- */
QListView {
    background: transparent;
    border: none;
    show-decoration-selected: 0;
}
QListView::item {
    padding: 3px 4px;
    border-radius: 5px;
    color: #dcdcdc;
}
QListView::item:hover { background: #2d2d2d; }
QListView::item:selected { background: #2b4a63; color: #ffffff; }

QTableView#FileView { background: transparent; border: none; }
QTableView#FileView::item { padding: 2px 4px; border-radius: 4px; color: #dcdcdc; }
QTableView#FileView::item:hover { background: #2d2d2d; }
QTableView#FileView::item:selected { background: #2b4a63; color: #ffffff; }
QHeaderView::section {
    background: #232323;
    color: #9a9a9a;
    border: none;
    border-right: 1px solid #333333;
    border-bottom: 1px solid #333333;
    padding: 3px 6px;
    font-size: 8pt;
}
QHeaderView::section:hover { color: #ffffff; background: #2b2b2b; }
QLabel#TileStatus { color: #7d7d7d; font-size: 8pt; }

/* ---------- 滚动条 ---------- */
QScrollArea { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 0px; }
QScrollBar::handle:vertical {
    background: #3d3d3d;
    border-radius: 5px;
    min-height: 28px;
}
QScrollBar::handle:vertical:hover { background: #4f4f4f; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 0px; }
QScrollBar::handle:horizontal {
    background: #3d3d3d;
    border-radius: 5px;
    min-width: 28px;
}
QScrollBar::handle:horizontal:hover { background: #4f4f4f; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0px; height: 0px; border: none; background: none; }
QScrollBar::add-page, QScrollBar::sub-page { background: none; }

/* ---------- 空状态 ---------- */
#EmptyTitle { color: #d8d8d8; font-size: 15pt; font-weight: 600; }
#EmptyHint { color: #7f7f7f; font-size: 9.5pt; }

/* ---------- 对话框 ---------- */
QDialog { background: #1f1f1f; }

QProgressDialog { background: #1f1f1f; }
QProgressDialog QLabel { color: #e6e6e6; }
QProgressBar {
    background: #232323;
    border: 1px solid #3a3a3a;
    border-radius: 6px;
    height: 14px;
    text-align: center;
    color: #e6e6e6;
}
QProgressBar::chunk { background: #2b4a63; border-radius: 5px; }

QLineEdit {
    background: #1d1d1d;
    border: 1px solid #333333;
    border-radius: 6px;
    padding: 4px 8px;
    color: #e6e6e6;
    selection-background-color: #2b4a63;
}
QLineEdit:focus { border-color: __ACCENT__; }

QListWidget {
    background: #232323;
    border: 1px solid #333333;
    border-radius: 8px;
    padding: 4px;
}
QListWidget::item { padding: 4px 6px; border-radius: 5px; color: #dcdcdc; }
QListWidget::item:hover { background: #2d2d2d; }
QListWidget::item:selected { background: #2b4a63; color: #ffffff; }

QPushButton {
    background: #2c2c2c;
    border: 1px solid #3a3a3a;
    border-radius: 6px;
    padding: 5px 14px;
    color: #e0e0e0;
}
QPushButton:hover { background: #353535; border-color: #4a4a4a; }
QPushButton:pressed { background: #262626; }
QPushButton:default { background: #2b4a63; border-color: #3f6d8f; }

/* ---------- 菜单 / 提示 / 状态栏 ---------- */
QMenu {
    background: #262626;
    border: 1px solid #3a3a3a;
    border-radius: 8px;
    padding: 5px;
}
QMenu::item {
    padding: 6px 22px 6px 14px;
    border-radius: 5px;
    color: #dcdcdc;
}
QMenu::item:selected { background: #34495e; color: #ffffff; }
QMenu::separator { height: 1px; background: #3a3a3a; margin: 4px 8px; }

QToolTip {
    background: #2c2c2c;
    color: #ededed;
    border: 1px solid #454545;
    padding: 4px 7px;
}

QStatusBar { background: #1b1b1b; color: #858585; }
QStatusBar::item { border: none; }
""".replace("__ACCENT__", ACCENT)
