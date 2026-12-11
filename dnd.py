"""卡片间拖拽：把一个卡片里的文件/文件夹拖到另一个卡片。

规则：
- 卡片之间拖：默认复制，按住 Shift = 移动；
- 拖到某个文件夹行上 = 放进那个子文件夹，否则放进当前目录；
- 从资源管理器拖**文件夹**进来 = 直接开成新标签（不复制），按住 Ctrl 才复制到当前卡片；
- 从资源管理器拖**文件**进来 = 复制到当前卡片（Shift = 移动）。

复制/移动放在后台线程执行，避免大文件夹把界面卡死；期间显示忙碌进度框。
"""

from __future__ import annotations

import os
import time
import threading

from PySide6.QtCore import QEvent, QObject, QThread, QTimer, Qt, Signal
from PySide6.QtWidgets import QAbstractItemView, QProgressDialog

import undo
from selectdrag import SelectDragFilter

import clipboard_win
import fileops

_DND_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "userdata", "dnd.log")


def _log(text: str) -> None:
    """拖放诊断：出问题时看这个文件就知道卡在哪一步。"""
    try:
        os.makedirs(os.path.dirname(_DND_LOG), exist_ok=True)
        if os.path.exists(_DND_LOG) and os.path.getsize(_DND_LOG) > 200_000:
            with open(_DND_LOG, encoding="utf-8") as handle:
                tail = handle.readlines()[-300:]
            with open(_DND_LOG, "w", encoding="utf-8") as handle:
                handle.writelines(tail)
        with open(_DND_LOG, "a", encoding="utf-8") as handle:
            handle.write(f"{time.strftime('%H:%M:%S')} {text}\n")
    except OSError:
        pass


class _TransferWorker(QThread):
    done = Signal(object)
    progress = Signal(int, int)  # (已完成项数, 总项数)

    def __init__(
        self, paths: list[str], target: str, move: bool, parent=None, conflict: str = "rename"
    ) -> None:
        super().__init__(parent)
        self.paths = list(paths)
        self.target = target
        self.move = move
        self.conflict = conflict
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:  # noqa: D102
        try:
            result = fileops.paste_paths(
                self.paths,
                self.target,
                cut=self.move,
                should_cancel=self._cancel_event.is_set,
                on_item=lambda done, total: self.progress.emit(done, total),
                conflict=self.conflict,
            )
        except Exception as exc:  # noqa: BLE001
            result = {
                "copied": 0,
                "moved": 0,
                "errors": [str(exc)],
                "mapping": {},
                "cancelled": False,
            }
        self.done.emit(result)


