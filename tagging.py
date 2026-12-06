"""颜色标签 / 星标 / 文件年龄着色。

- 标签与星标存在 state.json 的 `tags` 里，键是规范化后的完整路径；
- 绘制交给委托：行首一条 3px 色条 + 星标字形，日期列按新鲜度着色。
"""

from __future__ import annotations

import os
import time

from PySide6.QtCore import QDateTime, QModelIndex, QRect, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QStyledItemDelegate

TAG_COLORS = [
    ("红", "#e06c75"),
    ("橙", "#fe8019"),
    ("黄", "#e5c07b"),
    ("绿", "#98c379"),
    ("蓝", "#61afef"),
    ("紫", "#c678dd"),
]

COLOR_MAP = {name: value for name, value in TAG_COLORS}


def norm(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


class TagDelegate(QStyledItemDelegate):
    """在默认绘制之上叠加标签色条、星标、年龄着色。"""

    def __init__(self, tile) -> None:
        super().__init__(tile)
        self.tile = tile

    # ------------------------------------------------------------------ 数据
    def _tag_of(self, index: QModelIndex) -> dict:
        window = self.tile.window()
        tags = getattr(window, "tags", None)
        if not tags:
            return {}
        proxy = self.tile._proxy
        source = proxy.mapToSource(index)
        path = self.tile._model.filePath(source)
        return tags.get(norm(path), {}) if path else {}

    def _mtime_of(self, index: QModelIndex) -> QDateTime | None:
        try:
            source = self.tile._proxy.mapToSource(index)
            return self.tile._model.lastModified(source)
        except Exception:  # noqa: BLE001
            return None

    # ------------------------------------------------------------------ 绘制
    def paint(self, painter: QPainter, option, index: QModelIndex) -> None:
        tag = self._tag_of(index)
        color = tag.get("c")
        starred = bool(tag.get("s"))

        # 年龄着色：24 小时内偏绿、7 天内偏黄
        age_color = None
        if index.column() == 0 and not color:
            mtime = self._mtime_of(index)
            if mtime is not None and mtime.isValid():
                age_days = mtime.secsTo(QDateTime.currentDateTime()) / 86400.0
                if 0 <= age_days < 1:
                    age_color = QColor("#98c379")
                elif age_days < 7:
                    age_color = QColor("#e5c07b")

        if color or age_color:
            option = option.__class__(option)
            palette = option.palette
            tint = QColor(color or age_color.name())
            if not (option.state & option.state.__class__.State_Selected):
                palette.setColor(palette.ColorRole.Text, tint)
            option.palette = palette

        super().paint(painter, option, index)

        if index.column() != 0:
            return

        painter.save()
        rect = option.rect
        if color:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(color))
            painter.drawRoundedRect(QRect(rect.left() + 1, rect.top() + 4, 3, rect.height() - 8), 1, 1)
        if starred:
            font = QFont(painter.font())
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QPen(QColor("#e5c07b")))
            painter.drawText(
                QRect(rect.left() + 9, rect.top(), 14, rect.height()),
                int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                "★",
            )
        painter.restore()


def tag_summary(tags: dict) -> dict[str, int]:
    """统计各颜色与星标数量，给筛选菜单显示。"""
    summary: dict[str, int] = {}
    for spec in tags.values():
        color = spec.get("c")
        if color:
            summary[color] = summary.get(color, 0) + 1
        if spec.get("s"):
            summary["star"] = summary.get("star", 0) + 1
    return summary


def now_stamp() -> float:
    return time.time()
