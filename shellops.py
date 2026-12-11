"""Windows shell 集成：系统的「打开方式」对话框、WinRAR 解压。

- `open_with_dialog()` 调 `ShellExecuteW(..., "openas", ...)`，就是资源管理器
  右键「打开方式」那个系统对话框。
- 解压优先用 WinRAR.exe（GUI，无控制台窗口），找不到就退回 UnRAR.exe；
  两者都没有时返回 None，由调用方提示用户。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QTimer

ARCHIVE_EXTS = {
    ".rar", ".zip", ".7z", ".tar", ".gz", ".tgz", ".bz2", ".tbz", ".xz", ".txz",
    ".iso", ".cab", ".arj", ".lzh", ".z", ".001",
}
MULTI_SUFFIXES = (".tar.gz", ".tar.bz2", ".tar.xz")


def is_archive(path: str) -> bool:
    name = os.path.basename(path).lower()
    if any(name.endswith(suffix) for suffix in MULTI_SUFFIXES):
        return True
    return os.path.splitext(name)[1] in ARCHIVE_EXTS


def archive_stem(path: str) -> str:
    """`a.tar.gz` → `a`，`b.rar` → `b`。"""
    name = os.path.basename(path)
    lower = name.lower()
    for suffix in MULTI_SUFFIXES:
        if lower.endswith(suffix):
            return name[: -len(suffix)]
    return os.path.splitext(name)[0]


BUILD = "openwith-6"  # 日志里会打出来，用来确认跑的是哪一版

SWP_NOSIZE = 0x0001
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010

_movers: list["_DialogMover"] = []
_launched: list[QProcess] = []  # 保活：QProcess 被回收会杀掉子进程


def _user32():
    import ctypes

    return ctypes.windll.user32


def _top_windows() -> set[int]:
    """所有顶层窗口句柄。

    故意**不**按 IsWindowVisible 过滤：Win10/11 的「打开方式」有时是个不可见的
    宿主窗口（内容由子窗口画），过滤掉就永远找不到。
    """
    import ctypes
    from ctypes import wintypes

    user32 = _user32()
    handles: set[int] = set()
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd, _lparam):
        handles.add(int(hwnd))
        return True

    user32.EnumWindows(callback_type(callback), 0)
    return handles


def _window_rect(hwnd: int) -> tuple[int, int, int, int]:
    import ctypes
    from ctypes import wintypes

    rect = wintypes.RECT()
    if not _user32().GetWindowRect(hwnd, ctypes.byref(rect)):
        return (0, 0, 0, 0)
    return (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)


def _class_name(hwnd: int) -> str:
    import ctypes

    buffer = ctypes.create_unicode_buffer(256)
    _user32().GetClassNameW(hwnd, buffer, 256)
    return buffer.value


def _window_pid(hwnd: int) -> int:
    import ctypes
    from ctypes import wintypes

    pid = wintypes.DWORD()
    _user32().GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def _window_exe(hwnd: int) -> str:
    """窗口所属进程的 exe 文件名（小写）。"""
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.windll.kernel32
    process_id = _window_pid(hwnd)
    if not process_id:
        return ""
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, process_id)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(1024)
        buffer = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return buffer.value.rsplit("\\", 1)[-1].lower()
        return ""
    finally:
        kernel32.CloseHandle(handle)


def _window_title(hwnd: int) -> str:
    import ctypes

    buffer = ctypes.create_unicode_buffer(256)
    _user32().GetWindowTextW(hwnd, buffer, 256)
    return buffer.value


OPEN_WITH_CLASSES = ("Open With",)
OPEN_WITH_EXES = ("openwith.exe",)


def _looks_like_open_with(hwnd: int, self_pid: int = 0) -> bool:
    """只认真正的「打开方式」窗口。

    Win10/11 实测：class = "Open With"、标题为空、进程 OpenWith.exe、448x624 左右。
    `#32770` 太通用（Windhawk、通知中心之类的对话框也是它），所以只有宿主进程是
    OpenWith / rundll32 / dllhost 时才算，免得去搬别的程序的窗口。
    """
    _left, _top, width, height = _window_rect(hwnd)
    if width < 200 or height < 120:
        return False
    class_name = _class_name(hwnd)
    exe = _window_exe(hwnd)
    if class_name in OPEN_WITH_CLASSES:
        return True
    if exe in OPEN_WITH_EXES:
        return True
    # 兜底走 SHOpenWithDialog 时，对话框是**我们自己进程**里的窗口（python.exe），
    # 按 exe 白名单永远匹配不上——所以本进程的对话框窗口也算。
    if self_pid and _window_pid(hwnd) == self_pid:
        if class_name == "#32770":
            return True
        title = _window_title(hwnd).lower()
        if "打开方式" in title or "open with" in title:
            return True
    if class_name == "#32770" and exe in ("rundll32.exe", "dllhost.exe"):
        return True
    return False


def _cursor_pos_px() -> tuple[int, int]:
    """鼠标的物理像素坐标（Win32 口径，不受 Qt 逻辑坐标影响）。"""
    import ctypes
    from ctypes import wintypes

    point = wintypes.POINT()
    _user32().GetCursorPos(ctypes.byref(point))
    return (point.x, point.y)


def _work_area(point_px: tuple[int, int]) -> tuple[int, int, int, int]:
    """该点所在显示器的可用工作区（物理像素）：(left, top, width, height)。"""
    import ctypes
    from ctypes import wintypes

    class MonitorInfo(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
        ]

    user32 = _user32()
    point = wintypes.POINT(int(point_px[0]), int(point_px[1]))
    monitor = user32.MonitorFromPoint(point, 2)  # MONITOR_DEFAULTTONEAREST
    info = MonitorInfo()
    info.cbSize = ctypes.sizeof(MonitorInfo)
    if not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
        return (0, 0, 1920, 1080)
    work = info.rcWork
    return (work.left, work.top, work.right - work.left, work.bottom - work.top)


def _target_pos(hwnd: int, anchor_px: tuple[int, int]) -> tuple[int, int] | None:
    """对话框应该出现的位置：anchor 所在显示器的中间偏上（物理像素）。"""
    _left, _top, width, height = _window_rect(hwnd)
    if width <= 0 or height <= 0:
        return None
    area_left, area_top, area_w, area_h = _work_area(anchor_px)
    return (
        area_left + max(0, (area_w - width) // 2),
        area_top + max(0, (area_h - height) // 3),
    )


def _window_pos(hwnd: int) -> tuple[int, int]:
    left, top, _width, _height = _window_rect(hwnd)
    return (left, top) if (left or top) else (-9999, -9999)


def _log(message: str) -> None:
    """诊断日志：userdata/openwith.log（排查多屏定位时用）。"""
    try:
        import store

        path = store.DATA_DIR / "openwith.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_file() and path.stat().st_size > 256 * 1024:
            path.unlink()
        with path.open("a", encoding="utf-8") as handle:
            handle.write(message + "\n")
    except Exception:  # noqa: BLE001
        pass


class _DialogMover(QObject):
    """盯着新冒出来的「打开方式」窗口，把它按在鼠标所在屏幕上。

    找不到时（rundll32 偶尔不弹窗）会在约 2.4 秒后走一次 SHOpenWithDialog 兜底。
    """

    def __init__(
        self,
        known: set[int],
        anchor_px: tuple[int, int],
        pid: int = 0,
        fallback=None,
        self_pid: int = 0,
    ) -> None:
        super().__init__()
        self.known = known
        self.self_pid = self_pid or os.getpid()
        self.anchor_px = anchor_px
        self.pid = pid
        self.fallback = fallback
        self.fallback_done = False
        self.tries = 0
        self.moves = 0
        self.found = 0
        self.last_new: set[int] = set()
        self.timer = QTimer(self)
        self.timer.setInterval(120)
        self.timer.timeout.connect(self._tick)

    def start(self) -> None:
        _log(
            "[start] build=%s anchor_px=%s work=%s pid=%d"
            % (BUILD, self.anchor_px, _work_area(self.anchor_px), self.pid)
        )
        self.timer.start()

    def _move_if_needed(self, hwnd: int) -> None:
        if not _looks_like_open_with(hwnd, self.self_pid):
            return
        target = _target_pos(hwnd, self.anchor_px)
        if target is None:
            return
        current = _window_pos(hwnd)
        if abs(current[0] - target[0]) <= 4 and abs(current[1] - target[1]) <= 4:
            return
        self.found += 1
        _user32().SetWindowPos(
            hwnd, None, target[0], target[1], 0, 0,
            SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE,
        )
        self.moves += 1
        if self.moves <= 6:
            _log(
                "[move] hwnd=%s pid=%s from=%s to=%s class=%s title=%r"
                % (
                    hwnd,
                    _window_pid(hwnd),
                    current,
                    target,
                    _class_name(hwnd),
                    _window_title(hwnd),
                )
            )

    def _tick(self) -> None:
        self.tries += 1
        new_windows = _top_windows() - self.known

        # 日志只记「像对话框」的新窗口，避免 IME 之类的小窗口刷屏
        interesting = {
            hwnd
            for hwnd in new_windows
            if _window_rect(hwnd)[2] >= 150 and _window_rect(hwnd)[3] >= 100
        }
        if interesting != self.last_new:
            self.last_new = interesting
            for hwnd in interesting:
                left, top, width, height = _window_rect(hwnd)
                _log(
                    "[new] hwnd=%s pid=%s exe=%s class=%s visible=%s rect=(%d,%d,%dx%d) title=%r"
                    % (
                        hwnd,
                        _window_pid(hwnd),
                        _window_exe(hwnd),
                        _class_name(hwnd),
                        bool(_user32().IsWindowVisible(hwnd)),
                        left,
                        top,
                        width,
                        height,
                        _window_title(hwnd),
                    )
                )

        for hwnd in new_windows:
            self._move_if_needed(hwnd)

        # 对话框可能是复用旧窗口（不是「新」窗口），兜底之后再全量扫一遍
        if self.fallback_done and self.tries % 4 == 0:
            for hwnd in _top_windows():
                self._move_if_needed(hwnd)

        # 旧路子偶尔不弹窗：1.2 秒还没见到对话框就换官方 API 再试一次
        if (
            self.found == 0
            and not self.fallback_done
            and self.tries >= 10
            and self.fallback is not None
        ):
            self.fallback_done = True
            _log("[fallback] 1.2s 没有对话框，改用 SHOpenWithDialog")
            try:
                self.fallback()
            except Exception:  # noqa: BLE001
                pass

        if self.tries > 125:
            self.timer.stop()
            _log(
                "[stop] tries=%d found=%d moves=%d" % (self.tries, self.found, self.moves)
            )


def _watch_dialog(
    known: set[int],
    anchor_px: tuple[int, int],
    pid: int = 0,
    fallback=None,
) -> None:
    mover = _DialogMover(known, anchor_px, pid, fallback)
    _movers.append(mover)
    if len(_movers) > 5:
        _movers.pop(0)
    mover.start()


def open_with_dialog(path: str, owner_hwnd: int = 0) -> bool:
    """弹出系统的「打开方式」对话框，并把它挪到鼠标所在屏幕。

    `ShellExecuteW(..., "openas", ...)` 对已有关联的文件会直接返回
    `SE_ERR_NOASSOC(31)` 而不弹窗，所以走 shell32 的 `OpenAs_RunDLL`；
    它偶尔不弹（日志里见过），2.4 秒后自动换 `SHOpenWithDialog` 再试。
    """
    if not sys.platform.startswith("win"):
        return False
    if not path or not os.path.exists(path):
        return False
    target = os.path.normpath(path)
    anchor_px = _cursor_pos_px()
    known = _top_windows()

    def fallback() -> None:
        _open_with_dialog_api(target, owner_hwnd)

    try:
        process = QProcess()
        process.finished.connect(
            lambda *_: _launched.remove(process) if process in _launched else None
        )
        process.start("rundll32.exe", ["shell32.dll,OpenAs_RunDLL", target])
        if process.waitForStarted(3000):
            _launched.append(process)
            _watch_dialog(known, anchor_px, int(process.processId() or 0), fallback)
            return True
    except Exception:  # noqa: BLE001
        pass
    if _open_with_dialog_api(target, owner_hwnd):
        _watch_dialog(known, anchor_px)
        return True
    return False


def _open_with_dialog_api(path: str, owner_hwnd: int = 0) -> bool:
    """调 SHOpenWithDialog（Vista+ 官方 API）；它是模态的，放后台线程里等。"""
    try:
        import ctypes
        import threading
        from ctypes import wintypes

        class OpenAsInfo(ctypes.Structure):
            _fields_ = [
                ("pcszFile", wintypes.LPCWSTR),
                ("pcszClass", wintypes.LPCWSTR),
                ("oaifInFlags", ctypes.c_ulong),
            ]

        shell32 = ctypes.windll.shell32
        info = OpenAsInfo(path, None, 0x1 | 0x4)  # 允许注册 + 选择后直接打开
        owner = wintypes.HWND(int(owner_hwnd or 0))

        def run() -> None:
            try:
                shell32.SHOpenWithDialog(owner, ctypes.byref(info))
            except Exception:  # noqa: BLE001
                pass

        threading.Thread(target=run, daemon=True).start()
        return True
    except Exception:  # noqa: BLE001
        return False


def _registry_winrar() -> str:
    try:
        import winreg
    except ImportError:
        return ""
    keys = (
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WinRAR"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\WinRAR"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\WinRAR"),
    )
    for root, key in keys:
        try:
            with winreg.OpenKey(root, key) as handle:
                for name in ("exe64", "exe32"):
                    try:
                        value, _ = winreg.QueryValueEx(handle, name)
                    except FileNotFoundError:
                        continue
                    if value and Path(str(value)).is_file():
                        return str(value)
        except OSError:
            continue
    return ""


def find_winrar() -> Path | None:
    candidates = [
        _registry_winrar(),
        r"C:\Program Files\WinRAR\WinRAR.exe",
        r"C:\Program Files (x86)\WinRAR\WinRAR.exe",
    ]
    for item in candidates:
        if item and Path(item).is_file():
            return Path(item)
    return None


def find_unrar() -> Path | None:
    winrar = find_winrar()
    if winrar is not None:
        candidate = winrar.with_name("UnRAR.exe")
        if candidate.is_file():
            return candidate
    for item in (
        r"C:\Program Files\WinRAR\UnRAR.exe",
        r"C:\Program Files (x86)\WinRAR\UnRAR.exe",
    ):
        if Path(item).is_file():
            return Path(item)
    return None


def extract_command(archive: str, dest: str) -> list[str] | None:
    """返回解压命令行；没有 WinRAR / UnRAR 时返回 None。"""
    exe = find_winrar() or find_unrar()
    if exe is None:
        return None
    # WinRAR 认反斜杠，统一成 Windows 风格，避免 C:/a/b\ 这种混写
    target = os.path.normpath(dest) + os.sep
    return [str(exe), "x", "-y", "-o+", os.path.normpath(archive), target]


def start_extract(archive: str, dest: str, parent=None) -> QProcess | None:
    """后台解压；返回 QProcess（连接 finished 可知道何时结束），失败返回 None。"""
    command = extract_command(archive, dest)
    if command is None:
        return None
    try:
        os.makedirs(dest, exist_ok=True)
    except OSError:
        return None
    process = QProcess(parent)
    process.setProgram(command[0])
    process.setArguments(command[1:])
    process.start()
    return process


# ---------------------------------------------------------------- 默认程序打开
SEE_MASK_INVOKEIDLIST = 0x0000000C
SEE_MASK_FLAG_NO_UI = 0x00000400
SW_SHOWNORMAL = 1


def _shell_execute_info():
    """SHELLEXECUTEINFOW 结构；惰性定义，免得模块导入就拖 ctypes 进来。"""
    import ctypes

    class _INFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", ctypes.c_ulong),
            ("fMask", ctypes.c_ulong),
            ("hwnd", ctypes.c_void_p),
            ("lpVerb", ctypes.c_wchar_p),
            ("lpFile", ctypes.c_wchar_p),
            ("lpParameters", ctypes.c_wchar_p),
            ("lpDirectory", ctypes.c_wchar_p),
            ("nShow", ctypes.c_int),
            ("hInstApp", ctypes.c_void_p),
            ("lpIDList", ctypes.c_void_p),
            ("lpClass", ctypes.c_wchar_p),
            ("hkeyClass", ctypes.c_void_p),
            ("dwHotKey", ctypes.c_ulong),
            ("hIcon", ctypes.c_void_p),
            ("hProcess", ctypes.c_void_p),
        ]

    return _INFO


# 用 explorer.exe 代打开（照片才有「上一张 / 下一张」）；设置里可关
VIA_EXPLORER = True


def set_via_explorer(flag: bool) -> None:
    global VIA_EXPLORER
    VIA_EXPLORER = bool(flag)


def run_as_admin(path: str) -> tuple[bool, str]:
    """以管理员身份运行（ShellExecuteW 的 runas 动词，会弹 UAC）。

    返回 (是否成功, 说明)。UAC 里点「否」会拿到 1223（ERROR_CANCELLED）。
    """
    target = os.path.normpath(path)
    if not os.path.exists(target):
        return False, "文件不存在"
    if not sys.platform.startswith("win"):
        return False, "只支持 Windows"
    import ctypes

    try:
        result = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", target, None, os.path.dirname(target), 1
        )
    except Exception as exc:  # noqa: BLE001
        return False, f"启动失败：{exc}"
    if result > 32:
        _log(f"run_as_admin {target}")
        return True, "已以管理员身份启动"
    if result == 5:
        return False, "被拒绝（可能没有权限）"
    if result == 1223 or result == 0:
        return False, "在 UAC 里取消了"
    return False, f"启动失败（ShellExecute 返回 {result}）"


def open_default(path: str, via_explorer: bool | None = None) -> bool:
    """用系统默认程序打开。

    为什么绕道 explorer.exe：Windows「照片」的上一张 / 下一张不是它自己扫目录，
    而是靠激活时附带的一组「同目录文件」（UWP 的 NeighboringFiles）。只有从资源管理器
    发起才会带这组东西；我们直接 ShellExecute 时它是空的，所以箭头按了没反应
    （`os.startfile`、`ShellExecuteEx` 都一样，加了 SEE_MASK_INVOKEIDLIST 也不行）。
    让 explorer.exe 去开，等于「在资源管理器里双击」，照片才会给缩略图条。
    拿不到就依次退回 IDList 版 ShellExecuteEx 和 startfile。
    """
    target = os.path.normpath(path)
    if not os.path.exists(target):
        _log(f"open_default 目标不存在 {target}")
        return False

    if not sys.platform.startswith("win"):
        import subprocess

        try:
            subprocess.Popen(["open", target] if sys.platform == "darwin" else ["xdg-open", target])
            return True
        except Exception:  # noqa: BLE001
            return False

    import subprocess

    use_explorer = VIA_EXPLORER if via_explorer is None else bool(via_explorer)
    if use_explorer:
        # ① 资源管理器右键「打开」那条路：UWP 应用能拿到同目录文件，照片可翻页
        if open_via_shell_menu(target):
            _log(f"open_default shellmenu {target}")
            return True
        # ② 让 explorer.exe 去开（同为 shell 上下文，退一档）
        try:
            subprocess.Popen(["explorer.exe", target], close_fds=True)
            _log(f"open_default explorer  {target}")
            return True
        except Exception as exc:  # noqa: BLE001
            _log(f"open_default explorer 失败：{exc}")

    import ctypes

    try:
        info = _shell_execute_info()()
        info.cbSize = ctypes.sizeof(info)
        info.fMask = SEE_MASK_INVOKEIDLIST | SEE_MASK_FLAG_NO_UI
        info.lpVerb = "open"
        info.lpFile = target
        info.lpDirectory = os.path.dirname(target)
        info.nShow = SW_SHOWNORMAL
        if ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(info)):
            _log(f"open_default shellex  {target}")
            return True
    except Exception:  # noqa: BLE001
        pass

    try:
        os.startfile(target)  # type: ignore[attr-defined]  # noqa: S606
        _log(f"open_default startfile {target}")
        return True
    except Exception as exc:  # noqa: BLE001
        _log(f"open_default 全部失败：{exc}")
        return False


# --------------------------------------------------- 走 shell 右键菜单的「打开」
def _com_call(punk, index: int, restype, *argtypes):
    """按 vtable 下标调 COM 方法（第一个参数自动是 this）。"""
    import ctypes

    table = ctypes.cast(punk, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    prototype = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
    return prototype(table[index])


def _iid(data1: int, data2: int, data3: int, tail: bytes):
    import ctypes
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

    value = GUID()
    value.Data1 = data1
    value.Data2 = data2
    value.Data3 = data3
    for index, byte in enumerate(tail):
        value.Data4[index] = byte
    return value


CMIC_MASK_UNICODE = 0x00004000


def open_via_shell_menu(path: str, dry_run: bool = False) -> bool:
    """按资源管理器的做法打开：解析成 shell 项目，调它的「打开」动词。

    ShellExecute / explorer.exe 都只是「拿一个路径去启动程序」；这条走的是
    资源管理器右键菜单那套 IContextMenu，激活时 shell 才会把**同目录的文件**
    一起交给目标程序（UWP 的 NeighboringFiles）——「照片」的上一张 / 下一张
    就靠这个。代价是代码比 ShellExecute 长，所以失败一律退回旧路径。
    """
    if not sys.platform.startswith("win"):
        return False
    import ctypes
    from ctypes import wintypes

    class CMINVOKECOMMANDINFOEX(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("fMask", wintypes.DWORD),
            ("hwnd", wintypes.HWND),
            ("lpVerb", ctypes.c_char_p),
            ("lpParameters", ctypes.c_char_p),
            ("lpDirectory", ctypes.c_char_p),
            ("nShow", ctypes.c_int),
            ("dwHotKey", wintypes.DWORD),
            ("hIcon", wintypes.HANDLE),
            ("lpTitle", ctypes.c_char_p),
            ("lpVerbW", ctypes.c_wchar_p),
            ("lpParametersW", ctypes.c_wchar_p),
            ("lpDirectoryW", ctypes.c_wchar_p),
            ("lpTitleW", ctypes.c_wchar_p),
            ("ptInvoke", wintypes.POINT),
        ]

    shell32 = ctypes.windll.shell32
    ole32 = ctypes.windll.ole32
    folder = os.path.dirname(path) or path

    ole32.CoInitialize(None)
    pidl = ctypes.c_void_p()
    folder_obj = ctypes.c_void_p()
    child = ctypes.c_void_p()
    menu_obj = ctypes.c_void_p()
    try:
        if shell32.SHParseDisplayName(ctypes.c_wchar_p(path), None, ctypes.byref(pidl), 0, None):
            _log("shell_menu SHParseDisplayName 失败")
            return False
        iid_folder = _iid(0x000214E6, 0x0000, 0x0000, b"\xc0\x00\x00\x00\x00\x00\x00\x46")
        hr = shell32.SHBindToParent(
            pidl, ctypes.byref(iid_folder), ctypes.byref(folder_obj), ctypes.byref(child)
        )
        if hr:
            _log(f"shell_menu SHBindToParent hr={hr}")
            return False
        iid_menu = _iid(0x000214E4, 0x0000, 0x0000, b"\xc0\x00\x00\x00\x00\x00\x00\x46")
        children = (ctypes.c_void_p * 1)(child.value)
        hr = _com_call(
            folder_obj,
            10,  # IShellFolder::GetUIObjectOf
            ctypes.c_long,
            wintypes.HWND,
            ctypes.c_uint,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(type(iid_menu)),
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
        )(
            folder_obj,
            None,
            1,
            children,
            ctypes.byref(iid_menu),
            None,
            ctypes.byref(menu_obj),
        )
        if hr or not menu_obj:
            _log(f"shell_menu GetUIObjectOf hr={hr}")
            return False

        # 必须先让处理器把菜单建出来（QueryContextMenu），InvokeCommand 才认；
        # 少了这一步会一直返回 E_INVALIDARG(0x80070057)。
        user32 = ctypes.windll.user32
        hmenu = user32.CreatePopupMenu()
        try:
            qhr = _com_call(
                menu_obj,
                3,  # IContextMenu::QueryContextMenu
                ctypes.c_long,
                wintypes.HMENU,
                ctypes.c_uint,
                ctypes.c_uint,
                ctypes.c_uint,
                ctypes.c_uint,
            )(menu_obj, hmenu, 0, 1, 0x7FFF, 0)
            if dry_run:
                _log(f"shell_menu dry_run ok qhr={qhr} {path}")
                return True

            info = CMINVOKECOMMANDINFOEX()
            info.cbSize = ctypes.sizeof(info)
            info.fMask = CMIC_MASK_UNICODE
            info.hwnd = None
            info.lpVerb = b"open"
            info.lpVerbW = "open"
            info.lpDirectory = os.fsencode(folder)
            info.lpDirectoryW = folder
            info.nShow = SW_SHOWNORMAL
            hr = _com_call(
                menu_obj,
                4,  # IContextMenu::InvokeCommand
                ctypes.c_long,
                ctypes.POINTER(CMINVOKECOMMANDINFOEX),
            )(menu_obj, ctypes.byref(info))
            _log(f"shell_menu InvokeCommand hr={hr} {path}")
            return hr == 0
        finally:
            user32.DestroyMenu(hmenu)
    except Exception as exc:  # noqa: BLE001
        _log(f"shell_menu 异常：{exc}")
        return False
    finally:
        for pointer in (menu_obj, folder_obj):
            if pointer:
                try:
                    _com_call(pointer, 2, ctypes.c_ulong)(pointer)  # Release
                except Exception:  # noqa: BLE001
                    pass
        if pidl:
            ole32.CoTaskMemFree(pidl)
        ole32.CoUninitialize()
