"""忽略规则：哪些目录不值得算、不该搜、不必比。

为什么需要：`.git`、`node_modules`、`$RECYCLE.BIN` 这类目录动辄几万个文件，
算大小能把界面卡住，搜索结果里全是噪音，目录对比里也永远"不一样"。
统一在这里判，大小统计 / 递归搜索 / 目录对比共用一份规则。

规则只匹配**目录名**（不区分大小写），不做通配——够用且不会误伤。
"""

from __future__ import annotations

import json
import os

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "userdata")
DATA_FILE = os.path.join(DATA_DIR, "ignore_rules.json")

BUILTIN: list[str] = [
    ".git",
    ".svn",
    ".hg",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    ".idea",
    ".vs",
    ".gradle",
    ".cache",
    "System Volume Information",
    "$RECYCLE.BIN",
    "Windows",
    "Windows.old",
    "$WinREAgent",
    "AppData",
]

# 这些是「系统/程序目录」，默认忽略但不建议用户手动打开统计
DEFAULT_ON = set(BUILTIN)


def _load_custom() -> list[str]:
    try:
        with open(DATA_FILE, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return []
    if isinstance(data, dict):
        data = data.get("rules", [])
    if not isinstance(data, list):
        return []
    return [str(item).strip() for item in data if str(item).strip()]


def save_custom(rules: list[str]) -> bool:
    """只存用户自己加的；内置规则写死在代码里，升级时能跟着更新。"""
    os.makedirs(DATA_DIR, exist_ok=True)
    cleaned = sorted({rule.strip() for rule in rules if rule.strip()})
    try:
        with open(DATA_FILE, "w", encoding="utf-8") as handle:
            json.dump({"rules": cleaned}, handle, ensure_ascii=False, indent=2)
    except OSError:
        return False
    _reload()
    return True


_custom: list[str] = []
_lower: set[str] = set()


def _reload() -> None:
    global _custom, _lower
    _custom = _load_custom()
    _lower = {name.lower() for name in BUILTIN} | {name.lower() for name in _custom}


_reload()


def rules() -> list[str]:
    """内置 + 自定义，给设置界面用。"""
    return list(BUILTIN) + list(_custom)


def custom_rules() -> list[str]:
    return list(_custom)


def is_ignored_name(name: str) -> bool:
    return bool(name) and name.lower() in _lower


def is_ignored(path: str) -> bool:
    """只看最后一级目录名；文件不判（规则只针对目录）。"""
    name = os.path.basename(str(path).rstrip("\\/"))
    return is_ignored_name(name)


def prune(dirs: list[str]) -> list[str]:
    """os.walk 的 dirs 原地过滤用：返回不忽略的子目录名。"""
    return [name for name in dirs if not is_ignored_name(name)]


def scan(path: str, max_entries: int = 2_000_000) -> tuple[int, int]:
    """统计目录总大小与文件数（遵守忽略规则）。

    返回 (字节数, 文件数)。读不了的项直接跳过，不抛异常。
    """
    total = 0
    count = 0
    try:
        for current, dirs, files in os.walk(path, topdown=True):
            dirs[:] = prune(dirs)
            for name in files:
                count += 1
                if count > max_entries:
                    return total, count
                try:
                    total += os.stat(os.path.join(current, name)).st_size
                except OSError:
                    continue
    except OSError:
        pass
    return total, count
