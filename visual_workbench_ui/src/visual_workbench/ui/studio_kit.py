# -*- coding: utf-8 -*-
"""Lumina Studio Pro 视觉组件引擎（全 QPainter 高精自绘，浅/深双主题光影统一）。

核心能力：
1. StudioCanvasRoot：主画布根容器，支持双模式绘制：
   - 常规模式：柔和工作室环境光（Alabaster 珠光浅色 / Obsidian 极光暗色）完全不透明绘制；
   - 磨砂模式：采用 CompositionMode_Source 直接覆写 RGBA 帧缓冲像素，彻底根治 Windows
     WA_TranslucentBackground 切换页面时上一页残影重影问题。
2. NavBeamButton：带左侧发光指示光束与柔和渐变胶囊的悬浮导航按钮。
3. SegmentedThemeSwitch：双态分段主题切换器（浅色 / 深色）。
4. StorageGaugeCard：带靛青渐变光轨的磁盘用量迷你仪表卡。
5. CommandPaletteDialog：Raycast / Linear 风格 Ctrl+K 全局命令与页面直达面板。
6. StudioHeroBanner：首页欢迎区，带浅色画板插画和快捷操作。
7. StudioMetricCard：高精 Bento 指标卡（顶部 1px 镜面高光 + 右上角语义环境光晕 + 图标勋章 + 大号数字）。
8. StudioDropZone：制图点阵底纹拖拽区（双环发光图标光晕 + 格式胶囊 + 拖拽泛光反馈）。
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import (
    QBrush, QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
)
from PySide6.QtWidgets import (
    QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPushButton, QVBoxLayout, QWidget,
)

from . import styles as S
from .icons import icon_pixmap, to_qcolor


# 语义色板（浅色主色, 深色主色）
TONE_COLORS: dict[str, tuple[str, str]] = {
    "indigo":  ("#4F46E5", "#818CF8"),
    "accent":  ("#4F46E5", "#818CF8"),
    "violet":  ("#7C3AED", "#A78BFA"),
    "cyan":    ("#0891B2", "#22D3EE"),
    "emerald": ("#059669", "#34D399"),
    "success": ("#059669", "#34D399"),
    "amber":   ("#D97706", "#FBBF24"),
    "warning": ("#D97706", "#FBBF24"),
    "rose":    ("#DC2626", "#F87171"),
    "danger":  ("#DC2626", "#F87171"),
    "slate":   ("#475569", "#94A3B8"),
}


def tone_qcolor(tone: str, dark: bool | None = None) -> QColor:
    is_dark = (S.get_theme() == "dark") if dark is None else dark
    light_hex, dark_hex = TONE_COLORS.get(tone, TONE_COLORS["indigo"])
    return QColor(dark_hex if is_dark else light_hex)


_DOT_TILE_CACHE: dict[tuple[int, int, int], QPixmap] = {}


def draw_dot_grid(
    painter: QPainter,
    rect: QRectF,
    color: QColor,
    spacing: float = 18.0,
    radius: float = 0.85,
) -> None:
    """在指定矩形内极速平铺建筑制图点阵背景（2× 超采样位图缓存，较逐点绘制快百倍）。"""
    step = max(8, int(round(spacing)))
    key = (int(color.rgba()), step, int(round(radius * 100)))
    tile = _DOT_TILE_CACHE.get(key)
    if tile is None or tile.isNull():
        dpr = 2.0
        px = int(step * dpr)
        tile = QPixmap(px, px)
        tile.fill(Qt.GlobalColor.transparent)
        tp = QPainter(tile)
        tp.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        tp.scale(dpr, dpr)
        tp.setPen(Qt.PenStyle.NoPen)
        tp.setBrush(color)
        c = step * 0.5
        tp.drawEllipse(QPointF(c, c), radius, radius)
        tp.end()
        tile.setDevicePixelRatio(dpr)
        if len(_DOT_TILE_CACHE) >= 64:
            _DOT_TILE_CACHE.clear()
        _DOT_TILE_CACHE[key] = tile

    painter.save()
    inset = rect.adjusted(4.0, 4.0, -4.0, -4.0)
    if inset.width() > 4.0 and inset.height() > 4.0:
        painter.drawTiledPixmap(inset, tile)
    painter.restore()


def draw_top_specular(painter: QPainter, rect: QRectF, radius: float, dark: bool) -> None:
    """绘制卡片顶部 1px 镜面微高光线（Linear / Apple Glass 核心立体感来源）。"""
    painter.save()
    top_line = QLinearGradient(rect.left() + radius, rect.top(), rect.right() - radius, rect.top())
    if dark:
        top_line.setColorAt(0.0, QColor(255, 255, 255, 0))
        top_line.setColorAt(0.25, QColor(255, 255, 255, 34))
        top_line.setColorAt(0.5, QColor(255, 255, 255, 52))
        top_line.setColorAt(0.75, QColor(255, 255, 255, 34))
        top_line.setColorAt(1.0, QColor(255, 255, 255, 0))
    else:
        top_line.setColorAt(0.0, QColor(255, 255, 255, 0))
        top_line.setColorAt(0.5, QColor(255, 255, 255, 220))
        top_line.setColorAt(1.0, QColor(255, 255, 255, 0))
    painter.setPen(QPen(QBrush(top_line), 1.0))
    painter.drawLine(
        QPointF(rect.left() + radius, rect.top() + 0.8),
        QPointF(rect.right() - radius, rect.top() + 0.8),
    )
    painter.restore()


PAGE_AURORA_PALETTES: dict[int, tuple[tuple[int, int, int], tuple[int, int, int]]] = {
    0:  ((79, 70, 229),  (6, 182, 212)),
    1:  ((99, 102, 241), (59, 130, 246)),
    2:  ((16, 185, 129), (6, 182, 212)),
    3:  ((14, 165, 233), (99, 102, 241)),
    4:  ((244, 63, 94),  (139, 92, 246)),
    5:  ((99, 102, 241), (20, 184, 166)),
    6:  ((79, 70, 229),  (6, 182, 212)),
    7:  ((6, 182, 212),  (59, 130, 246)),
    8:  ((124, 58, 237), (6, 182, 212)),
    9:  ((139, 92, 246), (236, 72, 153)),
    10: ((16, 185, 129), (59, 130, 246)),
    11: ((79, 70, 229),  (139, 92, 246)),
    12: ((99, 102, 241), (14, 165, 233)),
}


def draw_soft_elevation(painter: QPainter, rect: QRectF, radius: float, dark: bool, strength: float = 1.0) -> None:
    """绘制三层渐隐光学弥散投影（纯 QPainter 矢量绘制，零 QGraphicsEffect 离屏性能损耗）。"""
    painter.save()
    painter.setBrush(Qt.BrushStyle.NoBrush)
    layers = (
        (1.0, 2.0, int((38 if dark else 14) * strength)),
        (2.2, 4.5, int((24 if dark else 9) * strength)),
        (4.0, 8.0, int((12 if dark else 5) * strength)),
    )
    for spread, dy, alpha in layers:
        if alpha <= 0:
            continue
        sr = rect.adjusted(-spread * 0.5, dy * 0.35, spread * 0.5, dy)
        c = QColor(0, 0, 0, min(255, alpha)) if dark else QColor(15, 23, 42, min(255, alpha))
        painter.setPen(QPen(c, 1.3))
        painter.drawRoundedRect(sr, radius + spread * 0.5, radius + spread * 0.5)
    painter.restore()


class StudioCanvasRoot(QWidget):
    """主窗口纯净中性色工作室画布（Neutral Architectural Studio Canvas）：
    - 磨砂模式（backdrop=True）：使用 CompositionMode_Source 覆写纯净中性半透底，零残影、零杂色污渍；
    - 常规模式（backdrop=False）：提供色准友好的纯净石膏白（#F4F5F8）与曜石黑（#0C0E12）基底，绝不污染视觉设计师对色彩的判断。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Root")
        self._backdrop_enabled = False
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

    def set_accent_index(self, index: int, *, animate: bool = True) -> None:
        # 保持接口兼容，不再向背景投射彩色流光污渍
        return

    def set_backdrop_enabled(self, enabled: bool) -> None:
        self._backdrop_enabled = bool(enabled)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        w, h = float(self.width()), float(self.height())
        rect = QRectF(0.0, 0.0, w, h)
        dark = S.get_theme() == "dark"

        if self._backdrop_enabled:
            # Source 模式彻底清空旧帧像素，叠加纯净无色偏的中性磨砂底
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            tint = QColor(12, 14, 18, 208) if dark else QColor(244, 245, 248, 220)
            p.fillRect(rect, tint)
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        else:
            p.fillRect(rect, QColor("#0C0E12") if dark else QColor("#F4F5F8"))

        p.end()


