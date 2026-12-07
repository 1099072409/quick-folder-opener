"""主题：按调色板生成整套皮肤。

配色库来自 `palettes.py`（源自「值班决策app」的 data/palettes.json），每条只给
bg / ink / acc / acc2 四个色，这里按亮度把骨架样式里的灰阶重算一遍：

- 骨架里的中性色（#1b1b1b ~ #f1f1f1）→ 在 bg 与 ink 之间按原亮度插值；
- 骨架里的蓝色强调 → 换成该配色的 acc（选中底色用 bg 与 acc 的混合，不刺眼）；
- 浅色配色下，选中行文字自动改成 ink，避免白字压白底。

所以加一套新配色 = 往 palettes.py 里加一行，不用写样式表。
"""

from palettes import PALETTE_MAP, PALETTES, QUICK_DARK, QUICK_LIGHT, SPECIAL_STYLES

STYLE_ORDER = [item["id"] for item in PALETTES] + [item["id"] for item in SPECIAL_STYLES]
STYLE_LABELS = {item["id"]: item["name"] for item in PALETTES + SPECIAL_STYLES}
STYLE_MODE = {item["id"]: item["mode"] for item in PALETTES + SPECIAL_STYLES}

DARK_STYLES = [key for key in QUICK_DARK if key in PALETTE_MAP]
LIGHT_STYLES = [key for key in QUICK_LIGHT if key in PALETTE_MAP]
ALL_DARK = [item["id"] for item in PALETTES if item["mode"] == "dark"]
ALL_LIGHT = [item["id"] for item in PALETTES if item["mode"] == "light"]
SPECIAL_ORDER = [item["id"] for item in SPECIAL_STYLES]


# ---------------------------------------------------------------- 形态（形状/字重/密度）
# r: 圆角倍数  bw: 描边宽度(0=沿用)  fw: 字重  mono: 等宽字体
# density: 行高倍数  outline: 用 ink 画粗描边（漫画/粗野）  gradient: 卡片渐变  flat: 无边框
FORMS = [
    {"id": "classic", "name": "经典卡片", "r": 1.0, "bw": 0, "fw": 400, "density": 1.0},
    {"id": "soft", "name": "柔和圆角", "r": 1.9, "bw": 0, "fw": 500, "density": 1.05},
    {"id": "sharp", "name": "直角锐界", "r": 0.0, "bw": 0, "fw": 500, "density": 1.0},
    {"id": "mech", "name": "机械硬壳", "r": 0.0, "bw": 2, "fw": 700, "density": 1.0, "outline": True},
    {"id": "comic", "name": "漫画分格", "r": 0.12, "bw": 3, "fw": 900, "density": 1.12, "outline": True},
    {"id": "brutal", "name": "新粗野", "r": 0.0, "bw": 3, "fw": 900, "density": 1.0, "outline": True},
    {"id": "editorial", "name": "杂志编辑", "r": 0.25, "bw": 0, "fw": 600, "density": 1.2, "serif": True},
    {"id": "terminal", "name": "终端命令行", "r": 0.0, "bw": 0, "fw": 500, "density": 0.95, "mono": True},
    {"id": "y2k", "name": "Y2K 千禧", "r": 2.6, "bw": 1, "fw": 700, "density": 1.05, "gradient": True},
    {"id": "flat", "name": "极简平面", "r": 0.7, "bw": 0, "fw": 500, "density": 1.0, "flat": True},
]

FORM_MAP = {item["id"]: item for item in FORMS}
FORM_ORDER = [item["id"] for item in FORMS]
FORM_LABELS = {item["id"]: item["name"] for item in FORMS}

FONT_SIZES = {"small": 9, "normal": 10, "large": 11, "huge": 12}

# 骨架里属于"强调色"的字面量 → 用 acc / 选中色替换（其余灰阶走亮度插值）
_ACCENT_LITERALS = {
    "#2b4a63": "sel",
    "#34495e": "sel",
    "#26384a": "sel",
    "#3b6a8f": "acc",
    "#3f6d8f": "acc",
    "#4cc2ff": "acc",
}

