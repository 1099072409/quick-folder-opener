"""「打开方式」：自己列应用，不再依赖系统那个飘到主屏的选择框。

Windows 11 的「选取应用」是 explorer.exe 里的 XAML 岛，窗口拿不到也挪不动
（日志里只能看到 `Open With Dummy Window Class For Interim Dialog` 这种离屏占位窗），
所以之前怎么调都只能落在主屏。这里直接从注册表把「这类文件能用的程序」列出来，
用我们自己的对话框选——位置跟着主窗口走，也不会等 2 秒。
"""

from __future__ import annotations

import os
import subprocess
import sys

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMessageBox,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)


def _reg():
    import winreg

    return winreg


def _read(hive, path: str, name: str = "") -> str:
    try:
        winreg = _reg()
        with winreg.OpenKey(hive, path) as key:
            value, _kind = winreg.QueryValueEx(key, name)
            return str(value)
    except Exception:  # noqa: BLE001
        return ""


def _exe_from_command(command: str) -> str:
    """从 `"C:\\x\\a.exe" "%1"` 里把 exe 抠出来。"""
    text = (command or "").strip()
    if not text:
        return ""
    if text.startswith('"'):
        end = text.find('"', 1)
        return text[1:end] if end > 0 else ""
    return text.split(" ")[0]


# App Paths 里没有、但几乎每台机器都在的老位置
KNOWN_PATHS = {
    "wmplayer.exe": r"\Windows Media Player\wmplayer.exe",
    "mspaint.exe": r"\System32\mspaint.exe",
    "notepad.exe": r"\System32\notepad.exe",
}


def _app_path(exe_name: str) -> str:
    """按文件名在 App Paths 里找完整路径，找不到再试几个老位置。"""
    winreg = _reg()
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        base = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"
        path = _read(hive, f"{base}\\{exe_name}", "")
        if path and os.path.isfile(path):
            return path
    suffix = KNOWN_PATHS.get(exe_name.lower())
    if suffix:
        for root in (os.environ.get("ProgramFiles", ""), os.environ.get("SystemRoot", "")):
            if root:
                candidate = root + suffix
                if os.path.isfile(candidate):
                    return candidate
    return ""


KNOWN_APPS = {
    "winword": "Word",
    "excel": "Excel",
    "powerpnt": "PowerPoint",
    "msaccess": "Access",
    "outlook": "Outlook",
    "onenote": "OneNote",
    "visio": "Visio",
    "mspub": "Publisher",
    "wps": "WPS Office",
    "et": "WPS 表格",
    "wpp": "WPS 演示",
    "notepad": "记事本",
    "notepad++": "Notepad++",
    "code": "VS Code",
    "msedge": "Edge",
    "chrome": "Chrome",
    "firefox": "Firefox",
    "mspaint": "画图",
    "photos": "照片",
    "explorer": "资源管理器",
    "7zfm": "7-Zip",
    "winrar": "WinRAR",
    "acrobat": "Acrobat",
    "acrord32": "Acrobat Reader",
    "photoshop": "Photoshop",
    "illustrator": "Illustrator",
    "rstudio": "RStudio",
    "rguirunner": "R GUI",
    "jabref": "JabRef",
    "zotero": "Zotero",
    "vlc": "VLC",
    "potplayermini64": "PotPlayer",
}


