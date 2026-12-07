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
            ("Ctrl+Alt+F", "智能文件夹（把搜索条件存成虚拟文件夹）"),
            ("Ctrl+D", "收藏 / 取消收藏当前路径"),
        ],
    ),
    (
        "视图",
        [
            ("卡片右上「▤」", "列表 → 详情 → 缩略图 → 分组视图 循环"),
            ("右键 → 视图", "直接指定某一张卡片的视图"),
            ("Ctrl+滚轮", "调整缩略图大小"),
            ("Ctrl+Shift+I", "显示 / 隐藏信息侧栏（元数据）"),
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
    (
        "工具",
        [
            ("F1", "使用说明（点工具栏「?」也是这个）"),
            ("Ctrl+P", "命令面板：搜所有功能，忘了在哪就按它"),
            ("右键 → 十六进制查看", "按字节看任意文件（64KB 一页）"),
            ("右键 → 复制到 / 移动到…", "直接指定目标目录，不用先开那张卡片"),
            ("右键 → 按拍摄日期重命名", "读 EXIF 时间批量改名"),
            ("工具 → 全盘搜", "走 Everything 索引秒搜（没装会自动下载并拉起）"),
            ("工具 → 大文件清单 / 空文件夹清理", "磁盘清理，扫完可直接定位或删除"),
            ("工具 → 相似图片查找", "感知哈希找重复照片，可调阈值"),
            ("工具 → PDF 工具", "合并 / 拆分 / 抽页"),
            ("工具 → 回收站", "浏览、还原、彻底删除"),
            ("工具 → 操作日志", "谁在什么时候被移动 / 复制 / 删除过"),
            ("工具 → 双栏模式", "一左一右：F5 复制、F6 移动、Tab 换栏"),
            ("系统 → 快捷键…", "改键位、恢复默认、导出 / 导入"),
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

        # 整块用一个网格，各节的键位列才能对齐；每节自己一个网格会各算各的列宽，看着参差
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(3)
        row = 0
        for section, rows in SECTIONS:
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
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)

        note = QLabel(
            "这只是一张速查表：点工具栏「?」或按 F1 打开完整使用说明（带搜索）。"
            "键位都能改：系统 → 快捷键。"
        )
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
