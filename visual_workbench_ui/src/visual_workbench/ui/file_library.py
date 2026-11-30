from __future__ import annotations

import os
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import (
    QEvent, QMimeData, QObject, QRunnable, QSize, Qt, QThread, QThreadPool, QTimer, QUrl, Signal, Slot,
)
from PySide6.QtGui import QCursor, QImageReader, QKeySequence, QPainter, QPen, QPixmap, QPixmapCache, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QDialog, QFileDialog, QFrame,
    QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMenu, QMessageBox, QPushButton, QSizePolicy, QStyledItemDelegate, QVBoxLayout, QWidget,
)

from ..config import user_known_folders
from ..models import FileRecord
from ..perf import profile_for
from ..preview import build_preview, open_file, reveal_file
from ..repository import Repository
from ..scanner import scan_root
from .empty_state import EmptyStatePanel
from .icons import icon as painted_icon, to_qcolor
from .layout import page_body
from .styles import (
    _ACCENT, _ACCENT_LIGHT, _BORDER, _BORDER_LIGHT, _CARD_BG,
    _TEXT_PRIMARY, _TEXT_SECONDARY, _TEXT_TERTIARY, duplicate_badge_colors,
)

# Custom role for absolute path (used by drag)
_PATH_ROLE = Qt.ItemDataRole.UserRole + 1

# File type badge —— 低饱和浅底 + 深色高对比文字，色值从主题 token 取
LABELS = {
    "psd":       ("PSD",    "_BADGE_PSD_BG",       "_BADGE_PSD_FG"),
    "source":    ("源文件", "_BADGE_PSD_BG",       "_BADGE_PSD_FG"),
    "image":     ("图片",   "_BADGE_IMAGE_BG",     "_BADGE_IMAGE_FG"),
    "workorder": ("工单",   "_BADGE_WORKORDER_BG", "_BADGE_WORKORDER_FG"),
    "pdf":       ("PDF",    "_BADGE_PDF_BG",       "_BADGE_PDF_FG"),
    "other":     ("其他",   "_BADGE_OTHER_BG",     "_BADGE_OTHER_FG"),
}


def _badge_colors(category: str) -> tuple[str, str]:
    """返回（前景色, 背景色）。每次渲染时现取，切主题后自动跟着变。"""
    from . import styles
    _text, bg_name, fg_name = LABELS.get(category, LABELS["other"])
    return getattr(styles, fg_name), getattr(styles, bg_name)


# 文件库默认浏览整个 G 盘
DEFAULT_ROOT = "G:/"

def _card_pixmap(path: str, width: int, height: int) -> QPixmap | None:
    # Qt's byte-bounded LRU only keeps display-sized images on the GUI thread.
    key = f"workbench:preview:{width}x{height}:{path}"
    cached = QPixmapCache.find(key)
    if cached is not None:
        return cached
    reader = QImageReader(path)
    size = reader.size()
    if not size.isValid():
        return None
    reader.setScaledSize(size.scaled(width, height, Qt.AspectRatioMode.KeepAspectRatio))
    image = reader.read()
    if image.isNull():
        return None
    pixmap = QPixmap.fromImage(image)
    QPixmapCache.insert(key, pixmap)
    return pixmap


def _blocked_root_name(path: Path) -> str | None:
    resolved = path.expanduser().resolve()
    if resolved.parent == resolved:
        return "磁盘根目录"
    home = Path.home().resolve()
    known = user_known_folders()
    candidates = [
        (home, "用户主目录"),
        (home / "Desktop", "桌面"),
        (home / "Documents", "文档"),
        (home / "Downloads", "下载"),
        (home / "Pictures", "图片"),
        (known.get("Desktop"), "桌面"),
        (known.get("Documents"), "文档"),
        (known.get("Downloads"), "下载"),
        (known.get("Pictures"), "图片"),
    ]
    for candidate, name in candidates:
        if candidate is not None:
            try:
                if resolved == candidate.resolve():
                    return name
            except OSError:
                continue
    return None


class WorkerSignals(QObject):
    finished = Signal(object)
    failed = Signal(str)
    progress = Signal(int, int)


def _emit_signal(signal, payload) -> None:
    """安全 emit：程序关闭时后台线程可能还在跑，吞掉已销毁对象的 RuntimeError。"""
    try:
        signal.emit(payload)
    except RuntimeError:
        pass


class ScanWorker(QRunnable):
    def __init__(self, root: str, repository: Repository):
        super().__init__()
        self.root = root
        self.repository = repository
        self.signals = WorkerSignals()

    def _emit_progress(self, current: int, total: int) -> None:
        try:
            self.signals.progress.emit(current, total)
        except RuntimeError:
            pass

    @Slot()
    def run(self):
        QThread.currentThread().setPriority(QThread.Priority.LowPriority)
        try:
            ids = scan_root(self.root, self.repository, self._emit_progress)
            _emit_signal(self.signals.finished, ids)
        except Exception as exc:
            _emit_signal(self.signals.failed, str(exc))


class PreviewWorker(QRunnable):
    def __init__(self, file: FileRecord, repository: Repository, epoch: int):
        super().__init__()
        self.file = file
        self.repository = repository
        self.epoch = epoch
        self.signals = WorkerSignals()

    @Slot()
    def run(self):
        # 预览是「可以等」的活：线程优先级压到最低，解码时不去和界面线程抢 CPU。
        try:
            QThread.currentThread().setPriority(QThread.Priority.LowestPriority)
        except Exception:
            pass
        try:
            result = build_preview(self.file.absolute_path, self.file.category)
            if self.file.id is not None:
                self.repository.update_preview(self.file.id, result.path, result.status)
            _emit_signal(self.signals.finished, (self.file.id, result, self.epoch))
        except Exception as exc:
            _emit_signal(self.signals.failed, str(exc))


class _SkeletonPlaceholder(QWidget):
    """Static skeleton loading placeholder — no animation for performance."""

    def __init__(self, parent=None):
        super().__init__(parent)

    def paintEvent(self, event):
        from .styles import _SKELETON_BG
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(to_qcolor(_SKELETON_BG))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(0, 0, self.width(), self.height(), 12, 12)
        painter.end()


class _ElidedFileLabel(QLabel):
    """超长无空格文件名自动尾部省略（...），避免撑破卡片或硬裁切。"""

    def __init__(self, text: str = "", font_px: int = 14, parent=None):
        super().__init__(text, parent)
        self._full_text = text
        self._font_px = font_px
        font = self.font()
        font.setPixelSize(font_px)
        font.setWeight(font.Weight.DemiBold)
        self.setFont(font)
        self.setFixedHeight(20)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def setText(self, text: str):  # noqa: N802
        self._full_text = text
        super().setText(text)
        self.update()

    def paintEvent(self, event):
        from .styles import _TEXT_PRIMARY
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        painter.setFont(self.font())
        painter.setPen(QPen(to_qcolor(_TEXT_PRIMARY)))
        elided = painter.fontMetrics().elidedText(
            self._full_text, Qt.TextElideMode.ElideRight, max(20, self.width())
        )
        painter.drawText(
            self.rect(),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            elided,
        )
        painter.end()


