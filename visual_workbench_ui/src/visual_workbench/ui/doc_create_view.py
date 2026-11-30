# -*- coding: utf-8 -*-
"""PS 建文件页：点一个尺寸 → 点「建文件」，Photoshop 里立刻出现当天命名的文档。

交互刻意做成「选中一行 + 一个按钮」：
- 不做多选/批量勾选——一次建七个画布既用不上，也容易在 PS 里堆一堆没用的标签页；
- 不落盘、不另存——只把文档开出来，画完自己 Ctrl+S，避免半成品铺满桌面，
  也不会覆盖已有的 PSD。

其他实现要点：
- 文档名 = 创建日期 + 类型（如 ``2026年11月17日主图``），改日期会实时重算；
- 类型名可双击改成自己的叫法（如「主图-蓝标」），文档名跟着变；
- 执行放到 QThread 里，PS 冷启动不会冻结界面，并提供「停止等待」。
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

from PySide6.QtCore import QDate, QObject, Qt, QThread, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QBoxLayout, QComboBox, QDateEdit, QFrame, QGridLayout,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
    QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from .. import psd_docs
from ..preview import reveal_file
from ..psd_docs import CreateResult, DocPreset
from .icons import icon as painted_icon
from .layout import page_body
from . import styles as S
from .studio_kit import (
    ArtboardBlueprintPreview, StudioPageHeader, make_section_header, refresh_btn_icons, set_btn_icon,
)


def _hint(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("HintLabel")
    label.setWordWrap(True)
    return label


class _CreateSignals(QObject):
    log = Signal(str)
    done = Signal(object)


class _CreateWorker(QThread):
    """后台跑 Photoshop 脚本，避免界面卡死。"""

    def __init__(self, presets: list[DocPreset], day: date, options: dict, parent=None):
        super().__init__(parent)
        self.presets = list(presets)
        self.day = day
        self.options = dict(options)
        self.signals = _CreateSignals()
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        try:
            result = psd_docs.run_create(
                self.presets,
                self.day,
                on_log=self.signals.log.emit,
                should_cancel=lambda: self._cancel,
                **self.options,
            )
        except FileNotFoundError as exc:
            result = CreateResult(ok=False, message=f"没找到 Photoshop：{exc}")
        except Exception as exc:  # noqa: BLE001 - 脚本异常要在界面上说清楚
            result = CreateResult(ok=False, message=f"执行失败：{exc}")
        try:
            self.signals.done.emit(result)
        except RuntimeError:
            pass


class DocCreatePage(QWidget):
    """点选一个预设尺寸，在 Photoshop 里建对应画布。"""

    def __init__(self, repository=None, parent=None):
        super().__init__(parent)
        self.repository = repository
        self.worker: _CreateWorker | None = None
        self._rows: list[dict] = []
        self._narrow: bool | None = None
        self._build_ui()
        self._reset_rows()
        self._load_settings()

    def refresh_theme(self):
        if hasattr(self, "_page_header"):
            self._page_header.refresh_theme()
        refresh_btn_icons(self)
        if hasattr(self, "artboard_preview"):
            self.artboard_preview.update()
        self._refresh_row_icons()
        self.table.viewport().update()

    def _refresh_row_icons(self):
        for row, data in enumerate(self._rows):
            item = self.table.item(row, 0)
            if item is None:
                continue
            w, h = int(data["w"]), int(data["h"])
            ic = "ratio_square" if abs(w - h) <= max(w, h) * 0.15 else ("ratio_wide" if w > h else "ratio_tall")
            item.setIcon(painted_icon(ic, S._ACCENT, 14))

    def refresh_on_show(self):
        self._update_preview()

    # ── 界面 ──
    def _build_ui(self):
        root = page_body(self, spacing=14, margins=(18, 8, 24, 18), scrollable=True)

        self._page_header = StudioPageHeader(
            "newdoc",
            "PS 建文件",
            "PRESET → DOC",
            "点一行选中尺寸，右侧实时预览画板比例，再点「建文件」· 在 Photoshop 里直接打开新文档（Ctrl+S 自行落盘）",
            tone="indigo",
        )
        root.addWidget(self._page_header)

        self._mid = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._mid.setSpacing(14)
        mid = self._mid

        # ── 左：尺寸清单 ──
        table_card = QFrame()
        table_card.setObjectName("GlassCard")
        self._table_card = table_card
        tv = QVBoxLayout(table_card)
        tv.setContentsMargins(16, 14, 16, 14)
        tv.setSpacing(8)

        head_row, _hb, _hl = make_section_header("grid", "画布清单", "indigo")
        self.count_label = QLabel("0 个")
        self.count_label.setObjectName("TagChip")
        head_row.addWidget(self.count_label)
        head_row.addStretch()

        for text, ic_name, slot in (
            (" 恢复预设", "refresh", self._reset_rows),
            (" 删除此类型", "trash", self._remove_selected),
        ):
            button = QPushButton(text)
            button.setObjectName("GhostButton")
            set_btn_icon(button, ic_name, None, 13)
            button.setFixedHeight(26)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(slot)
            head_row.addWidget(button)
        tv.addLayout(head_row)

        self.table = QTableWidget(0, 3)
        self.table.setObjectName("BorderlessTable")
        self.table.setHorizontalHeaderLabels(["类型（双击可改）", "尺寸", "Photoshop 文档名"])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(38)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setMinimumHeight(300)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
        )
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(1, 132)
        self.table.itemChanged.connect(self._on_item_changed)
        self.table.itemSelectionChanged.connect(self._update_preview)
        tv.addWidget(self.table, 1)

        custom_row = QHBoxLayout()
        custom_row.setSpacing(8)
        self.custom_name = QLineEdit()
        self.custom_name.setPlaceholderText("自定义类型名，如「礼盒主图」")
        self.custom_w = QSpinBox()
        self.custom_w.setRange(1, 30000)
        self.custom_w.setValue(1920)
        self.custom_w.setSuffix(" px")
        self.custom_w.setFixedWidth(104)
        self.custom_h = QSpinBox()
        self.custom_h.setRange(1, 30000)
        self.custom_h.setValue(1080)
        self.custom_h.setSuffix(" px")
        self.custom_h.setFixedWidth(104)
        add_btn = QPushButton(" 添加自定义")
        add_btn.setObjectName("GhostAccentButton")
        set_btn_icon(add_btn, "plus", "accent", 13)
        add_btn.setFixedHeight(30)
        add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        add_btn.clicked.connect(self._add_custom)
        custom_row.addWidget(self.custom_name, 1)
        custom_row.addWidget(self.custom_w)
        custom_row.addWidget(QLabel("×"))
        custom_row.addWidget(self.custom_h)
        custom_row.addWidget(add_btn)
        tv.addLayout(custom_row)
        mid.addWidget(table_card, 1)

        # ── 右：设置 + 实时等比画板蓝图预览 ──
        side = QFrame()
        side.setObjectName("GlassCard")
        side.setFixedWidth(308)
        self._side = side
        sv = QVBoxLayout(side)
        sv.setContentsMargins(18, 16, 18, 14)
        sv.setSpacing(8)

        s_head, _sb, _sl = make_section_header("sliders", "建文件设置", "indigo")
        s_head.addStretch()
        sv.addLayout(s_head)

        sv.addWidget(QLabel("创建日期"))
        self.date_edit = QDateEdit()
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat("yyyy年M月d日")
        self.date_edit.setDate(QDate.currentDate())
        self.date_edit.dateChanged.connect(self._update_preview)
        sv.addWidget(self.date_edit)

        sv.addSpacing(2)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)
        grid.addWidget(QLabel("分辨率"), 0, 0)
        self.dpi_spin = QSpinBox()
        self.dpi_spin.setRange(20, 600)
        self.dpi_spin.setValue(psd_docs.DEFAULT_RESOLUTION)
        self.dpi_spin.setSuffix(" ppi")
        self.dpi_spin.setToolTip("电商出图统一 72 ppi；需要印刷稿再改 300")
        self.dpi_spin.valueChanged.connect(self._update_preview)
        grid.addWidget(self.dpi_spin, 0, 1)
        grid.addWidget(QLabel("背景"), 1, 0)
        self.bg_combo = QComboBox()
        for key, label in psd_docs.BACKGROUNDS.items():
            self.bg_combo.addItem(label, key)
        self.bg_combo.setToolTip("贴片、透明素材选「透明」；常规主图选「白色」")
        self.bg_combo.currentIndexChanged.connect(self._update_preview)
        grid.addWidget(self.bg_combo, 1, 1)
        grid.setColumnStretch(1, 1)
        sv.addLayout(grid)

        # 即将创建的确认块（柔和凹槽面板，避免卡片内嵌套双白框）
        self.target_card = QFrame()
        self.target_card.setObjectName("RecessedBox")
        tc = QVBoxLayout(self.target_card)
        tc.setContentsMargins(12, 10, 12, 11)
        tc.setSpacing(3)
        cap = QLabel("即将创建")
        cap.setObjectName("HintLabel")
        tc.addWidget(cap)
        self.target_name = QLabel("—")
        self.target_name.setObjectName("BodyLabel")
        self.target_name.setWordWrap(True)
        tc.addWidget(self.target_name)
        self.target_meta = QLabel("")
        self.target_meta.setObjectName("HintLabel")
        self.target_meta.setWordWrap(True)
        tc.addWidget(self.target_meta)
        sv.addSpacing(2)
        self.artboard_preview = ArtboardBlueprintPreview()
        sv.addWidget(self.artboard_preview)
        sv.addWidget(self.target_card)

        sv.addWidget(_hint("建完不保存，文档是「未存盘」状态，按 Ctrl+S 自己存到工程目录。"))
        sv.addStretch()

        self.create_button = QPushButton(" 建文件")
        self.create_button.setObjectName("PrimaryButton")
        set_btn_icon(self.create_button, "newdoc", "#FFFFFF", 15)
        self.create_button.setFixedHeight(38)
        self.create_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.create_button.clicked.connect(self.start_create)
        sv.addWidget(self.create_button)

        self.cancel_button = QPushButton(" 停止等待")
        set_btn_icon(self.cancel_button, "stop", None, 13)
        self.cancel_button.setFixedHeight(32)
        self.cancel_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_button.clicked.connect(self._cancel_create)
        self.cancel_button.hide()
        sv.addWidget(self.cancel_button)

        self.jsx_button = QPushButton(" 只导出脚本（不执行）")
        self.jsx_button.setObjectName("GhostButton")
        set_btn_icon(self.jsx_button, "download", None, 13)
        self.jsx_button.setFixedHeight(30)
        self.jsx_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.jsx_button.clicked.connect(self.export_jsx)
        sv.addWidget(self.jsx_button)

        mid.addWidget(side)
        root.addLayout(mid, 1)

        # ── 日志 ──
        self.log = QPlainTextEdit()
        self.log.setObjectName("LogView")
        self.log.setReadOnly(True)
        self.log.setFixedHeight(84)
        self.log.setPlaceholderText("执行日志会显示在这里…")
        root.addWidget(self.log)

        self._narrow = None

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_responsive()

    def _apply_responsive(self):
        if not hasattr(self, "_side") or not hasattr(self, "_mid"):
            return
        narrow = self.width() < 1120
        if narrow == self._narrow:
            return
        self._narrow = narrow
        self._mid.setDirection(
            QBoxLayout.Direction.TopToBottom if narrow else QBoxLayout.Direction.LeftToRight
        )
        if narrow:
            self._side.setMinimumWidth(0)
            self._side.setMaximumWidth(16777215)
        else:
            self._side.setFixedWidth(300)

    # ── 清单 ──
    def _reset_rows(self):
        self._rows = [
            {"label": p.label, "w": p.width, "h": p.height} for p in psd_docs.DEFAULT_PRESETS
        ]
        self._fill_table(select=0)

    def _add_custom(self):
        label = self.custom_name.text().strip() or "自定义画布"
        self._rows.append({
            "label": psd_docs.sanitize_name(label) or "自定义画布",
            "w": self.custom_w.value(),
            "h": self.custom_h.value(),
        })
        self.custom_name.clear()
        self._fill_table(select=len(self._rows) - 1)
        self._append_log(f"已添加自定义类型：{self._rows[-1]['label']}")

    def _remove_selected(self):
        row = self.table.currentRow()
        if not (0 <= row < len(self._rows)):
            return
        if len(self._rows) <= 1:
            QMessageBox.information(self, "至少留一个", "清单不能清空，可点「恢复预设」。")
            return
        self._rows.pop(row)
        self._fill_table(select=min(row, len(self._rows) - 1))

    def _fill_table(self, select: int = 0):
        self.table.blockSignals(True)
        self.table.setRowCount(len(self._rows))
        for row, data in enumerate(self._rows):
            label = QTableWidgetItem(data["label"])
            label.setToolTip("双击可改成你自己的叫法，文档名会跟着变")
            self.table.setItem(row, 0, label)

            size = QTableWidgetItem(f"{data['w']} × {data['h']}")
            size.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            size.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(row, 1, size)

            name = QTableWidgetItem("")
            name.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            self.table.setItem(row, 2, name)
        self.table.blockSignals(False)

        if self._rows:
            self._refresh_row_icons()
            self.table.selectRow(max(0, min(select, len(self._rows) - 1)))
        self.count_label.setText(f"{len(self._rows)} 个")
        self._update_preview()

    def _on_item_changed(self, item: QTableWidgetItem):
        row = item.row()
        if not (0 <= row < len(self._rows)) or item.column() != 0:
            return
        cleaned = psd_docs.sanitize_name(item.text()) or self._rows[row]["label"]
        if cleaned != item.text():
            self.table.blockSignals(True)
            item.setText(cleaned)
            self.table.blockSignals(False)
        self._rows[row]["label"] = cleaned
        self._update_preview()

    def _current_day(self) -> date:
        return self.date_edit.date().toPython()

    def _selected_row(self) -> int:
        row = self.table.currentRow()
        return row if 0 <= row < len(self._rows) else -1

    def _selected_preset(self) -> DocPreset | None:
        row = self._selected_row()
        if row < 0:
            return None
        data = self._rows[row]
        return DocPreset(f"row{row}", data["label"], int(data["w"]), int(data["h"]))

    def _update_preview(self, *_args):
        """刷新每一行的文档名，以及右侧「即将创建」确认块。"""
        if not hasattr(self, "table") or not self._rows:
            return
        day = self._current_day()
        self.table.blockSignals(True)
        for row, data in enumerate(self._rows):
            item = self.table.item(row, 2)
            if item is not None:
                item.setText(psd_docs.build_base_name(day, data["label"]))
        self.table.blockSignals(False)

        preset = self._selected_preset()
        if preset is None:
            self.target_name.setText("—")
            self.target_meta.setText("先在左边点一行")
            self.create_button.setEnabled(False)
            self.create_button.setText("建文件")
            return

        self.create_button.setEnabled(True)
        self.create_button.setText(" 建文件")
        self.target_name.setText(psd_docs.build_base_name(day, preset.label))
        bg_key = self.bg_combo.currentData()
        bg = psd_docs.BACKGROUNDS.get(bg_key, "白色")
        self.target_meta.setText(
            f"{preset.width} × {preset.height} px · {self.dpi_spin.value()} ppi · {bg}底"
        )
        if hasattr(self, "artboard_preview"):
            self.artboard_preview.set_spec(preset.width, preset.height, str(bg_key or "white"), preset.label)

    # ── 设置持久化 ──
    def _load_settings(self):
        dpi = psd_docs.DEFAULT_RESOLUTION
        bg = "white"
        if self.repository is not None:
            try:
                dpi = int(self.repository.get_setting("create_doc_dpi", str(dpi)) or dpi)
                bg = self.repository.get_setting("create_doc_bg", bg) or bg
            except Exception:
                pass
        self.dpi_spin.setValue(max(20, min(600, dpi)))
        index = self.bg_combo.findData(bg)
        self.bg_combo.setCurrentIndex(index if index >= 0 else 0)
        self._update_preview()

    def _persist(self):
        if self.repository is None:
            return
        try:
            self.repository.set_setting("create_doc_dpi", str(self.dpi_spin.value()))
            self.repository.set_setting("create_doc_bg", self.bg_combo.currentData())
        except Exception:
            pass

    # ── 执行 ──
    def start_create(self):
        if self.worker is not None and self.worker.isRunning():
            return
        preset = self._selected_preset()
        if preset is None:
            QMessageBox.information(self, "还没选类型", "先在清单里点一行。")
            return

        options = {
            "resolution": self.dpi_spin.value(),
            "background": self.bg_combo.currentData(),
        }
        self._persist()
        name = psd_docs.build_base_name(self._current_day(), preset.label)
        self._append_log(
            f"准备建「{name}」（{preset.width} × {preset.height} · "
            f"{options['resolution']} ppi · "
            f"{psd_docs.BACKGROUNDS.get(options['background'], '白色')}底）…"
        )
        self.create_button.setEnabled(False)
        self.create_button.setText("正在建…")
        self.cancel_button.show()

        worker = _CreateWorker([preset], self._current_day(), options, self)
        self.worker = worker
        worker.signals.log.connect(self._on_live_log)
        worker.signals.done.connect(self._on_done)
        worker.finished.connect(lambda w=worker: self._cleanup_worker(w))
        worker.start()

    def _cleanup_worker(self, worker: _CreateWorker):
        if self.worker is worker:
            self.worker = None
        worker.deleteLater()

    def _cancel_create(self):
        if self.worker is not None and self.worker.isRunning():
            self.worker.cancel()
            self._append_log("正在请求停止等待…")

    def _on_live_log(self, text: str):
        lines = [line for line in text.strip().splitlines() if line.strip()]
        if lines:
            self.log.setPlainText("\n".join(lines[-8:]))
            self.log.verticalScrollBar().setValue(self.log.verticalScrollBar().maximum())

    def _on_done(self, result: CreateResult):
        self.cancel_button.hide()
        self._update_preview()

        if result.log:
            self._on_live_log(result.log)

        if result.ok:
            self._append_log(f"完成：{result.message}")
            window = self.window()
            if hasattr(window, "show_toast"):
                window.show_toast(result.message)
        else:
            self._append_log(f"失败：{result.message}")
            QMessageBox.warning(self, "建文件失败", result.message)

    def export_jsx(self):
        preset = self._selected_preset()
        if preset is None:
            QMessageBox.information(self, "还没选类型", "先在清单里点一行。")
            return
        targets = psd_docs.plan_docs([preset], self._current_day())
        target = Path(psd_docs.script_dir()) / "create_docs_manual.jsx"
        content = psd_docs.build_jsx(
            targets,
            log_path=Path(psd_docs.script_dir()) / "create_docs_manual.log",
            resolution=self.dpi_spin.value(),
            background=self.bg_combo.currentData(),
        )
        psd_docs.write_jsx(content, target)
        self._append_log(f"脚本已导出：{target}")
        reveal_file(str(target))

    def _append_log(self, text: str):
        if not text:
            return
        self.log.appendPlainText(text)
        self.log.verticalScrollBar().setValue(self.log.verticalScrollBar().maximum())
