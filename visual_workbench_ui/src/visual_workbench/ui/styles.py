"""设计系统 —— Studio Pro Precision 极简精工视觉规范（Alabaster 浅色 / Obsidian 深色）。

设计原则：
1. 统一单一主色（Studio Indigo-Cobalt `#4F46E5` / `#6366F1`）与建筑感中性色阶，彻底消除多套色板割裂；
2. 遵循精确嵌套圆角阶梯（外卡 16px / 子块 12px / 控件与按钮 10px / 徽章与键帽 6~10px），全线显式声明 `border: 1px solid ...`，杜绝 Qt Windows 圆角退化与 999px 裁切畸变；
3. 零双重嵌套边框：卡片内的空状态使用 `#EmptyStateBare`，卡片内的摘要面板使用 `#RecessedBox`；
4. 通用 `PillBadgeDelegate(QStyledItemDelegate)` 支持浅/深双主题柔和胶囊与 1px 微描边。
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QAbstractAnimation, QEasingCurve, QPoint, QPropertyAnimation, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication, QGraphicsDropShadowEffect, QGraphicsOpacityEffect,
    QStyledItemDelegate, QWidget,
)

_RES = Path(__file__).resolve().parent / "resources"
_ARROW_DOWN = (_RES / "arrow_down.png").as_posix()
_ARROW_UP = (_RES / "arrow_up.png").as_posix()
_CHEV_LEFT = (_RES / "chevron_left.png").as_posix()
_CHEV_RIGHT = (_RES / "chevron_right.png").as_posix()
_ARROW_DOWN_DARK = (_RES / "arrow_down_dark.png").as_posix()
_ARROW_UP_DARK = (_RES / "arrow_up_dark.png").as_posix()
_CHEV_LEFT_DARK = (_RES / "chevron_left_dark.png").as_posix()
_CHEV_RIGHT_DARK = (_RES / "chevron_right_dark.png").as_posix()
_CHECK = (_RES / "check.png").as_posix()

CURRENT_THEME = "light"

# ── 兼容常量（保持既有引用不报错，色值同步至 Studio Pro 精工色阶） ──
STRATUS_INK = "#0F172A"
STRATUS_SKY = "#4F46E5"
STRATUS_CORAL = "#DC2626"
STRATUS_CORAL_SOFT = "#F87171"
STRATUS_AMBER = "#F59E0B"
STRATUS_CANVAS = "#F2F4F8"
STRATUS_BENTO = "#F7F8FB"
STRATUS_BORDER = "#D8DFEB"

# ── 间距（4pt 栅格） ──
SP_1, SP_2, SP_3, SP_4 = 4, 8, 12, 16
SP_5, SP_6, SP_8, SP_10 = 20, 24, 32, 40

# ── 精确嵌套圆角阶梯（绝不使用 999px） ──
R_XS = 6
R_SM = 10     # 按钮 / 输入框 / 导航项 / 分段控件
R_MD = 12     # 内部子卡片 / 规格框 / 预览框
R_LG = 16     # 主内容白卡 / 侧栏
R_XL = 20     # 外层 Bento 容器
R_PILL = 11   # 状态小胶囊（22px 高的一半）


def _rgba(r: int, g: int, b: int, alpha: float) -> str:
    return f"rgba({r},{g},{b},{alpha:g})"


def to_qcolor(text, fallback: str = "#888888") -> QColor:
    if isinstance(text, QColor):
        return text
    value = str(text or "").strip()
    if value.startswith("rgb(") or value.startswith("rgba("):
        inner = value[value.index("(") + 1:value.rindex(")")]
        parts = [p.strip() for p in inner.split(",")]
        try:
            r, g, b = (int(float(parts[0])), int(float(parts[1])), int(float(parts[2])))
            alpha = float(parts[3]) if len(parts) > 3 else 1.0
            return QColor(r, g, b, max(0, min(255, round(alpha * 255))))
        except (ValueError, IndexError):
            return QColor(fallback)
    color = QColor(value)
    return color if color.isValid() else QColor(fallback)


class PillBadgeDelegate(QStyledItemDelegate):
    """通用表格状态胶囊代理：用 QPainter 在单元格正中绘制双主题适配的柔和圆角胶囊，彻底消除裁切。"""

    PILL_ROLE = Qt.ItemDataRole.UserRole + 2

    def __init__(self, parent=None, color_fn=None) -> None:
        super().__init__(parent)
        self._color_fn = color_fn

    def paint(self, painter: QPainter, option, index) -> None:
        text = (index.data(Qt.ItemDataRole.DisplayRole) or "").strip()
        if not text:
            super().paint(painter, option, index)
            return

        dark = CURRENT_THEME == "dark"
        colors = index.data(self.PILL_ROLE)
        if isinstance(colors, (tuple, list)) and len(colors) >= 2:
            bg_hex, fg_hex = str(colors[0]), str(colors[1])
        elif self._color_fn is not None:
            try:
                bg_hex, fg_hex = self._color_fn(text)
            except Exception:
                bg_hex, fg_hex = ("rgba(99,102,241,0.18)", "#A5B4FC") if dark else ("#EEF2FF", "#4338CA")
        else:
            if any(k in text for k in ("失败", "错误", "打不开", "未通过", "非透明", "异常")):
                bg_hex, fg_hex = ("rgba(239,68,68,0.18)", "#FCA5A5") if dark else ("#FEF2F2", "#B91C1C")
            elif any(k in text for k in ("重名", "跳过", "空", "不单独", "工程", "警告", "整文件夹")):
                bg_hex, fg_hex = ("rgba(245,158,11,0.18)", "#FCD34D") if dark else ("#FFFBEB", "#B45309")
            elif any(k in text for k in ("待建组", "待", "进行中", "PSD")):
                bg_hex, fg_hex = ("rgba(99,102,241,0.20)", "#A5B4FC") if dark else ("#EEF2FF", "#4338CA")
            elif any(k in text for k in ("已建组", "已完成", "通过", "已导出", "已清理", "已索引", "准备就绪", "免抠", "图片")):
                bg_hex, fg_hex = ("rgba(16,185,129,0.18)", "#6EE7B7") if dark else ("#ECFDF5", "#047857")
            else:
                bg_hex, fg_hex = ("rgba(148,163,184,0.16)", "#CBD5E1") if dark else ("#F1F5F9", "#475569")

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        font = QFont(option.font)
        font.setPixelSize(11)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)

        fm = painter.fontMetrics()
        pill_h = 22.0
        pill_w = max(54.0, min(float(option.rect.width() - 12), fm.horizontalAdvance(text) + 20.0))
        cx = option.rect.x() + option.rect.width() / 2.0
        cy = option.rect.y() + option.rect.height() / 2.0
        pill_rect = QRectF(cx - pill_w / 2.0, cy - pill_h / 2.0, pill_w, pill_h)

        bg_c = to_qcolor(bg_hex)
        fg_c = to_qcolor(fg_hex)
        border_c = QColor(fg_c)
        border_c.setAlpha(42 if dark else 34)

        painter.setPen(QPen(border_c, 0.8))
        painter.setBrush(bg_c)
        painter.drawRoundedRect(pill_rect, 7.0, 7.0)

        painter.setPen(QPen(fg_c))
        painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()


_INK = (15, 23, 42)
_PAPER = (242, 244, 248)

# ═══════════════════════════════════════════════════════════════
#  浅色主题（Alabaster Studio：#F2F4F8 建筑感冷灰画布 + #FFFFFF 精工白卡 + #4F46E5 钴靛主色）
# ═══════════════════════════════════════════════════════════════
_LIGHT_BG = "#F2F4F8"
_LIGHT_SURFACE = "#FFFFFF"
_LIGHT_SURFACE_TOP = "#FFFFFF"
_LIGHT_SURFACE_BOTTOM = "#F7F8FB"
_LIGHT_SURFACE_2 = "#F7F8FB"
_LIGHT_SURFACE_3 = "#ECEFF5"

_LIGHT_BORDER = "#D8DFEB"
_LIGHT_BORDER_STRONG = "#B8C3D6"
_LIGHT_BORDER_LIGHT = "#E5E9F2"

_LIGHT_SIDEBAR_BG = "transparent"
_LIGHT_SIDEBAR_TEXT = "#475569"
_LIGHT_SIDEBAR_TEXT_ACTIVE = "#4F46E5"
_LIGHT_SIDEBAR_HOVER = _rgba(15, 23, 42, 0.045)
_LIGHT_SIDEBAR_ACTIVE_BG = _rgba(79, 70, 229, 0.09)

_LIGHT_CARD_BG = _LIGHT_SURFACE
_LIGHT_CARD_BORDER = _LIGHT_BORDER_LIGHT
_LIGHT_CARD_SHADOW = _rgba(*_INK, 0.045)
_LIGHT_CARD_SHADOW_HOVER = _rgba(*_INK, 0.09)

_LIGHT_ACCENT = "#4F46E5"
_LIGHT_ACCENT_HOVER = "#4338CA"
_LIGHT_ACCENT_PRESSED = "#3730A3"
_LIGHT_ACCENT_LIGHT = _rgba(79, 70, 229, 0.09)
_LIGHT_ACCENT_SOFT = _rgba(79, 70, 229, 0.22)
_LIGHT_NAV_ACTIVE_ICON = "#4F46E5"
_LIGHT_AMBER = "#B45309"

_LIGHT_TEXT_PRIMARY = "#0F172A"
_LIGHT_TEXT_SECONDARY = "#475569"
_LIGHT_TEXT_TERTIARY = "#8290A6"
_LIGHT_TEXT_ON_DARK = "#475569"
_LIGHT_TEXT_ON_DARK_ACTIVE = "#0F172A"

_LIGHT_INPUT_BG = "#FFFFFF"
_LIGHT_INPUT_BORDER = "#D8DFEB"
_LIGHT_INPUT_FOCUS = "#4F46E5"
_LIGHT_SEGMENTED_BG = "#ECEFF5"
_LIGHT_SEGMENTED_ACTIVE_BG = "#FFFFFF"
_LIGHT_SEGMENTED_ACTIVE_SHADOW = "0 1px 2px rgba(15,23,42,0.08)"
_LIGHT_SCROLLBAR_THUMB = _rgba(*_INK, 0.14)
_LIGHT_SCROLLBAR_THUMB_HOVER = _rgba(*_INK, 0.26)
_LIGHT_LOCATION_BG = _LIGHT_SURFACE_2
_LIGHT_SKELETON_BG = _LIGHT_SURFACE_2
_LIGHT_SKELETON_PULSE = _LIGHT_SURFACE_3

_LIGHT_BADGE_PSD_BG = "#EEF2FF"
_LIGHT_BADGE_PSD_FG = "#4338CA"
_LIGHT_BADGE_IMAGE_BG = "#ECFDF5"
_LIGHT_BADGE_IMAGE_FG = "#047857"
_LIGHT_BADGE_WORKORDER_BG = "#FEF2F2"
_LIGHT_BADGE_WORKORDER_FG = "#B91C1C"
_LIGHT_BADGE_PDF_BG = "#FFFBEB"
_LIGHT_BADGE_PDF_FG = "#B45309"
_LIGHT_BADGE_OTHER_BG = "#F1F5F9"
_LIGHT_BADGE_OTHER_FG = "#475569"

_LIGHT_BORDER_SIDEBAR = _LIGHT_BORDER_LIGHT
_LIGHT_BORDER_NAV_CHECKED = _rgba(79, 70, 229, 0.22)
_LIGHT_BORDER_INPUT = _LIGHT_INPUT_BORDER
_LIGHT_BORDER_CARD = _LIGHT_BORDER_LIGHT
_LIGHT_BORDER_CARD_HOVER = _LIGHT_BORDER_STRONG
_LIGHT_NAV_CHECKED_BG = _rgba(79, 70, 229, 0.09)
_LIGHT_NAV_CHECKED_HOVER_BG = _rgba(79, 70, 229, 0.14)

_LIGHT_DANGER = "#DC2626"
_LIGHT_SUCCESS = "#059669"
_LIGHT_WARNING = "#D97706"

# ═══════════════════════════════════════════════════════════════
#  深色主题（Obsidian Studio：#0C0E12 校准曜石黑 + #14171F 层次面板 + #6366F1 荧靛主色）
# ═══════════════════════════════════════════════════════════════
_DARK_BG = "#0C0E12"
_DARK_SURFACE = "#14171F"
_DARK_SURFACE_TOP = "#181C26"
_DARK_SURFACE_BOTTOM = "#11141B"
_DARK_SURFACE_2 = "#10131A"
_DARK_SURFACE_3 = "#1E2330"

_DARK_BORDER = _rgba(255, 255, 255, 0.10)
_DARK_BORDER_STRONG = _rgba(255, 255, 255, 0.20)
_DARK_BORDER_LIGHT = _rgba(255, 255, 255, 0.065)

_DARK_SIDEBAR_BG = "transparent"
_DARK_SIDEBAR_TEXT = "#A3AEBF"
_DARK_SIDEBAR_TEXT_ACTIVE = "#A5B4FC"
_DARK_SIDEBAR_HOVER = _rgba(255, 255, 255, 0.055)
_DARK_SIDEBAR_ACTIVE_BG = _rgba(99, 102, 241, 0.16)

_DARK_CARD_BG = _DARK_SURFACE
_DARK_CARD_BORDER = _DARK_BORDER_LIGHT
_DARK_CARD_SHADOW = "rgba(0,0,0,0.45)"
_DARK_CARD_SHADOW_HOVER = "rgba(0,0,0,0.65)"

_DARK_ACCENT = "#6366F1"
_DARK_ACCENT_HOVER = "#818CF8"
_DARK_ACCENT_PRESSED = "#4F46E5"
_DARK_ACCENT_LIGHT = _rgba(99, 102, 241, 0.16)
_DARK_ACCENT_SOFT = _rgba(129, 140, 248, 0.30)
_DARK_NAV_ACTIVE_ICON = "#818CF8"
_DARK_AMBER = "#FBBF24"

_DARK_TEXT_PRIMARY = "#F4F6FA"
_DARK_TEXT_SECONDARY = "#BEC8D9"
_DARK_TEXT_TERTIARY = "#A0ADC3"
_DARK_TEXT_ON_DARK = "#A3AEBF"
_DARK_TEXT_ON_DARK_ACTIVE = "#FFFFFF"

_DARK_INPUT_BG = "#10131A"
_DARK_INPUT_BORDER = _DARK_BORDER
_DARK_INPUT_FOCUS = _DARK_ACCENT_HOVER
_DARK_SEGMENTED_BG = "#10131A"
_DARK_SEGMENTED_ACTIVE_BG = "#1E2330"
_DARK_SEGMENTED_ACTIVE_SHADOW = "0 1px 2px rgba(0,0,0,0.45)"
_DARK_SCROLLBAR_THUMB = _rgba(255, 255, 255, 0.14)
_DARK_SCROLLBAR_THUMB_HOVER = _rgba(255, 255, 255, 0.26)
_DARK_LOCATION_BG = _DARK_SURFACE_2
_DARK_SKELETON_BG = _DARK_SURFACE_2
_DARK_SKELETON_PULSE = _DARK_SURFACE_3

_DARK_BADGE_PSD_BG = "rgba(99,102,241,0.18)"
_DARK_BADGE_PSD_FG = "#A5B4FC"
_DARK_BADGE_IMAGE_BG = "rgba(16,185,129,0.16)"
_DARK_BADGE_IMAGE_FG = "#6EE7B7"
_DARK_BADGE_WORKORDER_BG = "rgba(239,68,68,0.18)"
_DARK_BADGE_WORKORDER_FG = "#FCA5A5"
_DARK_BADGE_PDF_BG = "rgba(245,158,11,0.18)"
_DARK_BADGE_PDF_FG = "#FCD34D"
_DARK_BADGE_OTHER_BG = _DARK_SURFACE_3
_DARK_BADGE_OTHER_FG = "#CBD5E1"

_DARK_BORDER_SIDEBAR = _DARK_BORDER_LIGHT
_DARK_BORDER_NAV_CHECKED = _rgba(129, 140, 248, 0.34)
_DARK_BORDER_INPUT = _DARK_BORDER
_DARK_BORDER_CARD = _DARK_BORDER_LIGHT
_DARK_BORDER_CARD_HOVER = _DARK_BORDER_STRONG
_DARK_NAV_CHECKED_BG = _rgba(99, 102, 241, 0.16)
_DARK_NAV_CHECKED_HOVER_BG = _rgba(99, 102, 241, 0.24)

_DARK_DANGER = "#F87171"
_DARK_SUCCESS = "#34D399"
_DARK_WARNING = "#FBBF24"

# ═══════════════════════════════════════════════════════════════
#  当前生效值（由 set_theme 切换）
# ═══════════════════════════════════════════════════════════════
_BG = _LIGHT_BG
_SURFACE = _LIGHT_SURFACE
_SURFACE_TOP = _LIGHT_SURFACE_TOP
_SURFACE_BOTTOM = _LIGHT_SURFACE_BOTTOM
_SURFACE_2 = _LIGHT_SURFACE_2
_SURFACE_3 = _LIGHT_SURFACE_3
_BORDER = _LIGHT_BORDER
_BORDER_STRONG = _LIGHT_BORDER_STRONG

_SIDEBAR_BG = _LIGHT_SIDEBAR_BG
_SIDEBAR_TEXT = _LIGHT_SIDEBAR_TEXT
_SIDEBAR_TEXT_ACTIVE = _LIGHT_SIDEBAR_TEXT_ACTIVE
_SIDEBAR_HOVER = _LIGHT_SIDEBAR_HOVER
_SIDEBAR_ACTIVE_BG = _LIGHT_SIDEBAR_ACTIVE_BG

_CARD_BG = _LIGHT_CARD_BG
_CARD_BORDER = _LIGHT_CARD_BORDER
_CARD_SHADOW = _LIGHT_CARD_SHADOW
_CARD_SHADOW_HOVER = _LIGHT_CARD_SHADOW_HOVER

_ACCENT = _LIGHT_ACCENT
_ACCENT_HOVER = _LIGHT_ACCENT_HOVER
_ACCENT_PRESSED = _LIGHT_ACCENT_PRESSED
_ACCENT_LIGHT = _LIGHT_ACCENT_LIGHT
_ACCENT_SOFT = _LIGHT_ACCENT_SOFT

_TEXT_PRIMARY = _LIGHT_TEXT_PRIMARY
_TEXT_SECONDARY = _LIGHT_TEXT_SECONDARY
_TEXT_TERTIARY = _LIGHT_TEXT_TERTIARY
_TEXT_ON_DARK = _LIGHT_TEXT_ON_DARK
_TEXT_ON_DARK_ACTIVE = _LIGHT_TEXT_ON_DARK_ACTIVE

_INPUT_BG = _LIGHT_INPUT_BG
_INPUT_BORDER = _LIGHT_INPUT_BORDER
_INPUT_FOCUS = _LIGHT_INPUT_FOCUS

_SEGMENTED_BG = _LIGHT_SEGMENTED_BG
_SEGMENTED_ACTIVE_BG = _LIGHT_SEGMENTED_ACTIVE_BG
_SEGMENTED_ACTIVE_SHADOW = _LIGHT_SEGMENTED_ACTIVE_SHADOW

_SCROLLBAR_THUMB = _LIGHT_SCROLLBAR_THUMB
_SCROLLBAR_THUMB_HOVER = _LIGHT_SCROLLBAR_THUMB_HOVER
_LOCATION_BG = _LIGHT_LOCATION_BG
_SKELETON_BG = _LIGHT_SKELETON_BG
_SKELETON_PULSE = _LIGHT_SKELETON_PULSE

_BADGE_PSD_BG = _LIGHT_BADGE_PSD_BG
_BADGE_PSD_FG = _LIGHT_BADGE_PSD_FG
_BADGE_IMAGE_BG = _LIGHT_BADGE_IMAGE_BG
_BADGE_IMAGE_FG = _LIGHT_BADGE_IMAGE_FG
_BADGE_WORKORDER_BG = _LIGHT_BADGE_WORKORDER_BG
_BADGE_WORKORDER_FG = _LIGHT_BADGE_WORKORDER_FG
_BADGE_PDF_BG = _LIGHT_BADGE_PDF_BG
_BADGE_PDF_FG = _LIGHT_BADGE_PDF_FG
_BADGE_OTHER_BG = _LIGHT_BADGE_OTHER_BG
_BADGE_OTHER_FG = _LIGHT_BADGE_OTHER_FG

_BORDER_LIGHT = _LIGHT_BORDER_LIGHT
_BORDER_SIDEBAR = _LIGHT_BORDER_SIDEBAR
_BORDER_NAV_CHECKED = _LIGHT_BORDER_NAV_CHECKED
_BORDER_INPUT = _LIGHT_BORDER_INPUT
_BORDER_CARD = _LIGHT_BORDER_CARD
_BORDER_CARD_HOVER = _LIGHT_BORDER_CARD_HOVER

_NAV_ACTIVE_ICON = _LIGHT_NAV_ACTIVE_ICON
_NAV_CHECKED_BG = _LIGHT_NAV_CHECKED_BG
_NAV_CHECKED_HOVER_BG = _LIGHT_NAV_CHECKED_HOVER_BG

_AMBER = _LIGHT_AMBER
_DANGER = _LIGHT_DANGER
_SUCCESS = _LIGHT_SUCCESS
_WARNING = _LIGHT_WARNING

_SHADOW_LIGHT = QColor(15, 23, 42, 12)
_SHADOW_HOVER = QColor(15, 23, 42, 22)
_SHADOW_SIDEBAR = QColor(15, 23, 42, 14)

_THEME_TABLE = {
    "_BG": (_LIGHT_BG, _DARK_BG),
    "_SURFACE": (_LIGHT_SURFACE, _DARK_SURFACE),
    "_SURFACE_TOP": (_LIGHT_SURFACE_TOP, _DARK_SURFACE_TOP),
    "_SURFACE_BOTTOM": (_LIGHT_SURFACE_BOTTOM, _DARK_SURFACE_BOTTOM),
    "_SURFACE_2": (_LIGHT_SURFACE_2, _DARK_SURFACE_2),
    "_SURFACE_3": (_LIGHT_SURFACE_3, _DARK_SURFACE_3),
    "_BORDER": (_LIGHT_BORDER, _DARK_BORDER),
    "_BORDER_STRONG": (_LIGHT_BORDER_STRONG, _DARK_BORDER_STRONG),
    "_SIDEBAR_BG": (_LIGHT_SIDEBAR_BG, _DARK_SIDEBAR_BG),
    "_SIDEBAR_TEXT": (_LIGHT_SIDEBAR_TEXT, _DARK_SIDEBAR_TEXT),
    "_SIDEBAR_TEXT_ACTIVE": (_LIGHT_SIDEBAR_TEXT_ACTIVE, _DARK_SIDEBAR_TEXT_ACTIVE),
    "_SIDEBAR_HOVER": (_LIGHT_SIDEBAR_HOVER, _DARK_SIDEBAR_HOVER),
    "_SIDEBAR_ACTIVE_BG": (_LIGHT_SIDEBAR_ACTIVE_BG, _DARK_SIDEBAR_ACTIVE_BG),
    "_CARD_BG": (_LIGHT_CARD_BG, _DARK_CARD_BG),
    "_CARD_BORDER": (_LIGHT_CARD_BORDER, _DARK_CARD_BORDER),
    "_CARD_SHADOW": (_LIGHT_CARD_SHADOW, _DARK_CARD_SHADOW),
    "_CARD_SHADOW_HOVER": (_LIGHT_CARD_SHADOW_HOVER, _DARK_CARD_SHADOW_HOVER),
    "_ACCENT": (_LIGHT_ACCENT, _DARK_ACCENT),
    "_ACCENT_HOVER": (_LIGHT_ACCENT_HOVER, _DARK_ACCENT_HOVER),
    "_ACCENT_PRESSED": (_LIGHT_ACCENT_PRESSED, _DARK_ACCENT_PRESSED),
    "_ACCENT_LIGHT": (_LIGHT_ACCENT_LIGHT, _DARK_ACCENT_LIGHT),
    "_ACCENT_SOFT": (_LIGHT_ACCENT_SOFT, _DARK_ACCENT_SOFT),
    "_TEXT_PRIMARY": (_LIGHT_TEXT_PRIMARY, _DARK_TEXT_PRIMARY),
    "_TEXT_SECONDARY": (_LIGHT_TEXT_SECONDARY, _DARK_TEXT_SECONDARY),
    "_TEXT_TERTIARY": (_LIGHT_TEXT_TERTIARY, _DARK_TEXT_TERTIARY),
    "_TEXT_ON_DARK": (_LIGHT_TEXT_ON_DARK, _DARK_TEXT_ON_DARK),
    "_TEXT_ON_DARK_ACTIVE": (_LIGHT_TEXT_ON_DARK_ACTIVE, _DARK_TEXT_ON_DARK_ACTIVE),
    "_INPUT_BG": (_LIGHT_INPUT_BG, _DARK_INPUT_BG),
    "_INPUT_BORDER": (_LIGHT_INPUT_BORDER, _DARK_INPUT_BORDER),
    "_INPUT_FOCUS": (_LIGHT_INPUT_FOCUS, _DARK_INPUT_FOCUS),
    "_SEGMENTED_BG": (_LIGHT_SEGMENTED_BG, _DARK_SEGMENTED_BG),
    "_SEGMENTED_ACTIVE_BG": (_LIGHT_SEGMENTED_ACTIVE_BG, _DARK_SEGMENTED_ACTIVE_BG),
    "_SEGMENTED_ACTIVE_SHADOW": (_LIGHT_SEGMENTED_ACTIVE_SHADOW, _DARK_SEGMENTED_ACTIVE_SHADOW),
    "_SCROLLBAR_THUMB": (_LIGHT_SCROLLBAR_THUMB, _DARK_SCROLLBAR_THUMB),
    "_SCROLLBAR_THUMB_HOVER": (_LIGHT_SCROLLBAR_THUMB_HOVER, _DARK_SCROLLBAR_THUMB_HOVER),
    "_LOCATION_BG": (_LIGHT_LOCATION_BG, _DARK_LOCATION_BG),
    "_SKELETON_BG": (_LIGHT_SKELETON_BG, _DARK_SKELETON_BG),
    "_SKELETON_PULSE": (_LIGHT_SKELETON_PULSE, _DARK_SKELETON_PULSE),
    "_BADGE_PSD_BG": (_LIGHT_BADGE_PSD_BG, _DARK_BADGE_PSD_BG),
    "_BADGE_PSD_FG": (_LIGHT_BADGE_PSD_FG, _DARK_BADGE_PSD_FG),
    "_BADGE_IMAGE_BG": (_LIGHT_BADGE_IMAGE_BG, _DARK_BADGE_IMAGE_BG),
    "_BADGE_IMAGE_FG": (_LIGHT_BADGE_IMAGE_FG, _DARK_BADGE_IMAGE_FG),
    "_BADGE_WORKORDER_BG": (_LIGHT_BADGE_WORKORDER_BG, _DARK_BADGE_WORKORDER_BG),
    "_BADGE_WORKORDER_FG": (_LIGHT_BADGE_WORKORDER_FG, _DARK_BADGE_WORKORDER_FG),
    "_BADGE_PDF_BG": (_LIGHT_BADGE_PDF_BG, _DARK_BADGE_PDF_BG),
    "_BADGE_PDF_FG": (_LIGHT_BADGE_PDF_FG, _DARK_BADGE_PDF_FG),
    "_BADGE_OTHER_BG": (_LIGHT_BADGE_OTHER_BG, _DARK_BADGE_OTHER_BG),
    "_BADGE_OTHER_FG": (_LIGHT_BADGE_OTHER_FG, _DARK_BADGE_OTHER_FG),
    "_BORDER_LIGHT": (_LIGHT_BORDER_LIGHT, _DARK_BORDER_LIGHT),
    "_BORDER_SIDEBAR": (_LIGHT_BORDER_SIDEBAR, _DARK_BORDER_SIDEBAR),
    "_BORDER_NAV_CHECKED": (_LIGHT_BORDER_NAV_CHECKED, _DARK_BORDER_NAV_CHECKED),
    "_BORDER_INPUT": (_LIGHT_BORDER_INPUT, _DARK_BORDER_INPUT),
    "_BORDER_CARD": (_LIGHT_BORDER_CARD, _DARK_BORDER_CARD),
    "_BORDER_CARD_HOVER": (_LIGHT_BORDER_CARD_HOVER, _DARK_BORDER_CARD_HOVER),
    "_NAV_ACTIVE_ICON": (_LIGHT_NAV_ACTIVE_ICON, _DARK_NAV_ACTIVE_ICON),
    "_AMBER": (_LIGHT_AMBER, _DARK_AMBER),
    "_NAV_CHECKED_BG": (_LIGHT_NAV_CHECKED_BG, _DARK_NAV_CHECKED_BG),
    "_NAV_CHECKED_HOVER_BG": (_LIGHT_NAV_CHECKED_HOVER_BG, _DARK_NAV_CHECKED_HOVER_BG),
    "_DANGER": (_LIGHT_DANGER, _DARK_DANGER),
    "_SUCCESS": (_LIGHT_SUCCESS, _DARK_SUCCESS),
    "_WARNING": (_LIGHT_WARNING, _DARK_WARNING),
}

_COLOR_NAMES = list(_THEME_TABLE)

# 柔和语义徽章色板（轻盈高对比，不再使用刺眼实心色块）
_PRIORITY_PALETTE = {
    "high":   (("#FEF2F2", "#B91C1C"), ("rgba(239,68,68,0.18)", "#FCA5A5")),
    "medium": (("#EEF2FF", "#4338CA"), ("rgba(99,102,241,0.20)", "#A5B4FC")),
    "low":    (("#F1F5F9", "#475569"), ("rgba(148,163,184,0.16)", "#CBD5E1")),
}

_CLEANER_BADGE_PALETTE = {
    "win_illegal":  (("#FEF2F2", "#B91C1C"), ("rgba(239,68,68,0.18)", "#FCA5A5")),
    "zero_width":   (("#EEF2FF", "#4338CA"), ("rgba(99,102,241,0.20)", "#A5B4FC")),
    "control":      (("#FFFBEB", "#B45309"), ("rgba(245,158,11,0.18)", "#FCD34D")),
    "variation":    (("#EFF6FF", "#1D4ED8"), ("rgba(59,130,246,0.20)", "#93C5FD")),
    "trim":         (("#ECFDF5", "#047857"), ("rgba(16,185,129,0.18)", "#6EE7B7")),
    "fullwidth":    (("#F5F3FF", "#6D28D9"), ("rgba(139,92,246,0.20)", "#C4B5FD")),
    "ooxml_escape": (("#FFFBEB", "#B45309"), ("rgba(245,158,11,0.18)", "#FCD34D")),
    "emoji":        (("#FDF2F8", "#BE185D"), ("rgba(236,72,153,0.20)", "#F9A8D4")),
    "dingbat":      (("#FDF2F8", "#BE185D"), ("rgba(236,72,153,0.20)", "#F9A8D4")),
}


def priority_badge_colors(priority: str) -> tuple[str, str]:
    light_pair, dark_pair = _PRIORITY_PALETTE.get(priority, _PRIORITY_PALETTE["medium"])
    return dark_pair if CURRENT_THEME == "dark" else light_pair


def cleaner_badge_colors(rule_id: str) -> tuple[str, str]:
    default_pair = (("#F1F5F9", "#475569"), ("rgba(148,163,184,0.16)", "#CBD5E1"))
    light_pair, dark_pair = _CLEANER_BADGE_PALETTE.get(rule_id, default_pair)
    return dark_pair if CURRENT_THEME == "dark" else light_pair


def duplicate_badge_colors() -> tuple[str, str]:
    if CURRENT_THEME == "dark":
        return "rgba(239,68,68,0.18)", "#FCA5A5"
    return "#FEF2F2", "#B91C1C"


def remind_badge_colors(active: bool = True) -> tuple[str, str]:
    if not active:
        return _SEGMENTED_BG, _TEXT_TERTIARY
    if CURRENT_THEME == "dark":
        return "rgba(99,102,241,0.20)", "#A5B4FC"
    return "#EEF2FF", "#4338CA"


def set_theme(theme: str) -> None:
    global CURRENT_THEME
    if theme not in ("light", "dark"):
        return
    column = 0 if theme == "light" else 1
    module_globals = globals()
    for name, values in _THEME_TABLE.items():
        module_globals[name] = values[column]

    global _SHADOW_LIGHT, _SHADOW_HOVER, _SHADOW_SIDEBAR
    if theme == "dark":
        _SHADOW_LIGHT = QColor(0, 0, 0, 120)
        _SHADOW_HOVER = QColor(0, 0, 0, 165)
        _SHADOW_SIDEBAR = QColor(0, 0, 0, 145)
    else:
        _SHADOW_LIGHT = QColor(15, 23, 42, 12)
        _SHADOW_HOVER = QColor(15, 23, 42, 22)
        _SHADOW_SIDEBAR = QColor(15, 23, 42, 14)

    CURRENT_THEME = theme
    _sync_imported_modules()


def _sync_imported_modules() -> None:
    import sys

    prefix = __package__ + "."
    palette = globals()
    for key, module in sys.modules.copy().items():
        if key.startswith(prefix) and key != __name__ and module is not None:
            namespace = vars(module)
            for name in namespace.keys() & _THEME_TABLE.keys():
                namespace[name] = palette[name]


def get_theme() -> str:
    return CURRENT_THEME


_BACKDROP_TINT = {
    "light": "rgba(242,244,248,0.84)",
    "dark": "rgba(12,14,18,0.82)",
}


def backdrop_tint() -> str:
    return _BACKDROP_TINT[CURRENT_THEME]


def apply_palette(app: QApplication) -> None:
    from PySide6.QtGui import QPalette

    palette = app.palette()
    palette.setColor(QPalette.ColorRole.PlaceholderText, to_qcolor(_TEXT_TERTIARY))
    palette.setColor(QPalette.ColorRole.WindowText, to_qcolor(_TEXT_PRIMARY))
    palette.setColor(QPalette.ColorRole.Text, to_qcolor(_TEXT_PRIMARY))
    palette.setColor(QPalette.ColorRole.Window, to_qcolor(_BG))
    palette.setColor(QPalette.ColorRole.Base, to_qcolor(_INPUT_BG))
    palette.setColor(QPalette.ColorRole.Highlight, to_qcolor(_ACCENT))
    app.setPalette(palette)


def surface_shadow(widget: QWidget, hover: bool = False) -> None:
    shadow = QGraphicsDropShadowEffect(widget)
    shadow.setBlurRadius(24 if hover else 16)
    shadow.setXOffset(0)
    shadow.setYOffset(4 if hover else 2)
    shadow.setColor(_SHADOW_HOVER if hover else _SHADOW_LIGHT)
    widget.setGraphicsEffect(shadow)


def animate_fade_in(widget: QWidget, duration: int = 150,
                    start_pos: tuple[int, int] | None = None,
                    parent=None) -> None:
    if start_pos is None:
        start_pos = (0, 4)

    prev_pos_anim = getattr(widget, "_pos_anim", None)
    if isinstance(prev_pos_anim, QPropertyAnimation):
        try:
            if prev_pos_anim.state() == QAbstractAnimation.State.Running:
                prev_pos_anim.stop()
                resting = getattr(widget, "_resting_pos", QPoint(0, 0))
                widget.move(resting)
        except RuntimeError:
            pass

    prev_fade_anim = getattr(widget, "_fade_anim", None)
    if isinstance(prev_fade_anim, QPropertyAnimation):
        try:
            if prev_fade_anim.state() == QAbstractAnimation.State.Running:
                prev_fade_anim.stop()
        except RuntimeError:
            pass

    resting_pos = QPoint(0, 0) if widget.parentWidget() is not None else widget.pos()
    widget._resting_pos = resting_pos

    opacity = QGraphicsOpacityEffect(widget)
    widget.setGraphicsEffect(opacity)
    anim_opacity = QPropertyAnimation(opacity, b"opacity", parent or widget)
    anim_opacity.setDuration(duration)
    anim_opacity.setStartValue(0.0)
    anim_opacity.setEndValue(1.0)
    anim_opacity.setEasingCurve(QEasingCurve.Type.OutCubic)

    anim_pos = QPropertyAnimation(widget, b"pos", parent or widget)
    anim_pos.setDuration(duration)
    anim_pos.setStartValue(QPoint(resting_pos.x() + start_pos[0],
                                  resting_pos.y() + start_pos[1]))
    anim_pos.setEndValue(resting_pos)
    anim_pos.setEasingCurve(QEasingCurve.Type.OutCubic)

    widget._fade_anim = anim_opacity
    widget._pos_anim = anim_pos

    def cleanup() -> None:
        try:
            widget.setGraphicsEffect(None)
            widget.move(resting_pos)
        except RuntimeError:
            pass

    anim_opacity.finished.connect(cleanup)
    anim_opacity.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)
    anim_pos.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)


FONT_STACK = ("'Inter', 'Segoe UI', 'Microsoft YaHei UI', 'Microsoft YaHei', "
              "'HarmonyOS Sans SC', 'Source Han Sans CN'")


def build_app_style(translucent: bool = False) -> str:
    """生成全局样式表（Studio Pro Precision 极简精工体系）。"""
    dark = CURRENT_THEME == "dark"
    ad = (_ARROW_DOWN_DARK if dark else _ARROW_DOWN).replace("\\", "/")
    au = (_ARROW_UP_DARK if dark else _ARROW_UP).replace("\\", "/")
    cl = (_CHEV_LEFT_DARK if dark else _CHEV_LEFT).replace("\\", "/")
    cr = (_CHEV_RIGHT_DARK if dark else _CHEV_RIGHT).replace("\\", "/")
    chk = _CHECK.replace("\\", "/")
    pill_checked_bg = _ACCENT
    pill_checked_fg = "#FFFFFF"
    seg_checked_bg = "#1E2330" if dark else "#FFFFFF"
    seg_checked_fg = "#A5B4FC" if dark else "#4F46E5"
    seg_checked_border = "rgba(129, 140, 248, 0.34)" if dark else "rgba(15, 23, 42, 0.08)"
    circle_bg = "#14171F" if dark else "#FFFFFF"
    circle_hover_bg = "#1E2330" if dark else "#F7F8FB"
    primary_grad = (
        "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #7577FF, stop:0.52 #5B54F1, stop:1 #4338CA)"
        if dark else
        "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #6366F1, stop:0.52 #4F46E5, stop:1 #3730A3)"
    )
    primary_hover_grad = (
        "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #8B93FF, stop:0.55 #6366F1, stop:1 #4F46E5)"
        if dark else
        "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #7275FA, stop:0.55 #5850EC, stop:1 #4338CA)"
    )
    primary_top_bevel = "rgba(255, 255, 255, 0.44)" if dark else "rgba(255, 255, 255, 0.48)"
    primary_bottom_bevel = "#312E81" if dark else "#2E2787"
    primary_border = "#818CF8" if dark else "#4338CA"
    sec_btn_grad = (
        "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(34, 41, 60, 0.95), stop:1 rgba(22, 27, 40, 0.95))"
        if dark else
        "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #FFFFFF, stop:1 #F3F6FC)"
    )
    sec_btn_hover_grad = (
        "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(45, 54, 78, 0.98), stop:1 rgba(29, 36, 54, 0.98))"
        if dark else
        "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #FFFFFF, stop:1 #EAF0FB)"
    )
    sec_btn_top = "rgba(255, 255, 255, 0.16)" if dark else "#FFFFFF"
    sec_btn_bottom = "rgba(0, 0, 0, 0.45)" if dark else "#C6D2E6"
    glass_card_bg = (
        "#151820"
        if dark else
        "#FFFFFF"
    )
    glass_card_top_bd = "rgba(255, 255, 255, 0.11)" if dark else "#E6EAF2"
    glass_card_bd = "rgba(255, 255, 255, 0.075)" if dark else "#E4E8F0"
    glass_card_bottom_bd = "rgba(0, 0, 0, 0.36)" if dark else "#D6DCE8"
    recessed_bg = "#101218" if dark else "#F5F7FA"
    table_hdr_bg = "rgba(255, 255, 255, 0.03)" if dark else "#F8F9FC"
    pill_soft_bg = "rgba(99, 102, 241, 0.18)" if dark else "#EEF2FF"
    pill_soft_fg = "#A5B4FC" if dark else "#4338CA"
    pill_soft_border = "rgba(129, 140, 248, 0.30)" if dark else "rgba(79, 70, 229, 0.20)"
    cmd_bg = "rgba(20, 24, 36, 0.85)" if dark else "rgba(255, 255, 255, 0.86)"
    cmd_border = "rgba(255, 255, 255, 0.11)" if dark else "#D6DFEC"
    cmd_hover_bg = "rgba(28, 34, 52, 0.95)" if dark else "#FFFFFF"
    cmd_hover_border = "rgba(129, 140, 248, 0.45)" if dark else "#A5B4FC"
    eyebrow_bg = "rgba(99, 102, 241, 0.16)" if dark else "rgba(79, 70, 229, 0.08)"
    eyebrow_fg = "#A5B4FC" if dark else "#4F46E5"
    eyebrow_border = "rgba(129, 140, 248, 0.28)" if dark else "rgba(79, 70, 229, 0.16)"
    tooltip_bg = "#1E2330" if dark else "#0F172A"
    tooltip_border = "rgba(255,255,255,0.14)" if dark else "#1E293B"
    radio_dot = (
        "qradialgradient(cx:0.5, cy:0.5, radius:0.45, fx:0.5, fy:0.5, "
        "stop:0 #FFFFFF, stop:0.48 #FFFFFF, stop:0.55 #6366F1, stop:1 #6366F1)"
        if dark else
        "qradialgradient(cx:0.5, cy:0.5, radius:0.45, fx:0.5, fy:0.5, "
        "stop:0 #FFFFFF, stop:0.48 #FFFFFF, stop:0.55 #4F46E5, stop:1 #4F46E5)"
    )

    return f"""
