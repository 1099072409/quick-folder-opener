"""粘贴冲突对话框：目标目录已有同名项时，问一句怎么办。

三种处理方式，对应资源管理器那套语义：

- **覆盖**：先删目标再写，原文件没了
- **跳过**：这一项不动，其余继续
- **保留两者**：自动加 (1)(2)，两边都在

勾上"记住"会写进 state.json，之后不再问。
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPushButton,
    QVBoxLayout,
)

MAX_LISTED = 12


class ConflictDialog(QDialog):
    def __init__(self, names: list[str], target_dir: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("同名文件")
        self.resize(520, 360)
        self.policy = "skip"
        self.remember = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 12)
        layout.setSpacing(10)

        head = QLabel(
            f"目标文件夹里已经有 {len(names)} 个同名项：\n{target_dir}", self
        )
        head.setWordWrap(True)
        layout.addWidget(head)

        listing = QListWidget(self)
        listing.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        for name in names[:MAX_LISTED]:
            listing.addItem(name)
        if len(names) > MAX_LISTED:
            listing.addItem(f"…… 还有 {len(names) - MAX_LISTED} 项")
        layout.addWidget(listing, 1)

        self.remember_check = QCheckBox("记住这个选择，以后不再询问", self)
        layout.addWidget(self.remember_check)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        for label, value, tip in (
            ("跳过", "skip", "同名项不动，只处理不冲突的"),
            ("保留两者", "rename", "自动改名加序号，两边都保留"),
            ("覆盖", "overwrite", "删掉目标里的同名项再写入，不可恢复"),
        ):
            button = QPushButton(label, self)
            button.setToolTip(tip)
            button.clicked.connect(lambda _c=False, v=value: self._choose(v))
            if value == "rename":
                button.setDefault(True)
            buttons.addWidget(button)
        cancel = QPushButton("取消本次粘贴", self)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)

        self.setStyleSheet("QListWidget { border: none; }")

    def _choose(self, value: str) -> None:
        self.policy = value
        self.remember = self.remember_check.isChecked()
        self.accept()
