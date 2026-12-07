"""文件夹模板窗口：选模板 → 看预览 → 建。

预览很重要：模板里写的是相对路径（`图片/原图`），用户得先看清会建出什么结构，
再决定按不按下去。
"""

from __future__ import annotations

import os

from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

import foldertemplate


class FolderTemplateDialog(QDialog):
    def __init__(self, root: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.root = root
        self.created: list[str] = []
        self.setWindowTitle("从模板新建文件夹结构")
        self.resize(680, 480)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        head = QLabel(f"建在：{root}", self)
        head.setObjectName("Hint")
        head.setWordWrap(True)
        layout.addWidget(head)

        body = QHBoxLayout()
        body.setSpacing(10)

        self.list = QListWidget(self)
        self.list.setObjectName("TemplateList")
        self.list.setFixedWidth(180)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.currentTextChanged.connect(self._refresh_preview)
        body.addWidget(self.list)

        right = QVBoxLayout()
        right.setSpacing(6)
        self.preview = QPlainTextEdit(self)
        self.preview.setObjectName("TemplatePreview")
        self.preview.setReadOnly(True)
        right.addWidget(self.preview, 1)
        self.hint = QLabel("", self)
        self.hint.setObjectName("Hint")
        self.hint.setWordWrap(True)
        right.addWidget(self.hint)
        body.addLayout(right, 1)
        layout.addLayout(body, 1)

        buttons = QHBoxLayout()
        self.new_btn = QPushButton("新模板…", self)
        self.new_btn.clicked.connect(self._add_template)
        buttons.addWidget(self.new_btn)
        self.del_btn = QPushButton("删除此模板", self)
        self.del_btn.clicked.connect(self._remove_template)
        buttons.addWidget(self.del_btn)
        buttons.addStretch(1)
        cancel = QPushButton("取消", self)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self.create_btn = QPushButton("创建", self)
        self.create_btn.setDefault(True)
        self.create_btn.clicked.connect(self._create)
        buttons.addWidget(self.create_btn)
        layout.addLayout(buttons)

        self._reload()

    # ------------------------------------------------------------------
    def _reload(self, select: str | None = None) -> None:
        self.list.clear()
        names = [item["name"] for item in foldertemplate.templates()]
        for name in names:
            self.list.addItem(name)
        if names:
            target = select if select in names else names[0]
            self.list.setCurrentRow(names.index(target))
        self._refresh_preview()

    def _current(self) -> dict | None:
        item = self.list.currentItem()
        return foldertemplate.find(item.text()) if item else None

    def _refresh_preview(self, *_args) -> None:
        template = self._current()
        if template is None:
            self.preview.setPlainText("")
            self.hint.setText("")
            self.create_btn.setEnabled(False)
            self.del_btn.setEnabled(False)
            return
        lines = [foldertemplate.expand(entry) for entry in template["dirs"]]
        self.preview.setPlainText("\n".join(lines))
        todo = foldertemplate.plan(self.root, template)
        if todo:
            self.hint.setText(f"将创建 {len(todo)} 个目录（已存在的会跳过）")
        else:
            self.hint.setText("这些目录都已经存在了")
        self.create_btn.setEnabled(bool(todo))
        self.del_btn.setEnabled(bool(template.get("custom")))

    def _create(self) -> None:
        template = self._current()
        if template is None:
            return
        self.created = foldertemplate.create(self.root, template)
        self.accept()

    def _add_template(self) -> None:
        dialog = _TemplateEditor(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if foldertemplate.add_template(dialog.name_edit.text(), dialog.dirs_text.toPlainText().splitlines()):
            self._reload(select=dialog.name_edit.text().strip())
        else:
            QMessageBox.warning(self, "没存上", "名称和目录都要填。")

    def _remove_template(self) -> None:
        template = self._current()
        if template is None or not template.get("custom"):
            return
        answer = QMessageBox.question(
            self, "删除模板", f"删除自定义模板「{template['name']}」？"
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        foldertemplate.remove_template(template["name"])
        self._reload()


class _TemplateEditor(QDialog):
    """新建模板：名称 + 每行一个相对路径。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("新建模板")
        self.resize(460, 380)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        layout.addWidget(QLabel("模板名称：", self))
        self.name_edit = QLineEdit(self)
        self.name_edit.setPlaceholderText("比如 客户交付")
        layout.addWidget(self.name_edit)

        layout.addWidget(
            QLabel("目录（每行一个，用 / 表示层级，可用 {YYYY} {MM} {MMM} {DD}）：", self)
        )
        self.dirs_text = QPlainTextEdit(self)
        self.dirs_text.setPlaceholderText("01_合同\n02_交付物/原始\n02_交付物/成品\n99_归档")
        layout.addWidget(self.dirs_text, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("取消", self)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        ok = QPushButton("保存", self)
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        buttons.addWidget(ok)
        layout.addLayout(buttons)


def default_root(tile) -> str:
    return getattr(tile, "current_path", "") or os.path.expanduser("~")
