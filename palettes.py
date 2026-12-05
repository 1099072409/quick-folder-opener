"""配色库：310 套（源自「值班决策app」的 data/palettes.json）。

每条只有 bg（底色）/ ink（正文）/ acc（强调）/ acc2（次强调）+ mode，
`theme.build_qss()` 据此推导出整套灰阶，所以新增配色只要往 palettes.json 里加一条。
"""

from __future__ import annotations

import json
from pathlib import Path

_DATA_FILE = Path(__file__).resolve().parent / "palettes.json"

# 菜单里的快捷入口（其余全部在「更多配色…」的选择器里）
QUICK_DARK = [
    "gruvbox-material",
    "nord",
    "tokyo-night",
    "catppuccin-mocha",
    "dracula",
    "everforest-dark",
    "ayu-dark",
    "rose-pine",
    "synthwave",
    "cyberpunk",
]
QUICK_LIGHT = ["apple-light", "notion-light", "sepia", "paper"]

SPECIAL_STYLES = [{"id": "comic", "name": "漫画风", "mode": "light"}]


def _load() -> list[dict]:
    if not _DATA_FILE.is_file():
        return []
    try:
        raw = json.loads(_DATA_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    items = raw.get("items") if isinstance(raw, dict) else raw
    result = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        if not all(item.get(key) for key in ("id", "bg", "ink", "acc")):
            continue
        result.append(
            {
                "id": str(item["id"]),
                "name": str(item.get("name") or item["id"]),
                "src": str(item.get("src") or ""),
                "mode": str(item.get("mode") or "dark"),
                "bg": str(item["bg"]),
                "ink": str(item["ink"]),
                "acc": str(item["acc"]),
                "acc2": str(item.get("acc2") or item["acc"]),
            }
        )
    return result


PALETTES = _load()
PALETTE_MAP = {item["id"]: item for item in PALETTES}

if not PALETTES:  # 数据文件丢了也要能跑
    PALETTES = [
        {
            "id": "gruvbox-material",
            "name": "Gruvbox 暖木",
            "src": "Gruvbox",
            "mode": "dark",
            "bg": "#1b1b1b",
            "ink": "#d4be98",
            "acc": "#fe8019",
            "acc2": "#8ec07c",
        }
    ]
    PALETTE_MAP = {item["id"]: item for item in PALETTES}
