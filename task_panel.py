"""传输任务面板：列出进行中和最近的复制/移动任务，可取消。"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QLabel,
    QProgressBar,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)


@dataclass
class TransferTask:
    label: str
    target: str
    total: int
    done: int = 0
    status: str = "进行中"
    started: float = field(default_factory=time.time)
    cancel: object | None = None  # 可选：取消回调

    @property
    def percent(self) -> int:
        return int(self.done * 100 / self.total) if self.total else 0


class TaskListDialog(QDialog):
    """非模态：开着也能继续操作主窗口。"""

    def __init__(self, window, parent=None) -> None:
        super().__init__(parent or window)
        self.window = window
        self.setWindowTitle("传输任务")
        self.resize(720, 420)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        self.info = QLabel("", self)
        self.info.setObjectName("Hint")
        layout.addWidget(self.info)

        self.table = QTableWidget(0, 5, self)
        self.table.setHorizontalHeaderLabels(["任务", "目标", "进度", "状态", "耗时"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for column in (2, 3, 4):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.table, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.reject)
        self.cancel_btn = buttons.addButton("取消选中任务", QDialogButtonBox.ButtonRole.DestructiveRole)
        self.cancel_btn.clicked.connect(self._cancel_selected)
        layout.addWidget(buttons)

        self.reload()

    # ------------------------------------------------------------------ 刷新
    def reload(self) -> None:
        tasks: list[TransferTask] = getattr(self.window, "transfer_tasks", [])
        self.table.setRowCount(len(tasks))
        active = 0
        for row, task in enumerate(tasks):
            self.table.setItem(row, 0, QTableWidgetItem(task.label))
            self.table.setItem(row, 1, QTableWidgetItem(task.target))
            bar = QProgressBar(self.table)
            bar.setRange(0, 100)
            bar.setValue(task.percent)
            bar.setTextVisible(True)
            bar.setFormat(f"{task.done}/{task.total}")
            self.table.setCellWidget(row, 2, bar)
            self.table.setItem(row, 3, QTableWidgetItem(task.status))
            elapsed = time.time() - task.started
            self.table.setItem(row, 4, QTableWidgetItem(f"{elapsed:.0f}s"))
            if task.status == "进行中":
                active += 1
        self.info.setText(f"共 {len(tasks)} 个任务，进行中 {active} 个")

    def _cancel_selected(self) -> None:
        tasks: list[TransferTask] = getattr(self.window, "transfer_tasks", [])
        rows = {index.row() for index in self.table.selectionModel().selectedRows()}
        for row in rows:
            if 0 <= row < len(tasks):
                task = tasks[row]
                if callable(task.cancel):
                    task.cancel()
                    task.status = "已取消"
        self.reload()
