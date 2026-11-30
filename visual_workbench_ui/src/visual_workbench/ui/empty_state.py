"""Reusable, action-oriented empty state for library and tool views."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from . import styles as S
from .icons import icon_pixmap, to_qcolor
from .studio_kit import draw_dot_grid, draw_soft_elevation, draw_top_specular


class _OrbitalHeroEmblem(QWidget):
    """极简建筑感同心星轨徽章（纯净中性灰几何线框 + 单色精工主章，零杂色光污染）。"""

    def __init__(self, icon_name: str, parent=None):
        super().__init__(parent)
        self._icon_name = icon_name
        self.setFixedSize(100, 92)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_icon_name(self, icon_name: str) -> None:
        self._icon_name = icon_name
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        dark = S.get_theme() == "dark"
        w, h = float(self.width()), float(self.height())
        cx, cy = w / 2.0, h / 2.0

        ring_outer = QColor(255, 255, 255, 24) if dark else QColor(15, 23, 42, 24)
        ring_inner = QColor(255, 255, 255, 34) if dark else QColor(15, 23, 42, 32)
        accent = QColor("#6366F1" if dark else "#4F46E5")

        # 1. 外层纯净建筑虚线环
        pen_orbit = QPen(ring_outer, 1.0, Qt.PenStyle.DashLine)
        pen_orbit.setDashPattern([4, 4])
        p.setPen(pen_orbit)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(cx, cy), 40.0, 40.0)

        # 2. 中层极细中性圆环
        p.setPen(QPen(ring_inner, 1.0))
        p.setBrush(QColor(255, 255, 255, 8) if dark else QColor(241, 245, 249, 180))
        p.drawEllipse(QPointF(cx, cy), 30.0, 30.0)

        # 3. 克制的中性轨道刻度点
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(accent)
        p.drawEllipse(QPointF(cx + 28.5, cy - 28.0), 2.3, 2.3)
        p.setBrush(QColor(255, 255, 255, 65) if dark else QColor(148, 163, 184, 150))
        p.drawEllipse(QPointF(cx - 32.0, cy + 23.5), 2.0, 2.0)

        # 4. 中心 46×46 纯净立体方章（无杂乱青绿撞色）
        core = QRectF(cx - 23.0, cy - 23.0, 46.0, 46.0)
        draw_soft_elevation(p, core, 14.0, dark, strength=1.0)

        grad = QLinearGradient(core.topLeft(), core.bottomRight())
        if dark:
            grad.setColorAt(0.0, QColor("#252B3D"))
            grad.setColorAt(1.0, QColor("#1A1E2C"))
            bd_c = QColor(255, 255, 255, 42)
            ic_c = QColor("#A5B4FC")
        else:
            grad.setColorAt(0.0, QColor("#FFFFFF"))
            grad.setColorAt(1.0, QColor("#F4F6FB"))
            bd_c = QColor("#D8DFEC")
            ic_c = QColor("#4F46E5")

        p.setPen(QPen(bd_c, 1.0))
        p.setBrush(grad)
        p.drawRoundedRect(core, 14.0, 14.0)
        draw_top_specular(p, core, 14.0, dark)

        pm = icon_pixmap(self._icon_name, ic_c, 21)
        if not pm.isNull():
            p.drawPixmap(int(cx - 10.5), int(cy - 10.5), pm)
        p.end()


class EmptyStatePanel(QFrame):
    """通用纯净空状态面板（无彩色背光污染，保持纯白/纯曜石黑设计画布准确度）。"""

    def __init__(self, icon_name: str, parent=None, *, frameless: bool = False):
        super().__init__(parent)
        self._frameless = frameless
        self.setObjectName("EmptyStateBare" if frameless else "EmptyState")
        self.setMinimumHeight(230 if frameless else 270)
        self._icon_name = icon_name

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 24, 24, 24)
        outer.addStretch(1)

        visual_row = QHBoxLayout()
        visual_row.addStretch()
        self._emblem = _OrbitalHeroEmblem(icon_name, self)
        self.icon_label = QLabel(self._emblem)
        self.icon_label.hide()
        visual_row.addWidget(self._emblem)
        visual_row.addStretch()
        outer.addLayout(visual_row)
        outer.addSpacing(12)

        self.title_label = QLabel(self)
        self.title_label.setObjectName("EmptyStateTitle")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        outer.addWidget(self.title_label)
        outer.addSpacing(6)

        self.detail_label = QLabel(self)
        self.detail_label.setObjectName("EmptyStateDetail")
        self.detail_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.detail_label.setWordWrap(True)
        self.detail_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.detail_label.setMaximumWidth(400)
        detail_row = QHBoxLayout()
        detail_row.addStretch(1)
        detail_row.addWidget(self.detail_label, 10)
        detail_row.addStretch(1)
        outer.addLayout(detail_row)
        outer.addSpacing(18)

        action_row = QHBoxLayout()
        action_row.addStretch()
        self.action_button = QPushButton(self)
        self.action_button.setObjectName("PrimaryButton")
        self.action_button.setMinimumWidth(144)
        self.action_button.setMinimumHeight(36)
        self.action_button.setCursor(Qt.CursorShape.PointingHandCursor)
        action_row.addWidget(self.action_button)
        action_row.addStretch()
        outer.addLayout(action_row)
        outer.addStretch(1)
        self.refresh_theme()

    def paintEvent(self, event):
        if self._frameless:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        dark = S.get_theme() == "dark"
        w, h = float(self.width()), float(self.height())
        rect = QRectF(1.0, 1.0, w - 2.0, h - 2.0)

        p.setPen(QPen(to_qcolor(S._BORDER_LIGHT), 1.0))
        p.setBrush(to_qcolor(S._CARD_BG))
        p.drawRoundedRect(rect, 16.0, 16.0)
        draw_dot_grid(
            p, rect,
            QColor(255, 255, 255, 9) if dark else QColor(15, 23, 42, 11),
            spacing=22.0, radius=0.75,
        )
        draw_top_specular(p, rect, 16.0, dark)
        p.end()

    def set_content(self, title: str, detail: str, action: str) -> None:
        self.title_label.setText(title)
        self.detail_label.setText(detail)
        self.action_button.setText(action)

    def refresh_theme(self) -> None:
        self._emblem.update()
        self.update()
