"""文件夹模板：一键把目录骨架建出来。

建项目目录时手点的永远是那几层（01_需求 / 02_素材 / 03_产出），
每次重来一遍既慢又容易建歪。这里把骨架存成模板，选一下就在当前目录建好。

模板里的 `{YYYY}` / `{MM}` / `{MMM}` 会按当天日期替换，方便做年月归档。
"""

from __future__ import annotations

import json
import os
import time

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "userdata")
DATA_FILE = os.path.join(DATA_DIR, "folder_templates.json")

BUILTIN: list[dict] = [
    {
        "name": "项目骨架",
        "dirs": ["01_需求", "02_素材", "03_产出", "04_归档", "99_临时"],
    },
    {
        "name": "年月归档",
        "dirs": ["{YYYY}", "{YYYY}/{MM}", "{YYYY}/{MM}/原始", "{YYYY}/{MM}/成品"],
    },
    {
        "name": "素材整理",
        "dirs": ["图片/原图", "图片/成品", "视频", "文档", "参考"],
    },
    {
        "name": "代码小项目",
        "dirs": ["src", "docs", "tests", "assets", "build"],
    },
]


def _load_custom() -> list[dict]:
    try:
        with open(DATA_FILE, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return []
    if isinstance(data, dict):
        data = data.get("templates", [])
    if not isinstance(data, list):
        return []
    result = []
    for item in data:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).strip()
        dirs = item.get("dirs")
        if not name or not isinstance(dirs, list):
            continue
        cleaned = [str(entry).strip() for entry in dirs if str(entry).strip()]
        if cleaned:
            result.append({"name": name, "dirs": cleaned, "custom": True})
    return result


def save_custom(templates: list[dict]) -> bool:
    os.makedirs(DATA_DIR, exist_ok=True)
    payload = [
        {"name": item["name"], "dirs": item["dirs"]}
        for item in templates
        if item.get("custom")
    ]
    try:
        with open(DATA_FILE, "w", encoding="utf-8") as handle:
            json.dump({"templates": payload}, handle, ensure_ascii=False, indent=2)
    except OSError:
        return False
    return True


def templates() -> list[dict]:
    """内置在前、自定义在后。"""
    return [dict(item, custom=False) for item in BUILTIN] + _load_custom()


def find(name: str) -> dict | None:
    for item in templates():
        if item["name"] == name:
            return item
    return None


def expand(entry: str, now: time.struct_time | None = None) -> str:
    """替换日期变量。`{MMM}` 是英文月份缩写，方便排序。"""
    now = now or time.localtime()
    return (
        str(entry)
        .replace("{YYYY}", time.strftime("%Y", now))
        .replace("{MMM}", time.strftime("%b", now))
        .replace("{MM}", time.strftime("%m", now))
        .replace("{DD}", time.strftime("%d", now))
    )


def plan(root: str, template: dict) -> list[str]:
    """要创建的绝对路径列表（已存在的排除，父目录自动补齐）。"""
    todo: list[str] = []
    for entry in template.get("dirs") or []:
        target = os.path.join(root, *expand(entry).replace("\\", "/").split("/"))
        target = os.path.normpath(target)
        if not os.path.isdir(target) and target not in todo:
            todo.append(target)
    return todo


def create(root: str, template: dict) -> list[str]:
    """真正建目录，返回创建成功的路径。"""
    created: list[str] = []
    for path in plan(root, template):
        try:
            os.makedirs(path, exist_ok=True)
        except OSError:
            continue
        created.append(path)
    return created


def add_template(name: str, dirs: list[str]) -> bool:
    name = (name or "").strip()
    cleaned = [str(entry).strip() for entry in dirs if str(entry).strip()]
    if not name or not cleaned:
        return False
    custom = [item for item in _load_custom() if item["name"] != name]
    custom.append({"name": name, "dirs": cleaned, "custom": True})
    return save_custom(custom)


def remove_template(name: str) -> bool:
    custom = [item for item in _load_custom() if item["name"] != name]
    return save_custom(custom)
