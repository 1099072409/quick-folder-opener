"""快捷文件夹打开 —— 多文件夹平铺浏览桌面程序。

启动： python main.py   （无控制台窗口用 pythonw main.py）
"""

from __future__ import annotations

import os
import sys

from PySide6.QtGui import QFont, QPalette
from PySide6.QtWidgets import QApplication

from store import load_state
from theme import build_palette, build_qss
from extras import install_extras
from window import MainWindow


def _dark_palette(style: str = "dark") -> QPalette:
    """兼容旧引用：实际实现在 theme.build_palette。"""
    return build_palette(style)


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("快捷文件夹打开")
    app.setApplicationDisplayName("快捷文件夹打开")
    app.setOrganizationName("QuickFolders")
    app.setStyle("Fusion")
    state = load_state()
    style = state.get("style", "gruvbox-material")
    font_size = int(state.get("font_size", 10) or 10)
    form = state.get("form", "classic")
    app.setPalette(build_palette(style))
    app.setFont(QFont("Microsoft YaHei UI", font_size))
    app.setStyleSheet(build_qss(style, font_size, form))  # 对话框也吃这套样式

    window = MainWindow(state)
    install_extras(window)
    window.show()

    # 资源管理器右键「用本程序打开」：--open "D://某个文件夹"
    argv = [arg for arg in sys.argv[1:] if arg != "--open"]
    if argv:
        target = argv[0].strip('"')
        if os.path.isdir(target):
            window.add_folder(target, activate=True)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
