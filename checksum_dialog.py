"""文件校验：算 SHA256 / MD5，两个文件可直接比对。"""

from __future__ import annotations

import hashlib
import os

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from fileops import format_size

CHUNK = 1 << 20


class HashWorker(QThread):
    progress = Signal(int, int)   # (已完成文件数, 总数)
    done = Signal(list)           # [(路径, 算法, 摘要, 字节数)]

    def __init__(self, paths: list[str], algorithm: str, parent=None) -> None:
        super().__init__(parent)
        self.paths = paths
        self.algorithm = algorithm
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def run(self) -> None:  # noqa: D102
        results = []
        for index, path in enumerate(self.paths, 1):
            if self._stop:
                break
            digest = hashlib.new(self.algorithm)
            size = 0
            try:
                with open(path, "rb") as handle:
                    while True:
                        chunk = handle.read(CHUNK)
                        if not chunk:
                            break
                        digest.update(chunk)
                        size += len(chunk)
            except OSError as exc:
                results.append((path, self.algorithm, f"读取失败：{exc}", 0))
                self.progress.emit(index, len(self.paths))
                continue
            results.append((path, self.algorithm, digest.hexdigest(), size))
            self.progress.emit(index, len(self.paths))
        self.done.emit(results)


class ChecksumDialog(QDialog):
    def __init__(self, paths: list[str], parent=None) -> None:
        super().__init__(parent)
        self.paths = [p for p in paths if os.path.isfile(p)]
        self.worker: HashWorker | None = None
        self.results: list[tuple[str, str, str, int]] = []
        self.setWindowTitle("文件校验")
        self.resize(760, 480)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(8)
        self.algo = QComboBox(self)
        self.algo.addItems(["sha256", "md5", "sha1"])
        top.addWidget(QLabel("算法", self))
        top.addWidget(self.algo)
        self.calc_btn = QPushButton("开始计算", self)
        self.calc_btn.clicked.connect(self.start)
        top.addWidget(self.calc_btn)
        self.copy_btn = QPushButton("复制结果", self)
        self.copy_btn.clicked.connect(self.copy_result)
        self.copy_btn.setEnabled(False)
        top.addWidget(self.copy_btn)
        top.addStretch(1)
        self.info = QLabel("", self)
        self.info.setObjectName("Hint")
        top.addWidget(self.info)
        layout.addLayout(top)

        self.output = QPlainTextEdit(self)
        self.output.setReadOnly(True)
        layout.addWidget(self.output, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.reject)
        layout.addWidget(buttons)

        self.output.setPlainText(
            f"共 {len(self.paths)} 个文件\n点「开始计算」生成校验值"
            + ("\n\n提示：两个文件会直接比对结果。" if len(self.paths) == 2 else "")
        )

    def start(self) -> None:
        if not self.paths:
            self.info.setText("没有可计算的文件")
            return
        self.calc_btn.setEnabled(False)
        self.info.setText("计算中…")
        self.worker = HashWorker(self.paths, self.algo.currentText(), self)
        self.worker.progress.connect(
            lambda done, total: self.info.setText(f"计算中… {done}/{total}")
        )
        self.worker.done.connect(self._on_done)
        self.worker.start()

    def _on_done(self, results: list) -> None:
        self.results = results
        self.calc_btn.setEnabled(True)
        self.copy_btn.setEnabled(True)
        lines = []
        for path, algorithm, digest, size in results:
            lines.append(f"{os.path.basename(path)}")
            lines.append(f"  路径　{path}")
            lines.append(f"  大小　{format_size(size)}")
            lines.append(f"  {algorithm.upper()}　{digest}")
            lines.append("")
        if len(results) == 2:
            same = results[0][2] == results[1][2]
            lines.append("比对结果：" + ("一致 ✓" if same else "不一致 ✗"))
            self.info.setText("一致 ✓" if same else "不一致 ✗")
        else:
            self.info.setText(f"完成 {len(results)} 个文件")
        self.output.setPlainText("\n".join(lines))

    def copy_result(self) -> None:
        QApplication.clipboard().setText(self.output.toPlainText())
        self.info.setText("已复制到剪贴板")

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.worker is not None and self.worker.isRunning():
            self.worker.stop()
            self.worker.wait(1200)
        super().closeEvent(event)
