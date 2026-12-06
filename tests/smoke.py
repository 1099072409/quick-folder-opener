"""最小回归测试：不依赖界面交互，覆盖核心逻辑。用法：python tests/smoke.py"""

from __future__ import annotations

import os
import sys
import tempfile
import time
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtWidgets import QApplication

APP = QApplication.instance() or QApplication([])

import fileops
import filetools
import organize
import search_dialog
import theme
import undo
import versions

PASS, FAIL = 0, 0


def check(name: str, condition: bool) -> None:
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}")


def main() -> int:
    tmp = tempfile.mkdtemp(prefix="qfo_smoke_")

    print("[theme]")
    for style in ("gruvbox-material", "nord", "paper"):
        for form in ("classic", "comic", "terminal"):
            qss = theme.build_qss(style, 10, form)
            leftover = [t for t in ("__ACC__", "__ACCENT2__", "__ACCENT__", "__SEL__") if t in qss]
            check(f"{style}/{form} 无占位符残留", not leftover)
            check(f"{style}/{form} 样式非空", len(qss) > 3000)

    print("[fileops]")
    folder = fileops.new_folder(tmp)
    check("新建文件夹", os.path.isdir(folder))
    text = fileops.new_file(tmp)
    check("新建文件", os.path.isfile(text))
    renamed = fileops.rename_item(text, "改名.txt")
    check("重命名", os.path.exists(renamed))
    same = fileops.unique_destination(tmp, renamed)
    check("重名不覆盖", os.path.normcase(same) != os.path.normcase(renamed))

    print("[undo]")
    stack = undo.UndoStack()
    stack.push(undo.rename_action(renamed, os.path.join(tmp, "再改名.txt")))
    os.rename(renamed, os.path.join(tmp, "再改名.txt"))
    ok, _msg, _paths = stack.pop().undo()
    check("撤销重命名", ok and os.path.exists(renamed))

    print("[search]")
    spec = search_dialog.parse_query("报告 大小>1M 修改<7d 类型:pdf")
    check("解析关键字", spec["keywords"] == ["报告"])
    check("解析大小", spec["size_min"] == 1024 * 1024)
    check("解析天数", spec["days_max"] == 7.0)
    check("解析类型", spec["ext"] == ".pdf")
    check("匹配命中", search_dialog.matches_spec(spec, "年度报告.pdf", 2_000_000, time.time()))
    check("大小不匹配", not search_dialog.matches_spec(spec, "年度报告.pdf", 100, time.time()))

    print("[filetools]")
    txt = os.path.join(tmp, "内容.txt")
    open(txt, "w", encoding="utf-8").write("hello 关键字")
    check("读取文本", "关键字" in filetools.extract_text(txt))
    docx = os.path.join(tmp, "文档.docx")
    with zipfile.ZipFile(docx, "w") as archive:
        archive.writestr("word/document.xml", "<w:t>正文 alpha</w:t>")
    check("读取 docx", "alpha" in filetools.extract_text(docx))
    link = filetools.shortcut_name(txt, tmp)
    check("创建快捷方式", filetools.create_shortcut(txt, link) and os.path.exists(link))
    hard = os.path.join(tmp, "硬链接.txt")
    check("创建硬链接", filetools.create_hardlink(txt, hard) and os.path.exists(hard))

    print("[versions]")
    target = os.path.join(tmp, "版本.txt")
    open(target, "w", encoding="utf-8").write("v1")
    snap = versions.snapshot(target)
    open(target, "w", encoding="utf-8").write("v2")
    check("生成快照", bool(snap) and os.path.exists(snap))
    check("列出快照", len(versions.versions_of(target)) >= 1)
    check("回滚", versions.restore(snap, target) and open(target, encoding="utf-8").read() == "v1")

    print("[organize]")
    org = os.path.join(tmp, "整理")
    os.makedirs(org, exist_ok=True)
    for name in ("a.png", "b.pdf", "c.zip"):
        open(os.path.join(org, name), "w").write("x")
    dialog = organize.OrganizeDialog(org)
    moves = dialog.plan()
    check("整理计划数量", len(moves) == 3)

    print(f"\n{PASS} passed, {FAIL} failed")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
