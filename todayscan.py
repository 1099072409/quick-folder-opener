"""今日变更汇总：这几个目录今天到底动了什么。

实时监控只管"你正看着的那一张卡"，这个管"所有开着的目录，今天有什么变化"。

两种精度：
- 有今天的快照基线 → 能分清 新增 / 修改 / 删除；
- 没有基线 → 只能列出"今天动过的文件"（按修改时间），但不会瞎猜。
"""

from __future__ import annotations

import os
import time

import ignore
import snapshot

MAX_ITEMS = 200_000


def today_start() -> float:
    now = time.localtime()
    return time.mktime((now.tm_year, now.tm_mon, now.tm_mday, 0, 0, 0, 0, 0, -1))


def _walk_recent(root: str, since: float) -> list[dict]:
    rows: list[dict] = []
    try:
        for current, dirs, files in os.walk(root, topdown=True):
            dirs[:] = ignore.prune(dirs)
            for name in files:
                full = os.path.join(current, name)
                try:
                    stat = os.stat(full)
                except OSError:
                    continue
                if stat.st_mtime >= since:
                    rows.append(
                        {"path": full, "kind": "动过", "mtime": stat.st_mtime, "size": stat.st_size}
                    )
                if len(rows) >= MAX_ITEMS:
                    return rows
    except OSError:
        pass
    return rows


def _baseline(root: str, since: float) -> dict | None:
    """找 since 之前最近的一份快照当基线。"""
    for record in snapshot.list_snapshots(root):
        if record["time"] < since:
            return snapshot.load(record["file"])
    return None


def scan(roots: list[str], since: float | None = None) -> tuple[list[dict], bool]:
    """返回 (变更列表, 是否有目录用了快照基线)。"""
    since = today_start() if since is None else since
    rows: list[dict] = []
    used_baseline = False
    seen: set[str] = set()

    for root in roots:
        if not os.path.isdir(root):
            continue
        norm = os.path.normcase(os.path.normpath(root))
        if norm in seen:
            continue
        seen.add(norm)

        base = _baseline(root, since)
        if base is None:
            rows.extend(_walk_recent(root, since))
            continue

        used_baseline = True
        current = snapshot.scan(root)
        result = snapshot.diff(base, current)
        items = current.get("items") or {}
        for rel in result["added"]:
            info = items.get(rel) or [0, 0]
            rows.append(
                {
                    "path": os.path.join(root, *rel.split("/")),
                    "kind": "新增",
                    "mtime": float(info[1]),
                    "size": int(info[0]),
                }
            )
        for rel in result["changed"]:
            info = items.get(rel) or [0, 0]
            rows.append(
                {
                    "path": os.path.join(root, *rel.split("/")),
                    "kind": "修改",
                    "mtime": float(info[1]),
                    "size": int(info[0]),
                }
            )
        for rel in result["removed"]:
            rows.append(
                {
                    "path": os.path.join(root, *rel.split("/")),
                    "kind": "删除",
                    "mtime": 0.0,
                    "size": 0,
                }
            )

    order = {"新增": 0, "修改": 1, "删除": 2, "动过": 3}
    rows.sort(key=lambda row: (order.get(row["kind"], 9), -row["mtime"]))
    return rows, used_baseline
