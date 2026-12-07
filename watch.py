"""目录监听：别的地方改了这个文件夹，卡片自己知道。

场景是「把常看的几个文件夹摊在窗口里」——那些目录大多是被别的程序改的
（下载完成、编译产物、同事丢文件）。靠手动 F5 会漏，所以每个卡片盯住自己的
当前目录，变了就刷新，并把**新增的项**标出来闪几秒，免得刷完还得自己找哪变了。

用 QFileSystemWatcher（Qt 自带）而不是 ReadDirectoryChangesW：
目录级监听够用，不用自己开线程读缓冲区，也不会因为一次大量变更丢事件。
代价是只知道"变了"、不知道"变了什么"，所以靠前后两次 listdir 做差集。
"""

from __future__ import annotations

import os

from PySide6.QtCore import QFileSystemWatcher, QObject, QTimer, Signal

DEBOUNCE_MS = 450


class DirWatcher(QObject):
    """盯一个目录；有新增项时发 changed(新增项名字集合)。"""

    changed = Signal(set)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._watcher = QFileSystemWatcher(self)
        self._watcher.directoryChanged.connect(self._on_directory_changed)
        self._path = ""
        self._names: set[str] = set()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(DEBOUNCE_MS)
        self._timer.timeout.connect(self._fire)

    # ------------------------------------------------------------------
    def watch(self, path: str) -> None:
        """换一个目录盯。同一个目录重复调用只更新基线，不重建监听。"""
        path = os.path.normpath(path) if path else ""
        if path == self._path and path in self._watcher.directories():
            self._names = self._listdir(path)
            return
        self.stop()
        self._path = path
        if not path or not os.path.isdir(path):
            return
        self._names = self._listdir(path)
        self._watcher.addPath(path)

    def stop(self) -> None:
        self._timer.stop()
        directories = self._watcher.directories()
        if directories:
            self._watcher.removePaths(directories)
        self._path = ""
        self._names = set()

    def baseline(self) -> None:
        """把当前内容当成"已知"，之后的差异才算新增。"""
        if self._path:
            self._names = self._listdir(self._path)

    # ------------------------------------------------------------------
    @staticmethod
    def _listdir(path: str) -> set[str]:
        try:
            return set(os.listdir(path))
        except OSError:
            return set()

    def _on_directory_changed(self, _path: str) -> None:
        # 目录被删/重建时监听会掉，重新挂上
        if self._path and self._path not in self._watcher.directories():
            if os.path.isdir(self._path):
                self._watcher.addPath(self._path)
        self._timer.start()

    def _fire(self) -> None:
        if not self._path:
            return
        names = self._listdir(self._path)
        if not names:
            return
        added = names - self._names
        self._names = names
        self.changed.emit(added)
