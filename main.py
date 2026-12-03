"""快捷文件夹打开 —— 多文件夹平铺浏览桌面程序。

启动： python main.py   （无控制台窗口用 pythonw main.py）
"""

from __future__ import annotations

import sys

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

from store import load_state
from theme import QSS
from extras import install_extras
from window import MainWindow


def _dark_palette() -> QPalette:
    """Fusion 风格下把调色板整体压深，避免未显式着色的区域露白。"""
    palette = QPalette()
    colors = {
        QPalette.ColorRole.Window: "#1b1b1b",
        QPalette.ColorRole.WindowText: "#e6e6e6",
        QPalette.ColorRole.Base: "#1f1f1f",
        QPalette.ColorRole.AlternateBase: "#262626",
        QPalette.ColorRole.Text: "#e6e6e6",
        QPalette.ColorRole.Button: "#2a2a2a",
        QPalette.ColorRole.ButtonText: "#e6e6e6",
        QPalette.ColorRole.BrightText: "#ffffff",
        QPalette.ColorRole.Highlight: "#2b4a63",
        QPalette.ColorRole.HighlightedText: "#ffffff",
        QPalette.ColorRole.ToolTipBase: "#2c2c2c",
        QPalette.ColorRole.ToolTipText: "#ededed",
        QPalette.ColorRole.PlaceholderText: "#7d7d7d",
    }
    for role, value in colors.items():
        palette.setColor(role, QColor(value))
    return palette


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("快捷文件夹打开")
    app.setApplicationDisplayName("快捷文件夹打开")
    app.setOrganizationName("QuickFolders")
    app.setStyle("Fusion")
    app.setPalette(_dark_palette())
    app.setFont(QFont("Microsoft YaHei UI", 9))
    app.setStyleSheet(QSS)  # 对话框等顶层窗口也能吃到深色样式

    window = MainWindow(load_state())
    install_extras(window)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
