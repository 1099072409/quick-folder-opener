"""目录体积趋势：记下每次量到的大小，画成折线。

大小警戒线告诉你「超了」，这里回答「什么时候开始涨的」。
每个目录最多留 200 个点，同一小时内重复记录只更新不追加，避免曲线被刷平。
"""

from __future__ import annotations

import json
import os
import time

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "userdata")
DATA_FILE = os.path.join(DATA_DIR, "size_history.json")

MAX_POINTS = 200
MIN_INTERVAL = 3600  # 同一目录一小时最多记一次


def _load() -> dict:
    try:
        with open(DATA_FILE, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    if isinstance(data, dict):
        data = data.get("series", data)
    return data if isinstance(data, dict) else {}


def _save(data: dict) -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    try:
        with open(DATA_FILE, "w", encoding="utf-8") as handle:
            json.dump({"series": data}, handle, ensure_ascii=False)
    except OSError:
        pass


def key(path: str) -> str:
    return os.path.normcase(os.path.normpath(path))


def record(path: str, size: int, files: int = 0, force: bool = False) -> bool:
    """记一个点。返回是否真的写入（太频繁会跳过）。"""
    if not path or size < 0:
        return False
    data = _load()
    series = data.get(key(path)) or []
    if not isinstance(series, list):
        series = []
    now = time.time()
    if series and not force and now - float(series[-1][0]) < MIN_INTERVAL:
        series[-1] = [now, int(size), int(files)]
        data[key(path)] = series[-MAX_POINTS:]
        _save(data)
        return False
    series.append([now, int(size), int(files)])
    data[key(path)] = series[-MAX_POINTS:]
    _save(data)
    return True


def series(path: str) -> list[tuple[float, int, int]]:
    rows = _load().get(key(path)) or []
    result = []
    for item in rows:
        try:
            result.append((float(item[0]), int(item[1]), int(item[2]) if len(item) > 2 else 0))
        except (TypeError, ValueError, IndexError):
            continue
    result.sort(key=lambda row: row[0])
    return result


def growth(path: str) -> tuple[int, int]:
    """(首个点, 最新点) 的差值，用来一句话说清"涨了多少"。"""
    rows = series(path)
    if len(rows) < 2:
        return 0, 0
    return rows[0][1], rows[-1][1]


def clear(path: str) -> None:
    data = _load()
    data.pop(key(path), None)
    _save(data)
