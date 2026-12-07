"""Everything 集成：让"全盘搜"真正开箱可用。

这里解决三个以前会绊人的点：

1. **es.exe 没装**。Everything 本体不自带命令行工具，es.exe 是单独下载的。
   以前按钮直接禁用，等于功能不存在。现在：找不到就去官方下载一份放进
   `tools/es.exe`，只下 85KB，装一次以后都在。
2. **Everything 没开着**。es.exe 靠 IPC 跟 Everything 说话，Everything 不
   在跑就查不到东西。现在：查之前先看那个 IPC 窗口在不在，不在就
   `Everything.exe -startup` 静默拉起来，等它就绪——用户不用手动点开。
3. **拉起后要等一会儿**。索引没建完时结果是空的，所以等到 IPC 窗口出现
   之后再查，并且把等待时间明确告诉调用方。

对外只需要 `search()` 和 `ensure_ready()` 两个函数。
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import os
import subprocess
import sys
import time
import zipfile

APP_DIR = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.join(APP_DIR, "tools")
ES_LOCAL = os.path.join(TOOLS_DIR, "es.exe")
ES_URL = "https://www.voidtools.com/ES-1.1.0.27.zip"

IPC_CLASS = "EVERYTHING_TASKBAR_NOTIFICATION"

# Everything.exe 常见位置（含 32 位安装目录）
_EXE_DIRS = (
    r"C:\Program Files\Everything",
    r"C:\Program Files (x86)\Everything",
    os.path.expanduser(r"~\AppData\Local\Everything"),
    os.path.expanduser(r"~\AppData\Roaming\Everything"),
)

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


# ---------------------------------------------------------------- 查找
def find_everything_exe() -> str:
    """定位 Everything.exe（注册表优先，其次常见目录）。"""
    try:
        import winreg

        for root, key in (
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Everything"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\Everything"),
        ):
            try:
                with winreg.OpenKey(root, key) as handle:
                    location, _ = winreg.QueryValueEx(handle, "InstallLocation")
                    candidate = os.path.join(location, "Everything.exe")
                    if os.path.isfile(candidate):
                        return candidate
            except OSError:
                continue
    except ImportError:
        pass
    for base in _EXE_DIRS:
        candidate = os.path.join(base, "Everything.exe")
        if os.path.isfile(candidate):
            return candidate
    return ""


def find_es() -> str:
    """定位 es.exe：先看程序自带的 tools/，再看 PATH 和 Everything 目录。"""
    if os.path.isfile(ES_LOCAL):
        return ES_LOCAL
    import shutil

    for name in ("es.exe", "es"):
        found = shutil.which(name)
        if found:
            return found
    for base in _EXE_DIRS:
        candidate = os.path.join(base, "es.exe")
        if os.path.isfile(candidate):
            return candidate
    return ""


def is_running() -> bool:
    """Everything 在跑就会有这个 IPC 窗口，比 tasklist 快也不误判。"""
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.FindWindowW.restype = wintypes.HWND
        user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
        return bool(user32.FindWindowW(IPC_CLASS, None))
    except OSError:
        return False


# ---------------------------------------------------------------- 准备
def download_es(timeout: float = 30.0) -> tuple[bool, str]:
    """从 voidtools 官方下载 es.exe 到 tools/。返回 (成功, 说明)。"""
    import urllib.request

    try:
        os.makedirs(TOOLS_DIR, exist_ok=True)
        with urllib.request.urlopen(ES_URL, timeout=timeout) as response:
            payload = response.read()
    except Exception as exc:  # noqa: BLE001
        return False, f"下载失败：{exc}"

    temp_zip = os.path.join(TOOLS_DIR, "_es_download.zip")
    try:
        with open(temp_zip, "wb") as handle:
            handle.write(payload)
        with zipfile.ZipFile(temp_zip) as archive:
            member = next(
                (n for n in archive.namelist() if n.lower().endswith("es.exe")), ""
            )
            if not member:
                return False, "压缩包里没找到 es.exe"
            with archive.open(member) as source, open(ES_LOCAL, "wb") as target:
                target.write(source.read())
    except Exception as exc:  # noqa: BLE001
        return False, f"解压失败：{exc}"
    finally:
        try:
            os.remove(temp_zip)
        except OSError:
            pass
    return (os.path.isfile(ES_LOCAL), "已就绪" if os.path.isfile(ES_LOCAL) else "写入失败")


def start_everything(wait: float = 8.0) -> bool:
    """静默拉起 Everything 并等 IPC 窗口出现。已经在跑就直接返回 True。"""
    if is_running():
        return True
    exe = find_everything_exe()
    if not exe:
        return False
    for args in ([exe, "-startup"], [exe]):
        try:
            subprocess.Popen(
                args,
                cwd=os.path.dirname(exe),
                creationflags=_CREATE_NO_WINDOW,
                close_fds=True,
            )
        except OSError:
            continue
        deadline = time.time() + wait
        while time.time() < deadline:
            if is_running():
                return True
            time.sleep(0.25)
    return is_running()


def ensure_ready(auto_download: bool = True) -> tuple[bool, str]:
    """把"能查"这件事准备好：es.exe 有、Everything 在跑。

    返回 (可用, 给人看的说明)。
    """
    es = find_es()
    if not es:
        if not auto_download:
            return False, "缺少 es.exe（Everything 的命令行工具）"
        ok, message = download_es()
        if not ok:
            return False, message
        es = find_es()
        if not es:
            return False, "下载后仍找不到 es.exe"
    if not is_running():
        if not find_everything_exe():
            return False, "没装 Everything 本体，全盘搜用不了"
        if not start_everything():
            return False, "Everything 启动失败，请手动打开一次"
    return True, "就绪"


# ---------------------------------------------------------------- 查询
_UNITS = (("gb", 1024 ** 3), ("mb", 1024 ** 2), ("kb", 1024))


def _size_literal(nbytes: int) -> str:
    """把字节数写成 Everything 认识的 10mb / 512kb / 2048 这种形式。"""
    nbytes = max(0, int(nbytes))
    for suffix, scale in _UNITS:
        if nbytes >= scale and nbytes % scale == 0:
            return f"{nbytes // scale}{suffix}"
    return str(nbytes)


def _date_literal(stamp: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(stamp))


def build_query(spec: dict, only: str = "any") -> tuple[str, list[str]]:
    """把本程序自己的条件语法翻成 Everything 查询。

    `search_dialog.parse_query` 解析出来的 spec 长这样：
        {"keywords": ["报告"], "ext": ".pdf", "size_min": 10485760,
         "size_max": None, "days_max": 7.0, "days_min": None}

    用户不用记 Everything 的 `size:` `dm:` `ext:`，写「大小>10M 修改<7d 类型:pdf」
    就够了，这里负责翻译。返回 (查询文本, es.exe 附加开关)。
    """
    parts: list[str] = []
    for word in spec.get("keywords") or []:
        word = str(word)
        parts.append(f'"{word}"' if " " in word else word)

    ext = (spec.get("ext") or "").strip().lstrip(".")
    if ext:
        parts.append(f"ext:{ext}")

    if spec.get("size_min"):
        parts.append(f"size:>{_size_literal(spec['size_min'])}")
    if spec.get("size_max"):
        parts.append(f"size:<{_size_literal(spec['size_max'])}")

    now = time.time()
    # 修改<7d = 最近 7 天内改过 = dm:>=今天-7
    if spec.get("days_max"):
        parts.append(f"dm:>={_date_literal(now - float(spec['days_max']) * 86400)}")
    # 修改>30d = 30 天以前改过 = dm:<=今天-30
    if spec.get("days_min"):
        parts.append(f"dm:<={_date_literal(now - float(spec['days_min']) * 86400)}")

    switches: list[str] = []
    if only == "folder":
        switches.append("/ad")      # 只要文件夹
    elif only == "file":
        switches.append("/a-d")     # 只要文件
    return " ".join(parts).strip(), switches


def search(
    keyword: str,
    limit: int = 300,
    timeout: float = 20.0,
    only: str = "any",
) -> tuple[list[dict], str]:
    """全盘搜索。返回 (结果, 说明)。

    `only`：any / folder / file，对应 es.exe 的 /ad 与 /a-d。
    每条结果：{"path","name","dir","size","mtime","is_dir"}
    """
    keyword = (keyword or "").strip()
    if not keyword:
        return [], "关键字为空"
    es = find_es()
    if not es:
        return [], "缺少 es.exe"
    if not is_running():
        return [], "Everything 没有运行"

    args = [es, "-n", str(int(limit))]
    if only == "folder":
        args.append("/ad")
    elif only == "file":
        args.append("/a-d")
    args.append(keyword)

    try:
        result = subprocess.run(
            args,
            capture_output=True,
            timeout=timeout,
            creationflags=_CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return [], f"调用失败：{exc}"

    if result.returncode != 0:
        detail = result.stderr.decode("mbcs", "replace").strip()
        return [], detail or f"es.exe 退出码 {result.returncode}"

    text = result.stdout.decode("mbcs", "replace")
    rows: list[dict] = []
    for line in text.splitlines():
        path = line.strip()
        if not path or not os.path.exists(path):
            continue
        try:
            stat = os.stat(path)
        except OSError:
            continue
        rows.append(
            {
                "path": path,
                "name": os.path.basename(path),
                "dir": os.path.dirname(path),
                "size": stat.st_size,
                "mtime": stat.st_mtime,
                "is_dir": os.path.isdir(path),
            }
        )
    return rows, f"Everything 返回 {len(rows)} 项"


def status_text() -> str:
    """给按钮提示用的一句话状态。"""
    es = find_es()
    running = is_running()
    exe = find_everything_exe()
    if not exe:
        return "未安装 Everything"
    if not es:
        return "需要下载 es.exe（85KB，一次性）"
    if not running:
        return "Everything 未运行，点击时会自动拉起"
    return "就绪"


if __name__ == "__main__":  # 手动排查用
    print("Everything.exe:", find_everything_exe() or "未找到")
    print("es.exe:", find_es() or "未找到")
    print("运行中:", is_running())
    print("状态:", status_text())
    if len(sys.argv) > 1:
        rows, note = search(" ".join(sys.argv[1:]))
        print(note)
        for row in rows[:10]:
            print("  ", row["path"])
