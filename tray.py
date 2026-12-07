"""托盘图标：最小化到托盘，右键常用动作。"""

from __future__ import annotations

from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon


def _icon() -> QIcon:
    pixmap = QPixmap(32, 32)
    pixmap.fill(QColor(0, 0, 0, 0))
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor("#fe8019"))
    painter.setPen(QColor(0, 0, 0, 0))
    painter.drawRoundedRect(4, 9, 24, 18, 4, 4)
    painter.setBrush(QColor("#ffb066"))
    painter.drawRoundedRect(4, 4, 12, 7, 3, 3)
    painter.end()
    return QIcon(pixmap)


class TrayIcon(QSystemTrayIcon):
    def __init__(self, window) -> None:
        super().__init__(_icon(), window)
        self.window = window
        self.setToolTip("快捷文件夹打开")

        menu = QMenu()
        show_action = QAction("显示主窗口", menu)
        show_action.triggered.connect(self._show)
        menu.addAction(show_action)
        menu.addSeparator()
        for label, slot in (
            ("添加文件夹…", window.add_folder_dialog),
            ("命令面板…", window.open_command_palette),
            ("搜索子目录…", lambda: window.open_search_dialog(None)),
            ("传输任务…", window.open_task_panel),
        ):
            action = QAction(label, menu)
            action.triggered.connect(lambda _c=False, s=slot: (self._show(), s()))
            menu.addAction(action)
        menu.addSeparator()
        quit_action = QAction("退出", menu)
        quit_action.triggered.connect(window._quit_app)
        menu.addAction(quit_action)

        self.setContextMenu(menu)
        self.activated.connect(self._on_activated)

    def notify(self, title: str, message: str, msec: int = 4000) -> None:
        """冒个气泡。没显示托盘图标时先挂上，否则气泡不会出现。"""
        if not self.isVisible():
            self.show()
        self.showMessage(
            title, message, QSystemTrayIcon.MessageIcon.Information, msec
        )

    def _show(self) -> None:
        self.window.showNormal()
        self.window.show()
        self.window.raise_()
        self.window.activateWindow()

    def _on_activated(self, reason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._show()