class NavBeamButton(QPushButton):
    """悬浮导航项：克制中性选中胶囊 + 左侧 3px 单色指示竖条 + 右侧计数微胶囊。"""

    def __init__(self, icon_name: str, label: str, parent=None):
        super().__init__(label, parent)
        self._icon_name = icon_name
        self._label_text = label
        self._hover = False
        self._hover_t = 0.0
        self._badge_count = 0
        self.setObjectName("NavButton")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(34)
        self.setStyleSheet("background: transparent; border: 0;")

        self._hover_anim = QVariantAnimation(self)
        self._hover_anim.setDuration(130)
        self._hover_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._hover_anim.valueChanged.connect(self._on_hover_tick)

    def _on_hover_tick(self, val) -> None:
        self._hover_t = float(val)
        self.update()

    def set_badge_count(self, count: int) -> None:
        val = max(0, int(count))
        if val != self._badge_count:
            self._badge_count = val
            self.update()

    def enterEvent(self, event):
        self._hover = True
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover_t)
        self._hover_anim.setEndValue(1.0)
        self._hover_anim.start()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover_t)
        self._hover_anim.setEndValue(0.0)
        self._hover_anim.start()
        super().leaveEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        dark = S.get_theme() == "dark"
        checked = self.isChecked()
        w, h = float(self.width()), float(self.height())
        rect = QRectF(1.0, 1.0, w - 2.0, h - 2.0)

        if checked:
            if dark:
                bg = QColor(255, 255, 255, 18)
                bd = QColor(255, 255, 255, 30)
            else:
                bg = QColor(79, 70, 229, 20)
                bd = QColor(79, 70, 229, 46)
            p.setPen(QPen(bd, 1.0))
            p.setBrush(bg)
            p.drawRoundedRect(rect, 10.0, 10.0)

            # 左侧 3px 纯净单色指示竖条
            beam = QRectF(4.0, 8.5, 3.0, h - 17.0)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#818CF8" if dark else "#4F46E5"))
            p.drawRoundedRect(beam, 1.5, 1.5)
        elif self._hover_t > 0.01:
            alpha = int(round((14 if dark else 11) * self._hover_t))
            hover_c = QColor(255, 255, 255, alpha) if dark else QColor(15, 23, 42, alpha)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(hover_c)
            p.drawRoundedRect(rect, 10.0, 10.0)

        if checked:
            icon_c = QColor("#A5B4FC" if dark else "#4F46E5")
            text_c = QColor("#FFFFFF" if dark else "#0F172A")
        elif self._hover or self._hover_t > 0.5:
            icon_c = to_qcolor(S._TEXT_PRIMARY)
            text_c = to_qcolor(S._TEXT_PRIMARY)
        else:
            icon_c = to_qcolor(S._TEXT_SECONDARY)
            text_c = to_qcolor(S._TEXT_SECONDARY)

        pm = icon_pixmap(self._icon_name, icon_c, 16)
        if not pm.isNull():
            p.drawPixmap(14, int((h - 16.0) / 2.0), pm)

        badge_reserve = 0.0
        if self._badge_count > 0:
            cnt_str = "99+" if self._badge_count > 99 else str(self._badge_count)
            f_cnt = QFont(self.font())
            f_cnt.setPixelSize(10.5)
            f_cnt.setWeight(QFont.Weight.Bold)
            p.setFont(f_cnt)
            bw = max(20.0, p.fontMetrics().horizontalAdvance(cnt_str) + 10.0)
            badge_reserve = bw + 8.0
            br = QRectF(w - bw - 8.0, (h - 18.0) / 2.0, bw, 18.0)
            if checked:
                b_bg = QColor(255, 255, 255, 36) if dark else QColor(79, 70, 229, 34)
                b_fg = QColor("#FFFFFF" if dark else "#3730A3")
            else:
                b_bg = QColor(99, 102, 241, 34) if dark else QColor("#EEF2FF")
                b_fg = QColor("#A5B4FC" if dark else "#4F46E5")
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(b_bg)
            p.drawRoundedRect(br, 6.0, 6.0)
            p.setPen(b_fg)
            p.drawText(br, Qt.AlignmentFlag.AlignCenter, cnt_str)

        font = QFont(self.font())
        font.setPixelSize(13)
        font.setWeight(QFont.Weight.DemiBold if checked else QFont.Weight.Medium)
        p.setFont(font)
        p.setPen(text_c)
        p.drawText(
            QRectF(38.0, 0.0, max(30.0, w - 46.0 - badge_reserve), h),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            self._label_text,
        )
        p.end()


class SegmentedThemeSwitch(QFrame):
    """侧栏底部双态分段主题切换器（☀ 浅色 | ☾ 深色，带丝滑滑动胶囊动画）。"""

    themeRequested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(34)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hover_side: str | None = None
        self._last_dark = S.get_theme() == "dark"
        self._slide_t = 1.0 if self._last_dark else 0.0
        self.setMouseTracking(True)

        self._slide_anim = QVariantAnimation(self)
        self._slide_anim.setDuration(165)
        self._slide_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._slide_anim.valueChanged.connect(self._on_slide_tick)

    def _on_slide_tick(self, val) -> None:
        self._slide_t = float(val)
        self.update()

    def sync_theme_position(self) -> None:
        is_dark = S.get_theme() == "dark"
        target = 1.0 if is_dark else 0.0
        if is_dark != self._last_dark:
            self._last_dark = is_dark
            self._slide_anim.stop()
            self._slide_anim.setStartValue(self._slide_t)
            self._slide_anim.setEndValue(target)
            self._slide_anim.start()
        else:
            self._slide_t = target
            self.update()

    def mouseMoveEvent(self, event):
        side = "light" if event.position().x() < self.width() / 2.0 else "dark"
        if side != self._hover_side:
            self._hover_side = side
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self._hover_side = None
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            side = "light" if event.position().x() < self.width() / 2.0 else "dark"
            self.themeRequested.emit(side)
            return
        super().mousePressEvent(event)

    def paintEvent(self, event):
        dark = S.get_theme() == "dark"
        if dark != self._last_dark and self._slide_anim.state() != QVariantAnimation.State.Running:
            self.sync_theme_position()

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        w, h = float(self.width()), float(self.height())
        outer = QRectF(0.5, 0.5, w - 1.0, h - 1.0)

        track_bg = QColor("#0E1119") if dark else QColor("#EAEFF7")
        track_bd = QColor(255, 255, 255, 20) if dark else QColor("#D5DDEA")
        p.setPen(QPen(track_bd, 1.0))
        p.setBrush(track_bg)
        p.drawRoundedRect(outer, 10.0, 10.0)

        half = (w - 6.0) / 2.0
        left_r = QRectF(3.0, 3.0, half, h - 6.0)
        right_r = QRectF(3.0 + half, 3.0, half, h - 6.0)
        active_x = 3.0 + half * self._slide_t
        active_r = QRectF(active_x, 3.0, half, h - 6.0)

        # 激活滑块
        pill_bg = QColor("#1F2537") if dark else QColor("#FFFFFF")
        pill_bd = QColor(129, 140, 248, 88) if dark else QColor("#CFD8E8")
        p.setPen(QPen(pill_bd, 1.0))
        p.setBrush(pill_bg)
        p.drawRoundedRect(active_r, 7.5, 7.5)
        draw_top_specular(p, active_r, 7.5, dark)

        font = QFont(self.font())
        font.setPixelSize(12)

        for key, label, icon_name, r in (
            ("light", "浅色", "sun", left_r),
            ("dark", "深色", "moon", right_r),
        ):
            active = (key == ("dark" if dark else "light"))
            hovered = (self._hover_side == key and not active)
            if active:
                fg = QColor("#E0E7FF" if dark else "#4F46E5")
                font.setWeight(QFont.Weight.DemiBold)
            elif hovered:
                fg = to_qcolor(S._TEXT_PRIMARY)
                font.setWeight(QFont.Weight.Medium)
            else:
                fg = to_qcolor(S._TEXT_TERTIARY)
                font.setWeight(QFont.Weight.Medium)
            p.setFont(font)
            fm = p.fontMetrics()
            tw = fm.horizontalAdvance(label)
            total_w = 13.0 + 5.0 + tw
            sx = r.center().x() - total_w / 2.0
            pm = icon_pixmap(icon_name, fg, 13)
            if not pm.isNull():
                p.drawPixmap(int(sx), int(r.center().y() - 6.5), pm)
            p.setPen(fg)
            p.drawText(
                QRectF(sx + 18.0, r.top(), tw + 4.0, r.height()),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                label,
            )
        p.end()


