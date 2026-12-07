"""备份内容清单 + 打包/还原。

以前备份只复制了 `state.json`，结果换机时忽略规则、别名、模板、大小历史全丢——
这些都在 `userdata/` 下各自一个文件，`state.json` 里一个都没有。

这里做三件事：
1. 列清楚**哪些算"设置"**（每项带说明和默认是否勾选）；
2. 打成一个 zip（带 manifest，能看清里面有什么）；
3. 还原时**按勾选项**恢复，并且先把当前数据整体留一份安全备份。

缓存类（缩略图、目录大小缓存）默认不备份：能重算，没必要占地方。
"""

from __future__ import annotations

import json
import os
import shutil
import time
import zipfile
from pathlib import Path

import store

DATA_DIR = store.DATA_DIR
TIME_FMT = "%Y%m%d-%H%M%S"
MANIFEST_NAME = "manifest.json"
FORMAT_VERSION = 2


def _p(name: str) -> Path:
    return DATA_DIR / name


# key, 标签, 说明, 路径, 是否默认备份, 是否目录
CATALOG: list[dict] = [
    {
        "key": "state",
        "label": "界面与卡片状态",
        "desc": "组、卡片、收藏、标签、备注、列宽、快捷键、布局、警戒线、暂存架",
        "path": lambda: store.STATE_FILE,
        "default": True,
        "dir": False,
    },
    {
        "key": "ignore",
        "label": "忽略规则",
        "desc": "大小统计/快照/搜索跳过的目录名",
        "path": lambda: _p("ignore_rules.json"),
        "default": True,
        "dir": False,
    },
    {
        "key": "aliases",
        "label": "路径别名",
        "desc": "d / dl / proj 这类地址栏快捷方式",
        "path": lambda: _p("aliases.json"),
        "default": True,
        "dir": False,
    },
    {
        "key": "templates",
        "label": "文件夹模板",
        "desc": "自定义的目录骨架模板",
        "path": lambda: _p("folder_templates.json"),
        "default": True,
        "dir": False,
    },
    {
        "key": "backup_cfg",
        "label": "备份与 WebDAV 设置",
        "desc": "备份目录、保留份数、WebDAV 地址与账号（密码是机器绑定的，换机要重填）",
        "path": lambda: _p("backup.json"),
        "default": True,
        "dir": False,
    },
    {
        "key": "sizes",
        "label": "目录大小历史",
        "desc": "体积趋势图的数据点",
        "path": lambda: _p("size_history.json"),
        "default": True,
        "dir": False,
    },
    {
        "key": "audit",
        "label": "操作日志",
        "desc": "audit.jsonl（复制/移动/删除留痕，可能较大）",
        "path": lambda: _p("audit.jsonl"),
        "default": False,
        "dir": False,
    },
    {
        "key": "snapshots",
        "label": "目录快照",
        "desc": "目录时间线的清单文件（只含清单，不含文件内容）",
        "path": lambda: _p("snapshots"),
        "default": False,
        "dir": True,
    },
    {
        "key": "thumbs",
        "label": "缩略图缓存",
        "desc": "能自动重建，不建议备份",
        "path": lambda: _p("thumbs"),
        "default": False,
        "dir": True,
    },
    {
        "key": "sizecache",
        "label": "目录大小缓存",
        "desc": "能自动重算，不建议备份",
        "path": lambda: _p("folder_sizes.json"),
        "default": False,
        "dir": False,
    },
]


def item(key: str) -> dict | None:
    for entry in CATALOG:
        if entry["key"] == key:
            return entry
    return None


def default_keys() -> list[str]:
    return [entry["key"] for entry in CATALOG if entry["default"]]


def describe(keys: list[str] | None = None) -> list[dict]:
    """给界面用：每项带上当前是否存在、大小。"""
    rows = []
    for entry in CATALOG:
        path = Path(entry["path"]())
        size = 0
        exists = path.exists()
        if exists:
            if path.is_dir():
                for root, _dirs, files in os.walk(path):
                    for name in files:
                        try:
                            size += os.path.getsize(os.path.join(root, name))
                        except OSError:
                            pass
            else:
                try:
                    size = path.stat().st_size
                except OSError:
                    size = 0
        rows.append(
            {
                "key": entry["key"],
                "label": entry["label"],
                "desc": entry["desc"],
                "exists": exists,
                "size": size,
                "default": entry["default"],
                "checked": entry["key"] in (keys if keys is not None else default_keys()),
            }
        )
    return rows


# --------------------------------------------------------------------- 打包
def _add_file(archive: zipfile.ZipFile, path: Path, arcname: str, entries: list) -> int:
    try:
        archive.write(path, arcname)
        size = path.stat().st_size
        entries.append({"name": arcname, "size": size})
        return size
    except OSError:
        return 0


