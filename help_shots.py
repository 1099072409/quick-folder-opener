"""使用说明的其余配图：每个主题一张，输出到 `help_images/<topic>.png`。

由 `make_help_images.py` 调用（它负责造演示数据、开应用、出前面三张全景图）。
这里只做两件事：

1. **实拍**：把真实对话框/面板打开（`WA_DontShowOnScreen`，不弹到屏幕上）抓图；
2. **示意图**：没有窗口可拍的（拖拽、撤销、单实例这类流程），用
   `_diagram()` 画成方框 + 箭头，比硬凑一张空表格有用。

每条都包在 try/except 里：某个对话框构造失败只影响它自己，不会让整批配图断掉。
"""

from __future__ import annotations

import os
import traceback

FAILED: list[str] = []


def _core():
    import make_help_images

    return make_help_images


# ------------------------------------------------------------------ 通用
def _save(image, name: str, pad: int = 12) -> None:
    """image 是 2 倍像素的 QImage；外框按逻辑尺寸画。"""
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QColor, QImage, QPen, QPixmap

    core = _core()
    if isinstance(image, QPixmap):
        image = image.toImage()
    image = image.convertToFormat(QImage.Format.Format_ARGB32)
    width, height = core._logical_size(image)
    canvas, painter = core._canvas(width + pad * 2, height + pad * 2, core._bg_color())
    painter.drawImage(QRectF(pad, pad, width, height), image)
    painter.setPen(QPen(QColor(core._ink_color()), 1))
    painter.drawRect(QRectF(pad - 1, pad - 1, width + 1, height + 1))
    painter.end()
    canvas.save(os.path.join(core.OUT, name))


START_WORDS = ("开始体检", "开始扫描", "扫描", "检测", "开始计算", "开始查找", "计算")


def _click_start(widget) -> bool:
    """很多工具窗要先点一下「开始…」才有数据，抓图前替用户点掉。"""
    from PySide6.QtWidgets import QAbstractButton

    for button in widget.findChildren(QAbstractButton):
        text = button.text()
        if any(word in text for word in START_WORDS):
            button.click()
            return True
    return False


def _shot(widget, name: str, size=None, settle: float = 0.45, start: bool = True) -> None:
    """把一个窗口/对话框抓成图，不真的显示到屏幕上。"""
    from PySide6.QtCore import Qt

    core = _core()
    widget.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    if size:
        widget.resize(*size)
    widget.show()
    core._settle(0.3)
    if start and _click_start(widget):
        settle = max(settle, 2.2)
    core._settle(settle)
    _save(core._render_widget(widget), name)
    widget.hide()


def _grab(widget, name: str, settle: float = 0.25) -> None:
    """只抓某个控件（不涉及窗口显示）。"""
    core = _core()
    core._settle(settle)
    _save(core._render_widget(widget), name)


# ------------------------------------------------------------------ 示意图
def _diagram(name: str, title: str, steps, note: str = "", width: int = 720) -> None:
    """横向流程图：steps = [(主标题, 副说明), ...]，超过 3 步自动换行。"""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QPen

    core = _core()
    box_w, box_h, gap = 200, 84, 40
    per_row = 2 if len(steps) == 4 else 3
    rows = (len(steps) + per_row - 1) // per_row
    height = 54 + rows * (box_h + 46) + (40 if note else 16)
    canvas, painter = core._canvas(width, height, core._bg_color())
    painter.setRenderHint(painter.RenderHint.Antialiasing, True)

    ink = core._ink_color()
    painter.setPen(QColor(ink))
    painter.setFont(QFont(core.FONT_NAME, 12, QFont.Weight.DemiBold))
    painter.drawText(QRectF(20, 12, width - 40, 30), int(Qt.AlignmentFlag.AlignLeft), title)

    for index, (label, sub) in enumerate(steps):
        row = index // per_row
        column = index % per_row
        count = min(per_row, len(steps) - row * per_row)
        row_width = count * box_w + (count - 1) * gap
        x = (width - row_width) / 2 + column * (box_w + gap)
        y = 54 + row * (box_h + 46)
        painter.setPen(QPen(QColor("#ff5c3d"), 2))
        painter.setBrush(QColor(0, 0, 0, 0))
        painter.drawRoundedRect(QRectF(x, y, box_w, box_h), 10, 10)
        painter.setPen(QColor(ink))
        painter.setFont(QFont(core.FONT_NAME, 10, QFont.Weight.DemiBold))
        painter.drawText(
            QRectF(x + 10, y + 14, box_w - 20, 24),
            int(Qt.AlignmentFlag.AlignHCenter),
            label,
        )
        painter.setFont(QFont(core.FONT_NAME, 8))
        painter.drawText(
            QRectF(x + 10, y + 40, box_w - 20, box_h - 48),
            int(Qt.AlignmentFlag.AlignHCenter | Qt.TextFlag.TextWordWrap),
            sub,
        )
        # 箭头（同一行内）
        if column < count - 1:
            ax = x + box_w + 6
            ay = y + box_h / 2
            painter.setPen(QPen(QColor("#ff5c3d"), 2))
            painter.drawLine(int(ax), int(ay), int(ax + gap - 14), int(ay))
            painter.drawLine(int(ax + gap - 20), int(ay - 5), int(ax + gap - 14), int(ay))
            painter.drawLine(int(ax + gap - 20), int(ay + 5), int(ax + gap - 14), int(ay))

    if note:
        painter.setPen(QColor(ink))
        painter.setFont(QFont(core.FONT_NAME, 8))
        painter.drawText(
            QRectF(20, height - 34, width - 40, 24),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            note,
        )
    painter.end()
    canvas.save(os.path.join(core.OUT, name))


