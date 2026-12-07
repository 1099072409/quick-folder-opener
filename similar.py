"""相似图片查找：找"同一张图的不同版本"，不是找完全相同的文件。

现有「查找重复文件」走 MD5，只能抓逐字节相同。微信/QQ 转存一次、截图再截一次、
PS 另存一次，MD5 全变，但人眼看还是同一张。这里用 dHash（差值哈希）：

  缩到 9×8 灰度 → 每行比较相邻两个像素 → 得到 64 位指纹

两张图指纹的汉明距离 ≤ 阈值就算相似。dHash 对缩放、轻微压缩、亮度变化都稳，
对"内容不同"则很敏感，正好符合需求。
"""

from __future__ import annotations

import os

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from fileops import format_size, move_to_trash

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff"}
MAX_IMAGES = 4000


def dhash(path: str, size: int = 8) -> tuple[int, tuple[int, int, int]] | None:
    """返回 (64 位差值指纹, 平均色)。读失败返回 None。

    为什么要带平均色：纯黑图和纯白图的 dHash 全是 0（相邻像素没有"大于"关系），
    光看指纹会把它们判成同一张。颜色差得远就直接算不同。
    """
    try:
        from PIL import Image

        with Image.open(path) as image:
            small = image.convert("RGB").resize((size + 1, size), Image.Resampling.LANCZOS)
            pixels = list(small.getdata())
            tiny = image.convert("RGB").resize((1, 1), Image.Resampling.BOX)
            color = tiny.getpixel((0, 0))
    except Exception:  # noqa: BLE001
        return None
    bits = 0
    width = size + 1
    for row in range(size):
        base = row * width
        for col in range(size):
            bits <<= 1
            luma_left = sum(pixels[base + col]) / 3
            luma_right = sum(pixels[base + col + 1]) / 3
            if luma_left > luma_right:
                bits |= 1
    return bits, (int(color[0]), int(color[1]), int(color[2]))


def hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def distance(a, b) -> int:
    """结构差异（汉明距离）+ 颜色惩罚。颜色差太多直接判不同。"""
    bits_a, color_a = a
    bits_b, color_b = b
    diff = hamming(bits_a, bits_b)
    color_gap = sum(abs(x - y) for x, y in zip(color_a, color_b))
    if color_gap > 60:
        diff += 32
    return diff


