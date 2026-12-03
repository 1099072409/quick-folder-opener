"""可选增强：卡片间拖拽。

设计成「运行时安装」，这样不用改 window.py 的内部结构：
    from extras import install_extras
    window = MainWindow(load_state())
    install_extras(window)

它会：
1. 给所有卡片装上拖入/拖出（后续新建的卡片自动装）；
2. 默认复制，按住 Shift 拖动 = 移动；拖到文件夹行 = 放进该子目录。
"""

from __future__ import annotations

import dnd


def install_extras(window) -> None:
    dnd.install_all(window)
