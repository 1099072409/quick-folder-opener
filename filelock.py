"""查文件被谁占用：用 Windows 的 Restart Manager（任务管理器「结束进程」用的同一套）。"""

from __future__ import annotations

import ctypes
import os
from ctypes import wintypes

RmStartSession = ctypes.windll.rstrtmgr.RmStartSession
RmRegisterResources = ctypes.windll.rstrtmgr.RmRegisterResources
RmGetList = ctypes.windll.rstrtmgr.RmGetList
RmEndSession = ctypes.windll.rstrtmgr.RmEndSession

CCH_RM_MAX_APP_NAME = 255
CCH_RM_MAX_SVC_NAME = 63
ERROR_MORE_DATA = 234


class RM_UNIQUE_PROCESS(ctypes.Structure):
    _fields_ = [
        ("dwProcessId", wintypes.DWORD),
        ("ProcessStartTime", wintypes.FILETIME),
    ]


class RM_PROCESS_INFO(ctypes.Structure):
    _fields_ = [
        ("Process", RM_UNIQUE_PROCESS),
        ("strAppName", wintypes.WCHAR * (CCH_RM_MAX_APP_NAME + 1)),
        ("strServiceShortName", wintypes.WCHAR * (CCH_RM_MAX_SVC_NAME + 1)),
        ("ApplicationType", ctypes.c_int),
        ("AppStatus", wintypes.ULONG),
        ("TSSessionId", wintypes.DWORD),
        ("bRestartable", wintypes.BOOL),
    ]


def who_locks(path: str) -> list[str]:
    """返回占用该文件的进程名；没有占用或调用失败返回空列表。"""
    if not os.path.exists(path):
        return []
    session = wintypes.DWORD()
    key = ctypes.create_unicode_buffer(64)
    if RmStartSession(ctypes.byref(session), 0, key) != 0:
        return []
    try:
        target = ctypes.c_wchar_p(path)
        if RmRegisterResources(session, 1, ctypes.byref(target), 0, None, 0, None) != 0:
            return []

        needed = wintypes.UINT(0)
        count = wintypes.UINT(0)
        reasons = wintypes.DWORD(0)
        array = (RM_PROCESS_INFO * 8)()
        result = RmGetList(
            session, ctypes.byref(needed), ctypes.byref(count), array, ctypes.byref(reasons)
        )
        if result == ERROR_MORE_DATA:
            array = (RM_PROCESS_INFO * max(1, needed.value))()
            count = wintypes.UINT(needed.value)
            result = RmGetList(
                session, ctypes.byref(needed), ctypes.byref(count), array, ctypes.byref(reasons)
            )
        if result != 0:
            return []
        names = []
        for index in range(count.value):
            info = array[index]
            app = info.strAppName or ""
            pid = info.Process.dwProcessId
            names.append(f"{app}（PID {pid}）" if app else f"PID {pid}")
        return names
    except OSError:
        return []
    finally:
        RmEndSession(session)
