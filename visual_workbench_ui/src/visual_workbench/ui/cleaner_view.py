# -*- coding: utf-8 -*-
"""工单清洗页：清理 xlsx / xlsm 单元格内的特殊符号（Windows 非法字符/零宽字符等）。

修复与优化亮点：
- P0 修复：默认勾选「清理前备份 .bak」，且对 .xlsm 自动启用 keep_vba 保护与强制备份；
- P1 修复：批量扫描/清理时单文件异常隔离，某个文件出错不会丢失其他已处理文件的结果，并逐文件展示成功与失败原因；
- P2 修复：未添加文件时主按钮「扫描预览」置灰禁用，右侧使用可执行的 `EmptyStatePanel` 居中引导选择文件；
- 修复 `_DropZone` 内边距与高度，杜绝高分屏或小窗口下三行文字纵向裁切重叠。
"""
from __future__ import annotations

import os

from PySide6.QtCore import QSize, Qt, QThread, Signal
from PySide6.QtGui import QBrush
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QFileDialog, QFrame, QHBoxLayout,
    QHeaderView, QLabel, QMessageBox, QProgressBar, QPushButton,
    QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..cleaner_core import RULES, clean_workbook, scan_workbook
from .empty_state import EmptyStatePanel
from .icons import icon as painted_icon, to_qcolor
from .layout import page_body
from . import styles as S
from .styles import cleaner_badge_colors

_RULE_SHORT = {
    "win_illegal": "Windows 非法字符",
    "fullwidth": "全角转半角",
    "zero_width": "零宽/不可见字符",
    "control": "控制字符",
    "variation": "emoji 变体符",
    "ooxml_escape": "OOXML 转义",
    "trim": "首尾空格",
    "emoji": "emoji 表情",
    "dingbat": "对勾 / 叉号类符号",
}


