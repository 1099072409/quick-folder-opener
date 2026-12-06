"""计划同步：生成 robocopy 脚本并注册 Windows 计划任务（每天定时镜像）。"""

from __future__ import annotations

import os
import subprocess

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTimeEdit,
    QVBoxLayout,
)

TASK_NAME = "QuickFolderOpener_Sync"


def _userdata_dir() -> str:
    from store import DATA_DIR

    return str(DATA_DIR)


def script_path() -> str:
    return os.path.join(_userdata_dir(), "sync_task.cmd")


def write_script(source: str, target: str) -> str:
    path = script_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="mbcs", errors="replace") as handle:
        handle.write("@echo off\r\n")
        handle.write(f'robocopy "{source}" "{target}" /MIR /R:1 /W:1 /NFL /NDL /NP\r\n')
    return path


def task_exists() -> bool:
    try:
        result = subprocess.run(
            ["schtasks", "/Query", "/TN", TASK_NAME],
            capture_output=True,
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def register(source: str, target: str, time_text: str) -> tuple[bool, str]:
    script = write_script(source, target)
    try:
        result = subprocess.run(
            [
                "schtasks", "/Create", "/F",
                "/TN", TASK_NAME,
                "/SC", "DAILY",
                "/ST", time_text,
                "/TR", f'"{script}"',
            ],
            capture_output=True,
            timeout=25,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        message = (result.stdout or result.stderr or b"").decode("mbcs", "replace").strip()
        return result.returncode == 0, message
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)


def unregister() -> bool:
    try:
        result = subprocess.run(
            ["schtasks", "/Delete", "/TN", TASK_NAME, "/F"],
            capture_output=True,
            timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


class SyncScheduleDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("计划同步（robocopy /MIR）")
        self.resize(560, 320)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(10)

        layout.addWidget(QLabel("源目录", self))
        row1 = QHBoxLayout()
        self.source = QLineEdit(self)
        pick1 = QPushButton("选择…", self)
        pick1.clicked.connect(lambda: self._pick(self.source))
        row1.addWidget(self.source, 1)
        row1.addWidget(pick1)
        layout.addLayout(row1)

        layout.addWidget(QLabel("目标目录（会被镜像成源目录的样子）", self))
        row2 = QHBoxLayout()
        self.target = QLineEdit(self)
        pick2 = QPushButton("选择…", self)
        pick2.clicked.connect(lambda: self._pick(self.target))
        row2.addWidget(self.target, 1)
        row2.addWidget(pick2)
        layout.addLayout(row2)

        row3 = QHBoxLayout()
        row3.addWidget(QLabel("每天执行时间", self))
        self.time_edit = QTimeEdit(self)
        self.time_edit.setDisplayFormat("HH:mm")
        from PySide6.QtCore import QTime

        self.time_edit.setTime(QTime(3, 0))
        row3.addWidget(self.time_edit)
        row3.addStretch(1)
        self.state = QLabel("", self)
        self.state.setObjectName("Hint")
        row3.addWidget(self.state)
        layout.addLayout(row3)

        self.info = QLabel("", self)
        self.info.setObjectName("Hint")
        self.info.setWordWrap(True)
        layout.addWidget(self.info)
        layout.addStretch(1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.rejected.connect(self.reject)
        self.save_btn = buttons.addButton("保存计划", QDialogButtonBox.ButtonRole.AcceptRole)
        self.save_btn.clicked.connect(self.save)
        self.remove_btn = buttons.addButton("删除计划", QDialogButtonBox.ButtonRole.DestructiveRole)
        self.remove_btn.clicked.connect(self.remove)
        layout.addWidget(buttons)

        self.state.setText("当前状态：已注册" if task_exists() else "当前状态：未注册")

    def _pick(self, edit: QLineEdit) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择目录")
        if folder:
            edit.setText(folder)

    def save(self) -> None:
        source = self.source.text().strip()
        target = self.target.text().strip()
        if not (os.path.isdir(source) and os.path.isdir(target)):
            self.info.setText("源目录和目标目录都必须是已存在的文件夹")
            return
        ok, message = register(source, target, self.time_edit.time().toString("HH:mm"))
        self.info.setText(
            "已注册计划任务，每天 " + self.time_edit.time().toString("HH:mm") + " 执行"
            if ok
            else f"注册失败：{message[:200]}"
        )
        if ok:
            self.state.setText("当前状态：已注册")

    def remove(self) -> None:
        ok = unregister()
        self.info.setText("已删除计划任务" if ok else "删除失败（可能本来就不存在）")
        self.state.setText("当前状态：已注册" if task_exists() else "当前状态：未注册")
