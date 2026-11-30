import threading
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QRunnable, QThread
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QMessageBox
from PySide6.QtWidgets import QLabel

from visual_workbench import organizer
from visual_workbench.ui.main_window import MainWindow


def settle(app, seconds=0.15):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        app.processEvents()
        time.sleep(0.005)


@pytest.fixture
def window(qapp, repository, tmp_path, monkeypatch):
    monkeypatch.setattr(organizer, "DEST_DRIVE", tmp_path / "archive")
    win = MainWindow(repository)
    win.show()
    settle(qapp)
    yield win
    for pool in (win.thread_pool, win.file_page._preview_pool,
                 win.product_page._image_pool, win.product_page._render_pool,
                 win.product_page._scan_pool):
        pool.waitForDone()
    win.hide()
    if hasattr(win, "_close_poll_timer"):
        win._close_poll_timer.stop()
    win.deleteLater()
    qapp.processEvents()


def test_close_waits_for_running_thread(window, qapp, monkeypatch):
    release = threading.Event()

    class WritingTask(QThread):
        def run(self):
            release.wait(8)

        def cancel(self):
            pass  # An atomic write already in flight must complete.

    worker = WritingTask()
    window.cleaner_page.worker = worker
    worker.start()
    settle(qapp, 0.03)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    event = QCloseEvent()
    try:
        window.closeEvent(event)
        assert not event.isAccepted(), "Still-running file work must prevent window destruction"
        assert worker.isRunning()
        assert window.isVisible()
    finally:
        release.set()
        worker.wait()
        window.cleaner_page.worker = None
        settle(qapp, 0.25)


def test_close_waits_for_active_pool_work(window, qapp, monkeypatch):
    release = threading.Event()
    started = threading.Event()

    class WritingTask(QRunnable):
        def run(self):
            started.set()
            release.wait(8)

    window.thread_pool.start(WritingTask())
    assert started.wait(2)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    event = QCloseEvent()
    try:
        window.closeEvent(event)
        assert not event.isAccepted()
    finally:
        release.set()
        window.thread_pool.waitForDone()
        settle(qapp, 0.25)


def test_task_history_only_changes_its_task(window, repository):
    window.switch_page(4)
    page = window.task_page
    page.input.setText("排期 A")
    page.add_task()
    task_a = repository.list_tasks()[0]
    window.switch_page(0)
    window.home_page.quick_task_input.setText("首页 B")
    window.home_page._quick_add_task()
    window.switch_page(4)
    page.undo_button.click()
    assert [t.text for t in repository.list_tasks()] == ["首页 B"]
    page.redo_button.click()
    assert task_a in repository.list_tasks()
    page.edit_text(task_a.id, "改过的 A")
    repository.complete_task(task_a.id)
    page.undo()
    restored = next(t for t in repository.list_tasks() if t.id == task_a.id)
    assert restored.text == "排期 A" and restored.is_completed


def test_undo_deletion_preserves_file_links_and_new_task(window, repository, tmp_path):
    from visual_workbench.models import FileRecord

    path = tmp_path / "a.png"
    file_id, = repository.upsert_files([FileRecord(str(path), path.name, path.name, ".png", "image", 1, 0)])
    task_id = repository.create_task("带附件的任务")
    repository.attach_file(task_id, file_id)
    page = window.task_page
    page.delete(task_id)
    other_id = repository.create_task("后续任务")
    page.undo()
    assert {task.text for task in repository.list_tasks()} == {"带附件的任务", "后续任务"}
    assert task_id != other_id
    with repository._connection() as db:
        assert db.execute("SELECT file_id FROM task_files WHERE task_id=?", (task_id,)).fetchone()[0] == file_id
    page.redo()
    assert [t.id for t in repository.list_tasks()] == [other_id]


