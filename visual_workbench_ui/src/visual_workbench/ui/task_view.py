from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date

from PySide6.QtCore import (
    QEasingCurve, QPropertyAnimation, QRectF, Qt, QTimer, QVariantAnimation,
)
from PySide6.QtGui import QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFrame, QGraphicsOpacityEffect,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton,
    QStackedWidget, QVBoxLayout, QWidget,
)

from ..models import Task
from ..reports import week_bounds
from ..repository import Repository
from .empty_state import EmptyStatePanel
from .icons import to_qcolor
from .layout import page_body
from .studio_kit import (
    StudioMetricCard, StudioPageHeader, refresh_btn_icons, set_btn_icon, tone_qcolor,
)
from .styles import (
    _ACCENT, _BORDER_LIGHT, _CARD_BG, _SEGMENTED_BG,
    _TEXT_PRIMARY, _TEXT_SECONDARY, _TEXT_TERTIARY, priority_badge_colors,
)

PRIORITY_LABELS = {"high": "高优先", "medium": "普通", "low": "低优先"}
PRIORITY_CYCLE = ["medium", "high", "low"]

MAX_HISTORY = 100


def _short(text: str, limit: int = 14) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _badge_style(pair: tuple[str, str]) -> str:
    background, foreground = pair
    return (
        f"color:{foreground};background:{background};border:1px solid transparent;border-radius:11px;"
        "padding:3px 10px;font-size:11px;font-weight:700;"
    )


@dataclass
class _HistoryEntry:
    label: str
    before: Task | None
    after: Task | None
    file_ids: tuple[int, ...] = ()


class _Toast(QLabel):
    """页面底部浮出的一句话提示（撤回 / 重做反馈），2.4 秒后自动淡出。"""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("Toast")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFixedHeight(38)
        self._effect = QGraphicsOpacityEffect(self)
        self._effect.setOpacity(1.0)
        self.setGraphicsEffect(self._effect)
        self._fade = QPropertyAnimation(self._effect, b"opacity", self)
        self._fade.setDuration(260)
        self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade.finished.connect(self._on_fade_done)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._fade_out)
        self.hide()

    def restyle(self):
        from .styles import _BORDER_STRONG, _CARD_BG, _TEXT_PRIMARY
        self.setStyleSheet(
            f"QLabel#Toast{{background:{_CARD_BG};color:{_TEXT_PRIMARY};"
            f"border:1px solid {_BORDER_STRONG};border-radius:12px;"
            f"padding:0 18px;font-size:13px;font-weight:600;}}"
        )

    def pop(self, text: str):
        self.setText(text)
        self._fade.stop()
        self._effect.setOpacity(1.0)
        self.restyle()
        self.setFixedWidth(max(180, self.fontMetrics().horizontalAdvance(text) + 52))
        self.reposition()
        self.show()
        self.raise_()
        self._timer.start(2400)

    def reposition(self):
        parent = self.parentWidget()
        if parent is None:
            return
        x = (parent.width() - self.width()) // 2
        y = parent.height() - self.height() - 20
        self.move(max(12, x), max(12, y))

    def _fade_out(self):
        self._fade.setStartValue(self._effect.opacity())
        self._fade.setEndValue(0.0)
        self._fade.start()

    def _on_fade_done(self):
        if self._effect.opacity() <= 0.01:
            self.hide()


class EditableTaskText(QLineEdit):
    """默认只读、外观像普通文字；双击进入编辑，回车/失焦保存。"""

    def __init__(self, task: "Task", page: "TaskPage"):
        super().__init__(task.text)
        self.task = task
        self.page = page
        self.setReadOnly(True)
        from .styles import _TEXT_PRIMARY, _TEXT_TERTIARY
        base_style = "border:none;background:transparent;padding:0;margin:0;"
        if task.is_completed:
            self.setStyleSheet(base_style + f"color:{_TEXT_TERTIARY};")
            font = self.font()
            font.setStrikeOut(True)
            self.setFont(font)
        else:
            self.setStyleSheet(base_style + f"font-weight:600;color:{_TEXT_PRIMARY};")
        self.setToolTip("双击修改任务内容")
        self.editingFinished.connect(self._finish)

    def mouseDoubleClickEvent(self, event):
        self.setReadOnly(False)
        self.setFocus()
        self.selectAll()
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event):
        if not self.isReadOnly() and event.key() == Qt.Key.Key_Escape:
            self.setReadOnly(True)
            self.setText(self.task.text)
            self.clearFocus()
            event.accept()
            return
        super().keyPressEvent(event)

    def _finish(self):
        if self.isReadOnly():
            return
        self.setReadOnly(True)
        new_text = self.text().strip()
        if new_text and new_text != self.task.text and self.task.id is not None:
            self.page.edit_text(self.task.id, new_text)
        else:
            self.setText(self.task.text)