_LUM_MIN = 0.106  # #1b1b1b
_LUM_MAX = 1.0    # #ffffff

_QSS_TEMPLATE = """
* { outline: 0; }

QWidget {
    font-family: "Microsoft YaHei UI", "Segoe UI", "PingFang SC", sans-serif;
    font-size: __FONT__pt;
    color: #e6e6e6;
}

#Root { background: #1b1b1b; }
#GridHost { background: transparent; }
QScrollArea > QWidget > QWidget { background: transparent; }

/* ---------- 顶部标签条 ---------- */
#TabStripHost { background: transparent; }

QFrame#TabItem {
    background: #202020;
    border: 1px solid #2c2c2c;
    border-bottom: 2px solid transparent;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
}
QFrame#TabItem:hover { background: #262626; }
QFrame#TabItem[active="true"] {
    background: #2a2a2a;
    border-color: #343434;
    border-bottom: 2px solid #4cc2ff;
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

QToolButton#Primary {
    background: __ACC__;
    border: 1px solid __ACC__;
    border-radius: 7px;
    padding: 5px 14px;
    color: #1b1b1b;
    font-weight: 600;
}
QToolButton#Primary:hover { background: __ACCENT2__; border-color: __ACCENT2__; }
QToolButton#Primary:pressed { background: __ACC__; }
QFrame#ToolSep { background: #3a3a3a; max-width: 1px; min-width: 1px; }
QToolButton#IconBtn {
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 3px;
    color: #bdbdbd;
    background: transparent;
}
QToolButton#IconBtn:hover { background: #2e2e2e; color: #ffffff; }
QToolButton#Tool {
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 5px 10px;
    color: #cfcfcf;
    background: transparent;
}
QToolButton#Tool:hover { background: #2a2a2a; color: #ffffff; }
QToolButton#Tool:pressed { background: #333333; }
QToolButton#Tool:checked {
    background: transparent;
    border: 1px solid #3b6a8f;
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
QLabel#TilePath { color: #868686; font-size: 9pt; }
QLabel#TileNote {
    color: #b9a98d;
    background: rgba(255, 210, 140, 0.10);
    border: 1px solid rgba(255, 210, 140, 0.22);
    border-radius: 6px;
    padding: 3px 8px;
    font-size: 9pt;
}
QLabel#TileEmpty { color: #6d6d6d; }

QToolButton#Crumb {
    border: none;
    border-radius: 5px;
    padding: 2px 6px;
    color: #c9c9c9;
    background: transparent;
}
QToolButton#Crumb:hover { background: #2e2e2e; color: #ffffff; }
QLabel#CrumbSep { color: #6b6b6b; }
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
QLabel#BackupNote, QLabel#BackupHint { color: #909090; font-size: 9pt; }

/* ---------- 快捷键浮层 ---------- */
QFrame#ShortcutPanel {
    background: #1f1f1f;
    border: 1px solid #3d3d3d;
    border-radius: 10px;
}
QLabel#ShortcutTitle { color: #f0f0f0; font-size: 10pt; font-weight: 600; }
QLabel#ShortcutSection { color: __ACCENT__; font-size: 9pt; padding-top: 4px; }
QLabel#ShortcutKey {
    color: #dcdcdc;
    font-family: Consolas, "Cascadia Mono", monospace;
    font-size: 9pt;
}
QLabel#ShortcutAction { color: #a9a9a9; font-size: 9pt; }
QLabel#ShortcutNote { color: #7d7d7d; font-size: 9pt; }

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

/* ---------- 分组视图 ---------- */
QWidget#GroupBar { background: transparent; }
QLabel#GroupSummary { color: #7d7d7d; font-size: 9pt; }
QTreeWidget#GroupTree { background: transparent; border: none; outline: none; }
QTreeWidget#GroupTree::item { padding: 3px 2px; color: #dcdcdc; }
QTreeWidget#GroupTree::item:hover { background: #2d2d2d; }
QTreeWidget#GroupTree::item:selected { background: #2b4a63; color: #ffffff; }
QTreeWidget#GroupTree::branch { background: transparent; }
/* 快筛条 */
QWidget#QuickBar { background: transparent; }
QToolButton#Chip {
    color: #9a9a9a;
    background: transparent;
    border: 1px solid #2d2d2d;
    border-radius: 9px;
    padding: 1px 9px;
    font-size: 8.5pt;
}
QToolButton#Chip:hover { color: #dcdcdc; border-color: #3d3d3d; }
QToolButton#Chip:checked {
    color: #ffffff;
    background: #2b4a63;
    border-color: #3b6a8f;
}
/* 书签栏 */
QFrame#BookmarkBar {
    background: #1b1b1b;
    border: 1px solid #2d2d2d;
    border-radius: 6px;
}
QLabel#BookmarkTitle { color: #7d7d7d; font-size: 9pt; padding-right: 2px; }
QToolButton#BookmarkBtn {
    color: #dcdcdc;
    background: transparent;
    border: 1px solid transparent;
    border-radius: 4px;
    padding: 2px 8px;
    font-size: 9pt;
}
QToolButton#BookmarkBtn:hover { background: #2d2d2d; border-color: #3a3a3a; }
QToolButton#BookmarkBtn:pressed { background: #2b4a63; }
/* 上锁的卡片：描边换成琥珀色，扫一眼就知道这张不能动 */
QFrame#FolderTile[locked="true"] { border: 2px solid #3b6a8f; }
QFrame#FolderTile[locked="true"][active="true"] { border: 2px solid #4cc2ff; }
/* 使用说明窗口 */
QTreeWidget#HelpTree {
    background: #1f1f1f;
    border: none;
    outline: none;
    padding: 4px;
}
QTreeWidget#HelpTree::item { padding: 4px 2px; color: #dcdcdc; border-radius: 4px; }
QTreeWidget#HelpTree::item:hover { background: #2d2d2d; }
QTreeWidget#HelpTree::item:selected { background: #2b4a63; color: #ffffff; }
QTextBrowser#HelpView {
    background: #1f1f1f;
    border: none;
    color: #dcdcdc;
    selection-background-color: #2b4a63;
    selection-color: #ffffff;
}

/* ---------- 对话框里的表格 ---------- */
QTableWidget {
    background: #1f1f1f;
    alternate-background-color: #242424;
    border: none;
    gridline-color: #333333;
    color: #dcdcdc;
}
QTableWidget::item { padding: 3px 6px; color: #dcdcdc; }
QTableWidget::item:hover { background: #2d2d2d; }
QTableWidget::item:selected { background: #2b4a63; color: #ffffff; }
/* 双栏模式：当前栏描边 + 标题变亮，靠动态属性 active 切换 */
QTableWidget[active="true"] { border: 1px solid #3b6a8f; }
QLabel#PaneTitle { color: #7d7d7d; font-size: 10pt; font-weight: 600; padding: 1px 4px; }
QLabel#PaneTitle[active="true"] { color: #ffffff; }
QLabel#SmartHead { color: #9a9a9a; font-size: 9pt; }
QComboBox {
    background: #262626;
    color: #dcdcdc;
    border: 1px solid #3a3a3a;
    border-radius: 5px;
    padding: 3px 8px;
}
QComboBox:hover { border-color: #4a4a4a; }
QComboBox::drop-down { border: none; width: 18px; }
QComboBox QAbstractItemView {
    background: #262626;
    color: #dcdcdc;
    border: 1px solid #3a3a3a;
    selection-background-color: #2b4a63;
    selection-color: #ffffff;
}
QHeaderView::section {
    padding: 7px 12px;
    font-weight: 500;
    background: #232323;
    color: #9a9a9a;
    border: none;
    border-right: 1px solid #333333;
    border-bottom: 1px solid #333333;
    padding: 3px 6px;
    font-size: 9pt;
}
QHeaderView::section:hover { color: #ffffff; background: #2b2b2b; }
QLabel#TileStatus { color: #7d7d7d; font-size: 9pt; }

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
"""