class StorageGaugeCard(QFrame):
    """侧栏磁盘用量仪表卡：带存储图标、靛青发光渐变进度轨与顶部微高光。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._label = "设计盘"
        self._pct: float | None = None
        self._hint = "素材索引随扫描自动更新"
        self.setFixedHeight(66)

    def set_usage(self, label: str, used_pct: float | None) -> None:
        self._label = label
        self._pct = used_pct
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        dark = S.get_theme() == "dark"
        w, h = float(self.width()), float(self.height())
        rect = QRectF(0.5, 0.5, w - 1.0, h - 1.0)

        bg = QColor("#10141F") if dark else QColor("#F5F7FC")
        bd = QColor(255, 255, 255, 18) if dark else QColor("#DDE4F0")
        p.setPen(QPen(bd, 1.0))
        p.setBrush(bg)
        p.drawRoundedRect(rect, 12.0, 12.0)
        draw_top_specular(p, rect, 12.0, dark)

        high_load = (self._pct or 0.0) >= 85.0
        val_c = tone_qcolor("rose" if high_load else "indigo", dark)

        ic_pm = icon_pixmap("database", val_c, 12)
        if not ic_pm.isNull():
            p.drawPixmap(11, 11, ic_pm)

        f_title = QFont(self.font())
        f_title.setPixelSize(11.5)
        f_title.setWeight(QFont.Weight.DemiBold)
        p.setFont(f_title)
        p.setPen(to_qcolor(S._TEXT_PRIMARY))
        p.drawText(QRectF(27.0, 8.0, w - 78.0, 18.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._label)

        pct_text = "—" if self._pct is None else f"{self._pct:.0f}%"
        p.setPen(val_c)
        p.drawText(QRectF(w - 50.0, 8.0, 39.0, 18.0), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, pct_text)

        # 进度轨
        bar_r = QRectF(11.0, 32.0, w - 22.0, 6.0)
        track_c = QColor(255, 255, 255, 16) if dark else QColor("#DFE6F2")
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(track_c)
        p.drawRoundedRect(bar_r, 3.0, 3.0)

        ratio = max(0.0, min(1.0, (self._pct or 0.0) / 100.0))
        if ratio > 0.01:
            fill_w = max(8.0, bar_r.width() * ratio)
            fill_r = QRectF(bar_r.left(), bar_r.top(), fill_w, bar_r.height())
            grad = QLinearGradient(fill_r.topLeft(), fill_r.topRight())
            if high_load:
                grad.setColorAt(0.0, QColor("#F59E0B"))
                grad.setColorAt(1.0, QColor("#EF4444"))
            else:
                grad.setColorAt(0.0, QColor("#4F46E5"))
                grad.setColorAt(1.0, QColor("#06B6D4"))
            p.setBrush(grad)
            p.drawRoundedRect(fill_r, 3.0, 3.0)

        f_hint = QFont(self.font())
        f_hint.setPixelSize(10.5)
        p.setFont(f_hint)
        p.setPen(to_qcolor(S._TEXT_TERTIARY))
        p.drawText(QRectF(11.0, 42.0, w - 22.0, 16.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._hint)
        p.end()


class StudioHeroBanner(QFrame):
    """首页的紫色画板欢迎区，右侧绘制与窗口尺寸适配的图层画板。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(152)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 16, 24, 17)
        layout.setSpacing(3)

        self.subtitle_label = QLabel()
        self.subtitle_label.setObjectName("HeroDate")
        layout.addWidget(self.subtitle_label)
        self.greeting_label = QLabel("你好，视觉设计师")
        self.greeting_label.setObjectName("HeroGreeting")
        layout.addWidget(self.greeting_label)
        layout.addSpacing(6)

        self.actions_layout = QHBoxLayout()
        self.actions_layout.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self.actions_layout.setSpacing(8)
        layout.addLayout(self.actions_layout)
        self.refresh_theme()

    def refresh_theme(self):
        dark = S.get_theme() == "dark"
        ink, date_ink = ("#F6F2FF", "#D5CAE8") if dark else ("#292445", "#655C85")
        secondary, stroke = ("#423C59", "#776B90") if dark else ("#FFFFFF", "#CDC6E4")
        button_ink = "#F2EAFF" if dark else "#433C64"
        primary, primary_ink = ("#CDC0FF", "#29203F") if dark else ("#5543B8", "#FFFFFF")
        self.setStyleSheet(f"""
            QLabel#HeroDate {{ color: {date_ink}; font-size: 12px; font-weight: 600; }}
            QLabel#HeroGreeting {{ color: {ink}; font-size: 28px; font-weight: 700; }}
            QPushButton {{
                background: {secondary}; color: {button_ink}; border: 1px solid {stroke};
                border-radius: 8px; padding: 0 13px; min-height: 32px; max-height: 32px;
                font-size: 12px; font-weight: 600;
            }}
            QPushButton:hover {{ background: {"#574D70" if dark else "#F4F1FF"}; border-color: #9487C8; }}
            QPushButton:pressed {{ background: {"#39324F" if dark else "#E4DFF7"}; }}
            QPushButton#HeroPrimary {{ background: {primary}; color: {primary_ink}; border-color: {primary}; }}
            QPushButton#HeroPrimary:hover {{ background: {"#DED5FF" if dark else "#4936A6"}; }}
            QPushButton#HeroPrimary:pressed {{ background: {"#B5A5EE" if dark else "#3E2F89"}; }}
            QPushButton:focus, QPushButton#HeroPrimary:focus {{ border: 2px solid {"#F1DFFF" if dark else "#8272D2"}; }}
        """)
        for btn in self.findChildren(QPushButton):
            self._style_icon(btn)
        self.update()

    @staticmethod
    def _style_icon(button):
        primary = button.objectName() == "HeroPrimary"
        if S.get_theme() == "dark":
            color = "#29203F" if primary else "#EEE6FF"
        else:
            color = "#FFFFFF" if primary else "#554977"
        set_btn_icon(button, button.property("heroIcon"), color, 14)

    def add_action(self, text: str, icon_name: str, callback: Callable, primary: bool = False) -> QPushButton:
        btn = QPushButton(text)
        if primary:
            btn.setObjectName("HeroPrimary")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setProperty("heroIcon", icon_name)
        self._style_icon(btn)
        btn.clicked.connect(callback)
        self.actions_layout.addWidget(btn)
        return btn

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
        dark = S.get_theme() == "dark"
        grad.setColorAt(0, QColor("#353249" if dark else "#FAF8FF"))
        grad.setColorAt(0.55, QColor("#403954" if dark else "#EEEAFC"))
        grad.setColorAt(1, QColor("#504463" if dark else "#DFDAF7"))
        outline = QPainterPath()
        outline.addRoundedRect(rect, 16, 16)
        p.fillPath(outline, grad)
        p.setClipPath(outline)
        # Reserve the left side for actions even at the minimum window size.
        art_width = min(380.0, max(0.0, rect.width() - self.actions_layout.sizeHint().width() - 76))
        if art_width > 160:
            p.save()
            p.setClipRect(QRectF(rect.right() - art_width, 0, art_width, rect.height()), Qt.ClipOperation.IntersectClip)
            scale = min(1.0, art_width / 330)
            p.translate(rect.right() - art_width / 2, rect.center().y())
            p.scale(scale, scale)
            self._draw_artboards(p, dark)
            p.restore()
        p.setPen(QPen(QColor("#685D7D" if dark else "#D9D3EC"), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(outline)
        p.end()

    @staticmethod
    def _draw_artboards(p: QPainter, dark: bool) -> None:
        # Two offset sheets and a vector path with its Bézier control handles.
        p.save()
        p.translate(18, 10)
        p.rotate(12)
        p.setPen(QPen(QColor("#817592" if dark else "#C2B9E6"), 1))
        p.setBrush(QColor("#68607F" if dark else "#CFC6ED"))
        p.drawRoundedRect(QRectF(-91, -49, 182, 98), 8, 8)
        p.restore()

        p.rotate(-9)
        board = QRectF(-99, -53, 184, 104)
        p.setPen(QPen(QColor("#A69BBE" if dark else "#ADA3D9"), 1.2))
        p.setBrush(QColor("#736986" if dark else "#FAF9FF"))
        p.drawRoundedRect(board, 8, 8)
        draw_dot_grid(p, board, QColor(109, 91, 160, 38), spacing=12, radius=0.8)

        start, handle_a = QPointF(-79, 29), QPointF(-37, 29)
        handle_b, end = QPointF(2, -32), QPointF(59, -32)
        curve = QPainterPath(start)
        curve.cubicTo(handle_a, handle_b, end)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor("#E1CFFF" if dark else "#705BC6"), 3))
        p.drawPath(curve)
        p.setPen(QPen(QColor("#C3B3DA" if dark else "#AF9FDF"), 1))
        for anchor, handle in ((start, handle_a), (end, handle_b)):
            p.drawLine(anchor, handle)
            p.setBrush(QColor("#E4DBEF" if dark else "#FFFFFF"))
            p.drawEllipse(handle, 2.5, 2.5)
            p.setPen(QPen(QColor("#E1CFFF" if dark else "#705BC6"), 1.4))
            p.drawRect(QRectF(anchor.x() - 3, anchor.y() - 3, 6, 6))
            p.setPen(QPen(QColor("#C3B3DA" if dark else "#AF9FDF"), 1))

        # A compact colour strip mirrors the role of swatches on a design desk.
        p.translate(84, 34)
        p.rotate(14)
        p.setPen(QPen(QColor("#9D8EAB" if dark else "#D5CEE8"), 1))
        p.setBrush(QColor("#E4DBEF" if dark else "#FFFFFF"))
        p.drawRoundedRect(QRectF(-30, -13, 66, 25), 6, 6)
        p.setPen(Qt.PenStyle.NoPen)
        for i, color in enumerate(("#705BC6", "#B7A8E8", "#A3D9D3")):
            p.setBrush(QColor(color))
            p.drawRoundedRect(QRectF(-24 + i * 19, -8, 16, 15), 3, 3)


