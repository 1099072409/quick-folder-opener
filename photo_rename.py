"""按拍摄日期重命名照片：IMG_4821.jpg → 2026-11-22_143052.jpg

EXIF 里的 DateTimeOriginal 才是"这张照片是什么时候拍的"，文件修改时间经常
被复制/同步改掉。读不到 EXIF 的（截图、聊天软件导出的图）用文件修改时间兜底，
并在表里标出来，让用户自己决定要不要勾。

冲突处理：同秒多张自动加 -1 -2，绝不覆盖已有文件。
"""

from __future__ import annotations

import os
import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

PHOTO_EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".heic", ".webp"}

PATTERNS = (
    ("{Y}-{m}-{d}_{H}{M}{S}", "2026-11-22_143052.jpg"),
    ("{Y}{m}{d}_{H}{M}{S}", "20261122_143052.jpg"),
    ("{Y}-{m}-{d} {H}.{M}.{S}", "2026-11-22 14.30.52.jpg"),
    ("{Y}{m}{d}_{H}{M}{S}_{old}", "20261122_143052_IMG_4821.jpg"),
)


def exif_time(path: str) -> tuple[float | None, str]:
    """返回 (时间戳, 来源说明)。读不到返回 (None, "")。"""
    try:
        from PIL import Image, ExifTags

        with Image.open(path) as image:
            exif = getattr(image, "_getexif", lambda: None)()
            if not exif:
                return None, ""
            data = {ExifTags.TAGS.get(k, k): v for k, v in exif.items()}
            for key in ("DateTimeOriginal", "DateTimeDigitized", "DateTime"):
                raw = data.get(key)
                if not raw:
                    continue
                try:
                    stamp = time.mktime(time.strptime(str(raw), "%Y:%m:%d %H:%M:%S"))
                except ValueError:
                    continue
                return stamp, "EXIF"
    except Exception:  # noqa: BLE001
        return None, ""
    return None, ""


def build_name(pattern: str, stamp: float, old_name: str) -> str:
    parts = time.localtime(stamp)
    stem, ext = os.path.splitext(old_name)
    text = pattern.format(
        Y=f"{parts.tm_year:04d}",
        m=f"{parts.tm_mon:02d}",
        d=f"{parts.tm_mday:02d}",
        H=f"{parts.tm_hour:02d}",
        M=f"{parts.tm_min:02d}",
        S=f"{parts.tm_sec:02d}",
        old=stem,
    )
    return text + ext.lower()


def plan(paths: list[str], pattern: str, use_fallback: bool = True) -> list[dict]:
    """算出改名计划。use_fallback=False 时跳过没有 EXIF 的照片。"""
    rows: list[dict] = []
    for path in paths:
        if not os.path.isfile(path):
            continue
        stamp, source = exif_time(path)
        if stamp is None:
            if not use_fallback:
                continue
            try:
                stamp = os.path.getmtime(path)
            except OSError:
                continue
            source = "修改时间"
        rows.append(
            {
                "path": path,
                "old": os.path.basename(path),
                "new": build_name(pattern, stamp, os.path.basename(path)),
                "stamp": stamp,
                "source": source,
            }
        )
    rows.sort(key=lambda r: r["stamp"])
    return rows