/* ══════════════════════════════════════════════════════════
   电商视觉工作台 · Studio Pro Precision 设计系统
   ══════════════════════════════════════════════════════════ */

QMainWindow {{
    background: transparent; color: {_TEXT_PRIMARY};
    font-family: {FONT_STACK};
    font-size: 13.5px; font-weight: 400;
}}
QDialog {{
    background: {_BG}; color: {_TEXT_PRIMARY};
    font-family: {FONT_STACK};
    font-size: 13.5px; font-weight: 400;
}}
QWidget#Root {{
    background: transparent; color: {_TEXT_PRIMARY};
    font-family: {FONT_STACK};
    font-size: 13.5px; font-weight: 400;
}}
QWidget {{
    background: transparent;
    color: {_TEXT_PRIMARY};
    font-family: {FONT_STACK};
    font-size: 13.5px; font-weight: 400;
}}
QLabel, QCheckBox, QRadioButton, QStackedWidget, QAbstractScrollArea {{
    background: transparent;
    border: 0;
}}
QWidget#PageScrollViewport {{ background: transparent; }}
QToolTip {{
    background: {tooltip_bg}; color: #F8FAFC;
    border: 1px solid {tooltip_border}; border-radius: 8px;
    padding: 6px 11px; font-size: 12px; font-weight: 500;
}}