def test_library_space_previews_keyboard_current_item(window, repository, qapp, tmp_path, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from visual_workbench.models import FileRecord
    from visual_workbench.ui.file_library import FileLibraryPage

    root = tmp_path / "preview-files"
    root.mkdir()
    repository.set_root_directory(root)
    records = []
    for name in ("A.txt", "B.txt"):
        path = root / name
        path.write_text(name)
        records.append(FileRecord(str(path), name, name, ".txt", "other", 5, 0, preview_status="unsupported"))
    repository.upsert_files(records)
    monkeypatch.setattr(FileLibraryPage, "start_scan", lambda self: None)
    window.switch_page(1)
    page = window.file_page
    page.refresh_files()
    settle(qapp, 0.2)
    grid = page.file_list
    seen = []
    monkeypatch.setattr(page, "_invoke_quicklook", seen.append)
    QTest.mouseClick(grid.viewport(), Qt.MouseButton.LeftButton, pos=grid.visualItemRect(grid.item(0)).center())
    QTest.keyClick(grid, Qt.Key.Key_Right)
    assert grid.currentRow() == 1 and "B.txt" in page.status.text()
    QTest.keyClick(grid, Qt.Key.Key_Space)
    assert seen == [str(root / "B.txt")]
    # Ctrl-click can leave the current index pointing at a deselected item.
    for row in (0, 1):
        QTest.mouseClick(grid.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier,
                         grid.visualItemRect(grid.item(row)).center())
    assert grid.selectedItems() == [grid.item(0)]
    QTest.keyClick(grid, Qt.Key.Key_Space)
    assert seen[-1] == str(root / "A.txt")



def test_filter_clears_inspector_and_rejects_stale_workers(window, qapp, monkeypatch):
    from PySide6.QtGui import QImage
    from visual_workbench.ui.product_view import ProductPage, ProductShot

    monkeypatch.setattr(ProductPage, "reload", lambda self: None)
    window.switch_page(2)
    page = window.product_page
    shot = ProductShot("A.png", "A.png", "系列", "品牌", has_alpha=True)
    page._shots = page._filtered = [shot]
    page._populate(page._shots)
    page.grid.setCurrentRow(0)
    page.inspector_button.click()
    assert page.stage._file_path == shot.path
    epoch = page._alpha_epoch
    page.search.setText("无匹配")
    settle(qapp)
    image = QImage(12, 12, QImage.Format.Format_RGB32)
    page._on_hi_done(("hi", epoch), shot.path, image)
    page._on_alpha_done(("alpha", epoch), shot.path, ("PNG", "过期结果", True))
    assert page.grid.count() == 0 and page._current_shot is None
    assert page.stage._image is None and page.stage._file_path is None
    assert page.inspector_name.text() != shot.name and not page.copy_button.isEnabled()
    assert page.spec_rows["透明通道"].text() != "过期结果"
    page.search.clear()
    page.grid.setCurrentRow(0)
    assert page.copy_button.isEnabled() and page.stage._file_path == shot.path


def test_library_alpha_verification_runs_off_gui(window, repository, qapp, tmp_path, monkeypatch):
    from PIL import Image
    from PySide6.QtCore import QThread
    from visual_workbench.ui import product_view

    root = tmp_path / "product-alpha"
    root.mkdir()
    Image.new("RGBA", (64, 64), (0, 0, 0, 255)).save(root / "opaque.png")
    repository.set_setting("product_library_root", str(root))
    on_gui = []
    analyze = product_view.analyze_alpha

    def observe(path):
        on_gui.append(QThread.currentThread() == qapp.thread())
        return analyze(path)

    monkeypatch.setattr(product_view, "analyze_alpha", observe)
    window.switch_page(2)
    page = window.product_page
    until = time.monotonic() + 5
    while time.monotonic() < until:
        settle(qapp, 0.02)
        if on_gui and page._shots and not page._shots[0].has_alpha and not page.grid.count():
            break
    assert on_gui == [False]
    assert len(page._shots) == 1 and not page._shots[0].has_alpha and page.grid.count() == 0


def test_changing_library_while_verifying_keeps_gui_responsive(window, repository, qapp, tmp_path, monkeypatch):
    from PIL import Image
    from visual_workbench.ui import product_view

    first, second = tmp_path / "first", tmp_path / "second"
    for root in (first, second):
        root.mkdir()
        Image.new("RGBA", (24, 24), (10, 10, 10, 255)).save(root / "same.png")
    entered, release = threading.Event(), threading.Event()
    analyzed = []
    def analyze(path):
        analyzed.append(path)
        if path.parent == first:
            entered.set()
            release.wait(3)
            return (1, 1, 1)
        return (0.5, 0, 0.7)

    monkeypatch.setattr(product_view, "analyze_alpha", analyze)
    repository.set_setting("product_library_root", str(first))
    window.switch_page(2)
    page = window.product_page
    try:
        assert entered.wait(2)
        settle(qapp, 0.05)
        # Header data reached the GUI while decoding the first image is still blocked.
        assert page.grid.count() == 1
        repository.set_setting("product_library_root", str(second))
        page.reload()
    finally:
        release.set()
    assert page._scan_pool.waitForDone(5000)
    settle(qapp)
    assert len(page._shots) == 1 and page._shots[0].path == str(second / "same.png")
    assert page._shots[0].has_alpha and page.grid.count() == 1
    page.reload()
    assert page._scan_pool.waitForDone(5000)
    settle(qapp)
    assert analyzed.count(second / "same.png") == 1


def test_lightweight_setting_applies_to_open_and_lazy_pages(window, repository, monkeypatch):
    from visual_workbench.ui.file_library import FileLibraryPage
    from visual_workbench.ui.product_view import ProductPage

    monkeypatch.setattr(FileLibraryPage, "start_scan", lambda self: None)
    monkeypatch.setattr(ProductPage, "reload", lambda self: None)
    window.switch_page(12)
    settings = window.settings_page
    settings.performance_combo.setCurrentIndex(settings.performance_combo.findData("low"))
    assert repository.get_setting("performance_mode") == "low"
    assert window._loaded_page(1) is None
    assert window.thread_pool.maxThreadCount() == 2
    assert not window._sidebar_shadow.isEnabled()
    window.switch_page(1)
    window.switch_page(2)
    assert window.file_page._preview_pool.maxThreadCount() == 1
    assert window.product_page._image_pool.maxThreadCount() == 1
    window.switch_page(12)
    settings.performance_combo.setCurrentIndex(settings.performance_combo.findData("standard"))
    assert window._sidebar_shadow.isEnabled()
    assert not window.product_page._lightweight and not window.file_page._lightweight


def test_task_pager_keeps_all_tasks_reachable_after_deletion(window, repository):
    from visual_workbench.ui.task_view import TaskPage, TaskRow

    for i in range(TaskPage.PAGE_SIZE + 1):
        repository.create_task(f"工单 {i}")
    window.switch_page(4)
    page = window.task_page

    def visible_ids():
        rows = (page.list.itemWidget(page.list.item(i)) for i in range(page.list.count()))
        return [row.task.id for row in rows if isinstance(row, TaskRow)]

    expected = [task.id for task in repository.list_tasks()]
    assert visible_ids() == expected[:-1]
    page.next_page.click()
    assert visible_ids() == expected[-1:]
    repository.delete_task(expected[-1])
    page.refresh()
    assert visible_ids() == expected[:-1] and not page.pager.isVisible()


def test_library_cards_fill_the_viewport_after_resizing(window, repository, tmp_path, qapp, monkeypatch):
    from visual_workbench.models import FileRecord
    from visual_workbench.ui.file_library import FileLibraryPage

    monkeypatch.setattr(FileLibraryPage, "start_scan", lambda self: None)
    library = tmp_path / "library"
    library.mkdir()
    repository.set_root_directory(library)
    records = []
    for i in range(64):
        name = f"{i:02d}-{'产品设计稿' * 8}.png"
        records.append(FileRecord(str(library / name), name, name, ".png", "image", 100,
                                  1000 - i, preview_status="unsupported", content_hash="same"))
    repository.upsert_files(records)
    window.switch_page(1)
    page = window.file_page
    view = page.file_list
    page.product_folder = str(library)
    for key in ("all", "products", "duplicates"):
        page.set_filter(key)
        for width in (1280, 1020, 1600):
            window.resize(width, 800)
            view.scrollToTop()
            settle(qapp, 0.3)
            row = [view.itemWidget(view.item(i)).geometry() for i in range(page._cols)]
            next_row = view.itemWidget(view.item(page._cols)).geometry()
            assert all(rect.y() == row[0].y() for rect in row)
            assert next_row.y() > row[0].bottom()
            horizontal = row[1].left() - row[0].right() - 1
            vertical = next_row.top() - row[0].bottom() - 1
            assert 8 <= horizontal <= 16 and abs(horizontal - vertical) <= 2
            assert view.viewport().width() - row[-1].right() - 1 <= 16
            assert view.horizontalScrollBar().maximum() == 0
        view.scrollToBottom()
        settle(qapp, 0.3)
        assert view.itemWidget(view.item(view.count() - 1)) is not None


def test_product_grid_fills_width_with_sidebar_and_density_changes(window, qapp, monkeypatch):
    from PySide6.QtGui import QImage
    from visual_workbench.ui.product_view import ProductPage, ProductShot, ThumbWorker

    monkeypatch.setattr(ProductPage, "reload", lambda self: None)
    monkeypatch.setattr(ThumbWorker, "_render", lambda self: QImage())
    window.resize(1478, 880)
    window.switch_page(2)
    page = window.product_page
    shots = [ProductShot(f"{i}.png", f"{i}.png", "系列", "品牌", has_alpha=True) for i in range(24)]
    page._shots = page._filtered = shots
    page._populate(shots)
    grid = page.grid

    def check_row():
        settle(qapp, 0.2)
        rects = [grid.itemDelegate().card_rect(grid.visualItemRect(grid.item(i))) for i in range(7)]
        top = rects[0].top()
        row = [rect for rect in rects if rect.top() == top]
        assert len(row) == int(page.density_label.text().split()[0])
        assert len(row) <= page.density.value()
        right = grid.viewport().width() - row[-1].right() - 1
        assert 0 <= right <= row[0].left() + len(row)
        assert rects[len(row)].top() - row[0].bottom() - 1 == row[0].left() * 2
        if len(row) > 1:
            assert row[1].left() - row[0].right() - 1 == row[0].left() * 2
        assert grid.horizontalScrollBar().maximum() == 0

    for width, density in ((1478, 4), (1020, 6), (1280, 5), (1600, 3)):
        window.resize(width, 800)
        page.density.setValue(density)
        check_row()
    page.rail_toggle.click()
    check_row()
    page.inspector_button.click()
    check_row()


def test_product_thumbnails_follow_viewport_and_drop_hidden_images(window, qapp, monkeypatch):
    from PySide6.QtGui import QColor, QImage
    from visual_workbench.ui.product_view import ProductPage, ProductShot, ThumbWorker

    image = QImage(24, 24, QImage.Format.Format_ARGB32)
    image.fill(QColor("#705bc6"))
    monkeypatch.setattr(ProductPage, "reload", lambda self: None)
    monkeypatch.setattr(ThumbWorker, "_render", lambda self: image)
    window.set_performance_mode("low")
    window.switch_page(2)
    page = window.product_page
    shots = [ProductShot(f"{i}.png", f"{i}.png", "系列", "品牌", has_alpha=True) for i in range(200)]
    page._shots = page._filtered = shots
    page._populate(shots)
    for row in (0, 199, 0):
        page.grid.scrollToItem(page.grid.item(row))
        until = time.monotonic() + 5
        while time.monotonic() < until:
            settle(qapp, 0.03)
            if (row in page._thumb_rows and not page._thumb_jobs and not page._pending_thumbs
                    and not page._thumb_timer.isActive()):
                break
        assert row in page._thumb_rows
        assert page._thumb_rows == set(page._thumb_window)
        assert page.grid.item(row).icon().availableSizes()[0].width() == 24
        assert len(page._thumb_rows) < len(shots) // 2
    window.switch_page(0)
    assert not page._thumb_rows
    assert page.grid.item(0).icon().availableSizes()[0].width() != 24


def test_long_archive_path_keeps_settings_visible(window, qapp, monkeypatch, tmp_path):
    long_path = tmp_path / ("long-archive-" * 10)
    monkeypatch.setattr(organizer, "DEST_DRIVE", long_path)
    window.resize(1020, 680)
    window.switch_page(window.pages.indexOf(window.settings_page))
    settle(qapp, 0.3)
    page = window.settings_page
    assert page._column.width() <= page._scroll.viewport().width() + 2
    assert page._column.body.contentsMargins().left() < 100


def test_home_task_edits_update_badge_without_loading_task_page(window, qapp):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QCheckBox

    home = window.home_page
    home.quick_task_input.setText("核对主视觉")
    QTest.keyClick(home.quick_task_input, Qt.Key.Key_Return)
    assert window.nav_buttons[4]._badge_count == 1
    checkbox = home.home_task_list.itemWidget(home.home_task_list.item(0)).findChild(QCheckBox)
    checkbox.click()
    qapp.processEvents()
    assert window.nav_buttons[4]._badge_count == 0
    assert window._loaded_page(4) is None


def test_todo_schedule_controls_do_not_overlap_at_minimum_width(window, qapp):
    window.resize(1020, 680)
    window.switch_page(5)
    settle(qapp, 0.25)
    page = window.todo_page
    labels = {label.text(): label for label in page.findChildren(QLabel)}
    duration_label = labels["持续"]
    remind_label = labels["提醒"]

    def global_rect(widget):
        rect = widget.rect()
        rect.moveTopLeft(widget.mapTo(page, rect.topLeft()))
        return rect

    assert not global_rect(page.start_date).intersects(global_rect(duration_label))
    assert not global_rect(page.days).intersects(global_rect(remind_label))
    assert not global_rect(page.remind_check).intersects(global_rect(page.remind_time))


def test_startup_defers_non_home_pages_and_disk_scans(qapp, repository, tmp_path, monkeypatch):
    from visual_workbench.ui.file_library import FileLibraryPage
    from visual_workbench.ui.main_window import NAV_ITEMS
    from visual_workbench.ui.product_view import ProductPage

    calls = []
    monkeypatch.setattr(FileLibraryPage, "start_scan", lambda self: calls.append("files"))
    monkeypatch.setattr(ProductPage, "reload", lambda self: calls.append("products"))
    library = tmp_path / "library"
    library.mkdir()
    repository.set_root_directory(library)

    win = MainWindow(repository)
    try:
        assert win.pages.count() == len(NAV_ITEMS)
        assert calls == [], "Hidden pages must not scan disks during startup"

        win.switch_page(2)
        assert calls == ["products"]
        win.switch_page(2)
        assert calls == ["products"], "Reopening a page must reuse its instance"

        win.switch_page(1)
        assert calls == ["products", "files"]
    finally:
        win._remind_timer.stop()
        win.tray.hide()
        win._shutdown_ready = True
        for pool in win._background_pools():
            pool.waitForDone(2000)
        win.close()
        qapp.processEvents()


def test_diagnostic_data_dir_isolates_library_root(qapp, tmp_path, monkeypatch):
    from visual_workbench.app import build_application
    from visual_workbench.ui.file_library import FileLibraryPage

    monkeypatch.setattr(FileLibraryPage, "start_scan", lambda self: None)
    _app, win = build_application(["vw-test"], tmp_path)
    try:
        assert Path(win.repository.get_root_directory()) == tmp_path / "library"
    finally:
        win._remind_timer.stop()
        win.tray.hide()
        win._shutdown_ready = True
        win.close()
        qapp.processEvents()


def test_startup_splash_disabled_by_default(qapp, monkeypatch):
    from visual_workbench import app as app_module

    class _Repo:
        def get_setting(self, key, default=""):
            return default

    class _Win:
        repository = _Repo()

    monkeypatch.delenv("QT_QPA_PLATFORM", raising=False)
    assert app_module.should_use_startup_splash(_Win()) is False


def test_page_switch_does_not_apply_whole_page_graphics_effect(qapp, repository, tmp_path, monkeypatch):
    from visual_workbench.ui.file_library import FileLibraryPage
    from visual_workbench.ui.product_view import ProductPage

    monkeypatch.setattr(FileLibraryPage, "start_scan", lambda self: None)
    monkeypatch.setattr(ProductPage, "reload", lambda self: None)
    library = tmp_path / "library"
    library.mkdir()
    repository.set_root_directory(library)

    win = MainWindow(repository)
    try:
        win.switch_page(1)
        assert win.pages.currentWidget().graphicsEffect() is None
    finally:
        win._remind_timer.stop()
        win.tray.hide()
        win._shutdown_ready = True
        for pool in win._background_pools():
            pool.waitForDone(2000)
        win.close()
        qapp.processEvents()


def test_backdrop_toggle_and_page_switch_use_clean_canvas_root(qapp, repository, tmp_path, monkeypatch):
    from visual_workbench.ui.file_library import FileLibraryPage
    from visual_workbench.ui.studio_kit import StudioCanvasRoot

    monkeypatch.setattr(FileLibraryPage, "start_scan", lambda self: None)
    library = tmp_path / "library"
    library.mkdir()
    repository.set_root_directory(library)

    win = MainWindow(repository)
    try:
        assert isinstance(win.centralWidget(), StudioCanvasRoot)
        win.set_backdrop(False)
        assert win.centralWidget()._backdrop_enabled is False
        win.switch_page(1)
        win.switch_page(0)
        assert win.pages.currentIndex() == 0
    finally:
        win._remind_timer.stop()
        win.tray.hide()
        win._shutdown_ready = True
        for pool in win._background_pools():
            pool.waitForDone(2000)
        win.close()
        qapp.processEvents()


def test_switching_all_pages_never_spawns_rogue_top_level_window(qapp, repository, tmp_path, monkeypatch):
    """切换全部 13 个页面时，绝不允许任何子控件以无父级顶层窗口形式闪现。"""
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtWidgets import QWidget
    from visual_workbench.ui.file_library import FileLibraryPage
    from visual_workbench.ui.main_window import NAV_ITEMS
    from visual_workbench.ui.product_view import ProductPage

    monkeypatch.setattr(FileLibraryPage, "start_scan", lambda self: None)
    monkeypatch.setattr(ProductPage, "reload", lambda self: None)
    monkeypatch.setattr(organizer, "DEST_DRIVE", tmp_path / "archive")

    class _TopLevelSpy(QObject):
        def __init__(self, main_win):
            super().__init__()
            self.main_win = main_win
            self.rogue: list[tuple[str, str, str]] = []

        def eventFilter(self, obj, ev):
            if isinstance(obj, QWidget) and ev.type() in (QEvent.Type.Show, QEvent.Type.WinIdChange):
                if obj.isWindow() and obj is not self.main_win:
                    self.rogue.append((ev.type().name, type(obj).__name__, obj.objectName()))
            return False

    win = MainWindow(repository)
    spy = _TopLevelSpy(win)
    qapp.installEventFilter(spy)
    try:
        win.show()
        settle(qapp, 0.05)
        spy.rogue.clear()
        for idx in range(len(NAV_ITEMS)):
            win.switch_page(idx)
            qapp.processEvents()
        win.apply_theme("dark", persist=False)
        for idx in range(len(NAV_ITEMS)):
            win.switch_page(idx)
            qapp.processEvents()
        win.apply_theme("light", persist=False)
        assert spy.rogue == [], f"Unexpected top-level popup widgets during page switching: {spy.rogue}"
    finally:
        qapp.removeEventFilter(spy)
        win._remind_timer.stop()
        win.tray.hide()
        win._shutdown_ready = True
        for pool in win._background_pools():
            pool.waitForDone(2000)
        win.close()
        qapp.processEvents()

