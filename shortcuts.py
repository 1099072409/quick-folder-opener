"""快捷键表：默认值、用户覆盖、导入导出。

把键位从 `window._build_shortcuts` 里的硬编码搬到这里，是为了让
「设置 → 快捷键」能改、能恢复默认、能导出给别人用。

只收**全局**快捷键（不需要焦点在某个控件上就生效的那些）。列表内的
Delete / F2 / 空格 之类走 keyPressEvent，不在这里改，避免和输入框打架。
"""

from __future__ import annotations

import json

# (键, 默认组合, 说明)
DEFAULTS: list[tuple[str, str, str]] = [
    ("new_group", "Ctrl+T", "新建组（新标签）"),
    ("add_folder", "Ctrl+O", "添加文件夹到当前组"),
    ("reopen_group", "Ctrl+Shift+T", "重新打开关闭的组"),
    ("close_group", "Ctrl+W", "关闭当前组"),
    ("close_all", "Ctrl+Shift+W", "关闭全部组"),
    ("next_group", "Ctrl+Tab", "下一个组"),
    ("prev_group", "Ctrl+Shift+Tab", "上一个组"),
    ("refresh", "F5", "刷新当前组"),
    ("refresh_all", "Ctrl+Shift+R", "刷新全部"),
    ("search", "Ctrl+Shift+F", "搜索子目录"),
    ("everything", "Ctrl+Alt+F", "智能文件夹"),
    ("palette", "Ctrl+P", "命令面板"),
    ("filter", "Ctrl+F", "筛选当前文件夹"),
    ("address", "Ctrl+L", "地址栏"),
    ("back", "Alt+Left", "后退"),
    ("forward", "Alt+Right", "前进"),
    ("up", "Alt+Up", "上一级"),
    ("new_folder", "Ctrl+Shift+N", "新建文件夹"),
    ("properties", "Alt+Enter", "属性"),
    ("info_panel", "Ctrl+Shift+I", "信息侧栏"),
    ("help", "F1", "使用说明"),
    ("sibling_prev", "Alt+Shift+Up", "上一个同级目录"),
    ("sibling_next", "Alt+Shift+Down", "下一个同级目录"),
]

DEFAULT_MAP = {key: seq for key, seq, _label in DEFAULTS}
LABELS = {key: label for key, _seq, label in DEFAULTS}


def load(state: dict | None = None) -> dict[str, str]:
    """合并默认值与用户覆盖。空字符串表示用户主动解绑。"""
    overrides = (state or {}).get("shortcuts") or {}
    result: dict[str, str] = {}
    for key, seq, _label in DEFAULTS:
        value = overrides.get(key)
        result[key] = seq if value is None else str(value)
    return result


def store(state: dict, mapping: dict[str, str]) -> None:
    """只把和默认值不同的写进 state，省得 state.json 里堆一堆冗余。"""
    diff = {k: v for k, v in mapping.items() if v != DEFAULT_MAP.get(k)}
    state["shortcuts"] = diff


def export(path: str, mapping: dict[str, str]) -> bool:
    try:
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(mapping, handle, ensure_ascii=False, indent=2)
        return True
    except OSError:
        return False


def import_(path: str) -> dict[str, str] | None:
    """读别人的键位文件，只认认识的键，非法组合直接忽略。"""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    return {k: str(v) for k, v in data.items() if k in DEFAULT_MAP and isinstance(v, str)}


def conflicts(mapping: dict[str, str]) -> dict[str, list[str]]:
    """同一个组合被多个动作占用时返回 {组合: [键, 键]}。"""
    seen: dict[str, list[str]] = {}
    for key, seq in mapping.items():
        if not seq:
            continue
        normalized = seq.replace(" ", "").lower()
        seen.setdefault(normalized, []).append(key)
    return {seq: keys for seq, keys in seen.items() if len(keys) > 1}