def _hint_label(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setObjectName("HintLabel")
    lbl.setWordWrap(True)
    return lbl


def _badge(rule_id: str, count: int) -> QLabel:
    bg, fg = cleaner_badge_colors(rule_id)
    name = _RULE_SHORT.get(rule_id, rule_id)
    lbl = QLabel(f" {name} ×{count} ")
    lbl.setProperty("rule_id", rule_id)
    lbl.setFixedHeight(22)
    lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lbl.setStyleSheet(
        f"background:{bg};color:{fg};font-size:11px;font-weight:700;"
        "border:1px solid transparent;border-radius:11px;padding:0 9px;"
    )
    return lbl


class CleanerWorker(QThread):
    """后台工作线程：按单文件隔离异常，保留并回传所有已处理文件的结果。"""

    finished_ok = Signal(dict)
    failed = Signal(str)
    progress = Signal(str)

    def __init__(self, mode: str, files: list[str], rules: set, do_backup: bool = True):
        super().__init__()
        self.mode = mode  # "scan" | "clean"
        self.files = list(files)
        self.rules = set(rules)
        self.do_backup = do_backup
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        all_results = []
        try:
            for i, f in enumerate(self.files):
                if self._cancel:
                    break
                self.progress.emit(f"({i + 1}/{len(self.files)}) {os.path.basename(f)}")
                try:
                    if self.mode == "scan":
                        res = scan_workbook(f, self.rules)
                        res["error"] = None
                        all_results.append(res)
                    else:
                        res = clean_workbook(f, self.rules, backup=self.do_backup)
                        res["error"] = None
                        all_results.append(res)
                except Exception as file_exc:  # noqa: BLE001 - 单文件异常隔离，保留前序已处理结果
                    all_results.append({
                        "file": f,
                        "results": [],
                        "total_text_cells": 0,
                        "dirty_cells": 0,
                        "changed": False,
                        "hits": 0,
                        "backup": None,
                        "error": str(file_exc),
                    })
            self.finished_ok.emit({"mode": self.mode, "files": all_results})
        except Exception as e:  # noqa: BLE001
            import traceback
            self.failed.emit(f"{e}\n\n{traceback.format_exc()}")


class _DropZone(QFrame):
    """高精制图点阵拖拽区：点击选择 / 拖拽放入 .xlsx / .xlsm。"""

    filesAdded = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        from .studio_kit import StudioDropZone

        self.setObjectName("DropZone")
        self.setStyleSheet("background: transparent; border: 0;")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self._zone = StudioDropZone(
            "把运营工单 xlsx / xlsm 拖到这里，或点击选择文件",
            "支持多选与拖拽追加 · 自动保护公式与 VBA 宏 · 默认开启备份",
            icon_name="cleaner",
            tone="cyan",
            formats=(".XLSX", ".XLSM"),
            extensions=(".xlsx", ".xlsm"),
            height=104,
        )
        self._zone.filesDropped.connect(self.filesAdded.emit)
        self._zone.clicked.connect(self._browse)
        lay.addWidget(self._zone)

    def refresh_theme(self):
        self._zone.update()

    def _browse(self):
        files, _ = QFileDialog.getOpenFileNames(
            self, "选择要清理的 Excel 工单文件", "", "Excel 文件 (*.xlsx *.xlsm)"
        )
        if files:
            self.filesAdded.emit(files)


class CleanerPage(QWidget):
    """xlsx / xlsm 特殊符号清理 —— 工作台内嵌页面。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.worker: CleanerWorker | None = None
        self._files: list[str] = []
        self.setAcceptDrops(True)
        self._build_ui()

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        paths = [
            url.toLocalFile() for url in event.mimeData().urls()
            if url.toLocalFile().lower().endswith((".xlsx", ".xlsm"))
            and os.path.exists(url.toLocalFile())
        ]
        if paths:
            self._add_files(paths)

    def _build_ui(self):
        from .studio_kit import StudioPageHeader, make_section_header, set_btn_icon

        root = page_body(self, spacing=14, margins=(18, 8, 24, 18))

        self._page_header = StudioPageHeader(
            "cleaner",
            "工单清洗",
            "XLSX CLEANER",
            "自动定位并剥离 Excel 工单中的文件名非法字符、零宽隐形符与控制字符 · 默认安全备份",
            tone="cyan",
        )
        root.addWidget(self._page_header)

        self.drop_zone = _DropZone()
        self.drop_zone.filesAdded.connect(self._add_files)
        root.addWidget(self.drop_zone)

        # 已选文件条
        self.files_bar = QFrame()
        self.files_bar.setObjectName("FilesBar")
        files_lay = QHBoxLayout(self.files_bar)
        files_lay.setContentsMargins(14, 8, 14, 8)
        files_lay.setSpacing(10)
        self.files_label = QLabel()
        self.files_label.setObjectName("BodyLabel")

        add_more_btn = QPushButton("  继续添加")
        add_more_btn.setObjectName("GhostAccentButton")
        add_more_btn.setIcon(painted_icon("plus", S._ACCENT, 13))
        add_more_btn.setIconSize(QSize(13, 13))
        add_more_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        add_more_btn.setFixedHeight(28)
        add_more_btn.clicked.connect(self._pick_more_files)
        self._add_more_btn = add_more_btn

        clear_btn = QPushButton(" 清空")
        clear_btn.setObjectName("GhostButton")
        set_btn_icon(clear_btn, "trash", None, 13)
        clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_btn.setFixedHeight(28)
        clear_btn.clicked.connect(self._clear_files)

        files_lay.addWidget(self.files_label, 1)
        files_lay.addWidget(add_more_btn)
        files_lay.addWidget(clear_btn)
        self.files_bar.hide()
        root.addWidget(self.files_bar)

        # ── 主体：左规则（窄）+ 右结果表（宽）──
        mid = QHBoxLayout()
        mid.setSpacing(14)

        rule_card = QFrame()
        rule_card.setObjectName("GlassCard")
        rule_card.setFixedWidth(252)
        rv = QVBoxLayout(rule_card)
        rv.setContentsMargins(18, 16, 18, 14)
        rv.setSpacing(8)
        r_head, _rb, _rl = make_section_header("sliders", "清理规则", "cyan")
        r_head.addStretch()
        rv.addLayout(r_head)
        self.rule_checks: dict[str, QCheckBox] = {}
        for rid, name, default, desc, *_ in RULES:
            cb = QCheckBox(name)
            cb.setChecked(default)
            cb.setToolTip(desc)
            cb.setToolTipDuration(8000)
            cb.toggled.connect(self._update_rule_summary)
            self.rule_checks[rid] = cb
            rv.addWidget(cb)
        rv.addSpacing(6)
        self.backup_check = QCheckBox("清理前自动备份 .bak")
        self.backup_check.setChecked(True)  # P0 修复：默认开启备份
        self.backup_check.setToolTip("勾选后清理前会自动生成同目录 .bak 备份文件（.xlsm 宏工作簿始终强制备份）")
        rv.addWidget(self.backup_check)
        rv.addStretch()
        self.rule_summary = _hint_label("")
        rv.addWidget(self.rule_summary)
        mid.addWidget(rule_card)

        result_card = QFrame()
        result_card.setObjectName("GlassCard")
        pv = QVBoxLayout(result_card)
        pv.setContentsMargins(14, 12, 14, 12)
        pv.setSpacing(8)

        self.result_stack = QStackedWidget()
        self.empty_panel = EmptyStatePanel("cleaner", frameless=True)
        self.empty_panel.action_button.clicked.connect(self._on_empty_action)

        self.table = QTableWidget(0, 4)
        self.table.setObjectName("BorderlessTable")
        self.table.setHorizontalHeaderLabels(["位置 / 文件", "原始内容", "清理后", "命中规则 / 状态"])
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(42)
        self.table.setItemDelegateForColumn(3, S.PillBadgeDelegate(self.table, color_fn=lambda _t: (S._BADGE_WORKORDER_BG, S._BADGE_WORKORDER_FG)))
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(False)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.result_stack.addWidget(self.empty_panel)
        self.result_stack.addWidget(self.table)
        pv.addWidget(self.result_stack)

        self.result_summary = _hint_label("")
        self.result_summary.hide()
        pv.addWidget(self.result_summary)
        mid.addWidget(result_card, 1)
        root.addLayout(mid, stretch=1)

        # ── 底部固定操作栏 ──
        from .studio_kit import StudioStatusDot
        action_bar = QFrame()
        action_bar.setObjectName("ActionBar")
        ab = QHBoxLayout(action_bar)
        ab.setContentsMargins(18, 12, 18, 12)
        ab.setSpacing(10)
        self._status_dot = StudioStatusDot("ready", action_bar)
        ab.addWidget(self._status_dot)
        self.progress = QProgressBar()
        self.progress.setMaximum(1)
        self.progress.setValue(0)
        self.progress.setMaximumHeight(6)
        self.progress.setTextVisible(False)
        self.status_label = QLabel("准备就绪 —— 拖入工单文件开始")
        self.status_label.setObjectName("BodyLabel")
        ab.addWidget(self.status_label, 1)
        ab.addWidget(self.progress, 1)
        self.progress.hide()

        self.btn_scan = QPushButton("  扫描预览")
        self.btn_scan.setIcon(painted_icon("search", S._TEXT_SECONDARY, 16))
        self.btn_scan.setIconSize(QSize(16, 16))
        self.btn_scan.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_scan.setMinimumHeight(40)
        self.btn_scan.setEnabled(False)
        self.btn_scan.clicked.connect(self._start_scan)

        self.btn_clean = QPushButton("  一键清理")
        self.btn_clean.setObjectName("PrimaryButton")
        self.btn_clean.setIcon(painted_icon("cleaner", "#FFFFFF", 16))
        self.btn_clean.setIconSize(QSize(16, 16))
        self.btn_clean.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clean.setMinimumHeight(40)
        self.btn_clean.setEnabled(False)
        self.btn_clean.clicked.connect(self._start_clean)
        ab.addWidget(self.btn_scan)
        ab.addWidget(self.btn_clean)
        root.addWidget(action_bar)

        self._update_rule_summary()
        self._update_empty_state()

    def _on_empty_action(self):
        if self._files:
            self._start_scan()
        else:
            self._pick_more_files()

    def _update_empty_state(self, custom_title: str = "", custom_detail: str = ""):
        has_files = bool(self._files)
        self.btn_scan.setEnabled(has_files)
        if custom_title:
            self.empty_panel.set_content(
                custom_title,
                custom_detail,
                "扫描预览" if has_files else "选择工单文件",
            )
        elif has_files:
            self.empty_panel.set_content(
                f"已就绪（共 {len(self._files)} 个工单文件）",
                "点击下方「扫描预览」，工作台会列出所有包含非法符号或零宽字符的单元格供你核对。",
                "开始扫描预览",
            )
        else:
            self.empty_panel.set_content(
                "添加 Excel 工单文件开始检查",
                "选择或拖入 .xlsx / .xlsm 文件，自动定位 Windows 文件名非法字符与零宽隐形脏字符。",
                "选择工单文件",
            )

    def _pick_more_files(self):
        files, _ = QFileDialog.getOpenFileNames(
            self, "选择要追加的 Excel 文件", "", "Excel 文件 (*.xlsx *.xlsm)"
        )
        if files:
            self._add_files(files)

    def _add_files(self, paths: list[str]):
        existing = self._get_files()
        added = 0
        for p in paths:
            p = os.path.normpath(p)
            if p not in existing:
                self._files.append(p)
                existing.append(p)
                added += 1
        if added:
            self._sync_files_bar()
            self._set_status(f"已选 {len(self._files)} 个文件（新增 {added} 个），点「扫描预览」开始检查")
            self.table.setRowCount(0)
            self.result_stack.setCurrentIndex(0)
            self._update_empty_state()

    def _sync_files_bar(self):
        n = len(self._files)
        if n == 0:
            self.files_bar.hide()
            self.drop_zone.show()
            return
        self.drop_zone.hide()
        self.files_bar.show()
        if n == 1:
            self.files_label.setText(os.path.basename(self._files[0]))
            self.files_label.setToolTip(self._files[0])
        else:
            total = "、".join(os.path.basename(f) for f in self._files[:3])
            more = f" 等 {n} 个文件" if n > 3 else ""
            self.files_label.setText(f"{total}{more}")
            self.files_label.setToolTip("\n".join(self._files))

    def _clear_files(self):
        self._files.clear()
        self._sync_files_bar()
        self.table.setRowCount(0)
        self.result_stack.setCurrentIndex(0)
        self.result_summary.hide()
        self.btn_clean.setEnabled(False)
        self._set_status("准备就绪 —— 拖入工单文件开始")
        self._update_empty_state()

    def _get_files(self) -> list[str]:
        return list(self._files)

    def _get_rules(self) -> set:
        return {rid for rid, cb in self.rule_checks.items() if cb.isChecked()}

    def _update_rule_summary(self):
        enabled = self._get_rules()
        order = [rule[0] for rule in RULES]
        names = [_RULE_SHORT.get(r, r) for r in order if r in enabled]
        self.rule_summary.setText("已启用：" + ("、".join(names) if names else "无"))

    def _set_status(self, text: str):
        self.status_label.setText(text)

    def _set_busy(self, busy: bool, text: str = ""):
        if hasattr(self, "_status_dot"):
            self._status_dot.set_state("busy" if busy else "ready")
        self.btn_scan.setEnabled(not busy and bool(self._files))
        self.btn_clean.setEnabled(not busy and self.table.rowCount() > 0)
        self.drop_zone.setEnabled(not busy)
        self.progress.setVisible(busy)
        self._set_status(text or "准备就绪")

    def _start_scan(self):
        files = self._get_files()
        if not files:
            QMessageBox.information(self, "提示", "请先拖入 xlsx / xlsm 文件")
            return
        self.table.setRowCount(0)
        self.result_stack.setCurrentIndex(0)
        self._run_worker("scan", files)

    def _start_clean(self):
        files = self._get_files()
        if not files:
            return
        if self.table.rowCount() == 0:
            ret = QMessageBox.question(
                self, "确认", "还没有扫描预览。建议先扫描确认要清理的内容。\n是否直接清理？"
            )
            if ret != QMessageBox.StandardButton.Yes:
                return
        do_backup = self.backup_check.isChecked()
        has_xlsm = any(f.lower().endswith(".xlsm") for f in files)
        if do_backup:
            tip = "会先在同目录生成 .bak 备份文件，并通过临时文件验证后原子替换"
        elif has_xlsm:
            tip = "检测到含 .xlsm 宏工作簿，将为 .xlsm 强制生成 .bak 备份并保留 VBA 宏"
        else:
            tip = "未勾选备份（仍采用同目录临时文件验证后原子替换）"
        ret = QMessageBox.question(
            self, "确认清理", f"将对 {len(files)} 个文件执行清理，{tip}。\n继续？"
        )
        if ret != QMessageBox.StandardButton.Yes:
            return
        self._run_worker("clean", files, do_backup)

    def _run_worker(self, mode: str, files: list[str], do_backup: bool = True):
        self._set_busy(True, f"处理中…（0/{len(files)}）")
        self.progress.setMaximum(len(files))
        self.progress.setValue(0)
        worker = CleanerWorker(mode, files, self._get_rules(), do_backup)
        worker.setParent(self)
        self.worker = worker
        worker.progress.connect(self._on_progress)
        worker.finished_ok.connect(self._on_done)
        worker.failed.connect(self._on_fail)
        worker.finished.connect(lambda w=worker: self._cleanup_worker(w))
        worker.start()

    def _cleanup_worker(self, worker: CleanerWorker):
        if self.worker is worker:
            self.worker = None
        worker.deleteLater()

    def _on_progress(self, text: str):
        self._set_status(f"处理中… {text}")
        self.progress.setValue(self.progress.value() + 1)

    def _on_done(self, payload: dict):
        mode = payload["mode"]
        files = payload["files"]
        error_files = [r for r in files if r.get("error")]
        ok_files = [r for r in files if not r.get("error")]

        if mode == "scan":
            total_hits = 0
            ok_brush = QBrush(to_qcolor(S._SUCCESS))
            err_brush = QBrush(to_qcolor(S._DANGER))
            for r in files:
                if r.get("error"):
                    row = self.table.rowCount()
                    self.table.insertRow(row)
                    self.table.setItem(row, 0, QTableWidgetItem(f"{os.path.basename(r['file'])} · 读取失败"))
                    err_item = QTableWidgetItem(r["error"])
                    err_item.setForeground(err_brush)
                    self.table.setItem(row, 1, err_item)
                    self.table.setItem(row, 2, QTableWidgetItem("—"))
                    self.table.setItem(row, 3, QTableWidgetItem("异常隔离"))
                    continue
                total_hits += len(r["results"])
                for item in r["results"]:
                    row = self.table.rowCount()
                    self.table.insertRow(row)
                    self.table.setItem(row, 0, QTableWidgetItem(
                        f"{os.path.basename(r['file'])} · {item['sheet']}!{item['cell']}"
                    ))
                    self.table.setItem(row, 1, QTableWidgetItem(item["original"]))
                    clean_item = QTableWidgetItem(item["cleaned"])
                    clean_item.setForeground(ok_brush)
                    self.table.setItem(row, 2, clean_item)

                    wrap = QWidget()
                    wrap.setStyleSheet("background: transparent; border: 0;")
                    wl = QHBoxLayout(wrap)
                    wl.setContentsMargins(6, 0, 6, 0)
                    wl.setSpacing(6)
                    wl.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
                    for rid, _name, n in item["changes"][:3]:
                        wl.addWidget(_badge(rid, n))
                    if len(item["changes"]) > 3:
                        more = QLabel(f"+{len(item['changes']) - 3}")
                        more.setObjectName("HintLabel")
                        wl.addWidget(more)
                    wl.addStretch()
                    self.table.setRowHeight(row, 42)
                    self.table.setCellWidget(row, 3, wrap)

            show_table = (total_hits > 0) or bool(error_files)
            self.result_stack.setCurrentIndex(1 if show_table else 0)
            if not show_table:
                self._update_empty_state(
                    "扫描完成 · 文件非常干净 ✓",
                    f"已检查全部 {len(ok_files)} 个文件，未发现任何需要清理的非法符号或零宽字符。",
                )
            self.result_summary.show()
            err_note = f"（另有 {len(error_files)} 个文件读取失败）" if error_files else ""
            self.result_summary.setText(
                f"共扫描 {len(files)} 个文件：成功 {len(ok_files)} 个，发现 {total_hits} 处待清理{err_note}"
            )
            self.btn_clean.setEnabled(total_hits > 0)
            self._set_status(
                f"扫描完成：{total_hits} 处待清理{err_note}"
                + ("，确认无误后点「一键清理」" if total_hits else "")
            )
        else:
            total = sum(r.get("hits", 0) for r in ok_files)
            backups = [r["backup"] for r in ok_files if r.get("backup")]
            msg = f"清理完成：成功处理 {len(ok_files)}/{len(files)} 个文件，共替换 {total} 处"
            if backups:
                msg += f"，已生成 {len(backups)} 个 .bak 备份"
            if error_files:
                msg += f"；失败 {len(error_files)} 个文件"

            # 组装逐文件状态明细（P1 修复：即使部分文件失败，也完整展示每个文件的处理结果）
            detail_lines = [msg, ""]
            for r in files:
                fname = os.path.basename(r["file"])
                if r.get("error"):
                    detail_lines.append(f"✕ {fname}：失败（{r['error']}）")
                elif r.get("changed"):
                    bak_note = f" · 备份：{os.path.basename(r['backup'])}" if r.get("backup") else ""
                    detail_lines.append(f"✓ {fname}：已修正 {r.get('hits', 0)} 处{bak_note}")
                else:
                    detail_lines.append(f"○ {fname}：无需修改（0 处命中）")

            self.result_summary.show()
            self.result_summary.setText(msg)
            self._set_status(msg)
            if error_files:
                QMessageBox.warning(self, "清理结果（含部分异常）", "\n".join(detail_lines))
            else:
                QMessageBox.information(self, "清理完成", "\n".join(detail_lines))
            self.table.setRowCount(0)
            self.result_stack.setCurrentIndex(0)
            self._update_empty_state(
                "清理已完成 ✓",
                "你可以继续拖入下一批工单文件，或重新调整规则后再次扫描。",
            )
            self.btn_clean.setEnabled(False)
        self._set_busy(False, self.status_label.text())

    def _on_fail(self, err: str):
        self._set_busy(False, "出错了")
        self.progress.setValue(0)
        QMessageBox.critical(self, "处理失败", err[:2000])

    def refresh_theme(self):
        """主题切换时同步图标、拖拽区、空状态、表格清理色与规则徽章。"""
        from .studio_kit import refresh_btn_icons
        if hasattr(self, "_page_header"):
            self._page_header.refresh_theme()
        refresh_btn_icons(self)
        self.drop_zone.refresh_theme()
        self.empty_panel.refresh_theme()
        self.btn_scan.setIcon(painted_icon("search", S._TEXT_SECONDARY, 16))
        self.btn_clean.setIcon(painted_icon("cleaner", "#FFFFFF", 16))
        self._add_more_btn.setIcon(painted_icon("plus", S._ACCENT, 13))
        ok_brush = QBrush(to_qcolor(S._SUCCESS))
        for row in range(self.table.rowCount()):
            clean_item = self.table.item(row, 2)
            if clean_item is not None and clean_item.text() != "—":
                clean_item.setForeground(ok_brush)
            wrap = self.table.cellWidget(row, 3)
            if wrap is not None:
                for lbl in wrap.findChildren(QLabel):
                    rid = lbl.property("rule_id")
                    if rid:
                        bg, fg = cleaner_badge_colors(str(rid))
                        lbl.setStyleSheet(
                            f"background:{bg};color:{fg};font-size:11px;font-weight:700;"
                            "border:1px solid transparent;border-radius:11px;padding:0 9px;"
                        )
