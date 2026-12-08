"""使用记录：记住你常开的文件夹，用来推荐「组合」。

只记三样东西，存在 `userdata/usage.json`（**不动 state.json**，出问题也不影响窗口配置）：

1. 每个文件夹被打开的次数和最后一次时间；
2. 每次关窗时「同时开着」的文件夹两两共现次数；
3. 派生出来的排序：`score = 次数 / (1 + 天数/14)`，常用的、最近用过的排前面。

推荐两种：
- `suggest(current)`：你现在开着这几个，还有哪些常和它们一起开；
- `auto_group(size)`：从最常用的一个出发，反复挑「和已选最常一起出现」的，凑成一个组合。
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
DATA_DIR = APP_DIR / "userdata"
USAGE_FILE = DATA_DIR / "usage.json"

MAX_FOLDERS = 800          # 超过就丢掉最不常用的，别让文件无限长
MAX_PAIRS = 4000
SESSION_LIMIT = 8          # 一次最多记 8 个文件夹的共现，避免组合爆炸
THROTTLE = 60              # 同一个路径 60 秒内只记一次（翻目录会连续触发）

_last_recorded: dict[str, float] = {}


def _key(path: str) -> str:
    return os.path.normcase(os.path.normpath(path))


def _is_noise(path: str) -> bool:
    """临时目录、演示目录不记：这些不是用户真正在用的文件夹。"""
    lower = path.lower()
    if "qfo_" in lower or "\\appdata\\local\\temp\\" in lower:
        return True
    return lower.startswith(tempfile.gettempdir().lower())


def _load() -> dict:
    try:
        data = json.loads(USAGE_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        data = {}
    if not isinstance(data, dict):
        data = {}
    folders = data.get("folders")
    pairs = data.get("pairs")
    data["folders"] = folders if isinstance(folders, dict) else {}
    data["pairs"] = pairs if isinstance(pairs, dict) else {}
    return data


def _save(data: dict) -> None:
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(DATA_DIR), suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
        os.replace(tmp, USAGE_FILE)
    except OSError:
        pass


def _pair_key(a: str, b: str) -> str:
    left, right = sorted((_key(a), _key(b)))
    return f"{left}\n{right}"


# ------------------------------------------------------------------ 记录
def record(path: str, weight: int = 1) -> None:
    """记一次「打开」。同一路径 60 秒内重复调用只算一次。"""
    if not path or _is_noise(path):
        return
    key = _key(path)
    now = time.time()
    if now - _last_recorded.get(key, 0) < THROTTLE:
        return
    _last_recorded[key] = now

    data = _load()
    entry = data["folders"].get(key) or {"path": path, "count": 0, "last": 0}
    entry["count"] = int(entry.get("count", 0)) + max(1, int(weight))
    entry["last"] = now
    entry["path"] = path
    data["folders"][key] = entry
    if len(data["folders"]) > MAX_FOLDERS:
        _trim(data)
    _save(data)


def record_session(paths: list[str]) -> None:
    """记一次「这些文件夹是同时开着的」，供推荐用。"""
    items = [p for p in paths if p and not _is_noise(p) and os.path.isdir(p)]
    seen: list[str] = []
    for path in items:
        key = _key(path)
        if key not in seen:
            seen.append(key)
        if len(seen) >= SESSION_LIMIT:
            break
    if len(seen) < 2:
        return

    data = _load()
    for index, left in enumerate(seen):
        for right in seen[index + 1:]:
            pair = _pair_key(left, right)
            data["pairs"][pair] = int(data["pairs"].get(pair, 0)) + 1
    if len(data["pairs"]) > MAX_PAIRS:
        _trim(data)
    _save(data)


def _trim(data: dict) -> None:
    folders = data["folders"]
    if len(folders) > MAX_FOLDERS:
        ranked = sorted(folders.items(), key=lambda kv: (kv[1].get("count", 0), kv[1].get("last", 0)))
        for key, _ in ranked[: len(folders) - MAX_FOLDERS]:
            folders.pop(key, None)
    pairs = data["pairs"]
    if len(pairs) > MAX_PAIRS:
        ranked = sorted(pairs.items(), key=lambda kv: kv[1])
        for key, _ in ranked[: len(pairs) - MAX_PAIRS]:
            pairs.pop(key, None)


# ------------------------------------------------------------------ 查询
def score(entry: dict, now: float | None = None) -> float:
    """常用的排前面，但很久没用的会慢慢沉下去。"""
    now = time.time() if now is None else now
    count = float(entry.get("count", 0))
    days = max(0.0, (now - float(entry.get("last", 0))) / 86400)
    return count / (1 + days / 14)


def top(limit: int = 10, existing_only: bool = True) -> list[dict]:
    """按分数排好的常用文件夹：[{path, count, last, score}]。"""
    data = _load()
    rows = []
    for entry in data["folders"].values():
        path = entry.get("path") or ""
        if not path:
            continue
        if existing_only and not os.path.isdir(path):
            continue
        rows.append(
            {
                "path": path,
                "count": int(entry.get("count", 0)),
                "last": float(entry.get("last", 0)),
                "score": score(entry),
            }
        )
    rows.sort(key=lambda row: (row["score"], row["count"]), reverse=True)
    return rows[:limit]


def suggest(current: list[str], limit: int = 4) -> list[dict]:
    """和当前这几个文件夹最常一起出现的。"""
    data = _load()
    pairs = data["pairs"]
    mine = [_key(p) for p in current if p]
    if not mine:
        return []

    scores: dict[str, float] = {}
    for key, entry in data["folders"].items():
        if key in mine:
            continue
        total = 0
        for other in mine:
            total += int(pairs.get(_pair_key(key, other), 0))
        if total:
            scores[key] = total

    rows = []
    for key, total in scores.items():
        entry = data["folders"].get(key) or {}
        path = entry.get("path") or ""
        if not path or not os.path.isdir(path):
            continue
        rows.append(
            {
                "path": path,
                "count": int(entry.get("count", 0)),
                "last": float(entry.get("last", 0)),
                "score": float(total),
            }
        )
    rows.sort(key=lambda row: (row["score"], row["count"]), reverse=True)
    return rows[:limit]


def auto_group(size: int = 4) -> list[dict]:
    """凑一个组合：最常用的打底，之后每步挑「和已选最常一起出现」的那个。"""
    data = _load()
    ranked = top(limit=40)
    if not ranked:
        return []

    chosen = [ranked[0]]
    used = {_key(ranked[0]["path"])}
    while len(chosen) < max(1, size):
        best = None
        best_score = 0
        for row in ranked:
            key = _key(row["path"])
            if key in used:
                continue
            total = sum(
                int(data["pairs"].get(_pair_key(key, _key(item["path"])), 0)) for item in chosen
            )
            if total > best_score:
                best, best_score = row, total
        if best is None:
            break
        chosen.append(dict(best))
        used.add(_key(best["path"]))
    return chosen


def reset() -> None:
    _save({"version": 1, "folders": {}, "pairs": {}})


def summary() -> str:
    data = _load()
    return f"记着 {len(data['folders'])} 个文件夹、{len(data['pairs'])} 组共现"
