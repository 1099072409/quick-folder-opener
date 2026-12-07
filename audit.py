"""操作审计：把每次移动/复制/删除/重命名记一笔，事后能查"文件到底去哪了"。

存成 JSONL（一行一条），方便追加、也方便直接 grep。文件在
`userdata/audit.jsonl`，超过 5MB 自动轮转成 `audit.1.jsonl`。

设计取舍：只记**动作 + 对象**，不记文件内容；不做数据库，因为这点量
（一天几百条）用 JSONL 更省心，坏了也只坏一行。
"""

from __future__ import annotations

import csv
import json
import os
import time

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(APP_DIR, "userdata")
LOG_FILE = os.path.join(DATA_DIR, "audit.jsonl")
ROTATE_BYTES = 5 * 1024 * 1024
MAX_KEEP = 20000

ACTIONS = ("复制", "移动", "删除", "重命名", "新建", "覆盖", "整理", "解压", "批量处理")


def record(action: str, items: list[str] | None = None, detail: str = "", target: str = "") -> None:
    """记一条。items 是被操作的对象（路径）。任何异常都不该影响主流程。"""
    items = [str(p) for p in (items or []) if p]
    if not action:
        return
    entry = {
        "t": time.time(),
        "action": action,
        "n": len(items),
        "items": items[:50],  # 单条最多留 50 个，防止一次几千项把日志撑爆
        "target": target,
        "detail": detail[:300],
    }
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        _rotate_if_needed()
        with open(LOG_FILE, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _rotate_if_needed() -> None:
    try:
        if os.path.getsize(LOG_FILE) < ROTATE_BYTES:
            return
    except OSError:
        return
    backup = os.path.join(DATA_DIR, "audit.1.jsonl")
    try:
        os.replace(LOG_FILE, backup)
    except OSError:
        pass


def load(limit: int = 1000, action: str = "") -> list[dict]:
    """读最近 limit 条（新的在前）。"""
    rows: list[dict] = []
    if not os.path.isfile(LOG_FILE):
        return rows
    try:
        with open(LOG_FILE, "r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if action and entry.get("action") != action:
                    continue
                rows.append(entry)
    except OSError:
        return rows
    rows.reverse()
    return rows[:limit]


def export_csv(path: str, rows: list[dict] | None = None) -> bool:
    rows = load(MAX_KEEP) if rows is None else rows
    try:
        with open(path, "w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["时间", "操作", "数量", "对象", "目标目录", "说明"])
            for entry in rows:
                writer.writerow(
                    [
                        time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(entry.get("t", 0))),
                        entry.get("action", ""),
                        entry.get("n", 0),
                        " | ".join(entry.get("items", [])),
                        entry.get("target", ""),
                        entry.get("detail", ""),
                    ]
                )
        return True
    except OSError:
        return False


def clear() -> bool:
    for name in (LOG_FILE, os.path.join(DATA_DIR, "audit.1.jsonl")):
        try:
            os.remove(name)
        except OSError:
            pass
    return True
