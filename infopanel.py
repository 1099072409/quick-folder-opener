"""右侧信息栏：显示选中文件的元数据（大小/时间/尺寸/EXIF/哈希）。"""

from __future__ import annotations

import os
import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFormLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from fileops import format_size


class InfoPanel(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("InfoPanel")
        self.path = ""
        self.setMinimumWidth(240)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        self.title = QLabel("未选择文件", self)
        self.title.setObjectName("InfoTitle")
        self.title.setWordWrap(True)
        layout.addWidget(self.title)

        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(6)
        self.fields: dict[str, QLabel] = {}
        for key, label in (
            ("kind", "类型"),
            ("size", "大小"),
            ("modified", "修改时间"),
            ("dimension", "尺寸"),
            ("extra", "其它"),
        ):
            value = QLabel("—", self)
            value.setWordWrap(True)
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            form.addRow(QLabel(label, self), value)
            self.fields[key] = value
        layout.addLayout(form)

        self.hash_btn = QPushButton("计算 SHA256", self)
        self.hash_btn.clicked.connect(self.compute_hash)
        self.hash_btn.setEnabled(False)
        layout.addWidget(self.hash_btn)

        self.hash_label = QLabel("", self)
        self.hash_label.setWordWrap(True)
        self.hash_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.hash_label)
        layout.addStretch(1)

        self._reset()

    # ------------------------------------------------------------------ 内容
    def _reset(self) -> None:
        self.title.setText("未选择文件")
        for value in self.fields.values():
            value.setText("—")
        self.hash_label.setText("")
        self.hash_btn.setEnabled(False)
        self.path = ""

    def show_path(self, path: str) -> None:
        if not path or not os.path.exists(path):
            self._reset()
            return
        self.path = path
        self.title.setText(os.path.basename(path) or path)
        try:
            stat = os.stat(path)
        except OSError:
            self._reset()
            return

        is_dir = os.path.isdir(path)
        self.fields["kind"].setText("文件夹" if is_dir else (os.path.splitext(path)[1].lower() or "文件"))
        self.fields["size"].setText(format_size(stat.st_size))
        self.fields["modified"].setText(time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(stat.st_mtime)))

        self.fields["dimension"].setText("—")
        self.fields["extra"].setText("—")
        self.hash_label.setText("")
        self.hash_btn.setEnabled(not is_dir)

        if is_dir:
            try:
                count = len(os.listdir(path))
            except OSError:
                count = 0
            self.fields["extra"].setText(f"{count} 项")
            return

        ext = os.path.splitext(path)[1].lower()
        if ext in (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tif", ".tiff"):
            self._fill_image(path)
        elif ext in (".mp3", ".flac", ".wav", ".m4a"):
            self.fields["extra"].setText("音频文件")

    def _fill_image(self, path: str) -> None:
        from PySide6.QtGui import QImageReader

        reader = QImageReader(path)
        size = reader.size()
        if size.isValid():
            self.fields["dimension"].setText(f"{size.width()} × {size.height()}")
        try:
            from PIL import Image, ExifTags

            with Image.open(path) as image:
                exif = getattr(image, "_getexif", lambda: None)()
                if not exif:
                    return
                data = {ExifTags.TAGS.get(k, k): v for k, v in exif.items()}
                bits = []
                if data.get("Make") or data.get("Model"):
                    bits.append(f"{data.get('Make', '')} {data.get('Model', '')}".strip())
                if data.get("DateTimeOriginal") or data.get("DateTime"):
                    bits.append(str(data.get("DateTimeOriginal") or data.get("DateTime")))
                if data.get("ExposureTime"):
                    bits.append(f"{data['ExposureTime']}s")
                if data.get("FNumber"):
                    bits.append(f"f/{data['FNumber']}")
                if data.get("ISOSpeedRatings"):
                    bits.append(f"ISO {data['ISOSpeedRatings']}")
                if bits:
                    self.fields["extra"].setText(" · ".join(bits))
        except Exception:  # noqa: BLE001
            return

    def compute_hash(self) -> None:
        if not self.path or not os.path.isfile(self.path):
            return
        import hashlib

        digest = hashlib.sha256()
        try:
            with open(self.path, "rb") as handle:
                for chunk in iter(lambda: handle.read(1 << 20), b""):
                    digest.update(chunk)
        except OSError as exc:
            self.hash_label.setText(f"读取失败：{exc}")
            return
        self.hash_label.setText(f"SHA256\n{digest.hexdigest()}")
