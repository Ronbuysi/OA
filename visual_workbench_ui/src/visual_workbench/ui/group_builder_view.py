# -*- coding: utf-8 -*-
"""工单建组页：把 Excel 工单里的产品名批量建成 Photoshop 图层组。

审查与体验优化要点：
1. 补齐「去掉末尾序号（_1 / -1）」复选框（与底层 `clean_group_name(strip_seq=...)` 打通）；
2. 用户手动修改表格中的组名或切换勾选时，实时重算「重名 ×N」冲突提示，避免误判；
3. 状态列挂载 `PillBadgeDelegate`，用圆角语义胶囊展示「待建组 / 重名 ×2 / 已建组 / 失败」；
4. 增加「停止等待」按钮与 `refresh_theme()` 主题同步，并对未保存成功 (`save_error`) 给出明确提示。
"""
from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QObject, QSize, Qt, QThread, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QBoxLayout, QCheckBox, QComboBox, QFileDialog, QFrame,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
    QPushButton, QRadioButton, QSizePolicy, QSpinBox, QStackedWidget, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from .. import psd_groups
from ..psd_groups import BuildResult
from ..preview import reveal_file
from . import styles as S
from .empty_state import EmptyStatePanel
from .icons import icon as painted_icon
from .layout import page_body

XLSX_SUFFIXES = (".xlsx", ".xlsm")