/* ── 1. 顶部无边框标题栏与侧栏微组件 ── */
QFrame#TitleBar {{
    background: transparent;
    border: 0;
}}
QLabel#TitleBarText {{
    color: {_TEXT_TERTIARY};
    font-size: 12px;
    font-weight: 600;
    background: transparent;
    border: 0;
}}
QLabel#TitleBreadcrumb {{
    color: {_TEXT_SECONDARY};
    font-size: 12px;
    font-weight: 600;
    background: transparent;
    border: 0;
}}
QLabel#TitleBreadcrumbSep {{
    color: {_TEXT_TERTIARY};
    font-size: 12px;
    background: transparent;
    border: 0;
}}
QPushButton#CommandTrigger {{
    background: {cmd_bg};
    color: {_TEXT_TERTIARY};
    border: 1px solid {cmd_border};
    border-radius: 10px;
    padding: 0 12px;
    font-size: 12px;
    font-weight: 500;
    min-height: 26px;
    max-height: 28px;
    text-align: left;
}}
QPushButton#CommandTrigger:hover {{
    background: {cmd_hover_bg};
    color: {_TEXT_PRIMARY};
    border: 1px solid {cmd_hover_border};
}}
QFrame#ProfileCapsule {{
    background: {_SURFACE_2};
    border: 1px solid {_BORDER_LIGHT};
    border-radius: 12px;
}}
QLabel#BrandTitle {{
    color: {_TEXT_PRIMARY};
    font-size: 13.5px;
    font-weight: 700;
    letter-spacing: -0.01em;
    background: transparent;
    border: 0;
}}
QLabel#ProfileStatus {{
    color: {_SUCCESS};
    font-size: 11px;
    font-weight: 600;
    background: transparent;
    border: 0;
}}
QLabel#NavGroupLabel {{
    color: {_TEXT_TERTIARY};
    font-size: 10.5px;
    font-weight: 700;
    letter-spacing: 0.04em;
    padding: 10px 10px 3px 10px;
    background: transparent;
    border: 0;
}}
QFrame#DriveWidget {{
    background: {_SURFACE_2};
    border: 1px solid {_BORDER_LIGHT};
    border-radius: 12px;
}}
QLabel#DriveTitle {{
    color: {_TEXT_PRIMARY};
    font-size: 12px;
    font-weight: 600;
    background: transparent;
    border: 0;
}}
QLabel#DriveValue {{
    color: {_ACCENT};
    font-size: 11.5px;
    font-weight: 700;
    background: transparent;
    border: 0;
}}
QLabel#DriveHint {{
    color: {_TEXT_TERTIARY};
    font-size: 10.5px;
    background: transparent;
    border: 0;
}}
QLabel#SidebarVersion {{
    color: {_TEXT_TERTIARY};
    font-size: 10.5px;
    padding-top: 2px;
    background: transparent;
    border: 0;
}}