def _app_name(exe: str) -> str:
    """程序自己登记的名字（ApplicationName / FriendlyAppName），没有就用文件名。"""
    winreg = _reg()
    base = os.path.basename(exe)
    known = KNOWN_APPS.get(os.path.splitext(base)[0].lower())
    if known:
        return known
    for sub in ("Application\\ApplicationName", "FriendlyAppName"):
        for hive in (winreg.HKEY_CLASSES_ROOT, winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            root = "Applications" if hive == winreg.HKEY_CLASSES_ROOT else (
                r"SOFTWARE\Classes\Applications"
            )
            name = _read(hive, f"{root}\\{base}\\{sub}".replace("\\\\", "\\"), "")
            if name:
                return name
    return os.path.splitext(base)[0]


# 注册表里查不到（或太少）时，按类别补几个「装了的」常用程序
CATEGORY_APPS = {
    "office-doc": ["WINWORD.EXE", "wps.exe"],
    "office-sheet": ["EXCEL.EXE", "et.exe", "wps.exe"],
    "office-slide": ["POWERPNT.EXE", "wpp.exe", "wps.exe"],
    "office": ["WINWORD.EXE", "EXCEL.EXE", "POWERPNT.EXE", "wps.exe", "et.exe", "wpp.exe"],
    "text": ["notepad.exe", "Code.exe", "notepad++.exe", "sublime_text.exe", "wps.exe"],
    "code": ["Code.exe", "rstudio.exe", "notepad++.exe", "sublime_text.exe", "notepad.exe"],
    "image": ["mspaint.exe", "Photoshop.exe", "Illustrator.exe", "photolaunch.exe"],
    "media": ["vlc.exe", "PotPlayerMini64.exe", "mpc-hc64.exe", "wmplayer.exe"],
    "archive": ["WinRAR.exe", "7zFM.exe", "Bandizip.exe", "WinZip64.exe"],
    "pdf": ["Acrobat.exe", "AcroRd32.exe", "msedge.exe", "SumatraPDF.exe"],
    "data": ["rstudio.exe", "Code.exe", "notepad.exe"],
}

EXT_CATEGORY = {}
for _exts, _cat in (
    (".doc .docx .docm .dot .dotx .rtf .odt .wps", "office-doc"),
    (".xls .xlsx .xlsm .xlt .xltx .csv .tsv .ods .et", "office-sheet"),
    (".ppt .pptx .pptm .pot .potx .pps .ppsx .odp .wpp", "office-slide"),
    (".one .vsd .vsdx .mpp .pub", "office"),
    (".txt .log .ini .cfg .conf .json .yml .yaml .xml .html .htm .css .js .ts .jsx .tsx .vue .py "
     ".ps1 .bat .cmd .sh .bash .zsh .sql .toml .md .markdown .rst .tex .bib .properties .env "
     ".gitignore .dockerfile .makefile .cmake .gradle .lua .php .rb .go .rs .java .kt .c .h .cpp "
     ".hpp .cs .swift .m .r", "text"),
    (".rmd .qmd .ipynb .rds .rda .rdata .do .sas .sav .dta .sas7bdat .rproj", "code"),
    (".png .jpg .jpeg .gif .bmp .webp .ico .tif .tiff .svg .psd .ai .eps .heic .heif .avif .raw "
     ".cr2 .nef .arw .dng .jfif .jxl", "image"),
    (".mp4 .mkv .avi .mov .wmv .flv .webm .m4v .mpg .mpeg .ts .m2ts .3gp .rmvb .mp3 .wav .flac "
     ".aac .m4a .ogg .opus .wma .aiff .srt .ass .vtt .lrc", "media"),
    (".zip .rar .7z .tar .gz .bz2 .xz .tgz .tbz2 .cab .iso .img .zst .lz4 .jar .war", "archive"),
    (".pdf .djvu .djv .epub .mobi .azw3 .caj .kdh .nh .pdg .xps", "pdf"),
    (".feather .parquet .h5 .hdf5 .nc .nc4 .mat .fits .bam .sam .vcf .bed .gtf .gff .fastq .fasta "
     ".fa .bcf .bw .bigwig", "data"),
    (".ttf .otf .ttc .woff .woff2 .fon", "text"),
    (".dwg .dxf .step .stp .igs .iges .stl .obj .fbx .3ds .blend .skp", "image"),
):
    for _e in _exts.split():
        EXT_CATEGORY[_e] = _cat


def _default_progid(ext: str) -> str:
    winreg = _reg()
    for hive, path in (
        (winreg.HKEY_CURRENT_USER, f"Software\\Classes\\{ext}"),
        (winreg.HKEY_CLASSES_ROOT, ext),
    ):
        value = _read(hive, path, "")
        if value:
            return value
    return ""


def handlers_for(ext: str) -> list[dict]:
    """这类扩展名能用哪些程序打开：按注册表里的 OpenWith 列表。"""
    winreg = _reg()
    ext = (ext or "").lower()
    if not ext:
        return []
    if not ext.startswith("."):
        ext = "." + ext
    found: dict[str, dict] = {}

    def add(exe: str, name: str = "") -> None:
        if not exe or not os.path.isfile(exe):
            return
        key = os.path.normcase(exe)
        if key in found:
            return
        found[key] = {"exe": exe, "name": _app_name(exe) or name}

    # ① 打开方式里的「推荐应用」：.ext\OpenWithProgids → progid → command
    progids = []
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, f"{ext}\\OpenWithProgids") as key:
            index = 0
            while True:
                try:
                    name, _value, _kind = winreg.EnumValue(key, index)
                except OSError:
                    break
                progids.append(name)
                index += 1
    except Exception:  # noqa: BLE001
        pass

    for progid in progids:
        command = _read(winreg.HKEY_CLASSES_ROOT, f"{progid}\\shell\\open\\command")
        name = _read(winreg.HKEY_CLASSES_ROOT, progid, "")
        add(_exe_from_command(command), name)

    # ② 老式的 OpenWithList：里面只有 exe 名，去 App Paths 找路径
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, f"{ext}\\OpenWithList") as key:
            index = 0
            while True:
                try:
                    name, _value, _kind = winreg.EnumValue(key, index)
                except OSError:
                    break
                index += 1
                if name.lower() in ("mrulist", "default"):
                    continue
                add(_app_path(name))
    except Exception:  # noqa: BLE001
        pass

    # ③ 用户自己的「打开方式」列表：HKCU\...\FileExts\.ext\OpenWithList
    user_list = (
        r"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts"
        + f"\\{ext}\\OpenWithList"
    )
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, user_list) as key:
            index = 0
            while True:
                try:
                    name, value, _kind = winreg.EnumValue(key, index)
                except OSError:
                    break
                index += 1
                if name.lower() == "mruList":
                    continue
                if isinstance(value, str) and value.lower().endswith(".exe"):
                    add(_app_path(value) or _exe_from_command(
                        _read(winreg.HKEY_CLASSES_ROOT, f"Applications\\{value}\\shell\\open\\command")
                    ))
    except Exception:  # noqa: BLE001
        pass

    # ④ 程序自己声明支持的扩展名：HKCR\Applications\*.exe\SupportedTypes
    #    Office（WINWORD/EXCEL/POWERPNT）就是靠这个登记的，光看 .docx 的 OpenWithProgids 抓不到
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "Applications") as apps:
            index = 0
            while True:
                try:
                    exe_name = winreg.EnumKey(apps, index)
                except OSError:
                    break
                index += 1
                if not exe_name.lower().endswith(".exe"):
                    continue
                supported = []
                try:
                    with winreg.OpenKey(
                        winreg.HKEY_CLASSES_ROOT, f"Applications\\{exe_name}\\SupportedTypes"
                    ) as key:
                        sub = 0
                        while True:
                            try:
                                value_name, _v, _k = winreg.EnumValue(key, sub)
                            except OSError:
                                break
                            sub += 1
                            supported.append(value_name.lower())
                except Exception:  # noqa: BLE001
                    continue
                if ext not in supported:
                    continue
                command = _read(
                    winreg.HKEY_CLASSES_ROOT, f"Applications\\{exe_name}\\shell\\open\\command"
                )
                add(_exe_from_command(command) or _app_path(exe_name))
    except Exception:  # noqa: BLE001
        pass

    # ⑤ 用户级的 OpenWithProgids（HKCU 覆盖 HKCR 的那部分）
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts"
            + f"\\{ext}\\OpenWithProgids",
        ) as key:
            index = 0
            while True:
                try:
                    progid, _v, _k = winreg.EnumValue(key, index)
                except OSError:
                    break
                index += 1
                add(_exe_from_command(
                    _read(winreg.HKEY_CLASSES_ROOT, f"{progid}\\shell\\open\\command")
                ))
    except Exception:  # noqa: BLE001
        pass

    # ⑥ 默认打开方式也列出来（放最前面），它往往就是用户最想用的那个
    default_exe = _exe_from_command(
        _read(winreg.HKEY_CLASSES_ROOT, f"{_default_progid(ext)}\\shell\\open\\command")
    )
    add(default_exe)
    if default_exe:
        key = os.path.normcase(default_exe)
        if key in found:
            found[key]["default"] = True

    rows = list(found.values())
    # 再按扩展名类别补几个「装了的」常用程序：注册表常常漏掉 Office / RStudio 这类
    for exe_name in CATEGORY_APPS.get(EXT_CATEGORY.get(ext, ""), []):
        add(_app_path(exe_name))
    if not found:
        for exe_name in ("notepad.exe", "Code.exe", "msedge.exe"):
            add(_app_path(exe_name))

    rows = list(found.values())
    rows.sort(key=lambda row: (not row.get("default"), row["name"].lower()))
    return rows[:12]


