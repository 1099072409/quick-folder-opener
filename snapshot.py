"""目录快照：记下「某天这个文件夹里有什么」，用来回看变化。

刻意**只存清单**（相对路径 / 大小 / 修改时间），不复制文件内容：
- 一个几万文件的目录，清单也就几 MB；存内容会瞬间吃掉几十 GB。
- 想知道"上周这里有什么、和现在差在哪"，清单就够了。
- 真要还原内容，走已有的「备份与恢复」和「版本历史」，那是另一条路。

所以这个功能叫「时间线」，不叫「还原」。
"""

from __future__ import annotations

import hashlib
import json
import os
import time

import ignore

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "userdata", "snapshots")
MAX_PER_DIR = 60
MAX_ITEMS = 200_000


def _key(path: str) -> str:
    norm = os.path.normcase(os.path.normpath(path))
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()[:12]


def folder(path: str) -> str:
    return os.path.join(DATA_DIR, _key(path))


def scan(path: str) -> dict:
    """扫一遍目录，返回清单记录（不落盘）。"""
    items: dict[str, list] = {}
    total = 0
    try:
        for current, dirs, files in os.walk(path, topdown=True):
            dirs[:] = ignore.prune(dirs)
            for name in files:
                full = os.path.join(current, name)
                rel = os.path.relpath(full, path).replace("\\", "/")
                try:
                    stat = os.stat(full)
                except OSError:
                    continue
                items[rel] = [stat.st_size, int(stat.st_mtime)]
                total += stat.st_size
                if len(items) >= MAX_ITEMS:
                    break
            if len(items) >= MAX_ITEMS:
                break
    except OSError:
        pass
    return {
        "path": os.path.normpath(path),
        "time": time.time(),
        "count": len(items),
        "size": total,
        "items": items,
        "truncated": len(items) >= MAX_ITEMS,
    }


def write(record: dict) -> str:
    """把记录存成 json，返回文件路径。"""
    directory = folder(record["path"])
    os.makedirs(directory, exist_ok=True)
    name = time.strftime("%Y%m%d-%H%M%S", time.localtime(record.get("time", time.time())))
    target = os.path.join(directory, f"{name}.json")
    index = 1
    while os.path.exists(target):
        target = os.path.join(directory, f"{name}-{index}.json")
        index += 1
    try:
        with open(target, "w", encoding="utf-8") as handle:
            json.dump(record, handle, ensure_ascii=False)
    except OSError:
        return ""
    _trim(directory)
    return target


def take(path: str) -> tuple[dict | None, str]:
    """扫 + 存。返回 (记录, 文件路径)。"""
    if not os.path.isdir(path):
        return None, ""
    record = scan(path)
    return record, write(record)


def _trim(directory: str) -> None:
    try:
        names = sorted(
            (name for name in os.listdir(directory) if name.endswith(".json")), reverse=True
        )
    except OSError:
        return
    for name in names[MAX_PER_DIR:]:
        try:
            os.remove(os.path.join(directory, name))
        except OSError:
            pass


def list_snapshots(path: str) -> list[dict]:
    """按时间倒序返回快照摘要（不含 items，省内存）。"""
    directory = folder(path)
    result: list[dict] = []
    try:
        names = sorted(
            (name for name in os.listdir(directory) if name.endswith(".json")), reverse=True
        )
    except OSError:
        return result
    for name in names:
        full = os.path.join(directory, name)
        try:
            with open(full, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        result.append(
            {
                "file": full,
                "time": float(data.get("time", 0)),
                "count": int(data.get("count", 0)),
                "size": int(data.get("size", 0)),
                "truncated": bool(data.get("truncated")),
            }
        )
    return result


def load(file: str) -> dict | None:
    try:
        with open(file, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def delete(file: str) -> bool:
    try:
        os.remove(file)
        return True
    except OSError:
        return False


def diff(base: dict, current: dict) -> dict:
    """对比两份清单：新增 / 消失 / 变化。路径都是相对路径。"""
    old = base.get("items") or {}
    new = current.get("items") or {}
    added = sorted(set(new) - set(old))
    removed = sorted(set(old) - set(new))
    changed = sorted(
        rel
        for rel in set(old) & set(new)
        if list(old[rel])[:2] != list(new[rel])[:2]
    )
    return {"added": added, "removed": removed, "changed": changed}


def time_text(stamp: float) -> str:
    if not stamp:
        return ""
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(stamp))
