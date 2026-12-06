"""本地版本历史：覆盖前留一份，可回滚。

只保留最近 N 份、总量超限时按时间淘汰。用于目录同步这种「会覆盖目标文件」的场景。
"""

from __future__ import annotations

import hashlib
import os
import shutil
import time

from store import DATA_DIR

VERSIONS_DIR = DATA_DIR / "versions"
MAX_VERSIONS = 500
MAX_BYTES = 512 * 1024 * 1024  # 512MB


def _folder_for(path: str) -> str:
    key = hashlib.md5(os.path.dirname(os.path.abspath(path)).encode("utf-8")).hexdigest()[:10]
    folder = os.path.join(VERSIONS_DIR, key)
    os.makedirs(folder, exist_ok=True)
    return folder


def snapshot(path: str) -> str:
    """给文件存一份快照，返回快照路径；目录或不存在则返回空。"""
    if not os.path.isfile(path):
        return ""
    try:
        folder = _folder_for(path)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        target = os.path.join(folder, f"{os.path.basename(path)}.{stamp}.bak")
        shutil.copy2(path, target)
        _prune()
        return target
    except OSError:
        return ""


def versions_of(path: str) -> list[tuple[str, float, int]]:
    """[(快照路径, 时间戳, 大小)]，按时间倒序。"""
    if not os.path.isfile(path):
        return []
    folder = _folder_for(path)
    prefix = os.path.basename(path) + "."
    items = []
    try:
        for name in os.listdir(folder):
            if not (name.startswith(prefix) and name.endswith(".bak")):
                continue
            full = os.path.join(folder, name)
            try:
                stat = os.stat(full)
            except OSError:
                continue
            items.append((full, stat.st_mtime, stat.st_size))
    except OSError:
        return []
    items.sort(key=lambda item: item[1], reverse=True)
    return items


def restore(snapshot_path: str, target: str) -> bool:
    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copy2(snapshot_path, target)
        return True
    except OSError:
        return False


def _prune() -> None:
    entries = []
    total = 0
    for root, _dirs, files in os.walk(VERSIONS_DIR):
        for name in files:
            if not name.endswith(".bak"):
                continue
            full = os.path.join(root, name)
            try:
                stat = os.stat(full)
            except OSError:
                continue
            entries.append((stat.st_mtime, stat.st_size, full))
            total += stat.st_size
    if len(entries) <= MAX_VERSIONS and total <= MAX_BYTES:
        return
    entries.sort()
    for _mtime, size, full in entries:
        if len(entries) <= MAX_VERSIONS and total <= MAX_BYTES:
            break
        try:
            os.remove(full)
            total -= size
            entries.remove((_mtime, size, full))
        except (OSError, ValueError):
            continue