_COMIC_OVERRIDE = """
/* 漫画风：米黄底 + 粗黑边 + 方角 + 高饱和红黄 */
QWidget { color: #14110f; font-weight: 600; }
#Root { background: #fdf6e3; }
QFrame#FolderTile { background: #ffffff; border: 2px solid #14110f; border-radius: 6px; }
QFrame#FolderTile[active="true"] { background: #fff9e6; border: 3px solid #ff3b30; }
QLabel#TileTitle { color: #14110f; font-weight: 700; }
QLabel#TilePath, QLabel#TileStatus, QLabel#Hint, QLabel#Counter { color: #5b5145; }
QFrame#TabItem { background: #ffe066; border: 2px solid #14110f; border-bottom: none; border-radius: 8px 8px 0 0; }
QFrame#TabItem[active="true"] { background: #ff3b30; border-top: 2px solid #14110f; }
QLabel#TabTitle { color: #14110f; font-weight: 700; }
QFrame#TabItem[active="true"] QLabel#TabTitle { color: #ffffff; }
QToolButton#TabClose { color: #14110f; font-weight: 700; }
QToolButton#TabClose:hover { background: #14110f; color: #ffe066; }
QToolButton#Primary {
    background: __ACC__;
    border: 1px solid __ACC__;
    border-radius: 7px;
    padding: 5px 14px;
    color: #1b1b1b;
    font-weight: 600;
}
QToolButton#Primary:hover { background: __ACCENT2__; border-color: __ACCENT2__; }
QToolButton#Primary:pressed { background: __ACC__; }
QFrame#ToolSep { background: #3a3a3a; max-width: 1px; min-width: 1px; }
QToolButton#IconBtn {
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 3px;
    color: #bdbdbd;
    background: transparent;
}
QToolButton#IconBtn:hover { background: #2e2e2e; color: #ffffff; }
QToolButton#Tool { background: #ffffff; border: 2px solid #14110f; border-radius: 6px; color: #14110f; }
QToolButton#Tool:hover { background: #ffe066; }
QToolButton#Tool:checked { background: #ff3b30; color: #ffffff; border-color: #14110f; }
QFrame#PathBar { background: #ffffff; border: 2px solid #14110f; border-radius: 6px; }
QLineEdit#PathEdit, QLineEdit#TileFilter { background: #ffffff; border: 2px solid #14110f; border-radius: 6px; color: #14110f; }
QLineEdit#TileFilter:focus, QLineEdit#PathEdit:focus { border-color: #ff3b30; }
QTableView#FileView { background: #ffffff; border: 2px solid #14110f; border-radius: 6px; }
QTableView#FileView::item { color: #14110f; }
QTableView#FileView::item:hover { background: #fff3c4; }
QTableView#FileView::item:selected { background: #ffe066; color: #14110f; }
QHeaderView::section { background: #ffd166; color: #14110f; font-weight: 700; border: none; border-bottom: 2px solid #14110f; }
QMenu { background: #ffffff; border: 2px solid #14110f; }
QMenu::item { color: #14110f; }
QMenu::item:selected { background: #ffe066; color: #14110f; }
QMenu::separator { background: #14110f; height: 2px; }
QPushButton { background: #ffffff; border: 2px solid #14110f; border-radius: 6px; color: #14110f; }
QPushButton:hover { background: #ffe066; }
QPushButton:default { background: #ff3b30; color: #ffffff; border-color: #14110f; }
QDialog { background: #fdf6e3; }
QGroupBox { border: 2px solid #14110f; border-radius: 6px; }
QGroupBox::title { color: #14110f; font-weight: 700; }
QScrollBar::handle:vertical { background: #c9bfa6; border-radius: 3px; }
QScrollBar::handle:vertical:hover { background: #a89c80; }
"""


