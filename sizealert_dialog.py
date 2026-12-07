"""大小警戒线：给某个目录定个上限，超了提醒。

典型用法是下载目录、录屏目录、构建产物目录——它们只会悄悄变大，
直到某天磁盘红了才发现。设一条线，超了状态栏提示、卡片底部变强调色。

只提醒，不自动删任何东西。
"""

from __future__ import annotations

import os

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QLabel,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)


class SizeAlertDialog(QDialog):
    """返回 `result`：{"bytes": int, "items": int}，都为 0 表示清除。"""

    def __init__(self, path: str, rule: dict | None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("大小警戒线")
        self.resize(420, 220)
        self.path = path
        self.result: dict | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        head = QLabel(path, self)
        head.setObjectName("Hint")
        head.setWordWrap(True)
        layout.addWidget(head)

        form = QFormLayout()
        self.gb_spin = QDoubleSpinBox(self)
        self.gb_spin.setRange(0.0, 100000.0)
        self.gb_spin.setDecimals(1)
        self.gb_spin.setSuffix(" GB")
        self.gb_spin.setSpecialValueText("不限")
        self.gb_spin.setValue(round((rule or {}).get("bytes", 0) / (1024 ** 3), 1))
        form.addRow("目录超过：", self.gb_spin)

        self.items_spin = QSpinBox(self)
        self.items_spin.setRange(0, 10_000_000)
        self.items_spin.setSingleStep(1000)
        self.items_spin.setSuffix(" 个文件")
        self.items_spin.setSpecialValueText("不限")
        self.items_spin.setValue(int((rule or {}).get("items", 0)))
        form.addRow("文件数超过：", self.items_spin)
        layout.addLayout(form)

        tip = QLabel("只提醒，不会自动删除任何东西。填 0 = 不限。", self)
        tip.setObjectName("TileStatus")
        layout.addWidget(tip)

        buttons = QDialogButtonBox(self)
        buttons.addButton("清除这条", QDialogButtonBox.ButtonRole.DestructiveRole)
        buttons.addButton(QDialogButtonBox.StandardButton.Save)
        buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        buttons.clicked.connect(self._on_click)
        layout.addWidget(buttons)

    def _on_click(self, button) -> None:
        role = button.buttonRole()
        if role == QDialogButtonBox.ButtonRole.DestructiveRole:
            self.result = {"bytes": 0, "items": 0}
            self.accept()
        elif role == QDialogButtonBox.ButtonRole.AcceptRole:
            self.result = {
                "bytes": int(self.gb_spin.value() * (1024 ** 3)),
                "items": int(self.items_spin.value()),
            }
            self.accept()
        else:
            self.reject()


def describe(rule: dict | None) -> str:
    if not rule:
        return ""
    parts = []
    if rule.get("bytes"):
        parts.append(f"{rule['bytes'] / (1024 ** 3):.1f} GB")
    if rule.get("items"):
        parts.append(f"{rule['items']} 个文件")
    return " / ".join(parts) if parts else ""


def key(path: str) -> str:
    return os.path.normcase(os.path.normpath(path))
