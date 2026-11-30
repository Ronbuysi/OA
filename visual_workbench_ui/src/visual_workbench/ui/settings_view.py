# -*- coding: utf-8 -*-
"""设置页：外观（深浅色、磨砂背景、启动动画开关与预览）、数据维护、归档位置、关于。"""
from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, QObject, QRunnable, Qt, Signal, Slot
from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
    QPushButton, QVBoxLayout, QWidget,
)

from .. import maintenance, organizer
from ..config import APP_FULL_VERSION, app_data_dir, database_path, preview_cache_dir
from ..perf import lightweight_mode
from ..repository import Repository
from .icons import icon as painted_icon
from .layout import page_body
from . import styles as S
from .styles import get_theme

APP_VERSION = APP_FULL_VERSION


class _CleanupSignals(QObject):
    done = Signal(object)
    failed = Signal(str)


class _CleanupWorker(QRunnable):
    """后台执行缓存清理：要删的文件多时删除本身也要花时间，别卡住界面。"""

    def __init__(self, db_path: Path, plan: maintenance.CleanupPlan):
        super().__init__()
        self.db_path = db_path
        self.plan = plan
        self.signals = _CleanupSignals()

    @Slot()
    def run(self):
        try:
            removed, rows, backup = maintenance.apply_cleanup(self.db_path, self.plan)
            self._emit(self.signals.done, (removed, rows, backup))
        except Exception as exc:
            self._emit(self.signals.failed, str(exc))

    @staticmethod
    def _emit(signal, payload):
        try:
            signal.emit(payload)
        except RuntimeError:
            pass


def _section(title: str, subtitle: str = "", *, icon_name: str = "sliders", tone: str = "indigo") -> tuple[QFrame, QVBoxLayout]:
    from .studio_kit import make_section_header

    card = QFrame()
    card.setObjectName("GlassCard")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(24, 18, 24, 18)
    layout.setSpacing(10)
    head_row, _b, _l = make_section_header(icon_name, title, tone)
    head_row.addStretch()
    layout.addLayout(head_row)
    if subtitle:
        note = QLabel(subtitle)
        note.setObjectName("HintLabel")
        note.setWordWrap(True)
        layout.addWidget(note)
    return card, layout