def _hint(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("HintLabel")
    label.setWordWrap(True)
    return label


class _WorkbookDrop(QFrame):
    """高精制图点阵工单拖拽区（与工单清洗 / PSD 工具全站视觉 DNA 统一）。"""

    filesAdded = Signal(list)
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        from .studio_kit import StudioDropZone

        self.setObjectName("DropZone")
        self.setStyleSheet("background: transparent; border: 0;")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self._zone = StudioDropZone(
            "把运营工单 Excel 拖到这里，或点击选择文件",
            "支持 .xlsx / .xlsm · 自动跳过顶部合并大标题并识别「产品名称」与「序号」列",
            icon_name="group",
            tone="emerald",
            formats=(".XLSX", ".XLSM"),
            extensions=XLSX_SUFFIXES,
            height=104,
        )
        self._zone.filesDropped.connect(self.filesAdded.emit)
        self._zone.clicked.connect(self.clicked.emit)
        lay.addWidget(self._zone)
        # 兼容外部属性引用
        self.button = QPushButton(self)
        self.button.hide()

    def refresh_theme(self):
        self._zone.update()


class _BuildSignals(QObject):
    log = Signal(str)
    done = Signal(object)


class _BuildWorker(QThread):
    """后台跑 Photoshop 脚本，避免界面卡死。"""

    def __init__(self, names: list[str], options: dict, parent=None):
        super().__init__(parent)
        self.names = list(names)
        self.options = dict(options)
        self.signals = _BuildSignals()
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        try:
            result = psd_groups.run_build(
                self.names,
                on_log=self.signals.log.emit,
                should_cancel=lambda: self._cancel,
                **self.options,
            )
        except FileNotFoundError as exc:
            result = BuildResult(ok=False, log="", message=f"没找到 Photoshop：{exc}")
        except Exception as exc:  # noqa: BLE001 - 脚本异常要在界面上说清楚
            result = BuildResult(ok=False, log="", message=f"执行失败：{exc}")
        try:
            self.signals.done.emit(result)
        except RuntimeError:
            pass


class GroupBuilderPage(QWidget):
    """按 Excel 工单批量建 Photoshop 图层组。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.worker: _BuildWorker | None = None
        self._workbook: str = ""
        self._sheets: list[str] = []
        self._headers: list[str] = []
        self._header_row_idx: int = 0
        self._rows: list[list[str]] = []
        self._names: list[psd_groups.NameRow] = []
        self._narrow: bool | None = None
        self.setAcceptDrops(True)
        self._build_ui()

    def refresh_theme(self):
        from .studio_kit import refresh_btn_icons
        if hasattr(self, "_page_header"):
            self._page_header.refresh_theme()
        refresh_btn_icons(self)
        self.drop.refresh_theme()
        self.empty.refresh_theme()
        self.table.viewport().update()

    # ── 拖拽 ──
    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        paths = [
            url.toLocalFile() for url in event.mimeData().urls()
            if url.toLocalFile().lower().endswith(XLSX_SUFFIXES) and os.path.exists(url.toLocalFile())
        ]
        if paths:
            self.load_workbook(paths[0])

    # ── 界面 ──
    def _build_ui(self):
        from .studio_kit import StudioPageHeader, make_section_header, set_btn_icon

        root = page_body(self, spacing=14, margins=(18, 8, 24, 18), scrollable=True)

        self._page_header = StudioPageHeader(
            "group",
            "工单建组",
            "XLSX → PSD GROUPS",
            "读 Excel 工单里的产品名，在 Photoshop 里逐个建同名图层组 · 支持新建文档、当前文档或指定 PSD",
            tone="emerald",
        )
        root.addWidget(self._page_header)

        # 1. 工单来源
        self.drop = _WorkbookDrop()
        self.drop.filesAdded.connect(lambda paths: self.load_workbook(paths[0]))
        self.drop.clicked.connect(self.choose_workbook)
        self.drop.button.clicked.connect(self.choose_workbook)
        root.addWidget(self.drop)

        self.source_bar = QFrame()
        self.source_bar.setObjectName("FilesBar")
        bar = QHBoxLayout(self.source_bar)
        bar.setContentsMargins(14, 8, 14, 8)
        bar.setSpacing(10)
        self.file_label = QLabel()
        self.file_label.setObjectName("BodyLabel")
        self.file_label.setMinimumWidth(96)
        self.file_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        bar.addWidget(self.file_label, 1)

        bar.addWidget(QLabel("工作表"))
        self.sheet_combo = QComboBox()
        self.sheet_combo.setMinimumWidth(96)
        self.sheet_combo.currentIndexChanged.connect(self._on_sheet_changed)
        bar.addWidget(self.sheet_combo)

        bar.addWidget(QLabel("名称列"))
        self.name_combo = QComboBox()
        self.name_combo.setMinimumWidth(104)
        self.name_combo.currentIndexChanged.connect(self._rebuild_names)
        bar.addWidget(self.name_combo)

        bar.addWidget(QLabel("序号列"))
        self.index_combo = QComboBox()
        self.index_combo.setMinimumWidth(76)
        self.index_combo.currentIndexChanged.connect(self._rebuild_names)
        bar.addWidget(self.index_combo)

        switch_btn = QPushButton("换一个")
        switch_btn.setObjectName("GhostButton")
        switch_btn.setFixedHeight(28)
        switch_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        switch_btn.clicked.connect(self.choose_workbook)
        bar.addWidget(switch_btn)

        self.source_bar.hide()
        root.addWidget(self.source_bar)

        # 2. 预览 + 设置
        self._mid = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._mid.setSpacing(14)
        mid = self._mid

        table_card = QFrame()
        table_card.setObjectName("GlassCard")
        self._table_card = table_card
        tv = QVBoxLayout(table_card)
        tv.setContentsMargins(16, 14, 16, 14)
        tv.setSpacing(8)

        head_row, _gb, _gl = make_section_header("group", "组名预览", "emerald")
        self.count_label = QLabel("0 个")
        self.count_label.setObjectName("TagChip")
        head_row.addWidget(self.count_label)
        head_row.addStretch()
        self.select_all_btn = QPushButton(" 全选")
        self.select_all_btn.setObjectName("GhostButton")
        set_btn_icon(self.select_all_btn, "task", None, 13)
        self.select_all_btn.setFixedHeight(26)
        self.select_all_btn.clicked.connect(lambda: self._set_all_checked(True))
        self.select_none_btn = QPushButton(" 全不选")
        self.select_none_btn.setObjectName("GhostButton")
        set_btn_icon(self.select_none_btn, "close", None, 13)
        self.select_none_btn.setFixedHeight(26)
        self.select_none_btn.clicked.connect(lambda: self._set_all_checked(False))
        head_row.addWidget(self.select_all_btn)
        head_row.addWidget(self.select_none_btn)
        tv.addLayout(head_row)

        self.stack = QStackedWidget()
        self.empty = EmptyStatePanel("group", frameless=True)
        self.empty.set_content(
            "先选一份工单 Excel",
            "选好之后会自动认出「产品名称」列，并列出要建的图层组（双击组名可随时微调）。",
            "选择工单…",
        )
        self.empty.action_button.clicked.connect(self.choose_workbook)
        self.stack.addWidget(self.empty)

        self.table = QTableWidget(0, 5)
        self.table.setObjectName("BorderlessTable")
        self.table.setColumnCount(5)
        self.table.setHorizontalHeaderLabels(["建组", "序号", "工单原始名", "组名（双击可改）", "状态"])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(40)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.SelectedClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
        )
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 56)
        self.table.setColumnWidth(4, 102)
        self.table.setItemDelegateForColumn(4, S.PillBadgeDelegate(self.table))
        self.table.itemChanged.connect(self._on_item_changed)
        self.stack.addWidget(self.table)
        tv.addWidget(self.stack, 1)
        mid.addWidget(table_card, 1)

        # 设置卡
        side = QFrame()
        side.setObjectName("GlassCard")
        side.setFixedWidth(292)
        self._side = side
        sv = QVBoxLayout(side)
        sv.setContentsMargins(18, 16, 18, 14)
        sv.setSpacing(8)

        s_head, _sb, _sl = make_section_header("sliders", "建组设置", "emerald")
        s_head.addStretch()
        sv.addLayout(s_head)

        sv.addWidget(QLabel("建到哪里"))
        self.radio_new = QRadioButton("新建文档（像素画布）")
        self.radio_new.setChecked(True)
        self.radio_current = QRadioButton("Photoshop 当前活动文档")
        self.radio_file = QRadioButton("指定 PSD 文件")
        for radio in (self.radio_new, self.radio_current, self.radio_file):
            radio.toggled.connect(self._on_target_changed)
            sv.addWidget(radio)

        size_row = QHBoxLayout()
        size_row.setSpacing(6)
        self.width_spin = QSpinBox()
        self.width_spin.setRange(64, 20000)
        self.width_spin.setValue(800)
        self.width_spin.setSuffix(" px")
        self.height_spin = QSpinBox()
        self.height_spin.setRange(64, 20000)
        self.height_spin.setValue(800)
        self.height_spin.setSuffix(" px")
        size_row.addWidget(self.width_spin, 1)
        size_row.addWidget(QLabel("×"))
        size_row.addWidget(self.height_spin, 1)
        sv.addLayout(size_row)

        psd_row = QHBoxLayout()
        psd_row.setSpacing(6)
        self.psd_edit = QLineEdit()
        self.psd_edit.setPlaceholderText("目标 PSD 路径")
        self.psd_edit.setEnabled(False)
        self.psd_button = QPushButton("…")
        self.psd_button.setObjectName("CompactIconBtn")
        self.psd_button.setFixedSize(36, 32)
        self.psd_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.psd_button.setEnabled(False)
        self.psd_button.clicked.connect(self.choose_target_psd)
        psd_row.addWidget(self.psd_edit, 1)
        psd_row.addWidget(self.psd_button)
        sv.addLayout(psd_row)

        sv.addWidget(_hint(
            "新建文档始终以像素（px）为单位创建；指定 PSD 会直接打开并追加分组。"
            "勾选自动保存会保存目标文档中的全部未保存修改。"))

        self.strip_qty_check = QCheckBox("去掉名称末尾的数量（*1 / *6）")
        self.strip_qty_check.setChecked(True)
        self.strip_qty_check.toggled.connect(self._rebuild_names)
        sv.addWidget(self.strip_qty_check)

        self.strip_seq_check = QCheckBox("去掉名称末尾的序号（_1 / -1）")
        self.strip_seq_check.setChecked(True)
        self.strip_seq_check.toggled.connect(self._rebuild_names)
        sv.addWidget(self.strip_seq_check)

        self.text_check = QCheckBox("组内加一行占位文字")
        self.text_check.setToolTip("在每组里建一个写有产品名的文字层，方便对位，事后可删")
        sv.addWidget(self.text_check)

        self.reverse_check = QCheckBox("按工单顺序从上到下排列")
        self.reverse_check.setChecked(True)
        sv.addWidget(self.reverse_check)

        self.save_check = QCheckBox("建完自动保存文档")
        self.save_check.setToolTip(
            "会保存整个目标 PSD。若文档已在 Photoshop 中打开，"
            "请先确认其中没有尚未保存、又不希望一并落盘的修改。")
        sv.addWidget(self.save_check)

        sv.addStretch()

        self.build_button = QPushButton(" 在 Photoshop 里建组")
        self.build_button.setObjectName("PrimaryButton")
        set_btn_icon(self.build_button, "play", "#FFFFFF", 14)
        self.build_button.setFixedHeight(38)
        self.build_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.build_button.clicked.connect(self.start_build)
        sv.addWidget(self.build_button)

        self.cancel_button = QPushButton(" 停止等待")
        set_btn_icon(self.cancel_button, "stop", None, 13)
        self.cancel_button.setFixedHeight(32)
        self.cancel_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_button.clicked.connect(self._cancel_build)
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

        # 3. 日志
        self.log = QPlainTextEdit()
        self.log.setObjectName("LogView")
        self.log.setReadOnly(True)
        self.log.setFixedHeight(84)
        self.log.setPlaceholderText("执行日志会显示在这里…")
        root.addWidget(self.log)

        self._on_target_changed()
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
            self._table_card.setMinimumHeight(380)
        else:
            self._side.setFixedWidth(292)
            self._table_card.setMinimumHeight(0)

    # ── 读工单 ──
    def choose_workbook(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择工单 Excel", "", "Excel 工单 (*.xlsx *.xlsm)"
        )
        if path:
            self.load_workbook(path)

    def load_workbook(self, path: str):
        try:
            sheets = psd_groups.list_sheets(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "读取失败", f"打不开这份工单：\n{exc}")
            return
        self._workbook = path
        self._sheets = sheets
        self.file_label.setText(f"{Path(path).name}　·　{len(sheets)} 个工作表")
        self.file_label.setToolTip(path)
        self.source_bar.show()
        self.drop.hide()

        self.sheet_combo.blockSignals(True)
        self.sheet_combo.clear()
        for name in sheets:
            self.sheet_combo.addItem(name)
        self.sheet_combo.blockSignals(False)
        self._load_sheet(sheets[0] if sheets else "")

    def _on_sheet_changed(self, _index: int):
        self._load_sheet(self.sheet_combo.currentText())

    def _load_sheet(self, sheet: str):
        try:
            rows = psd_groups.read_rows(self._workbook, sheet)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "读取失败", f"工作表读取失败：\n{exc}")
            return
        self._rows = rows
        self._header_row_idx = psd_groups.find_header_row(rows)
        self._headers = rows[self._header_row_idx] if rows and self._header_row_idx < len(rows) else []
        name_col, index_col = psd_groups.guess_columns(rows)

        self.name_combo.blockSignals(True)
        self.name_combo.clear()
        for i, header in enumerate(self._headers):
            self.name_combo.addItem(f"{i + 1}. {header or '（无列名）'}", i)
        if self._headers:
            self.name_combo.setCurrentIndex(max(0, min(name_col, len(self._headers) - 1)))
        self.name_combo.blockSignals(False)

        self.index_combo.blockSignals(True)
        self.index_combo.clear()
        self.index_combo.addItem("无", -1)
        for i, header in enumerate(self._headers):
            self.index_combo.addItem(f"{i + 1}. {header or '（无列名）'}", i)
        self.index_combo.setCurrentIndex(0 if index_col < 0 else index_col + 1)
        self.index_combo.blockSignals(False)

        self._rebuild_names()

    def _rebuild_names(self):
        if not self._rows:
            return
        name_col = self.name_combo.currentData()
        index_col = self.index_combo.currentData()
        if name_col is None:
            return
        self._names = psd_groups.collect_names(
            self._rows,
            int(name_col),
            -1 if index_col is None else int(index_col),
            strip_qty=self.strip_qty_check.isChecked(),
            strip_seq=self.strip_seq_check.isChecked(),
            header_row=self._header_row_idx,
        )
        self._fill_table()

    def _fill_table(self):
        self.table.blockSignals(True)
        self.table.setRowCount(len(self._names))
        for row, item in enumerate(self._names):
            check = QTableWidgetItem()
            check.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            check.setCheckState(Qt.CheckState.Checked)
            self.table.setItem(row, 0, check)

            idx = QTableWidgetItem(item.index)
            idx.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.table.setItem(row, 1, idx)

            raw = QTableWidgetItem(item.raw)
            raw.setFlags(Qt.ItemFlag.ItemIsEnabled)
            raw.setToolTip(item.raw)
            self.table.setItem(row, 2, raw)

            name = QTableWidgetItem(item.name)
            name.setToolTip(item.name)
            self.table.setItem(row, 3, name)

            status = QTableWidgetItem(item.note or "待建组")
            status.setFlags(Qt.ItemFlag.ItemIsEnabled)
            status.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(row, 4, status)
        self.table.blockSignals(False)

        self._recompute_duplicate_notes()
        self.stack.setCurrentWidget(self.table if self._names else self.empty)
        if not self._names:
            self.empty.set_content(
                "这个工作表里没读到产品名",
                "换一个工作表或换「名称列」试试；也可以直接把工单拖进来。",
                "选择工单…",
            )

    def _recompute_duplicate_notes(self):
        """当用户修改组名或勾选状态时，实时重新统计勾选行里的同名冲突与已勾选数量。"""
        seen: dict[str, int] = {}
        checked_total = 0
        self.table.blockSignals(True)
        try:
            for row in range(self.table.rowCount()):
                chk = self.table.item(row, 0)
                nm_item = self.table.item(row, 3)
                st_item = self.table.item(row, 4)
                if chk is None or nm_item is None or st_item is None:
                    continue
                is_checked = chk.checkState() == Qt.CheckState.Checked
                nm = nm_item.text().strip()
                if not is_checked:
                    st_item.setText("已跳过")
                    continue
                checked_total += 1
                seen[nm] = seen.get(nm, 0) + 1
                note = f"重名 ×{seen[nm]}" if seen[nm] > 1 else "待建组"
                st_item.setText(note)
        finally:
            self.table.blockSignals(False)
        self.count_label.setText(f"已选 {checked_total}/{self.table.rowCount()} 个")

    def _set_all_checked(self, checked: bool):
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        self.table.blockSignals(True)
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is not None:
                item.setCheckState(state)
        self.table.blockSignals(False)
        self._recompute_duplicate_notes()

    def _on_item_changed(self, item: QTableWidgetItem):
        row = item.row()
        if item.column() == 3 and 0 <= row < len(self._names):
            cleaned = item.text().strip() or psd_groups.clean_group_name(
                self._names[row].raw,
                strip_qty=self.strip_qty_check.isChecked(),
                strip_seq=self.strip_seq_check.isChecked(),
            )
            if cleaned != item.text():
                self.table.blockSignals(True)
                item.setText(cleaned)
                self.table.blockSignals(False)
            self._names[row] = psd_groups.NameRow(
                index=self._names[row].index,
                raw=self._names[row].raw,
                name=cleaned,
                note=self._names[row].note,
            )
            self._recompute_duplicate_notes()
        elif item.column() == 0:
            self._recompute_duplicate_notes()

    # ── 设置 ──
    def _on_target_changed(self, *_args):
        is_file = self.radio_file.isChecked()
        self.psd_edit.setEnabled(is_file)
        self.psd_button.setEnabled(is_file)
        is_new = self.radio_new.isChecked()
        self.width_spin.setEnabled(is_new)
        self.height_spin.setEnabled(is_new)
        self.save_check.setEnabled(not is_new)

    def choose_target_psd(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择目标 PSD", "", "Photoshop 文件 (*.psd *.psb)"
        )
        if path:
            self.psd_edit.setText(path)

    def _selected_names(self) -> list[str]:
        names: list[str] = []
        for row in range(self.table.rowCount()):
            check = self.table.item(row, 0)
            if check is None or check.checkState() != Qt.CheckState.Checked:
                continue
            name_item = self.table.item(row, 3)
            name = (name_item.text() if name_item else "").strip()
            if name:
                names.append(name)
        return names

    def _options(self) -> dict:
        if self.radio_current.isChecked():
            mode, file_path = "current", ""
        elif self.radio_file.isChecked():
            mode, file_path = "open", self.psd_edit.text().strip()
        else:
            mode, file_path = "new", ""
        return {
            "mode": mode,
            "file_path": file_path,
            "width": self.width_spin.value(),
            "height": self.height_spin.value(),
            "add_text": self.text_check.isChecked(),
            "reverse": self.reverse_check.isChecked(),
            "save": self.save_check.isChecked() and mode != "new",
        }

    # ── 执行 ──
    def start_build(self):
        if self.worker is not None and self.worker.isRunning():
            return
        names = self._selected_names()
        if not names:
            QMessageBox.information(self, "还没选组", "先勾选要建组的产品名。")
            return
        options = self._options()
        if options["mode"] == "open":
            if not options["file_path"]:
                QMessageBox.information(self, "还没选 PSD", "选择「指定 PSD 文件」时需要先挑一个 .psd。")
                return
            if not Path(options["file_path"]).exists():
                QMessageBox.warning(self, "PSD 不存在", f"找不到指定的 PSD 文件：\n{options['file_path']}")
                return
        self._append_log(f"准备在 Photoshop 中创建 {len(names)} 个图层组…")
        self.build_button.setEnabled(False)
        self.build_button.setText("正在建组…")
        self.cancel_button.show()

        worker = _BuildWorker(names, options, self)
        self.worker = worker
        worker.signals.log.connect(self._append_log)
        worker.signals.done.connect(self._on_build_done)
        worker.finished.connect(lambda w=worker: self._cleanup_worker(w))
        worker.start()

    def _cleanup_worker(self, worker: _BuildWorker):
        if self.worker is worker:
            self.worker = None
        worker.deleteLater()

    def _cancel_build(self):
        if self.worker is not None and self.worker.isRunning():
            self.worker.cancel()
            self._append_log("正在请求停止等待…")

    def _on_build_done(self, result: BuildResult):
        self.build_button.setEnabled(True)
        self.build_button.setText("在 Photoshop 里建组")
        self.cancel_button.hide()
        if result.log:
            tail = "\n".join(result.log.strip().splitlines()[-6:])
            self._append_log(tail)

        failed_set = set(result.failed_names or [])
        if result.ok:
            self.table.blockSignals(True)
            for row in range(self.table.rowCount()):
                chk = self.table.item(row, 0)
                nm_item = self.table.item(row, 3)
                st_item = self.table.item(row, 4)
                if chk is not None and st_item is not None and chk.checkState() == Qt.CheckState.Checked:
                    nm = nm_item.text().strip() if nm_item else ""
                    st_item.setText("失败" if nm in failed_set else "已建组")
            self.table.blockSignals(False)
            self._append_log(f"完成：{result.message}")
            if result.save_error:
                QMessageBox.warning(self, "图层组已创建（保存提醒）", result.message)
            else:
                window = self.window()
                if hasattr(window, "show_toast"):
                    window.show_toast(result.message)
        else:
            self._append_log(f"失败：{result.message}")
            QMessageBox.warning(self, "建组失败", result.message)

    def export_jsx(self):
        names = self._selected_names()
        if not names:
            QMessageBox.information(self, "还没选组", "先勾选要建组的产品名。")
            return
        options = self._options()
        target = Path(psd_groups.script_dir()) / "build_groups_manual.jsx"
        content = psd_groups.build_jsx(
            names,
            log_path=Path(psd_groups.script_dir()) / "build_groups_manual.log",
            mode=options["mode"],
            file_path=options["file_path"],
            width=options["width"],
            height=options["height"],
            add_text=options["add_text"],
            reverse=options["reverse"],
            save=options["save"],
        )
        psd_groups.write_jsx(content, target)
        self._append_log(f"脚本已导出：{target}")
        reveal_file(str(target))

    def _append_log(self, text: str):
        if not text:
            return
        self.log.appendPlainText(text)
        self.log.verticalScrollBar().setValue(self.log.verticalScrollBar().maximum())
