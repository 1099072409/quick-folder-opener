"""快捷键速查浮层：鼠标悬停「?」时出现，移开即消失。

这里**只放键位**。菜单路径、功能说明一律进「点开的使用说明」——
悬停是个「瞄一眼」的动作，铺满整屏反而没人看。
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

SECTIONS = [
    (
        "组",
        [
            ("Ctrl+T", "新建组"),
            ("Ctrl+W", "关闭当前组"),
            ("Ctrl+Shift+T", "重新打开关闭的组"),
            ("Ctrl+Tab / Ctrl+Shift+Tab", "下一个 / 上一个组"),
            ("Ctrl+1…9", "跳到第 N 个组"),
        ],
    ),
    (
        "导航",
        [
            ("Backspace / Alt+←", "后退"),
            ("Alt+→", "前进"),
            ("Alt+↑", "上一级"),
            ("鼠标 4 / 5 键", "后退 / 前进"),
            ("Ctrl+L / Alt+D", "聚焦地址栏"),
            ("F5", "刷新"),
            ("Ctrl+F", "筛选当前文件夹"),
            ("Ctrl+Shift+F", "搜索子目录"),
            ("Ctrl+D", "收藏 / 取消收藏当前路径"),
        ],
    ),
    (
        "文件",
        [
            ("Ctrl+O", "添加文件夹"),
            ("Ctrl+Shift+N", "新建文件夹"),
            ("F2", "重命名"),
            ("Delete", "删除到回收站"),
            ("Ctrl+C / Ctrl+X / Ctrl+V", "复制 / 剪切 / 粘贴"),
            ("Ctrl+A", "全选"),
            ("Ctrl+Shift+C", "复制完整路径"),
            ("Ctrl+Z", "撤销上一步"),
            ("Alt+Enter", "属性"),
        ],
    ),
    (
        "视图与工具",
        [
            ("Ctrl+Shift+I", "信息侧栏"),
            ("Ctrl+滚轮", "缩略图大小 / 字号"),
            ("空格", "快速预览"),
            ("Ctrl+Alt+F", "智能文件夹"),
            ("Ctrl+P", "命令面板（搜所有功能）"),
            ("F1", "使用说明"),
        ],
    ),
]


# 两栏怎么分：左栏是「换地方」，右栏是「动文件 / 看东西」
COLUMNS = [
    [SECTIONS[0], SECTIONS[1]],
    [SECTIONS[2], SECTIONS[3]],
]


class ShortcutPanel(QFrame):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(
            parent, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint
        )
        self.setObjectName("ShortcutPanel")
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 12)
        layout.setSpacing(6)

        title = QLabel("快捷键速查")
        title.setObjectName("ShortcutTitle")
        layout.addWidget(title)

        # 分两栏：一栏排下来太高，鼠标一悬停就糊住半个屏幕
        columns = QHBoxLayout()
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(28)
        for column_sections in COLUMNS:
            grid = QGridLayout()
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setHorizontalSpacing(14)
            grid.setVerticalSpacing(3)
            row = 0
            for section, rows in column_sections:
                label = QLabel(section)
                label.setObjectName("ShortcutSection")
                grid.addWidget(label, row, 0, 1, 2)
                row += 1
                for keys, action in rows:
                    key_label = QLabel(keys)
                    key_label.setObjectName("ShortcutKey")
                    key_label.setAlignment(
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                    )
                    action_label = QLabel(action)
                    action_label.setObjectName("ShortcutAction")
                    grid.addWidget(key_label, row, 0)
                    grid.addWidget(action_label, row, 1)
                    row += 1
            grid.setRowStretch(row, 1)
            columns.addLayout(grid)
        layout.addLayout(columns)

        note = QLabel("点「?」或按 F1 打开完整使用说明（图文 + 搜索）。键位能改：系统 → 快捷键。")
        note.setObjectName("ShortcutNote")
        note.setWordWrap(True)
        layout.addWidget(note)

        self.adjustSize()

    def show_below(self, widget: QWidget) -> None:
        self.adjustSize()
        position = widget.mapToGlobal(QPoint(0, widget.height() + 4))
        screen = QGuiApplication.screenAt(position) or QGuiApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            x = min(
                max(position.x(), area.left() + 4),
                area.right() - self.width() - 4,
            )
            y = min(position.y(), area.bottom() - self.height() - 4)
            self.move(x, y)
        self.show()
        self.raise_()
