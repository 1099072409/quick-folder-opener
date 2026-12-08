"""会话状态持久化：记住打开了哪些文件夹、窗口位置与视图模式。"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
DATA_DIR = APP_DIR / "userdata"
STATE_FILE = DATA_DIR / "state.json"

DEFAULT_STATE = {
    "folders": [],
    "active": 0,
    "mode": "tile",          # tile = 平铺网格, single = 单页
    "layout_cols": 0,        # 0 = 按窗口宽度自动；1-5 = 锁定列数
    "groups": [],            # 常用组合：[{"name": ..., "folders": [...]}]
    "tabs": [],              # 扁平记录（兼容旧版）
    "workspaces": [],        # 按组记录：[{"name": ..., "active": ..., "tabs": [...]}]
    "active_workspace": 0,
    "favorites": [],         # 收藏路径
    "recent_paths": [],      # 最近访问
    "sync_scroll": False,    # 双栏同步滚动
    "scroll_positions": {},  # {路径: 滚动值}，记住每张卡片看到哪
    "sort_key": "name",      # name | date
    "sort_desc": False,
    "view_mode": "list",     # list | details（新标签默认视图）
    "min_tile_width": 340,   # 平铺时单块最小宽度（决定列数）
    "style": "gruvbox-material",  # 外观：palettes.py 里的配色 id，或 comic
    "font_size": 10,         # 界面字号（pt），9-12
    "form": "classic",       # 形态：classic|soft|sharp|mech|comic|brutal|editorial|terminal|y2k|flat
    "geometry": "",          # 窗口几何，base64(saveGeometry)
    "maximized": False,
}


def _as_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def load_state() -> dict:
    state = dict(DEFAULT_STATE)
    try:
        if STATE_FILE.is_file():
            with open(STATE_FILE, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
            if isinstance(raw, dict):
                for key in DEFAULT_STATE:
                    if key in raw:
                        state[key] = raw[key]
    except Exception:
        # 状态文件损坏时静默回退到默认值，不影响启动
        pass
    for key in ("folders", "groups", "tabs", "workspaces"):
        if not isinstance(state.get(key), list):
            state[key] = []
    state["folders"] = [p for p in state["folders"] if isinstance(p, str)]

    if state.get("mode") not in ("tile", "single"):
        state["mode"] = "tile"

    for key, fallback in (
        ("active", 0),
        ("active_workspace", 0),
        ("layout_cols", 0),
        ("min_tile_width", 340),
    ):
        try:
            state[key] = int(state.get(key) if state.get(key) is not None else fallback)
        except (TypeError, ValueError):
            state[key] = fallback
    state["active"] = max(0, state["active"])
    state["active_workspace"] = max(0, state["active_workspace"])
    state["layout_cols"] = max(0, min(5, state["layout_cols"]))
    state["min_tile_width"] = max(220, min(900, state["min_tile_width"]))

    if not isinstance(state.get("style"), str) or not state["style"]:
        state["style"] = "gruvbox-material"
    state.pop("accent", None)  # 旧版字段，已合并进 style
    if not isinstance(state.get("form"), str) or not state["form"]:
        state["form"] = "classic"
    try:
        state["font_size"] = max(9, min(12, int(state.get("font_size", 10))))
    except (TypeError, ValueError):
        state["font_size"] = 10
    if state.get("sort_key") not in ("name", "date"):
        state["sort_key"] = "name"
    state["sort_desc"] = _as_bool(state.get("sort_desc"))
    if state.get("view_mode") not in ("list", "details"):
        state["view_mode"] = "list"
    state["maximized"] = _as_bool(state.get("maximized"))
    if not isinstance(state.get("geometry"), str):
        state["geometry"] = ""
    return state


def save_state(state: dict) -> None:
    # 截图 / 压测这类脚本设了 QFO_NO_SAVE 就绝不落盘：
    # 否则一次演示状态就把用户真实的组和卡片覆盖掉了（真出过事）
    if os.environ.get("QFO_NO_SAVE"):
        return
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(DATA_DIR), suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(state, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, STATE_FILE)
    except Exception:
        pass
