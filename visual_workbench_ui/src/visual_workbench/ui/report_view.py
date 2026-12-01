from __future__ import annotations

from datetime import date, timedelta

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QBrush, QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QTextCursor,
)
from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QMessageBox,
    QPushButton, QSpinBox, QStackedWidget, QTextEdit, QVBoxLayout, QWidget,
)

from ..models import MonthlyEvaluation
from ..reports import (
    generate_monthly_from_weeks,
    generate_weekly_text,
    week_bounds,
    weeks_in_month,
)
from ..repository import Repository
from .icons import icon as painted_icon
from .layout import page_body
from . import styles as S
from .studio_kit import StudioPageHeader, refresh_btn_icons, set_btn_icon
from .styles import (
    to_qcolor as _to_color,
)
from .task_view import StatCard

TREND_WEEKS = 12


class _TrendBarChart(QWidget):
    """旗舰级发光柱线组合图表（带柱体生长缓动 + 霓虹双描边平滑曲线 + 面积渐变 + HUD 悬浮窗）。"""

    def __init__(self, parent=None):
        import os
        from PySide6.QtCore import QEasingCurve, QVariantAnimation

        super().__init__(parent)
        self._data: list[tuple[date, int]] = []
        self._hover_idx: int = -1
        self._grow_t: float = 1.0
        self._offscreen = os.environ.get("QT_QPA_PLATFORM") == "offscreen"
        self.setMouseTracking(True)
        self.setMinimumHeight(260)

        self._grow_anim = QVariantAnimation(self)
        self._grow_anim.setDuration(280)
        self._grow_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._grow_anim.valueChanged.connect(self._on_grow_tick)

    def _on_grow_tick(self, val) -> None:
        self._grow_t = float(val)
        self.update()

    def set_data(self, data: list[tuple[date, int]]) -> None:
        changed = data != self._data
        self._data = list(data)
        self._hover_idx = -1
        if changed and not self._offscreen and self.isVisible():
            self._grow_anim.stop()
            self._grow_t = 0.0
            self._grow_anim.setStartValue(0.0)
            self._grow_anim.setEndValue(1.0)
            self._grow_anim.start()
        else:
            self._grow_t = 1.0
            self.update()

    def leaveEvent(self, event):
        if self._hover_idx != -1:
            self._hover_idx = -1
            self.update()
        super().leaveEvent(event)

    def mouseMoveEvent(self, event):
        idx = self._bar_index_at(event.position())
        if idx != self._hover_idx:
            self._hover_idx = idx
            self.update()
        super().mouseMoveEvent(event)

    def _plot_rect(self) -> QRectF:
        return QRectF(44, 24, max(100, self.width() - 64), max(80, self.height() - 62))

    def _bar_index_at(self, pos: QPointF) -> int:
        if not self._data:
            return -1
        plot = self._plot_rect()
        if not plot.contains(pos):
            return -1
        slot_w = plot.width() / len(self._data)
        idx = int((pos.x() - plot.left()) / slot_w)
        return idx if 0 <= idx < len(self._data) else -1

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self._data:
            p.end()
            return

        plot = self._plot_rect()
        counts = [c for _, c in self._data]
        max_val = max(4, max(counts) + 1)
        dark = S.get_theme() == "dark"

        muted = _to_color(S._TEXT_TERTIARY)
        grid_color = _to_color(S._BORDER_LIGHT)
        f_axis = QFont()
        f_axis.setPixelSize(11)
        p.setFont(f_axis)

        steps = 4
        for step in range(steps + 1):
            ratio = step / steps
            y = plot.bottom() - ratio * plot.height()
            val = int(round(ratio * max_val))
            pen = QPen(grid_color, 1.0, Qt.PenStyle.DashLine if step > 0 else Qt.PenStyle.SolidLine)
            p.setPen(pen)
            p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            p.setPen(muted)
            p.drawText(
                QRectF(4, y - 9, plot.left() - 10, 18),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                str(val),
            )

        n = len(self._data)
        slot_w = plot.width() / n
        bar_w = min(34.0, max(12.0, slot_w * 0.48))
        accent = _to_color(S._ACCENT)
        peak_c = QColor("#818CF8" if dark else "#4338CA")
        best_val = max(counts) if counts else 0

        # 收集趋势曲线顶点（克制单色阶柱状图 + 平滑趋势折线）
        curve_points: list[QPointF] = []

        for i, (start_day, count) in enumerate(self._data):
            cx = plot.left() + (i + 0.5) * slot_w
            hovered = i == self._hover_idx
            is_peak = count > 0 and count == best_val

            if hovered:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(255, 255, 255, 10) if dark else QColor(15, 23, 42, 7))
                p.drawRoundedRect(
                    QRectF(plot.left() + i * slot_w + 3, plot.top(), slot_w - 6, plot.height()),
                    10, 10,
                )

            if count > 0:
                bh = max(8.0, (count / max_val) * plot.height() * self._grow_t)
                bar_rect = QRectF(cx - bar_w / 2, plot.bottom() - bh, bar_w, bh)
                curve_points.append(QPointF(cx, bar_rect.top()))

                grad = QLinearGradient(bar_rect.topLeft(), bar_rect.bottomLeft())
                if is_peak or hovered:
                    grad.setColorAt(0.0, peak_c)
                    grad.setColorAt(1.0, QColor(accent.red(), accent.green(), accent.blue(), 175))
                else:
                    grad.setColorAt(0.0, QColor(accent.red(), accent.green(), accent.blue(), 215))
                    grad.setColorAt(1.0, QColor(accent.red(), accent.green(), accent.blue(), 110))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(grad)
                p.drawRoundedRect(bar_rect, 7.5, 7.5)

                # 顶部微高光帽
                cap_r = QRectF(bar_rect.left() + 3.0, bar_rect.top() + 1.5, bar_rect.width() - 6.0, 2.0)
                p.setBrush(QColor(255, 255, 255, 95 if (is_peak or hovered) else 55))
                p.drawRoundedRect(cap_r, 1.0, 1.0)

                f_val = QFont()
                f_val.setPixelSize(11)
                f_val.setBold(True)
                p.setFont(f_val)
                if is_peak:
                    pill_r = QRectF(cx - 16.0, bar_rect.top() - 24.0, 32.0, 17.0)
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QColor(accent.red(), accent.green(), accent.blue(), 42 if dark else 22))
                    p.drawRoundedRect(pill_r, 6.0, 6.0)
                    p.setPen(QColor("#C7D2FE") if dark else QColor("#4338CA"))
                    p.drawText(pill_r, Qt.AlignmentFlag.AlignCenter, str(count))
                else:
                    p.setPen(_to_color(S._TEXT_PRIMARY) if hovered else muted)
                    p.drawText(
                        QRectF(cx - slot_w / 2, bar_rect.top() - 20, slot_w, 16),
                        Qt.AlignmentFlag.AlignCenter,
                        str(count),
                    )
            else:
                curve_points.append(QPointF(cx, plot.bottom() - 2.0))
                dot_rect = QRectF(cx - bar_w * 0.35, plot.bottom() - 3, bar_w * 0.7, 3)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(grid_color)
                p.drawRoundedRect(dot_rect, 1.5, 1.5)

            p.setFont(f_axis)
            p.setPen(_to_color(S._TEXT_PRIMARY) if (hovered or is_peak) else muted)
            p.drawText(
                QRectF(cx - slot_w / 2, plot.bottom() + 8, slot_w, 20),
                Qt.AlignmentFlag.AlignCenter,
                f"{start_day.month}/{start_day.day}",
            )

        # 叠加克制平滑趋势面积与锐利单线（仅当存在产出数据时绘制）
        if best_val > 0 and len(curve_points) >= 2:
            spline = QPainterPath(curve_points[0])
            for idx in range(len(curve_points) - 1):
                pt1, pt2 = curve_points[idx], curve_points[idx + 1]
                mx = (pt1.x() + pt2.x()) / 2.0
                spline.cubicTo(QPointF(mx, pt1.y()), QPointF(mx, pt2.y()), pt2)

            area = QPainterPath(spline)
            area.lineTo(QPointF(curve_points[-1].x(), plot.bottom()))
            area.lineTo(QPointF(curve_points[0].x(), plot.bottom()))
            area.closeSubpath()
            area_grad = QLinearGradient(0.0, plot.top(), 0.0, plot.bottom())
            area_grad.setColorAt(0.0, QColor(accent.red(), accent.green(), accent.blue(), 30 if dark else 18))
            area_grad.setColorAt(1.0, QColor(accent.red(), accent.green(), accent.blue(), 0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(area_grad)
            p.drawPath(area)

            p.setPen(QPen(QColor(accent.red(), accent.green(), accent.blue(), 200), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(spline)

            for pt, (_d, cnt) in zip(curve_points, self._data):
                if cnt <= 0:
                    continue
                p.setPen(QPen(QColor("#151820" if dark else "#FFFFFF"), 1.8))
                p.setBrush(peak_c if cnt == best_val else accent)
                p.drawEllipse(pt, 3.8 if cnt == best_val else 3.0, 3.8 if cnt == best_val else 3.0)

        # 悬停浮窗 HUD 提示胶囊
        if 0 <= self._hover_idx < len(self._data):
            h_day, h_cnt = self._data[self._hover_idx]
            tip_txt = f"{h_day.month}月{h_day.day}日当周  ·  完成 {h_cnt} 单"
            f_tip = QFont(self.font())
            f_tip.setPixelSize(11.5)
            f_tip.setWeight(QFont.Weight.DemiBold)
            p.setFont(f_tip)
            tw = p.fontMetrics().horizontalAdvance(tip_txt) + 22.0
            cx = plot.left() + (self._hover_idx + 0.5) * slot_w
            tx = max(plot.left() + 4.0, min(cx - tw / 2.0, plot.right() - tw - 4.0))
            tip_r = QRectF(tx, max(4.0, plot.top() - 18.0), tw, 24.0)
            p.setPen(QPen(QColor(129, 140, 248, 120) if dark else QColor("#334155"), 1.0))
            p.setBrush(QColor(18, 22, 34, 242) if dark else QColor(15, 23, 42, 236))
            p.drawRoundedRect(tip_r, 7.0, 7.0)
            p.setPen(QColor("#F8FAFC"))
            p.drawText(tip_r, Qt.AlignmentFlag.AlignCenter, tip_txt)

        p.end()


class ReportPage(QWidget):
    def __init__(self, repository: Repository, parent=None):
        super().__init__(parent)
        self.repository = repository
        self._week_offset = 0
        self._loaded_week_start: date | None = None
        self._clean_week_text: str = ""
        self._loaded_month_key: str | None = None
        self._clean_month_text: str = ""
        self._performance_model = None

        outer = page_body(self, spacing=14, margins=(18, 8, 24, 18))

        self._page_header = StudioPageHeader(
            "chart",
            "数据周报",
            "ANALYTICS & REVIEW",
            "产出趋势一眼看 · 每周点「保存周清」存档，月底一键拼成月度总结",
            tone="indigo",
        )

        seg_box = QFrame()
        seg_box.setObjectName("Segmented")
        seg_lay = QHBoxLayout(seg_box)
        seg_lay.setContentsMargins(4, 4, 4, 4)
        seg_lay.setSpacing(4)
        self._tab_buttons: list[QPushButton] = []
        self._tab_icons = ("chart", "calendar", "star")
        for idx, label in enumerate((" 产出趋势", " 本周周清", " 月度绩效")):
            btn = QPushButton(label)
            btn.setObjectName("SegmentButton")
            btn.setCheckable(True)
            btn.setChecked(idx == 0)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, i=idx: self._switch_subtab(i))
            seg_lay.addWidget(btn)
            self._tab_buttons.append(btn)
        self._refresh_tab_icons()
        self._page_header.actions_layout.addWidget(seg_box)
        outer.addWidget(self._page_header)

        self.tabs = QStackedWidget()
        self.tabs.addWidget(self._build_trend())
        self.tabs.addWidget(self._build_weekly())
        self.tabs.addWidget(self._build_monthly())
        outer.addWidget(self.tabs, 1)

    def _switch_subtab(self, index: int):
        self.tabs.setCurrentIndex(index)
        for i, btn in enumerate(self._tab_buttons):
            btn.setChecked(i == index)
        self._refresh_tab_icons()

    def _refresh_tab_icons(self):
        from PySide6.QtCore import QSize
        for i, btn in enumerate(self._tab_buttons):
            ic = self._tab_icons[i]
            color = S._ACCENT if btn.isChecked() else S._TEXT_TERTIARY
            btn.setIcon(painted_icon(ic, color, 13))
            btn.setIconSize(QSize(13, 13))

    def refresh_theme(self):
        if hasattr(self, "_page_header"):
            self._page_header.refresh_theme()
        refresh_btn_icons(self)
        self._refresh_tab_icons()
        for card in (
            self.trend_total_card, self.trend_avg_card, self.trend_best_card,
            self.week_done_card, self.week_open_card, self.week_created_card,
            self.month_done_card, self.month_weeks_card,
        ):
            card.refresh_theme()
        for btn in self._tab_buttons:
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self._refresh_trend()

    def refresh_on_show(self):
        self._refresh_trend()
        self._refresh_week_stats()
        if not self._is_week_dirty():
            self.load_week()
        if not self._is_month_dirty():
            self.load_month()

    def confirm_close_unsaved(self) -> bool:
        """主窗口关闭前检查周清与月度绩效是否有未保存修改（返回 False 表示取消关闭）。"""
        if not self._check_unsaved_week_before_switch():
            return False
        if self._is_month_dirty() and self._loaded_month_key is not None:
            reply = QMessageBox.question(
                self,
                "未保存的修改",
                f"当前月度绩效（{self._loaded_month_key}）有未保存的编辑修改，是否先保存？",
                QMessageBox.StandardButton.Save
                | QMessageBox.StandardButton.Discard
                | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Save,
            )
            if reply == QMessageBox.StandardButton.Cancel:
                return False
            if reply == QMessageBox.StandardButton.Save:
                self.save_month()
        return True

    # ---------- 趋势 ----------
    def _build_trend(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(14)

        stats = QHBoxLayout()
        stats.setSpacing(14)
        self.trend_total_card = StatCard(f"近 {TREND_WEEKS} 周完成", "success")
        self.trend_avg_card = StatCard("平均每周", "accent")
        self.trend_best_card = StatCard("最好的一周", "warning")
        for card in (self.trend_total_card, self.trend_avg_card, self.trend_best_card):
            card.setMinimumWidth(140)
            stats.addWidget(card, 1)
        layout.addLayout(stats)

        chart_card = QFrame()
        chart_card.setObjectName("Surface")
        chart_lay = QVBoxLayout(chart_card)
        chart_lay.setContentsMargins(18, 16, 18, 12)
        chart_lay.setSpacing(0)
        self.trend_view = _TrendBarChart()
        chart_lay.addWidget(self.trend_view, 1)
        layout.addWidget(chart_card, 1)

        self.trend_note = QLabel("")
        self.trend_note.setObjectName("Muted")
        self.trend_note.setWordWrap(True)
        layout.addWidget(self.trend_note)

        self._refresh_trend()
        return page

    def _refresh_trend(self):
        data = self.repository.completed_counts_by_week(date.today(), TREND_WEEKS)
        counts = [count for _start, count in data]
        total = sum(counts)

        self.trend_total_card.set_value(total)
        self.trend_avg_card.set_value(round(total / len(counts)) if counts else 0)
        self.trend_best_card.set_value(max(counts) if counts else 0)
        self.trend_view.set_data(data)

        active_weeks = sum(1 for count in counts if count)
        best = max(data, key=lambda item: item[1]) if data else None
        note = (
            f"按周统计最近 {TREND_WEEKS} 周（每周一起算）的任务完成数 · "
            f"有产出的周 {active_weeks}/{TREND_WEEKS} · 共 {total} 个任务"
        )
        if best and best[1]:
            note += f" · 最好的一周是 {best[0].month}月{best[0].day}日那周（{best[1]} 个）"
        self.trend_note.setText(note)

    # ---------- 周清 ----------
    def _build_weekly(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(12)

        stats = QHBoxLayout()
        stats.setSpacing(14)
        self.week_done_card = StatCard("本周完成", "success")
        self.week_open_card = StatCard("进行中", "danger")
        self.week_created_card = StatCard("本周新增", "accent")
        for card in (self.week_done_card, self.week_open_card, self.week_created_card):
            card.setMinimumWidth(140)
            stats.addWidget(card, 1)
        layout.addLayout(stats)

        bar_card = QFrame()
        bar_card.setObjectName("Surface")
        bar_col = QVBoxLayout(bar_card)
        bar_col.setContentsMargins(16, 10, 16, 10)
        bar_col.setSpacing(8)

        row_nav = QHBoxLayout()
        row_nav.setSpacing(8)
        row_nav.addWidget(QLabel("周清范围"))
        prev_week = QPushButton(" 上一周")
        set_btn_icon(prev_week, "chevron_left", None, 13)
        prev_week.setCursor(Qt.CursorShape.PointingHandCursor)
        prev_week.clicked.connect(lambda: self._shift_week(-1))
        row_nav.addWidget(prev_week)
        self.week_label = QLabel("")
        self.week_label.setObjectName("SubSectionTitle")
        row_nav.addWidget(self.week_label)
        next_week = QPushButton(" 下一周")
        set_btn_icon(next_week, "chevron_right", None, 13)
        next_week.setCursor(Qt.CursorShape.PointingHandCursor)
        next_week.clicked.connect(lambda: self._shift_week(1))
        row_nav.addWidget(next_week)
        back_today = QPushButton(" 回到本周")
        set_btn_icon(back_today, "calendar", None, 13)
        back_today.setCursor(Qt.CursorShape.PointingHandCursor)
        back_today.clicked.connect(self._back_to_today)
        row_nav.addWidget(back_today)
        row_nav.addStretch()
        self.week_status = QLabel("")
        self.week_status.setObjectName("Muted")
        row_nav.addWidget(self.week_status)
        bar_col.addLayout(row_nav)

        row_act = QHBoxLayout()
        row_act.setSpacing(8)
        regenerate = QPushButton(" 重新生成")
        set_btn_icon(regenerate, "refresh", None, 13)
        regenerate.setCursor(Qt.CursorShape.PointingHandCursor)
        regenerate.setToolTip("从任务表重新生成本周周清，会覆盖当前编辑内容")
        regenerate.clicked.connect(lambda: self.regenerate_week(confirm=True))
        row_act.addWidget(regenerate)
        copy_button = QPushButton(" 复制")
        set_btn_icon(copy_button, "copy", None, 13)
        copy_button.setCursor(Qt.CursorShape.PointingHandCursor)
        copy_button.clicked.connect(self.copy_week)
        row_act.addWidget(copy_button)
        export_button = QPushButton(" 导出 txt")
        set_btn_icon(export_button, "download", None, 13)
        export_button.setCursor(Qt.CursorShape.PointingHandCursor)
        export_button.clicked.connect(self.export_week)
        row_act.addWidget(export_button)
        row_act.addStretch()
        self.save_week_button = QPushButton(" 保存周清")
        self.save_week_button.setObjectName("PrimaryButton")
        set_btn_icon(self.save_week_button, "save", "#FFFFFF", 14)
        self.save_week_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_week_button.clicked.connect(self.save_week)
        row_act.addWidget(self.save_week_button)
        bar_col.addLayout(row_act)
        layout.addWidget(bar_card)

        self.week_text = QTextEdit()
        self.week_text.setPlaceholderText("本周周报会生成在这里，可直接修改后点「保存周清」，月底月度页自动汇总")
        layout.addWidget(self.week_text, 1)
        self.load_week()
        return page

    def copy_week(self):
        self.week_text.selectAll()
        self.week_text.copy()
        self.week_text.moveCursor(QTextCursor.MoveOperation.Start)

    def export_week(self):
        start, end = self._week_bounds()
        path, _ = QFileDialog.getSaveFileName(
            self, "导出周报", f"周报_{start.isoformat()}_{end.isoformat()}.txt", "文本文件 (*.txt)"
        )
        if path:
            with open(path, "w", encoding="utf-8-sig") as handle:
                handle.write(self.week_text.toPlainText())

    def _week_bounds(self) -> tuple[date, date]:
        anchor = date.today() + timedelta(days=self._week_offset * 7)
        return week_bounds(anchor)

    def _is_week_dirty(self) -> bool:
        if self._loaded_week_start is None:
            return False
        return self.week_text.toPlainText().strip() != self._clean_week_text.strip()

    def _check_unsaved_week_before_switch(self) -> bool:
        if not self._is_week_dirty() or self._loaded_week_start is None:
            return True
        reply = QMessageBox.question(
            self, "未保存的修改",
            f"当前周清（{self._loaded_week_start.month}月{self._loaded_week_start.day}日起）"
            "有未保存的编辑修改，是否先保存？",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )
        if reply == QMessageBox.StandardButton.Cancel:
            return False
        if reply == QMessageBox.StandardButton.Save:
            self.repository.save_weekly_report(
                self._loaded_week_start, self.week_text.toPlainText()
            )
            self._clean_week_text = self.week_text.toPlainText()
        return True

    def _shift_week(self, delta: int):
        if not self._check_unsaved_week_before_switch():
            return
        self._week_offset += delta
        self.load_week()

    def _back_to_today(self):
        if self._week_offset == 0:
            return
        if not self._check_unsaved_week_before_switch():
            return
        self._week_offset = 0
        self.load_week()

    def _refresh_week_stats(self):
        start, end = self._week_bounds()
        completed = self.repository.get_completed_tasks(start, end)
        open_tasks = self.repository.list_tasks(include_completed=False)
        created_count = self.repository.count_tasks_created_between(start, end)
        self.week_done_card.set_value(len(completed))
        self.week_open_card.set_value(len(open_tasks))
        self.week_created_card.set_value(created_count)

    def load_week(self):
        start, end = self._week_bounds()
        self.week_label.setText(f"{start.year}年{start.month}月{start.day}日 - {end.month}月{end.day}日")
        self._refresh_week_stats()

        saved = self.repository.get_weekly_report(start)
        self._loaded_week_start = start
        if saved is not None:
            self.week_text.setPlainText(saved)
            self._clean_week_text = saved
            self.week_status.setText(f"已保存 {start.month}月{start.day}日 起的周清")
        else:
            self.regenerate_week(confirm=False)
            self._clean_week_text = self.week_text.toPlainText()
            self.week_status.setText("本周周清尚未保存")

    def regenerate_week(self, confirm: bool = False):
        if confirm and self._is_week_dirty():
            reply = QMessageBox.question(
                self, "重新生成周清",
                "重新生成会覆盖当前手动编辑的内容，是否继续？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply == QMessageBox.StandardButton.No:
                return

        start, end = self._week_bounds()
        completed = self.repository.get_completed_tasks(start, end)
        open_tasks = self.repository.list_tasks(include_completed=False)
        created_count = self.repository.count_tasks_created_between(start, end)
        file_stats = self.repository.count_files_by_category()
        generated = generate_weekly_text(
            completed, open_tasks, start, end, created_count, file_stats,
        )
        self.week_text.setPlainText(generated)
        if confirm:
            self.week_status.setText("已重新生成 · 点「保存周清」写入存档")

    def save_week(self):
        start, _end = self._week_bounds()
        text = self.week_text.toPlainText()
        self.repository.save_weekly_report(start, text)
        self._loaded_week_start = start
        self._clean_week_text = text
        self.save_week_button.setText("已保存 ✓")
        self.week_status.setText(f"已保存 {start.month}月{start.day}日 起的周清")
        QTimer.singleShot(2000, self._restore_save_week_text)

    def _restore_save_week_text(self):
        try:
            self.save_week_button.setText("保存周清")
        except RuntimeError:
            pass

    def _is_week_saved(self, week_start: date) -> bool:
        return self.repository.get_weekly_report(week_start) is not None

    # ---------- 月度绩效 ----------
    def _build_monthly(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(12)

        stats = QHBoxLayout()
        stats.setSpacing(14)
        self.month_done_card = StatCard("本月完成", "success")
        self.month_weeks_card = StatCard("本月周数", "accent")
        for card in (self.month_done_card, self.month_weeks_card):
            card.setMinimumWidth(140)
            stats.addWidget(card, 1)
        layout.addLayout(stats)

        bar_card = QFrame()
        bar_card.setObjectName("Surface")
        bar = QVBoxLayout(bar_card)
        bar.setContentsMargins(16, 10, 16, 10)
        bar.setSpacing(8)
        row = QHBoxLayout()
        bar.addLayout(row)
        row.setSpacing(8)
        row.addWidget(QLabel("年份"))
        self.year = QSpinBox()
        self.year.setRange(2020, 2035)
        self.year.setValue(date.today().year)
        self.year.valueChanged.connect(self.load_month)
        row.addWidget(self.year)
        row.addWidget(QLabel("月份"))
        self.month = QComboBox()
        self.month.setMinimumWidth(92)
        for m in range(1, 13):
            self.month.addItem(f"{m:02d}月", m)
        self.month.setCurrentIndex(date.today().month - 1)
        self.month.currentIndexChanged.connect(self.load_month)
        row.addWidget(self.month)
        row.addStretch()

        self.performance_draft_button = QPushButton(" 按计划写绩效")
        self.performance_draft_button.setObjectName("GhostAccentButton")
        set_btn_icon(self.performance_draft_button, "sparkles", "accent", 14)
        self.performance_draft_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.performance_draft_button.clicked.connect(self.open_performance_draft)
        row.addWidget(self.performance_draft_button)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        bar.addLayout(actions)
        combine = QPushButton(" 从周清生成")
        set_btn_icon(combine, "refresh", None, 13)
        combine.setCursor(Qt.CursorShape.PointingHandCursor)
        combine.setToolTip("把当月每周已保存的周清按周拼成月度总结")
        combine.clicked.connect(lambda: self.build_month_from_weeks(confirm=True))
        actions.addWidget(combine)
        copy_button = QPushButton(" 复制")
        set_btn_icon(copy_button, "copy", None, 13)
        copy_button.setCursor(Qt.CursorShape.PointingHandCursor)
        copy_button.clicked.connect(self.copy_month)
        actions.addWidget(copy_button)
        export_button = QPushButton(" 导出 txt")
        set_btn_icon(export_button, "download", None, 13)
        export_button.setCursor(Qt.CursorShape.PointingHandCursor)
        export_button.clicked.connect(self.export_month)
        actions.addWidget(export_button)
        actions.addStretch()
        self.save_month_button = QPushButton(" 保存月报")
        self.save_month_button.setObjectName("PrimaryButton")
        set_btn_icon(self.save_month_button, "save", "#FFFFFF", 14)
        self.save_month_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_month_button.clicked.connect(self.save_month)
        actions.addWidget(self.save_month_button)
        layout.addWidget(bar_card)

        self.month_text = QTextEdit()
        self.month_text.setPlaceholderText("月度总结 = 当月每周已保存的周清自动拼合，可直接修改后保存")
        layout.addWidget(self.month_text, 1)
        self.load_month()
        return page

    def open_performance_draft(self):
        from ..performance_draft import ModelConfig, collect_month_records
        from .performance_draft_dialog import PerformanceDraftDialog

        start, end = self._month_bounds()
        key = f"{start.year}-{start.month:02d}"
        if self._performance_model is None:
            self._performance_model = ModelConfig(
                self.repository.get_setting("performance_ai_url"),
                self.repository.get_setting("performance_ai_model"),
                provider=self.repository.get_setting("performance_ai_provider", "api"),
                workbuddy_cli=self.repository.get_setting("performance_workbuddy_cli"),
            )
        dialog = PerformanceDraftDialog(
            start, collect_month_records(self.repository, start, end), self._performance_model,
            lambda text: self._fill_month_draft(key, text), self,
        )
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.model_changed.connect(self._save_performance_model)
        dialog.open()

    def _save_performance_model(self, config):
        self.repository.set_setting("performance_ai_url", config.url)
        self.repository.set_setting("performance_ai_model", config.model)
        self.repository.set_setting("performance_ai_provider", config.provider)
        self.repository.set_setting("performance_workbuddy_cli", config.workbuddy_cli)
        self._performance_model = config

    def _fill_month_draft(self, key: str, text: str) -> bool:
        if self._loaded_month_key != key:
            QMessageBox.information(self, "月份已更改", f"这份草稿属于 {key}，请切回该月份。")
            return False
        if self._is_month_dirty() or self.repository.get_monthly_evaluation(key).summary_text:
            reply = QMessageBox.question(
                self, "填入月报", "本月已有内容。是否用绩效草稿替换编辑框中的内容？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return False
        self.month_text.setPlainText(text)
        self.month_text.moveCursor(QTextCursor.MoveOperation.Start)
        return True

    def _month_bounds(self) -> tuple[date, date]:
        year = self.year.value()
        month = self.month.currentData() or date.today().month
        start = date(year, month, 1)
        end = date(year + (month == 12), 1 if month == 12 else month + 1, 1) - timedelta(days=1)
        return start, end

    def _is_month_dirty(self) -> bool:
        if self._loaded_month_key is None:
            return False
        return self.month_text.toPlainText().strip() != self._clean_month_text.strip()

    def build_month_from_weeks(self, confirm: bool = False):
        if confirm and self._is_month_dirty():
            reply = QMessageBox.question(
                self, "从周清生成月度绩效",
                "从周清生成会覆盖当前手动编辑的内容，是否继续？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply == QMessageBox.StandardButton.No:
                return

        year = self.year.value()
        month = self.month.currentData() or date.today().month
        items: list[tuple[date, date, str]] = []
        for start, end in weeks_in_month(year, month):
            content = self.repository.get_weekly_report(start)
            if content is None:
                completed = self.repository.get_completed_tasks(start, end)
                generated = generate_weekly_text(completed, start=start, end=end)
                content = "" if "暂无完成任务" in generated else generated
            items.append((start, end, content))
        self.month_text.setPlainText(generate_monthly_from_weeks(f"{year}年{month}月", items))

    def load_month(self):
        year = self.year.value()
        month = self.month.currentData() or date.today().month
        new_key = f"{year}-{month:02d}"

        if self._loaded_month_key is not None and self._loaded_month_key != new_key and self._is_month_dirty():
            old_key = self._loaded_month_key
            reply = QMessageBox.question(
                self, "未保存的修改",
                f"当前月度绩效（{old_key}）有未保存的编辑修改，是否先保存？",
                QMessageBox.StandardButton.Save
                | QMessageBox.StandardButton.Discard
                | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Save,
            )
            if reply == QMessageBox.StandardButton.Cancel:
                old_y, old_m = (int(x) for x in old_key.split("-"))
                self.year.blockSignals(True)
                self.month.blockSignals(True)
                self.year.setValue(old_y)
                self.month.setCurrentIndex(old_m - 1)
                self.year.blockSignals(False)
                self.month.blockSignals(False)
                return
            if reply == QMessageBox.StandardButton.Save:
                self.repository.save_monthly_evaluation(MonthlyEvaluation(
                    month=old_key,
                    summary_text=self.month_text.toPlainText(),
                ))

        self._loaded_month_key = new_key
        item = self.repository.get_monthly_evaluation(new_key)
        if item.summary_text:
            self.month_text.setPlainText(item.summary_text)
        else:
            self.build_month_from_weeks(confirm=False)
        self._clean_month_text = self.month_text.toPlainText()

        start, end = self._month_bounds()
        self.month_done_card.set_value(len(self.repository.get_completed_tasks(start, end)))
        self.month_weeks_card.set_value(len(weeks_in_month(year, month)))

    def save_month(self):
        year = self.year.value()
        month = self.month.currentData() or date.today().month
        key = f"{year}-{month:02d}"
        text = self.month_text.toPlainText()
        self.repository.save_monthly_evaluation(MonthlyEvaluation(
            month=key,
            summary_text=text,
        ))
        self._loaded_month_key = key
        self._clean_month_text = text
        self.save_month_button.setText("已保存 ✓")
        QTimer.singleShot(2000, self._restore_save_month_text)

    def _restore_save_month_text(self):
        try:
            self.save_month_button.setText("保存月报")
        except RuntimeError:
            pass

    def copy_month(self):
        self.month_text.selectAll()
        self.month_text.copy()
        self.month_text.moveCursor(QTextCursor.MoveOperation.Start)

    def export_month(self):
        year = self.year.value()
        month = self.month.currentData() or date.today().month
        path, _ = QFileDialog.getSaveFileName(
            self, "导出月度总结", f"月度总结_{year}-{month:02d}.txt", "文本文件 (*.txt)"
        )
        if path:
            with open(path, "w", encoding="utf-8-sig") as handle:
                handle.write(self.month_text.toPlainText())
