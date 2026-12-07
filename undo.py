"""撤销栈：记录可逆的文件操作，Ctrl+Z 回退一步。

只收「确定能还原」的操作：重命名、移动、复制、新建文件夹。
删除进回收站不在此列（回收站里的项目要靠资源管理器还原）。
"""

from __future__ import annotations

import os
import shutil

try:
    from send2trash import send2trash
except Exception:  # noqa: BLE001
    send2trash = None


class UndoAction:
    def __init__(self, label: str, run, restore_paths=None) -> None:
        self.label = label
        self._run = run
        self._restore = restore_paths or (lambda: [])

    def undo(self) -> tuple[bool, str, list[str]]:
        try:
            message = self._run()
            return True, message or f"已撤销：{self.label}", self._restore()
        except Exception as exc:  # noqa: BLE001
            return False, f"撤销失败：{exc}", []


class UndoStack:
    def __init__(self, limit: int = 40) -> None:
        self.limit = limit
        self._items: list[UndoAction] = []

    def push(self, action: UndoAction) -> None:
        self._items.append(action)
        if len(self._items) > self.limit:
            self._items.pop(0)

    def pop(self) -> UndoAction | None:
        return self._items.pop() if self._items else None

    def peek_label(self) -> str:
        return self._items[-1].label if self._items else ""

    def labels(self) -> list[str]:
        """最近的在前，给「撤销历史」窗口用。"""
        return [item.label for item in reversed(self._items)]

    def clear(self) -> None:
        self._items.clear()

    def __len__(self) -> int:
        return len(self._items)


# ---------------------------------------------------------------- 各类动作


def rename_action(old_path: str, new_path: str) -> UndoAction:
    def run() -> str:
        if os.path.exists(old_path) and not os.path.exists(new_path):
            return "原位置已被占用，未撤销"
        os.rename(new_path, old_path)
        return f"已撤销重命名：{os.path.basename(new_path)} → {os.path.basename(old_path)}"

    return UndoAction(f"重命名 {os.path.basename(new_path)}", run, lambda: [old_path])


def batch_rename_action(pairs: list[tuple[str, str]]) -> UndoAction:
    """pairs: [(旧路径, 新路径)]，按逆序改回。"""
    def run() -> str:
        failed = 0
        for old_path, new_path in reversed(pairs):
            try:
                if os.path.exists(new_path) and not os.path.exists(old_path):
                    os.rename(new_path, old_path)
                else:
                    failed += 1
            except OSError:
                failed += 1
        tail = f"，{failed} 项失败" if failed else ""
        return f"已撤销批量重命名 {len(pairs) - failed} 项{tail}"

    return UndoAction(f"批量重命名 {len(pairs)} 项", run,
                      lambda: [old for old, _new in pairs])


def transfer_action(mapping: dict[str, str], move: bool) -> UndoAction:
    """mapping: {源路径: 目标路径}。移动→搬回去；复制→把副本删到回收站。"""
    def run() -> str:
        done = 0
        failed = 0
        for source, destination in mapping.items():
            try:
                if not os.path.exists(destination):
                    failed += 1
                    continue
                if move:
                    if os.path.exists(source):
                        failed += 1
                        continue
                    shutil.move(destination, source)
                elif send2trash is not None:
                    send2trash(destination)
                else:
                    shutil.rmtree(destination) if os.path.isdir(destination) else os.remove(destination)
                done += 1
            except Exception:  # noqa: BLE001
                failed += 1
        verb = "移动" if move else "复制"
        tail = f"，{failed} 项失败" if failed else ""
        return f"已撤销{verb} {done} 项{tail}"

    label = ("移动" if move else "复制") + f" {len(mapping)} 项"
    return UndoAction(label, run, lambda: list(mapping.keys()))


def new_folder_action(path: str) -> UndoAction:
    def run() -> str:
        if os.path.isdir(path):
            if send2trash is not None:
                send2trash(path)
            else:
                os.rmdir(path)
        return f"已撤销新建：{os.path.basename(path)}"

    return UndoAction(f"新建 {os.path.basename(path)}", run,
                      lambda: [os.path.dirname(path)])
