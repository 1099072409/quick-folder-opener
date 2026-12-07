"""文件操作：新建、重命名、回收站删除、复制/移动与信息汇总。

设计原则：
- 删除只进回收站，绝不提供永久删除；
- 粘贴遇到同名目标时自动改名，不静默覆盖；
- 路径操作失败返回中文错误，由界面统一提示。
"""

from __future__ import annotations

import os
import re
import shutil
from datetime import datetime
from pathlib import Path

from send2trash import send2trash

_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def format_size(size: int | float | None) -> str:
    if size is None:
        return "—"
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


def validate_name(name: str) -> str | None:
    name = name.strip()
    if not name:
        return "名称不能为空"
    if name in (".", ".."):
        return "这个名称不能用"
    if _ILLEGAL.search(name):
        return '名称不能包含 < > : " / \\ | ? *'
    stem = name.split(".")[0].upper()
    if stem in _RESERVED:
        return f"「{stem}」是 Windows 保留名称"
    if name.endswith((" ", ".")):
        return "名称不能以空格或句点结尾"
    return None


def new_folder(parent: str) -> str:
    target = Path(parent)
    candidate = target / "新建文件夹"
    index = 1
    while candidate.exists():
        candidate = target / f"新建文件夹 ({index})"
        index += 1
    candidate.mkdir()
    return str(candidate)


def new_file(parent: str, name: str = "新建文本文档.txt") -> str:
    """建一个空文件，重名自动加序号。"""
    base, ext = os.path.splitext(name)
    candidate = os.path.join(parent, name)
    index = 1
    while os.path.exists(candidate):
        candidate = os.path.join(parent, f"{base} ({index}){ext}")
        index += 1
    with open(candidate, "w", encoding="utf-8"):
        pass
    return candidate


def rename_item(path: str, new_name: str) -> str:
    error = validate_name(new_name)
    if error:
        raise ValueError(error)
    source = Path(path)
    destination = source.parent / new_name.strip()
    if destination.exists() and os.path.normcase(str(destination)) != os.path.normcase(str(source)):
        raise FileExistsError("同名项目已存在")
    os.rename(source, destination)
    return str(destination)


def move_to_trash(paths: list[str]) -> None:
    valid = [p for p in paths if p and os.path.exists(p)]
    if not valid:
        raise FileNotFoundError("选中的项目已经不存在了")
    # send2trash 的 Windows legacy 实现会拼 \\?\ 前缀，必须先转成反斜杠，
    # 否则 get_short_path_name 会在正斜杠路径上抛 FileNotFoundError
    if os.name == "nt":
        valid = [os.path.normpath(p) for p in valid]
    send2trash(valid)


def unique_destination(directory: str, source: str) -> str:
    target = Path(directory)
    name = Path(source).name
    stem, suffix = os.path.splitext(name)
    candidate = target / name
    index = 1
    while candidate.exists():
        candidate = target / f"{stem} ({index}){suffix}"
        index += 1
    return str(candidate)


def _remove_partial(path: str) -> None:
    """清理复制/移动失败留下的半成品（目标路径一定是本次新建的）。"""
    try:
        if path and os.path.isdir(path):
            shutil.rmtree(path, ignore_errors=True)
        elif path and os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


def _is_inside(child: str, parent: str) -> bool:
    child_abs = os.path.normcase(os.path.abspath(child))
    parent_abs = os.path.normcase(os.path.abspath(parent))
    return child_abs == parent_abs or child_abs.startswith(parent_abs + os.sep)


class TransferCancelled(Exception):
    """用户取消了复制/移动。"""


CONFLICT_POLICIES = (
    ("rename", "自动改名（保留两者）"),
    ("overwrite", "覆盖目标"),
    ("skip", "跳过同名项"),
    ("ask", "每次询问"),
)


def _remove_target(path: str) -> None:
    """覆盖前清掉目标。目录要整棵删，否则 shutil.move 会搬进目录里面。"""
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path, ignore_errors=False)
    elif os.path.exists(path):
        os.remove(path)


