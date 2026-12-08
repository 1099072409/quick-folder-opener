"""使用说明窗口：左边目录、右边正文、上面搜索。

为什么不是一堆对话框：功能多了以后用户的问题不是「这个按钮干什么」，
而是「我想做某件事，入口在哪」。所以左边按**要做的事**分类，上面能搜，
每条正文统一写成「在哪 → 干什么 → 怎么点」。

非模态：可以一边看一边回主窗口点，不挡操作。
"""

from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTextBrowser,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

import helptext

BASE = os.path.dirname(os.path.abspath(__file__))


class HelpDialog(QDialog):
    def __init__(
        self,
        window: QWidget | None = None,
        topic_id: str | None = None,
        style: str | None = None,
    ) -> None:
        super().__init__(window)
        self.window_ref = window
        if style is None:
            state = getattr(window, "_state", None) or {}
            style = state.get("style", "gruvbox-material")
        self.style_name = style
        self.setWindowFlag(Qt.WindowType.Window, True)
        self.setWindowTitle("使用说明")
        self.resize(1010, 700)
        self.setModal(False)
        self._current: dict | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 10)
        layout.setSpacing(8)

        head = QHBoxLayout()
        head.setSpacing(8)
        self.search_edit = QLineEdit(self)
        self.search_edit.setObjectName("HelpSearch")
        self.search_edit.setPlaceholderText("搜功能：同名、回收站、PDF、拼音、水印…（Ctrl+F 回到这里）")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._apply_filter)
        self.search_edit.returnPressed.connect(self._open_first_hit)
        head.addWidget(self.search_edit, 1)
        self.count_label = QLabel("", self)
        self.count_label.setObjectName("TileStatus")
        head.addWidget(self.count_label)
        layout.addLayout(head)

        body = QHBoxLayout()
        body.setSpacing(10)

        self.tree = QTreeWidget(self)
        self.tree.setObjectName("HelpTree")
        self.tree.setHeaderHidden(True)
        self.tree.setFixedWidth(200)
        self.tree.setIndentation(12)
        self.tree.setRootIsDecorated(True)
        self.tree.setUniformRowHeights(True)
        self.tree.currentItemChanged.connect(self._on_current)
        body.addWidget(self.tree)

        self.view = QTextBrowser(self)
        self.view.setObjectName("HelpView")
        self.view.setOpenExternalLinks(False)
        self.view.setOpenLinks(False)
        self.view.document().setDocumentMargin(14)
        # 正文里的配图是相对路径（help_images/xx.png），从程序目录找
        self.view.setSearchPaths([BASE])
        self.view.document().setDefaultStyleSheet(self._doc_css())
        body.addWidget(self.view, 1)
        layout.addLayout(body, 1)

        foot = QHBoxLayout()
        hint = QLabel("按 F1 随时打开本窗口；鼠标移到工具栏「?」上只看快捷键，点它是打开这里。", self)
        hint.setObjectName("TileStatus")
        foot.addWidget(hint, 1)
        self.keys_btn = QPushButton("改快捷键…", self)
        self.keys_btn.clicked.connect(self._open_shortcuts)
        self.keys_btn.setVisible(callable(getattr(window, "open_shortcuts_dialog", None)))
        foot.addWidget(self.keys_btn)
        close_btn = QPushButton("关闭", self)
        close_btn.clicked.connect(self.close)
        foot.addWidget(close_btn)
        layout.addLayout(foot)

        self._build_tree()
        self.show_topic(topic_id or "quickstart")

    # ------------------------------------------------------------------
    def _doc_css(self) -> str:
        """正文样式跟着当前配色走。

        颜色必须从 `theme.build_palette()` 取，不能用 `self.palette()`：
        QSS 里写的 background 不会同步进 palette 的 Base 角色，
        浅色 palette + 深色 QSS 时会算出一块惨白的提示底。
        """
        import theme

        palette = theme.build_palette(self.style_name)
        ink = palette.color(QPalette.ColorRole.Text).name()
        base = QColor(palette.color(QPalette.ColorRole.Base))
        dark = base.lightness() < 128
        block = base.lighter(118) if dark else base.darker(106)
        soft = base.lighter(140) if dark else base.darker(112)
        muted = QColor(
            (QColor(ink).red() + base.red()) // 2,
            (QColor(ink).green() + base.green()) // 2,
            (QColor(ink).blue() + base.blue()) // 2,
        )
        return (
            f"h2 {{ font-size: 15pt; color: {ink}; margin: 0 0 12px 0; }}\n"
            f"p {{ margin: 7px 0; line-height: 160%; color: {ink}; }}\n"
            f"li {{ margin: 4px 0; color: {ink}; }}\n"
            f"ul, ol {{ margin-left: 16px; }}\n"
            f"code {{ background-color: {soft.name()}; }}\n"
            f"blockquote {{ background-color: {block.name()}; margin: 10px 0 10px 4px; }}\n"
            f"b {{ color: {ink}; }}\n"
            f"img {{ margin: 2px 0 0 0; }}\n"
            f"p.cap {{ color: {muted.name()}; font-size: 9pt; margin: 4px 0 14px 0; }}\n"
        )

    def _build_tree(self) -> None:
        self.tree.clear()
        for section, rows in helptext.SECTIONS:
            parent = QTreeWidgetItem(self.tree, [section])
            parent.setFlags(Qt.ItemFlag.ItemIsEnabled)
            font = QFont(parent.font(0))
            font.setBold(True)
            parent.setFont(0, font)
            for topic in rows:
                child = QTreeWidgetItem(parent, [topic["title"]])
                child.setData(0, Qt.ItemDataRole.UserRole, topic["id"])
        self.tree.expandAll()

    def _iter_topic_items(self):
        for index in range(self.tree.topLevelItemCount()):
            section = self.tree.topLevelItem(index)
            for row in range(section.childCount()):
                yield section, section.child(row)

    def _apply_filter(self, text: str) -> None:
        hits = helptext.search(text)
        ids = {topic["id"] for topic in hits}
        for section, item in self._iter_topic_items():
            item.setHidden(item.data(0, Qt.ItemDataRole.UserRole) not in ids)
        for index in range(self.tree.topLevelItemCount()):
            section = self.tree.topLevelItem(index)
            visible = any(not section.child(row).isHidden() for row in range(section.childCount()))
            section.setHidden(not visible)
            if visible:
                section.setExpanded(True)
        total = len(hits)
        self.count_label.setText("" if not text.strip() else f"{total} 条")
        if not text.strip():
            # 清空搜索后回到刚才那一页，别停在「没找到」上
            if self._current is not None:
                self.view.setHtml(helptext.render(self._current))
            else:
                self._select_first_visible()
            return
        if total:
            # 选相关度最高的那条，不是目录里排最前的
            self.show_topic(hits[0]["id"])
        else:
            self._current = None
            self.view.setHtml(
                "<h2>没找到</h2><p>换个说法试试："
                "「同名」「回收站」「PDF」「拼音」「水印」「双栏」「备份」「快捷键」。</p>"
            )

    def _select_first_visible(self) -> None:
        for _section, item in self._iter_topic_items():
            if not item.isHidden():
                self.tree.setCurrentItem(item)
                return

    def _open_first_hit(self) -> None:
        self._select_first_visible()

    def _on_current(self, current: QTreeWidgetItem | None, _previous=None) -> None:
        if current is None:
            return
        topic_id = current.data(0, Qt.ItemDataRole.UserRole)
        if not topic_id:
            return
        topic = helptext.find(topic_id)
        if topic is None:
            return
        self._current = topic
        self.view.setHtml(helptext.render(topic))
        self.view.verticalScrollBar().setValue(0)

    # ------------------------------------------------------------------
    def show_topic(self, topic_id: str) -> None:
        """按 id 定位；找不到就退回首条。"""
        target = helptext.find(topic_id) or (helptext.topics() or [None])[0]
        if target is None:
            return
        for _section, item in self._iter_topic_items():
            if item.data(0, Qt.ItemDataRole.UserRole) == target["id"]:
                self.tree.setCurrentItem(item)
                return
        self._current = target
        self.view.setHtml(helptext.render(target))

    def focus_search(self) -> None:
        self.search_edit.setFocus()
        self.search_edit.selectAll()

    def _open_shortcuts(self) -> None:
        opener = getattr(self.window_ref, "open_shortcuts_dialog", None)
        if callable(opener):
            opener()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_F and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.focus_search()
            return
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            return
        super().keyPressEvent(event)
