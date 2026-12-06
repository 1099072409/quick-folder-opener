"""内嵌终端面板：在窗口里跑 PowerShell / cmd，工作目录跟着当前卡片。"""

from __future__ import annotations

import os

from PySide6.QtCore import QProcess
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QToolButton,
    QVBoxLayout,
)


class TerminalPanel(QDialog):
    def __init__(self, cwd: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("终端面板")
        self.resize(820, 460)
        self.cwd = cwd if os.path.isdir(cwd) else os.path.expanduser("~")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)

        bar = QHBoxLayout()
        self.path_label = QLabel(self.cwd, self)
        self.path_label.setObjectName("Hint")
        clear_btn = QToolButton(self)
        clear_btn.setText("清屏")
        clear_btn.clicked.connect(lambda: self.output.clear())
        bar.addWidget(self.path_label, 1)
        bar.addWidget(clear_btn)
        layout.addLayout(bar)

        self.output = QPlainTextEdit(self)
        self.output.setReadOnly(True)
        self.output.setFont(QFont("Cascadia Mono", 10))
        self.output.setMaximumBlockCount(4000)
        layout.addWidget(self.output, 1)

        row = QHBoxLayout()
        self.prompt = QLabel("›", self)
        self.input = QLineEdit(self)
        self.input.setPlaceholderText("输入命令回车执行（cd 用上方的卡片目录）")
        self.input.returnPressed.connect(self.run_command)
        row.addWidget(self.prompt)
        row.addWidget(self.input, 1)
        layout.addLayout(row)

        self.process = QProcess(self)
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.readyReadStandardOutput.connect(self._read_output)
        self.process.finished.connect(lambda *_: self.output.appendPlainText(""))

        self.output.appendPlainText(f"工作目录：{self.cwd}")
        self.output.appendPlainText("提示：这是无状态执行，每条命令独立；要连续环境请用「在终端中打开此处」。")

    def set_cwd(self, path: str) -> None:
        if os.path.isdir(path):
            self.cwd = path
            self.path_label.setText(path)

    def run_command(self) -> None:
        command = self.input.text().strip()
        if not command:
            return
        self.input.clear()
        self.output.appendPlainText(f"› {command}")
        if command.lower() in ("cls", "clear"):
            self.output.clear()
            return
        self.process.setWorkingDirectory(self.cwd)
        self.process.start("cmd.exe", ["/c", command])

    def _read_output(self) -> None:
        data = self.process.readAllStandardOutput().data()
        text = data.decode("mbcs", "replace") if data else ""
        if text:
            self.output.appendPlainText(text.rstrip("\n"))

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
        super().closeEvent(event)
