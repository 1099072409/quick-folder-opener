"""目录体检：一次扫出那些「平时看不见、出问题才要命」的项。

五类问题：
- 超长路径：Windows 传统 260 字符限制，超过后很多程序打不开
- 空目录：白占层级，清理时容易漏
- 非法字符：`<>:"|?*` 和结尾空格/点，跨平台同步会炸
- 没权限：读到一半报 Access denied，说明有目录读不了
- 重名大小写冲突：`Readme.txt` 与 `readme.txt` 在同一层，拷到大小写敏感系统会冲突

只报告，不动文件。
"""

from __future__ import annotations

import os

import ignore

ILLEGAL = set('<>:"|?*')
MAX_PATH = 260


def check(root: str, max_items: int = 200_000) -> dict:
    """返回 {"long": [...], "empty": [...], "illegal": [...], "denied": [...], "case": [...]}"""
    result = {
        "long": [],
        "empty": [],
        "illegal": [],
        "denied": [],
        "case": [],
    }
    root = os.path.normpath(root)
    scanned = 0

    for current, dirs, files in os.walk(root, topdown=True, onerror=lambda err: result["denied"].append(str(getattr(err, "filename", "")))):
        dirs[:] = ignore.prune(dirs)
        scanned += 1
        if scanned > max_items:
            break

        if not dirs and not files and os.path.normcase(current) != os.path.normcase(root):
            result["empty"].append(current)

        seen: dict[str, str] = {}
        for name in dirs + files:
            full = os.path.join(current, name)
            if len(full) > MAX_PATH:
                result["long"].append(full)
            stem = name[:-4] if name.lower().endswith(".lnk") else name
            if any(char in ILLEGAL for char in stem) or name.endswith((" ", ".")):
                result["illegal"].append(full)
            lowered = name.lower()
            other = seen.get(lowered)
            if other is not None and other != name:
                result["case"].append(f"{other}  ⇄  {name}　（{current}）")
            else:
                seen[lowered] = name

    for key in result:
        result[key] = result[key][:2000]
    return result


def total(result: dict) -> int:
    return sum(len(items) for items in result.values())


LABELS = {
    "long": "超长路径（>260 字符）",
    "empty": "空目录",
    "illegal": "名字里有非法字符",
    "denied": "没权限读的目录",
    "case": "只差大小写的同名项",
}
