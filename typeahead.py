"""列表里直接敲字跳转：支持英文、数字和中文拼音首字母。

资源管理器有个习惯用法：焦点在文件列表上，敲 "re" 就跳到 report.docx。
Qt 自带的 keyboardSearch 只做**逐字前缀匹配**，中文文件名基本没法用——
敲 "gz" 跳不到「工资表」。这里补上拼音首字母和全拼。

用法：`TypeAhead` 只管缓冲按键，匹配交给调用方（tile 里拿现成的模型行）。
"""

from __future__ import annotations

import time

# 两次按键间隔超过这个时间就当重新开始
INTERVAL = 0.9

try:  # 没装 pypinyin 也能用，只是中文只能靠原字匹配
    from pypinyin import Style, lazy_pinyin
except Exception:  # noqa: BLE001
    Style = None
    lazy_pinyin = None


def initials(name: str) -> str:
    """「工资表.xlsx」→ "gzb"。非中文部分原样保留（小写）。"""
    if not lazy_pinyin:
        return ""
    try:
        parts = lazy_pinyin(name, style=Style.FIRST_LETTER, errors="default")
    except Exception:  # noqa: BLE001
        return ""
    return "".join(part[:1] for part in parts).lower()


def full_pinyin(name: str) -> str:
    """「工资表」→ "gongzibiao"，用来支持敲全拼。"""
    if not lazy_pinyin:
        return ""
    try:
        return "".join(lazy_pinyin(name, errors="default")).lower()
    except Exception:  # noqa: BLE001
        return ""


def matches(buffer: str, name: str, ini: str, full: str) -> bool:
    """buffer 是否命中这个文件名（前缀匹配）。"""
    if not buffer:
        return False
    low = name.lower()
    if low.startswith(buffer):
        return True
    if ini and ini.startswith(buffer):
        return True
    if full and full.startswith(buffer):
        return True
    return False


class TypeAhead:
    """按键缓冲。连续敲的字母会攒成一个串，停顿久了自动清空。"""

    def __init__(self) -> None:
        self.buffer = ""
        self._stamp = 0.0

    def push(self, text: str) -> str:
        now = time.time()
        if now - self._stamp > INTERVAL:
            self.buffer = ""
        self._stamp = now
        self.buffer += text.lower()
        return self.buffer

    def reset(self) -> None:
        self.buffer = ""
        self._stamp = 0.0