/* ── 2. 圆形工具按钮与键盘快捷键微标 (#Kbd) ── */
QPushButton#DockCircleBtn, QPushButton#HeaderCircleBtn {{
    background: {circle_bg};
    border: 1px solid {_BORDER};
    border-radius: 16px;
    padding: 0;
    min-width: 32px; max-width: 32px;
    min-height: 32px; max-height: 32px;
}}
QPushButton#DockCircleBtn:hover, QPushButton#HeaderCircleBtn:hover {{
    background: {circle_hover_bg};
    border-color: {_BORDER_STRONG};
}}
QPushButton#DockCircleBtn:checked, QPushButton#HeaderCircleBtn:checked {{
    background: {pill_checked_bg};
    border: 1px solid {pill_checked_bg};
}}
QPushButton#CardCircleBtn {{
    background: {circle_bg};
    border: 1px solid {_BORDER};
    border-radius: 10px;
    padding: 0;
    min-width: 30px; max-width: 30px;
    min-height: 30px; max-height: 30px;
}}
QPushButton#CardCircleBtn:hover {{
    background: {circle_hover_bg};
    border-color: {_ACCENT};
}}
QLabel#Kbd {{
    background: {_SURFACE_2};
    color: {_TEXT_TERTIARY};
    border: 1px solid {_BORDER};
    border-radius: 6px;
    padding: 2px 7px;
    font-size: 11px;
    font-weight: 600;
}}

