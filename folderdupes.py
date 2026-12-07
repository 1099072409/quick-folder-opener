"""重复文件夹检测：找出「整个目录一模一样」的两份。

和「查找重复文件」不同：那个以文件为单位，这个以目录为单位。
典型场景是备份目录和原目录并存（`D:\\项目` 与 `E:\\备份\\项目`），
逐文件删很危险，整目录判断反而更安全。

两步走，先便宜后贵：
1. 按「直属文件数 + 直属总大小」分组，孤立的直接出局；
2. 候选组才算内容指纹（`fingerprint.folder_fingerprint`），按指纹再分一次。
"""

from __future__ import annotations

import os

from PySide6.QtCore import QThread, Signal

import fingerprint
import ignore

MAX_DIRS = 20000


class _Scan(QThread):
    progress = Signal(str)
    done = Signal(list, bool)  # (分组结果, 是否被上限截断)

    def __init__(self, root: str, parent=None) -> None:
        super().__init__(parent)
        self.root = root
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def run(self) -> None:  # noqa: D102
        buckets: dict[tuple[int, int], list[str]] = {}
        seen = 0
        truncated = False
        for current, dirs, files in os.walk(self.root, topdown=True):
            if self._stop:
                return
            dirs[:] = ignore.prune(dirs)
            if os.path.normcase(current) == os.path.normcase(self.root):
                continue
            seen += 1
            if seen > MAX_DIRS:
                truncated = True
                break
            if not files:
                continue
            size = 0
            for name in files:
                try:
                    size += os.stat(os.path.join(current, name)).st_size
                except OSError:
                    continue
            buckets.setdefault((len(files), size), []).append(current)
            if seen % 200 == 0:
                self.progress.emit(f"已扫描 {seen} 个目录…")

        candidates = [paths for paths in buckets.values() if len(paths) > 1]
        groups: list[list[dict]] = []
        index = 0
        for paths in candidates:
            if self._stop:
                return
            index += 1
            self.progress.emit(f"正在比对第 {index}/{len(candidates)} 组…")
            by_hash: dict[str, list[dict]] = {}
            for path in paths:
                info = fingerprint.folder_fingerprint(path)
                by_hash.setdefault(info["hash"], []).append(info)
            for same in by_hash.values():
                if len(same) > 1:
                    groups.append(same)
        groups = _drop_nested(groups)
        groups.sort(key=lambda group: (-group[0]["size"], group[0]["path"].lower()))
        self.done.emit(groups, truncated)


def _drop_nested(groups: list[list[dict]]) -> list[list[dict]]:
    """父目录已经整组重复了，它下面的子目录就不用再报一遍。

    不这么处理的话，A 和 B 一样、A/sub 和 B/sub 也一样，结果里会多出一堆
    看得人眼花的"子目录重复"，删起来还容易删重。
    """
    kept: list[list[dict]] = []
    covered: list[str] = []
    for group in sorted(groups, key=lambda item: len(item[0]["path"])):
        paths = [os.path.normcase(item["path"]) for item in group]
        if covered and all(
            any(path.startswith(base + os.sep) for base in covered) for path in paths
        ):
            continue
        kept.append(group)
        covered.extend(paths)
    return kept


def find_duplicate_folders(root: str) -> tuple[list[list[dict]], bool]:
    """同步版本，给测试和命令行用。"""
    scanner = _Scan(root)
    result: list[list[dict]] = []
    truncated = False

    def on_done(groups, cut) -> None:
        nonlocal result, truncated
        result = groups
        truncated = cut

    scanner.done.connect(on_done)
    scanner.run()
    return result, truncated
