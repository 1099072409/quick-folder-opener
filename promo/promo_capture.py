"""给宣传片拍素材：用真实界面渲染几张不同状态的高清截图。"""

import os
import sys
import time

sys.path.insert(0, ".")

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication

import theme
from extras import install_extras
from store import DEFAULT_STATE
from window import MainWindow

OUT = ".cache/promo"
os.makedirs(OUT, exist_ok=True)

W, H = 1440, 820
app = QApplication([])
app.setStyle("Fusion")
app.setFont(QFont("Microsoft YaHei UI", 10))

base = r"A://demo"
groups = {
    "项目 A": ["01_需求", "02_设计稿", "03_交付"],
    "项目 B": ["会议纪要", "参考资料"],
    "项目 C": ["归档 2025", "归档 2026"],
}
for group, folders in groups.items():
    for folder in folders:
        path = os.path.join(base, group, folder)
        os.makedirs(path, exist_ok=True)
        for i in range(22):
            name = f"{folder}-{i:02d}.xlsx" if i % 2 == 0 else f"{folder}-{i:02d}.pdf"
            open(os.path.join(path, name), "w").write("x")

FOLDERS = [
    os.path.join(base, "项目 A", "01_需求"),
    os.path.join(base, "项目 A", "02_设计稿"),
    os.path.join(base, "项目 B", "会议纪要"),
]


def spin(ms: float) -> None:
    end = time.time() + ms / 1000
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def build(style: str, form: str, folders: list[str], select: int = 0):
    app.setStyleSheet(theme.build_qss(style, 10, form))
    app.setPalette(theme.build_palette(style))
    state = dict(DEFAULT_STATE)
    state["style"] = style
    state["form"] = form
    window = MainWindow(state)
    window._persist = lambda: None
    window._schedule_save = lambda: None
    window.resize(W, H)
    install_extras(window)
    window.show()
    spin(400)
    for index, folder in enumerate(folders):
        window.add_folder(folder, activate=index == 0)
        spin(120)
    spin(1200)
    if select:
        tile = window.tiles[0]
        model = tile._proxy
        view = tile.view
        for row in range(min(select, model.rowCount(view.rootIndex()))):
            view.selectionModel().select(
                model.index(row, 0, view.rootIndex()),
                view.selectionModel().SelectionFlag.Select
                | view.selectionModel().SelectionFlag.Rows,
            )
    spin(400)
    return window


shots = {}

# 1) 主场景：三张卡片并排
w = build("gruvbox-material", "classic", FOLDERS, select=0)
w.grab().save(f"{OUT}/hero.png")
shots["hero"] = f"{OUT}/hero.png"
w.close()
spin(200)

# 2) 框选：第一张卡片选中 5 行
w = build("gruvbox-material", "classic", FOLDERS, select=5)
w.grab().save(f"{OUT}/select.png")
shots["select"] = f"{OUT}/select.png"
w.close()
spin(200)

# 3) 拖拽：两张卡片，便于画拖影
w = build("gruvbox-material", "classic", FOLDERS[:2], select=3)
w.grab().save(f"{OUT}/drag.png")
shots["drag"] = f"{OUT}/drag.png"
w.close()
spin(200)

# 4) 主题演示
for key, style, form in (
    ("nord", "nord", "classic"),
    ("paper", "paper", "comic"),
    ("y2k", "synthwave", "y2k"),
):
    w = build(style, form, FOLDERS, select=4)
    w.grab().save(f"{OUT}/theme_{key}.png")
    shots[f"theme_{key}"] = f"{OUT}/theme_{key}.png"
    w.close()
    spin(200)

print("shots:", shots, flush=True)