# ------------------------------------------------------------------ 各组配图
def _dialog(cls, args, kwargs=None):
    return cls(*args, **(kwargs or {}))


def _crop(widget, rect, name: str, pad: int = 8) -> None:
    """按逻辑坐标裁一块控件出来（内部按 2 倍图裁）。"""
    core = _core()
    image = core._render_widget(widget)
    box = rect.adjusted(-pad, -pad, pad, pad)
    scale = core.SCALE
    crop = image.copy(
        box.left() * scale,
        box.top() * scale,
        box.width() * scale,
        box.height() * scale,
    )
    _save(crop, name, pad=6)


def shots_window(ctx) -> None:
    """从主窗口里裁/切出来的图：标签、筛选、别名、信息侧栏……"""
    from PySide6.QtCore import QRect

    core = _core()
    window = ctx["window"]
    tiles = ctx["tiles"]
    tile = tiles[0]

    # 组：开一个有两组的窗口，能同时看到标签和各自卡片
    from window import MainWindow

    grouped = MainWindow(
        {
            "style": core.STYLE,
            "font_size": core.FONT_SIZE,
            "form": "classic",
            "active_workspace": 0,
            "workspaces": [
                {
                    "name": "项目",
                    "active": 0,
                    "tabs": [
                        {"root": ctx["p"]["项目"], "path": ctx["p"]["项目"]},
                        {"root": ctx["p"]["项目"], "path": os.path.join(ctx["p"]["项目"], "2026 Q4 方案")},
                    ],
                },
                {
                    "name": "素材",
                    "active": 0,
                    "tabs": [{"root": ctx["p"]["素材"], "path": ctx["p"]["素材"]}],
                },
            ],
        }
    )
    grouped.resize(900, 520)
    core._hidden(grouped)
    core._settle(0.9)
    _save(core._render_widget(grouped), "groups.png")
    grouped.hide()

    # 筛选框 + 快筛条
    band = core._rect_of([tile.filter_edit, tile.quick_bar], tile)
    if band is not None:
        _crop(tile, band, "filter.png")

    # 路径别名：地址栏里敲 dl
    tile.path_bar.edit.setText("dl")
    core._settle(0.15)
    _crop(tile, QRect(0, 0, tile.width(), 44), "alias.png", pad=4)
    tile.path_bar.set_path(tile.current_path)

    # 同一文件夹开两张卡片
    from window import MainWindow

    same = MainWindow(
        {
            "style": core.STYLE,
            "font_size": core.FONT_SIZE,
            "form": "classic",
            "tabs": [
                {"root": ctx["p"]["项目"], "path": ctx["p"]["项目"]},
                {"root": ctx["p"]["项目"], "path": ctx["p"]["项目"]},
            ],
        }
    )
    same.resize(760, 460)
    core._hidden(same)
    core._settle(0.8)
    _save(core._render_widget(same), "same-twice.png")
    same.hide()

    # 信息侧栏：开了侧栏要重新排版，否则下面一大片空白
    window.info_dock.show()
    tiles[0].view.selectAll()
    reflow = getattr(window, "_reflow", None)
    if callable(reflow):
        reflow()
    core._settle(0.6)
    _save(core._render_widget(window), "info.png")
    window.info_dock.hide()
    if callable(reflow):
        reflow()

    # 书签栏：塞几条演示书签再拍
    bar = getattr(window, "bookmark_bar", None)
    if bar is not None:
        bar.set_paths(
            [
                ctx["p"]["项目"],
                ctx["p"]["素材"],
                ctx["p"]["下载"],
                os.path.join(ctx["p"]["项目"], "2026 Q4 方案"),
            ]
        )
        core._settle(0.3)
        _crop(window, QRect(0, bar.y(), window.width(), bar.height()), "bookmark.png", pad=4)
        bar.set_paths([])