class PhotoRenameDialog(QDialog):
    def __init__(self, paths: list[str], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("按拍摄日期重命名照片")
        self.resize(860, 560)
        self.paths = list(paths)
        self.done_count = 0

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        top = QHBoxLayout()
        top.addWidget(QLabel("命名格式", self))
        self.pattern_box = QComboBox(self)
        for pattern, sample in PATTERNS:
            self.pattern_box.addItem(sample, pattern)
        self.pattern_box.currentIndexChanged.connect(self.reload)
        top.addWidget(self.pattern_box, 1)
        self.fallback_check = QCheckBox("没有 EXIF 的用文件修改时间", self)
        self.fallback_check.setChecked(True)
        self.fallback_check.stateChanged.connect(self.reload)
        top.addWidget(self.fallback_check)
        layout.addLayout(top)

        self.hint = QLabel("", self)
        self.hint.setObjectName("TileStatus")
        layout.addWidget(self.hint)

        self.table = QTableWidget(0, 4, self)
        self.table.setHorizontalHeaderLabels(["", "原名", "拍摄时间", "新名"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table, 1)

        self.prefix_edit = QLineEdit(self)
        self.prefix_edit.setPlaceholderText("可选：新文件名前缀，例如 旅行_")
        self.prefix_edit.textChanged.connect(self._apply_prefix)
        layout.addWidget(self.prefix_edit)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.apply_btn = QPushButton("重命名选中项", self)
        self.apply_btn.clicked.connect(self.apply)
        buttons.addWidget(self.apply_btn)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        box.rejected.connect(self.reject)
        buttons.addWidget(box)
        layout.addLayout(buttons)

        self.reload()

    # ------------------------------------------------------------------
    def _current_pattern(self) -> str:
        return self.pattern_box.currentData() or PATTERNS[0][0]

    def reload(self) -> None:
        self.rows = plan(self.paths, self._current_pattern(), self.fallback_check.isChecked())
        self.table.setRowCount(0)
        exif_count = 0
        for row in self.rows:
            index = self.table.rowCount()
            self.table.insertRow(index)
            check = QTableWidgetItem()
            check.setFlags(
                Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled
            )
            check.setCheckState(Qt.CheckState.Checked)
            self.table.setItem(index, 0, check)
            stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(row["stamp"]))
            if row["source"] == "EXIF":
                exif_count += 1
            else:
                stamp += "（无 EXIF）"
            for column, text in enumerate((row["old"], stamp, row["new"]), start=1):
                cell = QTableWidgetItem(text)
                cell.setToolTip(row["path"])
                self.table.setItem(index, column, cell)
        self.hint.setText(
            f"共 {len(self.rows)} 张，其中 {exif_count} 张读到 EXIF 拍摄时间"
            + ("；其余用文件修改时间" if self.fallback_check.isChecked() else "")
        )
        self._apply_prefix(self.prefix_edit.text())

    def _apply_prefix(self, prefix: str) -> None:
        prefix = (prefix or "").strip()
        for index in range(self.table.rowCount()):
            if index >= len(self.rows):
                break
            new_name = prefix + self.rows[index]["new"] if prefix else self.rows[index]["new"]
            cell = self.table.item(index, 3)
            if cell is not None:
                cell.setText(new_name)

    def _selected_rows(self) -> list[int]:
        result = []
        for index in range(self.table.rowCount()):
            cell = self.table.item(index, 0)
            if cell is not None and cell.checkState() == Qt.CheckState.Checked:
                result.append(index)
        return result

    def apply(self) -> None:
        rows = self._selected_rows()
        if not rows:
            QMessageBox.information(self, "没有选中", "至少勾一张再重命名。")
            return
        prefix = (self.prefix_edit.text() or "").strip()
        done = 0
        errors: list[str] = []
        for index in rows:
            item = self.rows[index]
            source = item["path"]
            target_name = (prefix + item["new"]) if prefix else item["new"]
            target = os.path.join(os.path.dirname(source), target_name)
            if os.path.normcase(target) == os.path.normcase(source):
                continue
            if os.path.exists(target):
                stem, ext = os.path.splitext(target_name)
                counter = 1
                while os.path.exists(target):
                    target = os.path.join(os.path.dirname(source), f"{stem}-{counter}{ext}")
                    counter += 1
            try:
                os.rename(source, target)
                done += 1
                item["path"] = target
            except OSError as exc:
                errors.append(f"{item['old']}：{exc}")
        self.done_count = done
        try:
            import audit

            audit.record("重命名", [r["path"] for r in self.rows[:done]], detail="按拍摄日期")
        except Exception:  # noqa: BLE001
            pass
        if errors:
            QMessageBox.warning(
                self, "部分失败", f"成功 {done} 张，失败 {len(errors)} 张：\n" + "\n".join(errors[:5])
            )
        else:
            QMessageBox.information(self, "完成", f"已重命名 {done} 张。")
        self.paths = [r["path"] for r in self.rows]
        self.reload()