class FileCard(QFrame):
    """Modern minimal file card — supports elided filenames and theme-aware badges."""

    def __init__(self, file: FileRecord, large: bool = False, dup_count: int = 0, parent=None):
        super().__init__(parent)
        self.file = file
        self.large = large
        self.dup_count = dup_count
        self.setObjectName("Card")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._name_label: _ElidedFileLabel | None = None
        self._time_label: QLabel | None = None
        self._badge_label: QLabel | None = None
        self._dup_badge: QLabel | None = None

        from .styles import _BORDER_LIGHT, _SURFACE_2, _TEXT_TERTIARY

        if large:
            self.setMinimumHeight(296)
            layout = QVBoxLayout(self)
            layout.setContentsMargins(12, 12, 12, 12)
            layout.setSpacing(8)
            thumb_h = 188
            font_px = 15
        else:
            self.setMinimumHeight(216)
            layout = QVBoxLayout(self)
            layout.setContentsMargins(12, 12, 12, 12)
            layout.setSpacing(7)
            thumb_h = 118
            font_px = 14

        # Thumbnail
        self.preview = QLabel()
        self.preview.setFixedHeight(thumb_h)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setStyleSheet(f"background: {_SURFACE_2}; border: 1px solid {_BORDER_LIGHT}; border-radius: 12px;")
        layout.addWidget(self.preview)

        # Badges row（把分类胶囊与重复胶囊并排放一行，既省纵向空间又不会把文件名挤出卡片底部）
        badge_row = QHBoxLayout()
        badge_row.setContentsMargins(0, 0, 0, 0)
        badge_row.setSpacing(6)

        badge_text = LABELS.get(file.category, LABELS["other"])[0]
        fg, bg = _badge_colors(file.category)
        badge = QLabel(badge_text)
        badge.setStyleSheet(
            f"color: {fg}; background: {bg}; border: 1px solid transparent; border-radius: 11px; "
            "padding: 2px 10px; font-size: 11px; font-weight: 600;"
        )
        self._badge_label = badge
        badge_row.addWidget(badge)

        if dup_count > 1:
            dup_bg, dup_fg = duplicate_badge_colors()
            dup_badge = QLabel(f"重复 ×{dup_count}")
            dup_badge.setStyleSheet(
                f"color: {dup_fg}; background: {dup_bg}; border: 1px solid transparent; border-radius: 11px;"
                "padding: 2px 10px; font-size: 11px; font-weight: 600;"
            )
            dup_badge.setToolTip("内容相同的副本数量（同组留一份即可）")
            self._dup_badge = dup_badge
            badge_row.addWidget(dup_badge)

        badge_row.addStretch()
        layout.addLayout(badge_row)

        # File name (elided)
        name = _ElidedFileLabel(file.file_name, font_px=font_px)
        name.setToolTip(file.absolute_path)
        self._name_label = name
        layout.addWidget(name)

        # 更新时间
        try:
            mt = datetime.fromtimestamp(file.modified_at)
            time_text = f"{mt.year % 100}年{mt.month}月更新"
        except (OSError, ValueError, OverflowError):
            time_text = ""
        time_label = QLabel(time_text)
        time_label.setObjectName("Caption")
        time_label.setToolTip(f"{file.relative_path}\n{time_text}")
        time_label.setStyleSheet(
            f"color: {_TEXT_TERTIARY}; font-size: 11px; font-weight: 400; background: transparent; border: 0;"
        )
        self._time_label = time_label
        time_label.setMaximumHeight(16)
        layout.addWidget(time_label)

        if file.preview_path and Path(file.preview_path).exists():
            self.set_preview(file.preview_path)
        else:
            self._show_placeholder()

    def _show_placeholder(self):
        from .styles import _SURFACE_2, _TEXT_TERTIARY
        if self.file.preview_status == "pending":
            skeleton = _SkeletonPlaceholder()
            skeleton.setMinimumHeight(100)
            self.preview.hide()
            layout = self.layout()
            layout.insertWidget(0, skeleton)
            self._skeleton = skeleton
            return
        if self.file.category == "psd":
            text = "PSD"
        else:
            text = self.file.extension.upper().lstrip(".") or "FILE"
        self.preview.setText(text)
        self.preview.setStyleSheet(
            f"background: {_SURFACE_2}; border: 1px solid transparent; border-radius: 12px; color: {_TEXT_TERTIARY};"
            " font-size: 17px; font-weight: 600;"
        )

    def set_preview(self, preview_path: str | None):
        if hasattr(self, "_skeleton"):
            self._skeleton.hide()
            self._skeleton.deleteLater()
            del self._skeleton
            self.preview.show()

        w, h = (280, 188) if self.large else (196, 118)
        pixmap = _card_pixmap(preview_path, w, h) if preview_path else None
        if pixmap is not None:
            self.preview.setPixmap(pixmap)
            self.preview.setStyleSheet("background: transparent; border: 1px solid transparent; border-radius: 12px;")
        else:
            self._show_placeholder()

    def update_theme(self):
        from .styles import _SURFACE_2, _TEXT_TERTIARY
        if self._name_label:
            self._name_label.update()
        if self._time_label:
            self._time_label.setStyleSheet(
                f"color: {_TEXT_TERTIARY}; font-size: 11px; font-weight: 400; background: transparent; border: 0;"
            )
        if self._badge_label:
            fg, bg = _badge_colors(self.file.category)
            self._badge_label.setStyleSheet(
                f"color: {fg}; background: {bg}; border: 1px solid transparent; border-radius: 11px; "
                "padding: 2px 10px; font-size: 11px; font-weight: 600;"
            )
        if self._dup_badge:
            dup_bg, dup_fg = duplicate_badge_colors()
            self._dup_badge.setStyleSheet(
                f"color: {dup_fg}; background: {dup_bg}; border: 1px solid transparent; border-radius: 11px;"
                "padding: 2px 10px; font-size: 11px; font-weight: 600;"
            )
        if hasattr(self, "preview") and self.preview and self.preview.pixmap().isNull():
            self.preview.setStyleSheet(
                f"background: {_SURFACE_2}; border: 1px solid transparent; border-radius: 12px; "
                f"color: {_TEXT_TERTIARY}; font-size: 17px; font-weight: 600;"
            )


# Each slot includes the gutter. Qt centers the item's narrower rectangle in the slot.
_CARD_GUTTER = 10


class _FileCardDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        slot = self.parent().gridSize()
        if slot.isValid():
            return slot - QSize(_CARD_GUTTER, _CARD_GUTTER)
        return super().sizeHint(option, index)


class DragFileList(QListWidget):
    viewportResized = Signal()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.viewportResized.emit()

    def mimeData(self, items):
        mime = QMimeData()
        urls = []
        for item in items:
            path = item.data(_PATH_ROLE)
            if path:
                urls.append(QUrl.fromLocalFile(path))
        if urls:
            mime.setUrls(urls)
        return mime


_PREVIEW_STAGE_BG = "#101013"
_PREVIEW_STAGE_RADIUS = 12