/* ── 3. 页面与卡片排印体系 ── */
QLabel#PageTitle {{
    font-size: 22px; font-weight: 800; color: {_TEXT_PRIMARY};
    letter-spacing: -0.025em; background: transparent;
}}
QLabel#TitleTag {{
    color: {eyebrow_fg};
    background: {eyebrow_bg};
    border: 1px solid {eyebrow_border};
    border-radius: 7px;
    padding: 2px 8px;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 0.06em;
}}
QLabel#SectionTitle {{
    font-size: 15px; font-weight: 700; color: {_TEXT_PRIMARY};
    letter-spacing: -0.015em; background: transparent;
}}
QLabel#CardTitle {{
    font-size: 14px; font-weight: 700; color: {_TEXT_PRIMARY};
    letter-spacing: -0.01em; background: transparent; border: 0;
}}
QLabel#SubSectionTitle {{
    font-size: 13px; font-weight: 600; color: {_TEXT_PRIMARY};
    background: transparent; border: 0;
}}
QLabel#DropZoneTitle {{
    font-size: 14px; font-weight: 600; color: {_TEXT_PRIMARY};
    background: transparent; border: 0;
}}
QLabel#PageSubtitle {{
    font-size: 12.5px; font-weight: 400; color: {_TEXT_SECONDARY};
    background: transparent;
}}
QLabel#BodyLabel {{
    font-size: 13px; font-weight: 400; color: {_TEXT_SECONDARY};
    background: transparent; border: 0;
}}
QLabel#HintLabel {{
    font-size: 12px; font-weight: 400; color: {_TEXT_TERTIARY};
    background: transparent; border: 0;
}}
QLabel#Muted {{
    font-size: 12px; color: {_TEXT_TERTIARY}; font-weight: 400;
    background: transparent; border: 0;
}}
QLabel#Caption {{
    font-size: 12px; color: {_TEXT_SECONDARY}; font-weight: 500;
    background: transparent; border: 0;
}}
QLabel#StatValue {{
    font-size: 26px; font-weight: 700; color: {_TEXT_PRIMARY};
    background: transparent; border: 0; letter-spacing: -0.025em;
}}

