from __future__ import annotations

import ctypes
import ctypes.wintypes
import os
import time
from datetime import date, datetime
from pathlib import Path

from PySide6.QtCore import (
    QEasingCurve, QObject, QPoint, QPointF, QPropertyAnimation, QRectF, QRunnable,
    QSize, QThreadPool, Qt, QTimer, QVariantAnimation, Signal,
)
from PySide6.QtGui import (
    QColor, QCursor, QFont, QIcon, QKeySequence, QLinearGradient, QPainter, QPainterPath,
    QPen, QPixmap, QRadialGradient, QShortcut,
)
from PySide6.QtWidgets import (
    QApplication, QFrame, QGraphicsDropShadowEffect, QGraphicsOpacityEffect,
    QHBoxLayout, QLabel, QMainWindow, QMessageBox, QProgressBar, QPushButton,
    QStackedWidget, QSystemTrayIcon, QVBoxLayout, QWidget,
)

from ..config import APP_VERSION
from ..perf import lightweight_mode
from ..repository import Repository
from .home_view import HomePage
from .icons import icon as painted_icon
from .splash import StartupSplash
from .studio_kit import (
    CommandPaletteDialog, CommandTriggerBar, NavBeamButton, SegmentedThemeSwitch,
    StorageGaugeCard, StudioCanvasRoot, draw_top_specular,
)
from .styles import (
    apply_palette, build_app_style, get_theme, set_theme,
)

# 统一左侧导航定义（索引 0..10 与 pages 严格一一对应，全局只在左侧栏出现一次）
NAV_ITEMS = (
    ("home", "工作台"),
    ("library", "素材库"),
    ("bottle", "产品库"),
    ("archive", "智能归档"),
    ("task", "任务排期"),
    ("calendar", "日程"),
    ("chart", "数据周报"),
    ("cleaner", "工单清洗"),
    ("layers", "PSD 切组"),
    ("text", "PSD 换字"),
    ("group", "工单建组"),
    ("newdoc", "PS 建文件"),
    ("sliders", "设置"),
)

NAV_GROUP_HEADERS: dict[int, str] = {
    0: "核心资产",
    4: "排期与复盘",
    7: "批处理工具",
    12: "系统",
}

_RES = Path(__file__).resolve().parent / "resources"
_LOGO_PATH = (_RES / "logo.png").as_posix()


class _StratusLogoBadge(QWidget):
    """左侧栏顶部 36×36 立体光圈棱镜标志（多层极光渐变 + 顶部高光棱边 + 星芒焦点）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(36, 36)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = QRectF(1.0, 1.0, 34.0, 34.0)
        grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
        grad.setColorAt(0.0, QColor("#6366F1"))
        grad.setColorAt(0.50, QColor("#4F46E5"))
        grad.setColorAt(1.0, QColor("#06B6D4"))
        p.setPen(QPen(QColor(255, 255, 255, 135), 1.1))
        p.setBrush(grad)
        p.drawRoundedRect(rect, 11.0, 11.0)
        draw_top_specular(p, rect, 11.0, True)

        cx, cy = 18.0, 18.0
        p.setPen(QPen(QColor(255, 255, 255, 95), 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(cx, cy), 10.5, 10.5)

        pen = QPen(QColor("#FFFFFF"), 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawArc(QRectF(cx - 7.2, cy - 7.2, 14.4, 14.4), 38 * 16, 284 * 16)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QPointF(cx, cy), 2.5, 2.5)
        p.setBrush(QColor("#67E8F9"))
        p.drawEllipse(QPointF(cx + 5.8, cy - 4.8), 1.8, 1.8)
        p.end()


class _StudioSidebarDock(QFrame):
    """悬浮磨砂极光侧栏容器：带环境微光晕 + 物理缓动滑移激活胶囊与霓虹边光束。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self._pill_y: float = -1.0
        self._pill_h: float = 34.0
        self._target_btn: QWidget | None = None
        self._slide_anim = QVariantAnimation(self)
        self._slide_anim.setDuration(210)
        self._slide_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._slide_anim.valueChanged.connect(self._on_pill_tick)

    def _on_pill_tick(self, val) -> None:
        self._pill_y = float(val)
        self.update()

    def move_pill_to(self, btn: QWidget, *, animate: bool = True) -> None:
        self._target_btn = btn
        target_y = float(btn.y())
        self._pill_h = float(btn.height() or 34.0)
        if target_y <= 0.0:
            # 布局尚未首次落位时延迟同步真实坐标
            QTimer.singleShot(0, self.sync_pill_geometry)
            return
        self._slide_anim.stop()
        if not animate or self._pill_y < 0.0 or not self.isVisible() or os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            self._pill_y = target_y
            self.update()
            return
        self._slide_anim.setStartValue(self._pill_y)
        self._slide_anim.setEndValue(target_y)
        self._slide_anim.start()

    def sync_pill_geometry(self) -> None:
        if self._target_btn is not None and self._slide_anim.state() != QVariantAnimation.State.Running:
            ty = float(self._target_btn.y())
            if ty > 0.0:
                self._pill_y = ty
                self._pill_h = float(self._target_btn.height() or 34.0)
                self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.sync_pill_geometry()

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self.sync_pill_geometry)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        dark = get_theme() == "dark"
        w, h = float(self.width()), float(self.height())
        rect = QRectF(0.5, 0.5, w - 1.0, h - 1.0)

        bg = QColor("#13161D") if dark else QColor("#FFFFFF")
        bd = QColor(255, 255, 255, 20) if dark else QColor("#E4E8F0")
        p.setPen(QPen(bd, 1.0))
        p.setBrush(bg)
        p.drawRoundedRect(rect, 18.0, 18.0)
        draw_top_specular(p, rect, 18.0, dark)

        # 绘制丝滑游走的选中胶囊与左侧单色指示竖条（当动画进行中时作为叠加滑动层）
        if self._slide_anim.state() == QVariantAnimation.State.Running and self._pill_y > 0.0 and self._target_btn is not None:
            bx = float(self._target_btn.x()) + 1.0
            bw = float(self._target_btn.width()) - 2.0
            pr = QRectF(bx, self._pill_y + 1.0, bw, self._pill_h - 2.0)
            if dark:
                p_bg = QColor(255, 255, 255, 18)
                p_bd = QColor(255, 255, 255, 30)
            else:
                p_bg = QColor(79, 70, 229, 20)
                p_bd = QColor(79, 70, 229, 46)
            p.setPen(QPen(p_bd, 1.0))
            p.setBrush(p_bg)
            p.drawRoundedRect(pr, 10.0, 10.0)

            beam = QRectF(bx + 3.0, self._pill_y + 8.5, 3.0, self._pill_h - 17.0)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#818CF8" if dark else "#4F46E5"))
            p.drawRoundedRect(beam, 1.5, 1.5)
        p.end()


