# -*- coding: utf-8 -*-
"""工作台首页，汇总素材、常用设计工具和待办工单。"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView, QBoxLayout, QCheckBox, QFrame, QGridLayout, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..models import Task
from ..repository import Repository
from .icons import icon_pixmap, to_qcolor
from .layout import page_body
from . import styles as S
from .styles import PillBadgeDelegate
from .empty_state import EmptyStatePanel
from .studio_kit import (
    StudioHeroBanner, StudioMetricCard, StudioIconBadge,
    make_section_header, refresh_btn_icons, set_btn_icon, tone_qcolor,
)

_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")
_PSD_EXTS = (".psd", ".psb")
_EXCEL_EXTS = (".xlsx", ".xlsm")

PRIORITY_LABELS = {"high": "高优", "medium": "普通", "low": "低优"}
PRIORITY_CYCLE = ["medium", "high", "low"]


class _WorkflowPanel(QFrame):
    """按设计阶段分组的工具入口，支持鼠标和键盘导航。"""
    nodeClicked = Signal(int)

    STAGES = (
        (
            "01", "emerald", "素材归集",
            (
                (2, "bottle", "免抠产品入库", "透明底 PNG 归档与校验"),
                (3, "archive", "桌面散图归位", "按年月自动分类归档"),
            ),
        ),
        (
            "02", "cyan", "工单预处理",
            (
                (7, "cleaner", "工单符号清洗", "清除非法字符与零宽符"),
                (10, "group", "工单批量建组", "提取品名批量建图层组"),
            ),
        ),
        (
            "03", "indigo", "PSD 批量加工",
            (
                (9, "text", "PSD 批量换字", "扫描文字层精确整串替换"),
                (8, "layers", "PSD 切组导图", "合成公共层批量导出 PNG"),
            ),
        ),
        (
            "04", "amber", "排期与复盘",
            (
                (4, "task", "工单排期提醒", "优先级排期与系统提醒"),
                (6, "chart", "周清月度总结", "自动汇总周报与产出趋势"),
            ),
        ),
    )

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 16)
        layout.setSpacing(12)
        title = QLabel("设计工作流")
        title.setObjectName("HomeSectionTitle")
        layout.addWidget(title)
        self.grid = QGridLayout()
        self.grid.setSpacing(12)
        layout.addLayout(self.grid)
        self.stages = []
        for step, tone, stage_title, tools in self.STAGES:
            stage = QFrame()
            stage.setObjectName("WorkflowStage")
            column = QVBoxLayout(stage)
            column.setContentsMargins(8, 8, 8, 7)
            column.setSpacing(3)
            heading = QLabel(f"{step}  ·  {stage_title}")
            heading.setObjectName("WorkflowHeading")
            column.addWidget(heading)
            for page, name, label, description in tools:
                button = QPushButton()
                button.setObjectName("WorkflowTool")
                button.setAccessibleName(label)
                button.setAccessibleDescription(description)
                button.setToolTip(description)
                button.setCursor(Qt.CursorShape.PointingHandCursor)
                button.setFixedHeight(45)
                row = QHBoxLayout(button)
                row.setContentsMargins(6, 0, 8, 0)
                row.setSpacing(8)
                badge = StudioIconBadge(name, tone=tone, size=26, icon_size=14)
                row.addWidget(badge)
                text = QVBoxLayout()
                text.setSpacing(0)
                text.setAlignment(Qt.AlignmentFlag.AlignVCenter)
                for value, role in ((label, "ToolName"), (description, "ToolDetail")):
                    line = QLabel(value)
                    line.setObjectName(role)
                    text.addWidget(line)
                row.addLayout(text, 1)
                arrow = QLabel("›")
                arrow.setObjectName("ToolArrow")
                row.addWidget(arrow)
                for child in button.findChildren(QWidget):
                    child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                button.clicked.connect(lambda _checked=False, target=page: self.nodeClicked.emit(target))
                column.addWidget(button)
            self.stages.append(stage)
        self.refresh_theme()

    def refresh_theme(self):
        self.setStyleSheet(f"""
            QLabel#HomeSectionTitle {{ font-size: 16px; font-weight: 700; }}
            QFrame#WorkflowStage {{ background: {S._SURFACE_2}; border-radius: 10px; }}
            QLabel#WorkflowHeading {{ color: {S._TEXT_SECONDARY}; font-size: 12px;
                font-weight: 600; padding-left: 5px; }}
            QPushButton#WorkflowTool {{ background: transparent; border: 1px solid transparent;
                padding: 0; border-radius: 7px; min-height: 43px; max-height: 43px; }}
            QPushButton#WorkflowTool:hover {{ background: {S._CARD_BG}; border-color: {S._BORDER}; }}
            QPushButton#WorkflowTool:focus {{ background: {S._CARD_BG}; border-color: {S._ACCENT}; }}
            QPushButton#WorkflowTool:pressed {{ background: {S._ACCENT_LIGHT}; }}
            QLabel#ToolName {{ font-size: 13px; color: {S._TEXT_PRIMARY}; font-weight: 600; }}
            QLabel#ToolDetail {{ font-size: 11px; color: {S._TEXT_SECONDARY}; }}
            QLabel#ToolArrow {{ font-size: 17px; color: {S._TEXT_SECONDARY}; }}
        """)

    def set_compact(self, compact: bool):
        columns = 2 if compact else 4
        for index, stage in enumerate(self.stages):
            self.grid.addWidget(stage, index // columns, index % columns)
        for index in range(4):
            self.grid.setColumnStretch(index, int(index < columns))


class _HomeTaskRow(QFrame):
    """首页左下面板内的极简工单行：干净留白 + 悬停微亮 + 低饱和标签 + 勾选完成。"""

    def __init__(self, task: Task, on_toggle, parent=None):
        super().__init__(parent)
        self._priority = task.priority or "medium"
        self._hover = False
        self.setStyleSheet("background: transparent; border: 0;")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(13, 8, 12, 8)
        lay.setSpacing(10)

        cb = QCheckBox()
        cb.setChecked(task.is_completed)
        cb.stateChanged.connect(lambda state, tid=task.id: on_toggle(tid, state))
        lay.addWidget(cb)

        lbl = QLabel(task.text)
        lbl.setStyleSheet(
            f"color: {S._TEXT_PRIMARY}; font-size: 13px; font-weight: 500; background: transparent; border: 0;"
        )
        lay.addWidget(lbl, 1)

        bg, fg = S.priority_badge_colors(self._priority)
        badge = QLabel(PRIORITY_LABELS.get(self._priority, "普通"))
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setFixedHeight(22)
        badge.setStyleSheet(
            f"background: {bg}; color: {fg}; border: 1px solid transparent;"
            " border-radius: 6px; padding: 0 8px; font-size: 11px; font-weight: 600;"
        )
        lay.addWidget(badge)

    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        dark = S.get_theme() == "dark"
        w, h = float(self.width()), float(self.height())
        rect = QRectF(0.5, 0.5, w - 1.0, h - 1.0)
        tone = "rose" if self._priority == "high" else ("indigo" if self._priority == "medium" else "slate")
        t_c = tone_qcolor(tone, dark)
        if self._hover:
            bd = QColor(t_c.red(), t_c.green(), t_c.blue(), 95 if dark else 75)
            bg = QColor("#181D2B") if dark else QColor("#FFFFFF")
        else:
            bd = to_qcolor(S._BORDER_LIGHT)
            bg = to_qcolor(S._SURFACE_2)
        p.setPen(QPen(bd, 1.0))
        p.setBrush(bg)
        p.drawRoundedRect(rect, 10.0, 10.0)
        # 左侧 3px 优先级语义条
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(t_c)
        p.drawRoundedRect(QRectF(4.0, 8.0, 3.0, h - 16.0), 1.5, 1.5)
        p.end()


class HomePage(QWidget):
    """本地素材与工单的工作概览。"""

    def __init__(self, repository: Repository, parent=None):
        super().__init__(parent)
        self.repository = repository
        self._quick_priority = "medium"
        self._build_ui()

    def _build_ui(self):
        root = page_body(self, spacing=14, max_width=1560, margins=(18, 4, 24, 18), scrollable=True)

        self.hero_banner = StudioHeroBanner()
        self.greeting = self.hero_banner.greeting_label
        self.date_line = self.hero_banner.subtitle_label
        self.hero_banner.add_action("添加产品", "bottle", lambda: self._open_add_product(), primary=True)
        self.hero_banner.add_action("工单批量建组", "group", lambda: self._switch_to(10))
        self.hero_banner.add_action("PSD 批量换字", "text", lambda: self._switch_to(9))
        root.addWidget(self.hero_banner)

        cards_row = QGridLayout()
        self._cards_layout = cards_row
        cards_row.setSpacing(14)

        self.card_product = StudioMetricCard(
            title="已索引图片",
            value="0",
            icon_name="bottle",
            tone="emerald",
            tag_text="拖入 PNG",
            action_hint="添加产品图  →",
            accept_drops=True,
            clickable=True,
        )
        self.card_product.clicked.connect(lambda: self._open_add_product())
        self.card_product.filesDropped.connect(self._on_product_files_dropped)

        self.card_psd = StudioMetricCard(
            title="PSD 源稿",
            value="0",
            icon_name="layers",
            tone="indigo",
            tag_text="拖入 PSD",
            action_hint="按图层组导图  →",
            accept_drops=True,
            clickable=True,
        )
        self.card_psd.clicked.connect(lambda: self._switch_to(8))
        self.card_psd.filesDropped.connect(self._on_psd_files_dropped)

        self.card_cleaner = StudioMetricCard(
            title="素材总数",
            value="0",
            icon_name="group",
            tone="violet",
            tag_text="拖入 Excel",
            action_hint="工单批量建组  →",
            accept_drops=True,
            clickable=True,
        )
        self.card_cleaner.clicked.connect(lambda: self._switch_to(10))
        self.card_cleaner.filesDropped.connect(self._on_excel_files_dropped)

        self.card_output = StudioMetricCard(
            title="本月更新图片",
            value="0",
            icon_name="chart",
            tone="amber",
            action_hint="查看周报与产出趋势  →",
            clickable=True,
        )
        self.card_output.clicked.connect(lambda: self._switch_to(6))

        self._hero_cards = (
            self.card_product,
            self.card_psd,
            self.card_cleaner,
            self.card_output,
        )
        root.addLayout(cards_row)

        self.workflow_canvas = _WorkflowPanel()
        self.workflow_canvas.nodeClicked.connect(self._switch_to)
        root.addWidget(self.workflow_canvas)

        lower_row = QHBoxLayout()
        self._lower_layout = lower_row
        lower_row.setSpacing(16)

        self.left_bento = self._build_tasks_bento()
        self.right_bento = self._build_recent_bento()
        lower_row.addWidget(self.left_bento, 5)
        lower_row.addWidget(self.right_bento, 7)
        root.addLayout(lower_row, 1)

        self.refresh()
        self._compact_layout = None
        self._update_compact_layout()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_compact_layout()

    def _update_compact_layout(self):
        if not hasattr(self, "_lower_layout"):
            return
        compact = self.width() < 960
        if compact == getattr(self, "_compact_layout", None):
            return
        self._compact_layout = compact
        columns = 2 if compact else 4
        for card in self._hero_cards:
            self._cards_layout.removeWidget(card)
        for index, card in enumerate(self._hero_cards):
            card.setFixedHeight(120 if compact else 126)
            self._cards_layout.addWidget(card, index // columns, index % columns)
        self.workflow_canvas.set_compact(compact)
        self._lower_layout.setDirection(
            QBoxLayout.Direction.TopToBottom if compact else QBoxLayout.Direction.LeftToRight)

    def _build_tasks_bento(self) -> QFrame:
        box = QFrame()
        box.setObjectName("Card")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(10)

        head, _tb_badge, _tb_lbl = make_section_header("task", "待办工单", "indigo")
        self.open_task_pill = QLabel("0 项待办")
        self.open_task_pill.setObjectName("TagChip")
        head.addWidget(self.open_task_pill)
        head.addStretch()
        more_btn = QPushButton("管理全部 ›")
        more_btn.setObjectName("GhostButton")
        more_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        more_btn.clicked.connect(lambda: self._switch_to(4))
        head.addWidget(more_btn)
        lay.addLayout(head)

        add_row = QHBoxLayout()
        add_row.setSpacing(8)

        self.priority_btn = QPushButton("普通")
        self.priority_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.priority_btn.setFixedHeight(36)
        self.priority_btn.setToolTip("点击切换新建工单的优先级：普通 → 高优 → 低优")
        self.priority_btn.clicked.connect(self._cycle_quick_priority)
        self._style_priority_btn()
        add_row.addWidget(self.priority_btn)

        self.quick_task_input = QLineEdit()
        self.quick_task_input.setFixedHeight(36)
        self.quick_task_input.setPlaceholderText("输入工单，按回车添加…")
        self.quick_task_input.returnPressed.connect(self._quick_add_task)
        add_row.addWidget(self.quick_task_input, 1)

        add_btn = QPushButton(" 添加")
        add_btn.setObjectName("PrimaryButton")
        set_btn_icon(add_btn, "plus", "#FFFFFF", 14)
        add_btn.setFixedHeight(36)
        add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        add_btn.clicked.connect(self._quick_add_task)
        add_row.addWidget(add_btn)
        lay.addLayout(add_row)

        self.home_task_list = QListWidget()
        self.home_task_list.setSpacing(6)
        self.home_task_list.setMinimumHeight(180)
        lay.addWidget(self.home_task_list, 1)
        return box

    def _cycle_quick_priority(self):
        idx = PRIORITY_CYCLE.index(self._quick_priority)
        self._quick_priority = PRIORITY_CYCLE[(idx + 1) % len(PRIORITY_CYCLE)]
        self._style_priority_btn()

    def _style_priority_btn(self):
        bg, fg = S.priority_badge_colors(self._quick_priority)
        label = PRIORITY_LABELS.get(self._quick_priority, "普通")
        self.priority_btn.setText(label)
        self.priority_btn.setStyleSheet(
            f"QPushButton {{ background: {bg}; color: {fg}; border: 1px solid {S._BORDER};"
            f" border-radius: 10px; padding: 0 13px; font-size: 12.5px; font-weight: 600; }}"
        )

    def _build_recent_bento(self) -> QFrame:
        box = QFrame()
        box.setObjectName("Card")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(10)

        head, _rb_badge, _rb_lbl = make_section_header("library", "最近更新的素材", "emerald")
        self.recent_hint = QLabel("双击打开文件")
        self.recent_hint.setObjectName("HintLabel")
        head.addWidget(self.recent_hint)
        head.addStretch()
        lib_btn = QPushButton("进入素材库 ›")
        lib_btn.setObjectName("GhostButton")
        lib_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        lib_btn.clicked.connect(lambda: self._switch_to(1))
        head.addWidget(lib_btn)
        lay.addLayout(head)

        self.knowledge_table = QTableWidget(0, 4)
        self.knowledge_table.setObjectName("BorderlessTable")
        self.knowledge_table.setHorizontalHeaderLabels(["文件名称", "类型", "更新时间", "大小"])
        hdr = self.knowledge_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.knowledge_table.setColumnWidth(1, 92)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.knowledge_table.verticalHeader().hide()
        self.knowledge_table.verticalHeader().setDefaultSectionSize(40)
        self.knowledge_table.setShowGrid(False)
        self.knowledge_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.knowledge_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._pill_delegate = PillBadgeDelegate(self.knowledge_table)
        self.knowledge_table.setItemDelegateForColumn(1, self._pill_delegate)
        self.knowledge_table.setMinimumHeight(180)
        self.knowledge_table.cellDoubleClicked.connect(self._on_table_row_activated)
        lay.addWidget(self.knowledge_table, 1)
        self.recent_empty = EmptyStatePanel("image", frameless=True)
        self.recent_empty.set_content(
            "暂无素材记录", "打开素材库，选择需要索引的文件夹。", "打开素材库")
        self.recent_empty.action_button.clicked.connect(lambda: self._switch_to(1))
        lay.addWidget(self.recent_empty, 1)
        return box

    def _quick_add_task(self):
        text = self.quick_task_input.text().strip()
        if not text:
            return
        self.repository.create_task(text, priority=self._quick_priority)
        self.quick_task_input.clear()
        self._refresh_after_task_change()

    def _refresh_after_task_change(self):
        self.refresh()
        win = self.window()
        if hasattr(win, "refresh_nav_badges"):
            win.refresh_nav_badges()

    def _toggle_home_task(self, task_id: int | None, state: int):
        if task_id is None:
            return
        if state == Qt.CheckState.Checked.value:
            self.repository.complete_task(task_id)
        else:
            self.repository.reopen_task(task_id)
        self._refresh_after_task_change()

    def _switch_to(self, index: int):
        window = self.window()
        if hasattr(window, "switch_page"):
            window.switch_page(index)

    def _open_add_product(self, paths: list[str] | None = None):
        window = self.window()
        if hasattr(window, "open_add_product"):
            window.open_add_product(paths=paths, switch_to_page=True)
            return
        product_page = getattr(window, "product_page", None)
        if product_page is not None and hasattr(product_page, "open_add_product_dialog"):
            added = product_page.open_add_product_dialog(initial_paths=paths)
            if added:
                self.refresh()
                self._switch_to(2)

    def _on_product_files_dropped(self, paths: list[str]):
        valid = [
            p for p in paths
            if Path(p).is_dir() or Path(p).suffix.lower() in _IMAGE_EXTS
        ]
        if valid:
            self._open_add_product(valid)

    def _on_psd_files_dropped(self, paths: list[str]):
        psd_files = [p for p in paths if Path(p).suffix.lower() in _PSD_EXTS]
        window = self.window()
        if psd_files and hasattr(window, "open_psd_tool"):
            window.open_psd_tool(psd_files)

    def _on_excel_files_dropped(self, paths: list[str]):
        excel_files = [p for p in paths if Path(p).suffix.lower() in _EXCEL_EXTS]
        if not excel_files:
            return
        window = self.window()
        menu = QMenu(self)
        act_group = menu.addAction("用此工单批量建 PS 图层组")
        act_clean = menu.addAction("用此工单清洗特殊符号")
        chosen = menu.exec(self.cursor().pos())
        if chosen is act_clean and hasattr(window, "open_cleaner_tool"):
            window.open_cleaner_tool(excel_files)
        elif chosen is act_group and hasattr(window, "open_group_builder"):
            window.open_group_builder(excel_files)

    def _on_table_row_activated(self, row: int, _col: int):
        item = self.knowledge_table.item(row, 0)
        if item is None:
            return
        payload = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(payload, str) and payload:
            if payload.startswith("page:"):
                self._switch_to(int(payload.split(":")[1]))
            elif Path(payload).exists():
                from ..preview import open_file
                open_file(payload)

    def refresh_theme(self):
        self._tasks_sig = None
        self._files_sig = None
        self._style_priority_btn()
        self.recent_empty.refresh_theme()
        refresh_btn_icons(self)
        if hasattr(self, "hero_banner"):
            self.hero_banner.refresh_theme()
        for c in self._hero_cards:
            c.update()
        self.workflow_canvas.refresh_theme()
        self.refresh()

    def _populate_tasks_list(self):
        try:
            total, open_tasks = self.repository.home_task_summary()
        except Exception:
            total, open_tasks = 0, []

        self.open_task_pill.setText(f"{total} 项待办")
        sig = (
            S.get_theme(),
            tuple((t.id, t.text, t.priority, t.is_completed) for t in open_tasks),
        )
        if sig == getattr(self, "_tasks_sig", None):
            return
        self._tasks_sig = sig

        self.home_task_list.setUpdatesEnabled(False)
        try:
            self.home_task_list.clear()
            if not open_tasks:
                item = QListWidgetItem()
                item.setFlags(Qt.ItemFlag.NoItemFlags)
                empty_box = QWidget()
                el = QVBoxLayout(empty_box)
                el.setContentsMargins(12, 26, 12, 20)
                el.setSpacing(6)
                el.setAlignment(Qt.AlignmentFlag.AlignCenter)
                ic = QLabel()
                ic.setAlignment(Qt.AlignmentFlag.AlignCenter)
                ic.setPixmap(icon_pixmap("check_circle", tone_qcolor("emerald"), 26))
                el.addWidget(ic)
                t1 = QLabel("暂无待办工单")
                t1.setObjectName("SubSectionTitle")
                t1.setAlignment(Qt.AlignmentFlag.AlignCenter)
                el.addWidget(t1)
                t2 = QLabel("添加工单后，可在这里勾选完成。")
                t2.setObjectName("HintLabel")
                t2.setAlignment(Qt.AlignmentFlag.AlignCenter)
                el.addWidget(t2)
                item.setSizeHint(empty_box.sizeHint())
                self.home_task_list.addItem(item)
                self.home_task_list.setItemWidget(item, empty_box)
                return

            for task in open_tasks:
                item = QListWidgetItem()
                row_widget = _HomeTaskRow(task, self._toggle_home_task)
                item.setSizeHint(row_widget.sizeHint())
                self.home_task_list.addItem(item)
                self.home_task_list.setItemWidget(item, row_widget)
        finally:
            self.home_task_list.setUpdatesEnabled(True)

    def _populate_knowledge_table(self):
        rows_data: list[tuple[str, str, tuple[str, str], str, str, str]] = []

        cat_meta = {
            "psd": ("PSD 源稿", (S._BADGE_PSD_BG, S._BADGE_PSD_FG)),
            "image": ("图片素材", (S._BADGE_IMAGE_BG, S._BADGE_IMAGE_FG)),
            "source": ("设计源文件", (S._BADGE_PSD_BG, S._BADGE_PSD_FG)),
            "pdf": ("PDF 文档", (S._BADGE_PDF_BG, S._BADGE_PDF_FG)),
            "workorder": ("运营工单", (S._BADGE_WORKORDER_BG, S._BADGE_WORKORDER_FG)),
        }
        try:
            recent_files = self.repository.list_files(limit=8)
            for f in recent_files:
                status_txt, colors = cat_meta.get(
                    f.category, ("其他文件", (S._BADGE_OTHER_BG, S._BADGE_OTHER_FG)),
                )
                dt_txt = datetime.fromtimestamp(f.modified_at).strftime("%Y-%m-%d %H:%M")
                size_kb = max(1, int(f.size_bytes / 1024))
                size_txt = f"{size_kb / 1024:.1f} MB" if size_kb >= 1024 else f"{size_kb} KB"
                rows_data.append((
                    f.file_name,
                    status_txt,
                    colors,
                    dt_txt,
                    size_txt,
                    f.absolute_path,
                ))
        except Exception:
            pass

        self.knowledge_table.setVisible(bool(rows_data))
        self.recent_empty.setVisible(not rows_data)
        self.recent_hint.setVisible(bool(rows_data))

        sig = (S.get_theme(), tuple((r[0], r[1], r[3], r[4], r[5]) for r in rows_data[:8]))
        if sig == getattr(self, "_files_sig", None):
            return
        self._files_sig = sig

        self.knowledge_table.setUpdatesEnabled(False)
        try:
            self.knowledge_table.setRowCount(len(rows_data))
            for row_idx, (subj, status_txt, pill_colors, dt_str, size_str, target) in enumerate(rows_data):
                subj_item = QTableWidgetItem(subj)
                subj_item.setToolTip(subj)
                subj_item.setData(Qt.ItemDataRole.UserRole, target)
                self.knowledge_table.setItem(row_idx, 0, subj_item)

                status_item = QTableWidgetItem(status_txt)
                status_item.setData(PillBadgeDelegate.PILL_ROLE, pill_colors)
                status_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.knowledge_table.setItem(row_idx, 1, status_item)

                for col_i, val in enumerate((dt_str, size_str), start=2):
                    it = QTableWidgetItem(val)
                    it.setForeground(to_qcolor(S._TEXT_SECONDARY))
                    self.knowledge_table.setItem(row_idx, col_i, it)
        finally:
            self.knowledge_table.setUpdatesEnabled(True)

    def refresh(self):
        from .. import organizer

        now = datetime.now()
        greet = (
            "早上好" if now.hour < 11 else
            "中午好" if now.hour < 13 else
            "下午好" if now.hour < 18 else "晚上好"
        )
        week = "一二三四五六日"[now.weekday()]
        self.greeting.setText(f"{greet}，视觉设计师")
        self.date_line.setText(f"{now.year}年{now.month}月{now.day}日  /  星期{week}")

        stats = self.repository.get_dashboard_stats(now)
        dest_tag = "归档就绪" if organizer.is_dest_accessible() else "归档待连接"

        self.card_product.set_metric(f"{stats['image']:,}", "张图片")
        self.card_psd.set_metric(f"{stats['psd']:,}", "份源稿")
        self.card_cleaner.set_metric(f"{stats['total']:,}", f"项 · {dest_tag}")
        self.card_cleaner.setToolTip(f"拖入 Excel 可选择建组或清洗。\n{dest_tag} · {organizer.DEST_DRIVE}")
        self.card_output.set_metric(f"{stats['month_images']:,}", f"张 · 今日完成 {stats['done_today']} 单")

        self._populate_tasks_list()
        self._populate_knowledge_table()