/* ── 4. 按钮体系（10px 精工圆角 + 顶部微高光立体斜切边） ── */
QPushButton {{
    background: {sec_btn_grad};
    border: 1px solid {_BORDER};
    border-top: 1px solid {sec_btn_top};
    border-bottom: 1px solid {sec_btn_bottom};
    border-radius: {R_SM}px;
    padding: 6px 14px;
    color: {_TEXT_PRIMARY};
    font-size: 13px;
    font-weight: 500;
    min-height: 20px;
}}
QPushButton:hover {{
    background: {sec_btn_hover_grad};
    border: 1px solid {_BORDER_STRONG};
    color: {_TEXT_PRIMARY};
}}
QPushButton:pressed {{
    background: {_SURFACE_3};
    border: 1px solid {_BORDER_STRONG};
}}
QPushButton:disabled {{
    background: {_SURFACE_2};
    border: 1px solid {_BORDER_LIGHT};
    color: {_TEXT_TERTIARY};
}}
QPushButton#PrimaryButton {{
    background: {primary_grad};
    border: 1px solid {primary_border};
    border-top: 1px solid {primary_top_bevel};
    border-bottom: 1px solid {primary_bottom_bevel};
    color: #FFFFFF;
    border-radius: {R_SM}px;
    padding: 6px 16px;
    font-size: 13px;
    font-weight: 600;
}}
QPushButton#PrimaryButton:hover {{
    background: {primary_hover_grad};
    border: 1px solid {_ACCENT_HOVER};
    border-top: 1px solid rgba(255, 255, 255, 0.58);
}}
QPushButton#PrimaryButton:pressed {{
    background: {_ACCENT_PRESSED};
    border: 1px solid {_ACCENT_PRESSED};
}}
QPushButton#PrimaryButton:disabled {{
    background: {_SURFACE_3};
    border: 1px solid {_BORDER_LIGHT};
    color: {_TEXT_TERTIARY};
}}
QPushButton#GhostButton {{
    border: 1px solid transparent;
    background: transparent;
    color: {_TEXT_SECONDARY};
    font-size: 12.5px;
    font-weight: 600;
    padding: 4px 10px;
    border-radius: 8px;
    min-height: 20px;
}}
QPushButton#GhostButton:hover {{
    color: {_TEXT_PRIMARY};
    background: {_SIDEBAR_HOVER};
    border: 1px solid transparent;
}}
QPushButton#GhostAccentButton {{
    border: 1px solid {pill_soft_border};
    background: {pill_soft_bg};
    color: {pill_soft_fg};
    font-size: 12.5px;
    font-weight: 600;
    padding: 4px 12px;
    border-radius: 9px;
    min-height: 20px;
}}
QPushButton#GhostAccentButton:hover {{
    background: {pill_checked_bg};
    color: #FFFFFF;
    border: 1px solid {pill_checked_bg};
}}
QPushButton#CompactIconBtn {{
    background: {_CARD_BG};
    border: 1px solid {_BORDER};
    border-radius: 9px;
    padding: 0;
    color: {_TEXT_SECONDARY};
    font-size: 13px;
    font-weight: 700;
    min-height: 28px;
}}
QPushButton#CompactIconBtn:hover {{
    background: {_SURFACE_2};
    border-color: {_BORDER_STRONG};
    color: {_TEXT_PRIMARY};
}}
QPushButton#CompactIconBtn:disabled {{
    background: {_SURFACE_2};
    border-color: {_BORDER_LIGHT};
    color: {_TEXT_TERTIARY};
}}
QPushButton#DangerIconButton {{
    color: {_TEXT_TERTIARY};
    background: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    font-size: 15px;
    font-weight: 700;
    padding: 0;
    min-height: 24px;
}}
QPushButton#DangerIconButton:hover {{
    color: #FFFFFF;
    background: {_DANGER};
    border: 1px solid {_DANGER};
}}

/* ── 5. 输入框与选择器 ── */
QLineEdit, QTextEdit, QPlainTextEdit {{
    background: {_INPUT_BG};
    border: 1px solid {_INPUT_BORDER};
    border-radius: {R_SM}px;
    padding: 6px 12px;
    color: {_TEXT_PRIMARY};
    font-size: 13px;
    selection-background-color: {_ACCENT};
    selection-color: #FFFFFF;
}}
QPlainTextEdit#LogView {{
    background: {_SURFACE_2};
    border: 1px solid {_BORDER_LIGHT};
    border-radius: {R_MD}px;
    padding: 10px 14px;
    color: {_TEXT_SECONDARY};
    font-family: 'Cascadia Code', 'Consolas', 'Microsoft YaHei UI', monospace;
    font-size: 12px;
}}
QComboBox, QDateEdit {{
    background: {_INPUT_BG};
    border: 1px solid {_INPUT_BORDER};
    border-radius: {R_SM}px;
    padding: 5px 28px 5px 12px;
    min-height: 24px;
    color: {_TEXT_PRIMARY};
    font-size: 13px;
    selection-background-color: {_ACCENT};
    selection-color: #FFFFFF;
}}
QDateEdit {{
    min-width: 112px;
}}
QSpinBox, QTimeEdit {{
    background: {_INPUT_BG};
    border: 1px solid {_INPUT_BORDER};
    border-radius: {R_SM}px;
    padding: 5px 24px 5px 10px;
    min-height: 24px;
    min-width: 74px;
    color: {_TEXT_PRIMARY};
    font-size: 13px;
    selection-background-color: {_ACCENT};
    selection-color: #FFFFFF;
}}
QLineEdit:hover, QTextEdit:hover, QPlainTextEdit:hover,
QComboBox:hover, QDateEdit:hover, QTimeEdit:hover, QSpinBox:hover {{
    border-color: {_BORDER_STRONG};
}}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus,
QComboBox:focus, QDateEdit:focus, QTimeEdit:focus, QSpinBox:focus {{
    border-color: {_INPUT_FOCUS};
    background: {_INPUT_BG};
}}
QLineEdit:disabled, QTextEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QTimeEdit:disabled {{
    background: {_SURFACE_2};
    border-color: {_BORDER_LIGHT};
    color: {_TEXT_TERTIARY};
}}
QLineEdit#SearchField {{
    background: {_INPUT_BG};
    border: 1px solid {_INPUT_BORDER};
    border-radius: {R_SM}px;
    padding: 0 12px;
    font-size: 13px;
    color: {_TEXT_PRIMARY};
}}
QLineEdit#SearchField:focus {{ border-color: {_INPUT_FOCUS}; }}

