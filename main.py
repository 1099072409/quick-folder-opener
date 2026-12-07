"""快捷文件夹打开 —— 多文件夹平铺浏览桌面程序。

启动： python main.py   （无控制台窗口用 pythonw main.py）
"""

from __future__ import annotations

import os
import sys

from PySide6.QtGui import QFont, QPalette
from PySide6.QtNetwork import QLocalServer
from PySide6.QtWidgets import QApplication

import single_instance
from single_instance import SingleInstance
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

    # 资源管理器右键「用本程序打开」：--open "D://某个文件夹"
    argv = [arg for arg in sys.argv[1:] if arg != "--open"]
    target = ""
    if argv:
        candidate = argv[0].strip('"')
        if os.path.isdir(candidate):
            target = candidate

    # 已经有窗口开着：把路径交过去就退出，不再开第二个进程
    instance = SingleInstance()
    is_primary = single_instance.acquire_mutex()
    if is_primary:
        QLocalServer.removeServer(single_instance.SERVER_NAME)  # 清掉上次崩溃的残留
        instance.listen()
    else:
        if target and single_instance.notify(target):
            return 0
        # 老实例卡住了：降级自己开一个，总比什么都不发生强
        instance.listen()

    window = MainWindow(state)
    install_extras(window)
    instance.pathReceived.connect(lambda path: _receive_path(window, path))
    def _flush_caches() -> None:
        try:
            import foldersize

            foldersize.get_cache().stop()
        except Exception:  # noqa: BLE001
            pass

    app.aboutToQuit.connect(instance.close)
    app.aboutToQuit.connect(_flush_caches)
    window.show()

    if target:
        window.add_folder(target, activate=True)
    return app.exec()


def _receive_path(window: MainWindow, path: str) -> None:
    """第二个实例发来的路径：并进当前组，并把窗口提到最前。"""
    if not path or not os.path.isdir(path):
        return
    window.add_folder(path, activate=True)
    window.showNormal()
    window.raise_()
    window.activateWindow()


if __name__ == "__main__":
    raise SystemExit(main())