class _QuickPreviewDialog(QDialog):
    """预览窗：空格或 Esc 关闭，手感对齐 QuickLook。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        from .styles import _BORDER, _CARD_BG
        # 同上：QDialog 选择器匹配不到子类，必须用 objectName 定位
        self.setObjectName("AppDialog")
        self.setStyleSheet(
            f"QDialog#AppDialog {{ background: {_CARD_BG}; "
            f"border: 1px solid {_BORDER}; border-radius: 16px; }}"
        )

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Escape):
            self.accept()
            return
        super().keyPressEvent(event)


class FileLibraryPage(QWidget):
    scanCompleted = Signal()

    def __init__(self, repository: Repository, thread_pool, parent=None, *, lightweight: bool = False):
        super().__init__(parent)
        self.repository = repository
        self.thread_pool = thread_pool
        # 库在机械盘 / 网络盘上时把并发压下来（固态盘仍是 4）：
        # 4 个线程同时随机读 PSD 会把磁盘队列塞满，界面线程连刷新列表都要排队，
        # 表现就是「整个程序都卡」。判断依据与参数见 perf.py。
        self._lightweight = lightweight
        self._profile = profile_for(repository.get_root_directory() or Path.home(), lightweight)
        self._preview_pool = QThreadPool(self)
        self._preview_pool.setMaxThreadCount(self._profile.threads)
        self._preview_queue: dict[int, FileRecord] = {}
        self._pending_range: tuple[int, int] | None = None
        self._force_render = True
        self._dispatched_rows: set[int] = set()
        self.current_filter = "all"
        self.product_folder: str | None = None
        self.current_files: list[FileRecord] = []
        self._row_by_id: dict[int, int] = {}
        self._refresh_epoch = 0
        self._scan_running = False
        self._preview_dialog: QDialog | None = None
        self._dup_counts: dict[str, int] = {}
        self._dup_sizes: dict[str, int] = {}
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(250)
        self._search_timer.timeout.connect(self.refresh_files)

        # 滚动期间不读盘：停稳一小会儿再实例化卡片、再派发预览任务。
        # 机械盘上这是体感差别最大的一处——手指还在滚轮上时，磁盘一次都不碰。
        self._render_timer = QTimer(self)
        self._render_timer.setSingleShot(True)
        self._render_timer.timeout.connect(self._apply_pending_range)
        self._dispatch_timer = QTimer(self)
        self._dispatch_timer.setSingleShot(True)
        self._dispatch_timer.timeout.connect(self._flush_preview_queue)

        # 滚动进度气泡自动淡出计时器（滚动停止 1.2s 后自动隐藏，不遮挡右下角卡片）
        self._pos_hint_timer = QTimer(self)
        self._pos_hint_timer.setSingleShot(True)
        self._pos_hint_timer.setInterval(1200)
        self._pos_hint_timer.timeout.connect(self._hide_pos_hint)

        self._build_ui()
        self._load_root()
        self._search_shortcut = QShortcut(QKeySequence("Ctrl+K"), self)
        self._search_shortcut.activated.connect(self._focus_search)
        self._select_all_shortcut = QShortcut(QKeySequence("Ctrl+A"), self)
        self._select_all_shortcut.activated.connect(self._select_all)
        QApplication.instance().installEventFilter(self)

    def _hide_pos_hint(self):
        if hasattr(self, "pos_hint") and self.pos_hint is not None:
            self.pos_hint.hide()

    def _focus_search(self):
        self.search.setFocus()
        self.search.selectAll()

    def _refresh_path_icon(self):
        from .styles import _TEXT_TERTIARY
        self._path_icon.setPixmap(painted_icon("folder", _TEXT_TERTIARY, 14).pixmap(14, 14))

    def _select_all(self):
        if not self.isVisible():
            return
        if isinstance(QApplication.focusWidget(), QLineEdit):
            return
        self.file_list.selectAll()

    def _selected_paths(self) -> list[str]:
        return [
            path for path in (
                item.data(_PATH_ROLE) for item in self.file_list.selectedItems()
            ) if path
        ]

    def _on_selection_changed(self):
        selected = self.file_list.selectedItems()
        count = len(selected)
        if count == 1:
            file = self._file_for_item(selected[0])
            if file:
                label = LABELS.get(file.category, LABELS["other"])[0]
                self.status.setText(f"{label} · {file.file_name} · {file.size_bytes / 1024 / 1024:.1f} MB")
        elif count > 1:
            self.status.setText(
                f"已选中 {count} 个素材 · 右键批量复制路径 · 可直接拖到聊天窗口发送（Ctrl+A 全选）"
            )

    def closeEvent(self, event):
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
        super().closeEvent(event)

    def refresh_theme(self):
        """刷新主题相关的样式（保持与全局 QSS 对齐，不再用内联样式破坏搜索框和筛选按钮）。"""
        self.empty_state.refresh_theme()
        from .styles import _TEXT_TERTIARY, get_theme
        if hasattr(self, "_search_icon_action"):
            self._search_icon_action.setIcon(painted_icon("search", _TEXT_TERTIARY, 16))
        if hasattr(self, "_path_icon"):
            self._refresh_path_icon()
        if hasattr(self, "pos_hint") and self.pos_hint is not None:
            bg = "rgba(28, 33, 46, 0.92)" if get_theme() == "dark" else "rgba(15, 23, 42, 0.86)"
            self.pos_hint.setStyleSheet(
                f"background: {bg}; color: #FFFFFF; border: 1px solid rgba(255,255,255,0.14);"
                "border-radius: 12px; padding: 4px 12px; font-size: 12px; font-weight: 600;"
            )
        if hasattr(self, "search"):
            self.search.style().unpolish(self.search)
            self.search.style().polish(self.search)
        if hasattr(self, "_page_header"):
            self._page_header.refresh_theme()
        from .studio_kit import refresh_btn_icons
        refresh_btn_icons(self)
        if hasattr(self, "filter_buttons"):
            self._refresh_filter_icons()
            for btn in self.filter_buttons.values():
                btn.style().unpolish(btn)
                btn.style().polish(btn)
        # 刷新已实例化的卡片样式，无需重新清空查库
        for row in range(self.file_list.count()):
            item = self.file_list.item(row)
            if item is not None:
                card = self.file_list.itemWidget(item)
                if isinstance(card, FileCard):
                    card.update_theme()

    def _preview_target(self) -> str | None:
        if self._preview_dialog is not None and self._preview_dialog.isVisible():
            return None
        item = self.file_list.currentItem()
        if item is None or not item.isSelected():
            selected = self.file_list.selectedItems()
            item = selected[0] if selected else None
        if item is None:
            viewport = self.file_list.viewport()
            pos = viewport.mapFromGlobal(QCursor.pos())
            if viewport.rect().contains(pos):
                item = self.file_list.itemAt(pos)
        if item is not None:
            path = item.data(_PATH_ROLE) or item.data(Qt.ItemDataRole.UserRole)
            if isinstance(path, str) and Path(path).exists():
                return path
        return None

    def eventFilter(self, obj, event):
        try:
            if (
                event.type() == QEvent.Type.KeyPress
                and event.key() == Qt.Key.Key_Space
                and not (
                    event.modifiers() & (
                        Qt.KeyboardModifier.ControlModifier
                        | Qt.KeyboardModifier.AltModifier
                        | Qt.KeyboardModifier.MetaModifier
                    )
                )
                and self.isVisible()
                and not isinstance(obj, QLineEdit)
                and not isinstance(QApplication.focusWidget(), QLineEdit)
            ):
                path = self._preview_target()
                if path:
                    self._invoke_quicklook(path)
                    return True
        except Exception:
            pass
        return False

    def _invoke_quicklook(self, path: str):
        if self._try_quicklook(path):
            return
        self._fallback_preview(path)

    def _try_quicklook(self, path: str) -> bool:
        try:
            import ctypes
            import ctypes.wintypes as wintypes
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.CreateFileW.restype = wintypes.HANDLE
            kernel32.CreateFileW.argtypes = [
                wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
            ]
            kernel32.WriteFile.argtypes = [
                wintypes.HANDLE, wintypes.LPCVOID, wintypes.DWORD,
                ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID,
            ]
            kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
            handle = kernel32.CreateFileW(
                r"\\.\pipe\QuickLook.ClientApi",
                0x40000000,
                0, None,
                3,
                0, None,
            )
            if handle == wintypes.HANDLE(-1).value:
                return False
            data = path.encode("utf-16-le") + b"\x00\x00"
            written = wintypes.DWORD()
            kernel32.WriteFile(handle, data, len(data), ctypes.byref(written), None)
            kernel32.CloseHandle(handle)
            return True
        except Exception:
            return False

    @staticmethod
    def _load_pixmap(path: str | None, box: tuple[int, int], upscale: bool = True) -> QPixmap | None:
        """按目标尺寸解码，而不是「先解整张原图、再缩小」。

        QPixmap(path) 会把 6000px 的 JPG 完整解码进内存（一两秒，界面直接假死），
        之后才缩到 860px。改成给 QImageReader 设目标尺寸，解码器只解需要的那一份，
        大图预览从「秒级卡顿」降到「百毫秒级」；JPEG 还能走 1/2、1/4 的降采样解码。
        """
        if not path or not Path(path).exists():
            return None
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        size = reader.size()
        if not size.isValid() or size.width() <= 0 or size.height() <= 0:
            return None
        factor = min(box[0] / size.width(), box[1] / size.height())
        if not upscale and factor >= 1.0:
            image = reader.read()
        else:
            reader.setScaledSize(QSize(
                max(1, round(size.width() * factor)),
                max(1, round(size.height() * factor)),
            ))
            image = reader.read()
        if image.isNull():
            return None
        return QPixmap.fromImage(image)

    def _preview_pixmap(self, file_record: FileRecord, box: tuple[int, int]) -> QPixmap | None:
        if file_record.category == "image" and file_record.extension.lower() != ".svg":
            pixmap = self._load_pixmap(file_record.absolute_path, box)
            if pixmap is not None:
                return pixmap
        return self._load_pixmap(file_record.preview_path, box, upscale=False)

    def _fallback_preview(self, path: str):
        file_record = next((f for f in self.current_files if f.absolute_path == path), None)
        if file_record is None:
            return

        dlg = _QuickPreviewDialog(self)
        dlg.setWindowTitle(file_record.file_name)
        dlg.setMinimumSize(640, 520)
        dlg.resize(900, 660)
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(20, 20, 20, 16)
        lay.setSpacing(12)

        img_label = QLabel()
        img_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        img_label.setMinimumHeight(420)
        img_label.setStyleSheet(
            f"background: {_PREVIEW_STAGE_BG}; border: 1px solid transparent;"
            f"border-radius: {_PREVIEW_STAGE_RADIUS}px;"
            "color: #6B6B78; font-size: 32px; font-weight: 500;"
        )
        pixmap = self._preview_pixmap(file_record, (860, 520))
        if pixmap is not None:
            img_label.setPixmap(pixmap)
        else:
            img_label.setText(file_record.extension.upper().lstrip(".") or "FILE")
        lay.addWidget(img_label, 1)

        info = QLabel(
            f"{file_record.file_name}  ·  {file_record.size_bytes / 1024 / 1024:.1f} MB"
            "  ·  空格 / Esc 关闭"
        )
        info.setObjectName("Caption")
        lay.addWidget(info)

        self._preview_dialog = dlg
        try:
            dlg.exec()
        finally:
            self._preview_dialog = None

    def _build_ui(self):
        from .studio_kit import StudioPageHeader, set_btn_icon

        root = page_body(self, spacing=12)

        # ── 第 1 层：统一图标勋章页头 + 右侧路径胶囊与操作按钮（高密度零浪费） ──
        self._page_header = StudioPageHeader(
            "library",
            "素材库",
            "ASSET LIBRARY",
            "你的视觉资产空间 · 双击打开 · 空格预览 · Ctrl/Shift 多选 · 拖拽卡片直发文件",
            tone="indigo",
        )

        path_chip = QFrame()
        path_chip.setObjectName("PathChip")
        chip_layout = QHBoxLayout(path_chip)
        chip_layout.setContentsMargins(10, 0, 12, 0)
        chip_layout.setSpacing(6)
        self._path_icon = QLabel()
        self._path_icon.setStyleSheet("background: transparent;")
        chip_layout.addWidget(self._path_icon)
        self.location = QLabel("尚未选择文件库")
        self.location.setObjectName("PathText")
        chip_layout.addWidget(self.location)
        self._path_chip = path_chip
        self._refresh_path_icon()
        path_chip.setMaximumWidth(360)
        path_chip.setFixedHeight(34)
        self._page_header.actions_layout.addWidget(path_chip)

        self.change_product_button = QPushButton("更换产品库")
        self.change_product_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.change_product_button.setToolTip("手动指定产品库文件夹（在文件库内选择）")
        self.change_product_button.clicked.connect(self._choose_product_folder)
        self.change_product_button.hide()

        self.scan_button = QPushButton(" 重新扫描")
        set_btn_icon(self.scan_button, "refresh", None, 14)
        self.scan_button.setFixedHeight(34)
        self.scan_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.scan_button.clicked.connect(self.start_scan)
        self._page_header.actions_layout.addWidget(self.scan_button)

        self.change_button = QPushButton(" 更改文件夹")
        self.change_button.setObjectName("PrimaryButton")
        set_btn_icon(self.change_button, "folder", "#FFFFFF", 14)
        self.change_button.setFixedHeight(34)
        self.change_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.change_button.clicked.connect(self.choose_root)
        self._page_header.actions_layout.addWidget(self.change_button)
        root.addWidget(self._page_header)

        # ── 第 2 层：紧凑一体式工具指挥舱（左：图标化分类胶囊 / 右：搜索框 + 计数徽章） ──
        deck = QFrame()
        deck.setObjectName("Card")
        deck_lay = QHBoxLayout(deck)
        deck_lay.setContentsMargins(10, 8, 12, 8)
        deck_lay.setSpacing(10)

        segmented = QFrame()
        segmented.setObjectName("Segmented")
        segmented_layout = QHBoxLayout(segmented)
        segmented_layout.setContentsMargins(4, 4, 4, 4)
        segmented_layout.setSpacing(3)

        self.filter_buttons: dict[str, QPushButton] = {}
        self._filter_icons = {
            "all": "grid",
            "psd": "layers",
            "source": "file",
            "products": "bottle",
            "image": "image",
            "recent": "clock",
            "duplicates": "copy",
        }
        filter_specs = [
            ("all",        " 全部",   "全部素材（图片+源文件）"),
            ("psd",        " PSD",    "PSD 源文件"),
            ("source",     " 源文件", "AI / CDR / EPS 等矢量与工程源文件"),
            ("products",   " 产品库", "产品库文件夹（劲牌产品PNG）"),
            ("image",      " 图片",   "输出图片"),
            ("recent",     " 最近",   "最近 30 天修改的文件"),
            ("duplicates", " 重复",   "内容相同的重复素材（按内容签名比对，需先扫描一次）"),
        ]
        for key, label, tip in filter_specs:
            button = QPushButton(label)
            button.setObjectName("FilterButton")
            button.setCheckable(True)
            button.setIconSize(QSize(13, 13))
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setToolTip(tip)
            button.clicked.connect(lambda _checked, value=key: self.set_filter(value))
            self.filter_buttons[key] = button
            if key == "products":
                button.hide()
            else:
                segmented_layout.addWidget(button)

        deck_lay.addWidget(segmented)
        deck_lay.addStretch(1)

        self.status = QLabel("")
        self.status.setObjectName("Caption")
        deck_lay.addWidget(self.status)

        self.search = QLineEdit()
        self.search.setObjectName("SearchField")
        self.search.setPlaceholderText("搜索文件名、文件夹或扩展名…")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(230)
        self.search.setMaximumWidth(340)
        self.search.setFixedHeight(34)
        self._search_icon_action = self.search.addAction(
            painted_icon("search", _TEXT_TERTIARY, 15),
            QLineEdit.ActionPosition.LeadingPosition,
        )
        self.search.textChanged.connect(self._schedule_refresh)
        deck_lay.addWidget(self.search, 1)

        kbd_hint = QLabel("Ctrl K")
        kbd_hint.setObjectName("Kbd")
        deck_lay.addWidget(kbd_hint)

        root.addWidget(deck)

        # ── File card grid ──
        self.file_list = DragFileList()
        self.file_list.setViewMode(QListWidget.ViewMode.IconMode)
        self.file_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.file_list.setUniformItemSizes(True)
        self.file_list.setSpacing(0)
        self.file_list.setStyleSheet("QListWidget::item { margin: 0; }")
        self.file_list.setItemDelegate(_FileCardDelegate(self.file_list))
        # Reserve the scrollbar lane once so Qt wraps at the measured viewport width.
        self.file_list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.file_list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self._grid_timer = QTimer(self)
        self._grid_timer.setSingleShot(True)
        self._grid_timer.timeout.connect(self._update_grid)
        self.file_list.viewportResized.connect(lambda: self._grid_timer.start(0))
        self.file_list.setIconSize(QSize(1, 1))
        self.file_list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.file_list.setDragEnabled(True)
        self.file_list.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        self.file_list.setDefaultDropAction(Qt.DropAction.CopyAction)
        self.file_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.file_list.customContextMenuRequested.connect(self._show_context_menu)
        self.file_list.verticalScrollBar().valueChanged.connect(lambda _v: self._render_visible(show_hint=True))
        self._cols = 1
        self._mat_first: int | None = None
        self._mat_last = 0
        self._pending_previews = 0
        self.file_list.itemDoubleClicked.connect(self._open_item)
        self.file_list.itemSelectionChanged.connect(self._on_selection_changed)
        root.addWidget(self.file_list, 1)
        self.empty_state = EmptyStatePanel("folder")
        self.empty_state.action_button.clicked.connect(self._on_empty_action)
        self.empty_state.hide()
        root.addWidget(self.empty_state, 1)

        self.filter_buttons["all"].setChecked(True)
        self._refresh_filter_icons()
        self._update_grid()

    def _refresh_filter_icons(self):
        from .styles import _ACCENT, _TEXT_TERTIARY
        for key, btn in self.filter_buttons.items():
            ic_name = getattr(self, "_filter_icons", {}).get(key, "file")
            color = _ACCENT if btn.isChecked() else _TEXT_TERTIARY
            btn.setIcon(painted_icon(ic_name, color, 13))

    # ── Grid system ──
    def showEvent(self, event):
        super().showEvent(event)
        self._grid_timer.start(0)

    def _update_grid(self):
        width = self.file_list.viewport().width()
        if width <= 0:
            return
        large = self.current_filter == "products"
        min_width = 280 if large else 220
        item_height = 304 if large else 222
        # IconMode wraps a slot that lands exactly on the right boundary.
        usable = max(1, width - 1)
        self._cols = max(1, usable // (min_width + _CARD_GUTTER))
        slot = QSize(usable // self._cols, item_height + _CARD_GUTTER)
        if slot != self.file_list.gridSize():
            self.file_list.setGridSize(slot)
        self._render_visible()

    # ── Data loading ──
    def _set_location_badge(self, raw_path: str | None, *, connected: bool = True) -> None:
        if not raw_path:
            self.location.setText("未连接素材目录")
            self._path_chip.setToolTip("尚未选择文件库，点击右侧「更改文件夹」指定你的设计素材目录")
            return
        full = str(raw_path)
        display = full if connected else f"{full}（未连接）"
        elided = self.location.fontMetrics().elidedText(
            display, Qt.TextElideMode.ElideMiddle, 290
        )
        self.location.setText(elided)
        self._path_chip.setToolTip(
            full if connected else f"{full}（当前未连接，点击右侧「更改文件夹」重新指定）"
        )

    def _load_root(self):
        self.repository.migrate_library_root(DEFAULT_ROOT)
        root = self.repository.get_root_directory()
        if root and Path(root).exists():
            self._set_location_badge(str(root), connected=True)
            self.start_scan()
        elif root:
            self._set_location_badge(str(root), connected=False)
            self.status.setText("当前文件库路径不可访问，请插上移动硬盘或点「更改文件夹」选择新位置")
        else:
            self._set_location_badge(None)
            self.status.setText("首次使用请点击右上角「更改文件夹」选择你的设计素材目录")
        self._update_empty_state()

    def _on_empty_action(self):
        if self.search.text().strip():
            self.search.clear()
        elif self.current_filter != "all":
            self.set_filter("all")
        else:
            self.choose_root()

    def _update_empty_state(self):
        self.status.setVisible(
            bool(self.current_files) or self._scan_running
            or self.status.text().startswith("扫描失败")
        )
        if self.current_files:
            self.file_list.show()
            self.empty_state.hide()
            return
        root = self.repository.get_root_directory()
        if self._scan_running:
            title = "正在建立素材索引"
            detail = "扫描完成后，图片与设计源文件会出现在这里。"
            action = ""
        elif not root:
            title = "连接你的设计素材"
            detail = "选择存放 PSD、图片和设计源文件的目录，工作台会为你建立可搜索的素材库。"
            action = "选择素材目录"
        elif not Path(root).exists():
            title = "素材目录暂时不可访问"
            detail = "检查移动硬盘或网络盘是否已连接，也可以重新指定目录。"
            action = "更改目录"
        elif self.search.text().strip():
            title = "没有匹配的素材"
            detail = "试试简化关键词，或清除搜索后浏览全部素材。"
            action = "清除搜索"
        elif self.current_filter != "all":
            title = "当前分类还没有素材"
            detail = "切换到全部素材，或选择其他包含设计文件的目录。"
            action = "查看全部"
        else:
            title = "目录中还没有可展示的素材"
            detail = "确认选择了正确目录；新增图片或设计源文件后，可以重新扫描。"
            action = "更改目录"
        self.empty_state.set_content(title, detail, action)
        self.empty_state.action_button.setVisible(bool(action))
        self.file_list.hide()
        self.empty_state.show()

    def _detect_product_folder(self):
        root = self.repository.get_root_directory()
        self.product_folder = self.repository.find_product_folder(root) if root else None

    def _choose_product_folder(self):
        from .styles import _ACCENT_LIGHT, _BORDER, _CARD_BG, _TEXT_PRIMARY, _TEXT_TERTIARY
        root = self.repository.get_root_directory()
        if not root:
            QMessageBox.information(self, "提示", "先选择文件库文件夹")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("更换产品库文件夹")
        dialog.setMinimumWidth(420)
        # 修复原先 `{_ACCENT}14` 被 Qt 解析为 #AARRGGBB 亮绿色的 Bug，改用标准 rgba token
        dialog.setStyleSheet(f"""
            QDialog {{ background: {_CARD_BG}; border: 1px solid {_BORDER}; border-radius: 16px; }}
            QLabel {{ color: {_TEXT_PRIMARY}; font-size: 14px; background: transparent; }}
            QListWidget {{
                background: {_CARD_BG}; border: 1px solid {_BORDER};
                border-radius: 12px; padding: 4px;
            }}
            QListWidget::item {{ border: 1px solid transparent; border-radius: 8px; padding: 8px 12px; }}
            QListWidget::item:selected {{ background: {_ACCENT_LIGHT}; color: {_TEXT_PRIMARY}; }}
            QPushButton {{ border: 1px solid {_BORDER}; border-radius: 10px; padding: 8px 16px; font-size: 13px; }}
        """)
        layout = QVBoxLayout(dialog)
        layout.setSpacing(12)
        tip = QLabel("选择要作为产品库的文件夹（手动指定优先于自动识别）：")
        tip.setWordWrap(True)
        layout.addWidget(tip)

        folder_list = QListWidget()
        current = self.product_folder
        root_path = Path(root)
        try:
            subdirs = sorted(
                (entry.name for entry in os.scandir(root_path) if entry.is_dir()),
                key=lambda name: name.lower(),
            )
        except OSError:
            subdirs = []
        for name in subdirs:
            item = QListWidgetItem(name)
            item.setData(Qt.ItemDataRole.UserRole, name)
            item.setToolTip(str(root_path / name))
            folder_list.addItem(item)
            if current and not os.path.isabs(current) and current == name:
                folder_list.setCurrentItem(item)
        layout.addWidget(folder_list)

        if current:
            hint = QLabel(f"当前产品库：{current}")
            hint.setObjectName("Muted")
            hint.setStyleSheet(f"color: {_TEXT_TERTIARY}; font-size: 12px;")
            layout.addWidget(hint)

        buttons = QHBoxLayout()
        auto_button = QPushButton("自动识别")
        auto_button.setToolTip("清除手动指定，恢复为自动识别名字含「产品」的文件夹")
        auto_button.clicked.connect(lambda: self._apply_product_folder(None, dialog))
        buttons.addWidget(auto_button)
        browse_other = QPushButton("浏览其他目录…")
        browse_other.setToolTip("直接选择电脑上任意位置的产品图文件夹")
        browse_other.clicked.connect(lambda: self._browse_external_product_folder(dialog))
        buttons.addWidget(browse_other)
        buttons.addStretch()
        cancel_button = QPushButton("取消")
        cancel_button.clicked.connect(dialog.reject)
        buttons.addWidget(cancel_button)
        ok_button = QPushButton("确定")
        ok_button.setObjectName("PrimaryButton")
        ok_button.clicked.connect(
            lambda: self._apply_product_folder(
                folder_list.currentItem().data(Qt.ItemDataRole.UserRole) if folder_list.currentItem() else None,
                dialog,
            )
        )
        buttons.addWidget(ok_button)
        layout.addLayout(buttons)
        dialog.exec()

    def _browse_external_product_folder(self, dialog):
        selected = QFileDialog.getExistingDirectory(self, "选择产品库文件夹")
        if selected:
            self._apply_product_folder(selected, dialog)

    def _apply_product_folder(self, folder_ref, dialog):
        self.repository.set_product_folder(folder_ref)
        if folder_ref and os.path.isabs(str(folder_ref)):
            self.repository.set_setting("product_library_root", str(folder_ref))
        dialog.accept()
        self._detect_product_folder()
        if self.current_filter == "products":
            self.refresh_files()
        else:
            self.set_filter("products")

    def choose_root(self):
        selected = QFileDialog.getExistingDirectory(self, "选择文件库根目录")
        if not selected:
            return
        blocked = _blocked_root_name(Path(selected))
        if blocked:
            QMessageBox.warning(
                self,
                "不能选择这个位置",
                f"「{blocked}」里的文件太多太杂，直接扫描会把程序卡死。\n\n"
                "请新建一个专门的文件库文件夹（例如 E:\\电商视觉工作台），"
                "只把 PSD源文件、输出图片、工单文件放进去，再选择它。",
            )
            return
        self.repository.set_root_directory(selected)
        self._set_location_badge(str(selected), connected=True)
        self._detect_product_folder()
        win = self.window()
        if hasattr(win, "refresh_drive_widget"):
            win.refresh_drive_widget()
        self.start_scan()

    def start_scan(self):
        root = self.repository.get_root_directory()
        if not root or not Path(root).exists():
            self.choose_root()
            return
        self._apply_profile(root)
        self._scan_running = True
        self._update_empty_state()
        self.scan_button.setEnabled(False)
        self.status.setText("扫描中…")
        worker = ScanWorker(root, self.repository)
        worker.signals.progress.connect(self._on_scan_progress)
        worker.signals.finished.connect(self.scan_finished)
        worker.signals.failed.connect(self.scan_failed)
        self.thread_pool.start(worker)

    def _on_scan_progress(self, current: int, total: int):
        try:
            self.status.setText(f"扫描 {current}/{total}")
        except RuntimeError:
            pass

    def set_lightweight(self, enabled: bool):
        self._lightweight = enabled
        self._apply_profile(self.repository.get_root_directory() or Path.home())

    def _apply_profile(self, root) -> None:
        """换库/换盘后重新判断介质：从固态换到机械盘时自动降并发，反之恢复。"""
        profile = profile_for(root, self._lightweight)
        if profile == self._profile:
            return
        self._profile = profile
        self._preview_pool.setMaxThreadCount(profile.threads)

    def scan_finished(self, _ids):
        self._scan_running = False
        self.scan_button.setEnabled(True)
        self.status.setText("扫描完成")
        self.repository.clear_screenshot_entries()
        self._detect_product_folder()
        self.refresh_files()
        self.scanCompleted.emit()

    def scan_failed(self, message: str):
        self._scan_running = False
        self.scan_button.setEnabled(True)
        self.status.setText(f"扫描失败：{message}")
        self._update_empty_state()

    def set_filter(self, key: str):
        if key == "products" and not self.product_folder:
            QMessageBox.information(
                self,
                "没有产品库",
                "未找到产品库文件夹。\n\n请在文件库根目录下建一个名字含「产品」的文件夹（如：劲牌产品PNG），\n点「重新扫描」后这里就会出现产品库。",
            )
            self.filter_buttons["all"].setChecked(True)
            return
        self.current_filter = key
        for name, button in self.filter_buttons.items():
            button.setChecked(name == key)
        self._refresh_filter_icons()
        self.refresh_files()

    def _schedule_refresh(self):
        self._search_timer.start()

    def refresh_files(self):
        epoch = self._refresh_epoch + 1
        self._refresh_epoch = epoch
        self._preview_pool.clear()
        self._preview_queue.clear()
        self._pending_range = None
        self._force_render = True
        self._pending_previews = 0
        self._dispatched_rows.clear()
        text = self.search.text()
        self._dup_counts = {}
        self._dup_sizes = {}
        if self.current_filter == "duplicates":
            matched = self.repository.find_duplicate_files()
            if text:
                needle = text.lower()
                matched = [
                    f for f in matched
                    if needle in f.file_name.lower()
                    or needle in f.relative_path.lower()
                    or needle in f.extension.lower()
                ]
            for file in matched:
                if file.content_hash:
                    hash_key = file.content_hash
                    self._dup_counts[hash_key] = self._dup_counts.get(hash_key, 0) + 1
                    self._dup_sizes[hash_key] = file.size_bytes
        elif self.current_filter == "products":
            matched = self.repository.list_files_in_folder(self.product_folder, text)
        elif text:
            matched = self.repository.search_files(text, self.current_filter)
        else:
            matched = self.repository.list_files(self.current_filter)

        self.current_files = matched
        self.file_list.clear()
        self._mat_first = None
        self._mat_last = 0
        self._row_by_id = {
            file.id: row for row, file in enumerate(self.current_files) if file.id is not None
        }
        self.file_list.setUpdatesEnabled(False)
        for file in self.current_files:
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, file.id)
            item.setData(_PATH_ROLE, file.absolute_path)
            self.file_list.addItem(item)
        self.file_list.setUpdatesEnabled(True)

        total = len(self.current_files)
        if total == 0:
            self._hide_pos_hint()
        if self.current_filter == "duplicates":
            if total == 0:
                self.status.setText("没有发现重复素材（若刚升级，先点一次「重新扫描」生成内容签名）")
            else:
                groups, redundant = self.repository.count_duplicate_groups()
                redundant_bytes = sum(
                    (count - 1) * self._dup_sizes.get(hash_key, 0)
                    for hash_key, count in self._dup_counts.items() if count > 1
                )
                self.status.setText(
                    f"发现 {groups} 组重复 · 当前显示 {total} 个 · "
                    f"每组留一份可省约 {redundant_bytes / 1024 / 1024:.0f} MB"
                    f"（共 {redundant} 个多余副本）"
                )
        elif self.current_filter == "products":
            if total == 0:
                self.status.setText("产品库是空的，把产品图放进文件夹后点「重新扫描」")
            else:
                self.status.setText(f"产品库 · {total} 个产品")
        elif total == 0:
            self.status.setText("文件库是空的，把设计文件放进文件夹后点「重新扫描」")
        else:
            self.status.setText(f"共 {total} 个文件")
        self._update_empty_state()
        self._grid_timer.start(0)

    def _render_visible(self, show_hint: bool = False):
        """按实际行高和像素滚动位置加载视口及其附近的卡片。"""
        try:
            if not self.current_files:
                self._hide_pos_hint()
                return
            total = len(self.current_files)
            sb = self.file_list.verticalScrollBar()
            vp_h = self.file_list.viewport().height()
        except RuntimeError:
            return
        cols = max(1, self._cols)
        pitch = max(1, self.file_list.gridSize().height())
        offset = sb.value()
        buffer_rows = 2
        first = max(0, offset // pitch - buffer_rows) * cols
        last = min(total, ((offset + vp_h + pitch - 1) // pitch + buffer_rows) * cols)
        # 首屏必须立刻出卡片；滚动过程中则先记下范围，停稳后再实例化。
        # 每滚一格就重建上百个卡片控件 + 触发一批磁盘读取，是滚动卡顿的主因。
        self._pending_range = (first, last)
        if self._force_render:
            self._force_render = False
            self._apply_pending_range()
        else:
            self._render_timer.start(self._profile.scroll_delay_ms)

        # 只有真正发生滚动且内容超过一屏时才浮出进度提示，并在 1.2s 后自动隐藏
        if show_hint and sb.maximum() > 0:
            pct = int(sb.value() / sb.maximum() * 100)
            if not hasattr(self, "pos_hint") or self.pos_hint is None:
                from .styles import get_theme
                vp = self.file_list.viewport()
                self.pos_hint = QLabel(vp)
                bg = "rgba(28, 33, 46, 0.92)" if get_theme() == "dark" else "rgba(15, 23, 42, 0.86)"
                self.pos_hint.setStyleSheet(
                    f"background: {bg}; color: #FFFFFF; border: 1px solid rgba(255,255,255,0.14);"
                    "border-radius: 12px; padding: 4px 12px; font-size: 12px; font-weight: 600;"
                )
                self.pos_hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            self.pos_hint.setText(f"{pct}% · 共 {total} 个")
            self.pos_hint.adjustSize()
            vp = self.file_list.viewport()
            self.pos_hint.move(
                vp.width() - self.pos_hint.width() - 16,
                vp.height() - self.pos_hint.height() - 16,
            )
            self.pos_hint.raise_()
            self.pos_hint.show()
            self._pos_hint_timer.start()

    def _apply_pending_range(self):
        """把滚动时暂存的可视范围真正实例化出来。"""
        if self._pending_range is None:
            return
        first, last = self._pending_range
        self._pending_range = None
        self._materialize_range(first, last)

    def _materialize_range(self, first: int, last: int):
        total = len(self.current_files)
        self.file_list.setUpdatesEnabled(False)
        try:
            for row in range(first, last):
                item = self.file_list.item(row)
                if item is None:
                    continue
                if self.file_list.itemWidget(item) is None:
                    self._materialize_row(row)
            if self._mat_first is not None:
                for row in range(self._mat_first, min(self._mat_last, total)):
                    if first <= row < last:
                        continue
                    item = self.file_list.item(row)
                    if item is None:
                        continue
                    w = self.file_list.itemWidget(item)
                    if w is not None:
                        self.file_list.removeItemWidget(item)
                        w.deleteLater()
        finally:
            self.file_list.setUpdatesEnabled(True)
        self._mat_first, self._mat_last = first, last

    def _materialize_row(self, row: int):
        # 滚动是延迟执行的：期间列表可能被刷新/筛选过，行号越界就直接放弃这一行。
        if row < 0 or row >= len(self.current_files):
            return
        file = self.current_files[row]
        item = self.file_list.item(row)
        if item is None:
            return
        if (
            file.preview_status == "ready"
            and file.preview_path
            and not Path(file.preview_path).exists()
            and file.id is not None
        ):
            self.repository.update_preview(file.id, None, "pending")
            refreshed = self.repository.get_file(file.id)
            if refreshed:
                file = refreshed
                self.current_files[row] = file
        card = FileCard(
            file,
            large=(self.current_filter == "products"),
            dup_count=self._dup_counts.get(file.content_hash or "", 0),
        )
        self.file_list.setItemWidget(item, card)
        if file.preview_status == "pending" and file.id is not None:
            self._queue_preview(row, file)

    def _queue_preview(self, row: int, file: FileRecord) -> None:
        """先排队，等卡片铺完、手停下来再统一派发，避免边建控件边读盘。"""
        self._preview_queue[row] = file
        if not self._dispatch_timer.isActive():
            self._dispatch_timer.start(self._profile.dispatch_delay_ms)

    def _flush_preview_queue(self) -> None:
        if not self._preview_queue:
            return
        queued = list(self._preview_queue.items())
        self._preview_queue.clear()
        for row, file in queued:
            if self._pending_previews >= self._profile.threads * 6:
                break
            self._try_dispatch_preview(row, file)

    def _try_dispatch_preview(self, row: int, file: FileRecord) -> bool:
        if row in self._dispatched_rows or self._pending_previews >= self._profile.threads * 6 or file.id is None:
            return False
        self._dispatched_rows.add(row)
        self._pending_previews += 1
        epoch = self._refresh_epoch
        worker = PreviewWorker(file, self.repository, epoch)
        worker.signals.finished.connect(self.preview_finished)
        worker.signals.failed.connect(lambda _err, e=epoch: self._on_preview_failed(e))
        self._preview_pool.start(worker)
        return True

    def _on_preview_failed(self, epoch: int):
        if epoch != self._refresh_epoch:
            return
        self._pending_previews = max(0, self._pending_previews - 1)
        self._pump_pending_previews()

    def _pump_pending_previews(self):
        """当并发槽位空出时，为当前可见区尚未派发的 pending 卡片补派发预览任务。"""
        if self._mat_first is None or self._pending_previews >= self._profile.threads * 6:
            return
        total = len(self.current_files)
        for row in range(self._mat_first, min(self._mat_last, total)):
            if self._pending_previews >= self._profile.threads * 6:
                break
            if row in self._dispatched_rows:
                continue
            file = self.current_files[row]
            if file.preview_status == "pending" and file.id is not None:
                self._try_dispatch_preview(row, file)

    def preview_finished(self, payload):
        file_id, result, epoch = payload
        if epoch != self._refresh_epoch:
            return
        self._pending_previews = max(0, self._pending_previews - 1)
        if file_id:
            row = self._row_by_id.get(file_id)
            if row is not None and 0 <= row < len(self.current_files):
                updated = replace(
                    self.current_files[row],
                    preview_path=result.path,
                    preview_status=result.status,
                )
                self.current_files[row] = updated
                item = self.file_list.item(row)
                if item is not None:
                    card = self.file_list.itemWidget(item)
                    if isinstance(card, FileCard):
                        card.file = updated
                        card.set_preview(result.path)
        self._pump_pending_previews()

    # ── Card interactions ──
    def _open_item(self, item: QListWidgetItem):
        file = self._file_for_item(item)
        if file:
            open_file(file.absolute_path)

    def _file_for_item(self, item: QListWidgetItem) -> FileRecord | None:
        """优先从内存列表中 O(1) 取记录，避免每次单击卡片都查一次 SQLite。"""
        file_id = item.data(Qt.ItemDataRole.UserRole)
        if file_id is None:
            return None
        row = self._row_by_id.get(file_id)
        if row is not None and 0 <= row < len(self.current_files):
            return self.current_files[row]
        return self.repository.get_file(file_id)

    def _show_context_menu(self, position):
        item = self.file_list.itemAt(position)
        if item is None:
            return
        if not item.isSelected():
            self.file_list.clearSelection()
            item.setSelected(True)
        paths = self._selected_paths()
        if not paths:
            return
        # 直接使用全局 QSS 的 QMenu 样式，修复原先 `{_ACCENT}14` 导致的荧光绿悬停背景
        menu = QMenu(self)
        actions: dict[object, str] = {}
        single = len(paths) == 1
        if single:
            actions[menu.addAction("打开文件")] = "open"
            actions[menu.addAction("在资源管理器中定位")] = "reveal"
            menu.addSeparator()
        actions[menu.addAction(
            "复制完整路径" if single else f"复制 {len(paths)} 个完整路径"
        )] = "copy"
        actions[menu.addAction(
            "复制文件名" if single else f"复制 {len(paths)} 个文件名"
        )] = "copy_name"
        psd_paths = [p for p in paths if Path(p).suffix.lower() in (".psd", ".psb")]
        if psd_paths:
            menu.addSeparator()
            actions[menu.addAction(
                "用 PSD 切组导出分组…" if len(psd_paths) == 1
                else f"用 PSD 切组导出分组（{len(psd_paths)} 个）…"
            )] = "export_groups"
        chosen = menu.exec(self.file_list.mapToGlobal(position))
        action = actions.get(chosen)
        if action == "open":
            open_file(paths[0])
        elif action == "reveal":
            reveal_file(paths[0])
        elif action == "copy":
            QApplication.clipboard().setText("\n".join(paths))
            self.status.setText(f"已复制 {len(paths)} 个完整路径")
        elif action == "copy_name":
            QApplication.clipboard().setText("\n".join(Path(p).name for p in paths))
            self.status.setText(f"已复制 {len(paths)} 个文件名")
        elif action == "export_groups":
            self._open_psd_tool(psd_paths)

    def _open_psd_tool(self, paths: list[str]) -> None:
        window = self.window()
        if hasattr(window, "open_psd_tool"):
            window.open_psd_tool(paths)
            self.status.setText(f"已把 {len(paths)} 个 PSD 送到「PSD 切组」页")
        else:
            QMessageBox.information(
                self, "打不开 PSD 切组",
                "没找到「PSD 切组」页，请从左侧导航手动进入后再拖入文件。",
            )
