# -*- coding: utf-8 -*-
"""一键归档页面：扫描 -> 预览计划 -> 执行整理 / 撤销（Stratus CRM 风格 + P1/P2 修复版）。

修复与优化亮点：
- P1 修复：消除硬编码的「G 盘规则」与「26年8月文件」文案，实时同步设置页归档目标路径、当前年月示例与可访问状态胶囊；
- P2 修复：当归档计划超过 500 项时，显式提示「当前预览前 500 项 / 执行覆盖全部 N 项」，并提供「显示全部 N 项」切换按钮；
- 接入 `EmptyStatePanel` 与 Stratus KPI 指标卡，空库状态清晰引导「开始扫描」。
"""
from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Qt, Signal
from PySide6.QtWidgets import (
    QFileDialog, QFrame, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QProgressBar,
    QPushButton, QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from .. import organizer
from ..repository import Repository
from .empty_state import EmptyStatePanel
from .layout import page_body
from . import styles as S
from .studio_kit import StudioMetricCard, StudioPageHeader, refresh_btn_icons, set_btn_icon

PREVIEW_LIMIT = 500


class _ScanSignals(QObject):
    progress = Signal(int, int)
    done = Signal(object)  # organizer.ScanResult
    failed = Signal(str)


class _ScanRunnable(QRunnable):
    def __init__(self, signals: _ScanSignals):
        super().__init__()
        self.signals = signals

    @staticmethod
    def _emit(sig, *args):
        try:
            sig.emit(*args)
        except RuntimeError:
            pass

    def run(self):
        try:
            result = organizer.scan(on_progress=lambda i, t: self._emit(self.signals.progress, i, t))
            self._emit(self.signals.done, result)
        except Exception as exc:
            self._emit(self.signals.failed, str(exc))


class _ApplySignals(QObject):
    progress = Signal(int, int)
    done = Signal(object)  # (organizer.ApplyReport, int, int)
    failed = Signal(str)


class _ApplyRunnable(QRunnable):
    def __init__(self, signals: _ApplySignals):
        super().__init__()
        self.signals = signals

    @staticmethod
    def _emit(sig, *args):
        try:
            sig.emit(*args)
        except RuntimeError:
            pass

    def run(self):
        try:
            report = organizer.apply_moves(
                on_progress=lambda i, t: self._emit(self.signals.progress, i, t)
            )
            cat_count, summary_count = 0, 0
            if report.moved:
                try:
                    cat_count, summary_count = organizer.post_process_month_folders(session_id=report.session_id)
                except Exception as exc:
                    report.failed.append(("归档后处理", str(exc)))
            self._emit(self.signals.done, (report, cat_count, summary_count))
        except Exception as exc:
            self._emit(self.signals.failed, str(exc))


def _stat_card(title: str, value: str, accent: bool = False, compact: bool = False) -> QFrame:
    card = QFrame()
    card.setObjectName("Surface")
    lay = QVBoxLayout(card)
    lay.setContentsMargins(18, 14, 18, 15)
    lay.setSpacing(6)
    head = QHBoxLayout()
    head.setSpacing(6)
    label = QLabel(title)
    label.setObjectName("Caption")
    head.addWidget(label)
    head.addStretch()
    pill = QLabel("")
    pill.hide()
    head.addWidget(pill)
    lay.addLayout(head)

    text = QLabel(value)
    text.setWordWrap(compact)
    lay.addWidget(text)
    card._value_label = text
    card._pill_label = pill
    card._accent = accent
    card._compact = compact
    _refresh_card_style(card)
    return card


def _refresh_card_style(card: QFrame) -> None:
    from .styles import _ACCENT, _DANGER, _SUCCESS, _TEXT_PRIMARY, _TEXT_SECONDARY
    if getattr(card, "_compact", False):
        card._value_label.setStyleSheet(
            f"font-size:12.5px;font-weight:600;color:{_TEXT_SECONDARY};background:transparent;border:0;"
        )
    else:
        color = _ACCENT if getattr(card, "_accent", False) else _TEXT_PRIMARY
        card._value_label.setStyleSheet(
            f"font-size:26px;font-weight:700;color:{color};"
            "background:transparent;border:0;letter-spacing:-0.02em;"
        )
    pill = getattr(card, "_pill_label", None)
    if pill is not None and pill.isVisible():
        ok = getattr(card, "_status_ok", True)
        fg = S._BADGE_IMAGE_FG if ok else S._BADGE_WORKORDER_FG
        bg = S._BADGE_IMAGE_BG if ok else S._BADGE_WORKORDER_BG
        pill.setStyleSheet(
            f"color:{fg};background:{bg};border:1px solid transparent;border-radius:8px;padding:1px 8px;font-size:10.5px;font-weight:700;"
        )


class OrganizerPage(QWidget):
    """一键归档：把散落的设计文件按归档目录年月文件夹与分类规则归位。"""

    def __init__(self, repository: Repository, thread_pool: QThreadPool, parent=None):
        super().__init__(parent)
        self.repository = repository
        self.thread_pool = thread_pool
        self.plan: organizer.ScanResult | None = None
        self._show_all_records: bool = False
        self._build_ui()
        self.refresh_dest_info()
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, self._load_cached_plan)

    def _load_cached_plan(self):
        if self.plan is not None:
            return
        cached = organizer.load_plan()
        if cached and cached.records:
            self._show_plan(cached, skip_dest_refresh=True)

    def refresh_theme(self):
        """刷新统计卡与空状态文字颜色以跟随新主题。"""
        self.empty_state.refresh_theme()
        if hasattr(self, "_page_header"):
            self._page_header.refresh_theme()
        refresh_btn_icons(self)
        for card in (self.card_total, self.card_source, self.card_size):
            card.refresh_theme()
        _refresh_card_style(self.card_dest)

    def refresh_dest_info(self):
        """同步最新的归档目标盘路径、动态年月示例及可访问状态（与设置页完全一致）。"""
        dest_desc = organizer.describe_dest()
        status_text, accessible = organizer.describe_dest_status()
        self.card_dest._value_label.setText(dest_desc)
        self.card_dest._value_label.setToolTip(f"当前归档根目录：{organizer.DEST_DRIVE}\n状态：{status_text}")
        self.card_dest._status_ok = accessible
        self.card_dest._pill_label.setText("已就绪" if accessible else "未连接")
        self.card_dest._pill_label.show()
        _refresh_card_style(self.card_dest)
        self.subtitle_label.setText(
            f"扫描桌面 / 下载 / 文档 / 图片中的散落设计文件，自动排除产品库与资产库，归入「{organizer.DEST_DRIVE}」下的年月与分类子文件夹（不改原文件名）"
        )

    def _build_ui(self):
        root = page_body(self, spacing=14, margins=(18, 8, 24, 18))

        self._page_header = StudioPageHeader(
            "archive", "智能归档", "SMART ARCHIVE", "正在检测归档目录…", tone="cyan"
        )
        self.subtitle_label = self._page_header.subtitle_label
        root.addWidget(self._page_header)

        # 统计卡片行
        stats_row = QHBoxLayout()
        stats_row.setSpacing(12)
        self.card_total = StudioMetricCard("待归档文件", "—", icon_name="archive", tone="indigo", compact=True)
        self.card_source = StudioMetricCard("设计源文件 (PSD/AI/CDR)", "—", icon_name="layers", tone="violet", compact=True)
        self.card_size = StudioMetricCard("预计归档体积", "—", icon_name="chart", tone="cyan", compact=True)
        self.card_dest = _stat_card("归档目标与规则示例", organizer.describe_dest(), compact=True)
        for c in (self.card_total, self.card_source, self.card_size):
            stats_row.addWidget(c, 1)
        stats_row.addWidget(self.card_dest, 2)
        root.addLayout(stats_row)

        # 预览范围提示条（当计划项 > 500 时出现，解决 P2 展示数量与执行数量不一致问题）
        self.limit_banner = QFrame()
        self.limit_banner.setObjectName("FilesBar")
        lb_lay = QHBoxLayout(self.limit_banner)
        lb_lay.setContentsMargins(14, 8, 14, 8)
        lb_lay.setSpacing(10)
        self.limit_label = QLabel("")
        self.limit_label.setObjectName("BodyLabel")
        lb_lay.addWidget(self.limit_label, 1)
        self.btn_toggle_all = QPushButton("加载全部计划项")
        self.btn_toggle_all.setObjectName("GhostAccentButton")
        self.btn_toggle_all.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_toggle_all.setFixedHeight(28)
        self.btn_toggle_all.clicked.connect(self._toggle_show_all)
        lb_lay.addWidget(self.btn_toggle_all)
        self.limit_banner.hide()
        root.addWidget(self.limit_banner)

        # 计划表格与空状态堆栈
        self.content_stack = QStackedWidget()
        self.empty_state = EmptyStatePanel("archive")
        self.empty_state.set_content(
            "扫描生成智能归档计划",
            "只读扫描桌面、下载、文档与图片目录中的散落设计稿（自动保护产品库与资产库目录），预览无误后再执行移动。",
            "开始扫描",
        )
        self.empty_state.action_button.clicked.connect(self.start_scan)
        self.content_stack.addWidget(self.empty_state)

        self.table_card = QFrame()
        self.table_card.setObjectName("TableCard")
        tc_lay = QVBoxLayout(self.table_card)
        tc_lay.setContentsMargins(10, 6, 10, 8)
        tc_lay.setSpacing(0)

        self.table = QTableWidget(0, 4)
        self.table.setObjectName("BorderlessTable")
        self.table.setHorizontalHeaderLabels(["文件名 / 文件夹", "分类规则", "目标年月", "原位置路径"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(1, 132)
        self.table.setColumnWidth(2, 100)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(40)
        self.table.setShowGrid(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(False)
        self.table.setItemDelegateForColumn(1, S.PillBadgeDelegate(self.table))
        tc_lay.addWidget(self.table, 1)
        self.content_stack.addWidget(self.table_card)
        root.addWidget(self.content_stack, 1)

        # 底部 ActionBar（统一 Studio Pro 操作栏风格 + 实时状态指示灯）
        from .studio_kit import StudioStatusDot

        action_bar = QFrame()
        action_bar.setObjectName("ActionBar")
        ab = QHBoxLayout(action_bar)
        ab.setContentsMargins(18, 12, 18, 12)
        ab.setSpacing(10)

        self._status_dot = StudioStatusDot("ready", action_bar)
        ab.addWidget(self._status_dot)

        self.status = QLabel("点击「开始扫描」生成整理计划（只读扫描，不会移动任何文件）")
        self.status.setObjectName("BodyLabel")
        self.status.setWordWrap(True)
        ab.addWidget(self.status, 1)

        self.progress = QProgressBar()
        self.progress.setVisible(False)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        self.progress.setMaximumWidth(220)
        ab.addWidget(self.progress)

        self.btn_scan = QPushButton(" 开始扫描")
        set_btn_icon(self.btn_scan, "search", None, 15)
        self.btn_scan.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_scan.setMinimumHeight(38)
        self.btn_scan.clicked.connect(self.start_scan)

        self.btn_apply = QPushButton(" 执行整理")
        self.btn_apply.setObjectName("PrimaryButton")
        set_btn_icon(self.btn_apply, "play", "#FFFFFF", 14)
        self.btn_apply.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_apply.setMinimumHeight(38)
        self.btn_apply.setEnabled(False)
        self.btn_apply.clicked.connect(self.confirm_apply)

        self.btn_undo = QPushButton(" 撤销上次整理")
        set_btn_icon(self.btn_undo, "undo", None, 14)
        self.btn_undo.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_undo.setMinimumHeight(38)
        self.btn_undo.clicked.connect(self.confirm_undo)

        self.btn_open = QPushButton(" 打开归档目录")
        set_btn_icon(self.btn_open, "folder", None, 15)
        self.btn_open.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_open.setMinimumHeight(38)
        self.btn_open.clicked.connect(self.open_dest)

        for b in (self.btn_scan, self.btn_apply, self.btn_undo, self.btn_open):
            ab.addWidget(b)
        root.addWidget(action_bar)

    def _toggle_show_all(self):
        if not self.plan or not self.plan.records:
            return
        self._show_all_records = not self._show_all_records
        self._populate_table(self.plan)

    def start_scan(self):
        self.refresh_dest_info()
        self.status.setText("正在扫描…（只读，不会移动任何文件）")
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        self._set_busy(True)
        signals = _ScanSignals(self)
        signals.progress.connect(self._on_progress)
        signals.done.connect(self._on_scan_done)
        signals.failed.connect(self._on_failed)
        self.thread_pool.start(_ScanRunnable(signals))

    def _set_busy(self, busy: bool):
        if hasattr(self, "_status_dot"):
            self._status_dot.set_state("busy" if busy else "ready")
        self.btn_scan.setEnabled(not busy)
        self.btn_undo.setEnabled(not busy)
        self.empty_state.action_button.setEnabled(not busy)
        self.btn_apply.setEnabled(not busy and bool(self.plan and self.plan.records))

    def _on_failed(self, message: str):
        self.progress.setVisible(False)
        self._set_busy(False)
        if hasattr(self, "_status_dot"):
            self._status_dot.set_state("error")
        self.status.setText(f"出错了：{message}")
        QMessageBox.warning(self, "操作失败", message)

    def _on_progress(self, current: int, total: int):
        if self.progress.maximum() == 0:
            self.progress.setRange(0, max(total, 1))
        self.progress.setValue(current)
        if total:
            self.status.setText(f"正在处理 {current}/{total}")

    def _on_scan_done(self, result: organizer.ScanResult):
        self.progress.setVisible(False)
        self._set_busy(False)
        self.plan = result
        self._show_all_records = False
        self._show_plan(result)

    def _populate_table(self, result: organizer.ScanResult):
        total = len(result.records)
        if total > PREVIEW_LIMIT:
            self.limit_banner.show()
            if self._show_all_records:
                shown_records = result.records
                self.limit_label.setText(
                    f"已展开显示全部 {total:,} 项计划（执行整理将移动全部 {total:,} 项）"
                )
                self.btn_toggle_all.setText(f"收起为前 {PREVIEW_LIMIT} 项")
            else:
                shown_records = result.records[:PREVIEW_LIMIT]
                self.limit_label.setText(
                    f"列表当前仅预览前 {PREVIEW_LIMIT} 项 · 完整计划共 {total:,} 项（执行整理将覆盖全部 {total:,} 项）"
                )
                self.btn_toggle_all.setText(f"显示全部 {total:,} 项")
        else:
            self.limit_banner.hide()
            shown_records = result.records

        self.table.setUpdatesEnabled(False)
        try:
            self.table.setRowCount(len(shown_records))
            for row, rec in enumerate(shown_records):
                name_item = QTableWidgetItem(os.path.basename(rec.src))
                name_item.setToolTip(f"目标路径：{rec.dst}")
                self.table.setItem(row, 0, name_item)
                self.table.setItem(row, 1, QTableWidgetItem(rec.category))
                self.table.setItem(row, 2, QTableWidgetItem(rec.month))
                self.table.setItem(row, 3, QTableWidgetItem(rec.src))
        finally:
            self.table.setUpdatesEnabled(True)

    def _show_plan(self, result: organizer.ScanResult, *, skip_dest_refresh: bool = False):
        if not skip_dest_refresh:
            self.refresh_dest_info()
        counts = result.count_by_category()
        source_count = sum(counts.get(c, 0) for c in ("源文件", "设计源文件"))
        self.card_total.set_value(str(result.total))
        self.card_size.set_value(organizer.fmt_size(result.total_bytes))
        self.card_source.set_value(str(source_count))

        self._populate_table(result)

        if result.total == 0:
            self.content_stack.setCurrentWidget(self.empty_state)
            self.empty_state.set_content(
                "没有发现待归档的散落设计稿",
                "桌面、下载、文档与图片目录目前已整洁有序（已配置的产品库与资产库目录受路径边界保护不会被搬移）。",
                "重新扫描",
            )
            self.status.setText("没有发现需要归档的设计文件")
            self.btn_apply.setEnabled(False)
        else:
            self.content_stack.setCurrentWidget(self.table_card)
            shown_note = (
                f"（列表展示前 {PREVIEW_LIMIT} 项，执行将覆盖全部 {result.total} 项）"
                if result.total > PREVIEW_LIMIT and not self._show_all_records
                else ""
            )
            self.status.setText(
                f"共 {result.total} 项（{organizer.fmt_size(result.total_bytes)}）{shown_note}："
                f"散文件按修改时间归入「{organizer.DEST_DRIVE}」年月分类子夹；项目夹整体保留；确认无误后点「执行整理」。"
            )
            self.btn_apply.setEnabled(True)

    def _ensure_dest_accessible(self) -> bool:
        """若当前归档目标盘不可访问（如换电脑无 G 盘或未插移动硬盘），引导用户先选一个有效目录。"""
        if organizer.is_dest_accessible():
            return True
        reply = QMessageBox.question(
            self,
            "归档位置不可访问",
            f"当前设定的归档位置「{organizer.DEST_DRIVE}」在本机无法访问（可能未插移动硬盘或盘符不同）。\n\n"
            "是否立即选择一个新的归档目标文件夹？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return False
        selected = QFileDialog.getExistingDirectory(self, "选择归档目标文件夹", str(Path.home()))
        if not selected:
            return False
        self.repository.set_archive_dest(selected)
        organizer.set_dest_drive(selected)
        self.refresh_dest_info()
        return True

    def confirm_apply(self):
        if not self.plan or not self.plan.records:
            return
        if not self._ensure_dest_accessible():
            return
        first_dst = self.plan.records[0].dst
        if not first_dst.lower().startswith(str(organizer.DEST_DRIVE).rstrip("\\/").lower()):
            self.start_scan()
            QMessageBox.information(
                self, "归档位置已变更", "归档目标位置已更新，正在按新位置重新生成归档计划，请扫描完成后再次点「执行整理」。"
            )
            return
        box = QMessageBox(self)
        box.setWindowTitle("确认整理")
        box.setText(
            f"即将把全部 {self.plan.total} 项移入归档目录（年月文件夹 + 分类子文件夹）：\n"
            f"{organizer.DEST_DRIVE}\n\n"
            "· 散文件自动归入分类子夹（设计源文件/图片/文档/压缩包等）\n"
            "· 你创建的文件夹整体保留，不拆分\n"
            "· 移动完成后仅更新本次涉及月份的「归档汇总.txt」\n"
            "· 只移动、不删除，支持一键完整撤销（含后处理与汇总）\n\n确定执行吗？"
        )
        yes = box.addButton("执行", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("再看看", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is not yes:
            return
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        self._set_busy(True)
        self.status.setText("正在整理并生成归档汇总…每批 10 个文件并逐一校验")
        signals = _ApplySignals(self)
        signals.progress.connect(self._on_progress)
        signals.done.connect(self._on_apply_done)
        signals.failed.connect(self._on_failed)
        self.thread_pool.start(_ApplyRunnable(signals))

    def _on_apply_done(self, payload):
        if isinstance(payload, tuple):
            report, cat_count, summary_count = payload
        else:
            report, cat_count, summary_count = payload, 0, 0
        self.progress.setVisible(False)
        self._set_busy(False)
        self.btn_apply.setEnabled(False)
        self.refresh_dest_info()
        if report.failed:
            detail = "\n".join(f"{p} ({err})" for p, err in report.failed[:5])
            more = f"\n… 等共 {len(report.failed)} 个失败" if len(report.failed) > 5 else ""
            self.status.setText(f"整理完成：成功 {report.moved} 个，失败 {len(report.failed)} 个")
            QMessageBox.warning(
                self, "部分失败",
                f"成功移动 {report.moved} 个文件。\n\n失败的文件：\n{detail}{more}",
            )
        else:
            self.status.setText(
                f"整理完成：移动 {report.moved} 个条目，更新 {summary_count} 份月份归档汇总"
            )

    def confirm_undo(self):
        box = QMessageBox(self)
        box.setWindowTitle("撤销整理")
        box.setText("将把上次「执行整理」移动的所有文件/文件夹及后处理变更完整还原至初始位置。\n确定继续吗？")
        yes = box.addButton("撤销", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is not yes:
            return
        failures = []
        try:
            restored = organizer.undo_last(on_error=lambda path, reason: failures.append((path, reason)))
        except Exception as exc:
            self._on_failed(str(exc))
            return
        if failures:
            self.status.setText(f"已还原 {restored} 项，另有 {len(failures)} 项未完成，可重试撤销。")
            detail = "\n".join(f"{path}：{reason}" for path, reason in failures[:5])
            QMessageBox.warning(self, "撤销未完成", detail + "\n未完成动作已保留，可解决冲突后再次撤销。")
        else:
            self.status.setText(f"已还原 {restored} 项到原位置。")

    def open_dest(self):
        if not self._ensure_dest_accessible():
            return
        path = str(organizer.DEST_DRIVE)
        try:
            os.makedirs(path, exist_ok=True)
            from ..preview import reveal_file
            reveal_file(path)
        except OSError as exc:
            QMessageBox.warning(self, "无法打开归档目录", f"无法访问归档目录 {path}：\n{exc}")
