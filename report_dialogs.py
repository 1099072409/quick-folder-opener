"""四张「报告」窗口：体积趋势 / 清单导出 / 目录体检 / 今日变更。

它们长得像不是巧合：都是「扫一遍 → 出一张表 → 双击定位」。
放一个文件里，共用扫描线程和表格样式，省得四份几乎一样的代码。
"""

from __future__ import annotations

import os
import time

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

import checkup
import exportlist
import sizetrend
import todayscan
from fileops import format_size


def _table(parent: QWidget, headers: list[str]) -> QTableWidget:
    table = QTableWidget(0, len(headers), parent)
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().setVisible(False)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setWordWrap(False)
    table.setAlternatingRowColors(True)
    header = table.horizontalHeader()
    header.setSectionResizeMode(len(headers) - 1, QHeaderView.ResizeMode.Stretch)
    for index in range(len(headers) - 1):
        header.setSectionResizeMode(index, QHeaderView.ResizeMode.ResizeToContents)
    return table


class _Worker(QThread):
    done = Signal(object)

    def __init__(self, func, parent=None) -> None:
        super().__init__(parent)
        self._func = func

    def run(self) -> None:  # noqa: D102
        try:
            self.done.emit(self._func())
        except Exception as exc:  # noqa: BLE001
            self.done.emit(exc)


# ---------------------------------------------------------------- 体积趋势
class _Chart(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.points: list[tuple[float, int]] = []
        self.setMinimumHeight(220)

    def set_points(self, points: list[tuple[float, int]]) -> None:
        self.points = list(points)
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect().adjusted(56, 16, -16, -34)
        ink = self.palette().color(self.foregroundRole())
        grid = QColor(ink)
        grid.setAlpha(45)
        painter.setPen(QPen(grid, 1))
        painter.drawLine(rect.bottomLeft(), rect.bottomRight())
        painter.drawLine(rect.topLeft(), rect.bottomLeft())

        if len(self.points) < 2:
            painter.setPen(QPen(ink))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "至少记录两次才有曲线")
            return

        values = [point[1] for point in self.points]
        top = max(values) or 1
        low = min(values)
        span = max(1, top - low)
        width = max(1, rect.width())
        height = max(1, rect.height())

        accent = QColor(ink)
        accent.setAlpha(255)
        pen = QPen(accent, 2)
        painter.setPen(pen)
        last_x = last_y = 0
        for index, (stamp, value) in enumerate(self.points):
            x = rect.left() + int(width * index / (len(self.points) - 1))
            y = rect.bottom() - int(height * (value - low) / span)
            if index:
                painter.drawLine(last_x, last_y, x, y)
            last_x, last_y = x, y
        painter.setBrush(accent)
        painter.drawEllipse(last_x - 3, last_y - 3, 6, 6)

        painter.setPen(QPen(ink))
        font = QFont(self.font())
        font.setPointSize(max(7, font.pointSize() - 1))
        painter.setFont(font)
        painter.drawText(4, rect.top() + 10, format_size(top))
        painter.drawText(4, rect.bottom(), format_size(low))
        painter.drawText(rect.left(), rect.bottom() + 22, time.strftime("%m-%d %H:%M", time.localtime(self.points[0][0])))
        painter.drawText(
            rect.right() - 90,
            rect.bottom() + 22,
            time.strftime("%m-%d %H:%M", time.localtime(self.points[-1][0])),
        )


class SizeTrendDialog(QDialog):
    def __init__(self, path: str, window: QWidget | None = None) -> None:
        super().__init__(window)
        self.window_ref = window
        self.path = path
        self.setWindowTitle("目录体积趋势")
        self.resize(720, 420)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        head = QLabel(path, self)
        head.setObjectName("Hint")
        head.setWordWrap(True)
        layout.addWidget(head)

        self.chart = _Chart(self)
        layout.addWidget(self.chart, 1)

        self.info = QLabel("", self)
        self.info.setObjectName("TileStatus")
        layout.addWidget(self.info)

        foot = QHBoxLayout()
        self.record_btn = QPushButton("现在记一次", self)
        self.record_btn.clicked.connect(self._record)
        foot.addWidget(self.record_btn)
        clear_btn = QPushButton("清除记录", self)
        clear_btn.clicked.connect(self._clear)
        foot.addWidget(clear_btn)
        foot.addStretch(1)
        close_btn = QPushButton("关闭", self)
        close_btn.clicked.connect(self.accept)
        foot.addWidget(close_btn)
        layout.addLayout(foot)

        self._reload()

    def _reload(self) -> None:
        rows = sizetrend.series(self.path)
        self.chart.set_points([(stamp, size) for stamp, size, _files in rows])
        if len(rows) < 2:
            self.info.setText("记录点太少：多记几次（或让它随刷新自动记）才能看出趋势。")
        else:
            first, last = rows[0][1], rows[-1][1]
            delta = last - first
            sign = "+" if delta >= 0 else "-"
            self.info.setText(
                f"{len(rows)} 个记录点 · {format_size(first)} → {format_size(last)} "
                f"（{sign}{format_size(abs(delta))}）"
            )

    def _clear(self) -> None:
        sizetrend.clear(self.path)
        self._reload()

    def _record(self) -> None:
        tile = None
        window = self.window_ref
        if window is not None and hasattr(window, "_active_tile"):
            tile = window._active_tile()
        size = 0
        files = 0
        if tile is not None and os.path.normcase(tile.current_path) == os.path.normcase(self.path):
            size = int(getattr(tile, "_size_total", 0))
            files = int(getattr(tile, "_size_files", 0))
        if not size:
            import ignore

            size, files = ignore.scan(self.path)
        sizetrend.record(self.path, size, files, force=True)
        self._reload()


