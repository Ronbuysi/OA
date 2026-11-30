from __future__ import annotations

from datetime import date

from PySide6.QtCore import QDate, QPointF, QRectF, Qt, QTime
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen, QTextCharFormat
from PySide6.QtWidgets import (
    QCalendarWidget, QCheckBox, QDateEdit, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton, QSpinBox,
    QTimeEdit, QVBoxLayout, QWidget,
)

from ..models import Todo
from ..repository import Repository
from .empty_state import EmptyStatePanel
from .layout import page_body
from . import styles as S
from .studio_kit import (
    StudioIconBadge, StudioPageHeader, make_section_header, refresh_btn_icons, set_btn_icon, tone_qcolor,
)
from .styles import remind_badge_colors


class _StudioCalendar(QCalendarWidget):
    """Lumina Studio 圆角日历：彻底取代原生刺眼直角蓝块，绘制居中圆角胶囊、今日描边环与待办圆点。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._marked_dates: set[str] = set()

    def set_marked_dates(self, marked: set[str]) -> None:
        self._marked_dates = set(marked)
        self.updateCells()

    def paintCell(self, painter: QPainter, rect, qdate: QDate) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        dark = S.get_theme() == "dark"

        # 清空原生单元格底色
        painter.fillRect(rect, S.to_qcolor(S._CARD_BG))

        is_selected = (qdate == self.selectedDate())
        is_today = (qdate == QDate.currentDate())
        in_month = (qdate.month() == self.monthShown() and qdate.year() == self.yearShown())
        has_todo = qdate.toString("yyyy-MM-dd") in self._marked_dates
        is_weekend = qdate.dayOfWeek() in (6, 7)

        pill_sz = min(38.0, float(min(rect.width(), rect.height())) - 6.0)
        cx = rect.x() + rect.width() / 2.0
        cy = rect.y() + rect.height() / 2.0
        pill = QRectF(cx - pill_sz / 2.0, cy - pill_sz / 2.0, pill_sz, pill_sz)

        accent = tone_qcolor("indigo", dark)

        if is_selected:
            # 选中日期外围柔光光环 + 3D 宝石胶囊
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(99, 102, 241, 46 if dark else 34))
            painter.drawRoundedRect(pill.adjusted(-3.0, -3.0, 3.0, 3.0), 13.5, 13.5)

            grad = QLinearGradient(pill.topLeft(), pill.bottomRight())
            grad.setColorAt(0.0, QColor("#7577FF"))
            grad.setColorAt(0.55, QColor("#4F46E5"))
            grad.setColorAt(1.0, QColor("#0891B2"))
            painter.setPen(QPen(QColor(255, 255, 255, 135), 0.9))
            painter.setBrush(grad)
            painter.drawRoundedRect(pill, 11.5, 11.5)
            fg = QColor("#FFFFFF")
        elif has_todo and in_month:
            painter.setPen(QPen(QColor(accent.red(), accent.green(), accent.blue(), 70), 1.0))
            painter.setBrush(QColor(accent.red(), accent.green(), accent.blue(), 34 if dark else 20))
            painter.drawRoundedRect(pill, 11.0, 11.0)
            fg = accent
        elif is_today:
            painter.setPen(QPen(accent, 1.4))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(pill, 11.0, 11.0)
            fg = accent
        else:
            if not in_month:
                fg = S.to_qcolor(S._TEXT_TERTIARY)
                fg.setAlpha(95)
            elif is_weekend:
                fg = tone_qcolor("rose", dark)
            else:
                fg = S.to_qcolor(S._TEXT_PRIMARY)

        font = QFont(self.font())
        font.setPixelSize(13)
        font.setWeight(QFont.Weight.Bold if (is_selected or is_today or has_todo) else QFont.Weight.Medium)
        painter.setFont(font)
        painter.setPen(fg)
        text_rect = QRectF(pill.x(), pill.y() - (2.0 if has_todo else 0.0), pill.width(), pill.height())
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignCenter, str(qdate.day()))

        # 待办发光圆点
        if has_todo:
            dot_c = QColor("#FFFFFF") if is_selected else accent
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(dot_c)
            painter.drawEllipse(QPointF(cx, pill.bottom() - 5.5), 2.2, 2.2)

        painter.restore()


class _CloseIconBtn(QPushButton):
    """精工矢量删除小按钮：悬停切换红底白叉图标，告别基线偏移的字符 ×。"""

    def __init__(self, tooltip: str = "删除", parent=None):
        from PySide6.QtCore import QSize
        from .icons import icon as painted_icon

        super().__init__(parent)
        self.setObjectName("DangerIconButton")
        self.setFixedSize(26, 26)
        self.setIconSize(QSize(12, 12))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tooltip)
        self._paint_ic = painted_icon
        self.setIcon(self._paint_ic("close", S._TEXT_TERTIARY, 12))

    def enterEvent(self, event):
        self.setIcon(self._paint_ic("close", "#FFFFFF", 12))
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.setIcon(self._paint_ic("close", S._TEXT_TERTIARY, 12))
        super().leaveEvent(event)


class TodoRow(QFrame):
    """单条待办：左侧语义微光条 + 时间徽章 + 标题 + 完成勾选 + 矢量删除；批量条目右键可删整组。"""

    def __init__(self, todo: Todo, page, parent=None):
        super().__init__(parent)
        self.todo = todo
        self.setObjectName("Card")
        from .styles import _SEGMENTED_BG, _TEXT_PRIMARY, _TEXT_TERTIARY

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 10, 12, 10)
        layout.setSpacing(10)

        bg, fg = remind_badge_colors(bool(todo.remind_time))
        badge = QLabel(todo.remind_time if todo.remind_time else "无提醒")
        badge.setStyleSheet(
            f"color:{fg};background:{bg};border:1px solid transparent;border-radius:11px;padding:3px 10px;"
            f"font-size:11px;font-weight:{600 if todo.remind_time else 500};"
        )
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(badge)

        checkbox = QCheckBox()
        checkbox.setChecked(todo.is_done)
        checkbox.stateChanged.connect(
            lambda state: page.toggle_done(todo.id, state == Qt.CheckState.Checked.value)
        )
        layout.addWidget(checkbox)

        title = QLabel(todo.title)
        title.setWordWrap(True)
        title.setToolTip(todo.title)
        if todo.is_done:
            title.setStyleSheet(f"color:{_TEXT_TERTIARY};font-size:13.5px;background:transparent;border:0;")
            font = title.font()
            font.setStrikeOut(True)
            title.setFont(font)
        else:
            title.setStyleSheet(f"color:{_TEXT_PRIMARY};font-weight:600;font-size:13.5px;background:transparent;border:0;")
        layout.addWidget(title, 1)

        group_size = page.repository.todo_group_size(todo.group_id) if todo.group_id is not None else 0
        if group_size > 1:
            group_badge = QLabel(f"共 {group_size} 天")
            group_badge.setStyleSheet(
                f"color:{_TEXT_TERTIARY};background:{_SEGMENTED_BG};border:1px solid transparent;border-radius:10px;"
                "padding:2px 9px;font-size:11px;font-weight:600;"
            )
            layout.addWidget(group_badge)

        delete_button = _CloseIconBtn("删除")
        delete_button.clicked.connect(lambda: page.delete_todo(todo))
        layout.addWidget(delete_button)

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.todo.is_done:
            bar_c = tone_qcolor("emerald")
            bar_c.setAlpha(125)
        elif self.todo.remind_time:
            bar_c = tone_qcolor("indigo")
        else:
            bar_c = tone_qcolor("slate")
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(bar_c)
        p.drawRoundedRect(QRectF(5.0, 9.0, 3.0, max(8.0, float(self.height()) - 18.0)), 1.5, 1.5)
        p.end()


class TodoPage(QWidget):
    def __init__(self, repository: Repository, parent=None):
        super().__init__(parent)
        self.repository = repository
        self.selected_date = date.today()
        self._build_ui()
        self._style_calendar()
        self._refresh()

    def refresh_theme(self):
        """刷新主题相关的样式。"""
        self._style_calendar()
        if hasattr(self, "_page_header"):
            self._page_header.refresh_theme()
        refresh_btn_icons(self)
        self.calendar.updateCells()
        self.empty_panel.refresh_theme()
        self._refresh()

    def _style_calendar(self):
        from .icons import to_qcolor
        from .styles import _DANGER
        fmt = QTextCharFormat()
        fmt.setForeground(to_qcolor(_DANGER))
        for day in (Qt.DayOfWeek.Saturday, Qt.DayOfWeek.Sunday):
            self.calendar.setWeekdayTextFormat(day, fmt)

    def _build_ui(self):
        root = page_body(self, spacing=16, margins=(18, 8, 24, 18))

        self._page_header = StudioPageHeader(
            "calendar",
            "日程",
            "CALENDAR SCHEDULE",
            "日历排期 · 可一次创建连续多天待办 · 到点弹系统提醒",
            tone="indigo",
        )
        today_btn = QPushButton(" 回到今天")
        set_btn_icon(today_btn, "calendar", None, 13)
        today_btn.setFixedHeight(32)
        today_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        today_btn.clicked.connect(self._jump_today)
        self._page_header.actions_layout.addWidget(today_btn)
        root.addWidget(self._page_header)

        body = QHBoxLayout()
        body.setSpacing(16)

        # ---------- 左：月历 + 本月统计 ----------
        left = QFrame()
        left.setObjectName("Card")
        left.setMinimumWidth(300)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(16, 16, 16, 16)
        left_layout.setSpacing(12)
        self.calendar = _StudioCalendar()
        self.calendar.setGridVisible(False)
        self.calendar.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        self.calendar.setNavigationBarVisible(True)
        self.calendar.setMinimumHeight(340)
        self.calendar.clicked.connect(self._on_date_selected)
        self.calendar.currentPageChanged.connect(lambda _y, _m: self._mark_calendar())
        left_layout.addWidget(self.calendar, 1)
        self.month_label = QLabel("")
        self.month_label.setObjectName("Muted")
        left_layout.addWidget(self.month_label)
        body.addWidget(left, 3)

        # ---------- 右：创建区 + 当天列表 ----------
        right = QVBoxLayout()
        right.setSpacing(14)

        create = QFrame()
        create.setObjectName("Card")
        create_layout = QVBoxLayout(create)
        create_layout.setContentsMargins(18, 16, 18, 16)
        create_layout.setSpacing(10)
        c_head, _cb_b, _cb_l = make_section_header("plus", "新建待办", "indigo")
        c_head.addStretch()
        create_layout.addLayout(c_head)

        row1 = QHBoxLayout()
        row1.setSpacing(10)
        row1.addWidget(QLabel("内容"))
        self.title_input = QLineEdit()
        self.title_input.setPlaceholderText("例如：周三交劲酒海报初稿")
        self.title_input.returnPressed.connect(self.create_todos)
        row1.addWidget(self.title_input, 1)
        create_layout.addLayout(row1)

        row2 = QGridLayout()
        row2.setHorizontalSpacing(10)
        row2.setVerticalSpacing(8)
        row2.addWidget(QLabel("开始日期"), 0, 0)
        self.start_date = QDateEdit(QDate.currentDate())
        self.start_date.setDisplayFormat("yyyy-MM-dd")
        self.start_date.setCalendarPopup(True)
        self.start_date.setMinimumWidth(148)
        row2.addWidget(self.start_date, 0, 1)
        row2.addWidget(QLabel("持续"), 0, 2)
        self.days = QSpinBox()
        self.days.setRange(1, 90)
        self.days.setValue(1)
        self.days.setSuffix(" 天")
        self.days.setMinimumWidth(92)
        self.days.setToolTip("一次创建连续多天待办（每天一条）")
        row2.addWidget(self.days, 0, 3)
        row2.addWidget(QLabel("提醒"), 1, 0)
        remind_row = QHBoxLayout()
        remind_row.setContentsMargins(0, 0, 0, 0)
        remind_row.setSpacing(10)
        self.remind_check = QCheckBox("到点弹窗")
        self.remind_check.setToolTip("勾选后到点弹系统提醒")
        remind_row.addWidget(self.remind_check)
        self.remind_time = QTimeEdit(QTime(9, 0))
        self.remind_time.setDisplayFormat("HH:mm")
        self.remind_time.setMinimumWidth(96)
        self.remind_time.setEnabled(False)
        self.remind_check.toggled.connect(self.remind_time.setEnabled)
        remind_row.addWidget(self.remind_time)
        remind_row.addStretch(1)
        row2.addLayout(remind_row, 1, 1, 1, 3)
        row2.setColumnStretch(4, 1)
        create_layout.addLayout(row2)

        bottom_create = QHBoxLayout()
        hint = QLabel("提示：持续天数 > 1 时按天各创建一条，删除时可选择整组删除。")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        bottom_create.addWidget(hint, 1)
        create_button = QPushButton(" 创建待办")
        create_button.setObjectName("PrimaryButton")
        set_btn_icon(create_button, "plus", "#FFFFFF", 14)
        create_button.setCursor(Qt.CursorShape.PointingHandCursor)
        create_button.clicked.connect(self.create_todos)
        bottom_create.addWidget(create_button)
        create_layout.addLayout(bottom_create)
        right.addWidget(create)

        # 当天待办卡片区
        day_card = QFrame()
        day_card.setObjectName("Card")
        day_lay = QVBoxLayout(day_card)
        day_lay.setContentsMargins(18, 14, 18, 14)
        day_lay.setSpacing(10)
        day_head = QHBoxLayout()
        day_head.setSpacing(8)
        day_head.addWidget(StudioIconBadge("clock", tone="emerald", size=26, icon_size=13))
        self.day_label = QLabel("")
        self.day_label.setObjectName("CardTitle")
        day_head.addWidget(self.day_label)
        day_head.addStretch()
        day_lay.addLayout(day_head)
        self.todo_list = QListWidget()
        self.todo_list.setSpacing(6)
        self.todo_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.todo_list.customContextMenuRequested.connect(self._show_context_menu)
        day_lay.addWidget(self.todo_list, 1)
        self.empty_panel = EmptyStatePanel("calendar", frameless=True)
        self.empty_panel.set_content(
            "这一天还没有安排待办",
            "在上方输入事项内容，可设置多日连排与系统到点提醒。",
            "填写新待办",
        )
        self.empty_panel.action_button.clicked.connect(lambda: self.title_input.setFocus())
        day_lay.addWidget(self.empty_panel, 1)
        right.addWidget(day_card, 1)
        body.addLayout(right, 4)

        root.addLayout(body, 1)

    def _jump_today(self):
        today = date.today()
        self.selected_date = today
        self.calendar.setSelectedDate(QDate(today.year, today.month, today.day))
        self.calendar.setCurrentPage(today.year, today.month)
        self._refresh()

    def _on_date_selected(self, qdate: QDate):
        self.selected_date = qdate.toPython()
        self._refresh_list()

    def _mark_calendar(self):
        year, month = self.calendar.yearShown(), self.calendar.monthShown()
        marked = set(self.repository.list_todo_dates_in_month(year, month))
        self.calendar.set_marked_dates(marked)

    def _refresh(self):
        self._mark_calendar()
        self._refresh_month_label()
        self._refresh_list()

    def _refresh_month_label(self):
        year, month = self.calendar.yearShown(), self.calendar.monthShown()
        count = self.repository.count_todos_in_month(year, month)
        self.month_label.setText(f"{year}年{month}月共 {count} 条待办 · 蓝色日期表示当天有待办")

    def _refresh_list(self):
        todos = self.repository.list_todos(self.selected_date)
        self.day_label.setText(
            f"{self.selected_date.month}月{self.selected_date.day}日 · 待办 {len(todos)} 条"
        )
        self.todo_list.clear()
        self.todo_list.setVisible(bool(todos))
        self.empty_panel.setVisible(not todos)
        for todo in todos:
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, todo.id)
            row = TodoRow(todo, self)
            item.setSizeHint(row.sizeHint())
            self.todo_list.addItem(item)
            self.todo_list.setItemWidget(item, row)

    def create_todos(self):
        title = self.title_input.text().strip()
        if not title:
            QMessageBox.information(self, "提示", "先输入待办内容")
            self.title_input.setFocus()
            return
        start = self.start_date.date().toPython()
        days = self.days.value()
        remind_time = self.remind_time.time().toString("HH:mm") if self.remind_check.isChecked() else None
        self.repository.create_todos(title, start, days, remind_time)
        self.title_input.clear()
        if days > 1:
            self.selected_date = start
            self.calendar.setSelectedDate(QDate(start.year, start.month, start.day))
        self._refresh()

    def toggle_done(self, todo_id: int, done: bool):
        self.repository.set_todo_done(todo_id, done)
        self._refresh_list()

    def delete_todo(self, todo: Todo):
        group_size = self.repository.todo_group_size(todo.group_id) if todo.group_id is not None else 0
        if todo.group_id is not None and group_size > 1:
            box = QMessageBox(self)
            box.setWindowTitle("删除待办")
            box.setText(
                f"「{todo.title}」是连续 {group_size} 天创建的整批待办，\n"
                "请选择删除范围："
            )
            btn_group = box.addButton(f"删除整组（共 {group_size} 天）", QMessageBox.ButtonRole.DestructiveRole)
            btn_single = box.addButton("仅删当天这条", QMessageBox.ButtonRole.AcceptRole)
            box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            clicked = box.clickedButton()
            if clicked is btn_group:
                self.repository.delete_todo_group(todo.group_id)
            elif clicked is btn_single:
                self.repository.delete_todo(todo.id)
            else:
                return
        else:
            self.repository.delete_todo(todo.id)
        self._refresh()

    def _show_context_menu(self, position):
        item = self.todo_list.itemAt(position)
        if item is None:
            return
        row = self.todo_list.itemWidget(item)
        if not isinstance(row, TodoRow):
            return
        todo = row.todo
        menu = QMenu(self)
        menu.addAction("删除这条（仅当天）", lambda: self._delete_single(todo))
        if todo.group_id is not None and self.repository.todo_group_size(todo.group_id) > 1:
            menu.addAction("删除整组（所有天）", lambda: self._delete_group(todo))
        menu.exec(self.todo_list.mapToGlobal(position))

    def _delete_single(self, todo: Todo):
        self.repository.delete_todo(todo.id)
        self._refresh()

    def _delete_group(self, todo: Todo):
        self.repository.delete_todo_group(todo.group_id)
        self._refresh()