def _rgb(color: str) -> tuple[int, int, int]:
    color = color.lstrip("#")
    return int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16)


def _hex(rgb: tuple[float, float, float]) -> str:
    return "#%02x%02x%02x" % tuple(max(0, min(255, round(c))) for c in rgb)


def _mix(base: str, other: str, ratio: float) -> str:
    """把 base 往 other 方向混 ratio（0-1）。"""
    a, b = _rgb(base), _rgb(other)
    return _hex(tuple(a[i] + (b[i] - a[i]) * ratio for i in range(3)))


def _luminance(color: str) -> float:
    r, g, b = _rgb(color)
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255


def _remap_neutrals(qss: str, bg: str, ink: str) -> str:
    """把骨架里的灰阶按"在 bg→ink 之间的相对亮度"重算。"""
    import re

    def replace(match) -> str:
        literal = match.group(0).lower()
        if literal == "#ffffff":
            return literal  # 纯白留给高亮文字
        ratio = (_luminance(literal) - _LUM_MIN) / (_LUM_MAX - _LUM_MIN)
        ratio = max(0.0, min(1.0, ratio))
        return _mix(bg, ink, ratio)

    return re.sub(r"#[0-9a-fA-F]{6}", replace, qss)




def _apply_form(qss: str, form: str, ink: str) -> str:
    """按形态改圆角、描边、字体。所有改动都在生成好的样式表上做。"""
    import re

    spec = FORM_MAP.get(form) or FORM_MAP["classic"]

    # 圆角整体缩放
    radius_ratio = float(spec.get("r", 1.0))

    def scale_radius(match) -> str:
        value = int(match.group(2))
        return f"{match.group(1)}{int(round(value * radius_ratio))}px"

    qss = re.sub(r"(border-radius:\s*)(\d+)px", scale_radius, qss)
    qss = re.sub(r"(border-(?:top|bottom)-(?:left|right)-radius:\s*)(\d+)px", scale_radius, qss)

    border = int(spec.get("bw", 0) or 0)
    if border >= 2:
        qss = qss.replace("border: 1px solid", f"border: {border}px solid")
        qss = qss.replace("border-bottom: 1px solid", f"border-bottom: {border}px solid")
        qss = qss.replace("border-bottom: 2px solid", f"border-bottom: {border}px solid")

    extra = []
    if spec.get("outline"):
        # 漫画/机械/粗野：面板与控件用正文色描边，硬朗
        width = border or 2
        extra.append(
            "QFrame#FolderTile, QFrame#FolderTile[active=\"true\"], QFrame#TabItem,"
            " QFrame#TabItem[active=\"true\"], QFrame#PathBar, QTableView#FileView,"
            " QLineEdit#PathEdit, QLineEdit#TileFilter, QToolButton#Tool,"
            " QToolButton#Tool:hover, QToolButton#Tool:checked, QMenu, QPushButton,"
            " QPushButton:default { border: %dpx solid %s; }" % (width, ink)
        )
        extra.append("QHeaderView::section { border-bottom: %dpx solid %s; }" % (width, ink))
    if spec.get("flat"):
        extra.append(
            "QFrame#FolderTile, QFrame#FolderTile[active=\"true\"], QFrame#PathBar,"
            " QTableView#FileView, QLineEdit#PathEdit, QLineEdit#TileFilter,"
            " QToolButton#Tool, QToolButton#Tool:hover, QToolButton#Tool:checked"
            " { border: 1px solid transparent; }"
        )
    if spec.get("gradient"):
        extra.append(
            "QFrame#FolderTile { background: qlineargradient(x1:0, y1:0, x2:0, y2:1,"
            " stop:0 rgba(255,255,255,0.10), stop:1 rgba(255,255,255,0.00)); }"
        )
    if spec.get("mono"):
        extra.append(
            'QWidget { font-family: "Cascadia Mono", "Consolas", "DejaVu Sans Mono", monospace; }'
        )
    if form == "comic":
        extra.append(
            'QLabel#TileTitle, QLabel#TabTitle, QToolButton#Tool {'
            ' font-family: "Comic Sans MS", "Microsoft YaHei UI", sans-serif;'
            " letter-spacing: 0.5px; }"
        )
    if spec.get("serif"):
        extra.append(
            'QLabel#TileTitle, QLabel#TabTitle { font-family: "Georgia", "Songti SC", serif; }'
        )
    weight = int(spec.get("fw", 400) or 400)
    if weight != 400:
        extra.append("QWidget { font-weight: %d; }" % weight)
    if extra:
        qss += "\n" + "\n".join(extra) + "\n"
    return qss