def _write_default(hive, path: str, value: str) -> bool:
    try:
        winreg = _reg()
        with winreg.CreateKeyEx(hive, path, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, value)
        return True
    except Exception:  # noqa: BLE001
        return False


def set_default(ext: str, exe: str) -> tuple[bool, str]:
    r"""把某个程序设为这类文件的默认打开方式（写在 HKCU，可撤销）。

    写的是 `HKCU\Software\Classes\.ext` 的默认值 + OpenWithProgids。
    如果系统里已经用「始终」固定过（UserChoice 带哈希，微软不让改），这里写了也不生效，
    返回的第二项会说明，界面上再引导去「默认应用」设置。
    """
    winreg = _reg()
    ext = (ext or "").lower()
    if not ext.startswith("."):
        ext = "." + ext
    if not ext or not os.path.isfile(exe):
        return False, "路径不对"

    base = os.path.basename(exe)
    progid = ""
    # ① 已有 progid 指向这个 exe 就复用
    for candidate in _progids_for(ext):
        command = _read(winreg.HKEY_CLASSES_ROOT, f"{candidate}\\shell\\open\\command")
        if os.path.normcase(_exe_from_command(command)) == os.path.normcase(exe):
            progid = candidate
            break
    # ② 没有就登记一个 Applications\<exe> 的 progid
    if not progid:
        progid = f"Applications\\{base}"
        _write_default(
            winreg.HKEY_CURRENT_USER,
            f"Software\\Classes\\Applications\\{base}\\shell\\open\\command",
            f'"{exe}" "%1"',
        )
    # ③ 写扩展名的默认值 + 打开方式候选
    ok = _write_default(winreg.HKEY_CURRENT_USER, f"Software\\Classes\\{ext}", progid)
    try:
        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER,
            f"Software\\Classes\\{ext}\\OpenWithProgids",
            0,
            winreg.KEY_SET_VALUE,
        ) as key:
            winreg.SetValueEx(key, progid, 0, winreg.REG_NONE, b"")
    except Exception:  # noqa: BLE001
        pass

    try:
        import ctypes

        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)  # 关联变了，刷新图标
    except Exception:  # noqa: BLE001
        pass

    if not ok:
        return False, "写注册表被拦了"
    return True, "已设为默认（HKCU）；如果系统里用「始终」固定过，请到默认应用里改"


