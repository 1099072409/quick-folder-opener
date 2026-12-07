"""备份与恢复对话框：本地快照 + WebDAV 在线备份。"""

from __future__ import annotations

import os
import time
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

import backup
import backupdata


def _human_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB"):
        if value < 1024 or unit == "MB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} MB"


def _kind_label(name: str) -> str:
    if "-before-restore" in name:
        return "恢复前自动"
    if "-exit" in name:
        return "退出时自动"
    if "-manual" in name:
        return "手动"
    return "快照"


class BackupDialog(QDialog):
    """本地 + 在线备份。`restored` 为 True 表示刚刚恢复过，需要重启生效。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("备份与恢复")
        self.setMinimumSize(820, 620)
        self.setModal(True)
        self.restored = False
        self.settings = backup.load_settings()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 12)
        layout.setSpacing(10)
        layout.addWidget(self._build_scope_box())
        layout.addWidget(self._build_local_box(), 3)
        layout.addWidget(self._build_online_box(), 2)

        self.hint = QLabel("", self)
        self.hint.setObjectName("BackupHint")
        self.hint.setWordWrap(True)

        bottom = QHBoxLayout()
        bottom.addWidget(self.hint, 1)
        close_btn = QPushButton("关闭", self)
        close_btn.clicked.connect(self.accept)
        bottom.addWidget(close_btn)
        layout.addLayout(bottom)

        self._refresh_list()
        self._load_settings()

    # ------------------------------------------------------------ 备份内容
    def _build_scope_box(self) -> QGroupBox:
        """勾选"哪些算设置"。默认按 catalog 的 default，勾选结果会记住。"""
        box = QGroupBox("备份内容（勾选的才会打包）", self)
        outer = QVBoxLayout(box)
        outer.setSpacing(4)

        saved = self.settings.get("scope")
        keys = saved if isinstance(saved, list) and saved else backupdata.default_keys()

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(2)
        self.scope_boxes: dict[str, QCheckBox] = {}
        for index, entry in enumerate(backupdata.describe(keys)):
            check = QCheckBox(entry["label"], box)
            check.setChecked(entry["checked"])
            detail = entry["desc"]
            if not entry["exists"]:
                detail += "（当前还没有这个文件）"
            elif entry["size"]:
                detail += f"　{_human_size(entry['size'])}"
            check.setToolTip(detail)
            check.stateChanged.connect(lambda _s: self._update_buttons())
            self.scope_boxes[entry["key"]] = check
            grid.addWidget(check, index // 3, index % 3)
        outer.addLayout(grid)

        row = QHBoxLayout()
        row.setSpacing(6)
        for label, value in (("全选", True), ("只选默认", None)):
            btn = QPushButton(label, box)
            btn.clicked.connect(lambda _c=False, v=value: self._set_scope(v))
            row.addWidget(btn)
        tip = QLabel("缓存类（缩略图、目录大小）能自动重建，一般不用备份", box)
        tip.setObjectName("TileStatus")
        row.addWidget(tip, 1)
        outer.addLayout(row)
        return box

    def _set_scope(self, value) -> None:
        for key, check in self.scope_boxes.items():
            if value is None:
                entry = backupdata.item(key)
                check.setChecked(bool(entry and entry["default"]))
            else:
                check.setChecked(bool(value))
        self._update_buttons()

    def selected_keys(self) -> list[str]:
        return [key for key, check in getattr(self, "scope_boxes", {}).items() if check.isChecked()]

    # ------------------------------------------------------------ 本地
    def _build_local_box(self) -> QGroupBox:
        box = QGroupBox("本地快照", self)
        layout = QVBoxLayout(box)
        layout.setSpacing(8)

        dir_row = QHBoxLayout()
        dir_row.setSpacing(6)
        dir_row.addWidget(QLabel("备份目录", box))
        self.local_dir_edit = QLineEdit(box)
        self.local_dir_edit.setPlaceholderText(backup.DEFAULT_LOCAL_DIR)
        self.local_dir_edit.editingFinished.connect(self._apply_local_dir)
        dir_row.addWidget(self.local_dir_edit, 1)
        browse_btn = QPushButton("浏览…", box)
        browse_btn.clicked.connect(self._browse_local_dir)
        dir_row.addWidget(browse_btn)
        layout.addLayout(dir_row)

        self.list = QListWidget(box)
        self.list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        layout.addWidget(self.list, 1)

        row = QHBoxLayout()
        row.setSpacing(6)
        self.backup_btn = QPushButton("立即备份", box)
        self.backup_btn.clicked.connect(self.do_backup)
        self.restore_btn = QPushButton("恢复选中", box)
        self.restore_btn.clicked.connect(self.do_restore)
        self.delete_btn = QPushButton("删除选中", box)
        self.delete_btn.clicked.connect(self.do_delete)
        self.open_dir_btn = QPushButton("打开备份目录", box)
        self.open_dir_btn.clicked.connect(self.open_backup_dir)
        for button in (
            self.backup_btn,
            self.restore_btn,
            self.delete_btn,
            self.open_dir_btn,
        ):
            row.addWidget(button)
        row.addStretch(1)
        layout.addLayout(row)

        row2 = QHBoxLayout()
        row2.setSpacing(6)
        self.export_btn = QPushButton("导出到文件…", box)
        self.export_btn.clicked.connect(self.do_export)
        self.import_btn = QPushButton("从文件导入…", box)
        self.import_btn.clicked.connect(self.do_import)
        row2.addWidget(self.export_btn)
        row2.addWidget(self.import_btn)
        row2.addStretch(1)
        self.auto_local = QCheckBox("退出时自动备份", box)
        row2.addWidget(self.auto_local)
        row2.addWidget(QLabel("保留", box))
        self.keep_spin = QSpinBox(box)
        self.keep_spin.setRange(1, 200)
        self.keep_spin.setSuffix(" 份")
        row2.addWidget(self.keep_spin)
        layout.addLayout(row2)
        return box

    def _browse_local_dir(self) -> None:
        start = self.local_dir_edit.text().strip() or backup.DEFAULT_LOCAL_DIR
        chosen = QFileDialog.getExistingDirectory(self, "选择备份目录", start)
        if chosen:
            self.local_dir_edit.setText(chosen)
            self._apply_local_dir()

    def _apply_local_dir(self) -> None:
        backup.save_settings(self.collect_settings())
        try:
            folder = backup.backup_dir()
        except OSError as exc:
            self._say(f"备份目录不可用：{exc}")
            return
        self._refresh_list()
        self._say(f"备份目录：{folder}")

    def _refresh_list(self) -> None:
        self.list.clear()
        for item in backup.list_backups():
            when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(item["mtime"]))
            text = f"{when}    {_kind_label(item['name'])}    {_human_size(item['size'])}"
            entry = QListWidgetItem(text)
            entry.setData(Qt.ItemDataRole.UserRole, str(item["path"]))
            entry.setToolTip(item["name"])
            self.list.addItem(entry)
        self._update_buttons()

    def _selected_path(self) -> Path | None:
        item = self.list.currentItem()
        if item is None:
            return None
        value = item.data(Qt.ItemDataRole.UserRole)
        return Path(value) if value else None

    def _update_buttons(self) -> None:
        has_selection = self._selected_path() is not None
        self.restore_btn.setEnabled(has_selection)
        self.delete_btn.setEnabled(has_selection)

    def do_backup(self) -> None:
        keys = self.selected_keys()
        if not keys:
            QMessageBox.information(self, "备份", "至少勾一项内容")
            return
        backup.save_settings(self.collect_settings())
        try:
            path = backup.local_backup("manual", keys)
        except OSError as exc:
            QMessageBox.warning(self, "备份", f"写不进备份目录：{exc}")
            return
        if path is None:
            QMessageBox.warning(self, "备份", "勾选的内容都还不存在，没什么可备份的")
            return
        backup.prune(self.keep_spin.value())
        self._refresh_list()
        size = _human_size(path.stat().st_size) if path.exists() else ""
        self._say(f"已备份 {len(keys)} 类设置（{size}）→ {path}")

    def do_restore(self) -> None:
        path = self._selected_path()
        if path is None:
            return
        available = backupdata.keys_in(path)
        chosen = [key for key in self.selected_keys() if key in available] or available
        names = "、".join(
            (backupdata.item(key) or {}).get("label", key) for key in chosen
        )
        answer = QMessageBox.question(
            self,
            "恢复备份",
            f"用「{path.name}」恢复这些内容：\n\n{names}\n\n"
            "当前数据会先整体另存一份（zip），恢复后重启程序生效。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        result = backup.restore(path, chosen)
        if not result.get("restored"):
            QMessageBox.warning(self, "恢复备份", "这个备份文件读不到，或里面没有可恢复的内容")
            return
        self.restored = True
        self._refresh_list()
        done = len(result["restored"])
        skipped = len(result.get("skipped") or [])
        safety = "，当前数据已另存" if result.get("safety") else ""
        self._say(f"已恢复 {done} 类设置" + (f"（{skipped} 类跳过）" if skipped else "") + safety)

    def do_delete(self) -> None:
        path = self._selected_path()
        if path is None:
            return
        try:
            path.unlink()
        except OSError as exc:
            QMessageBox.warning(self, "删除备份", str(exc))
            return
        self._refresh_list()
        self._say("已删除该备份")

    def open_backup_dir(self) -> None:
        folder = backup.backup_dir()
        folder.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(str(folder))  # noqa: S606
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "打开目录", str(exc))

    def do_export(self) -> None:
        target, _ = QFileDialog.getSaveFileName(
            self,
            "导出所有设置",
            str(Path.home() / "quickfolders-settings.zip"),
            "ZIP (*.zip)",
        )
        if not target:
            return
        if backup.export_to(target, self.selected_keys() or None):
            self._say(f"已导出到 {target}")
        else:
            QMessageBox.warning(self, "导出", "还没有可导出的会话")

    def do_import(self) -> None:
        source, _ = QFileDialog.getOpenFileName(
            self, "从文件恢复", str(Path.home()), "备份包 (*.zip *.json)"
        )
        if not source:
            return
        answer = QMessageBox.question(
            self,
            "从文件恢复",
            "用这个文件覆盖当前会话？当前状态会先自动备份一份。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        result = backup.import_from(source, self.selected_keys() or None)
        if result.get("restored"):
            self.restored = True
            self._refresh_list()
            self._say(f"已导入 {len(result['restored'])} 类设置，重启程序后生效")
        else:
            QMessageBox.warning(self, "导入", "这个文件读不到")

    # ------------------------------------------------------------ 在线
    def _build_online_box(self) -> QGroupBox:
        box = QGroupBox("在线备份（WebDAV）", self)
        layout = QVBoxLayout(box)
        layout.setSpacing(8)

        form = QFormLayout()
        form.setSpacing(6)
        self.url_edit = QLineEdit(box)
        self.url_edit.setPlaceholderText("https://dav.jianguoyun.com/dav/")
        self.user_edit = QLineEdit(box)
        self.user_edit.setPlaceholderText("账号邮箱")
        self.password_edit = QLineEdit(box)
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_edit.setPlaceholderText("应用密码（坚果云里单独生成）")
        self.dir_edit = QLineEdit(box)
        self.dir_edit.setPlaceholderText("快捷文件夹打开")
        form.addRow("服务器地址", self.url_edit)
        form.addRow("用户名", self.user_edit)
        form.addRow("密码", self.password_edit)
        form.addRow("远程目录", self.dir_edit)
        layout.addLayout(form)

        row = QHBoxLayout()
        row.setSpacing(6)
        self.test_btn = QPushButton("测试连接", box)
        self.test_btn.clicked.connect(self.do_test)
        self.upload_btn = QPushButton("上传到云端", box)
        self.upload_btn.clicked.connect(self.do_upload)
        self.download_btn = QPushButton("从云端恢复", box)
        self.download_btn.clicked.connect(self.do_download)
        row.addWidget(self.test_btn)
        row.addWidget(self.upload_btn)
        row.addWidget(self.download_btn)
        row.addStretch(1)
        self.auto_upload = QCheckBox("退出时自动上传", box)
        row.addWidget(self.auto_upload)
        layout.addLayout(row)

        note = QLabel(
            "支持任何标准 WebDAV：坚果云 dav.jianguoyun.com/dav/、"
            "Nextcloud /remote.php/dav/files/用户名/、群晖 /webdav、Alist /dav。"
            "本机自建：http://127.0.0.1:8765/dav/（配套「本地备份服务」项目，用户名密码留空）。"
            "密码用 Windows 凭据加密后保存在本机。",
            box,
        )
        note.setObjectName("BackupNote")
        note.setWordWrap(True)
        layout.addWidget(note)
        return box

    def _client(self) -> backup.WebDav:
        return backup.WebDav(
            self.url_edit.text().strip(),
            self.user_edit.text().strip(),
            self.password_edit.text(),
            self.dir_edit.text().strip(),
        )

    def _online_ready(self) -> bool:
        if not self.url_edit.text().strip():
            QMessageBox.information(self, "在线备份", "先填服务器地址（例如坚果云的 dav 地址）")
            return False
        return True

    def _busy(self, func):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            return func()
        finally:
            QApplication.restoreOverrideCursor()

    def do_test(self) -> None:
        if not self._online_ready():
            return
        try:
            message = self._busy(lambda: self._client().test())
        except backup.WebDavError as exc:
            QMessageBox.warning(self, "测试连接", str(exc))
            return
        self._say(message)

    def do_upload(self) -> None:
        if not self._online_ready():
            return
        local = backup.local_backup("manual", self.selected_keys() or None)
        if not local:
            QMessageBox.warning(self, "上传", "勾选的内容都还不存在，没什么可上传的")
            return
        try:
            size = self._busy(lambda: self._client().upload(local))
        except backup.WebDavError as exc:
            QMessageBox.warning(self, "上传到云端", str(exc))
            return
        backup.prune(self.keep_spin.value())
        self._refresh_list()
        self._say(f"已上传 {_human_size(size)} 到云端")

    def do_download(self) -> None:
        if not self._online_ready():
            return
        answer = QMessageBox.question(
            self,
            "从云端恢复",
            "下载云端备份并覆盖当前会话？当前状态会先自动备份一份。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        temp = backup.backup_dir() / "cloud-download.zip"
        temp.parent.mkdir(parents=True, exist_ok=True)
        try:
            found = self._busy(lambda: self._client().download(temp))
        except backup.WebDavError as exc:
            QMessageBox.warning(self, "从云端恢复", str(exc))
            return
        if not found:
            QMessageBox.information(self, "从云端恢复", "云端还没有备份文件")
            return
        result = backup.restore(temp)
        if result.get("restored"):
            self.restored = True
            self._refresh_list()
            self._say(f"已从云端恢复 {len(result['restored'])} 类设置，重启程序后生效")
        else:
            QMessageBox.warning(self, "从云端恢复", "下载的文件读不到")

    # ------------------------------------------------------------ 设置
    def _load_settings(self) -> None:
        settings = self.settings
        self.local_dir_edit.setText(str(settings.get("local_dir") or backup.DEFAULT_LOCAL_DIR))
        self.auto_local.setChecked(bool(settings.get("auto_local", True)))
        self.auto_upload.setChecked(bool(settings.get("auto_upload", False)))
        self.keep_spin.setValue(int(settings.get("keep", backup.DEFAULT_KEEP)))
        webdav = settings.get("webdav", {})
        self.url_edit.setText(str(webdav.get("url") or ""))
        self.user_edit.setText(str(webdav.get("user") or ""))
        self.password_edit.setText(str(webdav.get("password") or ""))
        self.dir_edit.setText(str(webdav.get("dir") or ""))

    def collect_settings(self) -> dict:
        return {
            "local_dir": self.local_dir_edit.text().strip(),
            "auto_local": self.auto_local.isChecked(),
            "auto_upload": self.auto_upload.isChecked(),
            "keep": self.keep_spin.value(),
            "scope": self.selected_keys(),
            "webdav": {
                "url": self.url_edit.text().strip(),
                "user": self.user_edit.text().strip(),
                "password": self.password_edit.text(),
                "dir": self.dir_edit.text().strip(),
            },
        }

    def _say(self, message: str) -> None:
        self.hint.setText(message)

    def accept(self) -> None:  # noqa: D102
        backup.save_settings(self.collect_settings())
        super().accept()

    def reject(self) -> None:  # noqa: D102
        backup.save_settings(self.collect_settings())
        super().reject()


def store_state_file() -> Path:
    import store

    return store.STATE_FILE
