"""单实例：第二次启动不再开新进程，而是把路径交给已经开着的那个窗口。

以前从资源管理器右键「用本程序打开」，每点一次就多一个进程，最后任务栏一排
图标。现在第一次启动时挂一个本地命名管道当服务端，后续启动只做一件事：
把目标路径发过去，然后自己退出。

用 QLocalServer / QLocalSocket（Windows 下就是命名管道），不依赖网络端口。
"""

from __future__ import annotations

import ctypes
import os

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

SERVER_NAME = "QuickFolderOpener-ipc-v1"
MUTEX_NAME = "QuickFolderOpener-mutex-v1"
_TIMEOUT_MS = 1200
_ERROR_ALREADY_EXISTS = 183

# 互斥体句柄必须活到进程结束，否则锁会被提前释放
_mutex_handle = None


def acquire_mutex() -> bool:
    """抢一个进程级互斥体。True = 我是主实例；False = 已经有一个在跑。

    为什么不用 QLocalServer.listen() 判断：Windows 下命名管道可以有多个
    同名实例，第二个 listen() 照样返回 True（实测如此），单靠它会漏判。
    """
    global _mutex_handle
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
        handle = kernel32.CreateMutexW(None, 0, MUTEX_NAME)
        already = ctypes.get_last_error() == _ERROR_ALREADY_EXISTS
        if not handle:
            return True  # 拿不到句柄就当主实例，宁可多开也别打不开
        if already:
            return False
        _mutex_handle = handle
        return True
    except OSError:
        return True


class SingleInstance(QObject):
    """服务端。`listen()` 成功说明自己是主实例。"""

    pathReceived = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._server: QLocalServer | None = None

    def listen(self) -> bool:
        """抢占服务名。返回 False 表示已经有实例在跑。"""
        server = QLocalServer(self)
        # 同用户会话内可见即可，不需要跨用户
        server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        if not server.listen(SERVER_NAME):
            server.deleteLater()
            return False
        server.newConnection.connect(self._on_connection)
        self._server = server
        return True

    def close(self) -> None:
        if self._server is not None:
            self._server.close()
            self._server = None
        QLocalServer.removeServer(SERVER_NAME)

    def _on_connection(self) -> None:
        if self._server is None:
            return
        while self._server.hasPendingConnections():
            socket = self._server.nextPendingConnection()
            if socket is None:
                continue
            socket.readyRead.connect(lambda s=socket: self._read(s))
            socket.disconnected.connect(socket.deleteLater)
            if socket.bytesAvailable():
                self._read(socket)

    def _read(self, socket: QLocalSocket) -> None:
        payload = bytes(socket.readAll()).decode("utf-8", "replace").strip()
        socket.disconnectFromServer()
        if payload:
            self.pathReceived.emit(payload)


def notify(path: str) -> bool:
    """把路径发给已经运行的实例。返回是否送达。"""
    if not path:
        return False
    socket = QLocalSocket()
    socket.connectToServer(SERVER_NAME)
    if not socket.waitForConnected(_TIMEOUT_MS):
        return False
    socket.write(os.path.abspath(path).encode("utf-8"))
    socket.flush()
    socket.waitForBytesWritten(_TIMEOUT_MS)
    socket.disconnectFromServer()
    return True
