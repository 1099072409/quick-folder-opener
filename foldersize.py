"""文件夹大小：后台算、结果缓存，界面只读缓存。

为什么要单独一个模块：递归统计一个目录可能要几秒，必须在后台线程做；
但 `QTableView` 会反复问同一个单元格的显示内容，所以必须缓存，
而且不能让同一目录排两次队。

缓存以「目录 + 修改时间」为键：目录内容一变，mtime 就变，自动失效。
落盘到 `userdata/folder_sizes.json`，重启后不用重算。
"""

from __future__ import annotations

import json
import os
import queue
import threading
import time

from PySide6.QtCore import QObject, QThread, Signal

import ignore

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "userdata")
CACHE_FILE = os.path.join(DATA_DIR, "folder_sizes.json")

# 同一个目录在这个时间内不重复 stat（data() 会被高频调用）
_CHECK_TTL = 2.0
# 缓存最多留这么多条，超了按最后访问时间丢一半
_MAX_ENTRIES = 4000


class _Worker(QThread):
    done = Signal(str, int, int)  # 路径, 字节数, 文件数

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._queue: queue.Queue = queue.Queue()
        self._stopped = False

    def submit(self, path: str) -> None:
        self._queue.put(path)

    def stop(self) -> None:
        self._stopped = True
        self._queue.put(None)

    def run(self) -> None:  # noqa: D102
        while not self._stopped:
            try:
                path = self._queue.get(timeout=0.4)
            except queue.Empty:
                continue
            if path is None:
                break
            size, count = ignore.scan(path)
            if not self._stopped:
                self.done.emit(path, size, count)


class FolderSizeCache(QObject):
    """线程安全用法：主线程 lookup()，工作线程算完发 ready。"""

    ready = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._cache: dict[str, dict] = {}
        self._pending: set[str] = set()
        self._checked: dict[str, float] = {}
        self._dirty = 0
        self._worker: _Worker | None = None
        self._lock = threading.Lock()
        self.load()

    # ---------------------------------------------------------------- 持久化
    def load(self) -> None:
        try:
            with open(CACHE_FILE, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            return
        if isinstance(data, dict):
            self._cache = {
                str(key): value
                for key, value in data.items()
                if isinstance(value, dict) and "size" in value and "count" in value
            }

    def save(self) -> None:
        if not self._dirty:
            return
        os.makedirs(DATA_DIR, exist_ok=True)
        with self._lock:
            if len(self._cache) > _MAX_ENTRIES:
                ordered = sorted(
                    self._cache.items(),
                    key=lambda item: item[1].get("used", 0),
                    reverse=True,
                )
                self._cache = dict(ordered[:_MAX_ENTRIES // 2])
            payload = self._cache
        try:
            with open(CACHE_FILE, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False)
        except OSError:
            pass
        self._dirty = 0

    # ---------------------------------------------------------------- 查询
    def lookup(self, path: str) -> tuple[int, int] | None:
        """命中返回 (字节数, 文件数)；没命中就排进队列，返回 None。"""
        now = time.time()
        record = self._cache.get(path)
        last = self._checked.get(path, 0.0)
        if record is not None and now - last < _CHECK_TTL:
            record["used"] = now
            return int(record["size"]), int(record["count"])

        self._checked[path] = now
        try:
            mtime = os.stat(path).st_mtime
        except OSError:
            return None

        if record is not None and abs(float(record.get("mtime", 0)) - mtime) < 1.0:
            record["used"] = now
            return int(record["size"]), int(record["count"])

        if path in self._pending:
            return None
        self._pending.add(path)
        self._ensure_worker()
        self._worker.submit(path)
        return None

    def invalidate(self, path: str | None = None) -> None:
        with self._lock:
            if path is None:
                self._cache.clear()
                self._checked.clear()
            else:
                self._cache.pop(path, None)
                self._checked.pop(path, None)
        self._dirty += 1

    # ---------------------------------------------------------------- 线程
    def _ensure_worker(self) -> None:
        if self._worker is None:
            self._worker = _Worker(self)
            self._worker.done.connect(self._on_done)
            self._worker.start()

    def _on_done(self, path: str, size: int, count: int) -> None:
        self._pending.discard(path)
        try:
            mtime = os.stat(path).st_mtime
        except OSError:
            mtime = 0.0
        with self._lock:
            self._cache[path] = {
                "size": size,
                "count": count,
                "mtime": mtime,
                "used": time.time(),
            }
        self._dirty += 1
        if self._dirty >= 20:
            self.save()
        self.ready.emit(path)

    def stop(self) -> None:
        self.save()
        if self._worker is not None:
            self._worker.stop()
            self._worker.wait(1500)
            self._worker = None


_CACHE: FolderSizeCache | None = None


def get_cache() -> FolderSizeCache:
    """模块级单例：卡片、搜索、快照共用一份缓存。"""
    global _CACHE
    if _CACHE is None:
        _CACHE = FolderSizeCache()
    return _CACHE
