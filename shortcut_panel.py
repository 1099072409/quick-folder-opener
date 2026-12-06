"""快捷键说明浮层：鼠标悬停「?」时出现，移开即消失。"""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFrame, QGridLayout, QLabel, QVBoxLayout, QWidget

SECTIONS = [
    (
        "组",
        [
            ("Ctrl+T", "新建组（新标签）"),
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
            ("鼠标 4 / 5 键", "后退 / 前进"),
            ("Alt+↑", "上一级"),
            ("Ctrl+L / Alt+D", "地址栏（输入时补全收藏与子目录）"),
            ("F5", "刷新"),
            ("Ctrl+F", "筛选当前文件夹"),
            ("Ctrl+Shift+F", "搜索子目录（递归）"),
            ("Ctrl+D", "收藏 / 取消收藏当前路径"),
        ],
    ),
    (
        "文件",
        [
            ("Ctrl+O", "添加文件夹到当前组"),
            ("Ctrl+Shift+N", "新建文件夹"),
            ("F2", "重命名"),
            ("Delete", "删除到回收站"),
            ("Ctrl+C / Ctrl+X / Ctrl+V", "复制 / 剪切 / 粘贴"),
            ("Ctrl+A", "全选"),
            ("Ctrl+Shift+C", "复制选中项的完整路径"),
            ("Ctrl+Z", "撤销上一步（重命名 / 移动 / 复制 / 新建）"),
            ("空格", "快速预览（图片 / PDF / 文本）"),
            ("Alt+Enter", "属性"),
        ],
    ),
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

        title = QLabel("快捷键（与资源管理器一致，多出的为本程序增强）")
        title.setObjectName("ShortcutTitle")
        layout.addWidget(title)

        for section, rows in SECTIONS:
            label = QLabel(section)
            label.setObjectName("ShortcutSection")
            layout.addWidget(label)

            grid = QGridLayout()
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setHorizontalSpacing(16)
            grid.setVerticalSpacing(3)
            for index, (keys, action) in enumerate(rows):
                key_label = QLabel(keys)
                key_label.setObjectName("ShortcutKey")
                key_label.setAlignment(
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                )
                action_label = QLabel(action)
                action_label.setObjectName("ShortcutAction")
                grid.addWidget(key_label, index, 0)
                grid.addWidget(action_label, index, 1)
            grid.setColumnStretch(1, 1)
            layout.addLayout(grid)

        note = QLabel("自定义：Ctrl+Shift+V 从剪贴板批量添加路径")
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
