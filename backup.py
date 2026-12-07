"""备份与恢复：本地快照 + WebDAV 在线备份。

- 本地：把 `userdata/state.json` 复制到 `userdata/backups/`，按时间戳命名，
  只保留最近 N 份；恢复前会先把当前状态再存一份，避免恢复错了没退路。
- 在线：标准 WebDAV（坚果云、Nextcloud、ownCloud、群晖、Alist…），
  只用标准库 urllib，不引第三方依赖。
- WebDAV 密码用 Windows DPAPI 加密后落盘，不存明文。
"""

from __future__ import annotations

import base64
import ctypes
import json
import ssl
import urllib.error
import urllib.parse
import urllib.request
from ctypes import wintypes
from pathlib import Path

import backupdata
import store

TIME_FMT = "%Y%m%d-%H%M%S"
DEFAULT_KEEP = 20
DEFAULT_LOCAL_DIR = "Z:\\localweb"
FILE_PREFIX = "quickfolders-state"
REMOTE_NAME = "quickfolders-backup.zip"


# --------------------------------------------------------------------- 路径
def configured_dir() -> Path:
    """设置里的备份目录（默认 Z:////localweb）。"""
    try:
        raw = str(load_settings().get("local_dir") or "").strip()
    except Exception:  # noqa: BLE001
        raw = ""
    return Path(raw) if raw else Path(DEFAULT_LOCAL_DIR)


def backup_dir() -> Path:
    """实际可写的备份目录；配置的盘不在时退回 userdata/backups。"""
    target = configured_dir()
    try:
        target.mkdir(parents=True, exist_ok=True)
        return target
    except OSError:
        fallback = store.DATA_DIR / "backups"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


def settings_file() -> Path:
    return store.DATA_DIR / "backup.json"


# --------------------------------------------------------------------- DPAPI
class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.c_void_p)]


def _make_blob(data: bytes) -> tuple[_DataBlob, ctypes.Array]:
    buffer = ctypes.create_string_buffer(data, len(data))
    blob = _DataBlob(len(data), ctypes.cast(buffer, ctypes.c_void_p))
    return blob, buffer


def protect(text: str) -> str:
    """用当前 Windows 用户的 DPAPI 加密；失败返回空串（调用方回退）。"""
    if not text:
        return ""
    try:
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        src, _keep = _make_blob(text.encode("utf-8"))
        out = _DataBlob()
        ok = crypt32.CryptProtectData(
            ctypes.byref(src), None, None, None, None, 0, ctypes.byref(out)
        )
        if not ok:
            return ""
        try:
            raw = ctypes.string_at(out.pbData, out.cbData)
        finally:
            kernel32.LocalFree(ctypes.c_void_p(out.pbData))
        return "dpapi:" + base64.b64encode(raw).decode("ascii")
    except Exception:  # noqa: BLE001
        return ""


def unprotect(token: str) -> str:
    if not token:
        return ""
    if not token.startswith("dpapi:"):
        return token  # 兼容手工写的明文
    try:
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        raw = base64.b64decode(token[6:])
        src, _keep = _make_blob(raw)
        out = _DataBlob()
        ok = crypt32.CryptUnprotectData(
            ctypes.byref(src), None, None, None, None, 0, ctypes.byref(out)
        )
        if not ok:
            return ""
        try:
            plain = ctypes.string_at(out.pbData, out.cbData)
        finally:
            kernel32.LocalFree(ctypes.c_void_p(out.pbData))
        return plain.decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        return ""


# --------------------------------------------------------------------- 本地
def local_backup(kind: str = "manual", keys: list[str] | None = None) -> Path | None:
    """把**所有设置**打成一个 zip（不再只复制 state.json）。

    清单见 `backupdata.CATALOG`：会话状态、忽略规则、别名、模板、大小历史、
    备份设置默认都带上；操作日志、目录快照、各种缓存默认不带（可勾）。
    """
    target_dir = backup_dir()
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    target = backupdata.default_archive_path(target_dir, kind)
    result = backupdata.create_archive(target, keys, kind)
    if not result["files"]:
        try:
            target.unlink()
        except OSError:
            pass
        return None
    return result["path"]