def group_hashes(items: list[tuple[str, object]], threshold: int) -> list[list[str]]:
    """按汉明距离把图片聚成组（并查集）。只返回 ≥2 张的组。"""
    parent = list(range(len(items)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            if distance(items[i][1], items[j][1]) <= threshold:
                union(i, j)

    buckets: dict[int, list[str]] = {}
    for index, (path, _h) in enumerate(items):
        buckets.setdefault(find(index), []).append(path)
    groups = [paths for paths in buckets.values() if len(paths) > 1]
    groups.sort(key=lambda g: (-len(g), g[0].lower()))
    return groups


class _Scan(QThread):
    progress = Signal(int, int)
    done = Signal(list, int)  # ([(path, hash)], 扫描过的图片数)

    def __init__(self, root: str, parent=None) -> None:
        super().__init__(parent)
        self.root = root
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def run(self) -> None:  # noqa: D102
        items: list[tuple[str, int]] = []
        seen = 0
        for current, dirs, files in os.walk(self.root):
            if self._stop:
                break
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for name in files:
                if self._stop:
                    break
                if os.path.splitext(name)[1].lower() not in IMAGE_EXTS:
                    continue
                seen += 1
                if seen > MAX_IMAGES:
                    break
                digest = dhash(os.path.join(current, name))
                if digest is not None:
                    items.append((os.path.join(current, name), digest))
                if seen % 20 == 0:
                    self.progress.emit(len(items), seen)
            if seen > MAX_IMAGES:
                break
        self.done.emit(items, seen)


class SimilarImageDialog(QDialog):
    def __init__(self, root: str, parent=None) -> None:
        super().__init__(parent)
        self.root = root
        self.items: list[tuple[str, int]] = []
        self._thread: QThread | None = None
        self.setWindowTitle("相似图片查找")
        self.resize(900, 620)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        top = QHBoxLayout()
        self.path_edit = QLineEdit(root, self)
        top.addWidget(self.path_edit, 1)
        top.addWidget(QLabel("相似度阈值", self))
        self.threshold = QSpinBox(self)
        self.threshold.setRange(0, 20)
        self.threshold.setValue(8)
        self.threshold.setToolTip("越小越严格：0 = 几乎完全一致，8 = 容忍缩放和重新压缩")
        self.threshold.valueChanged.connect(self.regroup)
        top.addWidget(self.threshold)
        scan_btn = QPushButton("扫描", self)
        scan_btn.clicked.connect(self.start)
        top.addWidget(scan_btn)
        layout.addLayout(top)

        self.tree = QTreeWidget(self)
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["图片", "大小", "所在目录"])
        self.tree.setColumnWidth(0, 320)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setAlternatingRowColors(False)
        layout.addWidget(self.tree, 1)

        bottom = QHBoxLayout()
        self.status = QLabel("", self)
        self.status.setObjectName("TileStatus")
        bottom.addWidget(self.status, 1)
        keep_btn = QPushButton("每组保留第一张，其余删掉", self)
        keep_btn.clicked.connect(self.delete_extras)
        bottom.addWidget(keep_btn)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        box.rejected.connect(self.reject)
        bottom.addWidget(box)
        layout.addLayout(bottom)

        self.start()

    # ------------------------------------------------------------------
    def start(self) -> None:
        if self._thread is not None:
            try:
                self._thread.stop()
                self._thread.wait(1200)
            except RuntimeError:
                pass
            self._thread = None
        self.root = self.path_edit.text().strip()
        self.items = []
        self.tree.clear()
        if not os.path.isdir(self.root):
            self.status.setText("路径不存在")
            return
        self.status.setText("扫描中…（图片多时要等一会儿）")
        thread = _Scan(self.root, self)
        thread.progress.connect(lambda found, seen: self.status.setText(f"已分析 {found} 张 / 看过 {seen} 张…"))
        thread.done.connect(self._on_done)
        self._thread = thread
        thread.start()

    def _on_done(self, items: list, seen: int) -> None:
        self.items = items
        self.status.setText(f"分析了 {len(items)} 张图片（共见到 {seen} 张）")
        self.regroup()

    def regroup(self) -> None:
        self.tree.clear()
        if not self.items:
            return
        groups = group_hashes(self.items, self.threshold.value())
        if not groups:
            self.status.setText(
                f"分析了 {len(self.items)} 张图片，没找到相似组（阈值 {self.threshold.value()}）"
            )
            return
        total = 0
        for index, paths in enumerate(groups, start=1):
            paths.sort(key=lambda p: (-os.path.getsize(p) if os.path.exists(p) else 0))
            head = QTreeWidgetItem(self.tree, [f"相似组 {index}　·　{len(paths)} 张"])
            head.setFirstColumnSpanned(True)
            font = head.font(0)
            font.setBold(True)
            head.setFont(0, font)
            head.setFlags(Qt.ItemFlag.ItemIsEnabled)
            for path in paths:
                total += 1
                try:
                    size = os.path.getsize(path)
                except OSError:
                    size = 0
                child = QTreeWidgetItem(
                    head,
                    [os.path.basename(path), format_size(size), os.path.dirname(path)],
                )
                child.setData(0, Qt.ItemDataRole.UserRole, path)
                child.setToolTip(0, path)
                thumb = QPixmap(path)
                if not thumb.isNull():
                    child.setIcon(0, QIcon(thumb.scaled(28, 28, Qt.AspectRatioMode.KeepAspectRatio)))
            head.setExpanded(True)
        self.status.setText(
            f"找到 {len(groups)} 组、{total} 张相似图片（阈值 {self.threshold.value()}）"
        )

    def _group_children(self) -> list[list[str]]:
        result: list[list[str]] = []
        for i in range(self.tree.topLevelItemCount()):
            head = self.tree.topLevelItem(i)
            paths = []
            for j in range(head.childCount()):
                path = head.child(j).data(0, Qt.ItemDataRole.UserRole)
                if path:
                    paths.append(path)
            if len(paths) > 1:
                result.append(paths)
        return result

    def delete_extras(self) -> None:
        groups = self._group_children()
        victims = [p for group in groups for p in group[1:]]
        if not victims:
            QMessageBox.information(self, "没有可删的", "先扫描出相似组。")
            return
        answer = QMessageBox.question(
            self,
            "删除多余副本",
            f"每组保留第一张（按体积从大到小），其余 {len(victims)} 张移到回收站？\n\n"
            "删之前请自己扫一眼列表，算法只看图像结构，不看内容含义。",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            move_to_trash(victims)
        except OSError as exc:
            QMessageBox.warning(self, "删除失败", str(exc))
            return
        try:
            import audit

            audit.record("删除", victims, detail="相似图片清理")
        except Exception:  # noqa: BLE001
            pass
        deleted = {os.path.normcase(p) for p in victims}
        self.items = [(p, h) for p, h in self.items if os.path.normcase(p) not in deleted]
        self.regroup()

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._thread is not None:
            try:
                self._thread.stop()
                self._thread.wait(1200)
            except RuntimeError:
                pass
        super().closeEvent(event)