# ---------------------------------------------------------------- 清单导出
class ExportListDialog(QDialog):
    def __init__(self, path: str, window: QWidget | None = None) -> None:
        super().__init__(window)
        self.path = path
        self.setWindowTitle("导出目录清单")
        self.resize(520, 220)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        head = QLabel(path, self)
        head.setObjectName("Hint")
        head.setWordWrap(True)
        layout.addWidget(head)

        row = QHBoxLayout()
        row.addWidget(QLabel("格式：", self))
        self.format_combo = QComboBox(self)
        self.format_combo.addItem("CSV（给 Excel）", "csv")
        self.format_combo.addItem("HTML（双击就能看）", "html")
        row.addWidget(self.format_combo)
        self.recursive_check = QCheckBox("包含子目录", self)
        self.recursive_check.setChecked(True)
        row.addWidget(self.recursive_check)
        row.addStretch(1)
        layout.addLayout(row)

        self.info = QLabel("导出会先扫一遍目录，大目录要一会儿。", self)
        self.info.setObjectName("TileStatus")
        self.info.setWordWrap(True)
        layout.addWidget(self.info, 1)

        foot = QHBoxLayout()
        foot.addStretch(1)
        cancel = QPushButton("取消", self)
        cancel.clicked.connect(self.reject)
        foot.addWidget(cancel)
        self.go_btn = QPushButton("导出…", self)
        self.go_btn.setDefault(True)
        self.go_btn.clicked.connect(self._go)
        foot.addWidget(self.go_btn)
        layout.addLayout(foot)

    def _go(self) -> None:
        kind = self.format_combo.currentData()
        suffix = "csv" if kind == "csv" else "html"
        default = os.path.join(
            os.path.dirname(self.path),
            f"{os.path.basename(self.path.rstrip(chr(92) + '/')) or '目录'}-清单.{suffix}",
        )
        target, _filter = QFileDialog.getSaveFileName(
            self, "保存清单", default, "CSV (*.csv)" if kind == "csv" else "HTML (*.html)"
        )
        if not target:
            return
        self.go_btn.setEnabled(False)
        self.info.setText("扫描并写出…")
        rows = exportlist.collect(self.path, self.recursive_check.isChecked())
        ok = (
            exportlist.export_csv(rows, target)
            if kind == "csv"
            else exportlist.export_html(rows, target, self.path)
        )
        self.go_btn.setEnabled(True)
        if not ok:
            self.info.setText("写入失败，检查目标位置有没有写权限。")
            return
        info = exportlist.summary(rows)
        self.info.setText(
            f"已导出 {info['dirs']} 个目录 / {info['files']} 个文件 / {format_size(info['size'])} → {target}"
        )