def _stat_line(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("BodyLabel")
    label.setWordWrap(True)
    return label


class _ThemePreviewCard(QFrame):
    """可视化主题预览卡（macOS / Linear 风格：点击即可直切 Alabaster 浅色 / Obsidian 深色）。"""

    chosen = Signal(str)

    def __init__(self, theme_key: str, title: str, subtitle: str, parent=None):
        super().__init__(parent)
        self.theme_key = theme_key
        self._title = title
        self._subtitle = subtitle
        self._hover = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(104)

    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.chosen.emit(self.theme_key)
            return
        super().mousePressEvent(event)

    def paintEvent(self, event):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        active = get_theme() == self.theme_key
        is_dark_swatch = self.theme_key == "dark"
        app_dark = get_theme() == "dark"
        w, h = float(self.width()), float(self.height())
        rect = QRectF(1.0, 1.0, w - 2.0, h - 2.0)

        accent = QColor("#818CF8" if app_dark else "#4F46E5")
        card_bg = QColor("#151925" if app_dark else "#F8FAFD")
        bd = accent if active else (QColor(accent.red(), accent.green(), accent.blue(), 110) if self._hover else QColor(255, 255, 255, 22) if app_dark else QColor("#D8DFEB"))
        p.setPen(QPen(bd, 1.8 if active else 1.0))
        p.setBrush(card_bg)
        p.drawRoundedRect(rect, 14.0, 14.0)

        # 左侧迷你窗口缩略图
        mini = QRectF(12.0, 14.0, 108.0, 76.0)
        m_bg = QColor("#0B0E16") if is_dark_swatch else QColor("#EEF2F8")
        m_card = QColor("#171C2A") if is_dark_swatch else QColor("#FFFFFF")
        m_bd = QColor(255, 255, 255, 28) if is_dark_swatch else QColor("#D5DDEA")
        p.setPen(QPen(m_bd, 1.0))
        p.setBrush(m_bg)
        p.drawRoundedRect(mini, 8.0, 8.0)

        # 迷你侧栏 + 迷你极光横幅 + 迷你指标卡
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(m_card)
        p.drawRoundedRect(QRectF(mini.x() + 5, mini.y() + 6, 22, 64), 4.0, 4.0)
        p.setBrush(QColor("#6366F1" if is_dark_swatch else "#4F46E5"))
        p.drawRoundedRect(QRectF(mini.x() + 8, mini.y() + 18, 16, 6), 2.5, 2.5)

        hero = QRectF(mini.x() + 31, mini.y() + 6, 71, 20)
        hg = QLinearGradient(hero.topLeft(), hero.bottomRight())
        hg.setColorAt(0.0, QColor("#353249" if is_dark_swatch else "#FAF8FF"))
        hg.setColorAt(1.0, QColor("#504463" if is_dark_swatch else "#DFDAF7"))
        p.setBrush(hg)
        p.drawRoundedRect(hero, 4.0, 4.0)

        p.setBrush(m_card)
        p.drawRoundedRect(QRectF(mini.x() + 31, mini.y() + 30, 33, 18), 4.0, 4.0)
        p.drawRoundedRect(QRectF(mini.x() + 69, mini.y() + 30, 33, 18), 4.0, 4.0)
        p.drawRoundedRect(QRectF(mini.x() + 31, mini.y() + 52, 71, 18), 4.0, 4.0)

        # 右侧文案与选中标记
        tx = mini.right() + 14.0
        tw = max(40.0, w - tx - 14.0)
        f_t = QFont(self.font())
        f_t.setPixelSize(13.5)
        f_t.setWeight(QFont.Weight.Bold)
        p.setFont(f_t)
        p.setPen(QColor("#F4F6FA" if app_dark else "#0F172A"))
        p.drawText(QRectF(tx, 22.0, tw, 22.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._title)

        f_s = QFont(self.font())
        f_s.setPixelSize(11.5)
        p.setFont(f_s)
        p.setPen(QColor("#8C98AD" if app_dark else "#64748B"))
        p.drawText(QRectF(tx, 46.0, tw, 36.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap, self._subtitle)

        if active:
            pill = QRectF(w - 64.0, 12.0, 52.0, 20.0)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(accent.red(), accent.green(), accent.blue(), 42 if app_dark else 24))
            p.drawRoundedRect(pill, 6.0, 6.0)
            f_p = QFont(self.font())
            f_p.setPixelSize(10.5)
            f_p.setWeight(QFont.Weight.Bold)
            p.setFont(f_p)
            p.setPen(accent)
            p.drawText(pill, Qt.AlignmentFlag.AlignCenter, "已启用")
        p.end()


class _StatsProbeSignals(QObject):
    done = Signal(int, int, int, int)


class _StatsProbeWorker(QRunnable):
    """后台统计数据库体积与缩略图缓存文件数，避免点击「设置」页时同步遍历磁盘卡顿。"""

    def __init__(self, db_path: Path, cache_dir: Path):
        super().__init__()
        self.db_path = db_path
        self.cache_dir = cache_dir
        self.signals = _StatsProbeSignals()

    @Slot()
    def run(self):
        import sqlite3

        total = 0
        try:
            if self.db_path.exists():
                with sqlite3.connect(self.db_path) as conn:
                    row = conn.execute("SELECT COUNT(*) FROM files WHERE is_available = 1").fetchone()
                    if row:
                        total = int(row[0])
        except Exception:
            total = 0
        try:
            db_bytes = self.db_path.stat().st_size
        except OSError:
            db_bytes = 0
        files, cache_bytes = maintenance.cache_usage(self.cache_dir)
        try:
            self.signals.done.emit(total, db_bytes, files, cache_bytes)
        except RuntimeError:
            pass


def _setting_divider() -> QFrame:
    div = QFrame()
    div.setObjectName("Divider")
    return div


class SettingsPage(QWidget):
    def __init__(self, repository: Repository, thread_pool, parent=None):
        super().__init__(parent)
        self.repository = repository
        self.thread_pool = thread_pool
        self._build_ui()
        self.refresh()

    def _build_ui(self):
        from .studio_kit import StudioPageHeader

        root = page_body(self, spacing=16, margins=(22, 10, 24, 20), scrollable=True)

        self._page_header = StudioPageHeader(
            "sliders",
            "设置",
            "PREFERENCES",
            "管理工作台主题外观、启动流光动画、数据库缓存维护与智能归档目标路径",
            tone="indigo",
        )
        root.addWidget(self._page_header)

        root.addWidget(self._build_appearance())
        root.addWidget(self._build_data())
        root.addWidget(self._build_archive())
        root.addWidget(self._build_about())
        root.addStretch()

    def refresh_theme(self):
        from .studio_kit import refresh_btn_icons
        if hasattr(self, "_page_header"):
            self._page_header.refresh_theme()
        refresh_btn_icons(self)
        self.refresh()

    def _build_appearance(self) -> QFrame:
        from .studio_kit import set_btn_icon

        card, layout = _section(
            "外观与启动体验",
            "浅色采用 Alabaster 珠光白卡与极光锚点横幅，深色采用 Obsidian 曜石微光面板。磨砂背景借用 Windows 系统材质"
            "（Win11 用 Mica，Win10 退回 Acrylic），并已启用源像素清屏防残影。",
            icon_name="sparkles",
            tone="indigo",
        )
        # 可视化主题预览双卡
        swatches = QHBoxLayout()
        swatches.setSpacing(12)
        self._swatch_light = _ThemePreviewCard("light", "Alabaster 浅色", "通透画廊白卡 · 高对比墨黑排印")
        self._swatch_dark = _ThemePreviewCard("dark", "Obsidian 深色", "灰紫画板 · 柔和高对比文字")
        self._swatch_light.chosen.connect(self._apply_theme_choice)
        self._swatch_dark.chosen.connect(self._apply_theme_choice)
        swatches.addWidget(self._swatch_light, 1)
        swatches.addWidget(self._swatch_dark, 1)
        layout.addLayout(swatches)
        layout.addWidget(_setting_divider())

        row = QHBoxLayout()
        row.setSpacing(12)
        self.theme_label = _stat_line("")
        row.addWidget(self.theme_label, 1)
        self.theme_button = QPushButton("")
        self.theme_button.setFixedHeight(32)
        self.theme_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.theme_button.clicked.connect(self._switch_theme)
        row.addWidget(self.theme_button)
        layout.addLayout(row)
        layout.addWidget(_setting_divider())

        perf_row = QHBoxLayout()
        self.performance_label = _stat_line("")
        perf_row.addWidget(self.performance_label, 1)
        self.performance_combo = QComboBox()
        self.performance_combo.setAccessibleName("性能模式")
        for label, value in (("自动选择", "auto"), ("轻量", "low"), ("标准", "standard")):
            self.performance_combo.addItem(label, value)
        self.performance_combo.currentIndexChanged.connect(self._change_performance)
        perf_row.addWidget(self.performance_combo)
        layout.addLayout(perf_row)
        layout.addWidget(_setting_divider())

        blur_row = QHBoxLayout()
        blur_row.setSpacing(12)
        self.backdrop_label = _stat_line("")
        blur_row.addWidget(self.backdrop_label, 1)
        self.backdrop_button = QPushButton("")
        self.backdrop_button.setFixedHeight(32)
        self.backdrop_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.backdrop_button.clicked.connect(self._toggle_backdrop)
        blur_row.addWidget(self.backdrop_button)
        layout.addLayout(blur_row)
        layout.addWidget(_setting_divider())

        splash_row = QHBoxLayout()
        splash_row.setSpacing(10)
        self.splash_label = _stat_line("")
        splash_row.addWidget(self.splash_label, 1)
        self.preview_splash_button = QPushButton(" 预览启动动画")
        self.preview_splash_button.setObjectName("GhostAccentButton")
        self.preview_splash_button.setFixedHeight(32)
        set_btn_icon(self.preview_splash_button, "eye", "accent", 14)
        self.preview_splash_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.preview_splash_button.clicked.connect(self._preview_splash)
        splash_row.addWidget(self.preview_splash_button)
        self.splash_button = QPushButton("")
        self.splash_button.setFixedHeight(32)
        self.splash_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.splash_button.clicked.connect(self._toggle_splash)
        splash_row.addWidget(self.splash_button)
        layout.addLayout(splash_row)
        return card

    def _build_data(self) -> QFrame:
        from .studio_kit import set_btn_icon

        card, layout = _section(
            "数据维护",
            "预览缓存只放缩略图，删掉不影响原文件（下次浏览会自动重建）。"
            "源文件已经不在磁盘上的那份缓存属于纯垃圾，会被清掉。",
            icon_name="database",
            tone="cyan",
        )
        tiles_row = QHBoxLayout()
        tiles_row.setSpacing(12)

        tile_db = QFrame()
        tile_db.setObjectName("RecessedBox")
        t1 = QVBoxLayout(tile_db)
        t1.setContentsMargins(14, 10, 14, 10)
        t1.setSpacing(3)
        t1_cap = QLabel("索引资产与数据库体积")
        t1_cap.setObjectName("HintLabel")
        t1.addWidget(t1_cap)
        self.data_label = _stat_line("正在统计…")
        t1.addWidget(self.data_label)
        tiles_row.addWidget(tile_db, 1)

        tile_cache = QFrame()
        tile_cache.setObjectName("RecessedBox")
        t2 = QVBoxLayout(tile_cache)
        t2.setContentsMargins(14, 10, 14, 10)
        t2.setSpacing(3)
        t2_cap = QLabel("缩略图预览缓存占用")
        t2_cap.setObjectName("HintLabel")
        t2.addWidget(t2_cap)
        self.cache_label = _stat_line("正在统计…")
        t2.addWidget(self.cache_label)
        tiles_row.addWidget(tile_cache, 1)

        layout.addLayout(tiles_row)

        row = QHBoxLayout()
        row.setSpacing(10)
        refresh_button = QPushButton(" 刷新统计")
        set_btn_icon(refresh_button, "refresh", None, 14)
        refresh_button.setCursor(Qt.CursorShape.PointingHandCursor)
        refresh_button.clicked.connect(self.refresh)
        row.addWidget(refresh_button)
        self.clean_button = QPushButton(" 清理预览缓存")
        set_btn_icon(self.clean_button, "wand", None, 14)
        self.clean_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clean_button.clicked.connect(self._clean_cache)
        row.addWidget(self.clean_button)
        backup_button = QPushButton(" 备份数据库")
        backup_button.setObjectName("PrimaryButton")
        set_btn_icon(backup_button, "shield", "#FFFFFF", 14)
        backup_button.setCursor(Qt.CursorShape.PointingHandCursor)
        backup_button.clicked.connect(self._backup_database)
        row.addWidget(backup_button)
        open_button = QPushButton(" 打开数据目录")
        set_btn_icon(open_button, "folder", None, 14)
        open_button.setCursor(Qt.CursorShape.PointingHandCursor)
        open_button.clicked.connect(self._open_data_dir)
        row.addWidget(open_button)
        row.addStretch()
        layout.addLayout(row)
        return card

    def _build_archive(self) -> QFrame:
        from .studio_kit import set_btn_icon

        card, layout = _section(
            "归档位置",
            "「智能归档」页把散落的设计文件归位到哪个目录。若本机存在 G 盘默认沿用 G:\\，否则自动使用文档下的「视觉归档库」；"
            "换了盘或者使用移动硬盘可在此处自定义并随时修改。",
            icon_name="archive",
            tone="emerald",
        )
        row = QHBoxLayout()
        row.setSpacing(10)
        self.dest_input = QLineEdit()
        self.dest_input.setPlaceholderText(str(organizer.DEST_DRIVE))
        row.addWidget(self.dest_input, 1)
        browse = QPushButton(" 浏览…")
        set_btn_icon(browse, "folder", None, 14)
        browse.setCursor(Qt.CursorShape.PointingHandCursor)
        browse.clicked.connect(self._choose_dest)
        row.addWidget(browse)
        save = QPushButton(" 保存")
        save.setObjectName("PrimaryButton")
        set_btn_icon(save, "save", "#FFFFFF", 14)
        save.setCursor(Qt.CursorShape.PointingHandCursor)
        save.clicked.connect(self._save_dest)
        row.addWidget(save)
        reset = QPushButton(" 恢复默认")
        set_btn_icon(reset, "undo", None, 14)
        reset.setCursor(Qt.CursorShape.PointingHandCursor)
        reset.clicked.connect(self._reset_dest)
        row.addWidget(reset)
        layout.addLayout(row)
        self.dest_hint = _stat_line("")
        layout.addWidget(self.dest_hint)
        return card

    def _build_about(self) -> QFrame:
        card, layout = _section("关于", icon_name="shield", tone="violet")
        layout.addWidget(_stat_line(f"电商视觉工作台 {APP_VERSION}"))
        layout.addWidget(_stat_line("所有数据都存在本机，不上传任何地方。"))
        self.data_dir_label = _stat_line("")
        self.data_dir_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        layout.addWidget(self.data_dir_label)
        return card

    def _apply_theme_choice(self, target: str) -> None:
        window = self.window()
        if hasattr(window, "apply_theme") and target != get_theme():
            window.apply_theme(target)
            self.refresh()

    def refresh(self):
        theme = get_theme()
        if hasattr(self, "_swatch_light"):
            self._swatch_light.update()
            self._swatch_dark.update()
        self.theme_label.setText(f"当前：{'深色模式（Obsidian）' if theme == 'dark' else '浅色模式（Alabaster）'}")
        if theme == "dark":
            self.theme_button.setText(" 切换到浅色")
            self.theme_button.setIcon(painted_icon("sun", S._TEXT_SECONDARY, 15))
        else:
            self.theme_button.setText(" 切换到深色")
            self.theme_button.setIcon(painted_icon("moon", S._TEXT_SECONDARY, 15))

        preference = self.repository.get_setting("performance_mode", "auto")
        light = lightweight_mode(preference)
        with QSignalBlocker(self.performance_combo):
            self.performance_combo.setCurrentIndex(max(0, self.performance_combo.findData(preference)))
        self.performance_label.setText("性能模式 · 轻量（减少动效和预览并发）" if light else "性能模式 · 标准")
        self.backdrop_button.setEnabled(not light)
        self.splash_button.setEnabled(not light)
        backdrop_on = bool(getattr(self.window(), "_backdrop_enabled", False))
        self.backdrop_label.setText(
            "窗口磨砂背景：已开启（借系统材质，窗口半透明）" if backdrop_on
            else "窗口磨砂背景：未开启"
        )
        self.backdrop_button.setText("关闭" if backdrop_on else "开启")

        splash_on = self.repository.get_setting("startup_splash", "0") != "0"
        self.splash_label.setText(
            "程序启动流光动画：已开启（点击动画可随时跳过）" if splash_on
            else "程序启动流光动画：已关闭（直接打开主窗口）"
        )
        self.splash_button.setText("关闭" if splash_on else "开启")
        if light:
            self.backdrop_label.setText("窗口磨砂背景 · 轻量模式下暂停")
            self.splash_label.setText("启动动画 · 轻量模式下直接打开主窗口")
            self.backdrop_button.setText("暂停")
            self.splash_button.setText("暂停")


        if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            try:
                with self.repository._connection() as db:
                    total = db.execute(
                        "SELECT COUNT(*) AS n FROM files WHERE is_available = 1"
                    ).fetchone()["n"]
            except Exception:
                total = 0
            files, size = maintenance.cache_usage(preview_cache_dir())
            self._apply_probed_stats(total, self._db_size(), files, size)
        elif not getattr(self, "_stats_probe_inflight", False):
            self._stats_probe_inflight = True
            worker = _StatsProbeWorker(database_path(), preview_cache_dir())
            worker.signals.done.connect(self._on_stats_probed)
            self.thread_pool.start(worker)

        dest = organizer.DEST_DRIVE
        self.dest_input.setText(self.repository.get_archive_dest() or "")
        status_note, accessible = organizer.describe_dest_status()
        self.dest_hint.setText(
            f"当前归档到：{dest}（{status_note}）  ·  规则示例：{organizer.describe_dest()}"
        )
        self.dest_hint.setToolTip(str(dest))
        self.dest_hint.setStyleSheet(
            f"font-size:12.5px;background:transparent;border:0;"
            f"color:{S._TEXT_SECONDARY if accessible else S._DANGER};"
        )
        self.data_dir_label.setText(f"数据目录：{app_data_dir()}")

    def _on_stats_probed(self, total: int, db_bytes: int, files: int, size: int) -> None:
        self._stats_probe_inflight = False
        self._apply_probed_stats(total, db_bytes, files, size)

    def _apply_probed_stats(self, total: int, db_bytes: int, files: int, size: int) -> None:
        self.data_label.setText(f"素材 {total:,} 个  ·  数据库 {maintenance.fmt_size(db_bytes)}")
        self.cache_label.setText(f"缓存 {files:,} 个缩略图  ·  共 {maintenance.fmt_size(size)}")

    @staticmethod
    def _db_size() -> int:
        path = database_path()
        try:
            return path.stat().st_size
        except OSError:
            return 0

    def _switch_theme(self):
        window = self.window()
        target = "light" if get_theme() == "dark" else "dark"
        if hasattr(window, "apply_theme"):
            window.apply_theme(target)
        self.refresh()

    def _change_performance(self, index):
        window = self.window()
        if hasattr(window, "set_performance_mode"):
            window.set_performance_mode(self.performance_combo.itemData(index))
            self.refresh()

    def _toggle_backdrop(self):
        window = self.window()
        if not hasattr(window, "set_backdrop"):
            return
        want = not self.repository.get_window_backdrop()
        applied = window.set_backdrop(want)
        if want and not applied:
            self.repository.set_window_backdrop(False)
            QMessageBox.information(
                self, "这台机器用不了磨砂背景",
                "磨砂背景要借 Windows 的系统背景材质（Win11 的 Mica 或 Win10 的 Acrylic），"
                "当前系统没提供。\n\n已保持普通不透明背景，其它功能不受影响。",
            )
        else:
            self.repository.set_window_backdrop(applied)
        self.refresh()

    def _toggle_splash(self):
        current = self.repository.get_setting("startup_splash", "0") != "0"
        self.repository.set_setting("startup_splash", "0" if current else "1")
        self.refresh()

    def _preview_splash(self):
        window = self.window()
        if hasattr(window, "preview_startup_splash"):
            window.preview_startup_splash()

    def _clean_cache(self):
        plan = maintenance.build_cleanup_plan(database_path(), preview_cache_dir())
        if plan.blocked:
            QMessageBox.warning(self, "已中止", plan.blocked_reason)
            return
        if not plan.dead_cache and not plan.dead_rows:
            QMessageBox.information(
                self, "没什么可清理的",
                f"预览缓存共 {plan.cache_files:,} 个文件（{maintenance.fmt_size(plan.cache_bytes)}），\n"
                "都是还有用的，无需清理。",
            )
            return
        answer = QMessageBox.question(
            self, "清理预览缓存",
            f"将删除 {len(plan.dead_cache):,} 个已经没用的预览文件，"
            f"释放约 {maintenance.fmt_size(plan.dead_bytes)}。\n"
            f"并清理数据库里 {len(plan.dead_rows):,} 条对应记录"
            "（清理前会自动备份数据库）。\n\n"
            "这些都是源文件已经不在磁盘上的记录，删掉不影响任何现有素材。\n\n确定继续吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.clean_button.setEnabled(False)
        self.cache_label.setText("正在清理，请稍候…")
        worker = _CleanupWorker(database_path(), plan)
        worker.signals.done.connect(self._on_cleaned)
        worker.signals.failed.connect(self._on_clean_failed)
        self.thread_pool.start(worker)

    def _on_cleaned(self, payload):
        try:
            removed, rows, backup = payload
            self.clean_button.setEnabled(True)
            self.refresh()
        except RuntimeError:
            return
        detail = f"已删除 {removed:,} 个预览文件，清理 {rows:,} 条记录。"
        if backup:
            detail += f"\n\n清理前的数据库已备份到：\n{backup}"
        QMessageBox.information(self, "清理完成", detail)

    def _on_clean_failed(self, message: str):
        try:
            self.clean_button.setEnabled(True)
            self.refresh()
        except RuntimeError:
            return
        QMessageBox.warning(self, "清理失败", message)

    def _backup_database(self):
        try:
            backup = maintenance.backup_database(database_path())
        except Exception as exc:
            QMessageBox.warning(self, "备份失败", str(exc))
            return
        QMessageBox.information(
            self, "备份完成",
            f"数据库已备份到：\n{backup}\n\n"
            f"大小 {maintenance.fmt_size(backup.stat().st_size)}。\n"
            "这个文件可以整体复制走，换电脑时放回同名位置即可。",
        )

    def _open_data_dir(self):
        from ..preview import reveal_file
        path = str(app_data_dir())
        os.makedirs(path, exist_ok=True)
        reveal_file(path)

    def _choose_dest(self):
        selected = QFileDialog.getExistingDirectory(
            self, "选择归档目标文件夹", self.dest_input.text() or str(organizer.DEST_DRIVE)
        )
        if selected:
            self.dest_input.setText(selected)
            self._save_dest()

    def _save_dest(self):
        text = self.dest_input.text().strip()
        self.repository.set_archive_dest(text or None)
        organizer.set_dest_drive(text or None)
        self.refresh()
        win = self.window()
        org_page = win._loaded_page(3) if hasattr(win, "_loaded_page") else None
        if org_page is not None and hasattr(org_page, "refresh_dest_info"):
            org_page.refresh_dest_info()
        QMessageBox.information(
            self, "已保存",
            f"归档位置已改为：{organizer.DEST_DRIVE}",
        )

    def _reset_dest(self):
        self.repository.set_archive_dest(None)
        organizer.set_dest_drive(None)
        self.refresh()
        win = self.window()
        org_page = win._loaded_page(3) if hasattr(win, "_loaded_page") else None
        if org_page is not None and hasattr(org_page, "refresh_dest_info"):
            org_page.refresh_dest_info()
        QMessageBox.information(
            self, "已恢复默认", f"归档位置恢复为：{organizer.DEST_DRIVE}",
        )