def find_conflicts(paths: list[str], directory: str) -> list[str]:
    """返回会和目标目录重名的项目名（给"每次询问"提前弹窗用）。"""
    names: list[str] = []
    for source in paths or []:
        if not source or not os.path.exists(source):
            continue
        name = os.path.basename(source)
        plain = os.path.join(directory, name)
        if os.path.normcase(plain) == os.path.normcase(source):
            continue
        if os.path.exists(plain):
            names.append(name)
    return names


def paste_paths(
    paths: list[str],
    directory: str,
    cut: bool = False,
    should_cancel=None,
    on_item=None,
    conflict: str = "rename",
) -> dict:
    """把剪贴板里的项目复制/移动到目标目录，返回计数与旧→新映射。

    conflict 决定同名时怎么办：
      rename（默认）→ 自动加 (1)(2) 保留两者
      overwrite     → 先删目标再写
      skip          → 这一项直接跳过
    """
    result = {
        "copied": 0,
        "moved": 0,
        "skipped": 0,
        "overwritten": 0,
        "errors": [],
        "mapping": {},
        "cancelled": False,
    }
    if conflict not in ("rename", "overwrite", "skip"):
        conflict = "rename"

    def cancelled() -> bool:
        return bool(should_cancel and should_cancel())

    def copy_file(src, dst, *, follow_symlinks=True):
        if cancelled():
            raise TransferCancelled()
        return shutil.copy2(src, dst, follow_symlinks=follow_symlinks)

    for index, source in enumerate(paths):
        if on_item:
            try:
                on_item(index, len(paths))
            except Exception:  # noqa: BLE001
                pass
        if cancelled():
            result["cancelled"] = True
            break
        if not os.path.exists(source):
            result["errors"].append(f"找不到：{source}")
            continue
        source_parent = os.path.normcase(os.path.dirname(source))
        target_parent = os.path.normcase(directory)
        if cut and source_parent == target_parent:
            continue
        if os.path.isdir(source) and _is_inside(directory, source):
            result["errors"].append(f"{os.path.basename(source)}：不能放进它自己或它的子目录")
            continue

        plain = os.path.join(directory, os.path.basename(source))
        overwrite = False
        if os.path.normcase(plain) == os.path.normcase(source):
            # 源和目标就是同一个东西，任何策略都不该动手
            continue
        if not os.path.exists(plain):
            destination = plain
        elif conflict == "skip":
            result["skipped"] += 1
            continue
        elif conflict == "overwrite":
            destination = plain
            overwrite = True
        else:
            destination = unique_destination(directory, source)

        try:
            if overwrite:
                if cancelled():
                    raise TransferCancelled()
                _remove_target(plain)
            if cut:
                if cancelled():
                    raise TransferCancelled()
                shutil.move(source, destination)
                result["moved"] += 1
            elif os.path.isdir(source):
                shutil.copytree(source, destination, copy_function=copy_file)
                result["copied"] += 1
            else:
                copy_file(source, destination)
                result["copied"] += 1
            if overwrite:
                result["overwritten"] += 1
            result["mapping"][source] = destination
        except TransferCancelled:
            result["cancelled"] = True
            if not overwrite:
                _remove_partial(destination)
            break
        except Exception as exc:
            if not overwrite:
                _remove_partial(destination)
            result["errors"].append(f"{os.path.basename(source)}：{exc}")
    return result


def selected_summary(paths: list[str]) -> tuple[int, int]:
    """返回 (选中数, 选中文件字节数；目录不递归统计)。"""
    count = 0
    total = 0
    for path in paths:
        try:
            if os.path.isfile(path):
                count += 1
                total += os.path.getsize(path)
            elif os.path.isdir(path):
                count += 1
        except OSError:
            pass
    return count, total


def describe_path(path: str) -> dict:
    info = Path(path)
    stat = info.stat()
    is_dir = info.is_dir()
    suffix = info.suffix.lower()
    if is_dir:
        kind = "文件夹"
        size = None
    else:
        kind = f"{suffix[1:].upper()} 文件" if suffix else "文件"
        size = stat.st_size
    return {
        "name": info.name or str(info),
        "path": str(info),
        "kind": kind,
        "size": size,
        "created": datetime.fromtimestamp(stat.st_ctime).strftime("%Y-%m-%d %H:%M:%S"),
        "modified": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
    }