def form_outline(style: str, form: str) -> tuple[int, str] | None:
    """形态需要粗描边时返回 (宽度, 颜色)，否则 None。

    卡片上用**控件级**样式表设，因为调色板里的
    `QFrame#FolderTile[active="true"]` 特异性更高，全局样式表压不住它。
    """
    spec = FORM_MAP.get(form) or FORM_MAP["classic"]
    if not spec.get("outline"):
        return None
    palette_spec = PALETTE_MAP.get(style) or PALETTES[0]
    return int(spec.get("bw", 2) or 2), palette_spec["ink"]


def form_density(form: str) -> float:
    return float((FORM_MAP.get(form) or FORM_MAP["classic"]).get("density", 1.0))

def build_qss(
    style: str = "gruvbox-material", font_size: int = 10, form: str = "classic"
) -> str:
    """按配色生成整套样式表。"""
    size = int(font_size) if font_size else 10
    if style == "comic":  # 旧版独立漫画风，保留兼容
        qss = (_QSS_TEMPLATE + _COMIC_OVERRIDE).replace("__FONT__", str(size))
        for literal, kind in _ACCENT_LITERALS.items():
            qss = qss.replace(literal, "#ffe066" if kind == "sel" else "#ff3b30")
        return qss
    spec = PALETTE_MAP.get(style) or PALETTES[0]
    bg, ink, acc = spec["bg"], spec["ink"], spec["acc"]
    dark = spec["mode"] == "dark"
    selection = _mix(bg, acc, 0.34 if dark else 0.24)

    qss = _QSS_TEMPLATE
    for literal, kind in _ACCENT_LITERALS.items():
        qss = qss.replace(literal, "__SEL__" if kind == "sel" else "__ACC__")
    qss = _remap_neutrals(qss, bg, ink)
    qss = (
        qss.replace("__SEL__", selection)
        .replace("__ACC__", acc)
        .replace("__ACCENT2__", spec.get("acc2") or acc)
        .replace("__ACCENT__", acc)
    )
    qss = qss.replace("__FONT__", str(size))

    if not dark:
        # 浅色底上，选中项用深色字
        qss += (
            "QTableView#FileView::item:selected, QListView::item:selected,"
            "QListWidget::item:selected, QMenu::item:selected { color: %s; }\n" % ink
        )
    return _apply_form(qss, form, ink)


