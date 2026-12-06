"""命令面板：Ctrl+P 模糊搜所有命令，回车执行。

功能多了以后入口会散，这里给一个统一入口——不用记菜单在哪。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QDialog,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
)


class CommandPalette(QDialog):
    def __init__(self, commands: list[tuple[str, str, object]], parent=None) -> None:
        """commands: [(标题, 快捷键提示, 回调)]"""
        super().__init__(parent)
        self.commands = commands
        self.filtered = list(commands)
        self.setWindowTitle("命令面板")
        self.resize(560, 420)
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(6)

        self.input = QLineEdit(self)
        self.input.setPlaceholderText("输入命令关键字，回车执行…")
        self.input.textChanged.connect(self._filter)
        self.input.returnPressed.connect(self._run_current)
        layout.addWidget(self.input)

        self.list = QListWidget(self)
        self.list.setFont(QFont("Microsoft YaHei UI", 10))
        self.list.itemActivated.connect(lambda _item: self._run_current())
        layout.addWidget(self.list, 1)

        self._filter("")
        self.input.setFocus()

    def _filter(self, text: str) -> None:
        text = text.strip().lower()
        self.list.clear()
        if text:
            def score(title: str) -> int:
                lowered = title.lower()
                if lowered.startswith(text):
                    return 0
                if text in lowered:
                    return 1
                # 子序列匹配："bjj" 能匹配 "备份与恢复"
                it = iter(lowered)
                return 2 if all(ch in it for ch in text) else 99

            scored = [(score(title), title, hint, cb) for title, hint, cb in self.commands]
            scored = [item for item in scored if item[0] < 99]
            scored.sort(key=lambda item: (item[0], item[1]))
            self.filtered = [(title, hint, cb) for _s, title, hint, cb in scored]
        else:
            self.filtered = list(self.commands)

        for title, hint, _cb in self.filtered:
            label = f"{title}    {hint}" if hint else title
            QListWidgetItem(label, self.list)
        if self.list.count():
            self.list.setCurrentRow(0)

    def _run_current(self) -> None:
        row = self.list.currentRow()
        if 0 <= row < len(self.filtered):
            _title, _hint, callback = self.filtered[row]
            self.accept()
            try:
                callback()
            except Exception:  # noqa: BLE001
                pass

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Down:
            self.list.setCurrentRow(min(self.list.currentRow() + 1, self.list.count() - 1))
            event.accept()
            return
        if event.key() == Qt.Key.Key_Up:
            self.list.setCurrentRow(max(self.list.currentRow() - 1, 0))
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape:
            self.reject()
            return
        super().keyPressEvent(event)
