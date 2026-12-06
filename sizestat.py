"""文件夹占用统计：后台递归算总大小与文件数，带时间上限。"""

from __future__ import annotations

import os
import time

from PySide6.QtCore import QThread, Signal


class SizeWorker(QThread):
    # 用 object 而不是 int：超过 2GB 的目录会超出 32 位 int 的 Signal 限制
    done = Signal(object, object, bool)  # (文件数, 字节数, 是否超时截断)

    def __init__(self, path: str, budget: float = 8.0, parent=None) -> None:
        super().__init__(parent)
        self.path = path
        self.budget = budget
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def run(self) -> None:  # noqa: D102
        files = 0
        total = 0
        truncated = False
        started = time.time()
        stack = [self.path]
        try:
            while stack:
                if self._stop:
                    return
                if time.time() - started > self.budget:
                    truncated = True
                    break
                current = stack.pop()
                try:
                    with os.scandir(current) as entries:
                        for entry in entries:
                            if self._stop:
                                return
                            try:
                                if entry.is_dir(follow_symlinks=False):
                                    stack.append(entry.path)
                                elif entry.is_file(follow_symlinks=False):
                                    files += 1
                                    total += entry.stat(follow_symlinks=False).st_size
                            except OSError:
                                continue
                            if time.time() - started > self.budget:
                                truncated = True
                                break
                except OSError:
                    continue
                if truncated:
                    break
        finally:
            if not self._stop:
                self.done.emit(files, total, truncated)


def human_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"