def build_palette(style: str = "gruvbox-material"):
    """Fusion 调色板，跟着配色走。"""
    from PySide6.QtGui import QColor, QPalette

    if style == "comic":
        spec = {"bg": "#fdf6e3", "ink": "#14110f", "acc": "#ff3b30", "mode": "light"}
    else:
        spec = PALETTE_MAP.get(style) or PALETTES[0]
    bg, ink, acc = spec["bg"], spec["ink"], spec["acc"]
    dark = spec["mode"] == "dark"
    selection = _mix(bg, acc, 0.34 if dark else 0.24)

    palette = QPalette()
    colors = {
        QPalette.ColorRole.Window: bg,
        QPalette.ColorRole.WindowText: ink,
        QPalette.ColorRole.Base: _mix(bg, ink, 0.03),
        QPalette.ColorRole.AlternateBase: _mix(bg, ink, 0.06),
        QPalette.ColorRole.Text: ink,
        QPalette.ColorRole.Button: _mix(bg, ink, 0.08),
        QPalette.ColorRole.ButtonText: ink,
        QPalette.ColorRole.BrightText: "#ffffff" if dark else "#000000",
        QPalette.ColorRole.Highlight: selection,
        QPalette.ColorRole.HighlightedText: "#ffffff" if dark else ink,
        QPalette.ColorRole.ToolTipBase: _mix(bg, ink, 0.08),
        QPalette.ColorRole.ToolTipText: ink,
        QPalette.ColorRole.PlaceholderText: _mix(bg, ink, 0.55),
    }
    for role, value in colors.items():
        palette.setColor(role, QColor(value))
    return palette


QSS = build_qss("gruvbox-material")  # 兼容旧引用