# ---------------------------------------------------------------- 目录体检
class CheckupDialog(QDialog):
    def __init__(self, path: str, window: QWidget | None = None) -> None:
        super().__init__(window)
        self.path = path
        self._worker: _Worker | None = None
        self.setWindowTitle("目录体检")
        self.resize(860, 560)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        head = QLabel(path, self)
        head.setObjectName("Hint")
        head.setWordWrap(True)
        layout.addWidget(head)

        self.tree = QTreeWidget(self)
        self.tree.setHeaderHidden(True)
        self.tree.setUniformRowHeights(True)
        layout.addWidget(self.tree, 1)

        self.info = QLabel("点「开始体检」。只报告，不动任何文件。", self)
        self.info.setObjectName("Hint")
        layout.addWidget(self.info)

        foot = QHBoxLayout()
        self.go_btn = QPushButton("开始体检", self)
        self.go_btn.clicked.connect(self.start)
        foot.addWidget(self.go_btn)
        foot.addStretch(1)
        close_btn = QPushButton("关闭", self)
        close_btn.clicked.connect(self.accept)
        foot.addWidget(close_btn)
        layout.addLayout(foot)

    def start(self) -> None:
        if self._worker is not None:
            return
        self.go_btn.setEnabled(False)
        self.tree.clear()
        self.info.setText("扫描中…")
        self._worker = _Worker(lambda: checkup.check(self.path), self)
        self._worker.done.connect(self._on_done)
        self._worker.start()

    def _on_done(self, result) -> None:
        self._worker = None
        self.go_btn.setEnabled(True)
        if isinstance(result, Exception):
            self.info.setText(f"扫描失败：{result}")
            return
        total = checkup.total(result)
        for key, label in checkup.LABELS.items():
            items = result.get(key) or []
            if not items:
                continue
            top = QTreeWidgetItem(self.tree, [f"{label}（{len(items)}）"])
            font = top.font(0)
            font.setBold(True)
            top.setFont(0, font)
            for value in items:
                QTreeWidgetItem(top, [value])
            top.setExpanded(len(items) <= 20)
        self.info.setText(
            f"共发现 {total} 项问题" if total else "没发现问题，这个目录挺干净。"
        )


# ---------------------------------------------------------------- 今日变更
class TodayDialog(QDialog):
    def __init__(self, roots: list[str], window: QWidget | None = None) -> None:
        super().__init__(window)
        self.window_ref = window
        self.roots = list(roots)
        self._worker: _Worker | None = None
        self._rows: list[dict] = []
        self.setWindowTitle("今日变更汇总")
        self.resize(900, 560)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        head = QLabel(
            f"范围：{len(self.roots)} 个打开的目录（今天 00:00 之后）", self
        )
        head.setObjectName("Hint")
        head.setWordWrap(True)
        layout.addWidget(head)

        self.table = _table(self, ["变化", "路径", "时间", "大小"])
        self.table.cellDoubleClicked.connect(self._reveal)
        layout.addWidget(self.table, 1)

        self.info = QLabel("点「开始扫描」。", self)
        self.info.setObjectName("Hint")
        layout.addWidget(self.info)

        foot = QHBoxLayout()
        self.go_btn = QPushButton("开始扫描", self)
        self.go_btn.clicked.connect(self.start)
        foot.addWidget(self.go_btn)
        foot.addStretch(1)
        close_btn = QPushButton("关闭", self)
        close_btn.clicked.connect(self.accept)
        foot.addWidget(close_btn)
        layout.addLayout(foot)

    def start(self) -> None:
        if self._worker is not None:
            return
        self.go_btn.setEnabled(False)
        self.table.setRowCount(0)
        self._rows.clear()
        self.info.setText("扫描中…")
        self._worker = _Worker(lambda: todayscan.scan(self.roots), self)
        self._worker.done.connect(self._on_done)
        self._worker.start()

    def _on_done(self, payload) -> None:
        self._worker = None
        self.go_btn.setEnabled(True)
        if isinstance(payload, Exception):
            self.info.setText(f"扫描失败：{payload}")
            return
        rows, used_baseline = payload
        self._rows = rows
        for row in rows:
            index = self.table.rowCount()
            self.table.insertRow(index)
            self.table.setItem(index, 0, QTableWidgetItem(row["kind"]))
            path_item = QTableWidgetItem(row["path"])
            path_item.setData(Qt.ItemDataRole.UserRole, row["path"])
            self.table.setItem(index, 1, path_item)
            stamp = (
                time.strftime("%H:%M", time.localtime(row["mtime"])) if row["mtime"] else ""
            )
            self.table.setItem(index, 2, QTableWidgetItem(stamp))
            self.table.setItem(
                index,
                3,
                QTableWidgetItem(format_size(row["size"]) if row["size"] else ""),
            )
        mode = "按快照基线区分新增/修改/删除" if used_baseline else "没有快照基线，只能按修改时间列出「动过」"
        self.info.setText(f"共 {len(rows)} 项 · {mode}")

    def _reveal(self, row: int, _column: int) -> None:
        if not (0 <= row < len(self._rows)):
            return
        path = self._rows[row]["path"]
        if not os.path.exists(path):
            QMessageBox.information(self, "已经不在了", "这个文件现在不存在（快照里才有的删除项）。")
            return
        opener = getattr(self.window_ref, "reveal_in_tile", None)
        if callable(opener):
            opener(path)
            self.accept()