def shots_menus(ctx) -> None:
    """菜单类：把 QMenu 单独摊开抓图。"""
    from PySide6.QtWidgets import QMenu

    core = _core()
    window = ctx["window"]

    def menu_shot(menu: QMenu, name: str) -> None:
        menu.setAttribute(__import__("PySide6.QtCore", fromlist=["Qt"]).Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        menu.show()
        core._settle(0.3)
        _save(menu.grab(), name, pad=8)
        menu.hide()

    for attr, name in (
        ("groups_menu", "restore.png"),
        ("settings_menu", "settings.png"),
    ):
        menu = getattr(window, attr, None)
        if menu is None:
            continue
        try:
            rebuild = getattr(window, "_rebuild_groups_menu" if attr == "groups_menu" else "_rebuild_settings_menu", None)
            if callable(rebuild):
                rebuild()
            menu_shot(menu, name)
        except Exception:  # noqa: BLE001
            FAILED.append(name)


def _prepare_backup_demo() -> None:
    """备份窗口会读真实设置（快照目录、WebDAV 账号），换成演示的再拍。"""
    import zipfile

    core = _core()
    import backup

    folder = os.path.join(core.DEMO, "本地快照")
    os.makedirs(folder, exist_ok=True)
    import json

    import backupdata

    demos = [
        ("20261208-125107", "exit", ["state", "ignore", "aliases"]),
        ("20261207-203230", "exit", ["state", "ignore"]),
        ("20261207-180533", "manual", ["state", "ignore", "audit"]),
        ("20261206-091240", "before-restore", ["state"]),
    ]
    for stamp, kind, keys in demos:
        path = os.path.join(folder, f"quickfolders-backup-{stamp}-{kind}.zip")
        manifest = {
            "format": backupdata.FORMAT_VERSION,
            "app": "快捷文件夹打开",
            "created": 0,
            "kind": kind,
            "keys": keys,
            "requested": keys,
            "items": [{"path": f"{key}.json", "bytes": 2048} for key in keys],
            "bytes": 2048 * len(keys),
        }
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr(backupdata.MANIFEST_NAME, json.dumps(manifest, ensure_ascii=False))
            for key in keys:
                archive.writestr(f"{key}.json", "{}")

    settings = dict(backup.DEFAULT_SETTINGS)
    settings["local_dir"] = folder
    settings["webdav"] = {
        "url": "https://dav.example.com/dav/",
        "user": "demo",
        "password": "demo-password",
        "dir": "快捷文件夹打开",
    }
    backup.load_settings = lambda: dict(settings)


def shots_dialogs(ctx) -> None:
    """各种工具窗口。构造失败就记下来，不影响别的。"""
    window = ctx["window"]
    tiles = ctx["tiles"]
    project = ctx["p"]["项目"]
    files = ctx["files"]

    import backup_dialog
    import batch_rename
    import bulkfolder
    import conflict_dialog
    import dirpicker
    import diskclean
    import dualpanel
    import folderdupes_dialog
    import foldertemplate_dialog
    import linkscan
    import meta_dialog
    import moveto
    import netplaces
    import palette_dialog
    import organize
    import report_dialogs
    import scheduler
    import search_dialog
    import shelf
    import similar
    import sizealert_dialog
    import smartfolder
    import tilemanager
    import tilewindow
    import undohistory

    _prepare_backup_demo()

    plan = [
        ("tilemanager.png", lambda: tilemanager.TileManagerDialog(window)),
        ("undohistory.png", lambda: undohistory.UndoHistoryDialog(window)),
        ("shelf.png", lambda: shelf.ShelfWindow(window)),
        ("backup.png", lambda: backup_dialog.BackupDialog(window)),
        ("search.png", lambda: search_dialog.SearchDialog(tiles[0], window)),
        ("smartfolder.png", lambda: smartfolder.SmartFolderDialog(window)),
        ("conflict.png", lambda: conflict_dialog.ConflictDialog(["需求说明.docx", "预算表.xlsx"], ctx["p"]["下载"], window)),
        ("moveto.png", lambda: moveto.MoveToDialog([files["docx"]], [project], True, window)),
        ("rename.png", lambda: batch_rename.BatchRenameDialog([files["docx"], files["xlsx"]], window)),
        ("bulkfolder.png", lambda: bulkfolder.BulkFolderDialog(project, window)),
        ("foldertpl.png", lambda: foldertemplate_dialog.FolderTemplateDialog(project, window)),
        ("folderdupes.png", lambda: folderdupes_dialog.FolderDupesDialog(project, window)),
        ("bigfiles.png", lambda: diskclean.BigFileDialog(ctx["p"]["下载"], window)),
        ("emptydirs.png", lambda: diskclean.EmptyDirDialog(ctx["p"]["下载"], window)),
        ("similar.png", lambda: similar.SimilarImageDialog(ctx["p"]["素材"], window)),
        ("organize.png", lambda: organize.OrganizeDialog(project, window)),
        ("schedule.png", lambda: scheduler.SyncScheduleDialog(window)),
        ("meta.png", lambda: meta_dialog.MetaDialog([files["docx"]], window)),
        ("sizealert.png", lambda: sizealert_dialog.SizeAlertDialog(project, None, window)),
        ("linkdetect.png", lambda: linkscan.LinkDialog(project, window)),
        ("dirtree.png", lambda: dirpicker.DirTreePopup(project, window)),
        ("netplace.png", lambda: netplaces.NetPlaceDialog(window)),
        ("look.png", lambda: palette_dialog.PaletteDialog(_core().STYLE, lambda _k: None, window)),
        ("dual.png", lambda: dualpanel.DualPaneDialog(ctx["p"]["项目"], ctx["p"]["素材"], window)),
        ("today.png", lambda: report_dialogs.TodayDialog([project], window)),
        ("sizetrend.png", lambda: report_dialogs.SizeTrendDialog(project, window)),
        ("exportlist.png", lambda: report_dialogs.ExportListDialog(project, window)),
        ("checkup.png", lambda: report_dialogs.CheckupDialog(ctx["p"]["下载"], window)),
        ("detach.png", lambda: tilewindow.TileWindow(project, window.model, window)),
    ]
    for name, builder in plan:
        try:
            widget = builder()
            _shot(widget, name, settle=0.7)
        except Exception:  # noqa: BLE001
            FAILED.append(name)
            traceback.print_exc()


def shots_reports(ctx) -> None:
    """目录洞察里靠扫描的窗口：给它们时间跑完再抓。"""
    window = ctx["window"]
    project = ctx["p"]["项目"]

    import treemap

    plan = [
        ("treemap.png", lambda: treemap.TreemapDialog(project, window)),
    ]
    for name, builder in plan:
        try:
            widget = builder()
            _shot(widget, name, settle=2.5)
        except Exception:  # noqa: BLE001
            FAILED.append(name)
            traceback.print_exc()


def shots_diagrams(ctx) -> None:
    """没有窗口可拍的，画流程图。"""
    _diagram(
        "dnd.png",
        "拖拽搬文件：拖到哪，就放到哪",
        [
            ("在卡片里选中", "可以多选，Ctrl / Shift"),
            ("按住拖到目标卡片", "默认复制；按住 Shift = 移动"),
            ("落在文件夹行上", "直接放进那个子目录"),
            ("松手即完成", "同名会弹「怎么处理」"),
        ],
        note="拖到卡片顶部的地址栏 = 移动到这张卡片正在看的目录。",
    )
    _diagram(
        "undo.png",
        "撤销：只回退「文件操作」，不动磁盘快照",
        [
            ("做了什么", "重命名 / 移动 / 复制 / 新建 / 批量改名"),
            ("Ctrl+Z", "栈顶那一步回退"),
            ("Ctrl+Shift+Z", "再往前推回去"),
            ("删除不进撤销栈", "去回收站还原"),
        ],
        note="撤销历史（工具 → 撤销历史）能看到最近几十步，随时跳回。",
    )
    _diagram(
        "single.png",
        "单实例：再点一次不会开第二个进程",
        [
            ("已有一个窗口", "常驻后台"),
            ("从资源管理器右键", "「用快捷文件夹打开」"),
            ("新进程把路径交过去", "走本地命名管道"),
            ("老窗口并进新卡片", "新进程自己退出"),
        ],
        note="命令行也一样：quickfolders.exe --open \"D:\\某个目录\"。",
    )
    _diagram(
        "hotkey.png",
        "三种「随时叫出来」的方式",
        [
            ("全局热键", "Ctrl+Alt+Space，任何程序前面都能按"),
            ("托盘图标", "单击显示 / 隐藏，右键出菜单"),
            ("开机启动", "设置 → 开机启动，登录就挂在托盘"),
        ],
        note="热键被占用时程序会提示，可在 系统 → 快捷键 里换一个。",
    )
    _diagram(
        "notify.png",
        "托盘通知：长任务不用守着",
        [
            ("开始执行", "复制 / 移动 / 解压 / 备份"),
            ("右下角气泡", "进度和结果"),
            ("失败单独提示", "错误原因直接写在气泡里"),
        ],
        note="设置里可以关掉通知；关掉后结果只写状态栏。",
    )
    _diagram(
        "linknav.png",
        "联动导航：一张卡动，别的跟着动",
        [
            ("打开联动", "工具 → 联动导航"),
            ("在一张卡里进子目录", "比如 2026 Q4 方案"),
            ("同名目录自动跟随", "别的卡也跳到自己的同名目录"),
        ],
        note="适合「同一套结构、不同年份 / 不同病人」的并排对比。",
    )
    _diagram(
        "livewatch.png",
        "外部改动自动刷新",
        [
            ("别的程序写入文件", "下载完成、解压、编译产物"),
            ("文件系统通知", "Windows 的目录变更事件"),
            ("卡片自己刷新", "不用按 F5"),
        ],
        note="一次写入很多文件时会攒一下再刷，避免卡顿。",
    )
    _diagram(
        "ignorerules.png",
        "忽略规则：统计时跳过噪音目录",
        [
            ("默认忽略", "node_modules / .git / __pycache__ / $RECYCLE.BIN"),
            ("自定义", "工具 → 忽略规则，一行一条"),
            ("只影响统计", "文件照常显示，只是不计入大小"),
        ],
        note="规则存在 userdata/ignore.json，跟着备份一起走。",
    )
    _diagram(
        "typeahead.png",
        "敲字直接跳",
        [
            ("焦点在文件列表", "不用点搜索框"),
            ("敲 re", "跳到第一个 re 开头的项"),
            ("继续敲", "在当前前缀里继续收窄"),
            ("Esc", "清掉这次输入"),
        ],
        note="和资源管理器的手感一样；输入框有焦点时不会抢键。",
    )
    _diagram(
        "favorite.png",
        "收藏路径：常用目录一键到",
        [
            ("Ctrl+D", "收藏 / 取消收藏当前目录"),
            ("地址栏输入时", "收藏项参与补全"),
            ("工具 → 收藏", "列表里点一下直接跳"),
        ],
        note="收藏存在 userdata/state.json，跟备份一起走。",
    )
    _diagram(
        "photorename.png",
        "按拍摄日期重命名照片",
        [
            ("选中一批照片", "JPG / HEIC / RAW"),
            ("读 EXIF 拍摄时间", "没有 EXIF 就用修改时间"),
            ("按模板改名", "2026-12-08_143000.jpg"),
            ("Ctrl+Z 可撤销", "改错了能退回"),
        ],
        note="同一天同秒的会加 -1 -2 后缀，不会互相覆盖。",
    )
    _diagram(
        "crumbdrop.png",
        "拖到地址栏 = 搬到当前目录",
        [
            ("从别的卡片选中文件", "或从资源管理器拖进来"),
            ("拖到卡片顶部地址栏", "整条都会亮起来"),
            ("松手", "移动到这张卡片正在看的目录"),
        ],
        note="同名文件走和「粘贴」一样的冲突处理。",
    )
    _diagram(
        "restore.png",
        "找回上次的样子：三层机制",
        [
            ("自动恢复", "关掉再开，组/卡片/目录/视图全回来"),
            ("★ 常用", "把一组文件夹存成固定组合"),
            ("场景", "连视图、排序、筛选一起存"),
        ],
        note="右键组标签 → 存为常用组合；设置 → 场景 管场景。",
    )
    _diagram(
        "faq-paste.png",
        "粘贴没反应？按这个顺序查",
        [
            ("剪贴板里真有文件吗", "资源管理器复制后稍等一下"),
            ("卡片有焦点吗", "点一下卡片空白处再 Ctrl+V"),
            ("是不是弹了同名框", "同名文件要先选「替换 / 跳过」"),
        ],
        note="还是不行：工具 → 操作日志 看有没有记录到这一步。",
    )
    _diagram(
        "faq-deleted.png",
        "删掉的文件去哪了",
        [
            ("Delete", "进回收站，工具 → 回收站 能还原"),
            ("Shift+Delete", "直接删除，不进回收站"),
            ("回收站里也没有", "可能被别的清理工具清掉了"),
        ],
        note="本程序不自己维护「已删除」副本，回收站就是 Windows 那个。",
    )
    _diagram(
        "faq-everything.png",
        "全盘搜说找不到 Everything",
        [
            ("缺 es.exe", "程序会问一句，点「下载」自动解到 tools/"),
            ("Everything 没在跑", "自动后台拉起，不弹窗"),
            ("被安全软件拦了", "手动允许一次，或改用「搜子目录」"),
        ],
        note="没有 Everything 也能用：卡片里的「搜子目录」是纯 Python 递归。",
    )
    _diagram(
        "faq-search.png",
        "搜不到东西？",
        [
            ("范围对不对", "当前文件夹 / 子目录 / 全盘，三个范围不同"),
            ("条件是不是互相打架", "大小>10M 且 修改<7d 可能真的没有"),
            ("中文 / 空格", "多词是 AND，不是 OR"),
        ],
        note="搜索窗口会显示翻译后的真实查询，看得见就不会觉得是黑箱。",
    )
    _diagram(
        "faq-config.png",
        "配置文件在哪",
        [
            ("userdata/", "state.json、忽略规则、别名、收藏"),
            ("整个目录可搬走", "换机器复制过去就是同一套配置"),
            ("想清空", "关掉程序，删掉 userdata/ 再开"),
        ],
        note="⇅ 备份 能把 userdata 里勾选的项打成 zip，也能一键还原。",
    )
    _diagram(
        "faq-start.png",
        "功能太多，从哪开始",
        [
            ("先只做一件事", "加两个常用文件夹，摊开看"),
            ("用一周", "顺手了就试 Ctrl+P 找功能"),
            ("要什么搜什么", "F1 → 搜索框 输入你想到的词"),
        ],
        note="说明书左边按「要做的事」分类，不按菜单分类。",
    )
    _diagram(
        "reopen.png",
        "关错了怎么办",
        [
            ("Ctrl+Shift+T", "重新打开刚关掉的组"),
            ("连按几次", "按关闭的倒序一个个回来"),
            ("最多记 10 个", "再早就真的没了"),
        ],
        note="关组只是把卡片收起来，磁盘上的文件一个都没动。",
    )
    _diagram(
        "copy.png",
        "复制 / 剪切 / 粘贴：和资源管理器互通",
        [
            ("Ctrl+C / Ctrl+X", "同时写进 Windows 剪贴板"),
            ("Ctrl+V", "粘到当前卡片；也能去资源管理器粘"),
            ("同名先问", "替换 / 跳过 / 重命名，可勾「全部照此办理」"),
        ],
        note="从资源管理器复制、到本程序粘贴，反过来也行。",
    )
    _diagram(
        "carousel.png",
        "看板轮播：大屏上自动翻页",
        [
            ("打开轮播", "设置 → 轮播，选秒数和模式"),
            ("按组轮播", "或者按卡片轮播"),
            ("按任意键停", "鼠标一动就停下，不抢操作"),
        ],
        note="适合挂在副屏当值班看板，平时不影响主窗口。",
    )
    _diagram(
        "layouttpl.png",
        "布局模板：常用排法存下来",
        [
            ("调好一次", "列数、卡片宽度、平铺还是单页"),
            ("存成模板", "设置 → 布局 → 保存当前"),
            ("下次一键套用", "换显示器 / 换场景不用重调"),
        ],
        note="模板存在 state.json 的 layout_presets 里，跟着备份走。",
    )
    _diagram(
        "everything.png",
        "全盘搜：走 Everything 索引",
        [
            ("输入关键词", "支持 大小>10M 修改<7d 类型:pdf"),
            ("翻译成 Everything 语法", "窗口里能看到真实查询"),
            ("结果就地处理", "右键定位 / 打开 / 加入当前组"),
        ],
        note="没装 Everything 也能用：缺 es.exe 时会问一句再下载。",
    )


def shots_more(ctx) -> None:
    """第二批：命令面板、预览、压缩包、十六进制、回收站、标签、备注……"""
    core = _core()
    window = ctx["window"]
    tiles = ctx["tiles"]
    tile = tiles[0]
    project = ctx["p"]["项目"]
    zip_path = ctx["files"]["zip"]
    docx = ctx["files"]["docx"]

    import auto_tag_dialog
    import command_palette
    import compare_dialog
    import fingerprint_dialog
    import hexview
    import recyclebin_dialog
    import shortcuts_dialog
    import snapshot_dialog

    plan = [
        ("palette.png", lambda: command_palette.CommandPalette(window._command_list(), window), 0.5),
        ("keys.png", lambda: shortcuts_dialog.ShortcutsDialog(window._state, window), 0.5),
        ("compare.png", lambda: compare_dialog.CompareDialog(tiles[0], tiles[1], window), 0.5),
        ("hex.png", lambda: hexview.HexViewDialog(zip_path, window), 0.5),
        ("delete.png", lambda: recyclebin_dialog.RecycleBinDialog(window), 0.6),
        ("autotag.png", lambda: auto_tag_dialog.AutoTagDialog([], window), 0.4),
        ("dirfingerprint.png", lambda: fingerprint_dialog.FingerprintDialog(project, window), 0.5),
        ("snapshot.png", lambda: snapshot_dialog.SnapshotDialog(project, window), 1.2),
    ]
    for name, builder, settle in plan:
        try:
            _shot(builder(), name, settle=settle, start=False)
        except Exception:  # noqa: BLE001
            FAILED.append(name)
            traceback.print_exc()

    # 空格预览：选中图片后把浮层叫出来
    try:
        tile.view.setCurrentIndex(tile._proxy.index(0, 0))
        for _ in range(3):
            from PySide6.QtWidgets import QApplication

            QApplication.processEvents()
        tile._preview.toggle()
        core._settle(0.6)
        popup = tile._preview.popup
        if popup is not None:
            _save(core._render_widget(popup), "preview.png")
            tile._preview.hide()
    except Exception:  # noqa: BLE001
        FAILED.append("preview.png")
        traceback.print_exc()

    # 压缩包内浏览
    try:
        if tile.enter_archive(zip_path):
            core._settle(0.8)
            _save(core._render_widget(tile), "archive.png")
            tile.exit_archive()
    except Exception:  # noqa: BLE001
        FAILED.append("archive.png")
        traceback.print_exc()

    # 标签 + 备注 + 只读锁：都体现在卡片上
    try:
        tile._apply_tag([docx], color="#e05c5c", star=True)
        tile.set_note("方案定稿前不要动这里，改完记得同步到共享盘。")
        core._settle(0.5)
        _save(core._render_widget(tile), "tags.png")
        tile._apply_tag([docx], color="", star=False)
        tile.set_note("")
    except Exception:  # noqa: BLE001
        FAILED.append("tags.png")
        traceback.print_exc()

    try:
        tile.set_locked(True)
        core._settle(0.3)
        _save(core._render_widget(tile), "lock.png")
        tile.set_locked(False)
    except Exception:  # noqa: BLE001
        FAILED.append("lock.png")
        traceback.print_exc()

    # 文件夹大小列：详情视图 + 打开大小统计
    try:
        tile.set_view_mode("details")
        tile.set_show_folder_size(True)
        core._settle(1.2)
        _save(core._render_widget(tile), "foldersize.png")
        tile.set_view_mode("list")
    except Exception:  # noqa: BLE001
        FAILED.append("foldersize.png")
        traceback.print_exc()


def run(ctx) -> None:
    for group in (
        shots_window,
        shots_menus,
        shots_dialogs,
        shots_reports,
        shots_more,
        shots_diagrams,
    ):
        try:
            group(ctx)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
    if FAILED:
        print("配图失败：", ", ".join(sorted(set(FAILED))))