QComboBox::drop-down, QDateEdit::drop-down, QTimeEdit::drop-down {{ border: 0; width: 24px; }}
QComboBox::down-arrow, QDateEdit::down-arrow {{ image: url({ad}); width: 10px; height: 6px; }}
QComboBox QAbstractItemView {{
    background: {_CARD_BG};
    border: 1px solid {_BORDER};
    border-radius: {R_MD}px;
    padding: 4px;
    outline: 0;
    font-size: 13px;
    selection-background-color: {_ACCENT_LIGHT};
    selection-color: {_TEXT_PRIMARY};
}}

QSpinBox::up-button, QTimeEdit::up-button {{ subcontrol-origin: border; subcontrol-position: top right; width: 20px; border: 0; background: transparent; }}
QSpinBox::down-button, QTimeEdit::down-button {{ subcontrol-origin: border; subcontrol-position: bottom right; width: 20px; border: 0; background: transparent; }}
QSpinBox::up-arrow, QTimeEdit::up-arrow {{ image: url({au}); width: 10px; height: 6px; }}
QSpinBox::down-arrow, QTimeEdit::down-arrow {{ image: url({ad}); width: 10px; height: 6px; }}

/* ── 6. 日历（柔和精工圆角与高对比导航栏） ── */
QCalendarWidget QWidget {{ background: {_CARD_BG}; color: {_TEXT_PRIMARY}; font-size: 13px; }}
QCalendarWidget QWidget#qt_calendar_navigationbar {{
    background: {_SURFACE_2};
    border: 1px solid {_BORDER_LIGHT};
    border-radius: 10px;
    padding: 3px 6px;
    margin-bottom: 6px;
}}
QCalendarWidget QToolButton {{
    background: transparent;
    border: 1px solid transparent;
    color: {_TEXT_PRIMARY};
    font-weight: 600;
    padding: 4px 10px;
    border-radius: 8px;
    font-size: 13px;
}}
QCalendarWidget QToolButton::menu-indicator {{
    image: none;
    width: 0px;
}}
QCalendarWidget QToolButton:hover {{ background: {_SIDEBAR_HOVER}; }}
QCalendarWidget QToolButton#qt_calendar_prevmonth {{ image: url({cl}); width: 9px; height: 14px; }}
QCalendarWidget QToolButton#qt_calendar_nextmonth {{ image: url({cr}); width: 9px; height: 14px; }}
QCalendarWidget QAbstractItemView {{
    background: {_CARD_BG};
    selection-background-color: {_ACCENT};
    selection-color: #FFFFFF;
    outline: 0;
}}
QCalendarWidget QAbstractItemView:item {{
    border-radius: 8px;
}}

/* ── 7. 分段控件（Linear / macOS 风格凹槽 + 浮起白块） ── */
QFrame#Segmented {{
    background: {_SEGMENTED_BG};
    border: 1px solid {_BORDER_LIGHT};
    border-radius: 11px;
}}
QPushButton#FilterButton, QPushButton#SegmentButton {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 4px 13px;
    min-height: 20px;
    color: {_TEXT_SECONDARY};
    font-size: 12.5px;
    font-weight: 500;
}}
QPushButton#FilterButton:hover, QPushButton#SegmentButton:hover {{
    color: {_TEXT_PRIMARY};
    background: {_SIDEBAR_HOVER};
    border: 1px solid transparent;
}}
QPushButton#FilterButton:checked, QPushButton#SegmentButton:checked {{
    background: {seg_checked_bg};
    border: 1px solid {seg_checked_border};
    color: {seg_checked_fg};
    font-weight: 700;
}}

/* ── 8. 产品库：系列树 / 密度滑块 / 检视面板 ── */
QLineEdit#RailSearch {{
    background: {_SURFACE_2};
    border: 1px solid {_BORDER};
    border-radius: {R_SM}px;
    padding: 0 10px;
    color: {_TEXT_PRIMARY};
    font-size: 12.5px;
}}
QLineEdit#RailSearch:focus {{ background: {_INPUT_BG}; border-color: {_INPUT_FOCUS}; }}

QCheckBox#AlphaCheck {{
    color: {_TEXT_SECONDARY}; font-size: 12.5px; font-weight: 500; spacing: 6px; padding: 0 4px;
}}
QCheckBox#AlphaCheck::indicator {{
    width: 15px; height: 15px; border: 1.5px solid {_BORDER_STRONG};
    border-radius: 4px; background: {_CARD_BG};
}}
QCheckBox#AlphaCheck::indicator:checked {{
    background: {pill_checked_bg}; border-color: {pill_checked_bg}; image: url("{chk}");
}}

QPushButton#RailSeg {{
    background: {_SURFACE_2};
    border: 1px solid {_BORDER_LIGHT};
    border-radius: 8px;
    color: {_TEXT_SECONDARY};
    font-size: 11.5px;
    font-weight: 600;
    padding: 0 10px;
}}
QPushButton#RailSeg:hover {{
    color: {_TEXT_PRIMARY};
    border-color: {_BORDER};
}}
QPushButton#RailSeg:checked {{
    background: {pill_soft_bg};
    border: 1px solid {pill_soft_border};
    color: {pill_soft_fg};
}}
QFrame#ProductRail {{
    background: {_CARD_BG}; border: 1px solid {_BORDER_LIGHT}; border-radius: {R_LG}px;
}}
QFrame#RailHead {{ background: transparent; border-bottom: 1px solid {_BORDER_LIGHT}; }}
QLabel#RailTitle {{ color: {_TEXT_PRIMARY}; font-size: 13.5px; font-weight: 700; background: transparent; }}
QLabel#RailTotalPill {{
    color: {pill_soft_fg};
    background: {pill_soft_bg};
    border: 1px solid {pill_soft_border};
    border-radius: 9px;
    padding: 1px 8px;
    font-size: 11px;
    font-weight: 700;
}}
QLabel#RailLegend {{ color: {_TEXT_SECONDARY}; font-size: 11px; font-weight: 500; background: transparent; }}
QScrollArea#RailScroll {{ background: transparent; border: 0; }}
QScrollArea#RailScroll > QWidget > QWidget {{ background: transparent; }}
QWidget#RailHolder {{ background: transparent; }}
QFrame#RailFoot {{
    background: {_SURFACE_2}; border-top: 1px solid {_BORDER_LIGHT};
    border-bottom-left-radius: {R_LG}px; border-bottom-right-radius: {R_LG}px;
}}
QLabel#RailGuard {{ color: {_TEXT_PRIMARY}; font-size: 11.5px; font-weight: 600; background: transparent; }}
QLabel#RailQualityPill {{
    color: {_BADGE_IMAGE_FG};
    background: {_BADGE_IMAGE_BG};
    border: 1px solid transparent;
    border-radius: 7px;
    padding: 1px 7px;
    font-size: 10.5px;
    font-weight: 700;
}}
QLabel#RailFootText, QLabel#RailFootHint {{ color: {_TEXT_TERTIARY}; font-size: 11px; background: transparent; }}
QComboBox#SourceCombo {{
    background: {_CARD_BG}; border: 1px solid {_BORDER}; border-radius: {R_SM}px;
    padding: 0 26px 0 10px; color: {_TEXT_PRIMARY}; font-size: 12.5px; font-weight: 600;
}}
QLabel#CountPill {{
    background: {pill_soft_bg};
    color: {pill_soft_fg};
    border: 1px solid {pill_soft_border};
    border-radius: 9px;
    padding: 2px 9px;
    font-size: 11.5px;
    font-weight: 700;
}}
QLabel#SegmentHint {{ color: {_TEXT_TERTIARY}; font-size: 11.5px; font-weight: 600; padding: 0 8px 0 6px; background: transparent; }}

QLabel#DensityLabel {{
    color: {_TEXT_SECONDARY}; font-size: 11.5px; font-weight: 600; background: transparent;
}}
QSlider#DensitySlider::groove:horizontal {{
    height: 4px; background: {_BORDER}; border-radius: 2px;
}}
QSlider#DensitySlider::sub-page:horizontal {{ background: {_ACCENT}; border-radius: 2px; }}
QSlider#DensitySlider::handle:horizontal {{
    background: {_CARD_BG}; border: 2px solid {_ACCENT}; width: 10px; height: 10px;
    margin: -4px 0; border-radius: 7px;
}}

QToolButton#InspectorToggle {{
    background: {_CARD_BG}; border: 1px solid {_BORDER}; border-radius: {R_SM}px;
    padding: 5px 7px;
}}
QToolButton#InspectorToggle:hover {{
    border-color: {_BORDER_STRONG};
    background: {_SURFACE_2};
}}
QToolButton#InspectorToggle:checked {{
    background: {pill_checked_bg}; border-color: {pill_checked_bg};
}}
QToolButton#InspectorClose {{ background: transparent; border: 0; padding: 3px; }}
QLabel#InspectorName {{ color: {_TEXT_PRIMARY}; font-size: 13px; font-weight: 700; background: transparent; }}
QFrame#SpecBox {{ background: {_SURFACE_2}; border: 1px solid {_BORDER_LIGHT}; border-radius: {R_MD}px; }}
QLabel#SpecKey {{ color: {_TEXT_SECONDARY}; font-size: 12px; background: transparent; }}
QLabel#SpecValue {{ color: {_TEXT_PRIMARY}; font-size: 12px; font-weight: 600; background: transparent; }}
QLabel#TagChip {{
    background: {_SURFACE_2}; color: {_TEXT_SECONDARY}; border: 1px solid {_BORDER_LIGHT};
    border-radius: 7px; padding: 2px 9px; font-size: 11px; font-weight: 600;
}}