def _progids_for(ext: str) -> list[str]:
    winreg = _reg()
    out: list[str] = []
    for hive, path in (
        (winreg.HKEY_CLASSES_ROOT, f"{ext}\\OpenWithProgids"),
        (
            winreg.HKEY_CURRENT_USER,
            r"Software\\Microsoft\\Windows\\CurrentVersion\\Explorer\\FileExts"
            + f"\\{ext}\\OpenWithProgids",
        ),
    ):
        try:
            with winreg.OpenKey(hive, path) as key:
                index = 0
                while True:
                    try:
                        name, _value, _kind = winreg.EnumValue(key, index)
                    except OSError:
                        break
                    index += 1
                    out.append(name)
        except Exception:  # noqa: BLE001
            continue
    return out


def launch(exe: str, path: str) -> bool:
    """用指定程序打开某个文件。"""
    try:
        if sys.platform.startswith("win"):
            subprocess.Popen([exe, os.path.normpath(path)], close_fds=True)
        else:
            subprocess.Popen([exe, path])
        return True
    except Exception:  # noqa: BLE001
        return False


class OpenWithDialog(QDialog):
    """挑一个程序打开这个文件。"""

    def __init__(self, path: str, parent=None) -> None:
        super().__init__(parent)
        self.path = os.path.normpath(path)
        self.chosen = ""
        self.use_shell = False
        ext = os.path.splitext(self.path)[1].lower()

        self.setWindowTitle(f"打开方式 — {os.path.basename(self.path)}")
        self.resize(560, 460)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        tip = QLabel(f"{ext or '这个文件'} 可以用下面这些程序打开（双击即打开）", self)
        tip.setObjectName("Hint")
        layout.addWidget(tip)

        self.list = QListWidget(self)
        self.list.setIconSize(QSize(20, 20))
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.itemDoubleClicked.connect(lambda _item: self._accept_current())
        layout.addWidget(self.list, 1)

        for row in handlers_for(ext):
            label = row["name"] + ("（默认）" if row.get("default") else "")
            item = QListWidgetItem(QIcon(row["exe"]), label)
            item.setData(Qt.ItemDataRole.UserRole, row["exe"])
            item.setToolTip(row["exe"])
            self.list.addItem(item)
        if self.list.count():
            self.list.setCurrentRow(0)
        else:
            placeholder = QListWidgetItem("没有登记过的程序，点「浏览其他程序…」自己挑一个")
            placeholder.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list.addItem(placeholder)

        self.default_check = QCheckBox("同时设为这类文件的默认打开方式（写 HKCU，可撤销）", self)
        self.default_check.setToolTip(
            "勾上以后，选中的程序会成为 .ext 的默认程序。\n"
            "如果系统里已经用「始终」固定过，Windows 不允许改，需要到默认应用里手动设。"
        )
        layout.addWidget(self.default_check)

        foot = QHBoxLayout()
        self.settings_btn = QPushButton("默认应用设置…", self)
        self.settings_btn.setToolTip("打开 Windows 的默认应用设置（UserChoice 只能在那里改）")
        self.settings_btn.clicked.connect(self._open_settings)
        self.browse_btn = QPushButton("浏览其他程序…", self)
        self.browse_btn.clicked.connect(self._browse)
        self.shell_btn = QPushButton("用系统的选择框…", self)
        self.shell_btn.setToolTip("系统的「选取应用」可能出现在主屏，且会慢一点")
        self.shell_btn.clicked.connect(self._use_shell)
        self.ok_btn = QPushButton("打开", self)
        self.ok_btn.setDefault(True)
        self.ok_btn.clicked.connect(self._accept_current)
        cancel = QPushButton("取消", self)
        cancel.clicked.connect(self.reject)
        foot.addWidget(self.browse_btn)
        foot.addWidget(self.settings_btn)
        foot.addWidget(self.shell_btn)
        foot.addStretch(1)
        foot.addWidget(self.ok_btn)
        foot.addWidget(cancel)
        layout.addLayout(foot)

    # ------------------------------------------------------------------ 动作
    def _accept_current(self) -> None:
        item = self.list.currentItem()
        if item is None:
            return
        exe = item.data(Qt.ItemDataRole.UserRole)
        if exe:
            self.chosen = exe
            self._apply_default(exe)
            self.accept()

    def _open_settings(self) -> None:
        try:
            os.startfile("ms-settings:defaultapps")   # noqa: S606
        except Exception:  # noqa: BLE001
            QMessageBox.information(self, "默认应用", "请手动打开：设置 → 应用 → 默认应用")

    def _apply_default(self, exe: str) -> None:
        if not self.default_check.isChecked():
            return
        ext = os.path.splitext(self.path)[1].lower()
        ok, message = set_default(ext, exe)
        if not ok:
            QMessageBox.warning(self, "设为默认", message)

    def _browse(self) -> None:
        path, _filter = QFileDialog.getOpenFileName(
            self, "选择用来打开的程序", "", "程序 (*.exe)"
        )
        if not path:
            return
        item = QListWidgetItem(QIcon(path), os.path.basename(path))
        item.setData(Qt.ItemDataRole.UserRole, path)
        item.setToolTip(path)
        self.list.insertItem(0, item)
        self.list.setCurrentRow(0)

    def _use_shell(self) -> None:
        """交给系统那个选择框（可能落在主屏，所以只当备选）。"""
        self.use_shell = True
        self.chosen = ""
        self.accept()
