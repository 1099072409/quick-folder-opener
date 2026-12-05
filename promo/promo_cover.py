"""生成 B站封面图（1146×717）：主界面截图 + 标题。"""

import os
import sys

sys.path.insert(0, ".")

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QImage,
    QLinearGradient,
    QPainter,
    QPixmap,
)

APP = QGuiApplication.instance() or QGuiApplication(sys.argv)

CW, CH = 1146, 717
BG = QColor("#12100e")
INK = QColor("#f2e9d8")
ACCENT = QColor("#fe8019")

canvas = QImage(CW, CH, QImage.Format.Format_RGB32)
p = QPainter(canvas)
p.setRenderHint(QPainter.RenderHint.Antialiasing)
p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

grad = QLinearGradient(0, 0, CW, CH)
grad.setColorAt(0.0, QColor(32, 27, 22))
grad.setColorAt(1.0, QColor(14, 12, 10))
p.fillRect(0, 0, CW, CH, grad)

full = QPixmap(".cache/promo/hero.png")
crop = full.copy(0, 0, full.width(), int(full.height() * 0.58))
shot = crop.scaled(
    int(CW * 0.94), 10000,
    Qt.AspectRatioMode.KeepAspectRatio,
    Qt.TransformationMode.SmoothTransformation,
)
x = (CW - shot.width()) // 2
y = CH - shot.height() - 14

for spread, alpha in ((22, 30), (10, 46)):
    p.setBrush(QColor(0, 0, 0, alpha))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(
        QRectF(x - spread, y - spread + 6, shot.width() + spread * 2, shot.height() + spread * 2),
        20, 20,
    )
p.drawPixmap(x, y, shot)

# 左上角标题块
title_font = QFont("Microsoft YaHei UI", 34)
title_font.setWeight(QFont.Weight.Black)
p.setFont(title_font)
p.setPen(INK)
p.drawText(QRectF(44, 60, 640, 60), Qt.AlignmentFlag.AlignLeft, "快捷文件夹打开")

p.setPen(Qt.PenStyle.NoPen)
p.setBrush(ACCENT)
p.drawRoundedRect(QRectF(46, 128, 150, 5), 3, 3)

sub_font = QFont("Microsoft YaHei UI", 15)
p.setFont(sub_font)
p.setPen(QColor("#c9bda8"))
p.drawText(QRectF(44, 146, 620, 36), Qt.AlignmentFlag.AlignLeft, "一个窗口，同时看多个文件夹")

tag_font = QFont("Microsoft YaHei UI", 12)
p.setFont(tag_font)
p.setPen(QColor("#8d8271"))
p.drawText(
    QRectF(44, 186, 620, 30),
    Qt.AlignmentFlag.AlignLeft,
    "左键框选 · 拖拽即复制 · 310 套配色 × 10 种形态",
)
p.end()

canvas.save("封面-快捷文件夹打开.png")
print("cover saved", CW, CH, flush=True)