/* ── 9. 半透极光玻璃 Bento 容器、立体高光边卡片与内嵌区 ── */
QFrame#BentoContainer {{
    background: {recessed_bg};
    border: 1px solid {glass_card_bd};
    border-radius: {R_XL}px;
}}
QFrame#Card, QFrame#GlassCard, QFrame#Surface, QFrame#ActionBar, QFrame#TableCard, QFrame#ProductRail {{
    background: {glass_card_bg};
    border: 1px solid {glass_card_bd};
    border-top: 1px solid {glass_card_top_bd};
    border-bottom: 1px solid {glass_card_bottom_bd};
    border-radius: {R_LG}px;
}}
QFrame#FilesBar {{
    background: {glass_card_bg}; border: 1px solid {glass_card_bd}; border-radius: {R_MD}px;
}}
QFrame#RecessedBox {{
    background: {recessed_bg}; border: 1px solid {_BORDER_LIGHT}; border-radius: {R_MD}px;
}}
QFrame#PreviewPanel {{
    background: {glass_card_bg}; border: 1px solid {glass_card_bd}; border-radius: {R_LG}px;
}}
QFrame#Divider {{ background: {_BORDER_LIGHT}; border: 0; max-height: 1px; min-height: 1px; }}
QFrame#EmptyState {{
    background: {_CARD_BG}; border: 1px solid {_BORDER_LIGHT}; border-radius: {R_LG}px;
}}
QFrame#EmptyStateBare {{
    background: transparent; border: 0;
}}
QFrame#EmptyStateVisual {{
    background: {pill_soft_bg}; border: 1px solid {pill_soft_border};
    border-radius: 18px;
}}
QLabel#EmptyStateIcon {{ background: transparent; border: 0; }}
QLabel#EmptyStateTitle {{
    color: {_TEXT_PRIMARY}; background: transparent; border: 0;
    font-size: 16px; font-weight: 700; letter-spacing: -0.01em;
}}
QLabel#EmptyStateDetail {{
    color: {_TEXT_SECONDARY}; background: transparent; border: 0;
    font-size: 13px;
}}
QLabel#StatusPill {{
    background: {pill_soft_bg};
    color: {pill_soft_fg};
    border: 1px solid {pill_soft_border};
    border-radius: 9px;
    padding: 2px 10px;
    font-size: 11.5px;
    font-weight: 600;
}}
QFrame#PathChip {{
    background: {_CARD_BG}; border: 1px solid {_BORDER_LIGHT};
    border-radius: {R_SM}px;
}}
QLabel#PathText {{
    color: {_TEXT_SECONDARY}; font-size: 12.5px; font-weight: 500; background: transparent;
}}

/* ── 10. 极简无边框表格与列表 ── */
QListWidget {{ background: transparent; border: 0; outline: 0; }}
QListWidget::item {{ border: 1px solid transparent; border-radius: {R_SM}px; margin: 1px 0; }}
QListWidget::item:hover {{ background: {_SIDEBAR_HOVER}; }}
QListWidget::item:selected {{ background: {_ACCENT_LIGHT}; color: {_TEXT_PRIMARY}; }}

QTableView, QTableWidget {{
    background: {_CARD_BG}; border: 1px solid {_BORDER_LIGHT};
    border-radius: {R_LG}px; gridline-color: transparent;
    selection-background-color: {_ACCENT_LIGHT}; selection-color: {_TEXT_PRIMARY};
    alternate-background-color: {_SURFACE_2}; outline: 0;
    font-size: 13px;
}}
QTableWidget::item {{
    padding: 3px 10px;
    border-bottom: 1px solid {_BORDER_LIGHT};
}}
QTableWidget#BorderlessTable {{
    background: transparent; border: 0;
    selection-background-color: {_ACCENT_LIGHT}; selection-color: {_TEXT_PRIMARY};
    alternate-background-color: transparent; outline: 0;
}}
QTableWidget#BorderlessTable::item {{
    padding: 3px 10px; border: 0;
    border-bottom: 1px solid {_BORDER_LIGHT};
}}
QHeaderView::section {{
    background: {table_hdr_bg}; color: {_TEXT_SECONDARY}; border: 0;
    border-bottom: 1px solid {_BORDER_LIGHT}; padding: 9px 10px;
    font-size: 11.5px; font-weight: 700;
}}
QTableWidget#BorderlessTable QHeaderView::section {{
    background: {table_hdr_bg}; color: {_TEXT_SECONDARY}; border: 0;
    border-bottom: 1px solid {_BORDER_LIGHT}; padding: 9px 10px;
    font-size: 11.5px; font-weight: 700;
}}
QTableWidget::item:hover, QTableWidget#BorderlessTable::item:hover {{
    background: {_SIDEBAR_HOVER};
}}

/* ── 11. 勾选框、单选框与页签 ── */
QCheckBox {{ spacing: 8px; background: transparent; font-size: 13px; color: {_TEXT_PRIMARY}; }}
QCheckBox::indicator {{
    width: 16px; height: 16px; border: 1.5px solid {_BORDER_STRONG};
    border-radius: 5px; background: {_CARD_BG};
}}
QCheckBox::indicator:hover {{ border-color: {_ACCENT}; }}
QCheckBox::indicator:checked {{
    background: {pill_checked_bg}; border-color: {pill_checked_bg}; image: url({chk});
}}

QRadioButton {{ spacing: 8px; background: transparent; font-size: 13px; color: {_TEXT_PRIMARY}; }}
QRadioButton::indicator {{
    width: 15px; height: 15px; border: 1.5px solid {_BORDER_STRONG};
    border-radius: 8px; background: {_CARD_BG};
}}
QRadioButton::indicator:hover {{ border-color: {_ACCENT}; }}
QRadioButton::indicator:checked {{
    border: 1.5px solid {pill_checked_bg};
    background: {radio_dot};
}}

QTabWidget::pane {{ border: 0; background: transparent; margin-top: 10px; }}
QTabBar {{ qproperty-drawBase: 0; background: transparent; }}
QTabBar::tab {{
    background: {_SURFACE_2};
    color: {_TEXT_SECONDARY};
    padding: 6px 18px;
    min-height: 22px;
    margin-right: 8px;
    border: 1px solid {_BORDER_LIGHT};
    border-radius: {R_SM}px;
    font-size: 13px;
    font-weight: 600;
}}
QTabBar::tab:hover {{
    color: {_TEXT_PRIMARY};
    background: {_CARD_BG};
    border: 1px solid {_BORDER};
}}
QTabBar::tab:selected {{
    background: {pill_checked_bg};
    color: {pill_checked_fg};
    border: 1px solid {pill_checked_bg};
    font-weight: 700;
}}

/* ── 12. 滚动条、进度条与上下文菜单 ── */
QScrollBar:vertical {{ background: transparent; width: 7px; margin: 2px; }}
QScrollBar::handle:vertical {{
    background: {_SCROLLBAR_THUMB}; border-radius: 3.5px; min-height: 32px;
}}
QScrollBar::handle:vertical:hover {{ background: {_SCROLLBAR_THUMB_HOVER}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 7px; margin: 2px; }}
QScrollBar::handle:horizontal {{
    background: {_SCROLLBAR_THUMB}; border-radius: 3.5px; min-width: 32px;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QScrollArea {{ border: 0; background: transparent; }}
QSplitter::handle {{ background: transparent; width: 6px; }}
QProgressBar {{
    border: 1px solid transparent; background: {_SURFACE_3}; border-radius: 3px;
    height: 5px; max-height: 5px;
}}
QProgressBar::chunk {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {_ACCENT}, stop:1 #3B82F6);
    border: 1px solid transparent; border-radius: 3px;
}}
QMenu {{
    background: {_CARD_BG}; border: 1px solid {_BORDER};
    border-radius: {R_MD}px; padding: 5px; font-size: 13px;
}}
QMenu::item {{ border-radius: 8px; padding: 7px 14px; color: {_TEXT_PRIMARY}; }}
QMenu::item:selected {{ background: {_ACCENT_LIGHT}; color: {_TEXT_PRIMARY}; font-weight: 600; }}
QMenu::separator {{ height: 1px; background: {_BORDER_LIGHT}; margin: 4px 8px; }}

/* ── 13. 消息框与自定义对话框（必须置底避免被 QWidget 透明底覆盖） ── */
QMessageBox, QInputDialog, QProgressDialog {{
    background: {_BG}; color: {_TEXT_PRIMARY};
    font-family: {FONT_STACK}; font-size: 13.5px;
}}
QMessageBox QLabel, QInputDialog QLabel, QProgressDialog QLabel {{
    background: transparent; color: {_TEXT_PRIMARY};
}}
QDialog#AppDialog {{
    background: {_BG}; color: {_TEXT_PRIMARY};
}}
QDialog#AppDialog QLabel {{
    background: transparent; color: {_TEXT_PRIMARY};
}}
"""


APP_STYLE = build_app_style(False)
