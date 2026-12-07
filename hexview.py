"""十六进制查看器：看文件头、判断真实类型、翻二进制配置。

不做编辑（改二进制要的是专业工具），只解决"这文件到底是什么"。
默认一次读 64KB，翻页按偏移走，几十 GB 的文件也不会一次吃进内存。
"""

from __future__ import annotations

import os

from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

PAGE = 64 * 1024
BYTES_PER_LINE = 16


def format_dump(data: bytes, base_offset: int = 0) -> str:
    """把字节块排成 offset | hex | ascii 三栏。"""
    lines: list[str] = []
    for start in range(0, len(data), BYTES_PER_LINE):
        chunk = data[start : start + BYTES_PER_LINE]
        offset = f"{base_offset + start:08X}"
        hex_part = " ".join(f"{byte:02X}" for byte in chunk)
        hex_part = hex_part.ljust(BYTES_PER_LINE * 3 - 1)
        text = "".join(chr(byte) if 32 <= byte < 127 else "." for byte in chunk)
        lines.append(f"{offset}  {hex_part}  |{text}|")
    return "\n".join(lines)


def sniff(data: bytes) -> str:
    """按文件头猜类型，比扩展名可信。"""
    head = data[:16]
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG 图片"
    if head.startswith(b"\xff\xd8\xff"):
        return "JPEG 图片"
    if head.startswith(b"GIF8"):
        return "GIF 图片"
    if head.startswith(b"PK\x03\x04"):
        return "ZIP 容器（可能是 docx/xlsx/pptx/apk）"
    if head.startswith(b"%PDF"):
        return "PDF 文档"
    if head.startswith(b"\x7fELF"):
        return "ELF 可执行文件"
    if head.startswith(b"MZ"):
        return "Windows PE（exe/dll）"
    if head.startswith(b"Rar!"):
        return "RAR 压缩包"
    if head.startswith(b"7z\xbc\xaf\x27\x1c"):
        return "7z 压缩包"
    if head.startswith(b"\x1f\x8b"):
        return "gzip 压缩包"
    if head.startswith(b"SQLite format 3"):
        return "SQLite 数据库"
    if head.startswith(b"OggS"):
        return "OGG 媒体"
    if head.startswith(b"ID3"):
        return "MP3 音频（带 ID3 标签）"
    if head.startswith(b"RIFF"):
        return "RIFF 容器（wav/avi/webp）"
    if head.startswith(b"\x00\x00\x00") and b"ftyp" in data[:16]:
        return "MP4 / MOV 视频"
    if not head.strip(b"\x00"):
        return "全零开头（可能是占位/未写入）"
    return "未知"


class HexViewDialog(QDialog):
    def __init__(self, path: str, parent=None) -> None:
        super().__init__(parent)
        self.path = path
        self.offset = 0
        self.setWindowTitle(f"十六进制 - {os.path.basename(path)}")
        self.resize(880, 620)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)

        self.info = QLabel("", self)
        self.info.setObjectName("TileStatus")
        layout.addWidget(self.info)

        bar = QHBoxLayout()
        bar.addWidget(QLabel("跳转到偏移（十进制或 0x 开头）", self))
        self.goto_edit = QLineEdit(self)
        self.goto_edit.setPlaceholderText("例如 0x1F40 或 8000")
        self.goto_edit.returnPressed.connect(self.goto)
        bar.addWidget(self.goto_edit, 1)
        goto_btn = QPushButton("跳转", self)
        goto_btn.clicked.connect(self.goto)
        bar.addWidget(goto_btn)
        prev_btn = QPushButton("上一页", self)
        prev_btn.clicked.connect(lambda: self.jump(-PAGE))
        bar.addWidget(prev_btn)
        next_btn = QPushButton("下一页", self)
        next_btn.clicked.connect(lambda: self.jump(PAGE))
        bar.addWidget(next_btn)
        layout.addLayout(bar)

        self.view = QPlainTextEdit(self)
        self.view.setReadOnly(True)
        self.view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        font = QFont("Cascadia Mono", 10)
        font.setStyleHint(QFont.StyleHint.Monospace)
        self.view.setFont(font)
        layout.addWidget(self.view, 1)

        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        box.rejected.connect(self.reject)
        layout.addWidget(box)

        self.load(0)

    def load(self, offset: int) -> None:
        try:
            size = os.path.getsize(self.path)
        except OSError as exc:
            self.info.setText(f"读不了：{exc}")
            return
        offset = max(0, min(offset, max(0, size - 1)))
        self.offset = offset
        try:
            with open(self.path, "rb") as handle:
                handle.seek(offset)
                data = handle.read(PAGE)
        except OSError as exc:
            self.info.setText(f"读不了：{exc}")
            return
        self.view.setPlainText(format_dump(data, offset))
        kind = sniff(data)
        percent = (offset + len(data)) / size * 100 if size else 0
        self.info.setText(
            f"{size:,} 字节　·　当前位置 0x{offset:X}（{percent:.1f}%）　·　文件头判断：{kind}"
        )
        self.view.verticalScrollBar().setValue(0)

    def jump(self, delta: int) -> None:
        self.load(self.offset + delta)

    def goto(self) -> None:
        text = self.goto_edit.text().strip()
        if not text:
            return
        try:
            value = int(text, 16) if text.lower().startswith("0x") else int(text, 10)
        except ValueError:
            QMessageBox.information(self, "格式不对", "写十进制（8000）或十六进制（0x1F40）。")
            return
        self.load(value)