class StatCard(StudioMetricCard):
    """Lumina Studio Pro 动态 KPI 指标卡（带语义光晕、图标勋章、镜面高光与数字滚动动画）。"""

    _TONE_ICONS = {
        "danger": "calendar",
        "rose": "calendar",
        "success": "task",
        "emerald": "task",
        "accent": "chart",
        "indigo": "chart",
        "warning": "cleaner",
        "amber": "cleaner",
    }

    def __init__(self, title: str, color: str = "accent", parent=None, icon_name: str | None = None):
        resolved_icon = icon_name or self._TONE_ICONS.get(color, "chart")
        super().__init__(title, "0", icon_name=resolved_icon, tone=color, compact=True, parent=parent)
        self._num_value = 0

        self._animation = QVariantAnimation(self)
        self._animation.setDuration(360)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._animation.valueChanged.connect(lambda value: super(StatCard, self).set_value(str(int(value))))

    def set_value(self, value: int):
        self._animation.stop()
        self._animation.setStartValue(self._num_value)
        self._animation.setEndValue(int(value))
        self._num_value = int(value)
        self._animation.start()


class TaskRow(QFrame):
    def __init__(self, task: Task, page: "TaskPage"):
        super().__init__()
        self.task = task
        self.setObjectName("Card")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 10, 14, 10)
        layout.setSpacing(10)

        checkbox = QCheckBox()
        checkbox.setChecked(task.is_completed)
        checkbox.stateChanged.connect(lambda state: page.toggle(task.id, state))
        layout.addWidget(checkbox)

        color = priority_badge_colors(task.priority)
        badge = QLabel(PRIORITY_LABELS.get(task.priority, "普通"))
        badge.setStyleSheet(_badge_style(color))
        badge.setToolTip("点击切换优先级：普通 → 高 → 低")
        badge.setCursor(Qt.CursorShape.PointingHandCursor)
        def _on_badge_click(event, t=task):
            if event.button() == Qt.MouseButton.LeftButton:
                page.cycle_priority(t.id)
                event.accept()
                return
            QLabel.mousePressEvent(badge, event)

        badge.mousePressEvent = _on_badge_click
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(badge)

        text = EditableTaskText(task, page)
        layout.addWidget(text, 1)

        date_text = (
            f"完成于 {task.completed_at.isoformat()}"
            if task.completed_at
            else f"记录于 {task.created_at.isoformat()}"
        )
        date_label = QLabel(date_text)
        date_label.setObjectName("Muted")
        layout.addWidget(date_label)

        delete_button = QPushButton()
        delete_button.setObjectName("DangerIconButton")
        delete_button.setFixedSize(26, 26)
        from PySide6.QtCore import QSize
        from .icons import icon as painted_icon
        delete_button.setIcon(painted_icon("close", _TEXT_TERTIARY, 12))
        delete_button.setIconSize(QSize(12, 12))
        delete_button.setCursor(Qt.CursorShape.PointingHandCursor)
        delete_button.setToolTip("删除任务（Ctrl+Z 可撤回）")
        delete_button.enterEvent = lambda ev, b=delete_button, ic=painted_icon: (
            b.setIcon(ic("close", "#FFFFFF", 12)), QPushButton.enterEvent(b, ev)
        )
        delete_button.leaveEvent = lambda ev, b=delete_button, ic=painted_icon: (
            b.setIcon(ic("close", _TEXT_TERTIARY, 12)), QPushButton.leaveEvent(b, ev)
        )
        delete_button.clicked.connect(lambda: page.delete(task.id))
        layout.addWidget(delete_button)

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.task.is_completed:
            bar_c = tone_qcolor("emerald")
            bar_c.setAlpha(120)
        else:
            tone = "rose" if self.task.priority == "high" else ("indigo" if self.task.priority == "medium" else "slate")
            bar_c = tone_qcolor(tone)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(bar_c)
        p.drawRoundedRect(QRectF(5.0, 9.0, 3.0, max(8.0, float(self.height()) - 18.0)), 1.5, 1.5)
        p.end()