class PaneDropFilter(QObject):
    def __init__(self, window, tile, view=None) -> None:
        super().__init__(tile)
        self.window = window
        self.tile = tile
        self.view = view or tile.view
        self._worker: _TransferWorker | None = None
        self._progress: QProgressDialog | None = None

    # ------------------------------------------------------------------ 工具
    @staticmethod
    def _paths(mime) -> list[str]:
        if not mime.hasUrls():
            return []
        return [url.toLocalFile() for url in mime.urls() if url.isLocalFile()]

    @staticmethod
    def _action(event) -> Qt.DropAction:
        if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            return Qt.DropAction.MoveAction
        return Qt.DropAction.CopyAction

    def _target_dir(self, pos) -> str:
        view = self.view
        index = view.indexAt(pos)
        if index.isValid():
            source = self.tile._proxy.mapToSource(index)
            path = self.tile._model.filePath(source)
            if path and os.path.isdir(path):
                return path
        return self.tile.current_path

    def _busy(self) -> bool:
        return self._worker is not None and self._worker.isRunning()

    @staticmethod
    def _same_dir_filter(paths: list[str], target: str) -> tuple[list[str], int]:
        """把"本来就在目标目录里"的项挑出去，返回 (要处理的, 跳过的数量)。

        防止多选后手一抖又拖回同一个文件夹，平白生成一堆 `(1)` 副本。
        """
        target_key = os.path.normcase(os.path.normpath(target))
        keep: list[str] = []
        skipped = 0
        for path in paths:
            item_key = os.path.normcase(os.path.normpath(path))
            parent_key = os.path.normcase(os.path.normpath(os.path.dirname(path)))
            if item_key == target_key or parent_key == target_key:
                skipped += 1
            else:
                keep.append(path)
        return keep, skipped

    # ------------------------------------------------------------------ 事件
    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        etype = event.type()
        if etype in (QEvent.Type.DragEnter, QEvent.Type.DragMove):
            if self._paths(event.mimeData()):
                event.setDropAction(self._action(event))
                event.accept()
            else:
                event.ignore()
            return True

        if etype == QEvent.Type.Drop:
            paths = self._paths(event.mimeData())
            _log(f"drop n={len(paths)} target_view={self.view.objectName() or 'list'} "
                 f"tile={os.path.basename(self.tile.current_path)}")
            if not paths:
                event.ignore()
                return True
            if self._busy():
                _log("drop 被拒：上一个传输还没结束")
                self.window.status.showMessage("上一个拖放还在处理中，请稍候…", 3000)
                event.ignore()
                return True

            modifiers = event.modifiers()
            external = event.source() is None
            all_dirs = all(os.path.isdir(p) for p in paths)
            plain = not (modifiers & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier))

            # 从资源管理器拖文件夹进来：默认当“打开”，不是复制
            if external and all_dirs and plain:
                self._open_as_tabs(paths)
                event.setDropAction(Qt.DropAction.LinkAction)
                event.accept()
                return True

            action = self._action(event)
            target = self._target_dir(event.position().toPoint())
            paths, skipped = self._same_dir_filter(paths, target)
            if not paths:
                self.window.status.showMessage("源和目标在同一个文件夹，未做改动", 3000)
                event.ignore()
                return True
            if skipped:
                self.window.status.showMessage(f"跳过 {skipped} 个（已在目标文件夹里）", 3000)
            ok = self._start_transfer(paths, target, action)
            _log(f"transfer start={ok} n={len(paths)} action={action.name} target={target}")
            event.setDropAction(action)
            event.accept()
            return True
        return False

    def _open_as_tabs(self, paths: list[str]) -> None:
        opener = getattr(self.window, "open_folders_as_new_group", None)
        if opener is not None:
            opener(paths)
        else:
            for path in paths:
                self.window.add_folder(path, activate=False)
        self.window.status.showMessage(f"已新建组并打开 {len(paths)} 个文件夹", 3000)

    # ------------------------------------------------------------------ 传输
    def _on_progress(self, done: int, total: int) -> None:
        task = getattr(self, "_task", None)
        if task is not None:
            task.done = done
            task.total = max(1, total)
        if self._progress is None:
            return
        self._progress.setMaximum(max(1, total))
        self._progress.setValue(done)
        elapsed = max(0.001, time.time() - getattr(self, "_started_at", time.time()))
        speed = done / elapsed
        remain = (total - done) / speed if speed > 0 else 0
        self._progress.setLabelText(
            f"已处理 {done}/{total} 项 · {speed:.1f} 项/秒 · 剩余约 {remain:.0f} 秒"
        )

    def _start_transfer(
        self,
        paths: list[str],
        target: str,
        action: Qt.DropAction,
        clear_clipboard: bool = False,
        conflict: str = "rename",
    ) -> bool:
        if getattr(self.tile, "locked", False):
            self.window.status.showMessage("目标卡片已上锁，先点 🔒 解锁再放文件", 3000)
            return False
        move = action == Qt.DropAction.MoveAction
        verb = "移动" if move else "复制"
        queue = getattr(self.window, "transfer_queue", None)
        if queue is not None:
            job = queue.submit(
                f"{verb} {len(paths)} 项",
                target,
                len(paths),
                lambda j: self._launch_transfer(
                    j, paths, target, action, clear_clipboard, conflict
                ),
            )
            position = queue.pending
            tail = f"，前面还有 {position} 个任务" if position else ""
            self.window.status.showMessage(f"已加入传输队列：{job.label}{tail}", 3500)
            self._queue_job = job
            return True
        return self._launch_transfer(None, paths, target, action, clear_clipboard, conflict)

    def _launch_transfer(
        self,
        job,
        paths: list[str],
        target: str,
        action: Qt.DropAction,
        clear_clipboard: bool = False,
        conflict: str = "rename",
    ) -> bool:
        if self._busy():
            self.window.status.showMessage("上一个文件操作还在进行中，请稍候…", 3000)
            if job is not None:
                queue = getattr(self.window, "transfer_queue", None)
                if queue is not None:
                    queue.finish(job)
            return False
        move = action == Qt.DropAction.MoveAction
        verb = "移动" if move else "复制"
        name = os.path.basename(target.rstrip("\\/")) or target
        self._progress = QProgressDialog(
            f"正在{verb} {len(paths)} 项到「{name}」…",
            "取消",
            0,
            len(paths),
            self.window,
        )
        self._progress.setValue(0)
        self._progress.setWindowTitle("文件操作")
        self._progress.setWindowModality(Qt.WindowModality.WindowModal)
        self._progress.setMinimumDuration(250)
        self._progress.setAutoClose(False)
        self._progress.setAutoReset(False)
        self._started_at = time.time()
        self._progress.canceled.connect(self._cancel_transfer)
        self._progress.show()

        worker = _TransferWorker(paths, target, move, self.window, conflict)
        self._task = None
        register = getattr(self.window, "register_transfer", None)
        if callable(register):
            self._task = register(
                f"{verb} {len(paths)} 项", target, len(paths), cancel=worker.cancel
            )
        worker.progress.connect(self._on_progress)
        worker.done.connect(
            lambda result: self._finish(
                result, worker, target, move, clear_clipboard, job
            )
        )
        self._worker = worker
        worker.start()
        return True

    def _cancel_transfer(self) -> None:
        if self._worker is None:
            return
        self._worker.cancel()
        self.window.status.showMessage("正在取消，请稍候…", 3000)

    def _finish(
        self,
        result: dict,
        worker: _TransferWorker,
        target: str,
        move: bool,
        clear_clipboard: bool = False,
        job=None,
    ) -> None:
        self._worker = None
        if self._progress is not None:
            try:
                self._progress.canceled.disconnect(self._cancel_transfer)
            except (RuntimeError, TypeError):
                pass
            self._progress.close()
            self._progress.deleteLater()
            self._progress = None
        queue = getattr(self.window, "transfer_queue", None)
        if queue is not None and job is not None:
            queue.finish(job)
        worker.quit()
        worker.wait(500)
        worker.deleteLater()

        try:
            self.tile.refresh()
        except RuntimeError:
            return
        mapping = result.get("mapping", {}) or {}
        if mapping and not result.get("cancelled"):
            try:
                self.window.undo_stack.push(undo.transfer_action(mapping, move))
            except Exception:  # noqa: BLE001
                pass
        new_paths = list(mapping.values())
        if new_paths:
            QTimer.singleShot(450, lambda: self._select(new_paths))
        # 窗口不在前台时冒个气泡，免得用户以为没动静
        notifier = getattr(self.window, "notify", None)
        if callable(notifier) and mapping and not self.window.isActiveWindow():
            verb = "移动" if move else "复制"
            tail = f"，跳过 {result.get('skipped', 0)} 项" if result.get("skipped") else ""
            notifier(f"{verb}完成", f"{len(mapping)} 项 → {os.path.basename(target.rstrip(chr(92) + '/')) or target}{tail}")
        if mapping:
            try:
                import audit

                audit.record(
                    "移动" if move else "复制",
                    list(mapping.keys()),
                    detail=(
                        f"跳过 {result.get('skipped', 0)} 项"
                        if result.get("skipped")
                        else ("覆盖 %d 项" % result["overwritten"] if result.get("overwritten") else "")
                    ),
                    target=target,
                )
            except Exception:  # noqa: BLE001
                pass

        queue = getattr(self.window, "transfer_queue", None)
        if queue is not None and job is not None:
            queue.finish(job)
        task = getattr(self, "_task", None)
        if task is not None:
            task.done = task.total
            task.status = "已取消" if result.get("cancelled") else (
                "完成（有错误）" if result.get("errors") else "完成"
            )
        count = result.get("copied", 0) + result.get("moved", 0)
        if (
            clear_clipboard
            and move
            and not result.get("cancelled")
            and not result.get("errors")
        ):
            clipboard_win.clear_if_unchanged(worker.paths)
        verb = "移动" if move else "复制"
        name = os.path.basename(target.rstrip("\\/")) or target
        if result.get("cancelled"):
            message = f"已取消，完成 {count} 项"
        else:
            message = f"已{verb} {count} 项到「{name}」"
        errors = result.get("errors") or []
        if errors:
            message += f"（{len(errors)} 项失败）"
        self.window.status.showMessage(message, 4500)
        if errors:
            self.window.status.showMessage(errors[0], 6000)

    def _select(self, paths: list[str]) -> None:
        try:
            self.tile.select_paths(paths)
        except RuntimeError:
            pass


