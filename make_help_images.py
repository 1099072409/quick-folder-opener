"""生成使用说明里的配图：真实界面截图 + 编号标注，输出到 `help_images/`。

用法（Windows 桌面，不能用 offscreen——离屏平台没有字体，中文会变成方块）：

    python make_help_images.py          # 重新生成全部配图
    python make_help_images.py --raw    # 只出未标注原图，方便调构图

配图是「截图 + 圆圈编号 + 底部图例」，比手绘图准，改界面后重跑一遍就同步了。
"""

from __future__ import annotations

import os

import sys

BASE = os.path.dirname(os.path.abspath(__file__))
# 演示目录放在盘根：地址栏里显示的是短路径（C:\快捷文件夹演示\项目），截图好看
DEMO = os.path.join("C:\\", "快捷文件夹演示")
OUT = os.path.join(BASE, "help_images")

STYLE = "gruvbox-material"
FONT_SIZE = 10
FONT_NAME = "Microsoft YaHei UI"


# ------------------------------------------------------------------ 演示数据
def _demo_files() -> None:
    """造一棵像样的演示目录树：文件类型够杂，缩略图才有东西看。"""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter

    if not os.path.isdir(DEMO):
        os.makedirs(DEMO, exist_ok=True)

    roots = {
        "项目": ["2026 Q4 方案", "评审记录", "旧版归档"],
        "素材": ["图片", "字体", "图标"],
        "下载": [],
    }
    for root, subs in roots.items():
        os.makedirs(os.path.join(DEMO, root), exist_ok=True)
        for sub in subs:
            os.makedirs(os.path.join(DEMO, root, sub), exist_ok=True)

    files = {
        "项目": ["需求说明.docx", "预算表.xlsx", "排期.md", "会议纪要.txt", "汇报.pptx"],
        "项目/2026 Q4 方案": ["架构草图.png", "接口清单.md", "验收标准.docx"],
        "项目/评审记录": ["0912 评审.md", "0918 评审.md"],
        "项目/旧版归档": ["v1 备份.zip"],
        "素材": ["配色参考.png", "封面图.png"],
        "素材/图片": ["banner.png", "screenshot.png", "photo-01.png", "photo-02.png"],
        "素材/字体": ["说明.txt"],
        "素材/图标": ["logo.svg"],
        "下载": ["安装包.exe", "说明书.pdf", "数据.csv", "readme.txt"],
    }
    for folder, names in files.items():
        for name in names:
            path = os.path.join(DEMO, folder, name)
            if name.lower().endswith(".png"):
                continue  # 图片单独画
            with open(path, "wb") as handle:
                handle.write(b"demo\n")

    # 画几张彩色图，缩略图视图才不是一片灰
    colors = [
        ("#ff8a3d", "#ffd166"),
        ("#4c8dff", "#7ee0ff"),
        ("#48b98a", "#c7f464"),
        ("#b46bff", "#ff9ecd"),
        ("#ff5c7a", "#ffd6a5"),
        ("#3fb8c4", "#a8e6cf"),
    ]
    pics = [
        ("素材/图片/banner.png", "Banner"),
        ("素材/图片/screenshot.png", "Screenshot"),
        ("素材/图片/photo-01.png", "Photo 01"),
        ("素材/图片/photo-02.png", "Photo 02"),
        ("素材/配色参考.png", "Palette"),
        ("素材/封面图.png", "Cover"),
    ]
    for index, (rel, caption) in enumerate(pics):
        first, second = colors[index % len(colors)]
        image = QImage(640, 400, QImage.Format.Format_ARGB32)
        gradient = QLinearGradient(QPointF(0, 0), QPointF(640, 400))
        gradient.setColorAt(0.0, QColor(first))
        gradient.setColorAt(1.0, QColor(second))
        painter = QPainter(image)
        painter.fillRect(image.rect(), gradient)
        painter.setPen(QColor(255, 255, 255, 200))
        font = QFont(FONT_NAME, 26, QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.drawText(
            QRectF(0, 0, 640, 400), Qt.AlignmentFlag.AlignCenter, caption
        )
        painter.end()
        image.save(os.path.join(DEMO, rel))


# ------------------------------------------------------------------ 应用与窗口
def _app():
    from PySide6.QtGui import QFont
    from PySide6.QtWidgets import QApplication

    import theme

    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setPalette(theme.build_palette(STYLE))
    app.setFont(QFont(FONT_NAME, FONT_SIZE))
    app.setStyleSheet(theme.build_qss(STYLE, FONT_SIZE, "classic"))
    return app


def _hidden(widget):
    """不给用户弹窗：建原生句柄但不显示在屏幕上，布局照算。"""
    from PySide6.QtCore import Qt

    widget.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    widget.show()
    return widget


def _main_window(folders: list[str], size=(1240, 780), views: dict | None = None):
    from PySide6.QtWidgets import QApplication

    import extras
    from window import MainWindow

    views = views or {}
    state = {
        "style": STYLE,
        "font_size": FONT_SIZE,
        "form": "classic",
        "tabs": [
            {"root": path, "path": path, "view_mode": views.get(index, "list")}
            for index, path in enumerate(folders)
        ],
    }
    window = MainWindow(state)
    extras.install_extras(window)
    window.resize(*size)
    _hidden(window)
    for index, tile in enumerate(window.tiles):
        mode = views.get(index)
        if mode:
            tile.set_view_mode(mode)
    for _ in range(8):
        QApplication.processEvents()
    _settle(1.0)
    return window


def _settle(seconds: float = 1.2) -> None:
    """QFileSystemModel 在后台线程读目录，得给它时间，否则截出来是「此文件夹为空」。"""
    import time

    from PySide6.QtWidgets import QApplication

    end = time.time() + seconds
    while time.time() < end:
        QApplication.processEvents()
        time.sleep(0.03)


def _tile_shot(tile, width: int, height: int):
    from PySide6.QtWidgets import QApplication

    tile.resize(width, height)
    for _ in range(4):
        QApplication.processEvents()
    return tile.grab()


# ------------------------------------------------------------------ 标注工具
def _badge(painter, point, number: int) -> None:
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QPen

    radius = 11
    painter.setPen(QPen(QColor("#ffffff"), 2))
    painter.setBrush(QColor("#ff5c3d"))
    painter.drawEllipse(QRectF(point.x() - radius, point.y() - radius, radius * 2, radius * 2))
    painter.setPen(QColor("#ffffff"))
    painter.setFont(QFont(FONT_NAME, 8, QFont.Weight.Bold))
    painter.drawText(
        QRectF(point.x() - radius, point.y() - radius, radius * 2, radius * 2),
        Qt.AlignmentFlag.AlignCenter,
        str(number),
    )


def _legend(painter, lines: list[str], top: int, width: int, ink: str, bg: str) -> None:
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QFont

    painter.setFont(QFont(FONT_NAME, 9))
    painter.setPen(QColor(ink))
    row_height = 22
    column_width = (width - 40) // 2
    for index, line in enumerate(lines):
        column = index % 2
        row = index // 2
        painter.drawText(
            QRectF(20 + column * column_width, top + row * row_height, column_width, row_height),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            line,
        )


def _canvas(width: int, height: int, bg: str):
    from PySide6.QtGui import QColor, QImage, QPainter

    image = QImage(width, height, QImage.Format.Format_ARGB32)
    image.fill(QColor(bg))
    return image, QPainter(image)


def _window_point(widget, reference) -> tuple[int, int]:
    """把控件中心换算到参考窗口坐标系。"""
    from PySide6.QtCore import QPoint

    centre = widget.mapTo(reference, QPoint(widget.width() // 2, widget.height() // 2))
    return centre.x(), centre.y()


# ------------------------------------------------------------------ 各张配图
def _bg_color() -> str:
    from PySide6.QtGui import QPalette

    import theme

    return theme.build_palette(STYLE).color(QPalette.ColorRole.Window).name()


def _ink_color() -> str:
    from PySide6.QtGui import QPalette

    import theme

    return theme.build_palette(STYLE).color(QPalette.ColorRole.WindowText).name()


def _rect_of(widgets, reference):
    from PySide6.QtCore import QPoint, QRect

    union = None
    for widget in widgets:
        if widget is None or not widget.isVisible():
            continue
        rect = QRect(widget.mapTo(reference, QPoint(0, 0)), widget.size())
        union = rect if union is None else union.united(rect)
    return union


PAD_LEFT = 34
PAD_TOP = 14
LEGEND_ROW = 22


def _compose(image, marks, legend, out_name: str) -> None:
    """截图 + 左侧编号 + 下方图例，拼成一张说明图。

    编号一律放在左边距里、按元素所在行垂直对齐：
    放在框角上必然和别的按钮打架（卡片头部一排按钮挨得太近）。
    """
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QColor, QPen

    legend_rows = (len(legend) + 1) // 2
    canvas_w = image.width() + PAD_LEFT + 14
    canvas_h = image.height() + PAD_TOP + 12 + legend_rows * LEGEND_ROW + 6
    canvas, painter = _canvas(canvas_w, canvas_h, _bg_color())
    painter.drawImage(PAD_LEFT, PAD_TOP, image)
    ink = _ink_color()
    for rect, number in marks:
        if rect is None:
            continue
        box = rect.translated(PAD_LEFT, PAD_TOP)
        painter.setBrush(QColor(0, 0, 0, 0))
        painter.setPen(QPen(QColor("#ff5c3d"), 2))
        painter.drawRoundedRect(box.adjusted(-2, -2, 2, 2), 5, 5)
        _badge(painter, QPoint(PAD_LEFT // 2, box.center().y()), number)
    _legend(
        painter,
        legend,
        PAD_TOP + image.height() + 10,
        canvas_w,
        ink,
        _bg_color(),
    )
    painter.end()
    canvas.save(os.path.join(OUT, out_name))


def shot_window(raw: bool = False) -> None:
    """主窗口全景：工具栏 / 组标签 / 卡片 / 状态栏。"""
    from PySide6.QtGui import QImage

    folders = [os.path.join(DEMO, "项目"), os.path.join(DEMO, "素材")]
    window = _main_window(folders, size=(1000, 680))
    window.status.showMessage("已添加 2 个文件夹 · 拖窗口边缘可以改大小，列数会自动重排", 0)
    _settle(0.3)
    pixmap = window.grab()
    if raw:
        pixmap.save(os.path.join(OUT, "_raw_window.png"))
        return

    image = pixmap.toImage().convertToFormat(QImage.Format.Format_ARGB32)
    legend = [
        "① 组标签：一个组一个标签，Ctrl+T 新建，右键能改名",
        "② 工具栏：添加文件夹、常用、备份、平铺/列数/排序，最右是设置和 ?",
        "③ 卡片：一张卡片 = 一个文件夹，各自有导航、筛选和视图",
        "④ 状态栏：操作结果和错误提示，几秒后自动消失",
    ]
    marks = [
        (_rect_of([window.tab_strip], window), 1),
        (_rect_of([window.tool_host], window), 2),
        (_rect_of([window.tiles[0]], window), 3),
        (_rect_of([window.status], window), 4),
    ]
    _compose(image, marks, legend, "01_window.png")


def shot_card(raw: bool = False) -> None:
    """单张卡片特写：头部各个按钮、筛选框、底部计数。"""
    from PySide6.QtGui import QImage

    window = _main_window([os.path.join(DEMO, "项目")], size=(720, 430))
    tile = window.tiles[0]
    pixmap = tile.grab()
    if raw:
        pixmap.save(os.path.join(OUT, "_raw_card.png"))
        return

    image = pixmap.toImage().convertToFormat(QImage.Format.Format_ARGB32)
    legend = [
        "① 头部：← → ↑ 导航、地址栏、▤ 视图、⋯ 更多、✕ 关闭",
        "② 筛选：只留名字匹配的项，不动磁盘上的文件",
        "③ 快筛条：按文件夹/文件/今天/7 天/大文件一键过滤",
        "④ 底部：项数；选中后显示「已选 N 项 · 总大小」",
    ]
    marks = [
        (_rect_of([tile.back_btn, tile.fwd_btn, tile.up_btn, tile.path_bar,
                   tile.view_btn, tile.more_btn, tile.close_btn], tile), 1),
        (_rect_of([tile.filter_edit], tile), 2),
        (_rect_of([tile.quick_bar], tile), 3),
        (_rect_of([tile.status_label], tile), 4),
    ]
    _compose(image, marks, legend, "02_card.png")


VIEW_MODES = [
    ("list", "列表：一行一个，看得最多"),
    ("details", "详情：带大小、类型、修改时间"),
    ("grid", "缩略图：图片/视频/PDF 直接看内容"),
    ("group", "分组：按类型、日期、大小自动分堆"),
]


def shot_views(raw: bool = False) -> None:
    """四种视图并排对比。"""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QFont
    from PySide6.QtWidgets import QApplication

    window = _main_window([os.path.join(DEMO, "素材")], size=(760, 560))
    tile = window.tiles[0]
    tile.resize(700, 420)
    shots = []
    for mode, _label in VIEW_MODES:
        tile.set_view_mode(mode)
        for _ in range(4):
            QApplication.processEvents()
        shot = tile.grab()
        # 下面一大片是空白，裁掉，四宫格才不显空
        shots.append(shot.copy(0, 0, shot.width(), min(300, shot.height())))
    if raw:
        for index, pixmap in enumerate(shots):
            pixmap.save(os.path.join(OUT, f"_raw_view_{index}.png"))
        return

    cell_w, cell_h = shots[0].width() // 2 + 4, shots[0].height() // 2 + 4
    pad = 16
    label_h = 26
    canvas_w = pad * 2 + cell_w * 2 + pad
    canvas_h = pad * 2 + (cell_h + label_h) * 2 + pad
    canvas, painter = _canvas(canvas_w, canvas_h, _bg_color())
    ink = _ink_color()
    painter.setFont(QFont(FONT_NAME, 9))
    for index, (pixmap, (mode, label)) in enumerate(zip(shots, VIEW_MODES)):
        column = index % 2
        row = index // 2
        x = pad + column * (cell_w + pad)
        y = pad + row * (cell_h + label_h + pad)
        painter.setPen(QColor(ink))
        painter.drawText(
            QRectF(x, y, cell_w, label_h),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            label,
        )
        scaled = pixmap.scaled(
            cell_w,
            cell_h,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        painter.drawPixmap(x, y + label_h, scaled)
    painter.end()
    canvas.save(os.path.join(OUT, "03_views.png"))


def _cleanup_demo() -> None:
    """截完就把演示目录删掉：别在盘根留一堆假文件。

    逐个删而不是 rmtree —— 一次性大批删除容易被各种保护拦下来。
    """
    for root, dirs, files in os.walk(DEMO, topdown=False):
        for name in files:
            try:
                os.remove(os.path.join(root, name))
            except OSError:
                pass
        for name in dirs:
            try:
                os.rmdir(os.path.join(root, name))
            except OSError:
                pass
    try:
        os.rmdir(DEMO)
    except OSError:
        pass


def main() -> int:
    raw = "--raw" in sys.argv
    os.makedirs(OUT, exist_ok=True)
    _app()
    _demo_files()
    for shot in (shot_window, shot_card, shot_views):
        shot(raw)
        print("ok", shot.__name__)
    if "--keep-demo" not in sys.argv:
        _cleanup_demo()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
