"""路径别名：`d` 就是桌面，`dl` 就是下载。

地址栏敲完整路径太累，敲别名两三个字母就到。别名支持接子路径：
`dl/2026` = 下载目录下的 2026。

默认别名用 Qt 的标准位置取（中文系统下桌面叫「桌面」也能对上），
自己加的存 `userdata/aliases.json`。
"""

from __future__ import annotations

import json
import os

from PySide6.QtCore import QStandardPaths

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "userdata")
DATA_FILE = os.path.join(DATA_DIR, "aliases.json")


def _std(kind) -> str:
    return QStandardPaths.writableLocation(kind) or ""


def defaults() -> dict[str, str]:
    loc = QStandardPaths.StandardLocation
    candidates = {
        "d": _std(loc.DesktopLocation),
        "dl": _std(loc.DownloadLocation),
        "doc": _std(loc.DocumentsLocation),
        "pic": _std(loc.PicturesLocation),
        "vid": _std(loc.MoviesLocation),
        "mus": _std(loc.MusicLocation),
        "tmp": _std(loc.TempLocation),
        "home": os.path.expanduser("~"),
    }
    return {key: value for key, value in candidates.items() if value and os.path.isdir(value)}


def _load_custom() -> dict[str, str]:
    try:
        with open(DATA_FILE, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    if isinstance(data, dict):
        data = data.get("aliases", data)
    if not isinstance(data, dict):
        return {}
    return {
        str(key).strip().lower(): str(value).strip()
        for key, value in data.items()
        if str(key).strip() and str(value).strip()
    }


def save_custom(mapping: dict[str, str]) -> bool:
    os.makedirs(DATA_DIR, exist_ok=True)
    cleaned = {
        str(key).strip().lower(): os.path.normpath(str(value).strip())
        for key, value in mapping.items()
        if str(key).strip() and str(value).strip()
    }
    try:
        with open(DATA_FILE, "w", encoding="utf-8") as handle:
            json.dump({"aliases": cleaned}, handle, ensure_ascii=False, indent=2)
    except OSError:
        return False
    return True


def aliases() -> dict[str, str]:
    """自定义覆盖默认（同名以自定义为准）。"""
    merged = defaults()
    merged.update(_load_custom())
    return merged


def custom_aliases() -> dict[str, str]:
    return _load_custom()


def resolve(text: str) -> str | None:
    """把 `dl` 或 `dl/2026` 解成真实目录；解不出来返回 None。"""
    raw = (text or "").strip().strip('"')
    if not raw or os.path.isabs(raw):
        return None
    head, _, rest = raw.replace("\\", "/").partition("/")
    target = aliases().get(head.lower())
    if not target:
        return None
    if rest:
        target = os.path.join(target, *rest.split("/"))
    target = os.path.normpath(target)
    return target if os.path.isdir(target) else None


def add(alias: str, path: str) -> bool:
    alias = (alias or "").strip().lower()
    if not alias or not os.path.isdir(path):
        return False
    custom = _load_custom()
    custom[alias] = os.path.normpath(path)
    return save_custom(custom)


def remove(alias: str) -> bool:
    custom = _load_custom()
    custom.pop((alias or "").strip().lower(), None)
    return save_custom(custom)