class _CloseGuard(QObject):
    """有传输在跑时阻止关窗，避免 QThread 被销毁。"""

    def __init__(self, window) -> None:
        super().__init__(window)
        self.window = window

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.Close:
            for tile in list(getattr(self.window, "tiles", [])):
                try:
                    drop_filter = getattr(tile, "_dnd_filter", None)
                    if drop_filter is not None and drop_filter._busy():
                        self.window.status.showMessage(
                            "正在复制/移动文件，请等完成后再关闭", 4000
                        )
                        event.ignore()
                        return True
                except RuntimeError:
                    continue
        return False


def install_pane_dnd(window, tile) -> None:
    """让某个卡片支持拖入/拖出 + 左键框选。

    列表视图和缩略图视图各装一份：只装列表的话，切到缩略图就拖不动了。
    """
    views = [tile.view]
    grid_view = getattr(tile, "grid_view", None)
    if grid_view is not None:
        views.append(grid_view)

    drop_filters = []
    select_filters = []
    for view in views:
        # 关掉 Qt 内置拖拽：否则拖文件行就变成"拖文件"，无法在条目上框选。
        # 拖出由 SelectDragFilter 在指针离开视图时自己发起 QDrag。
        view.setDragEnabled(False)
        view.setAcceptDrops(True)
        view.setDragDropMode(QAbstractItemView.DragDropMode.DropOnly)
        view.setDefaultDropAction(Qt.DropAction.CopyAction)
        view.setDropIndicatorShown(True)
        drop_filter = PaneDropFilter(window, tile, view)
        view.viewport().installEventFilter(drop_filter)
        drop_filters.append(drop_filter)

        select_filter = SelectDragFilter(tile, view)
        view.viewport().installEventFilter(select_filter)
        select_filters.append(select_filter)

    tile._dnd_filter = drop_filters[0]   # 兼容旧代码：取主视图那份
    tile._dnd_filters = drop_filters
    tile._select_drag = select_filters[0]
    tile._select_drags = select_filters


def install_all(window) -> None:
    """给当前所有卡片装拖放，并让后续新建的卡片自动装上。"""
    if getattr(window, "_dnd_installed", False):
        return
    window._dnd_installed = True
    original_add = window.add_folder

    def add_folder_with_dnd(path, activate=True):
        before = len(window.tiles)
        result = original_add(path, activate)
        for tile in window.tiles[before:]:
            install_pane_dnd(window, tile)
        return result

    window.add_folder = add_folder_with_dnd
    for tile in window.tiles:
        install_pane_dnd(window, tile)
    window._dnd_close_guard = _CloseGuard(window)
    window.installEventFilter(window._dnd_close_guard)
