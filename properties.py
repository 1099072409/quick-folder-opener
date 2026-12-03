"""项目属性对话框（Explorer 的 Alt+Enter）。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from fileops import describe_path, format_size


class PropertiesDialog(QDialog):
    def __init__(self, path: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        info = describe_path(path)
        self.setWindowTitle(f"属性 - {info['name']}")
        self.setModal(True)
        self.resize(460, 300)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(12)

        header = QHBoxLayout()
        icon = QLabel()
        icon.setPixmap(
            self.style()
            .standardIcon(
                QStyle.StandardPixmap.SP_DirIcon
                if info["kind"] == "文件夹"
                else QStyle.StandardPixmap.SP_FileIcon
            )
            .pixmap(32, 32)
        )
        name = QLabel(info["name"])
        name.setWordWrap(True)
        name.setStyleSheet("font-size: 12pt; font-weight: 600; color: #f0f0f0;")
        header.addWidget(icon)
        header.addWidget(name, 1)
        layout.addLayout(header)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setSpacing(8)
        for label, value in (
            ("类型", info["kind"]),
            ("位置", info["path"] if info["kind"] == "文件夹" else str(Path(info["path"]).parent)),
            ("大小", format_size(info["size"])),
            ("创建时间", info["created"]),
            ("修改时间", info["modified"]),
        ):
            value_label = QLabel(value)
            value_label.setWordWrap(True)
            value_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            form.addRow(label, value_label)
        layout.addLayout(form)
        layout.addStretch(1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("关闭")
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
