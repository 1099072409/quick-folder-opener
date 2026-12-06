"""文件附加能力：快捷方式、硬链接、目录联接、时间戳/属性、挂载 ISO、正文提取。"""

from __future__ import annotations

import ctypes
import os
import subprocess
import tempfile
import zipfile

# ---------------------------------------------------------------- 快捷方式


def create_shortcut(target: str, link_path: str, workdir: str = "") -> bool:
    """用 WScript.Shell 生成 .lnk（临时 vbs，不依赖 pywin32）。"""
    workdir = workdir or (os.path.dirname(target) if os.path.isfile(target) else target)
    script = (
        'Set sh = CreateObject("WScript.Shell")\n'
        f'Set lnk = sh.CreateShortcut("{link_path}")\n'
        f'lnk.TargetPath = "{target}"\n'
        f'lnk.WorkingDirectory = "{workdir}"\n'
        "lnk.Save\n"
    )
    handle = tempfile.NamedTemporaryFile("w", suffix=".vbs", delete=False, encoding="mbcs")
    try:
        handle.write(script)
        handle.close()
        result = subprocess.run(
            ["wscript", "//nologo", handle.name],
            capture_output=True,
            timeout=15,
        )
        return result.returncode == 0 and os.path.exists(link_path)
    except (OSError, subprocess.SubprocessError):
        return False
    finally:
        try:
            os.remove(handle.name)
        except OSError:
            pass


def shortcut_name(path: str, folder: str) -> str:
    base = os.path.basename(path.rstrip("\\/")) or "快捷方式"
    candidate = os.path.join(folder, f"{base} - 快捷方式.lnk")
    index = 1
    while os.path.exists(candidate):
        candidate = os.path.join(folder, f"{base} - 快捷方式 ({index}).lnk")
        index += 1
    return candidate


# ---------------------------------------------------------------- 链接

def create_hardlink(source: str, link_path: str) -> bool:
    try:
        os.link(source, link_path)
        return True
    except OSError:
        return False


def create_junction(target_dir: str, link_path: str) -> bool:
    """目录联接（不需要管理员），用 cmd 的 mklink /J。"""
    try:
        result = subprocess.run(
            ["cmd", "/c", "mklink", "/J", link_path, target_dir],
            capture_output=True,
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


# ---------------------------------------------------------------- 时间戳 / 属性

FILE_ATTRIBUTE_READONLY = 0x1
FILE_ATTRIBUTE_HIDDEN = 0x2
FILE_ATTRIBUTE_ARCHIVE = 0x20


def set_attributes(paths: list[str], readonly: bool | None = None, hidden: bool | None = None) -> int:
    kernel32 = ctypes.windll.kernel32
    done = 0
    for path in paths:
        try:
            attrs = kernel32.GetFileAttributesW(str(path))
            if attrs == -1:
                continue
            new = attrs
            if readonly is not None:
                new = (new | FILE_ATTRIBUTE_READONLY) if readonly else (new & ~FILE_ATTRIBUTE_READONLY)
            if hidden is not None:
                new = (new | FILE_ATTRIBUTE_HIDDEN) if hidden else (new & ~FILE_ATTRIBUTE_HIDDEN)
            if kernel32.SetFileAttributesW(str(path), new):
                done += 1
        except OSError:
            continue
    return done


def set_times(paths: list[str], mtime: float | None, atime: float | None) -> int:
    done = 0
    for path in paths:
        try:
            stat = os.stat(path)
            os.utime(
                path,
                (
                    atime if atime is not None else stat.st_atime,
                    mtime if mtime is not None else stat.st_mtime,
                ),
            )
            done += 1
        except OSError:
            continue
    return done


# ---------------------------------------------------------------- ISO

def mount_iso(path: str) -> bool:
    try:
        result = subprocess.run(
            [
                "powershell", "-NoProfile", "-NonInteractive", "-Command",
                f"Mount-DiskImage -ImagePath '{path}' -PassThru | Out-Null",
            ],
            capture_output=True,
            timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def unmount_iso(path: str) -> bool:
    try:
        result = subprocess.run(
            [
                "powershell", "-NoProfile", "-NonInteractive", "-Command",
                f"Dismount-DiskImage -ImagePath '{path}' | Out-Null",
            ],
            capture_output=True,
            timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


# ---------------------------------------------------------------- 正文提取

TEXT_EXTS = {".txt", ".md", ".markdown", ".log", ".csv", ".json", ".yml", ".yaml",
             ".xml", ".ini", ".cfg", ".conf", ".py", ".js", ".ts", ".html", ".css", ".sql"}


_TEXT_CACHE: dict[tuple[str, float, int], str] = {}
_TEXT_CACHE_LIMIT = 200


def extract_text(path: str, limit: int = 400_000) -> str:
    """带缓存：同一文件（mtime+大小未变）只解析一次。"""
    try:
        stat = os.stat(path)
        key = (path, stat.st_mtime, stat.st_size)
    except OSError:
        return ""
    cached = _TEXT_CACHE.get(key)
    if cached is not None:
        return cached
    text = _extract_text_uncached(path, limit)
    if len(_TEXT_CACHE) >= _TEXT_CACHE_LIMIT:
        _TEXT_CACHE.pop(next(iter(_TEXT_CACHE)), None)
    _TEXT_CACHE[key] = text
    return text


def _extract_text_uncached(path: str, limit: int = 400_000) -> str:
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext in TEXT_EXTS:
            with open(path, "rb") as handle:
                raw = handle.read(limit)
            for encoding in ("utf-8", "gbk", "utf-16"):
                try:
                    return raw.decode(encoding)
                except UnicodeDecodeError:
                    continue
            return raw.decode("utf-8", "replace")
        if ext == ".docx":
            return _docx_text(path, limit)
        if ext == ".xlsx":
            return _xlsx_text(path, limit)
        if ext == ".pdf":
            return _pdf_text(path, limit)
    except (OSError, zipfile.BadZipFile, KeyError):
        return ""
    return ""


def _docx_text(path: str, limit: int) -> str:
    import re

    with zipfile.ZipFile(path) as archive:
        xml = archive.read("word/document.xml").decode("utf-8", "ignore")[:limit]
    return re.sub(r"<[^>]+>", " ", xml)


def _xlsx_text(path: str, limit: int) -> str:
    import re

    chunks: list[str] = []
    with zipfile.ZipFile(path) as archive:
        for name in archive.namelist():
            if not name.startswith("xl/sharedStrings") and not name.startswith("xl/worksheets"):
                continue
            if not name.endswith(".xml"):
                continue
            chunks.append(archive.read(name).decode("utf-8", "ignore"))
            if sum(len(c) for c in chunks) > limit:
                break
    return re.sub(r"<[^>]+>", " ", " ".join(chunks))


def _pdf_text(path: str, limit: int) -> str:
    try:
        import pypdfium2 as pdfium
    except Exception:  # noqa: BLE001
        return ""
    document = None
    try:
        document = pdfium.PdfDocument(path)
        pages = min(len(document), 20)
        parts = []
        for index in range(pages):
            parts.append(document[index].get_textpage().get_text_range())
            if sum(len(p) for p in parts) > limit:
                break
        return " ".join(parts)
    except Exception:  # noqa: BLE001
        return ""
    finally:
        if document is not None:
            try:
                document.close()
            except Exception:  # noqa: BLE001
                pass
