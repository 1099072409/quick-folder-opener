"""批量修改时间戳与属性。"""

from __future__ import annotations

import os

from PySide6.QtCore import QDateTime
from PySide6.QtWidgets import (
    QCheckBox,
    QDateTimeEdit,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QVBoxLayout,
)

import filetools


class MetaDialog(QDialog):
    def __init__(self, paths: list[str], parent=None) -> None:
        super().__init__(parent)
        self.paths = list(paths)
        self.setWindowTitle(f"时间戳与属性（{len(self.paths)} 项）")
        self.resize(460, 300)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(10)

        self.summary = QLabel(
            "\\n".join(os.path.basename(p) for p in self.paths[:6])
            + ("\\n…" if len(self.paths) > 6 else ""),
            self,
        )
        self.summary.setObjectName("Hint")
        layout.addWidget(self.summary)

        self.use_time = QCheckBox("修改时间与访问时间", self)
        self.use_time.setChecked(True)
        layout.addWidget(self.use_time)

        self.time_edit = QDateTimeEdit(self)
        self.time_edit.setCalendarPopup(True)
        self.time_edit.setDateTime(QDateTime.currentDateTime())
        self.time_edit.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
        layout.addWidget(self.time_edit)

        self.use_attrs = QCheckBox("文件属性", self)
        layout.addWidget(self.use_attrs)

        self.readonly = QCheckBox("只读", self)
        self.hidden = QCheckBox("隐藏", self)
        layout.addWidget(self.readonly)
        layout.addWidget(self.hidden)

        layout.addStretch(1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("应用")
        buttons.accepted.connect(self.apply)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def apply(self) -> None:
        stamp = None
        if self.use_time.isChecked():
            stamp = self.time_edit.dateTime().toSecsSinceEpoch()
        if stamp is not None:
            filetools.set_times(self.paths, float(stamp), float(stamp))
        if self.use_attrs.isChecked():
            filetools.set_attributes(
                self.paths,
                readonly=self.readonly.isChecked() if self.readonly.isChecked() or self.hidden.isChecked() else None,
                hidden=self.hidden.isChecked() if self.readonly.isChecked() or self.hidden.isChecked() else None,
            )
        self.accept()