def list_backups() -> list[dict]:
    """按时间倒序返回本地备份（新格式 zip + 旧格式 json 都能列出来）。"""
    items: list[dict] = []
    folder = backup_dir()
    if not folder.is_dir():
        return items
    patterns = [f"{FILE_PREFIX}-*.json", "quickfolders-backup-*.zip"]
    if folder == store.DATA_DIR / "backups":
        patterns.append("state-*.json")  # 旧版留在 userdata 里的快照
    files = []
    for pattern in patterns:
        files.extend(folder.glob(pattern))
    for path in files:
        try:
            stat = path.stat()
        except OSError:
            continue
        keys = backupdata.keys_in(path) if path.suffix.lower() == ".zip" else ["state"]
        items.append(
            {
                "path": path,
                "name": path.name,
                "mtime": stat.st_mtime,
                "size": stat.st_size,
                "keys": keys,
                "legacy": path.suffix.lower() != ".zip",
            }
        )
    items.sort(key=lambda item: item["mtime"], reverse=True)
    return items


def prune(keep: int = DEFAULT_KEEP) -> int:
    """只保留最近 keep 份，返回删掉的数量。"""
    keep = max(1, int(keep))
    removed = 0
    for item in list_backups()[keep:]:
        try:
            item["path"].unlink()
            removed += 1
        except OSError:
            pass
    return removed


def restore(path, keys: list[str] | None = None) -> dict:
    """按勾选项还原；还原前先把当前数据整体留一份。

    返回 backupdata.restore_archive 的结果（restored / skipped / safety）。
    """
    source = Path(path)
    if not source.is_file():
        return {"restored": [], "skipped": ["文件不存在"], "safety": None}
    return backupdata.restore_archive(source, keys, backup_dir())


def export_to(target, keys: list[str] | None = None) -> bool:
    """导出所有设置到任意路径（zip）。"""
    result = backupdata.create_archive(Path(target), keys, "export")
    return bool(result["files"])


def import_from(source, keys: list[str] | None = None) -> dict:
    """从任意路径导入（同样先备份当前状态）。"""
    return restore(source, keys)


# --------------------------------------------------------------------- 设置
DEFAULT_SETTINGS = {
    "local_dir": DEFAULT_LOCAL_DIR,
    "auto_local": True,
    "auto_upload": False,
    "keep": DEFAULT_KEEP,
    "scope": [],
    "webdav": {"url": "", "user": "", "password": "", "dir": "快捷文件夹打开"},
}


def load_settings() -> dict:
    data: dict = {}
    try:
        path = settings_file()
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        data = {}

    result = {
        "local_dir": DEFAULT_SETTINGS["local_dir"],
        "auto_local": bool(DEFAULT_SETTINGS["auto_local"]),
        "auto_upload": bool(DEFAULT_SETTINGS["auto_upload"]),
        "keep": DEFAULT_SETTINGS["keep"],
        "scope": [],
        "webdav": dict(DEFAULT_SETTINGS["webdav"]),
    }
    if not isinstance(data, dict):
        return result

    if isinstance(data.get("local_dir"), str) and data["local_dir"].strip():
        result["local_dir"] = data["local_dir"].strip()
    for key in ("auto_local", "auto_upload"):
        if key in data:
            result[key] = bool(data[key])
    try:
        keep = int(data.get("keep", result["keep"]))
        result["keep"] = max(1, min(200, keep))
    except (TypeError, ValueError):
        pass

    scope = data.get("scope")
    if isinstance(scope, list):
        result["scope"] = [str(key) for key in scope if isinstance(key, str)]

    webdav = data.get("webdav")
    if isinstance(webdav, dict):
        for key in ("url", "user", "dir"):
            value = webdav.get(key)
            if isinstance(value, str):
                result["webdav"][key] = value
        result["webdav"]["password"] = unprotect(str(webdav.get("password") or ""))
    return result


