"""配色选择器：310 套配色的搜索式列表，选中即实时预览。"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
)

import palettes


def _swatch(spec: dict) -> QIcon:
    """用配色自己的颜色画一个小色块：底色 | 强调 | 次强调 | 正文。"""
    width, height = 54, 18
    pixmap = QPixmap(width, height)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    colors = [spec["bg"], spec["acc"], spec["acc2"], spec["ink"]]
    block = width / len(colors)
    for index, color in enumerate(colors):
        painter.fillRect(
            int(index * block), 0, int(block) + 1, height, QColor(color)
        )
    painter.end()
    return QIcon(pixmap)


class PaletteDialog(QDialog):
    def __init__(self, current: str, on_preview, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("配色库")
        self.resize(520, 620)
        self._on_preview = on_preview
        self._current = current
        self._accepted = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(10)

        self.search = QLineEdit(self)
        self.search.setPlaceholderText("搜索配色名 / 来源（例如 nord、Tokyo、浅色）…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        layout.addWidget(self.search)

        self.count = QLabel("", self)
        self.count.setObjectName("PaletteCount")
        layout.addWidget(self.count)

        self.list = QListWidget(self)
        self.list.setIconSize(QSize(54, 18))
        self.list.setUniformItemSizes(True)
        self.list.currentItemChanged.connect(self._preview)
        self.list.itemDoubleClicked.connect(lambda _item: self._accept())
        layout.addWidget(self.list, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._populate()
        self.search.setFocus()

    # ------------------------------------------------------------------ 内部
    def _populate(self) -> None:
        self.list.clear()
        items = sorted(palettes.PALETTES, key=lambda p: (p["mode"] != "dark", p["name"]))
        for spec in items:
            label = f"{spec['name']}    · {spec['src']}" if spec["src"] else spec["name"]
            if spec["mode"] == "light":
                label += "    · 浅色"
            item = QListWidgetItem(_swatch(spec), label)
            item.setData(Qt.ItemDataRole.UserRole, spec["id"])
            self.list.addItem(item)
            if spec["id"] == self._current:
                self.list.setCurrentItem(item)
        self.count.setText(f"共 {len(items)} 套配色")

    def _filter(self, text: str) -> None:
        key = text.strip().lower()
        shown = 0
        for index in range(self.list.count()):
            item = self.list.item(index)
            visible = not key or key in item.text().lower()
            item.setHidden(not visible)
            shown += 1 if visible else 0
        self.count.setText(f"共 {len(palettes.PALETTES)} 套配色，匹配 {shown} 套")

    def _preview(self, current, _previous=None) -> None:
        if current is None:
            return
        style = current.data(Qt.ItemDataRole.UserRole)
        if style:
            self._on_preview(style)

    def _accept(self) -> None:
        self._accepted = True
        self.accept()

    def selected_style(self) -> str:
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else self._current

    @property
    def accepted_with_selection(self) -> bool:
        return self._accepted