class StudioMetricCard(QFrame):
    """通用旗舰 Bento 指标卡（用于任务排期 / 数据周报 / 智能归档 / 工作台）：
    - 语义色图标勋章 + 右上角微光晕 + 顶部 1px 镜面高光线 + 大号数字 + 底部色条或引导行。
    """

    clicked = Signal()
    filesDropped = Signal(list)

    def __init__(
        self,
        title: str,
        value: str = "0",
        *,
        icon_name: str = "chart",
        tone: str = "indigo",
        unit: str = "",
        tag_text: str = "",
        action_hint: str = "",
        accept_drops: bool = False,
        clickable: bool = False,
        compact: bool = False,
        parent=None,
    ):
        super().__init__(parent)
        self._title = title
        self._value = value
        self._icon_name = icon_name
        self._tone = tone
        self._unit = unit
        self._tag_text = tag_text
        self._action_hint = action_hint
        self._clickable = clickable or accept_drops
        self._compact = compact
        self._hover = False
        self._drag_over = False

        if self._clickable:
            self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self.setAccessibleName(title)
            self.setAccessibleDescription(action_hint)
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAcceptDrops(accept_drops)
        if compact:
            self.setMinimumHeight(92)
            self.setMaximumHeight(104)
        else:
            self.setMinimumHeight(132)
            self.setMaximumHeight(144)
        if action_hint:
            self.setToolTip(f"{title}\n{action_hint}")

    def set_value(self, value: str, unit: str | None = None, tag_text: str | None = None) -> None:
        self._value = str(value)
        if unit is not None:
            self._unit = unit
        if tag_text is not None:
            self._tag_text = tag_text
        self.update()

    def set_metric(self, number_str: str, unit_str: str = "", tag_text: str | None = None) -> None:
        self.set_value(number_str, unit=unit_str, tag_text=tag_text)

    def set_tone(self, tone: str) -> None:
        self._tone = tone
        self.update()

    def refresh_theme(self) -> None:
        self.update()

    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if self._clickable and event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            return
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if self._clickable and event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if not event.isAutoRepeat():
                self.clicked.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def dragEnterEvent(self, event):
        if self.acceptDrops() and event.mimeData().hasUrls():
            event.acceptProposedAction()
            self._drag_over = True
            self.update()

    def dragLeaveEvent(self, event):
        self._drag_over = False
        self.update()

    def dropEvent(self, event):
        self._drag_over = False
        self.update()
        if event.mimeData().hasUrls():
            paths = [u.toLocalFile() for u in event.mimeData().urls() if u.toLocalFile()]
            if paths:
                event.acceptProposedAction()
                self.filesDropped.emit(paths)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        dark = S.get_theme() == "dark"
        w, h = float(self.width()), float(self.height())
        lift = -1.5 if (self._hover and self._clickable) else 0.0
        rect = QRectF(1.5, 2.0 + lift, w - 3.0, h - 4.5)
        tone_c = tone_qcolor(self._tone, dark)

        draw_soft_elevation(p, rect, 16.0, dark, strength=(1.15 if self._hover else 0.70))

        clip = QPainterPath()
        clip.addRoundedRect(rect, 16.0, 16.0)
        p.setClipPath(clip)

        # 纯净实色建筑卡面（零彩色污渍晕染，色彩重点严格收敛于小勋章）
        if self._drag_over:
            bg_c = QColor("#1A1F2B") if dark else QColor("#F5F7FF")
        elif dark:
            bg_c = QColor("#191D27") if self._hover else QColor("#151820")
        else:
            bg_c = QColor("#FAFBFE") if self._hover else QColor("#FFFFFF")
        p.fillRect(rect, bg_c)

        p.setClipping(False)

        # 纯净中性外边框 + 顶部 1px 镜面高光
        if self._drag_over:
            pen = QPen(tone_c, 1.6, Qt.PenStyle.DashLine)
        elif self.hasFocus():
            pen = QPen(tone_c, 2.0)
        elif self._hover:
            pen = QPen(to_qcolor(S._BORDER_STRONG), 1.15)
        else:
            pen = QPen(to_qcolor(S._BORDER_LIGHT), 1.0)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(rect, 16.0, 16.0)
        draw_top_specular(p, rect, 16.0, dark)

        pod_sz = 30.0 if self._compact else 34.0
        pod_y = rect.top() + (11.0 if self._compact else 13.0)
        pod = QRectF(16.0, pod_y, pod_sz, pod_sz)
        pod_bg = QColor(tone_c)
        pod_bg.setAlpha(35 if dark else 24)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(pod_bg)
        p.drawRoundedRect(pod, 9, 9)
        pm = icon_pixmap(self._icon_name, tone_c, 14 if self._compact else 16)
        if not pm.isNull():
            offset = (pod_sz - (14 if self._compact else 16)) / 2.0
            p.drawPixmap(int(pod.x() + offset), int(pod.y() + offset), pm)

        # 右上角胶囊标签
        tag_w = 0.0
        if self._tag_text:
            f_tag = QFont(self.font())
            f_tag.setPixelSize(11)
            f_tag.setWeight(QFont.Weight.DemiBold)
            p.setFont(f_tag)
            tag_w = max(50.0, p.fontMetrics().horizontalAdvance(self._tag_text) + 16.0)
            tag_r = QRectF(w - tag_w - 14.0, pod_y + (pod_sz - 22.0) / 2.0, tag_w, 22.0)
            tag_bg = QColor(tone_c.red(), tone_c.green(), tone_c.blue(), 36 if dark else 20) if (self._hover or self._drag_over) else to_qcolor(S._SURFACE_2)
            tag_fg = tone_c if (self._hover or self._drag_over) else to_qcolor(S._TEXT_TERTIARY)
            p.setPen(QPen(QColor(tone_c.red(), tone_c.green(), tone_c.blue(), 55 if (self._hover or self._drag_over) else 0), 0.8))
            p.setBrush(tag_bg)
            p.drawRoundedRect(tag_r, 7.0, 7.0)
            p.setPen(tag_fg)
            p.drawText(tag_r, Qt.AlignmentFlag.AlignCenter, self._tag_text)

        # 标题
        f_title = QFont(self.font())
        f_title.setPixelSize(12.5 if self._compact else 13)
        f_title.setWeight(QFont.Weight.DemiBold)
        p.setFont(f_title)
        p.setPen(to_qcolor(S._TEXT_SECONDARY))
        t_left = pod.right() + 10.0
        t_avail = max(40.0, w - t_left - (tag_w + 22.0 if tag_w else 16.0))
        elided_t = p.fontMetrics().elidedText(self._title, Qt.TextElideMode.ElideRight, int(t_avail))
        p.drawText(QRectF(t_left, pod_y, t_avail, pod_sz), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, elided_t)

        # 主数值
        f_num = QFont(self.font())
        f_num.setPixelSize(26 if self._compact else 30)
        f_num.setWeight(QFont.Weight.Bold)
        p.setFont(f_num)
        p.setPen(to_qcolor(S._TEXT_PRIMARY))
        num_y = (pod.bottom() + 4.0) if self._compact else 50.0
        num_h = 34.0 if self._compact else 38.0
        num_w = p.fontMetrics().horizontalAdvance(self._value) + 8.0
        p.drawText(QRectF(16.0, num_y, min(num_w, w - 32.0), num_h), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._value)

        if self._unit:
            f_unit = QFont(self.font())
            f_unit.setPixelSize(12)
            f_unit.setWeight(QFont.Weight.Medium)
            p.setFont(f_unit)
            p.setPen(to_qcolor(S._TEXT_SECONDARY))
            u_avail = max(20.0, w - num_w - 34.0)
            elided_u = p.fontMetrics().elidedText(self._unit, Qt.TextElideMode.ElideRight, int(u_avail))
            p.drawText(QRectF(16.0 + num_w + 2.0, num_y + 4.0, u_avail, num_h - 6.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, elided_u)

        if self._action_hint and not self._compact:
            div_y = h - 32.0
            p.setPen(QPen(to_qcolor(S._BORDER_LIGHT), 1.0))
            p.drawLine(QPointF(16.0, div_y), QPointF(w - 16.0, div_y))
            f_hint = QFont(self.font())
            f_hint.setPixelSize(11.5)
            f_hint.setWeight(QFont.Weight.DemiBold if self._hover else QFont.Weight.Normal)
            p.setFont(f_hint)
            p.setPen(tone_c if self._hover else to_qcolor(S._TEXT_SECONDARY))
            h_avail = max(40.0, w - 32.0)
            elided_h = p.fontMetrics().elidedText(self._action_hint, Qt.TextElideMode.ElideRight, int(h_avail))
            p.drawText(QRectF(16.0, div_y + 1.0, h_avail, h - div_y - 2.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, elided_h)
        else:
            # 底部语义微光条
            bar_grad = QLinearGradient(16.0, 0.0, 56.0, 0.0)
            bar_grad.setColorAt(0.0, tone_c)
            bar_grad.setColorAt(1.0, QColor(tone_c.red(), tone_c.green(), tone_c.blue(), 90))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(bar_grad)
            p.drawRoundedRect(QRectF(16.0, h - 10.0, 36.0, 3.0), 1.5, 1.5)
        p.end()


class StudioDropZone(QFrame):
    """通用高精制图点阵拖拽区（用于工单清洗 / PSD 切组 / PSD 换字 / 工单建组）。"""

    filesDropped = Signal(list)
    clicked = Signal()

    def __init__(
        self,
        title: str,
        subtitle: str,
        *,
        icon_name: str = "file",
        tone: str = "indigo",
        formats: tuple[str, ...] = (),
        extensions: tuple[str, ...] = (),
        height: int = 112,
        parent=None,
    ):
        super().__init__(parent)
        self._title = title
        self._subtitle = subtitle
        self._icon_name = icon_name
        self._tone = tone
        self._formats = formats
        self._extensions = tuple(e.lower() for e in extensions)
        self._hover = False
        self._drag_over = False
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(height)

    def set_texts(self, title: str, subtitle: str) -> None:
        self._title = title
        self._subtitle = subtitle
        self.update()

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
            self.clicked.emit()
            return
        super().mousePressEvent(event)

    def _matching_paths(self, mime_data) -> list[str]:
        if not mime_data.hasUrls():
            return []
        out: list[str] = []
        for u in mime_data.urls():
            local = u.toLocalFile()
            if not local:
                continue
            if not self._extensions or local.lower().endswith(self._extensions):
                out.append(local)
        return out

    def dragEnterEvent(self, event):
        if self._matching_paths(event.mimeData()):
            event.acceptProposedAction()
            self._drag_over = True
            self.update()
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self._drag_over = False
        self.update()

    def dropEvent(self, event):
        self._drag_over = False
        self.update()
        paths = self._matching_paths(event.mimeData())
        if paths:
            event.acceptProposedAction()
            self.filesDropped.emit(paths)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        dark = S.get_theme() == "dark"
        w, h = float(self.width()), float(self.height())
        rect = QRectF(1.5, 1.5, w - 3.0, h - 3.0)
        tone_c = tone_qcolor(self._tone, dark)

        clip = QPainterPath()
        clip.addRoundedRect(rect, 16.0, 16.0)
        p.setClipPath(clip)

        # 纯净实色底板（零中心彩色晕染）
        if self._drag_over:
            bg = QColor("#1A1F2D") if dark else QColor("#F5F7FF")
        elif self._hover:
            bg = QColor("#191D27") if dark else QColor("#FAFBFE")
        else:
            bg = QColor("#151820") if dark else QColor("#FFFFFF")
        p.fillRect(rect, bg)

        # 极细中性制图点阵底纹
        dot_c = QColor(tone_c.red(), tone_c.green(), tone_c.blue(), 34) if self._drag_over else (
            QColor(255, 255, 255, 13) if dark else QColor(15, 23, 42, 13)
        )
        draw_dot_grid(p, rect, dot_c, spacing=18.0, radius=0.75)

        p.setClipping(False)

        # 虚线外框
        bd_c = tone_c if (self._drag_over or self._hover) else to_qcolor(S._BORDER_STRONG)
        pen = QPen(bd_c, 1.6 if self._drag_over else 1.2, Qt.PenStyle.DashLine)
        pen.setDashPattern([6, 4])
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(rect, 16.0, 16.0)

        # 左侧 / 居中排布：横向精工布局更省高度且更有设计感
        cx = w / 2.0
        cy = h / 2.0

        # 计算文本宽度以便整体居中
        f_title = QFont(self.font())
        f_title.setPixelSize(14)
        f_title.setWeight(QFont.Weight.DemiBold)
        f_sub = QFont(self.font())
        f_sub.setPixelSize(12)

        p.setFont(f_title)
        tw = p.fontMetrics().horizontalAdvance(self._title)
        p.setFont(f_sub)
        sw = p.fontMetrics().horizontalAdvance(self._subtitle)
        text_block_w = min(max(tw, sw) + 8.0, w - 180.0)

        # 图标光环 + 文本整体居中
        halo_sz = 44.0
        total_w = halo_sz + 16.0 + text_block_w
        start_x = max(24.0, cx - total_w / 2.0)

        halo_r = QRectF(start_x, cy - halo_sz / 2.0, halo_sz, halo_sz)
        p.setPen(QPen(QColor(tone_c.red(), tone_c.green(), tone_c.blue(), 75), 1.0))
        p.setBrush(QColor(tone_c.red(), tone_c.green(), tone_c.blue(), 34 if dark else 22))
        p.drawRoundedRect(halo_r, 13.0, 13.0)

        pm = icon_pixmap(self._icon_name, tone_c, 20)
        if not pm.isNull():
            p.drawPixmap(int(halo_r.center().x() - 10.0), int(halo_r.center().y() - 10.0), pm)

        tx = halo_r.right() + 16.0
        p.setFont(f_title)
        p.setPen(to_qcolor(S._TEXT_PRIMARY))
        p.drawText(QRectF(tx, cy - 20.0, text_block_w, 21.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._title)

        p.setFont(f_sub)
        p.setPen(to_qcolor(S._TEXT_TERTIARY))
        p.drawText(QRectF(tx, cy + 2.0, text_block_w, 18.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._subtitle)

        # 右侧格式徽章胶囊
        if self._formats and w >= 640:
            f_pill = QFont(self.font())
            f_pill.setPixelSize(10.5)
            f_pill.setWeight(QFont.Weight.DemiBold)
            p.setFont(f_pill)
            rx = w - 20.0
            for fmt in reversed(self._formats):
                pw = p.fontMetrics().horizontalAdvance(fmt) + 14.0
                rx -= pw
                pr = QRectF(rx, cy - 11.0, pw, 22.0)
                p.setPen(QPen(QColor(tone_c.red(), tone_c.green(), tone_c.blue(), 55), 0.8))
                p.setBrush(QColor(tone_c.red(), tone_c.green(), tone_c.blue(), 24 if dark else 14))
                p.drawRoundedRect(pr, 6.0, 6.0)
                p.setPen(tone_c)
                p.drawText(pr, Qt.AlignmentFlag.AlignCenter, fmt)
                rx -= 6.0
        p.end()


class CommandPaletteDialog(QDialog):
    """Raycast / Linear 风格全局命令面板（Ctrl+K 快速跳转任意页面或触发全局动作）。"""

    def __init__(self, commands: list[tuple[str, str, str, Callable]], parent=None):
        """commands: [(icon_name, title, subtitle, callback), ...]"""
        super().__init__(parent)
        self._commands = commands
        self._filtered: list[tuple[str, str, str, Callable]] = list(commands)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Popup)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(560, 400)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 10, 10, 10)

        card = QFrame()
        card.setObjectName("CommandCard")
        dark = S.get_theme() == "dark"
        bg = "#141824" if dark else "#FFFFFF"
        bd = "rgba(129, 140, 248, 0.36)" if dark else "#CFD8E8"
        card.setStyleSheet(
            f"QFrame#CommandCard {{ background: {bg}; border: 1px solid {bd}; border-radius: 16px; }}"
        )
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 14, 14, 12)
        lay.setSpacing(10)

        self.search = QLineEdit()
        self.search.setObjectName("SearchField")
        self.search.setPlaceholderText("输入页面名、工具或操作（如：PSD、周报、深色）…")
        self.search.setMinimumHeight(40)
        self.search.textChanged.connect(self._filter)
        self.search.returnPressed.connect(self._execute_current)
        lay.addWidget(self.search)

        self.list_widget = QListWidget()
        self.list_widget.setStyleSheet(
            "QListWidget { background: transparent; border: 0; outline: 0; }"
            f"QListWidget::item {{ border: 1px solid transparent; border-radius: 10px; padding: 8px 10px; color: {S._TEXT_PRIMARY}; }}"
            f"QListWidget::item:selected {{ background: {S._ACCENT_LIGHT}; border: 1px solid {S._BORDER_NAV_CHECKED}; color: {S._TEXT_PRIMARY}; }}"
            f"QListWidget::item:hover {{ background: {S._SIDEBAR_HOVER}; }}"
        )
        self.list_widget.itemActivated.connect(lambda _item: self._execute_current())
        self.list_widget.itemClicked.connect(lambda _item: self._execute_current())
        lay.addWidget(self.list_widget, 1)

        hint = QLabel("↑↓ 选择  ·  Enter 确认  ·  Esc 关闭")
        hint.setObjectName("Caption")
        hint.setAlignment(Qt.AlignmentFlag.AlignRight)
        lay.addWidget(hint)

        outer.addWidget(card)
        self._filter("")
        self.search.setFocus()

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self.reject()
            return
        if key in (Qt.Key.Key_Down, Qt.Key.Key_Up):
            count = self.list_widget.count()
            if count:
                row = self.list_widget.currentRow()
                row = (row + (1 if key == Qt.Key.Key_Down else -1)) % count
                self.list_widget.setCurrentRow(row)
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._execute_current()
            return
        super().keyPressEvent(event)

    def _filter(self, text: str) -> None:
        q = text.strip().lower()
        self._filtered = [
            cmd for cmd in self._commands
            if not q or q in cmd[1].lower() or q in cmd[2].lower()
        ]
        self.list_widget.clear()
        accent = tone_qcolor("indigo")
        for icon_name, title, subtitle, _cb in self._filtered:
            item = QListWidgetItem(f"  {title}    —    {subtitle}")
            item.setIcon(icon_pixmap(icon_name, accent, 16))
            self.list_widget.addItem(item)
        if self.list_widget.count():
            self.list_widget.setCurrentRow(0)

    def _execute_current(self) -> None:
        row = self.list_widget.currentRow()
        if 0 <= row < len(self._filtered):
            cb = self._filtered[row][3]
            self.accept()
            cb()


class StudioIconBadge(QFrame):
    """3D 宝石发光圆角勋章：大尺寸（>=34px 页头主章）呈现立体高光宝石质感，小尺寸呈现通透微光徽章。"""

    def __init__(self, icon_name: str, tone: str = "indigo", size: int = 38, icon_size: int = 18, parent=None):
        super().__init__(parent)
        self._icon_name = icon_name
        self._tone = tone
        self._icon_size = icon_size
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_icon(self, icon_name: str, tone: str | None = None) -> None:
        self._icon_name = icon_name
        if tone is not None:
            self._tone = tone
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        dark = S.get_theme() == "dark"
        tone_c = tone_qcolor(self._tone, dark)
        w, h = float(self.width()), float(self.height())
        is_hero = w >= 34.0

        if is_hero:
            rect = QRectF(1.5, 1.5, w - 3.0, h - 3.5)
            radius = round(w * 0.30, 1)
            draw_soft_elevation(p, rect, radius, dark, strength=1.1)
            base_c = tone_qcolor(self._tone, False)
            grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
            grad.setColorAt(0.0, base_c.lighter(118))
            grad.setColorAt(0.55, base_c)
            grad.setColorAt(1.0, base_c.darker(122))
            p.setPen(QPen(QColor(255, 255, 255, 135 if dark else 175), 1.0))
            p.setBrush(grad)
            p.drawRoundedRect(rect, radius, radius)
            draw_top_specular(p, rect, radius, True)
            ic_color = QColor("#FFFFFF")
        else:
            rect = QRectF(0.6, 0.6, w - 1.2, h - 1.2)
            radius = round(w * 0.29, 1)
            grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
            grad.setColorAt(0.0, QColor(tone_c.red(), tone_c.green(), tone_c.blue(), 58 if dark else 34))
            grad.setColorAt(1.0, QColor(tone_c.red(), tone_c.green(), tone_c.blue(), 26 if dark else 16))
            p.setPen(QPen(QColor(tone_c.red(), tone_c.green(), tone_c.blue(), 105 if dark else 68), 1.0))
            p.setBrush(grad)
            p.drawRoundedRect(rect, radius, radius)
            ic_color = tone_c

        pm = icon_pixmap(self._icon_name, ic_color, self._icon_size)
        if not pm.isNull():
            ox = (w - self._icon_size) / 2.0
            oy = (h - self._icon_size) / 2.0 - (0.5 if is_hero else 0.0)
            p.drawPixmap(int(ox), int(oy), pm)
        p.end()


class CommandTriggerBar(QPushButton):
    """顶栏中央精工命令触发胶囊：左侧放大镜 + 占位提示 + 右侧实体微雕键帽 Ctrl P。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("CommandTrigger")
        self.setFixedSize(304, 28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hover = False
        self.setStyleSheet("background: transparent; border: 0;")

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
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        dark = S.get_theme() == "dark"
        w, h = float(self.width()), float(self.height())
        rect = QRectF(0.5, 0.5, w - 1.0, h - 1.0)

        if dark:
            bg = QColor("#1D212D") if self._hover else QColor("#151820")
            bd = QColor(255, 255, 255, 42) if self._hover else QColor(255, 255, 255, 22)
        else:
            bg = QColor("#FFFFFF")
            bd = QColor("#CBD5E1") if self._hover else QColor("#E4E8F0")

        p.setPen(QPen(bd, 1.0))
        p.setBrush(bg)
        p.drawRoundedRect(rect, 9.0, 9.0)
        draw_top_specular(p, rect, 9.0, dark)

        ic_c = tone_qcolor("indigo", dark) if self._hover else to_qcolor(S._TEXT_TERTIARY)
        pm = icon_pixmap("search", ic_c, 13)
        if not pm.isNull():
            p.drawPixmap(11, int((h - 13.0) / 2.0), pm)

        f = QFont(self.font())
        f.setPixelSize(12)
        f.setWeight(QFont.Weight.Medium)
        p.setFont(f)
        p.setPen(to_qcolor(S._TEXT_PRIMARY if self._hover else S._TEXT_TERTIARY))
        p.drawText(
            QRectF(30.0, 0.0, w - 92.0, h),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            "快速跳转页面或执行命令…",
        )

        # 右侧实体键帽胶囊 Ctrl P
        kbd_r = QRectF(w - 54.0, (h - 18.0) / 2.0, 46.0, 18.0)
        kbd_bg = QColor("#1E222E") if dark else QColor("#F4F5F8")
        kbd_bd = QColor(255, 255, 255, 26) if dark else QColor("#DCE1EB")
        p.setPen(QPen(kbd_bd, 0.9))
        p.setBrush(kbd_bg)
        p.drawRoundedRect(kbd_r, 5.0, 5.0)
        f_kbd = QFont(self.font())
        f_kbd.setPixelSize(10.2)
        f_kbd.setWeight(QFont.Weight.Bold)
        p.setFont(f_kbd)
        p.setPen(tone_qcolor("indigo", dark) if self._hover else to_qcolor(S._TEXT_TERTIARY))
        p.drawText(kbd_r, Qt.AlignmentFlag.AlignCenter, "Ctrl P")
        p.end()


class StudioStatusDot(QWidget):
    """底部 ActionBar 精密状态指示灯（就绪翠绿 / 运行靛青脉冲 / 异常珊瑚红）。"""

    def __init__(self, state: str = "ready", parent=None):
        super().__init__(parent)
        self._state = state
        self.setFixedSize(12, 12)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_state(self, state: str) -> None:
        if state != self._state:
            self._state = state
            self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        tone = "amber" if self._state == "busy" else ("rose" if self._state == "error" else "emerald")
        c = tone_qcolor(tone)
        halo = QColor(c.red(), c.green(), c.blue(), 48)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(halo)
        p.drawEllipse(QPointF(6.0, 6.0), 5.5, 5.5)
        p.setBrush(c)
        p.drawEllipse(QPointF(6.0, 6.0), 3.0, 3.0)
        p.end()


class StudioPageHeader(QFrame):
    """全站统一极光玻璃指挥舱页头：
    - 半透磨砂玻璃横幅底板 + 领域色左翼极光晕染 + 右翼丝绸流光波纹 + 制图微点阵；
    - 左侧 42×42 立体宝石勋章 + 主标题 + 大写胶囊眉标 + 副标题 + 右侧操作槽；
    - 严格先绑定 parent=self 再入布局，零顶层闪窗。
    """

    def __init__(
        self,
        icon_name: str,
        title: str,
        tag: str,
        subtitle: str = "",
        *,
        tone: str = "indigo",
        parent=None,
    ):
        super().__init__(parent)
        self._tone = tone
        self._icon_name = icon_name
        self.setObjectName("StudioPageHeader")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(18, 12, 18, 13)
        lay.setSpacing(14)

        self.badge = StudioIconBadge(icon_name, tone=tone, size=42, icon_size=20, parent=self)
        lay.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignVCenter)

        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(2)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(10)
        self.title_label = QLabel(title, self)
        self.title_label.setObjectName("PageTitle")
        top_row.addWidget(self.title_label)
        if tag:
            self.tag_label = QLabel(tag, self)
            self.tag_label.setObjectName("TitleTag")
            top_row.addWidget(self.tag_label)
        top_row.addStretch(1)
        col.addLayout(top_row)

        self.subtitle_label = QLabel(subtitle, self)
        self.subtitle_label.setObjectName("PageSubtitle")
        self.subtitle_label.setWordWrap(True)
        col.addWidget(self.subtitle_label)
        if not subtitle:
            self.subtitle_label.hide()

        lay.addLayout(col, 1)

        self.actions_layout = QHBoxLayout()
        self.actions_layout.setContentsMargins(0, 0, 0, 0)
        self.actions_layout.setSpacing(8)
        self.actions_layout.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        lay.addLayout(self.actions_layout)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        dark = S.get_theme() == "dark"
        w, h = float(self.width()), float(self.height())
        rect = QRectF(1.0, 1.0, w - 2.0, h - 3.0)

        draw_soft_elevation(p, rect, 16.0, dark, strength=0.65)

        bg = QColor("#151820") if dark else QColor("#FFFFFF")
        bd = to_qcolor(S._BORDER_LIGHT)
        p.setPen(QPen(bd, 1.0))
        p.setBrush(bg)
        p.drawRoundedRect(rect, 16.0, 16.0)
        draw_top_specular(p, rect, 16.0, dark)
        p.end()

    def refresh_theme(self) -> None:
        self.badge.update()
        self.update()


def make_section_header(icon_name: str, title: str, tone: str = "indigo") -> tuple[QHBoxLayout, StudioIconBadge, QLabel]:
    """创建卡片内部小标题栏（26×26 图标小勋章 + 粗体标题 + 右侧弹簧）。"""
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(8)
    badge = StudioIconBadge(icon_name, tone=tone, size=26, icon_size=13)
    lbl = QLabel(title)
    lbl.setObjectName("CardTitle")
    row.addWidget(badge)
    row.addWidget(lbl)
    return row, badge, lbl


def set_btn_icon(btn: QPushButton, icon_name: str, color: str | None = None, size: int = 15) -> None:
    """给按钮绑定高分屏矢量图标，并记忆参数供主题切换时一键刷新。"""
    from .icons import icon as painted_icon

    btn._studio_icon_spec = (icon_name, color, size)
    resolved = color or ("#FFFFFF" if btn.objectName() == "PrimaryButton" else S._TEXT_SECONDARY)
    btn.setIcon(painted_icon(icon_name, resolved, size))
    btn.setIconSize(QSize(size, size))


def refresh_btn_icons(root_widget: QWidget) -> None:
    """刷新指定容器下所有通过 set_btn_icon 绑定过的按钮图标颜色。"""
    from .icons import icon as painted_icon

    for btn in root_widget.findChildren(QPushButton):
        spec = getattr(btn, "_studio_icon_spec", None)
        if spec is None:
            continue
        icon_name, custom_color, size = spec
        if custom_color == "accent":
            resolved = S._ACCENT
        elif custom_color:
            resolved = custom_color
        elif btn.objectName() == "PrimaryButton":
            resolved = "#FFFFFF"
        elif btn.objectName() == "GhostAccentButton":
            resolved = S._ACCENT
        else:
            resolved = S._TEXT_SECONDARY
        btn.setIcon(painted_icon(icon_name, resolved, size))
    for badge in root_widget.findChildren(StudioIconBadge):
        badge.update()


class ArtboardBlueprintPreview(QFrame):
    """PS 建文件右侧实时等比画板蓝图预览器（自动缩放展示 1:1 主图 / 横幅 / 竖长图比例与尺寸标尺）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._w = 800
        self._h = 800
        self._bg_mode = "white"
        self._label = "主图"
        self.setMinimumHeight(148)
        self.setMaximumHeight(176)

    def set_spec(self, width: int, height: int, bg_mode: str = "white", label: str = "") -> None:
        self._w = max(1, int(width))
        self._h = max(1, int(height))
        self._bg_mode = bg_mode or "white"
        self._label = label
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        dark = S.get_theme() == "dark"
        w, h = float(self.width()), float(self.height())
        outer = QRectF(0.5, 0.5, w - 1.0, h - 1.0)
        accent = tone_qcolor("indigo", dark)

        clip = QPainterPath()
        clip.addRoundedRect(outer, 12.0, 12.0)
        p.setClipPath(clip)
        p.fillRect(outer, QColor("#0F131E") if dark else QColor("#F3F6FC"))
        draw_dot_grid(
            p, outer,
            QColor(255, 255, 255, 18) if dark else QColor(79, 70, 229, 22),
            spacing=14.0, radius=0.75,
        )
        p.setClipping(False)
        p.setPen(QPen(to_qcolor(S._BORDER_LIGHT), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(outer, 12.0, 12.0)

        # 计算画板缩放矩形（极端长图如 790×5000 做视觉对数阻尼，保证既能看出修长比例又不会缩成 2px 细线）
        avail_w = w - 68.0
        avail_h = h - 46.0
        raw_ratio = self._w / self._h
        clamped_ratio = max(0.26, min(3.6, raw_ratio))
        if avail_w / avail_h > clamped_ratio:
            art_h = avail_h
            art_w = art_h * clamped_ratio
        else:
            art_w = avail_w
            art_h = art_w / clamped_ratio

        cx, cy = w / 2.0, (h - 14.0) / 2.0
        art = QRectF(cx - art_w / 2.0, cy - art_h / 2.0, art_w, art_h)

        # 背景填充（白色 / 黑色 / 透明棋盘格）
        art_clip = QPainterPath()
        art_clip.addRoundedRect(art, 5.0, 5.0)
        p.save()
        p.setClipPath(art_clip)
        if self._bg_mode == "transparent":
            c1 = QColor("#262C3D") if dark else QColor("#FFFFFF")
            c2 = QColor("#1C2130") if dark else QColor("#E2E8F0")
            cell = 7.0
            y = art.top()
            row_i = 0
            while y < art.bottom():
                x = art.left()
                col_i = 0
                while x < art.right():
                    p.fillRect(QRectF(x, y, cell, cell), c1 if (row_i + col_i) % 2 == 0 else c2)
                    x += cell
                    col_i += 1
                y += cell
                row_i += 1
        elif self._bg_mode == "black":
            p.fillRect(art, QColor("#0B0D13"))
        else:
            p.fillRect(art, QColor("#FFFFFF"))
        p.restore()

        # 画板投影 + 边框 + 安全参考虚线框 + CAD 四角裁切准星
        draw_soft_elevation(p, art, 5.0, dark, strength=1.2)
        p.setPen(QPen(accent, 1.5))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(art, 5.0, 5.0)

        # 四角 CAD 裁切准星线
        cm = 5.5
        gap = 3.5
        p.setPen(QPen(QColor(accent.red(), accent.green(), accent.blue(), 145), 1.1))
        for x0, dx in ((art.left() - gap, -cm), (art.right() + gap, cm)):
            for y0, dy in ((art.top() - gap, -cm), (art.bottom() + gap, cm)):
                p.drawLine(QPointF(x0, y0), QPointF(x0 + dx, y0))
                p.drawLine(QPointF(x0, y0), QPointF(x0, y0 + dy))

        if art_w >= 28 and art_h >= 28:
            safe = art.adjusted(5.0, 5.0, -5.0, -5.0)
            pen_safe = QPen(QColor(accent.red(), accent.green(), accent.blue(), 85), 0.9, Qt.PenStyle.DashLine)
            pen_safe.setDashPattern([3, 3])
            p.setPen(pen_safe)
            p.drawRoundedRect(safe, 3.0, 3.0)

        # 右上角画幅比例语义胶囊
        ratio_lbl = "1:1 方图" if abs(self._w - self._h) <= max(self._w, self._h) * 0.15 else ("横版画幅" if self._w > self._h else "竖版长图")
        f_tag = QFont(self.font())
        f_tag.setPixelSize(9.5)
        f_tag.setWeight(QFont.Weight.Bold)
        p.setFont(f_tag)
        tw = p.fontMetrics().horizontalAdvance(ratio_lbl) + 12.0
        tr = QRectF(w - tw - 8.0, 7.0, tw, 18.0)
        p.setPen(QPen(QColor(accent.red(), accent.green(), accent.blue(), 70), 0.8))
        p.setBrush(QColor(accent.red(), accent.green(), accent.blue(), 34 if dark else 20))
        p.drawRoundedRect(tr, 5.0, 5.0)
        p.setPen(accent)
        p.drawText(tr, Qt.AlignmentFlag.AlignCenter, ratio_lbl)

        # 底部像素比例标尺标签
        f = QFont(self.font())
        f.setPixelSize(10.5)
        f.setWeight(QFont.Weight.DemiBold)
        p.setFont(f)
        p.setPen(accent if dark else QColor("#4338CA"))
        p.drawText(
            QRectF(8.0, h - 22.0, w - 16.0, 18.0),
            Qt.AlignmentFlag.AlignCenter,
            f"CAD 画板蓝图  ·  {self._w} × {self._h} px",
        )
        p.end()

