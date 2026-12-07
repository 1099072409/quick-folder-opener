"""目录指纹：给一个目录算一个整体哈希。

用途是回答「这两个目录是不是完全一样」——备份有没有走样、两份拷贝是否同步。
比逐项对比快得多：只算一次指纹，之后比字符串就行。

大文件不全量读：超过 8MB 的只算头 1MB + 尾 1MB + 文件大小。
判断"是否同一个文件"够用，而且不会被几个 G 的视频拖死。
"""

from __future__ import annotations

import hashlib
import os

import ignore

CHUNK = 1 << 20
FULL_HASH_LIMIT = 8 * 1024 * 1024


def file_digest(path: str) -> str:
    """文件内容摘要。大文件取头尾各 1MB，避免读整盘。"""
    try:
        size = os.path.getsize(path)
        digest = hashlib.sha1()
        with open(path, "rb") as handle:
            if size <= FULL_HASH_LIMIT:
                while True:
                    chunk = handle.read(CHUNK)
                    if not chunk:
                        break
                    digest.update(chunk)
            else:
                digest.update(handle.read(CHUNK))
                handle.seek(-CHUNK, os.SEEK_END)
                digest.update(handle.read(CHUNK))
        return digest.hexdigest()
    except OSError:
        return "-"


def entries(path: str) -> list[tuple[str, int]]:
    """目录下所有文件的 (相对路径, 大小)，跳过忽略目录。"""
    result: list[tuple[str, int]] = []
    try:
        for current, dirs, files in os.walk(path, topdown=True):
            dirs[:] = ignore.prune(dirs)
            for name in files:
                full = os.path.join(current, name)
                rel = os.path.relpath(full, path).replace("\\", "/")
                try:
                    result.append((rel, os.stat(full).st_size))
                except OSError:
                    continue
    except OSError:
        pass
    return result


def folder_fingerprint(path: str) -> dict:
    """返回 {"hash","files","size","path"}；读不了的项按 "-" 计入，不抛异常。"""
    items = entries(path)
    digest = hashlib.sha256()
    total = 0
    for rel, size in sorted(items):
        total += size
        sub = file_digest(os.path.join(path, *rel.split("/")))
        digest.update(f"{rel}\t{size}\t{sub}\n".encode("utf-8"))
    return {
        "hash": digest.hexdigest(),
        "files": len(items),
        "size": total,
        "path": os.path.normpath(path),
    }


def same(a: str, b: str) -> tuple[bool, dict, dict]:
    """两个目录是否完全一致（含返回两份指纹，便于展示）。"""
    first = folder_fingerprint(a)
    second = folder_fingerprint(b)
    return first["hash"] == second["hash"], first, second
