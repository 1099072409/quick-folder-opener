"""配色库：从「值班决策app」的 data/palettes.json 里挑的一套精选主题。

每条只保留渲染需要的字段：bg（底色）、ink（正文）、acc（强调）、acc2（次强调）、mode。
想加新配色：从那个项目复制一条进来即可，字段名保持一致。
"""

PALETTES = [
    # ---------- 深色 ----------
    {"id": "gruvbox-material", "name": "Gruvbox 暖木", "mode": "dark",
     "bg": "#1b1b1b", "ink": "#d4be98", "acc": "#fe8019", "acc2": "#8ec07c"},
    {"id": "nord", "name": "Nord 北极", "mode": "dark",
     "bg": "#2e3440", "ink": "#d8dee9", "acc": "#88c0d0", "acc2": "#b48ead"},
    {"id": "tokyo-night", "name": "Tokyo Night", "mode": "dark",
     "bg": "#1a1b26", "ink": "#c0caf5", "acc": "#7aa2f7", "acc2": "#bb9af7"},
    {"id": "catppuccin-mocha", "name": "Catppuccin 摩卡", "mode": "dark",
     "bg": "#1e1e2e", "ink": "#cdd6f4", "acc": "#cba6f7", "acc2": "#94e2d5"},
    {"id": "dracula", "name": "Dracula 德古拉", "mode": "dark",
     "bg": "#282a36", "ink": "#f8f8f2", "acc": "#bd93f9", "acc2": "#ff79c6"},
    {"id": "everforest-dark", "name": "Everforest 森", "mode": "dark",
     "bg": "#2d353b", "ink": "#d3c6aa", "acc": "#7fbbb3", "acc2": "#a7c080"},
    {"id": "ayu-dark", "name": "Ayu 暗夜", "mode": "dark",
     "bg": "#0b0e14", "ink": "#bfbdb6", "acc": "#59c2ff", "acc2": "#aad94c"},
    {"id": "rose-pine", "name": "Rosé Pine 玫瑰松", "mode": "dark",
     "bg": "#191724", "ink": "#e0def4", "acc": "#c4a7e7", "acc2": "#ebbcba"},
    {"id": "synthwave", "name": "Synthwave 复古", "mode": "dark",
     "bg": "#262335", "ink": "#ffffff", "acc": "#ff7edb", "acc2": "#36f9f6"},
    {"id": "cyberpunk", "name": "赛博朋克", "mode": "dark",
     "bg": "#0d0221", "ink": "#f8f8f2", "acc": "#00f0ff", "acc2": "#ff2a6d"},
    # ---------- 浅色 ----------
    {"id": "apple-light", "name": "苹果风", "mode": "light",
     "bg": "#f2f2f7", "ink": "#1c1c1e", "acc": "#007aff", "acc2": "#34c759"},
    {"id": "notion-light", "name": "Notion 风", "mode": "light",
     "bg": "#ffffff", "ink": "#37352f", "acc": "#37352f", "acc2": "#eb5757"},
    {"id": "sepia", "name": "米黄护眼", "mode": "light",
     "bg": "#f7f1e3", "ink": "#433e33", "acc": "#b45309", "acc2": "#4d7c0f"},
    {"id": "paper", "name": "纸白", "mode": "light",
     "bg": "#fbfbf8", "ink": "#2f2c26", "acc": "#1d4ed8", "acc2": "#b45309"},
]

# 特殊形态（不走配色推导，样式表里手写）
SPECIAL_STYLES = [
    {"id": "comic", "name": "漫画风", "mode": "light"},
]

PALETTE_MAP = {item["id"]: item for item in PALETTES}