def create_archive(target: Path, keys: list[str] | None = None, kind: str = "manual") -> dict:
    """把选中的内容打成一个 zip，返回 {path, files, bytes, keys, missing}。"""
    keys = list(keys if keys is not None else default_keys())
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    entries: list[dict] = []
    missing: list[str] = []
    included: list[str] = []
    total = 0
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for key in keys:
            entry = item(key)
            if entry is None:
                continue
            path = Path(entry["path"]())
            if not path.exists():
                missing.append(entry["label"])
                continue
            before = len(entries)
            if entry["dir"]:
                for root, _dirs, files in os.walk(path):
                    for name in files:
                        full = Path(root) / name
                        rel = full.relative_to(DATA_DIR).as_posix()
                        total += _add_file(archive, full, rel, entries)
            else:
                total += _add_file(archive, path, path.relative_to(DATA_DIR).as_posix(), entries)
            if len(entries) > before:
                included.append(key)
        manifest = {
            "format": FORMAT_VERSION,
            "app": "快捷文件夹打开",
            "created": time.time(),
            "kind": kind,
            # 写"实际装进去的"而不是"请求的"：否则还原时会把没装进去的项报成跳过
            "keys": included,
            "requested": keys,
            "items": entries,
            "bytes": total,
        }
        archive.writestr(MANIFEST_NAME, json.dumps(manifest, ensure_ascii=False, indent=2))
    return {
        "path": target,
        "files": len(entries),
        "bytes": target.stat().st_size if target.exists() else 0,
        "keys": included,
        "missing": missing,
    }


def default_archive_path(folder: Path, kind: str = "manual") -> Path:
    folder = Path(folder)
    stamp = time.strftime(TIME_FMT)
    target = folder / f"quickfolders-backup-{stamp}-{kind}.zip"
    index = 1
    while target.exists():
        target = folder / f"quickfolders-backup-{stamp}-{kind}-{index}.zip"
        index += 1
    return target


# --------------------------------------------------------------------- 读取
def inspect(path) -> dict | None:
    """读 manifest；老版纯 json 快照返回 None。"""
    path = Path(path)
    if not path.is_file() or path.suffix.lower() != ".zip":
        return None
    try:
        with zipfile.ZipFile(path) as archive:
            if MANIFEST_NAME not in archive.namelist():
                return None
            data = json.loads(archive.read(MANIFEST_NAME).decode("utf-8"))
    except (OSError, ValueError, zipfile.BadZipFile):
        return None
    return data if isinstance(data, dict) else None


def keys_in(path) -> list[str]:
    manifest = inspect(path)
    if manifest is None:
        return ["state"]  # 老格式只有 state
    return list(manifest.get("keys") or [])


# --------------------------------------------------------------------- 还原
def safety_backup(folder: Path, kind: str = "before-restore") -> Path | None:
    """还原前把当前数据整体留一份，出问题能退回去。"""
    try:
        target = default_archive_path(folder, kind)
        result = create_archive(target, default_keys(), kind)
        return result["path"] if result["files"] else None
    except OSError:
        return None


def restore_archive(path, keys: list[str] | None = None, safety_dir: Path | None = None) -> dict:
    """按 keys 还原；未指定就按 manifest 里的清单。

    返回 {restored, skipped, safety}。还原前先做 safety_backup（给了目录才做）。
    """
    path = Path(path)
    manifest = inspect(path)
    chosen = list(keys if keys is not None else keys_in(path))
    result = {"restored": [], "skipped": [], "safety": None}

    if safety_dir is not None:
        result["safety"] = safety_backup(Path(safety_dir))

    if manifest is None:
        # 老格式：单个 state.json
        if "state" in chosen:
            try:
                DATA_DIR.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, store.STATE_FILE)
                result["restored"].append("state")
            except OSError:
                result["skipped"].append("state")
        return result

    try:
        archive = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile):
        return result

    with archive:
        names = set(archive.namelist())
        for key in chosen:
            entry = item(key)
            if entry is None:
                continue
            prefix = Path(entry["path"]()).relative_to(DATA_DIR).as_posix()
            if entry["dir"]:
                members = [name for name in names if name.startswith(prefix + "/")]
            else:
                members = [prefix] if prefix in names else []
            if not members:
                result["skipped"].append(key)
                continue
            try:
                for name in members:
                    target = DATA_DIR / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(name) as source, open(target, "wb") as handle:
                        shutil.copyfileobj(source, handle)
                result["restored"].append(key)
            except OSError:
                result["skipped"].append(key)
    return result


def export_archive(target, keys: list[str] | None = None) -> dict:
    return create_archive(Path(target), keys, "export")
