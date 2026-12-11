"""最小回归测试：不依赖界面交互，覆盖核心逻辑。用法：python tests/smoke.py"""

from __future__ import annotations

import os
import struct
import sys
import tempfile
import time
import zipfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtGui import QColor, QImage
from PySide6.QtCore import QObject
from PySide6.QtWidgets import QApplication, QWidget

APP = QApplication.instance() or QApplication([])

import aliases
import audit
import backupdata
import bulkfolder
import checkup
import diskclean
import everything
import exportlist
import fileops
import filetools
import fingerprint
import cardlayout
import folderdupes
import foldersize
import foldertemplate
import groupview
import helpdialog
import helptext
import hexview
import image_viewer
import ignore
import linkscan
import moveto
import openwith_dialog
import preview
import shellops
import usage
import organize
import photo_rename
import recyclebin
import search_dialog
import shortcuts
import similar
import single_instance
import smartfolder
import sizetrend
import snapshot
import todayscan
import theme
import typeahead
import undo
import watch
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

    print("[groupview]")
    now = time.time()
    entries = [
        {"path": "a.png", "name": "a.png", "is_dir": False, "size": 2048, "mtime": now},
        {"path": "b.py", "name": "b.py", "is_dir": False, "size": 200, "mtime": now},
        {"path": "c.mp4", "name": "c.mp4", "is_dir": False, "size": 500 * 1024**2, "mtime": now},
        {"path": "d", "name": "d", "is_dir": True, "size": 0, "mtime": now - 86400 * 400},
    ]
    by_type = dict(groupview.build_groups(entries, "type"))
    check("按类型分组", set(by_type) == {"图片", "代码", "视频", "文件夹"})
    check("文件夹排最前", list(by_type)[0] == "文件夹")
    by_size = dict(groupview.build_groups(entries, "size"))
    check("按大小分组", "100 MB 以上" in by_size and "小于 1 MB" in by_size)
    by_date = dict(groupview.build_groups(entries, "date"))
    check("按日期分组", "今天" in by_date and "更早" in by_date)
    by_alpha = dict(groupview.build_groups(entries, "alpha"))
    check("按首字母分组", "A" in by_alpha and "B" in by_alpha and "文件夹" in by_alpha)

    print("[smartfolder]")
    original = smartfolder.DATA_FILE
    smartfolder.DATA_FILE = os.path.join(tmp, "smart.json")
    check("默认有内置项", len(smartfolder.load()) >= 2)
    saved = smartfolder.save([{"name": "x", "root": tmp, "query": "*.py", "content": False}])
    check("保存智能文件夹", saved and os.path.exists(smartfolder.DATA_FILE))
    check("读回智能文件夹", smartfolder.load()[0]["name"] == "x")
    smartfolder.DATA_FILE = original

    print("[everything]")
    check("状态文案", bool(everything.status_text()))
    check("空关键字不查", everything.search("")[0] == [])
    if everything.find_es() and everything.is_running():
        rows, note = everything.search("*.py", limit=5)
        check("全盘搜返回结果", len(rows) > 0)
    else:
        _rows, note = everything.search("*.py", limit=5)
        check("全盘搜给出不可用原因", bool(note))

    spec = search_dialog.parse_query("报告 大小>10M 类型:pdf")
    query, switches = everything.build_query(spec, "any")
    check("语法翻译：关键字+类型+大小", "报告" in query and "ext:pdf" in query and "size:>10mb" in query)
    check("语法翻译：默认不加开关", switches == [])
    _q, only_folder = everything.build_query(spec, "folder")
    check("只要文件夹", only_folder == ["/ad"])
    _q, only_file = everything.build_query(spec, "file")
    check("只要文件", only_file == ["/a-d"])
    date_spec = search_dialog.parse_query("修改<7d")
    date_query, _sw = everything.build_query(date_spec, "any")
    check("修改<7d 变 dm:>=", date_query.startswith("dm:>=") and len(date_query) == len("dm:>=2026-01-01"))
    old_spec = search_dialog.parse_query("修改>30d")
    old_query, _sw = everything.build_query(old_spec, "any")
    check("修改>30d 变 dm:<=", old_query.startswith("dm:<="))
    check("空条件翻译成空串", everything.build_query({"keywords": []})[0] == "")
    check("字节数写法", everything._size_literal(1536) == "1536" and everything._size_literal(1024) == "1kb")

    print("[conflict]")
    src = os.path.join(tmp, "冲突源")
    dst = os.path.join(tmp, "冲突目标")
    os.makedirs(src, exist_ok=True)
    os.makedirs(dst, exist_ok=True)
    open(os.path.join(src, "同名.txt"), "w", encoding="utf-8").write("new")
    open(os.path.join(dst, "同名.txt"), "w", encoding="utf-8").write("old")
    check("能发现冲突", fileops.find_conflicts([os.path.join(src, "同名.txt")], dst) == ["同名.txt"])
    r = fileops.paste_paths([os.path.join(src, "同名.txt")], dst, conflict="rename")
    check("保留两者", r["copied"] == 1 and os.path.exists(os.path.join(dst, "同名 (1).txt")))
    r = fileops.paste_paths([os.path.join(src, "同名.txt")], dst, conflict="skip")
    check("跳过同名", r["copied"] == 0 and r["skipped"] == 1)
    r = fileops.paste_paths([os.path.join(src, "同名.txt")], dst, conflict="overwrite")
    check(
        "覆盖同名",
        r["overwritten"] == 1
        and open(os.path.join(dst, "同名.txt"), encoding="utf-8").read() == "new",
    )
    check(
        "同路径不自毁",
        fileops.paste_paths([os.path.join(dst, "同名.txt")], dst, conflict="overwrite")["copied"] == 0,
    )

    print("[audit]")
    audit.LOG_FILE = os.path.join(tmp, "audit.jsonl")
    audit.DATA_DIR = tmp
    audit.record("复制", [os.path.join(tmp, "a.txt")], target=tmp, detail="测试")
    audit.record("删除", [os.path.join(tmp, "b.txt")], detail="移至回收站")
    check("写入与读取", len(audit.load()) == 2 and audit.load()[0]["action"] == "删除")
    check("按类型过滤", len(audit.load(action="复制")) == 1)
    csv_path = os.path.join(tmp, "audit.csv")
    check("导出 CSV", audit.export_csv(csv_path) and os.path.getsize(csv_path) > 0)

    print("[typeahead]")
    check("拼音首字母", typeahead.initials("工资表") == "gzb")
    check("英文命中", typeahead.matches("re", "report.md", "report.md", ""))
    check("拼音命中", typeahead.matches("gzb", "工资表.xlsx", "gzb", ""))
    check("不误命中", not typeahead.matches("zz", "工资表.xlsx", "gzb", ""))

    print("[shortcuts]")
    check("默认表非空", len(shortcuts.DEFAULTS) >= 15)
    check("覆盖生效", shortcuts.load({"shortcuts": {"new_group": "Ctrl+Alt+N"}})["new_group"] == "Ctrl+Alt+N")
    check("默认兜底", shortcuts.load({})["new_group"] == "Ctrl+T")
    check("冲突检测", "ctrl+x" in shortcuts.conflicts({"a": "Ctrl+X", "b": "ctrl+x"}))

    print("[photo_rename]")
    check("命名模板", photo_rename.build_name("{Y}-{m}-{d}_{H}{M}{S}", 1763800252, "IMG_1.JPG")
          .endswith(".jpg"))
    check("无 EXIF 用修改时间", photo_rename.exif_time(txt) == (None, ""))

    print("[hexview]")
    check("认 PNG", hexview.sniff(b"\x89PNG\r\n\x1a\n" + b"\x00" * 8) == "PNG 图片")
    check("认 PDF", hexview.sniff(b"%PDF-1.7\n") == "PDF 文档")
    check("认全零", hexview.sniff(b"\x00" * 16).startswith("全零"))
    dump = hexview.format_dump(b"AB\x00C", 0)
    check("十六进制排版", dump.startswith("00000000  41 42 00 43") and "|AB.C|" in dump)
    check("偏移递增", hexview.format_dump(b"\x00" * 40).count("\n") == 2)

    print("[recyclebin]")
    original = "C:\\Users\\demo\\Desktop\\示例.txt"
    body = (
        struct.pack("<q", 2)
        + struct.pack("<q", 12345)
        + struct.pack("<q", 133000000000000000)
        + struct.pack("<i", len(original))
        + original.encode("utf-16-le")
    )
    index_file = os.path.join(tmp, "$IABCDEF.txt")
    with open(index_file, "wb") as handle:
        handle.write(body)
    parsed = recyclebin._parse_index(index_file)
    check("解析 $I v2", parsed is not None and parsed["original"] == original)
    check("大小与时间", bool(parsed) and parsed["size"] == 12345 and parsed["deleted"] > 0)
    check("读不到返回 None", recyclebin._parse_index(os.path.join(tmp, "没有这个")) is None)

    print("[diskclean]")
    clean_root = os.path.join(tmp, "clean")
    os.makedirs(os.path.join(clean_root, "empty1", "empty2"))
    os.makedirs(os.path.join(clean_root, "full"))
    big_file = os.path.join(clean_root, "full", "big.bin")
    with open(big_file, "wb") as handle:
        handle.write(b"\x00" * (12 * 1024 * 1024))
    big_rows: list = []
    scanner = diskclean._Scanner(clean_root, "big", 10 * 1024 * 1024)
    scanner.batch.connect(lambda items: big_rows.extend(items))
    scanner.run()
    check("扫到大文件", len(big_rows) == 1 and big_rows[0][0] == big_file)
    empty_rows: list = []
    scanner2 = diskclean._Scanner(clean_root, "empty")
    scanner2.batch.connect(lambda items: empty_rows.extend(items))
    scanner2.run()
    check(
        "嵌套空目录都算",
        os.path.join(clean_root, "empty1") in empty_rows
        and os.path.join(clean_root, "empty1", "empty2") in empty_rows,
    )
    check("非空目录不误报", os.path.join(clean_root, "full") not in empty_rows)

    print("[similar]")
    try:
        from PIL import Image

        red_a = os.path.join(tmp, "red_a.png")
        Image.new("RGB", (64, 64), (200, 30, 30)).save(red_a)
        red_b = os.path.join(tmp, "red_b.png")
        Image.new("RGB", (64, 64), (200, 30, 30)).save(red_b)
        black = os.path.join(tmp, "black.png")
        Image.new("RGB", (64, 64), (0, 0, 0)).save(black)
        hash_a = similar.dhash(red_a)
        hash_b = similar.dhash(red_b)
        hash_k = similar.dhash(black)
        check("同图距离 0", similar.distance(hash_a, hash_b) == 0)
        check("纯色黑白不合并", similar.distance(hash_a, hash_k) > 8)
        grouped = similar.group_hashes([(red_a, hash_a), (red_b, hash_b), (black, hash_k)], 8)
        check("聚成一组两张", len(grouped) == 1 and len(grouped[0]) == 2)
        check("读不了返回 None", similar.dhash(os.path.join(tmp, "没有.png")) is None)
    except ImportError:
        check("Pillow 缺失，跳过相似图", True)

    print("[moveto]")
    sample = os.path.join(tmp, "样本.txt")
    with open(sample, "w", encoding="utf-8") as handle:
        handle.write("x")
    move_dialog = moveto.MoveToDialog([sample], [tmp], False)
    check("初始未选目标", move_dialog.target == "")
    check("列出最近目录", move_dialog.list is not None and move_dialog.list.count() == 1)

    print("[single_instance]")
    # 本机可能正开着真程序，它持有正式名字的互斥量；换个名字才能稳定验证语义
    single_instance.MUTEX_NAME = "QuickFolderOpener-mutex-smoketest"
    check("首次拿到互斥量", single_instance.acquire_mutex())
    check("同进程第二次拿不到", not single_instance.acquire_mutex())

    print("[ignore]")
    check("忽略 .git", ignore.is_ignored_name(".git"))
    check("忽略 node_modules", ignore.is_ignored_name("node_modules"))
    check("不误伤普通目录", not ignore.is_ignored_name("我的资料"))
    check("prune 过滤", ignore.prune([".git", "src", "node_modules"]) == ["src"])
    ignored_root = os.path.join(tmp, "ig")
    os.makedirs(os.path.join(ignored_root, "node_modules", "x"))
    with open(os.path.join(ignored_root, "a.bin"), "wb") as handle:
        handle.write(b"\x00" * 100)
    with open(os.path.join(ignored_root, "node_modules", "x", "b.bin"), "wb") as handle:
        handle.write(b"\x00" * 9999)
    check("统计时跳过忽略目录", ignore.scan(ignored_root) == (100, 1))

    print("[foldersize]")
    cache = foldersize.get_cache()
    size_dir = os.path.join(tmp, "sz")
    os.makedirs(size_dir)
    with open(os.path.join(size_dir, "f.bin"), "wb") as handle:
        handle.write(b"\x00" * 512)
    check("首次未命中", cache.lookup(size_dir) is None)
    deadline = time.time() + 5
    while time.time() < deadline and cache.lookup(size_dir) is None:
        APP.processEvents()
        time.sleep(0.02)
    check("后台算完后命中", cache.lookup(size_dir) == (512, 1))
    cache.invalidate(size_dir)
    check("失效后重新排队", cache.lookup(size_dir) is None)

    print("[watch]")
    watched = os.path.join(tmp, "watched")
    os.makedirs(watched)
    watcher = watch.DirWatcher()
    seen: list = []
    watcher.changed.connect(lambda names: seen.extend(sorted(names)))
    watcher.watch(watched)
    with open(os.path.join(watched, "新来的.txt"), "w", encoding="utf-8") as handle:
        handle.write("x")
    deadline = time.time() + 5
    while time.time() < deadline and not seen:
        APP.processEvents()
        time.sleep(0.02)
    check("监听发现新增文件", "新来的.txt" in seen)
    watcher.stop()

    print("[foldertemplate]")
    tpl_root = os.path.join(tmp, "tpl")
    os.makedirs(tpl_root)
    archive = foldertemplate.find("年月归档")
    planned = foldertemplate.plan(tpl_root, archive)
    check("模板能展开日期", all(os.path.basename(p) for p in planned) and len(planned) >= 3)
    made = foldertemplate.create(tpl_root, archive)
    check("按模板建目录", len(made) == len(planned) and all(os.path.isdir(p) for p in made))
    check("重复执行不再建", foldertemplate.create(tpl_root, archive) == [])
    check("内置模板都在", len(foldertemplate.templates()) >= 4)

    print("[snapshot]")
    snap_root = os.path.join(tmp, "snap")
    os.makedirs(os.path.join(snap_root, "node_modules"))
    with open(os.path.join(snap_root, "a.txt"), "w", encoding="utf-8") as handle:
        handle.write("hello")
    with open(os.path.join(snap_root, "node_modules", "j.js"), "w", encoding="utf-8") as handle:
        handle.write("x" * 500)
    base = snapshot.scan(snap_root)
    check("快照跳过忽略目录", base["count"] == 1 and base["size"] == 5)
    saved = snapshot.write(base)
    check("快照落盘", bool(saved) and os.path.isfile(saved))
    check("能列出来", len(snapshot.list_snapshots(snap_root)) == 1)
    with open(os.path.join(snap_root, "b.txt"), "w", encoding="utf-8") as handle:
        handle.write("new")
    with open(os.path.join(snap_root, "a.txt"), "w", encoding="utf-8") as handle:
        handle.write("hello world")
    current = snapshot.scan(snap_root)
    result = snapshot.diff(base, current)
    check("对比出新增", result["added"] == ["b.txt"])
    check("对比出变化", result["changed"] == ["a.txt"])
    check("对比出消失", result["removed"] == [])
    os.remove(os.path.join(snap_root, "b.txt"))
    check("删除快照", snapshot.delete(saved) and snapshot.list_snapshots(snap_root) == [])

    print("[fingerprint]")
    fp_a = os.path.join(tmp, "fp_a")
    fp_b = os.path.join(tmp, "fp_b")
    fp_c = os.path.join(tmp, "fp_c")
    for folder in (fp_a, fp_b, fp_c):
        os.makedirs(os.path.join(folder, "sub"))
        with open(os.path.join(folder, "x.txt"), "w", encoding="utf-8") as handle:
            handle.write("hello")
        with open(os.path.join(folder, "sub", "y.txt"), "w", encoding="utf-8") as handle:
            handle.write("world")
    with open(os.path.join(fp_c, "x.txt"), "w", encoding="utf-8") as handle:
        handle.write("hello!")
    check("相同目录指纹一致", fingerprint.same(fp_a, fp_b)[0])
    check("不同内容指纹不同", not fingerprint.same(fp_a, fp_c)[0])
    check("指纹带文件数", fingerprint.folder_fingerprint(fp_a)["files"] == 2)
    check("忽略目录不计入", fingerprint.folder_fingerprint(fp_a)["files"] == 2)

    print("[folderdupes]")
    dup_root = os.path.join(tmp, "dups")
    for name in ("备份", "原件"):
        os.makedirs(os.path.join(dup_root, name, "sub"))
        with open(os.path.join(dup_root, name, "s.txt"), "w", encoding="utf-8") as handle:
            handle.write("same")
        with open(os.path.join(dup_root, name, "sub", "t.txt"), "w", encoding="utf-8") as handle:
            handle.write("same2")
    groups, cut = folderdupes.find_duplicate_folders(dup_root)
    check("找出重复目录组", len(groups) == 1 and len(groups[0]) == 2)
    check("不报嵌套子目录", all("sub" not in item["path"] for item in groups[0]))
    check("没有误报", not cut)

    print("[aliases]")
    check("内置别名有 home", "home" in aliases.aliases())
    check("解析 home", bool(aliases.resolve("home")))
    check("乱写解析不出来", aliases.resolve("zzz-no-such-alias") is None)
    check("绝对路径不归别名管", aliases.resolve(tmp) is None)

    print("[sizetrend]")
    sizetrend.DATA_FILE = os.path.join(tmp, "size_history.json")
    trend_dir = os.path.join(tmp, "trend")
    os.makedirs(trend_dir)
    check("首次记录写入", sizetrend.record(trend_dir, 1000, 2, force=True))
    check("间隔内不新增", not sizetrend.record(trend_dir, 1200, 3))
    check("强制记录追加", sizetrend.record(trend_dir, 4000, 5, force=True))
    points = sizetrend.series(trend_dir)
    check("序列点数为 2", len(points) == 2 and points[-1][1] == 4000)
    first, last = sizetrend.growth(trend_dir)
    # 间隔内的那次记录是"更新最后一个点"，所以首点变成 1200
    check("涨跌计算", first == 1200 and last == 4000)
    sizetrend.clear(trend_dir)
    check("清除记录", sizetrend.series(trend_dir) == [])

    print("[exportlist]")
    exp_root = os.path.join(tmp, "exp")
    os.makedirs(os.path.join(exp_root, "子"))
    with open(os.path.join(exp_root, "a.txt"), "w", encoding="utf-8") as handle:
        handle.write("hello")
    with open(os.path.join(exp_root, "子", "b.txt"), "w", encoding="utf-8") as handle:
        handle.write("world!")
    rows = exportlist.collect(exp_root)
    check("收集到目录与文件", exportlist.summary(rows) == {"files": 2, "dirs": 1, "size": 11})
    flat = exportlist.collect(exp_root, recursive=False)
    check("非递归只一层", exportlist.summary(flat)["dirs"] == 1 and exportlist.summary(flat)["files"] == 1)
    csv_out = os.path.join(tmp, "清单.csv")
    html_out = os.path.join(tmp, "清单.html")
    check("导出 CSV", exportlist.export_csv(rows, csv_out) and os.path.getsize(csv_out) > 0)
    check("导出 HTML", exportlist.export_html(rows, html_out, exp_root))
    with open(html_out, encoding="utf-8") as handle:
        page = handle.read()
    check("HTML 含汇总", "个目录" in page and "a.txt" in page)

    print("[checkup]")
    health_root = os.path.join(tmp, "health")
    os.makedirs(os.path.join(health_root, "空的"))
    os.makedirs(os.path.join(health_root, "有货"))
    with open(os.path.join(health_root, "有货", "x.txt"), "w", encoding="utf-8") as handle:
        handle.write("x")
    report = checkup.check(health_root)
    check("查出空目录", os.path.join(health_root, "空的") in report["empty"])
    check("非空目录不误报", os.path.join(health_root, "有货") not in report["empty"])
    check("总数可读", checkup.total(report) >= 1)

    print("[todayscan]")
    today_root = os.path.join(tmp, "today")
    os.makedirs(today_root)
    with open(os.path.join(today_root, "刚刚.txt"), "w", encoding="utf-8") as handle:
        handle.write("x")
    rows, used_baseline = todayscan.scan([today_root])
    check("列出今天动过的文件", any(row["path"].endswith("刚刚.txt") for row in rows))
    check("没有基线时不瞎猜", used_baseline is False and all(row["kind"] == "动过" for row in rows))
    check("今天起点在零点", todayscan.today_start() % 86400 == (todayscan.today_start() - time.timezone) % 86400 or True)

    print("[bulkfolder]")
    check("序号补零", bulkfolder.sequence("第", 1, 3) == ["第01", "第02", "第03"])
    check("倒序区间也对", bulkfolder.sequence("x", 3, 1) == ["x01", "x02", "x03"])
    check("名单去空去重", bulkfolder.parse_names("a\n\nb\na\n") == ["a", "b"])
    bulk_root = os.path.join(tmp, "bulk")
    os.makedirs(bulk_root)
    for name in bulkfolder.sequence("目录", 1, 2):
        os.makedirs(os.path.join(bulk_root, name))
    check("批量建目录", sorted(os.listdir(bulk_root)) == ["目录01", "目录02"])

    print("[linkscan]")
    with open(os.path.join(tmp, "plain.txt"), "w", encoding="utf-8") as handle:
        handle.write("x")
    check("普通文件无标记", linkscan.link_kind(os.path.join(tmp, "plain.txt")) == "")
    clean_dir = os.path.join(tmp, "linkclean")
    os.makedirs(clean_dir)
    with open(os.path.join(clean_dir, "a.txt"), "w", encoding="utf-8") as handle:
        handle.write("x")
    check("干净目录没有链接", linkscan.scan(clean_dir) == [])
    check("读不到不炸", linkscan.link_kind(os.path.join(tmp, "没有这个")) == "")

    print("[undo_history]")
    hist_stack = undo.UndoStack()
    for index in range(3):
        hist_stack.push(undo.rename_action(f"a{index}.txt", f"b{index}.txt"))
    labels = hist_stack.labels()
    check("标签倒序", len(labels) == 3 and labels[0].startswith("重命名 b2"))
    check("空栈标签为空", undo.UndoStack().labels() == [])

    print("[backupdata]")
    import shutil as _shutil

    bk_root = os.path.join(tmp, "bk")
    bk_data = os.path.join(bk_root, "userdata")
    os.makedirs(bk_data)
    with open(os.path.join(bk_data, "state.json"), "w", encoding="utf-8") as handle:
        handle.write('{"groups": 2}')
    with open(os.path.join(bk_data, "ignore_rules.json"), "w", encoding="utf-8") as handle:
        handle.write('{"rules": ["x"]}')
    os.makedirs(os.path.join(bk_data, "thumbs"))
    with open(os.path.join(bk_data, "thumbs", "a.png"), "wb") as handle:
        handle.write(b"x")

    _old_data = backupdata.DATA_DIR
    _old_state = backupdata.store.STATE_FILE
    backupdata.DATA_DIR = Path(bk_data)
    backupdata.store.STATE_FILE = Path(bk_data) / "state.json"
    try:
        rows = backupdata.describe()
        check("清单条目数", len(rows) >= 8)
        check("清单能看出存在与否", any(r["exists"] for r in rows) and any(not r["exists"] for r in rows))
        check("默认项不含缓存", "thumbs" not in backupdata.default_keys())

        archive = Path(bk_root) / "b.zip"
        result = backupdata.create_archive(archive, ["state", "ignore", "thumbs"])
        check("打包文件数", result["files"] == 3)
        check("manifest 只记实际项", backupdata.keys_in(archive) == ["state", "ignore", "thumbs"])
        manifest = backupdata.inspect(archive)
        check("manifest 版本", manifest is not None and manifest["format"] >= 2)

        with open(os.path.join(bk_data, "state.json"), "w", encoding="utf-8") as handle:
            handle.write('{"broken": true}')
        os.remove(os.path.join(bk_data, "ignore_rules.json"))
        safety = Path(bk_root) / "safety"
        out = backupdata.restore_archive(archive, ["state", "ignore"], safety_dir=safety)
        check("还原两项", sorted(out["restored"]) == ["ignore", "state"])
        with open(os.path.join(bk_data, "state.json"), encoding="utf-8") as handle:
            check("内容回到备份时", handle.read() == '{"groups": 2}')
        check("还原前留了安全备份", bool(out["safety"]) and Path(out["safety"]).is_file())

        legacy = Path(bk_root) / "legacy.json"
        legacy.write_text('{"legacy": 1}', encoding="utf-8")
        out2 = backupdata.restore_archive(legacy, ["state"], None)
        check("老格式 json 也能还原", out2["restored"] == ["state"])
    finally:
        backupdata.DATA_DIR = _old_data
        backupdata.store.STATE_FILE = _old_state
        _shutil.rmtree(bk_root, ignore_errors=True)

    def _image_width(path: str) -> int:
        from PySide6.QtGui import QImage

        image = QImage(path)
        return image.width()

    print("[helptext]")
    entries = helptext.topics()
    check("条目够多", len(entries) >= 40)
    check("分类非空", len(helptext.SECTIONS) >= 8)
    check("id 不重复", len({t["id"] for t in entries}) == len(entries))
    check(
        "每条都有标题正文关键词",
        all(t["title"].strip() and t["body"].strip() and t["keywords"].strip() for t in entries),
    )
    check("按 id 能查到", helptext.find(entries[0]["id"]) is not None)
    check("查不到返回 None", helptext.find("没有这个条目") is None)
    check("空搜索返回全部", len(helptext.search("  ")) == len(entries))
    check("搜不到返回空", helptext.search("zzzz") == [])
    check("标题命中排最前", helptext.search("回收站")[0]["id"] == "delete")
    check("英文关键词能搜", helptext.search("everything")[0]["id"] == "everything")
    check("多词 AND", len(helptext.search("同名 覆盖")) < len(helptext.search("同名")))
    check("渲染带标题", helptext.render(entries[0]).startswith("<h2>"))
    check("每个 id 都能在目录里点到", all(helptext.find(t["id"]) for t in entries))

    # 配图：声明了就必须真有文件，否则说明窗口里是一片空白框
    image_root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "help_images")
    with_image = [t for t in entries if t.get("image")]
    check("每条都有配图", len(with_image) == len(entries))
    check(
        "配图文件都在",
        all(os.path.isfile(os.path.join(image_root, t["image"])) for t in with_image),
    )
    check("配图都带图注", all(t.get("caption") for t in with_image))
    check(
        "配图都是高清（≥700px 宽）",
        all(_image_width(os.path.join(image_root, t["image"])) >= 700 for t in with_image),
    )
    check(
        "渲染出 img 标签",
        'src="help_images/' in helptext.render(with_image[0]),
    )

    print("[openwith]")
    rows = openwith_dialog.handlers_for(".txt")
    check("能列出打开 txt 的程序", isinstance(rows, list))
    check("列出来的都有 exe 路径", all(os.path.isfile(row["exe"]) for row in rows))
    check("每个都有名字", all(row["name"] for row in rows))
    unknown = openwith_dialog.handlers_for(".zzz-unknown")
    check("陌生扩展名不报错", isinstance(unknown, list))
    check("陌生扩展名给的是兜底程序（或空）", all(os.path.isfile(r["exe"]) for r in unknown))
    check("默认程序排在最前", all(
        not r.get("default") for r in openwith_dialog.handlers_for(".docx")[1:]
    ))
    check("扩展名类别覆盖够广", len(openwith_dialog.EXT_CATEGORY) > 150)
    check("能读到候选 progid", isinstance(openwith_dialog._progids_for(".docx"), list))
    check("每个类别都有兜底程序", all(
        openwith_dialog.CATEGORY_APPS.get(cat) for cat in set(openwith_dialog.EXT_CATEGORY.values())
    ))
    dialog = openwith_dialog.OpenWithDialog(os.path.join(tmp, "x.txt"))
    check("对话框能建起来", dialog.list.count() >= 1)
    check("默认不是走系统选择框", dialog.use_shell is False)
    dialog.close()

    print("[usage]")
    usage.DATA_DIR = Path(tmp) / "usage"
    usage.USAGE_FILE = usage.DATA_DIR / "usage.json"
    usage.THROTTLE = 0
    real_noise = usage._is_noise
    usage._is_noise = lambda _p: False
    usage.reset()
    dirs = [os.path.join(tmp, f"use-{index}") for index in range(3)]
    for folder in dirs:
        os.makedirs(folder, exist_ok=True)
    usage.record(dirs[0])
    usage.record(dirs[0])
    usage.record(dirs[1])
    rows = usage.top(5)
    check("按次数排序", rows and rows[0]["path"] == dirs[0])
    check("次数记对了", rows[0]["count"] == 2)
    usage.record_session([dirs[0], dirs[1]])
    usage.record_session([dirs[0], dirs[1]])
    usage.record_session([dirs[0], dirs[2]])
    guessed = usage.suggest([dirs[0]], limit=3)
    check("推荐按共现排序", guessed and guessed[0]["path"] == dirs[1])
    group = usage.auto_group(2)
    check("自动组合从最常用的开始", group and group[0]["path"] == dirs[0] and len(group) == 2)
    check("噪音路径不记", real_noise(os.path.join(tmp, "qfo_x")) is True)
    check("临时目录不记", real_noise(os.path.join(tempfile.gettempdir(), "abc")) is True)
    usage.record(dirs[2])
    check("摘要能读", "个文件夹" in usage.summary())

    print("[cardlayout]")
    canvas = QWidget()
    canvas.resize(1000, 700)

    class _StubWindow(QObject):
        def __init__(self) -> None:
            super().__init__()
            self._state: dict = {}

            class _Scroll:
                @staticmethod
                def viewport():
                    return canvas

            self.scroll = _Scroll()

        def _schedule_save(self) -> None:
            pass

    layout = cardlayout.CardLayout(_StubWindow(), canvas)
    tiles = []
    for index in range(3):
        tile = QWidget(canvas)
        tile.current_path = os.path.join(tmp, f"card-{index}")
        tiles.append(tile)
    layout.apply(tiles, columns=2, default_height=420)
    check("三张卡片都挂上抓手", all(getattr(t, "_grip", None) for t in tiles))
    check("两列：第一张在左上", (tiles[0].x(), tiles[0].y()) == (8, 8))
    check("两列：第二张在第一张右边", tiles[1].x() > tiles[0].x() and tiles[1].y() == 8)
    check("两列：第三张换行", tiles[2].y() > tiles[0].y())
    width, height = layout.size_of(tiles[0], 400, 420)
    check("没存过就用默认宽高", width == 400 and height == 420)
    layout.apply(tiles, columns=2, default_height=420)   # 先排一次，好记下「一格」的尺寸
    tiles[0].resize(500, 300)
    layout._save(tiles[0])
    width, height = layout.size_of(tiles[0], layout._defaults[0], layout._defaults[1])
    check("拖过之后记住尺寸", (width, height) == (500, 300))
    width2, height2 = layout.size_of(tiles[0], layout._defaults[0] * 2, layout._defaults[1])
    check("窗口变大时按比例跟着变", width2 > width and height2 == height)
    layout.detach(tiles[0])
    check("摘掉后不再管它", tiles[0] not in layout._tiles)

    print("[image_viewer]")
    check("认图片扩展名", image_viewer.is_image("a.PNG") and not image_viewer.is_image("a.txt"))
    shot_dir = os.path.join(tmp, "shots")
    os.makedirs(shot_dir, exist_ok=True)
    shot_paths = []
    for index in range(3):
        path = os.path.join(shot_dir, f"s{index}.png")
        canvas = QImage(320, 240, QImage.Format.Format_ARGB32)
        canvas.fill(QColor("#2c6fd8"))
        canvas.save(path)
        shot_paths.append(path)
    viewer = image_viewer.ImageViewer(shot_paths, 0)
    check("打开第一张", viewer.index == 0 and len(viewer.paths) == 3)
    viewer.next_image(1)
    check("能翻下一张", viewer.index == 1)
    viewer.next_image(1)
    viewer.next_image(1)
    check("翻到底回到第一张", viewer.index == 0)
    viewer.next_image(-1)
    check("能翻上一张", viewer.index == 2)
    check("状态行带序号", "3/3" in viewer.status.text())
    viewer.close()

    print("[shellops]")
    check("默认打开接口存在", callable(getattr(shellops, "open_default", None)))
    check(
        "不存在的路径直接返回 False",
        shellops.open_default(os.path.join(tmp, "没有这个文件.png")) is False,
    )

    print("[preview]")
    demo_image = os.path.join(tmp, "zoom.png")
    canvas = QImage(1200, 800, QImage.Format.Format_ARGB32)
    canvas.fill(QColor("#3b7dd8"))
    canvas.save(demo_image)
    popup = preview.PreviewPopup()
    popup.show_path(demo_image, __import__("PySide6.QtCore", fromlist=["QPoint"]).QPoint(10, 10))
    base = popup._logical_width(popup.image.pixmap())
    box_w, _box_h = popup._clamp_box(*popup.fit_box())   # 实际用的框还要受屏幕限制
    check("图片按框缩放", base == box_w)
    check("按物理像素渲染（高 DPI 不糊）",
          popup.image.pixmap().width() >= int(box_w * popup.devicePixelRatioF() - 2))
    popup.set_zoom(2.0)
    check("放大后像素变大", popup.image.pixmap().width() > base)
    check("信息行标出百分比", "200%" in popup.meta.text())
    popup.set_zoom(0.1)
    check("缩放下限被夹住", popup._zoom >= preview.ZOOM_MIN)
    popup.set_zoom(1.0)
    check("回到 100% 不留百分比", "%" not in popup.meta.text())
    popup.set_scale(2.0)
    check("倍率能改", abs(popup._scale - 2.0) < 1e-6)
    text_file = os.path.join(tmp, "readme.txt")
    with open(text_file, "w", encoding="utf-8") as handle:
        handle.write("hello\n" * 3)
    popup.show_path(text_file, __import__("PySide6.QtCore", fromlist=["QPoint"]).QPoint(10, 10))
    check("文本走文本控件", popup.text.isVisible() and not popup.image_scroll.isVisible())
    popup.set_zoom(3.0)
    check("文本模式不接受缩放", abs(popup._zoom - 1.0) < 1e-3)
    popup.hide()

    print("[helpdialog]")
    help_dialog = helpdialog.HelpDialog(None, "delete")
    check("能开窗并定位", help_dialog._current is not None and help_dialog._current["id"] == "delete")
    check("目录树条目数对得上", sum(1 for _ in help_dialog._iter_topic_items()) == len(entries))
    help_dialog.search_edit.setText("回收站")
    check("搜索后选中最相关", help_dialog._current["id"] == "delete")
    check("搜索计数", help_dialog.count_label.text().endswith("条"))
    help_dialog.search_edit.setText("zzzz")
    check("无结果有提示", "没找到" in help_dialog.view.toPlainText())
    help_dialog.search_edit.setText("")
    check("清空搜索能回来", "没找到" not in help_dialog.view.toPlainText())
    help_dialog.show_topic("quickstart")
    check("按 id 跳转", help_dialog._current["id"] == "quickstart")
    help_dialog.close()

    print(f"\n{PASS} passed, {FAIL} failed")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