def save_settings(settings: dict) -> None:
    payload = {
        "local_dir": str(settings.get("local_dir") or DEFAULT_LOCAL_DIR),
        "auto_local": bool(settings.get("auto_local")),
        "auto_upload": bool(settings.get("auto_upload")),
        "keep": int(settings.get("keep") or DEFAULT_KEEP),
        "scope": [str(key) for key in (settings.get("scope") or []) if isinstance(key, str)],
        "webdav": {
            "url": str(settings.get("webdav", {}).get("url") or ""),
            "user": str(settings.get("webdav", {}).get("user") or ""),
            "password": protect(str(settings.get("webdav", {}).get("password") or "")),
            "dir": str(settings.get("webdav", {}).get("dir") or ""),
        },
    }
    path = settings_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )


# --------------------------------------------------------------------- WebDAV
class WebDavError(Exception):
    """WebDAV 操作失败。"""


class WebDav:
    """够用的 WebDAV 客户端：PUT / GET / PROPFIND / MKCOL。"""

    def __init__(
        self,
        url: str,
        user: str = "",
        password: str = "",
        directory: str = "",
        timeout: int = 20,
    ) -> None:
        self.base = (url or "").strip().rstrip("/")
        self.user = user or ""
        self.password = password or ""
        self.directory = (directory or "").strip("/")
        self.timeout = timeout

    # -- 内部
    def _auth(self) -> dict:
        if not self.user and not self.password:
            return {}
        token = base64.b64encode(
            f"{self.user}:{self.password}".encode("utf-8")
        ).decode("ascii")
        return {"Authorization": "Basic " + token}

    def _url(self, name: str = "") -> str:
        parts = [self.base]
        if self.directory:
            parts.append(urllib.parse.quote(self.directory))
        if name:
            parts.append(urllib.parse.quote(name))
        return "/".join(parts)

    def _request(self, method: str, url: str, data: bytes | None = None, headers=None):
        request = urllib.request.Request(url, data=data, method=method)
        for key, value in self._auth().items():
            request.add_header(key, value)
        for key, value in (headers or {}).items():
            request.add_header(key, value)
        context = ssl.create_default_context()
        try:
            with urllib.request.urlopen(
                request, timeout=self.timeout, context=context
            ) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()
        except Exception as exc:  # noqa: BLE001
            raise WebDavError(f"{type(exc).__name__}: {exc}") from exc

    # -- 对外
    def test(self) -> str:
        if not self.base:
            raise WebDavError("还没有填服务器地址")
        status, _ = self._request("PROPFIND", self._url() + "/", b"", {"Depth": "0"})
        if status in (200, 207):
            return "连接正常"
        if status == 404:
            return "已连上，目录还不存在（首次上传会自动创建）"
        if status == 401:
            raise WebDavError("认证失败：检查用户名和应用密码")
        if status == 403:
            raise WebDavError("没有权限（HTTP 403）")
        raise WebDavError(f"服务器返回 HTTP {status}")

    def ensure_dir(self) -> None:
        if not self.directory:
            return
        status, _ = self._request("MKCOL", self._url() + "/")
        if status in (201, 200, 204, 405, 301):
            return
        if status == 409:
            raise WebDavError("上级目录不存在：远程目录只支持一层，如 quickfolders")
        if status == 401:
            raise WebDavError("认证失败：检查用户名和应用密码")
        raise WebDavError(f"创建目录失败（HTTP {status}）")

    def upload(self, local_path, name: str = REMOTE_NAME) -> int:
        path = Path(local_path)
        if not path.is_file():
            raise WebDavError("本地文件不存在")
        self.ensure_dir()
        payload = path.read_bytes()
        status, body = self._request(
            "PUT",
            self._url(name),
            payload,
            {"Content-Type": "application/json; charset=utf-8"},
        )
        if status not in (200, 201, 204):
            raise WebDavError(
                f"上传失败（HTTP {status}）{_short(body)}"
            )
        return len(payload)

    def download(self, target, name: str = REMOTE_NAME) -> bool:
        status, body = self._request("GET", self._url(name))
        if status == 404:
            return False
        if status == 401:
            raise WebDavError("认证失败：检查用户名和应用密码")
        if status != 200:
            raise WebDavError(f"下载失败（HTTP {status}）{_short(body)}")
        target = Path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(body)
        return True


def _short(body: bytes | None) -> str:
    if not body:
        return ""
    text = body.decode("utf-8", "replace").strip()
    return f"：{text[:120]}" if text else ""
