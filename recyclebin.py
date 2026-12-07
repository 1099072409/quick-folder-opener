"""回收站：看里面有什么，并且能捞回来。

程序一直能把文件"删除到回收站"，但看不到、也还原不了——删除成了单向操作。
这里直接读 NTFS 回收站的 `$Recycle.Bin`：

    C:\\$Recycle.Bin\\<SID>\\$I<id><ext>   ← 元数据（原始路径、大小、删除时间）
    C:\\$Recycle.Bin\\<SID>\\$R<id><ext>   ← 真正的文件内容

`$I` 的结构（Vista 以后的版本 2，实测确认）：

    0-7    8 字节  版本号（2）
    8-15   8 字节  文件大小
    16-23  8 字节  删除时间（FILETIME）
    24-27  4 字节  路径长度（UTF-16 字符数）
    28-    路径本体（UTF-16LE）

不走 Shell COM 的原因：枚举回收站要 IShellFolder 那一套，跨盘还要重复；
直接读文件更快、也能显示原始路径，代价是只支持 NTFS 回收站（FAT/exFAT 的
回收站是另一种目录结构，这里会跳过）。
"""

from __future__ import annotations

import os
import shutil
import struct
import time
from datetime import datetime, timedelta

DRIVES = [f"{letter}:\\" for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ"]
_EPOCH = datetime(1601, 1, 1)


def _filetime(value: int) -> float:
    try:
        return (_EPOCH + timedelta(microseconds=value / 10)).timestamp()
    except (OverflowError, OSError, ValueError):
        return 0.0


def _parse_index(path: str) -> dict | None:
    """解析一个 $I 文件。"""
    try:
        with open(path, "rb") as handle:
            data = handle.read(4096)
    except OSError:
        return None
    if len(data) < 28:
        return None
    version = struct.unpack("<q", data[0:8])[0]
    size = struct.unpack("<q", data[8:16])[0]
    stamp = struct.unpack("<q", data[16:24])[0]
    if version == 2:
        length = struct.unpack("<i", data[24:28])[0]
        raw = data[28 : 28 + length * 2]
    elif version == 1:
        length = struct.unpack("<i", data[8:12])[0]
        raw = data[12 : 12 + length * 2]
        size = 0
        stamp = struct.unpack("<q", data[16:24])[0] if len(data) >= 24 else 0
    else:
        return None
    try:
        original = raw.decode("utf-16-le", "replace").rstrip("\x00")
    except Exception:  # noqa: BLE001
        return None
    if not original:
        return None
    return {"size": max(0, size), "deleted": _filetime(stamp), "original": original}


def _bin_dirs() -> list[str]:
    result: list[str] = []
    for drive in DRIVES:
        root = os.path.join(drive, "$Recycle.Bin")
        if not os.path.isdir(root):
            continue
        try:
            for name in os.listdir(root):
                folder = os.path.join(root, name)
                if os.path.isdir(folder):
                    result.append(folder)
        except OSError:
            continue
    return result


def entries() -> list[dict]:
    """列出所有盘的回收站内容（只读，不动任何文件）。"""
    rows: list[dict] = []
    for folder in _bin_dirs():
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        for name in names:
            if not name.startswith("$I"):
                continue
            index_path = os.path.join(folder, name)
            info = _parse_index(index_path)
            if info is None:
                continue
            data_name = "$R" + name[2:]
            data_path = os.path.join(folder, data_name)
            if not os.path.exists(data_path):
                continue  # 只剩元数据，内容已经没了
            rows.append(
                {
                    "name": os.path.basename(info["original"]),
                    "original": info["original"],
                    "size": info["size"],
                    "deleted": info["deleted"],
                    "data": data_path,
                    "index": index_path,
                    "bin": folder,
                }
            )
    rows.sort(key=lambda r: r["deleted"], reverse=True)
    return rows


def restore(rows: list[dict]) -> tuple[int, list[str]]:
    """还原到原始位置。返回 (成功数, 错误列表)。"""
    done = 0
    errors: list[str] = []
    for row in rows:
        target = row["original"]
        try:
            parent = os.path.dirname(target)
            if parent and not os.path.isdir(parent):
                os.makedirs(parent, exist_ok=True)
            if os.path.exists(target):
                stem, ext = os.path.splitext(target)
                counter = 1
                while os.path.exists(target):
                    target = f"{stem} (还原{counter}){ext}"
                    counter += 1
            shutil.move(row["data"], target)
            try:
                os.remove(row["index"])
            except OSError:
                pass
            done += 1
        except OSError as exc:
            errors.append(f"{row['name']}：{exc}")
    return done, errors


def purge(rows: list[dict]) -> tuple[int, list[str]]:
    """彻底删除（不进回收站）。"""
    done = 0
    errors: list[str] = []
    for row in rows:
        try:
            if os.path.isdir(row["data"]):
                shutil.rmtree(row["data"], ignore_errors=False)
            elif os.path.exists(row["data"]):
                os.remove(row["data"])
            try:
                os.remove(row["index"])
            except OSError:
                pass
            done += 1
        except OSError as exc:
            errors.append(f"{row['name']}：{exc}")
    return done, errors


def total_size(rows: list[dict]) -> int:
    return sum(r["size"] for r in rows)


def deleted_text(stamp: float) -> str:
    if not stamp:
        return "—"
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(stamp))
