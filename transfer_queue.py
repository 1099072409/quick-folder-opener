"""传输队列：把复制/移动排成串行，避免同时拷多个大目录把磁盘打满。

队列只负责「什么时候开始」，具体拷贝仍由 dnd 里的 worker 干；
因此暂停只影响排队中的任务，正在跑的那个用原来的取消按钮停。
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QObject, Signal


@dataclass
class QueueJob:
    label: str
    target: str
    total: int
    runner: object  # callable(job) -> None，执行完必须调用 queue.finish(job)
    status: str = "排队中"
    done: int = 0
    cancelled: bool = False


class TransferQueue(QObject):
    changed = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.jobs: list[QueueJob] = []
        self.running: QueueJob | None = None
        self.paused = False

    # ------------------------------------------------------------------ 提交
    def submit(self, label: str, target: str, total: int, runner) -> QueueJob:
        job = QueueJob(label=label, target=target, total=max(1, total), runner=runner)
        self.jobs.append(job)
        self.changed.emit()
        self._pump()
        return job

    def _pump(self) -> None:
        if self.paused or self.running is not None:
            return
        while self.jobs:
            job = self.jobs.pop(0)
            if job.cancelled:
                continue
            self.running = job
            job.status = "进行中"
            self.changed.emit()
            try:
                job.runner(job)
            except Exception:  # noqa: BLE001
                self.finish(job)
            return

    # ------------------------------------------------------------------ 状态
    def finish(self, job: QueueJob) -> None:
        if self.running is job:
            self.running = None
        if job.cancelled:
            job.status = "已取消"
        elif job.status == "进行中":
            job.status = "完成"
        self.changed.emit()
        self._pump()

    def pause(self) -> None:
        self.paused = True
        self.changed.emit()

    def resume(self) -> None:
        self.paused = False
        self.changed.emit()
        self._pump()

    def cancel(self, job: QueueJob) -> bool:
        """排队中的任务直接取消；正在跑的返回 False，交给原取消按钮处理。"""
        if job is self.running:
            return False
        job.cancelled = True
        job.status = "已取消"
        if job in self.jobs:
            self.jobs.remove(job)
        self.changed.emit()
        return True

    @property
    def pending(self) -> int:
        return len(self.jobs)
