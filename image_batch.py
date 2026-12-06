"""批量图片处理：统一缩放 / 转格式 / 输出到指定目录。"""

from __future__ import annotations

import os

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

from fileops import format_size

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".gif", ".tif", ".tiff"}


def is_image(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in IMAGE_EXTS


class ConvertWorker(QThread):
    progress = Signal(int, int)
    done = Signal(int, int, list)  # (成功, 失败, 错误列表)

    def __init__(self, paths, out_dir, target_ext, max_side, quality, overwrite,
                 watermark="", parent=None):
        super().__init__(parent)
        self.paths = paths
        self.out_dir = out_dir
        self.target_ext = target_ext
        self.max_side = max_side
        self.quality = quality
        self.overwrite = overwrite
        self.watermark = watermark
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def run(self) -> None:  # noqa: D102
        from PIL import Image

        ok = 0
        failed = 0
        errors: list[str] = []
        os.makedirs(self.out_dir, exist_ok=True)
        for index, path in enumerate(self.paths, 1):
            if self._stop:
                break
            try:
                with Image.open(path) as image:
                    image.load()
                    if self.max_side and max(image.size) > self.max_side:
                        ratio = self.max_side / float(max(image.size))
                        new_size = (max(1, int(image.width * ratio)), max(1, int(image.height * ratio)))
                        image = image.resize(new_size, Image.LANCZOS)
                    ext = self.target_ext or os.path.splitext(path)[1].lower()
                    if ext in (".jpg", ".jpeg") and image.mode not in ("RGB", "L"):
                        image = image.convert("RGB")
                    if ext in (".png", ".webp") and image.mode == "P":
                        image = image.convert("RGBA")
                    stem = os.path.splitext(os.path.basename(path))[0]
                    target = os.path.join(self.out_dir, stem + ext)
                    if not self.overwrite and os.path.exists(target) and os.path.abspath(target) != os.path.abspath(path):
                        stem = f"{stem}_1"
                        target = os.path.join(self.out_dir, stem + ext)
                    if self.watermark:
                        from PIL import ImageDraw, ImageFont

                        draw = ImageDraw.Draw(image)
                        try:
                            font = ImageFont.truetype("msyh.ttc", max(14, image.width // 40))
                        except OSError:
                            font = ImageFont.load_default()
                        text = self.watermark
                        box = draw.textbbox((0, 0), text, font=font)
                        tw, th = box[2] - box[0], box[3] - box[1]
                        pad = max(8, image.width // 80)
                        draw.text(
                            (image.width - tw - pad, image.height - th - pad * 2),
                            text,
                            font=font,
                            fill=(255, 255, 255, 170),
                        )
                    save_args = {}
                    if ext in (".jpg", ".jpeg", ".webp"):
                        save_args["quality"] = self.quality
                    if ext == ".jpg":
                        save_args["optimize"] = True
                    image.save(target, **save_args)
                ok += 1
            except Exception as exc:  # noqa: BLE001
                failed += 1
                errors.append(f"{os.path.basename(path)}：{exc}")
            self.progress.emit(index, len(self.paths))
        self.done.emit(ok, failed, errors)


class ImageBatchDialog(QDialog):
    def __init__(self, paths: list[str], parent=None) -> None:
        super().__init__(parent)
        self.paths = [p for p in paths if is_image(p)]
        self.worker: ConvertWorker | None = None
        self.setWindowTitle(f"批量处理图片（{len(self.paths)} 张）")
        self.resize(560, 340)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(10)

        self.summary = QLabel("", self)
        layout.addWidget(self.summary)

        row1 = QHBoxLayout()
        self.format_box = QComboBox(self)
        self.format_box.addItem("保持原格式", "")
        for label, ext in (("JPG", ".jpg"), ("PNG", ".png"), ("WebP", ".webp"), ("BMP", ".bmp")):
            self.format_box.addItem(label, ext)
        row1.addWidget(QLabel("输出格式", self))
        row1.addWidget(self.format_box)
        row1.addSpacing(12)
        row1.addWidget(QLabel("最长边", self))
        self.size_spin = QSpinBox(self)
        self.size_spin.setRange(0, 20000)
        self.size_spin.setValue(0)
        self.size_spin.setSpecialValueText("不缩放")
        self.size_spin.setSuffix(" px")
        row1.addWidget(self.size_spin)
        row1.addSpacing(12)
        row1.addWidget(QLabel("质量", self))
        self.quality_spin = QSpinBox(self)
        self.quality_spin.setRange(40, 100)
        self.quality_spin.setValue(88)
        row1.addWidget(self.quality_spin)
        row1.addStretch(1)
        layout.addLayout(row1)

        row2 = QHBoxLayout()
        self.out_edit = QLineEdit(self)
        self.out_edit.setPlaceholderText("输出目录（默认在原目录旁建「已处理」）")
        browse = QPushButton("选择…", self)
        browse.clicked.connect(self._pick_dir)
        row2.addWidget(QLabel("输出到", self))
        row2.addWidget(self.out_edit, 1)
        row2.addWidget(browse)
        layout.addLayout(row2)

        self.overwrite = QCheckBox("允许覆盖同名文件（默认自动改名）", self)
        layout.addWidget(self.overwrite)

        mark_row = QHBoxLayout()
        mark_row.addWidget(QLabel("水印文字", self))
        self.watermark_edit = QLineEdit(self)
        self.watermark_edit.setPlaceholderText("留空＝不加水印，显示在右下角")
        mark_row.addWidget(self.watermark_edit, 1)
        layout.addLayout(mark_row)

        self.info = QLabel("", self)
        self.info.setObjectName("Hint")
        layout.addWidget(self.info)
        layout.addStretch(1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("开始处理")
        buttons.accepted.connect(self.start)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        total = 0
        for path in self.paths:
            try:
                total += os.path.getsize(path)
            except OSError:
                pass
        self.summary.setText(f"共 {len(self.paths)} 张，合计 {format_size(total)}")

    def _pick_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择输出目录")
        if folder:
            self.out_edit.setText(folder)

    def _target_dir(self) -> str:
        if self.out_edit.text().strip():
            return self.out_edit.text().strip()
        first = self.paths[0] if self.paths else os.getcwd()
        return os.path.join(os.path.dirname(first), "已处理")

    def start(self) -> None:
        if not self.paths:
            return
        self.worker = ConvertWorker(
            self.paths,
            self._target_dir(),
            self.format_box.currentData(),
            self.size_spin.value(),
            self.quality_spin.value(),
            self.overwrite.isChecked(),
            self.watermark_edit.text().strip(),
            self,
        )
        self.worker.progress.connect(lambda done, total: self.info.setText(f"处理中… {done}/{total}"))
        self.worker.done.connect(self._on_done)
        self.worker.start()
        self.info.setText("处理中…")

    def _on_done(self, ok: int, failed: int, errors: list) -> None:
        tail = f"，{failed} 张失败" if failed else ""
        self.info.setText(f"完成：成功 {ok} 张{tail}，输出到 {self._target_dir()}")
        if errors:
            self.info.setToolTip("\n".join(errors[:10]))

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.worker is not None and self.worker.isRunning():
            self.worker.stop()
            self.worker.wait(1500)
        super().closeEvent(event)