class TaskPage(QWidget):
    PAGE_SIZE = 40

    def __init__(self, repository: Repository, parent=None):
        super().__init__(parent)
        self.repository = repository
        self._undo_stack: list[_HistoryEntry] = []
        self._redo_stack: list[_HistoryEntry] = []
        layout = page_body(self, spacing=16, margins=(18, 8, 24, 18))

        self._page_header = StudioPageHeader(
            "task",
            "任务排期",
            "TASK SCHEDULE",
            "记录本周设计工单 · 勾选即完成 · 点徽章切换优先级 · 双击修改内容 · Ctrl+Z 撤回",
            tone="rose",
        )
        self.undo_button = QPushButton(" 撤回")
        set_btn_icon(self.undo_button, "undo", None, 14)
        self.undo_button.clicked.connect(self.undo)
        self.redo_button = QPushButton(" 重做")
        set_btn_icon(self.redo_button, "redo", None, 14)
        self.redo_button.clicked.connect(self.redo)
        for button in (self.undo_button, self.redo_button):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setMinimumWidth(88)
        self._page_header.actions_layout.addWidget(self.undo_button)
        self._page_header.actions_layout.addWidget(self.redo_button)
        layout.addWidget(self._page_header)

        stats = QHBoxLayout()
        stats.setSpacing(14)
        self.open_card = StatCard("进行中", "danger")
        self.today_card = StatCard("今日完成", "success")
        self.week_card = StatCard("本周完成", "accent")
        for card in (self.open_card, self.today_card, self.week_card):
            card.setMinimumWidth(150)
            stats.addWidget(card, 1)
        layout.addLayout(stats)

        add_card = QFrame()
        add_card.setObjectName("Card")
        add_row = QHBoxLayout(add_card)
        add_row.setContentsMargins(12, 10, 12, 10)
        add_row.setSpacing(10)
        self.input = QLineEdit()
        self.input.setFixedHeight(36)
        self.input.setPlaceholderText("输入任务内容，回车快速新增，例如：劲酒中秋海报主视觉")
        from .icons import icon as painted_icon
        self._input_icon_act = self.input.addAction(
            painted_icon("edit", _TEXT_TERTIARY, 14),
            QLineEdit.ActionPosition.LeadingPosition,
        )
        self.input.returnPressed.connect(self.add_task)
        add_row.addWidget(self.input, 1)
        self.priority = QComboBox()
        self.priority.setFixedHeight(36)
        for key, label in PRIORITY_LABELS.items():
            self.priority.addItem(label, key)
        self.priority.setCurrentIndex(1)
        add_row.addWidget(self.priority)
        add_button = QPushButton(" 添加")
        add_button.setObjectName("PrimaryButton")
        add_button.setFixedHeight(36)
        set_btn_icon(add_button, "plus", "#FFFFFF", 14)
        add_button.setCursor(Qt.CursorShape.PointingHandCursor)
        add_button.clicked.connect(self.add_task)
        add_row.addWidget(add_button)
        layout.addWidget(add_card)

        self.stack = QStackedWidget()
        self.empty_state = EmptyStatePanel("task")
        self.empty_state.set_content(
            "还没有记录设计任务",
            "在上方输入框写下本周待办的设计工单，勾选即可自动汇总到「周清」与「月度绩效」。",
            "添加第一条任务",
        )
        self.empty_state.action_button.clicked.connect(lambda: self.input.setFocus())
        self.list = QListWidget()
        self.list.setSpacing(6)
        self.stack.addWidget(self.empty_state)
        self.stack.addWidget(self.list)
        layout.addWidget(self.stack, 1)

        self._page_index = 0
        self.pager = QWidget()
        controls = QHBoxLayout(self.pager)
        controls.setContentsMargins(0, 0, 0, 0)
        controls.addStretch()
        self.previous_page = QPushButton("上一页")
        self.next_page = QPushButton("下一页")
        self.page_label = QLabel()
        self.page_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.previous_page.clicked.connect(lambda: self._change_page(-1))
        self.next_page.clicked.connect(lambda: self._change_page(1))
        for widget in (self.previous_page, self.page_label, self.next_page):
            controls.addWidget(widget)
        layout.addWidget(self.pager)

        self.toast = _Toast(self)
        self._install_shortcuts()
        self.refresh()

    def _install_shortcuts(self):
        self._shortcuts: list[QShortcut] = []
        for sequence, handler in (
            ("Ctrl+Z", self._shortcut_undo),
            ("Ctrl+Y", self._shortcut_redo),
            ("Ctrl+Shift+Z", self._shortcut_redo),
        ):
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
            shortcut.activated.connect(handler)
            self._shortcuts.append(shortcut)

    def _shortcut_undo(self):
        if not self.isVisible():
            return
        focused = QApplication.focusWidget()
        if (
            isinstance(focused, QLineEdit)
            and not focused.isReadOnly()
            and focused.text()
            and focused.isUndoAvailable()
        ):
            focused.undo()
            return
        self.undo()

    def _shortcut_redo(self):
        if not self.isVisible():
            return
        self.redo()

    def _record(self, entry: _HistoryEntry) -> None:
        self._undo_stack.append(entry)
        if len(self._undo_stack) > MAX_HISTORY:
            self._undo_stack.pop(0)
        self._redo_stack.clear()

    def _apply_entry(self, entry: _HistoryEntry, *, reverse: bool = False) -> bool:
        expected, target = (entry.after, entry.before) if reverse else (entry.before, entry.after)
        links = self.repository.apply_task_change(expected, target, entry.file_ids)
        if links is None:
            self._toast("这条工单已被其他操作修改，已跳过这次操作")
            return False
        entry.file_ids = links
        return True

    def _replay(self, source, destination, action: str, *, reverse: bool):
        if not source:
            self._toast(f"没有可{action}的操作了")
            return
        entry = source[-1]
        if self._apply_entry(entry, reverse=reverse):
            destination.append(entry)
            self._toast(f"已{action}：{entry.label}")
        source.pop()
        self.refresh()

    def undo(self):
        self._replay(self._undo_stack, self._redo_stack, "撤回", reverse=True)

    def redo(self):
        self._replay(self._redo_stack, self._undo_stack, "重做", reverse=False)

    def _sync_history_buttons(self):
        self.undo_button.setEnabled(bool(self._undo_stack))
        self.redo_button.setEnabled(bool(self._redo_stack))
        self.undo_button.setToolTip(
            f"撤回：{self._undo_stack[-1].label}（Ctrl+Z）" if self._undo_stack
            else "暂无可撤回的操作"
        )
        self.redo_button.setToolTip(
            f"重做：{self._redo_stack[-1].label}（Ctrl+Y）" if self._redo_stack
            else "暂无可重做的操作"
        )

    def _toast(self, text: str):
        win = self.window()
        if hasattr(win, "show_toast"):
            win.show_toast(text)
        else:
            self.toast.pop(text)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.toast.reposition()

    def refresh_theme(self):
        self._tasks_sig = None
        if hasattr(self, "_page_header"):
            self._page_header.refresh_theme()
        if hasattr(self, "_input_icon_act"):
            from .icons import icon as painted_icon
            from .styles import _TEXT_TERTIARY
            self._input_icon_act.setIcon(painted_icon("edit", _TEXT_TERTIARY, 14))
        refresh_btn_icons(self)
        self.empty_state.refresh_theme()
        for card in (self.open_card, self.today_card, self.week_card):
            card.refresh_theme()
        self.refresh()

    def add_task(self):
        text = self.input.text().strip()
        if not text:
            return
        today = date.today()
        priority = self.priority.currentData() or "medium"
        task_id = self.repository.create_task(text, created_at=today, priority=priority)
        task = Task(text=text, created_at=today, priority=priority, id=task_id)
        self._record(_HistoryEntry(f"新增「{_short(text)}」", None, task))
        self.input.clear()
        self.refresh()

    def _save_edit(self, label: str, before: Task, after: Task | None):
        if before != after:
            entry = _HistoryEntry(label, before, after)
            if self._apply_entry(entry):
                self._record(entry)
        self.refresh()

    def toggle(self, task_id: int | None, state: int):
        task = self.repository.get_task(task_id) if task_id is not None else None
        if task is not None:
            done = state == Qt.CheckState.Checked.value
            label = "完成" if done else "取消完成"
            self._save_edit(f"{label}「{_short(task.text)}」", task,
                            replace(task, is_completed=done, completed_at=date.today() if done else None))

    def delete(self, task_id: int | None):
        task = self.repository.get_task(task_id) if task_id is not None else None
        if task is not None:
            self._save_edit(f"删除「{_short(task.text)}」", task, None)

    def edit_text(self, task_id: int, text: str):
        task = self.repository.get_task(task_id)
        text = text.strip()
        if task is not None and text:
            self._save_edit(f"修改为「{_short(text)}」", task, replace(task, text=text))

    def cycle_priority(self, task_id: int | None):
        task = self.repository.get_task(task_id) if task_id is not None else None
        if task is not None:
            next_priority = PRIORITY_CYCLE[(PRIORITY_CYCLE.index(task.priority) + 1) % len(PRIORITY_CYCLE)]
            self._save_edit(f"「{_short(task.text)}」改为{PRIORITY_LABELS[next_priority]}",
                            task, replace(task, priority=next_priority))

    def _add_header(self, text: str):
        from .styles import _TEXT_TERTIARY
        item = QListWidgetItem()
        item.setFlags(Qt.ItemFlag.NoItemFlags)
        label = QLabel(text)
        label.setStyleSheet(f"color:{_TEXT_TERTIARY};font-weight:700;padding:10px 4px 4px 4px;font-size:12px;")
        item.setSizeHint(label.sizeHint())
        self.list.addItem(item)
        self.list.setItemWidget(item, label)

    def _change_page(self, step: int):
        self._page_index += step
        self.refresh()
        self.list.scrollToTop()

    def refresh(self):
        from .styles import get_theme
        tasks = self.repository.list_tasks()
        open_tasks = [t for t in tasks if not t.is_completed]
        done_tasks = [t for t in tasks if t.is_completed]

        today = date.today()
        week_start, week_end = week_bounds(today)
        self.open_card.set_value(len(open_tasks))
        self.today_card.set_value(sum(1 for t in done_tasks if t.completed_at == today))
        self.week_card.set_value(
            sum(1 for t in done_tasks if t.completed_at and week_start <= t.completed_at <= week_end)
        )

        last_page = max(0, (len(tasks) - 1) // self.PAGE_SIZE)
        self._page_index = min(max(0, self._page_index), last_page)
        first = self._page_index * self.PAGE_SIZE
        visible = tasks[first:first + self.PAGE_SIZE]
        self.pager.setVisible(last_page > 0)
        self.previous_page.setEnabled(self._page_index > 0)
        self.next_page.setEnabled(self._page_index < last_page)
        self.page_label.setText(f"第 {self._page_index + 1} / {last_page + 1} 页")
        sig = (get_theme(), len(open_tasks), len(done_tasks), tuple(visible))
        if sig != getattr(self, "_tasks_sig", None):
            self._tasks_sig = sig
            self.list.setUpdatesEnabled(False)
            try:
                self.list.clear()
                self.stack.setCurrentWidget(self.list if tasks else self.empty_state)
                last_status = None
                for task in visible:
                    if task.is_completed != last_status:
                        label = f"已完成（{len(done_tasks)}）" if task.is_completed else f"进行中（{len(open_tasks)}）"
                        self._add_header(label)
                        last_status = task.is_completed
                    self._add_task_row(task)
            finally:
                self.list.setUpdatesEnabled(True)

        self._sync_history_buttons()
        self.toast.restyle()
        win = self.window()
        if hasattr(win, "refresh_nav_badges"):
            win.refresh_nav_badges()

    def _add_task_row(self, task: Task):
        item = QListWidgetItem()
        row = TaskRow(task, self)
        item.setSizeHint(row.sizeHint())
        self.list.addItem(item)
        self.list.setItemWidget(item, row)