class _StudioBrandCapsule(QFrame):
    """侧栏顶部高精品牌胶囊（微光泽渐变底 + 顶部 1px 镜面高光线）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ProfileCapsule")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

    def paintEvent(self, event):
        from .styles import _BORDER_LIGHT, get_theme
        from .icons import to_qcolor

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        dark = get_theme() == "dark"
        w, h = float(self.width()), float(self.height())
        rect = QRectF(0.5, 0.5, w - 1.0, h - 1.0)

        grad = QLinearGradient(0.0, 0.0, w, h)
        if dark:
            grad.setColorAt(0.0, QColor("#181B24"))
            grad.setColorAt(1.0, QColor("#14171F"))
            bd = QColor(255, 255, 255, 22)
        else:
            grad.setColorAt(0.0, QColor("#FAFBFD"))
            grad.setColorAt(1.0, QColor("#F3F5F9"))
            bd = to_qcolor(_BORDER_LIGHT)
        p.setPen(QPen(bd, 1.0))
        p.setBrush(grad)
        p.drawRoundedRect(rect, 12.0, 12.0)
        draw_top_specular(p, rect, 12.0, dark)
        p.end()


class _TitleBarFrame(QFrame):
    """顶栏容器：底部绘制一条两端渐隐的 1px 建筑感分界微光丝线。"""

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        dark = get_theme() == "dark"
        w, h = float(self.width()), float(self.height())
        line = QLinearGradient(16.0, 0.0, w - 16.0, 0.0)
        c = QColor(255, 255, 255, 18) if dark else QColor(15, 23, 42, 16)
        c0 = QColor(c.red(), c.green(), c.blue(), 0)
        line.setColorAt(0.0, c0)
        line.setColorAt(0.12, c)
        line.setColorAt(0.88, c)
        line.setColorAt(1.0, c0)
        p.setPen(QPen(line, 1.0))
        p.drawLine(QPointF(16.0, h - 0.5), QPointF(w - 16.0, h - 0.5))
        p.end()


class _SpatialTransitionStage(QWidget):
    """120Hz 零 QGraphicsEffect 空间位移叠化引擎：根据导航方向呈现双向丝滑推入与渐隐动效。"""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self._t = 1.0
        self._dir = 1
        self._pm_old: QPixmap | None = None
        self._pm_new: QPixmap | None = None
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(175)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_tick)
        self._anim.finished.connect(self._on_done)
        self.hide()

    def _on_tick(self, value) -> None:
        self._t = float(value)
        self.update()

    def _on_done(self) -> None:
        self._pm_old = None
        self._pm_new = None
        self.hide()

    def transition(self, pm_old: QPixmap, pm_new: QPixmap, direction: int) -> None:
        parent = self.parentWidget()
        if parent is None or not parent.isVisible():
            return
        if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            return
        self._anim.stop()
        self._pm_old = pm_old
        self._pm_new = pm_new
        self._dir = 1 if direction >= 0 else -1
        self._t = 0.0
        self.setGeometry(parent.rect())
        self.raise_()
        self.show()
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.start()

    def paintEvent(self, event):
        if self._pm_new is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        dark = get_theme() == "dark"
        w, h = self.width(), self.height()

        # 先铺纯净中性底色遮住底层已就位的静态目标页，避免双影叠印
        bg = QColor("#0C0E12") if dark else QColor("#F4F5F8")
        p.fillRect(0, 0, w, h, bg)

        t = self._t
        if self._pm_old is not None and not self._pm_old.isNull() and t < 0.85:
            p.save()
            p.setOpacity(max(0.0, (1.0 - t / 0.85) * 0.72))
            dy_old = int(round(-16.0 * self._dir * t))
            p.drawPixmap(0, dy_old, self._pm_old)
            p.restore()

        if not self._pm_new.isNull():
            p.save()
            p.setOpacity(min(1.0, 0.20 + 0.80 * t))
            dy_new = int(round(20.0 * self._dir * (1.0 - t)))
            p.drawPixmap(0, dy_new, self._pm_new)
            p.restore()
        p.end()


class _DriveProbeSignals(QObject):
    done = Signal(str, object)


class _DriveProbeWorker(QRunnable):
    """后台探测磁盘容量，避免机械盘/外接盘唤醒时阻塞切页主线程。"""

    def __init__(self, root_dir: str | None):
        super().__init__()
        self.root_dir = root_dir
        self.signals = _DriveProbeSignals()

    def run(self):
        import shutil

        target = Path(self.root_dir) if self.root_dir else Path.home()
        used_pct = None
        label = "设计盘"
        try:
            anchor = target.anchor or "C:\\"
            total, _used, free = shutil.disk_usage(anchor)
            if total:
                used_pct = (total - free) / total * 100.0
                drive_letter = anchor.rstrip("\\/") or "C:"
                label = f"设计盘 ({drive_letter})"
        except Exception:
            used_pct = None
        try:
            self.signals.done.emit(label, used_pct)
        except RuntimeError:
            pass


class _WarmupWorker(QRunnable):
    """主窗口显示后空闲预热重型依赖模块（纯内存导入，绝不读写磁盘或扫描目录）。"""

    def run(self):
        for mod_name in ("openpyxl", "PIL.Image"):
            try:
                __import__(mod_name)
            except Exception:
                pass


class _GlobalToast(QLabel):
    """主窗口级底部轻提示（供各页面调用 window().show_toast(...)）。"""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("GlobalToast")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFixedHeight(36)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._effect = QGraphicsOpacityEffect(self)
        self._effect.setOpacity(1.0)
        self.setGraphicsEffect(self._effect)
        self._fade = QPropertyAnimation(self._effect, b"opacity", self)
        self._fade.setDuration(240)
        self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade.finished.connect(self._on_fade_done)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._fade_out)
        self.hide()

    def restyle(self):
        dark = get_theme() == "dark"
        bg = "#1E2330" if dark else "#0F172A"
        bd = "rgba(255,255,255,0.14)" if dark else "#1E293B"
        self.setStyleSheet(
            f"QLabel#GlobalToast {{ background: {bg}; color: #F8FAFC;"
            f" border: 1px solid {bd}; border-radius: 12px;"
            " padding: 0 20px; font-size: 13px; font-weight: 600; }"
        )

    def pop(self, text: str):
        self.setText(text)
        self._fade.stop()
        self._effect.setOpacity(1.0)
        self.restyle()
        width = max(200, self.fontMetrics().horizontalAdvance(text) + 48)
        self.setFixedWidth(min(width, max(240, self.parentWidget().width() - 80)))
        self.reposition()
        self.show()
        self.raise_()
        self._timer.start(2400)

    def reposition(self):
        parent = self.parentWidget()
        if parent is None:
            return
        x = (parent.width() - self.width()) // 2
        y = parent.height() - self.height() - 28
        self.move(max(16, x), max(16, y))

    def _fade_out(self):
        self._fade.setStartValue(self._effect.opacity())
        self._fade.setEndValue(0.0)
        self._fade.start()

    def _on_fade_done(self):
        if self._effect.opacity() <= 0.01:
            self.hide()


class _WinButton(QPushButton):
    """自绘窗口控制按钮：最小化 / 最大化（或还原双框） / 关闭。"""

    def __init__(self, kind: str, parent=None):
        super().__init__(parent)
        self.kind = kind
        self._hover = False
        self.setFixedSize(36, 30)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet("background: transparent; border: 0;")

    def enterEvent(self, event):
        self._hover = True
        self.update()

    def leaveEvent(self, event):
        self._hover = False
        self.update()

    def paintEvent(self, event):
        from .icons import to_qcolor
        from .styles import _DANGER, _SIDEBAR_HOVER, _TEXT_SECONDARY, _TEXT_TERTIARY

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        if self._hover:
            if self.kind == "close":
                painter.setBrush(QColor(_DANGER))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawRoundedRect(0, 0, w, h, 8, 8)
                icon_color = QColor("#FFFFFF")
            else:
                painter.setBrush(to_qcolor(_SIDEBAR_HOVER))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawRoundedRect(0, 0, w, h, 8, 8)
                icon_color = to_qcolor(_TEXT_SECONDARY)
        else:
            icon_color = to_qcolor(_TEXT_TERTIARY)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        pen = painter.pen()
        pen.setColor(icon_color)
        pen.setWidthF(1.4)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        cx, cy = w / 2.0, h / 2.0
        if self.kind == "min":
            painter.drawLine(int(cx - 5), int(cy), int(cx + 5), int(cy))
        elif self.kind == "max":
            win = self.window()
            is_max = bool(win and win.isMaximized())
            if is_max:
                painter.drawRoundedRect(QRectF(cx - 5, cy - 3, 8, 7), 1.2, 1.2)
                path = QPainterPath()
                path.moveTo(cx - 2, cy - 3)
                path.lineTo(cx - 2, cy - 5)
                path.lineTo(cx + 5, cy - 5)
                path.lineTo(cx + 5, cy + 2)
                path.lineTo(cx + 3, cy + 2)
                painter.drawPath(path)
            else:
                painter.drawRoundedRect(QRectF(cx - 5, cy - 4.5, 10, 9), 1.4, 1.4)
        elif self.kind == "close":
            painter.drawLine(int(cx - 4), int(cy - 4), int(cx + 4), int(cy + 4))
            painter.drawLine(int(cx + 4), int(cy - 4), int(cx - 4), int(cy + 4))
        painter.end()


def _make_tray_icon() -> QIcon:
    logo_path = Path(__file__).resolve().parent / "resources" / "logo.png"
    if logo_path.exists():
        pixmap = QPixmap(str(logo_path))
        if not pixmap.isNull():
            scaled_pixmap = pixmap.scaled(
                32, 32,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            return QIcon(scaled_pixmap)

    pixmap = QPixmap(32, 32)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor("#141414"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(4, 4, 24, 24)
    painter.end()
    return QIcon(pixmap)


def _enable_mica(hwnd: int) -> bool:
    try:
        value = ctypes.c_int(2)
        result = ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, 38, ctypes.byref(value), ctypes.sizeof(value))
        if result != 0:
            return False
        margins = (ctypes.c_int * 4)(-1, -1, -1, -1)
        ctypes.windll.dwmapi.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(margins))
        return True
    except Exception:
        return False


def _enable_acrylic(hwnd: int) -> bool:
    try:
        class ACCENT_POLICY(ctypes.Structure):
            _fields_ = [
                ("AccentState", ctypes.c_int),
                ("AccentFlags", ctypes.c_int),
                ("GradientColor", ctypes.c_uint),
                ("AnimationId", ctypes.c_int),
            ]

        class WINDOWCOMPOSITIONATTRIBDATA(ctypes.Structure):
            _fields_ = [
                ("Attrib", ctypes.c_int),
                ("pvData", ctypes.c_void_p),
                ("cbData", ctypes.c_size_t),
            ]

        accent = ACCENT_POLICY()
        accent.AccentState = 4
        accent.GradientColor = (110 << 24) | (236 << 16) | (238 << 8) | 242
        data = WINDOWCOMPOSITIONATTRIBDATA()
        data.Attrib = 19
        data.pvData = ctypes.cast(ctypes.byref(accent), ctypes.c_void_p)
        data.cbData = ctypes.sizeof(accent)
        return bool(ctypes.windll.user32.SetWindowCompositionAttribute(
            hwnd, ctypes.byref(data)))
    except Exception:
        return False


def _disable_mica(hwnd: int) -> None:
    try:
        value = ctypes.c_int(1)  # DWMSBT_NONE
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, 38, ctypes.byref(value), ctypes.sizeof(value))
        margins = (ctypes.c_int * 4)(0, 0, 0, 0)
        ctypes.windll.dwmapi.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(margins))
    except Exception:
        pass


def _disable_acrylic(hwnd: int) -> None:
    try:
        class ACCENT_POLICY(ctypes.Structure):
            _fields_ = [
                ("AccentState", ctypes.c_int),
                ("AccentFlags", ctypes.c_int),
                ("GradientColor", ctypes.c_uint),
                ("AnimationId", ctypes.c_int),
            ]

        class WINDOWCOMPOSITIONATTRIBDATA(ctypes.Structure):
            _fields_ = [
                ("Attrib", ctypes.c_int),
                ("pvData", ctypes.c_void_p),
                ("cbData", ctypes.c_size_t),
            ]

        accent = ACCENT_POLICY()
        accent.AccentState = 0
        data = WINDOWCOMPOSITIONATTRIBDATA()
        data.Attrib = 19
        data.pvData = ctypes.cast(ctypes.byref(accent), ctypes.c_void_p)
        data.cbData = ctypes.sizeof(accent)
        ctypes.windll.user32.SetWindowCompositionAttribute(hwnd, ctypes.byref(data))
    except Exception:
        pass


def _sync_dwm_theme(hwnd: int, dark: bool) -> None:
    try:
        dwm = ctypes.windll.dwmapi
        dark_val = ctypes.c_int(1 if dark else 0)
        dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark_val), 4)
        pref = ctypes.c_int(2)
        dwm.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), 4)
    except Exception:
        pass


class MainWindow(QMainWindow):
    def __init__(self, repository: Repository):
        super().__init__()
        self.repository = repository
        self.thread_pool = QThreadPool(self)
        self.performance_mode = repository.get_setting('performance_mode', 'auto')
        self.lightweight = lightweight_mode(self.performance_mode)
        self.thread_pool.setMaxThreadCount(2 if self.lightweight else 6)
        self._close_pending = False
        self._shutdown_ready = False
        self._close_poll_timer = QTimer(self)
        self._close_poll_timer.setInterval(100)
        self._close_poll_timer.timeout.connect(self._poll_safe_close)
        self._acrylic_done = False
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)

        logo_path = Path(__file__).resolve().parent / "resources" / "logo.png"
        if logo_path.exists():
            icon = QIcon(str(logo_path))
            self.setWindowIcon(icon)
            app = QApplication.instance()
            if app:
                app.setWindowIcon(icon)

        self.setWindowTitle("电商视觉工作台")
        self.resize(1440, 900)
        self.setMinimumSize(1020, 680)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        saved_theme = repository.get_setting("theme", "light")
        set_theme("dark" if saved_theme == "dark" else "light")
        _app = QApplication.instance()
        if _app:
            _app.setStyleSheet(build_app_style())
            apply_palette(_app)
        self._build_ui()
        self._toast = _GlobalToast(self)
        self._setup_reminders()
        if not self.lightweight and self.repository.get_window_backdrop():
            self.set_backdrop(True)

    def set_performance_mode(self, preference: str) -> None:
        if preference not in ("auto", "low", "standard"):
            return
        self.repository.set_setting("performance_mode", preference)
        self.performance_mode = preference
        light = lightweight_mode(preference)
        if light == self.lightweight:
            return
        self.lightweight = light
        self.thread_pool.setMaxThreadCount(2 if light else 6)
        self._sidebar_shadow.setEnabled(not light)
        if light:
            self._transition_stage._anim.stop()
            self._transition_stage._on_done()
            self._sidebar._slide_anim.stop()
        if self.repository.get_window_backdrop() or getattr(self, "_backdrop_enabled", False):
            self.set_backdrop(not light and self.repository.get_window_backdrop())
        for index in (1, 2):
            page = self._loaded_page(index)
            if page is not None:
                page.set_lightweight(light)

    def show_toast(self, text: str) -> None:
        self._toast.pop(text)

    def reveal_with_fade(self) -> None:
        self.setWindowOpacity(0.0)
        self.show()
        self.raise_()
        self.activateWindow()
        anim = QPropertyAnimation(self, b"windowOpacity", self)
        anim.setDuration(220)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._reveal_anim = anim
        anim.start()

    def preview_startup_splash(self) -> StartupSplash:
        splash = StartupSplash()
        self._active_splash = splash
        splash.start()
        return splash

    def set_backdrop(self, enabled: bool) -> bool:
        applied = False
        try:
            hwnd = int(self.winId())
        except Exception:
            hwnd = 0
        if enabled and hwnd:
            try:
                applied = _enable_mica(hwnd) or _enable_acrylic(hwnd)
            except Exception:
                applied = False
        elif hwnd:
            _disable_mica(hwnd)
            _disable_acrylic(hwnd)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, applied)
        central = self.centralWidget()
        if isinstance(central, StudioCanvasRoot):
            central.set_backdrop_enabled(applied)
            central.setStyleSheet("")
        elif central is not None:
            central.setStyleSheet("")
        self._backdrop_enabled = applied
        self.update()
        if central is not None:
            central.update()
        return applied

    def paintEvent(self, event):
        if getattr(self, "_backdrop_enabled", False):
            # 顶层窗口自身也以 CompositionMode_Source 清空透明区域，彻底杜绝磨砂残影
            p = QPainter(self)
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            p.fillRect(self.rect(), Qt.GlobalColor.transparent)
            p.end()
        super().paintEvent(event)

    def refresh_backdrop_tint(self) -> None:
        if getattr(self, "_backdrop_enabled", False):
            self.set_backdrop(True)

    def _setup_reminders(self):
        self.tray = QSystemTrayIcon(_make_tray_icon(), self)
        self.tray.setToolTip("电商视觉工作台")
        self.tray.show()
        self._remind_timer = QTimer(self)
        self._remind_timer.timeout.connect(self._check_reminders)
        self._remind_timer.start(30_000)

    def _check_reminders(self):
        try:
            today = date.today()
            now = datetime.now().strftime("%H:%M")
            for todo in self.repository.get_due_todos(today, now):
                self.tray.showMessage(
                    "待办提醒",
                    f"{today.month}月{today.day}日 {todo.remind_time} · {todo.title}",
                    QSystemTrayIcon.MessageIcon.Information,
                    8000,
                )
                self.repository.mark_todo_reminded(todo.id)
        except Exception:
            pass

    def _build_ui(self):
        central = StudioCanvasRoot()
        self._canvas_root = central
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── 顶部统一命令标题栏（面包屑 + Ctrl+P 快速命令栏 + 窗口控制） ──
        root.addWidget(self._make_titlebar())

        body = QWidget()
        outer = QHBoxLayout(body)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ── 左侧悬浮导航栏（光束激活指示 + 磁盘仪表 + 双态主题滑块） ──
        sidebar_wrapper = QWidget()
        sidebar_wrapper.setStyleSheet("background: transparent;")
        sidebar_wrapper.setFixedWidth(236)
        self._sidebar_wrapper = sidebar_wrapper
        wrapper_layout = QVBoxLayout(sidebar_wrapper)
        wrapper_layout.setContentsMargins(14, 4, 0, 14)

        sidebar = _StudioSidebarDock()
        self._sidebar = sidebar
        _sidebar_shadow = QGraphicsDropShadowEffect(sidebar)
        _sidebar_shadow.setBlurRadius(32)
        _sidebar_shadow.setXOffset(0)
        _sidebar_shadow.setYOffset(8)
        _sidebar_shadow.setColor(QColor(0, 0, 0, 110) if get_theme() == 'dark' else QColor(15, 23, 42, 22))
        _sidebar_shadow.setEnabled(not self.lightweight)
        sidebar.setGraphicsEffect(_sidebar_shadow)
        self._sidebar_shadow = _sidebar_shadow

        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(10, 12, 10, 12)
        side_layout.setSpacing(2)

        # ── 品牌胶囊 ──
        profile = _StudioBrandCapsule()
        self._brand_capsule = profile
        profile_lay = QHBoxLayout(profile)
        profile_lay.setContentsMargins(10, 9, 10, 9)
        profile_lay.setSpacing(10)

        self._brand_mark = _StratusLogoBadge(profile)
        profile_lay.addWidget(self._brand_mark)

        profile_col = QVBoxLayout()
        profile_col.setContentsMargins(0, 0, 0, 0)
        profile_col.setSpacing(2)
        profile_name = QLabel("电商视觉工作台")
        profile_name.setObjectName("BrandTitle")
        profile_col.addWidget(profile_name)
        profile_status = QLabel(f"● {APP_VERSION} · Studio Pro")
        profile_status.setObjectName("ProfileStatus")
        self._profile_status = profile_status
        profile_col.addWidget(profile_status)
        profile_lay.addLayout(profile_col, 1)
        side_layout.addWidget(profile)
        side_layout.addSpacing(4)

        # ── 左侧发光指示导航项 ──
        self.nav_buttons: list[QPushButton] = []
        for index, (icon_name, label) in enumerate(NAV_ITEMS):
            if index in NAV_GROUP_HEADERS:
                group_lbl = QLabel(NAV_GROUP_HEADERS[index])
                group_lbl.setObjectName("NavGroupLabel")
                side_layout.addWidget(group_lbl)
            button = NavBeamButton(icon_name, label)
            button.clicked.connect(lambda _checked, i=index: self.switch_page(i))
            side_layout.addWidget(button)
            self.nav_buttons.append(button)
        side_layout.addStretch()

        # ── 磁盘用量仪表卡 ──
        self._drive_widget = self._make_drive_widget()
        side_layout.addWidget(self._drive_widget)
        side_layout.addSpacing(8)

        # ── 双态深浅主题切换滑块 ──
        self.theme_switch = SegmentedThemeSwitch()
        self.theme_switch.themeRequested.connect(self.apply_theme)
        side_layout.addWidget(self.theme_switch)

        # 兼容占位按钮引用（供外部可能访问 theme_button 的逻辑不报错）
        self.theme_button = QPushButton()
        self.theme_button.setCheckable(True)
        self.theme_button.hide()

        version = QLabel(f"Lumina {APP_VERSION} · 本地隐私存储")
        version.setObjectName("SidebarVersion")
        self._sidebar_version = version
        side_layout.addWidget(version, alignment=Qt.AlignmentFlag.AlignHCenter)

        wrapper_layout.addWidget(sidebar)
        outer.addWidget(sidebar_wrapper)

        # ─── 主页面栈：首页立即创建，其余页面首次打开时再创建 ───
        self.pages = QStackedWidget()
        self._page_instances: dict[int, QWidget] = {}
        for _ in NAV_ITEMS:
            self.pages.addWidget(QWidget(self.pages))
        self._transition_stage = _SpatialTransitionStage(self.pages)
        outer.addWidget(self.pages, 1)
        root.addWidget(body, 1)
        self.setCentralWidget(central)

        self._cmd_shortcut = QShortcut(QKeySequence("Ctrl+P"), self)
        self._cmd_shortcut.activated.connect(self.open_command_palette)

        self._current_page_index = 0
        self._last_drive_probe_ts = 0.0
        self._drive_probe_inflight = False
        self.switch_page(0)
        self._update_theme_button()
        self._update_responsive_chrome()

    def _loaded_page(self, index: int):
        """只返回已创建的页面；退出检查不应反向触发页面初始化。"""
        return self._page_instances.get(index)

    def _ensure_page(self, index: int):
        """按固定导航索引创建页面，并保证同一页面只初始化一次。"""
        cached = self._page_instances.get(index)
        if cached is not None:
            return cached

        if index == 0:
            page = HomePage(self.repository)
        elif index == 1:
            from .file_library import FileLibraryPage
            page = FileLibraryPage(self.repository, self.thread_pool, lightweight=self.lightweight)
            page.scanCompleted.connect(self._on_library_scan_completed)
        elif index == 2:
            from .product_view import ProductPage
            page = ProductPage(self.repository, self.thread_pool, lightweight=self.lightweight)
            page.productsAdded.connect(lambda _n: self._on_library_scan_completed())
        elif index == 3:
            from .organizer_view import OrganizerPage
            page = OrganizerPage(self.repository, self.thread_pool)
        elif index == 4:
            from .task_view import TaskPage
            page = TaskPage(self.repository)
        elif index == 5:
            from .todo_view import TodoPage
            page = TodoPage(self.repository)
        elif index == 6:
            from .report_view import ReportPage
            page = ReportPage(self.repository)
        elif index == 7:
            from .cleaner_view import CleanerPage
            page = CleanerPage()
        elif index == 8:
            from .psd_tool_view import PsdToolPage
            page = PsdToolPage()
            page.exported.connect(self._on_psd_exported)
        elif index == 9:
            from .psd_text_view import PsdTextPage
            page = PsdTextPage()
            page.exported.connect(self._on_psd_exported)
        elif index == 10:
            from .group_builder_view import GroupBuilderPage
            page = GroupBuilderPage()
        elif index == 11:
            from .doc_create_view import DocCreatePage
            page = DocCreatePage(self.repository)
        elif index == 12:
            from .settings_view import SettingsPage
            page = SettingsPage(self.repository, self.thread_pool)
        else:
            raise IndexError(f"未知页面索引：{index}")

        self.pages.setUpdatesEnabled(False)
        try:
            placeholder = self.pages.widget(index)
            self.pages.removeWidget(placeholder)
            placeholder.deleteLater()
            self.pages.insertWidget(index, page)
            self._page_instances[index] = page
        finally:
            self.pages.setUpdatesEnabled(True)
        return page

    def _on_psd_exported(self):
        self.file_page.start_scan()

    # 兼容既有跨页面调用；只有真正使用某个页面时才承担它的初始化开销。
    @property
    def home_page(self):
        return self._ensure_page(0)

    @property
    def file_page(self):
        return self._ensure_page(1)

    @property
    def product_page(self):
        return self._ensure_page(2)

    @property
    def organizer_page(self):
        return self._ensure_page(3)

    @property
    def task_page(self):
        return self._ensure_page(4)

    @property
    def todo_page(self):
        return self._ensure_page(5)

    @property
    def report_page(self):
        return self._ensure_page(6)

    @property
    def cleaner_page(self):
        return self._ensure_page(7)

    @property
    def psd_tool_page(self):
        return self._ensure_page(8)

    @property
    def psd_text_page(self):
        return self._ensure_page(9)

    @property
    def group_page(self):
        return self._ensure_page(10)

    @property
    def doc_page(self):
        return self._ensure_page(11)

    @property
    def settings_page(self):
        return self._ensure_page(12)

    def _update_responsive_chrome(self):
        if not hasattr(self, "_sidebar_wrapper"):
            return
        compact_width = self.width() < 1180
        compact_height = self.height() < 800
        self._sidebar_wrapper.setFixedWidth(212 if compact_width else 232)
        # The gauge and footer need more vertical space than navigation alone.
        self._drive_widget.setVisible(self.height() >= 870)
        self._sidebar.layout().setSpacing(1 if compact_height else 2)
        nav_height = 28 if compact_height else 34
        for button in self.nav_buttons:
            if button.height() != nav_height:
                button.setFixedHeight(nav_height)
        self._sidebar_version.setVisible(not compact_height)
        self._profile_status.setVisible(not compact_height)

    def _make_drive_widget(self) -> QFrame:
        self._drive_gauge = StorageGaugeCard()
        return self._drive_gauge

    def refresh_drive_widget(self, *, force: bool = False) -> None:
        if not hasattr(self, "_drive_gauge"):
            return
        now = time.monotonic()
        if not force and (now - getattr(self, "_last_drive_probe_ts", 0.0)) < 15.0:
            return
        if getattr(self, "_drive_probe_inflight", False):
            return
        self._last_drive_probe_ts = now
        root_dir: str | None = None
        try:
            root_dir = self.repository.get_root_directory()
        except Exception:
            root_dir = None

        if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            import shutil

            target = Path(root_dir) if root_dir else Path.home()
            used_pct = None
            label = "设计盘"
            try:
                anchor = target.anchor or "C:\\"
                total, _used, free = shutil.disk_usage(anchor)
                if total:
                    used_pct = (total - free) / total * 100.0
                    label = f"设计盘 ({anchor.rstrip('\\/') or 'C:'})"
            except Exception:
                used_pct = None
            self._drive_gauge.set_usage(label, used_pct)
            return

        self._drive_probe_inflight = True
        worker = _DriveProbeWorker(root_dir)
        worker.signals.done.connect(self._on_drive_probed)
        self.thread_pool.start(worker)

    def _on_drive_probed(self, label: str, used_pct: object) -> None:
        self._drive_probe_inflight = False
        if hasattr(self, "_drive_gauge"):
            self._drive_gauge.set_usage(label, used_pct if isinstance(used_pct, (int, float)) else None)

    def refresh_nav_badges(self) -> None:
        """同步左侧导航栏的待办工单数与今日日程数微胶囊。"""
        if not hasattr(self, "nav_buttons") or len(self.nav_buttons) < 6:
            return
        try:
            open_tasks, today_todos = self.repository.navigation_counts(date.today())
        except Exception:
            return
        if hasattr(self.nav_buttons[4], "set_badge_count"):
            self.nav_buttons[4].set_badge_count(open_tasks)
        if hasattr(self.nav_buttons[5], "set_badge_count"):
            self.nav_buttons[5].set_badge_count(today_todos)

    def _sidebar_stylesheet(self) -> str:
        from .styles import get_theme
        dark = get_theme() == "dark"
        bg = "rgba(18, 22, 33, 0.94)" if dark else "rgba(255, 255, 255, 0.92)"
        bd = "rgba(255, 255, 255, 0.09)" if dark else "#DAE2EF"
        return f"""
            QFrame#Sidebar {{
                background: {bg};
                border: 1px solid {bd};
                border-radius: 18px;
            }}
        """

    def _toggle_theme(self):
        self.apply_theme("dark" if get_theme() == "light" else "light")

    def _on_library_scan_completed(self):
        if hasattr(self, "home_page"):
            self.home_page.refresh()
        self.refresh_drive_widget()

    def apply_theme(self, name: str, persist: bool = True):
        if name not in ("light", "dark"):
            return
        set_theme(name)
        if persist:
            try:
                self.repository.set_setting("theme", name)
            except Exception:
                pass
        self._update_theme_button()
        self._refresh_nav_icons()

        new_style = build_app_style()
        app = QApplication.instance()
        if app:
            app.setStyleSheet(new_style)
            apply_palette(app)

        if hasattr(self, "_sidebar") and self._sidebar:
            self._sidebar.update()

        if getattr(self, "_sidebar_shadow", None) is not None:
            self._sidebar_shadow.setColor(
                QColor(0, 0, 0, 110) if name == "dark" else QColor(15, 23, 42, 16)
            )

        if hasattr(self, "_brand_mark"):
            self._brand_mark.update()
        if hasattr(self, "_brand_capsule"):
            self._brand_capsule.update()
        if hasattr(self, "_titlebar"):
            self._titlebar.update()

        for index in range(self.pages.count()):
            page = self.pages.widget(index)
            if hasattr(page, "refresh_theme"):
                page.refresh_theme()

        for btn in self.nav_buttons:
            btn.update()
        if hasattr(self, "theme_switch"):
            self.theme_switch.sync_theme_position()
        if hasattr(self, "_drive_gauge"):
            self._drive_gauge.update()
        if hasattr(self, "_cmd_trigger"):
            self._cmd_trigger.update()
        if hasattr(self, "_canvas_root"):
            self._canvas_root.update()

        if hasattr(self, "_toast"):
            self._toast.restyle()

        self.refresh_backdrop_tint()
        try:
            _sync_dwm_theme(int(self.winId()), name == "dark")
        except Exception:
            pass

    def _update_theme_button(self):
        if hasattr(self, "theme_button"):
            self.theme_button.setChecked(get_theme() == "dark")
        if hasattr(self, "theme_switch"):
            self.theme_switch.update()

    def _refresh_nav_icons(self):
        for button in self.nav_buttons:
            button.update()

    def open_command_palette(self) -> None:
        """打开全局快速跳转命令面板（Ctrl+P 或点击顶栏命令栏）。"""
        page_descs = {
            0: "核心工作台 · 指标与视觉工作流",
            1: "浏览与搜索全部设计素材",
            2: "免抠 PNG 产品图库与单品检视",
            3: "桌面与下载散图按年月自动归档",
            4: "本周设计任务与优先级管理",
            5: "日历排期与系统弹窗提醒",
            6: "12 周产出趋势、周清与月度绩效",
            7: "清洗 Excel 工单非法与隐藏字符",
            8: "PSD 按一级图层组批量导图",
            9: "PSD 文字图层扫描与精确整串替换",
            10: "提取 Excel 品名在 PS 批量建图层组",
            11: "按日期与常用画布规格一键新建 PSD",
            12: "主题外观、磨砂背景、缓存维护与归档目录",
        }
        commands: list[tuple[str, str, str, object]] = []
        for idx, (icon_name, label) in enumerate(NAV_ITEMS):
            commands.append((icon_name, label, page_descs.get(idx, ""), lambda i=idx: self.switch_page(i)))
        commands.append((
            "moon" if get_theme() == "light" else "sun",
            "切换为深色模式 (Obsidian)" if get_theme() == "light" else "切换为浅色模式 (Alabaster)",
            "立即切换全局主题光影",
            self._toggle_theme,
        ))
        commands.append((
            "bottle",
            "导入新产品到产品库…",
            "打开免抠 PNG 产品入库弹窗",
            lambda: self.open_add_product(),
        ))
        dlg = CommandPaletteDialog(commands, self)
        center = self.mapToGlobal(self.rect().center())
        dlg.move(center.x() - dlg.width() // 2, self.mapToGlobal(QPoint(0, 62)).y())
        dlg.exec()

    # ── 自绘统一命令标题栏（面包屑 + 中央精雕命令胶囊 + 窗口控制） ──
    def _make_titlebar(self) -> QWidget:
        bar = _TitleBarFrame()
        bar.setObjectName("TitleBar")
        bar.setFixedHeight(40)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(18, 5, 12, 3)
        lay.setSpacing(6)

        self._title_group = QLabel("核心资产")
        self._title_group.setObjectName("TitleBarText")
        lay.addWidget(self._title_group)

        sep = QLabel("›")
        sep.setObjectName("TitleBreadcrumbSep")
        lay.addWidget(sep)

        self._title_icon = QLabel()
        self._title_icon.setFixedSize(14, 14)
        self._title_icon.setStyleSheet("background: transparent; border: 0;")
        lay.addWidget(self._title_icon)

        self._title_page = QLabel("工作台")
        self._title_page.setObjectName("TitleBreadcrumb")
        lay.addWidget(self._title_page)
        lay.addStretch(1)

        # 中央 Raycast / Linear 风格快速命令栏（带微雕键帽 Ctrl P）
        self._cmd_trigger = CommandTriggerBar(bar)
        self._cmd_trigger.setToolTip("打开全局命令面板（快捷键 Ctrl+P）")
        self._cmd_trigger.clicked.connect(self.open_command_palette)
        lay.addWidget(self._cmd_trigger)
        lay.addStretch(1)

        self.min_button = _WinButton("min")
        self.min_button.setToolTip("最小化")
        self.min_button.clicked.connect(self.showMinimized)
        self.max_button = _WinButton("max")
        self.max_button.setToolTip("最大化 / 还原")
        self.max_button.clicked.connect(self._toggle_max)
        self.close_button = _WinButton("close")
        self.close_button.setToolTip("关闭")
        self.close_button.clicked.connect(self.close)
        for b in (self.min_button, self.max_button, self.close_button):
            lay.addWidget(b)

        self._titlebar = bar
        self._drag_pos: QPoint | None = None
        self._max_drag_origin: QPoint | None = None
        self._max_drag_ratio: float = 0.5
        return bar

    def _update_title_breadcrumb(self, index: int) -> None:
        if not hasattr(self, "_title_page"):
            return
        from .styles import _ACCENT
        group_name = "核心资产"
        for start_idx, title in sorted(NAV_GROUP_HEADERS.items()):
            if index >= start_idx:
                group_name = title
        self._title_group.setText(group_name)
        if 0 <= index < len(NAV_ITEMS):
            icon_name, page_title = NAV_ITEMS[index]
            self._title_page.setText(page_title)
            if hasattr(self, "_title_icon"):
                self._title_icon.setPixmap(painted_icon(icon_name, _ACCENT, 13).pixmap(13, 13))

    def _toggle_max(self):
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()
        if hasattr(self, "max_button"):
            self.max_button.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "_toast"):
            self._toast.reposition()
        if hasattr(self, "max_button"):
            self.max_button.update()
        self._update_responsive_chrome()

    def _in_drag_zone(self, widget) -> bool:
        return (
            widget is self._titlebar
            or (
                widget is not None
                and widget.parent() is self._titlebar
                and not isinstance(widget, QPushButton)
            )
        )

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            child = self.childAt(event.position().toPoint())
            if self._in_drag_zone(child):
                if self.isMaximized():
                    self._max_drag_origin = event.globalPosition().toPoint()
                    self._max_drag_ratio = event.position().x() / max(1, self.width())
                else:
                    self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                return
        self._drag_pos = None
        self._max_drag_origin = None
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton:
            if self._max_drag_origin is not None:
                delta = event.globalPosition().toPoint() - self._max_drag_origin
                if delta.manhattanLength() > 6:
                    cursor_global = event.globalPosition().toPoint()
                    ratio = self._max_drag_ratio
                    self._max_drag_origin = None
                    self.showNormal()
                    new_x = int(cursor_global.x() - self.width() * ratio)
                    new_y = max(0, int(cursor_global.y() - self._titlebar.height() // 2))
                    self.move(new_x, new_y)
                    self._drag_pos = cursor_global - self.frameGeometry().topLeft()
                return
            if self._drag_pos is not None:
                self.move(event.globalPosition().toPoint() - self._drag_pos)
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_pos = None
        self._max_drag_origin = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        child = self.childAt(event.position().toPoint())
        if self._in_drag_zone(child):
            self._toggle_max()
            return
        super().mouseDoubleClickEvent(event)

    def _hit_test_pos(self, msg):
        w, h = self.width(), self.height()
        tolerance = 8

        def _in_range(p):
            return -tolerance <= p.x() <= w + tolerance and -tolerance <= p.y() <= h + tolerance

        try:
            pos = self.mapFromGlobal(QCursor.pos())
            if _in_range(pos):
                return pos
        except Exception:
            pass

        try:
            x = ctypes.c_short(msg.lParam & 0xFFFF).value
            y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
            screen = self.screen()
            ratio = (
                screen.devicePixelRatio() if screen is not None else self.devicePixelRatioF()
            ) or 1.0
            pos = self.mapFromGlobal(QPoint(int(x / ratio), int(y / ratio)))
            if _in_range(pos):
                return pos
        except Exception:
            pass

        return None

    def nativeEvent(self, event_type, message):
        if event_type == b"windows_generic_MSG":
            msg = ctypes.wintypes.MSG.from_address(int(message))
            if msg.message == 0x0084:  # WM_NCHITTEST
                pos = self._hit_test_pos(msg)
                if pos is None:
                    return super().nativeEvent(event_type, message)
                w, h, m = self.width(), self.height(), 6
                if not self.isMaximized():
                    top, bottom = pos.y() <= m, pos.y() >= h - m
                    left, right = pos.x() <= m, pos.x() >= w - m
                    if top and left:
                        return True, 13
                    if top and right:
                        return True, 14
                    if bottom and left:
                        return True, 16
                    if bottom and right:
                        return True, 17
                    if top:
                        return True, 12
                    if bottom:
                        return True, 15
                    if left:
                        return True, 10
                    if right:
                        return True, 11
                if pos.y() <= self._titlebar.height():
                    child = self.childAt(pos)
                    if self._in_drag_zone(child):
                        return True, 2  # HTCAPTION
        return super().nativeEvent(event_type, message)

    def showEvent(self, event):
        super().showEvent(event)
        if not getattr(self, "_dwm_applied", False):
            self._dwm_applied = True
            try:
                _sync_dwm_theme(int(self.winId()), get_theme() == "dark")
            except Exception:
                pass
            if not self.lightweight and os.environ.get("QT_QPA_PLATFORM") != "offscreen":
                QTimer.singleShot(350, self, self._warmup_if_needed)

    def _warmup_if_needed(self):
        if not self.lightweight and self.isVisible() and not self._close_pending:
            self.thread_pool.start(_WarmupWorker())

    def open_add_product(
        self,
        paths: list[str] | None = None,
        default_series: str | None = None,
        switch_to_page: bool = True,
    ) -> list:
        added = self.product_page.open_add_product_dialog(
            initial_paths=paths, default_series=default_series
        )
        if added:
            self._on_library_scan_completed()
            if switch_to_page:
                self.switch_page(2)
        return added

    def open_psd_tool(self, paths: list[str] | None = None) -> None:
        self.switch_page(8)
        if paths:
            self.psd_tool_page.add_files(paths)

    def open_cleaner_tool(self, paths: list[str] | None = None) -> None:
        self.switch_page(7)
        if paths and hasattr(self.cleaner_page, "_add_files"):
            self.cleaner_page._add_files(paths)

    def open_group_builder(self, paths: list[str] | None = None) -> None:
        self.switch_page(10)
        if paths and hasattr(self, "group_page"):
            self.group_page.load_workbook(paths[0])

    def switch_page(self, index: int):
        already_loaded = index in self._page_instances
        prev_index = getattr(self, "_current_page_index", -1)
        can_animate = (
            not self.lightweight
            and prev_index >= 0
            and prev_index != index
            and self.isVisible()
            and os.environ.get("QT_QPA_PLATFORM") != "offscreen"
            and not getattr(self, "_backdrop_enabled", False)
            and hasattr(self, "_transition_stage")
        )
        pm_old = None
        if can_animate:
            self._transition_stage.hide()
            old_w = self.pages.currentWidget()
            if old_w is not None and old_w.width() > 20 and old_w.height() > 20:
                pm_old = old_w.grab()

        current = self._ensure_page(index)
        self._current_page_index = index
        if self.pages.currentIndex() != index:
            self.pages.setCurrentIndex(index)

        for number, button in enumerate(self.nav_buttons):
            button.setChecked(number == index)
        if hasattr(self, "_sidebar") and isinstance(self._sidebar, _StudioSidebarDock) and 0 <= index < len(self.nav_buttons):
            self._sidebar.move_pill_to(self.nav_buttons[index], animate=(not self.lightweight and prev_index != index))

        self._update_title_breadcrumb(index)
        if hasattr(self, "_canvas_root"):
            self._canvas_root.set_accent_index(index, animate=(prev_index != index))
        if getattr(self, "_backdrop_enabled", False):
            self.update()

        if index == 0:
            if already_loaded:
                current.refresh()
            self.refresh_drive_widget()
        elif index == 3:
            if already_loaded:
                current.refresh_dest_info()
        elif index == 4:
            if already_loaded:
                current.refresh()
        elif index == 5:
            if already_loaded:
                current._refresh()
        elif index == 6:
            current.refresh_on_show()
        elif index == 11:
            current.refresh_on_show()
        elif index == 12:
            if already_loaded:
                current.refresh()
            self.refresh_drive_widget()
        self.refresh_nav_badges()

        if can_animate and pm_old is not None:
            current.setGeometry(self.pages.rect())
            pm_new = current.grab()
            self._transition_stage.transition(pm_old, pm_new, direction=(1 if index > prev_index else -1))

    def _running_background_threads(self) -> list[tuple[str, object]]:
        running: list[tuple[str, object]] = []
        candidates = (
            ("PSD 分组分析", self._loaded_page(8), "analyze_thread"),
            ("PSD 分组导出", self._loaded_page(8), "export_thread"),
            ("PSD 文字扫描", self._loaded_page(9), "scan_thread"),
            ("PSD 文字替换", self._loaded_page(9), "replace_thread"),
            ("Excel 工单清洗", self._loaded_page(7), "worker"),
            ("工单批量建组", self._loaded_page(10), "worker"),
            ("PS 建文件", self._loaded_page(11), "worker"),
            ("产品入库", self._loaded_page(2), "import_thread"),
        )
        for task_name, page, attr in candidates:
            thread = getattr(page, attr, None) if page is not None else None
            try:
                if thread is not None and thread.isRunning():
                    running.append((task_name, thread))
            except RuntimeError:
                continue
        return running

    def _background_pools(self):
        file_page = self._loaded_page(1)
        product_page = self._loaded_page(2)
        return [pool for pool in (
            self.thread_pool,
            getattr(file_page, "_preview_pool", None),
            getattr(product_page, "_image_pool", None),
            getattr(product_page, "_render_pool", None),
            getattr(product_page, "_scan_pool", None),
        ) if pool is not None]

    def _has_background_work(self) -> bool:
        return bool(self._running_background_threads()) or any(
            pool.activeThreadCount() > 0 for pool in self._background_pools()
        )

    def _poll_safe_close(self):
        if self._has_background_work():
            return
        self._close_poll_timer.stop()
        self._shutdown_ready = True
        self.close()

    def closeEvent(self, event):
        if self._close_pending and not self._shutdown_ready:
            event.ignore()
            return
        if not self._shutdown_ready:
            report_page = self._loaded_page(6)
            if report_page is not None and not report_page.confirm_close_unsaved():
                event.ignore()
                return
            if self._has_background_work():
                running = self._running_background_threads()
                names = "、".join(name for name, _ in running) or "文件整理、扫描或预览"
                reply = QMessageBox.question(
                    self, "等待后台任务后退出",
                    f"当前仍在执行：{names}。\n\n"
                    "退出前会请求取消可取消的任务，并等待正在写入的文件和记录完成。"
                    "Photoshop 中已运行的脚本需在 Photoshop 中确认状态。\n\n等待完成后退出？",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                event.ignore()
                if reply != QMessageBox.StandardButton.Yes:
                    return
                self._close_pending = True
                self.centralWidget().setEnabled(False)
                self.show_toast("正在等待后台任务安全完成，完成后自动退出")
                product_page = self._loaded_page(2)
                if product_page is not None:
                    product_page.prepare_shutdown()
                for _name, thread in running:
                    if hasattr(thread, "cancel"):
                        thread.cancel()
                # Do not clear the shared pool: queued archive/database work
                # must not disappear silently. Poll without blocking the GUI.
                self._close_poll_timer.start()
                return
        self._remind_timer.stop()
        self._close_poll_timer.stop()
        self.tray.hide()
        # 关窗后仍可能收到排队信号（扫描完成 → 刷新列表 → 派发缩略图），
        # 那些任务会在已关闭的库上重新开连接、把 sqlite 文件继续占住。
        # 先丢弃所有池里「还没开始」的任务，再等正在跑的收尾。
        for pool in self._background_pools():
            pool.clear()
            pool.waitForDone(3000)
        self.repository.close()
        super().closeEvent(event)
