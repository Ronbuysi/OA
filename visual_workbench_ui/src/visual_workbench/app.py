from __future__ import annotations

import os
import sys
import tempfile
import traceback
import struct
import zlib
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from . import organizer, psd_text
from .config import database_path
from .repository import Repository
from .ui.main_window import MainWindow
from .ui.splash import StartupSplash
from .ui.wheel import install_wheel_policy



def _place_on_screen(window) -> None:
    """把主窗口摆到主屏正中（并夹在可用区域内），避免多屏/缩放变化后被放到屏幕外。"""
    screen = QApplication.primaryScreen()
    if screen is None:
        return
    geo = screen.availableGeometry()
    width = min(max(window.width(), 1024), max(geo.width(), 1024))
    height = min(max(window.height(), 680), max(geo.height(), 680))
    window.resize(width, height)
    window.move(
        geo.x() + max(0, (geo.width() - width) // 2),
        geo.y() + max(0, (geo.height() - height) // 2),
    )


def _ensure_visible(window) -> None:
    """兜底：启动屏结束后窗口仍不可见（被系统挪到屏幕外、透明度没恢复）时强行拉回主屏。"""
    try:
        if window.windowOpacity() < 0.99:
            window.setWindowOpacity(1.0)
        screen = QApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            rect = window.frameGeometry()
            if not geo.intersects(rect) or rect.width() < 600 or rect.height() < 400:
                _place_on_screen(window)
        if not window.isVisible():
            window.show()
        window.raise_()
        window.activateWindow()
    except RuntimeError:
        pass


def _is_on_screen(window) -> bool:
    screen = QApplication.primaryScreen()
    if screen is None:
        return True
    geo = screen.availableGeometry()
    rect = window.frameGeometry()
    return geo.intersects(rect) and rect.width() >= 600 and rect.height() >= 400


def _watch_window(window, tries: int = 10, interval: int = 500) -> None:
    """启动后持续守护：直到窗口真正落在主屏内（最多 5 秒），再停止。

    只做一次性检查不够——启动屏淡入（opacity 0 → 1）期间 Windows 有时会把
    无边框窗口挪到 (-25600,-25600) 并缩成 159×27，晚一点才发生就检查不到。
    """
    state = {"count": 0}
    timer = QTimer(window)

    def tick() -> None:
        state["count"] += 1
        _ensure_visible(window)
        if _is_on_screen(window) or state["count"] >= tries:
            timer.stop()

    timer.timeout.connect(tick)
    timer.start(interval)
    window._screen_watch_timer = timer
    QTimer.singleShot(interval, tick)


def build_application(argv, data_dir: Path | None = None):
    app = QApplication.instance() or QApplication(argv)
    # 全应用统一滚轮步长：不然列表类控件一格会滚成「一整页」
    install_wheel_policy(app)
    db_path = (data_dir / "workbench.sqlite3") if data_dir else database_path()
    repository = Repository(db_path)
    if data_dir is not None:
        # Keep diagnostics self-contained: smoke checks must never scan the
        # developer's configured image library or use the normal archive path.
        library_dir = data_dir / "library"
        library_dir.mkdir(parents=True, exist_ok=True)
        repository.set_root_directory(library_dir)
        repository.set_setting("product_library_root", str(data_dir / "products"))
        repository.set_archive_dest(str(data_dir / "archive"))
    # 归档目标位置可以在设置页里改，存在 settings 表里
    organizer.set_dest_drive(repository.get_archive_dest())
    psd_text.set_photoshop_exe(repository.get_setting('photoshop_exe', '') or None)
    window = MainWindow(repository)
    return app, window


def packaged_self_test() -> int:
    """Initialize the app, PDF/PSD readers, and close without external data."""
    try:
        with tempfile.TemporaryDirectory(
                prefix="vw-self-test-", ignore_cleanup_errors=True) as folder:
            # ignore_cleanup_errors：关闭窗口后仍可能有排队信号派生出新的读库
            # 任务，sqlite 文件会短暂被占住；Windows 在进程退出时释放句柄，
            # 临时目录留给系统清理即可，不影响自检判定。
            data_dir = Path(folder)
            app, window = build_application(["visual-workbench-self-test"], data_dir)
            from .ui.main_window import NAV_ITEMS
            if window.pages.count() != len(NAV_ITEMS):
                return 2
            required = (
                window.home_page, window.file_page, window.product_page,
                window.organizer_page, window.psd_tool_page, window.psd_text_page,
                window.group_page, window.settings_page,
            )
            if any(page is None for page in required):
                return 3
            if window.windowIcon().isNull():
                return 7
            from psd_tools import PSDImage
            if PSDImage.new("RGB", (4, 4)).size != (4, 4):
                return 8
            pdf_path = data_dir / "smoke.pdf"
            preview_path = data_dir / "smoke.png"
            _write_smoke_pdf(pdf_path)
            from .pdf_render import render_pdf_preview
            render_pdf_preview(pdf_path, preview_path, (80, 60))
            if not preview_path.is_file() or preview_path.stat().st_size == 0:
                return 9
            from datetime import date
            from .performance_draft import ModelConfig
            from .ui.performance_draft_dialog import PerformanceDraftDialog

            draft_dialog = PerformanceDraftDialog(
                date.today().replace(day=1), [], ModelConfig(), lambda _draft: False, window.report_page,
            )
            draft_dialog.reject()
            draft_dialog.deleteLater()

            window.product_page.prepare_shutdown()
            for pool in window._background_pools():
                if not pool.waitForDone(10000):
                    return 4
            for _name, thread in window._running_background_threads():
                thread.wait(10000)
                if thread.isRunning():
                    return 5
            app.processEvents()
            window._remind_timer.stop()
            window.tray.hide()
            window._shutdown_ready = True
            if not window.close():
                return 6
            app.processEvents()
        return 0
    except Exception:
        error_path = Path(tempfile.gettempdir()) / "vw-packaged-self-test-error.log"
        error_path.write_text(traceback.format_exc(), encoding="utf-8")
        return 1


def _write_smoke_pdf(path: Path) -> None:
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 80 60] "
        b"/Resources << >> /Contents 4 0 R >>",
        None,
    ]
    content = b"0 0 1 rg 10 10 60 40 re f\n"
    objects[3] = f"<< /Length {len(content)} >>\nstream\n".encode() + content + b"endstream"
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, body in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(f"{number} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = len(pdf)
    pdf.extend(f"xref\n0 {len(offsets)}\n".encode())
    pdf.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010} 00000 n \n".encode())
    pdf.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\n"
        f"startxref\n{xref}\n%%EOF\n".encode()
    )
    path.write_bytes(pdf)


def should_use_startup_splash(window) -> bool:
    """启动动画默认关闭（速度优先），设置页显式开启后才显示。"""
    return (
        not getattr(window, "lightweight", False)
        and window.repository.get_setting("startup_splash", "0") != "0"
        and os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen"
    )


def main(argv=None):
    args = sys.argv if argv is None else argv
    if "--self-test" in args:
        return packaged_self_test()
    app, window = build_application(args)
    use_splash = should_use_startup_splash(window)
    _place_on_screen(window)
    if use_splash:
        splash = StartupSplash(on_finished=window.reveal_with_fade)
        window._startup_splash = splash
        splash.start()
    else:
        window.show()
    _watch_window(window)
    return app.exec()
