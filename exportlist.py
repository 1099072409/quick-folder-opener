"""目录清单导出：把当前目录树导成 CSV 或 HTML。

交接、报账、给同事看结构时，截图不如一张表。CSV 给 Excel，
HTML 给"直接双击能看"的场合（自带汇总和大小排序）。
"""

from __future__ import annotations

import csv
import html
import os
import time

import ignore


def collect(root: str, recursive: bool = True, max_items: int = 200_000) -> list[dict]:
    """(相对路径, 是否目录, 大小, 修改时间)。目录大小只算直属文件，避免导出时又扫一遍。"""
    rows: list[dict] = []
    root = os.path.normpath(root)

    def add(full: str, is_dir: bool) -> None:
        try:
            stat = os.stat(full)
        except OSError:
            return
        rows.append(
            {
                "rel": os.path.relpath(full, root).replace("\\", "/"),
                "is_dir": is_dir,
                "size": 0 if is_dir else stat.st_size,
                "mtime": stat.st_mtime,
            }
        )

    try:
        if not recursive:
            for name in sorted(os.listdir(root)):
                full = os.path.join(root, name)
                add(full, os.path.isdir(full))
            return rows

        for current, dirs, files in os.walk(root, topdown=True):
            dirs[:] = ignore.prune(dirs)
            for name in sorted(dirs):
                add(os.path.join(current, name), True)
            for name in sorted(files):
                add(os.path.join(current, name), False)
                if len(rows) >= max_items:
                    return rows
    except OSError:
        pass
    return rows


def summary(rows: list[dict]) -> dict:
    files = [row for row in rows if not row["is_dir"]]
    dirs = [row for row in rows if row["is_dir"]]
    return {
        "files": len(files),
        "dirs": len(dirs),
        "size": sum(row["size"] for row in files),
    }


def export_csv(rows: list[dict], target: str) -> bool:
    try:
        with open(target, "w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["类型", "相对路径", "大小(字节)", "修改时间"])
            for row in rows:
                writer.writerow(
                    [
                        "目录" if row["is_dir"] else "文件",
                        row["rel"],
                        row["size"],
                        time.strftime("%Y-%m-%d %H:%M", time.localtime(row["mtime"])),
                    ]
                )
        return True
    except OSError:
        return False


_HTML = """<!doctype html>
<meta charset="utf-8">
<title>{title}</title>
<style>
body {{ background:#1b1b1b; color:#dcdcdc; font-family:"Microsoft YaHei UI",sans-serif; padding:24px; }}
h1 {{ font-size:18px; margin:0 0 6px; }}
.meta {{ color:#8a8a8a; font-size:12px; margin-bottom:16px; }}
table {{ border-collapse:collapse; width:100%; font-size:13px; }}
th, td {{ text-align:left; padding:6px 10px; border-bottom:1px solid #2d2d2d; }}
th {{ color:#9a9a9a; font-weight:500; position:sticky; top:0; background:#232323; }}
tr:hover td {{ background:#242424; }}
td.num {{ text-align:right; font-variant-numeric:tabular-nums; }}
.dir {{ color:#7fb0d0; }}
</style>
<h1>{title}</h1>
<div class="meta">{meta}</div>
<table>
<tr><th>类型</th><th>相对路径</th><th>大小</th><th>修改时间</th></tr>
{rows}
</table>
"""


def _human(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


def export_html(rows: list[dict], target: str, root: str) -> bool:
    info = summary(rows)
    body = []
    for row in rows:
        name = html.escape(row["rel"])
        stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime(row["mtime"]))
        if row["is_dir"]:
            body.append(
                f'<tr><td class="dir">目录</td><td class="dir">{name}/</td>'
                f'<td class="num">—</td><td>{stamp}</td></tr>'
            )
        else:
            body.append(
                f"<tr><td>文件</td><td>{name}</td>"
                f'<td class="num">{_human(row["size"])}</td><td>{stamp}</td></tr>'
            )
    text = _HTML.format(
        title=html.escape(os.path.basename(root.rstrip("\\/")) or root),
        meta=f"{html.escape(root)} · {info['dirs']} 个目录 · {info['files']} 个文件 · "
        f"{_human(info['size'])} · 导出于 {time.strftime('%Y-%m-%d %H:%M')}",
        rows="\n".join(body),
    )
    try:
        with open(target, "w", encoding="utf-8") as handle:
            handle.write(text)
        return True
    except OSError:
        return False
