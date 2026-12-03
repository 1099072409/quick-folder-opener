"""用 QPainter 现画的单色小图标，避免系统标准图标自带的彩色（绿/蓝）破坏深色配色。"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

ICON_COLOR = "#c9c9c9"


def _render(draw, color: str = ICON_COLOR, size: int = 32) -> QIcon:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pen = QPen(QColor(color))
    pen.setWidthF(size * 0.085)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    draw(painter, size)
    painter.end()
    pixmap.setDevicePixelRatio(2.0)  # 32px 画布按 16px 显示，HiDPI 下依然锐利
    return QIcon(pixmap)


def _draw_up(p: QPainter, s: int) -> None:
    c = s / 2
    p.drawLine(QPointF(c, s * 0.78), QPointF(c, s * 0.24))
    p.drawLine(QPointF(s * 0.29, s * 0.47), QPointF(c, s * 0.24))
    p.drawLine(QPointF(s * 0.71, s * 0.47), QPointF(c, s * 0.24))


def _draw_close(p: QPainter, s: int) -> None:
    p.drawLine(QPointF(s * 0.30, s * 0.30), QPointF(s * 0.70, s * 0.70))
    p.drawLine(QPointF(s * 0.70, s * 0.30), QPointF(s * 0.30, s * 0.70))


def _draw_refresh(p: QPainter, s: int) -> None:
    c = s / 2
    radius = s * 0.27
    rect = QRectF(c - radius, c - radius, radius * 2, radius * 2)
    path = QPainterPath()
    path.arcMoveTo(rect, 55)
    path.arcTo(rect, 55, -280)
    p.drawPath(path)

    # 在弧线起点画一个顺着切向的箭头
    angle = math.radians(55)
    tip = QPointF(c + radius * math.cos(angle), c - radius * math.sin(angle))
    tangent = QPointF(math.sin(angle), math.cos(angle))  # 顺时针方向的切线
    normal = QPointF(math.cos(angle), -math.sin(angle))
    length = s * 0.15
    width = s * 0.125
    head = QPolygonF(
        [
            tip + tangent * length,
            tip + normal * width,
            tip - normal * width,
        ]
    )
    p.setBrush(QColor(p.pen().color()))
    p.drawPolygon(head)


def _draw_back(p: QPainter, s: int) -> None:
    p.drawLine(QPointF(s * 0.62, s * 0.28), QPointF(s * 0.36, s * 0.50))
    p.drawLine(QPointF(s * 0.36, s * 0.50), QPointF(s * 0.62, s * 0.72))


def _draw_forward(p: QPainter, s: int) -> None:
    p.drawLine(QPointF(s * 0.38, s * 0.28), QPointF(s * 0.64, s * 0.50))
    p.drawLine(QPointF(s * 0.64, s * 0.50), QPointF(s * 0.38, s * 0.72))


def up_icon() -> QIcon:
    return _render(_draw_up)


def close_icon() -> QIcon:
    return _render(_draw_close)


def refresh_icon() -> QIcon:
    return _render(_draw_refresh)


def back_icon() -> QIcon:
    return _render(_draw_back)


def forward_icon() -> QIcon:
    return _render(_draw_forward)


def _draw_list(p: QPainter, s: int) -> None:
    for y in (0.28, 0.50, 0.72):
        p.drawEllipse(QPointF(s * 0.18, s * y), s * 0.025, s * 0.025)
        p.drawLine(QPointF(s * 0.32, s * y), QPointF(s * 0.78, s * y))


def _draw_details(p: QPainter, s: int) -> None:
    p.drawRect(QRectF(s * 0.22, s * 0.25, s * 0.56, s * 0.50))
    for x in (0.36, 0.50, 0.64):
        p.drawLine(QPointF(s * x, s * 0.25), QPointF(s * x, s * 0.75))
    for y in (0.42, 0.58):
        p.drawLine(QPointF(s * 0.22, s * y), QPointF(s * 0.78, s * y))


def list_icon() -> QIcon:
    return _render(_draw_list)


def details_icon() -> QIcon:
    return _render(_draw_details)
