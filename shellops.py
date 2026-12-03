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

from PySide6.QtCore import QObject, QPoint, QProcess, QTimer
from PySide6.QtGui import QCursor, QGuiApplication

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


BUILD = "openwith-4"  # 日志里会打出来，用来确认跑的是哪一版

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


def _move_to_anchor(hwnd: int, anchor: QPoint) -> bool:
    """把窗口挪到 anchor 所在屏幕的中间偏上。"""
    import ctypes
    from ctypes import wintypes

    user32 = _user32()
    rect = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return False
    width = rect.right - rect.left
    height = rect.bottom - rect.top
    if width <= 0 or height <= 0:
        return False

    screen = QGuiApplication.screenAt(anchor) or QGuiApplication.primaryScreen()
    if screen is None:
        return False
    area = screen.availableGeometry()
    ratio = float(screen.devicePixelRatio() or 1.0)
    left = int(area.x() * ratio)
    top = int(area.y() * ratio)
    area_w = int(area.width() * ratio)
    area_h = int(area.height() * ratio)
    x = left + max(0, (area_w - width) // 2)
    y = top + max(0, (area_h - height) // 3)
    user32.SetWindowPos(
        hwnd, None, x, y, 0, 0, SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE
    )
    return True


OPEN_WITH_TITLES = (
    "打开方式",
    "选择一个应用",
    "选择应用",
    "你要如何打开",
    "how do you want to open",
    "choose an app",
    "open with",
)

OPEN_WITH_EXES = ("openwith.exe", "rundll32.exe", "dllhost.exe")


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


def _looks_like_open_with(hwnd: int) -> bool:
    """新冒出来的窗口是不是「打开方式」对话框。

    Win7/老版本是 #32770 经典对话框；Win10 1809+ 换成 OpenWith.exe 宿主，
    标题是「选择一个应用以打开 .md 文件」，类名也不一定是 #32770。
    另有一个 16x16 的 RunDLL 隐藏桩窗口，靠尺寸门槛排掉。
    """
    left, top, width, height = _window_rect(hwnd)
    if width < 200 or height < 120:
        return False
    class_name = _class_name(hwnd)
    # Win10/11 的真实窗口：class = "Open With"、标题为空、进程 OpenWith.exe
    if class_name in ("#32770", "Open With"):
        return True
    title = _window_title(hwnd).strip()
    lowered = title.lower()
    if any(key in lowered or key in title for key in OPEN_WITH_TITLES):
        return True
    if _window_exe(hwnd) in OPEN_WITH_EXES:
        return True
    return False


def _target_pos(hwnd: int, anchor: QPoint) -> tuple[int, int] | None:
    """对话框应该出现的位置：anchor 所在屏幕的中间偏上（物理像素）。"""
    left, top, width, height = _window_rect(hwnd)
    if width <= 0 or height <= 0:
        return None

    screen = QGuiApplication.screenAt(anchor) or QGuiApplication.primaryScreen()
    if screen is None:
        return None
    area = screen.availableGeometry()
    ratio = float(screen.devicePixelRatio() or 1.0)
    area_left = int(area.x() * ratio)
    area_top = int(area.y() * ratio)
    area_w = int(area.width() * ratio)
    area_h = int(area.height() * ratio)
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
    """盯着新冒出来的窗口，把「打开方式」对话框按在鼠标所在屏幕上。"""

    def __init__(self, known: set[int], anchor: QPoint, pid: int = 0) -> None:
        super().__init__()
        self.known = known
        self.anchor = anchor
        self.pid = pid
        self.tries = 0
        self.moves = 0
        self.found = 0
        self.last_new: set[int] = set()
        self.timer = QTimer(self)
        self.timer.setInterval(120)
        self.timer.timeout.connect(self._tick)

    def start(self) -> None:
        screen = QGuiApplication.screenAt(self.anchor)
        _log(
            "[start] build=%s anchor=(%d,%d) screen=%r pid=%d"
            % (
                BUILD,
                self.anchor.x(),
                self.anchor.y(),
                screen.name() if screen else "?",
                self.pid,
            )
        )
        self.timer.start()

    def _tick(self) -> None:
        self.tries += 1
        new_windows = _top_windows() - self.known

        if new_windows != self.last_new:
            self.last_new = new_windows
            for hwnd in new_windows:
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

        candidates = [hwnd for hwnd in new_windows if _looks_like_open_with(hwnd)]
        foreground = _user32().GetForegroundWindow()
        if (
            foreground
            and foreground not in self.known
            and foreground not in candidates
            and _window_exe(foreground) not in ("pythonw.exe", "python.exe")
        ):
            # 点完「打开方式」后，对话框一般就是前台窗口；不管类名/可见性都当候选
            left, top, width, height = _window_rect(foreground)
            if width >= 120 and height >= 80:
                candidates.append(foreground)
                if self.moves == 0:
                    _log(
                        "[fg] hwnd=%s pid=%s exe=%s class=%s visible=%s rect=(%d,%d,%dx%d) title=%r"
                        % (
                            foreground,
                            _window_pid(foreground),
                            _window_exe(foreground),
                            _class_name(foreground),
                            bool(_user32().IsWindowVisible(foreground)),
                            left,
                            top,
                            width,
                            height,
                            _window_title(foreground),
                        )
                    )

        for hwnd in candidates:
            self.found += 1
            target = _target_pos(hwnd, self.anchor)
            if target is None:
                continue
            current = _window_pos(hwnd)
            if abs(current[0] - target[0]) > 4 or abs(current[1] - target[1]) > 4:
                _user32().SetWindowPos(
                    hwnd, None, target[0], target[1], 0, 0,
                    SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE,
                )
                self.moves += 1
                if self.moves <= 8:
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

        if self.tries > 125:  # 盯 15 秒：UWP 宿主启动慢的时候也够
            self.timer.stop()
            _log(
                "[stop] tries=%d found=%d moves=%d" % (self.tries, self.found, self.moves)
            )


def _watch_dialog(known: set[int], anchor: QPoint, pid: int = 0) -> None:
    mover = _DialogMover(known, anchor, pid)
    _movers.append(mover)
    if len(_movers) > 5:
        _movers.pop(0)
    mover.start()


def open_with_dialog(path: str) -> bool:
    """弹出系统的「打开方式」对话框。

    注意：`ShellExecuteW(..., "openas", ...)` 对**已有关联**的文件会直接返回
    `SE_ERR_NOASSOC(31)` 而不弹窗（这就是「点了没反应」的原因），所以这里走
    shell32 的 `OpenAs_RunDLL`——资源管理器右键「打开方式」用的同一个入口，
    Win7~Win11 都能弹出对话框。
    """
    if not sys.platform.startswith("win"):
        return False
    if not path or not os.path.exists(path):
        return False
    target = os.path.normpath(path)
    anchor = QCursor.pos()
    known = _top_windows()
    try:
        process = QProcess()
        process.finished.connect(lambda *_: _launched.remove(process) if process in _launched else None)
        process.start("rundll32.exe", ["shell32.dll,OpenAs_RunDLL", target])
        if process.waitForStarted(3000):
            _launched.append(process)
            _watch_dialog(known, anchor, int(process.processId() or 0))
            return True
    except Exception:  # noqa: BLE001
        pass
    if _open_with_dialog_api(target):
        _watch_dialog(known, anchor)
        return True
    return False


def _open_with_dialog_api(path: str) -> bool:
    """备用：直接调 SHOpenWithDialog（它是模态的，放后台线程里等）。"""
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
        threading.Thread(
            target=lambda: shell32.SHOpenWithDialog(None, ctypes.byref(info)),
            daemon=True,
        ).start()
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
