import json
from pathlib import Path

import pytest

from visual_workbench import organizer as o
from visual_workbench.repository import Repository


@pytest.fixture
def archive(tmp_path, monkeypatch):
    state, inbox, dest = (tmp_path / name for name in ("state", "inbox", "archive"))
    for path in (state, inbox, dest):
        path.mkdir()
    monkeypatch.setattr(o, "app_data_dir", lambda: state)
    monkeypatch.setattr(o, "database_path", lambda: state / "settings.sqlite3")
    monkeypatch.setattr(o, "user_known_folders", lambda: {"Documents": tmp_path / "Documents"})
    monkeypatch.setattr(o, "_iter_roots", lambda: [inbox])
    monkeypatch.setattr(o, "DEST_DRIVE", dest)
    return state, inbox, dest


def put(path, content=b"original"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def protect(path):
    repo = Repository(o.database_path())
    try:
        repo.set_setting("product_library_root", str(path))
    finally:
        repo.close()


def test_normal_move_postprocess_and_undo(archive):
    _, inbox, dest = archive
    source = put(inbox / "project" / "design.psd")
    plan = o.scan()
    report = o.apply_moves()
    assert report.moved == 1 and not report.failed
    o.post_process_month_folders()
    assert not source.exists()
    assert len(list(dest.rglob("design.psd"))) == 1
    assert o.undo_last() == 1
    assert source.read_bytes() == b"original"
    assert not list(dest.rglob("design.psd"))
    assert not list(dest.iterdir())
    assert len(plan.records) == 1


def test_scan_excludes_protected_directory_and_its_ancestor(archive):
    _, inbox, _ = archive
    library = put(inbox / "project" / "products" / "bottle.png").parent
    put(inbox / "project" / "design.psd")
    put(inbox / "safe.png")
    protect(library)
    assert [Path(r.src).name for r in o.scan().records] == ["safe.png"]


def test_new_protection_after_scan_invalidates_entire_plan(archive):
    _, inbox, _ = archive
    safe = put(inbox / "a_safe.png")
    library = put(inbox / "project" / "bottle.png").parent
    o.scan()
    protect(library)
    report = o.apply_moves()
    assert report.moved == 0
    assert report.failed
    assert safe.exists() and library.exists()


def test_new_destination_protection_after_scan_invalidates_plan(archive):
    _, inbox, _ = archive
    source = put(inbox / "new.png")
    plan = o.scan()
    protect(Path(plan.records[0].dst).parent)
    report = o.apply_moves()
    assert report.moved == 0 and report.failed
    assert source.exists()


def test_changed_archive_root_rejects_stale_plan_even_with_same_prefix(archive, monkeypatch):
    _, inbox, dest = archive
    source = put(inbox / "new.png")
    o.scan()
    monkeypatch.setattr(o, "DEST_DRIVE", dest.with_name(dest.name + "-new"))
    report = o.apply_moves()
    assert report.moved == 0 and report.failed
    assert source.exists()


def test_plan_cannot_move_to_path_outside_current_archive(archive):
    _, inbox, dest = archive
    source = put(inbox / "new.png")
    o.scan()
    data = json.loads(o._plan_file().read_text(encoding="utf-8"))
    data["moves"][0]["dst"] = str(dest.with_name("archive-other") / source.name)
    o._plan_file().write_text(json.dumps(data), encoding="utf-8")
    report = o.apply_moves()
    assert report.moved == 0 and report.failed
    assert source.exists()


def test_postprocess_never_moves_unplanned_history_or_protected_library(archive):
    _, inbox, dest = archive
    put(inbox / "new.png")
    plan = o.scan()
    touched_month = Path(plan.records[0].dst).parent.parent
    old_same_month = put(touched_month / "old.png", b"same-month-history")
    old_other_month = put(dest / "25年1月文件" / "historic.png", b"old-history")
    library_file = put(dest / "26年9月文件" / "products" / "bottle.png", b"product")
    protect(library_file.parent)
    assert o.apply_moves().moved == 1
    o.post_process_month_folders()
    assert old_same_month.read_bytes() == b"same-month-history"
    assert old_other_month.read_bytes() == b"old-history"
    assert library_file.read_bytes() == b"product"
    assert not (old_other_month.parent / "归档汇总.txt").exists()


def test_gbk_summary_is_snapshotted_and_restored_byte_for_byte(archive):
    _, inbox, _ = archive
    source = put(inbox / "project" / "design.psd")
    plan = o.scan()
    month = Path(plan.records[0].dst).parent
    old_bytes = "旧汇总：保持原编码\r\n".encode("gbk")
    summary = put(month / "归档汇总.txt", old_bytes)
    assert o.apply_moves().moved == 1
    o.post_process_month_folders()
    assert summary.read_bytes() != old_bytes
    assert o.undo_last() == 1
    assert source.exists()
    assert summary.read_bytes() == old_bytes


def test_postprocess_failure_keeps_each_already_moved_action_recoverable(archive, monkeypatch):
    _, inbox, dest = archive
    source = put(inbox / "project" / "design.psd")
    o.scan()
    assert o.apply_moves().moved == 1

    def fail_summary(*args, **kwargs):
        raise OSError("summary write failed")

    monkeypatch.setattr(o, "_generate_summary", fail_summary)
    with pytest.raises(OSError, match="summary write failed"):
        o.post_process_month_folders()
    moved_to = next(dest.rglob("design.psd")).parent
    log = o._undo_log().read_text(encoding="utf-8")
    assert str(moved_to) in log.replace("\\\\", "\\")
    assert o.undo_last() == 1
    assert source.exists()


def test_journal_failure_before_action_prevents_any_move(archive, monkeypatch):
    _, inbox, _ = archive
    source = put(inbox / "new.png")
    o.scan()

    def fail_sync(*args):
        raise OSError("journal cannot be persisted")

    monkeypatch.setattr(o.os, "fsync", fail_sync)
    report = o.apply_moves()
    assert report.moved == 0 and report.failed
    assert source.exists()


def test_journal_failure_after_move_still_allows_undo(archive, monkeypatch):
    _, inbox, _ = archive
    source = put(inbox / "new.png")
    plan = o.scan()
    Path(plan.records[0].dst).parent.mkdir(parents=True)
    real_sync = o.os.fsync
    calls = 0

    def fail_third_sync(fd):
        nonlocal calls
        calls += 1
        if calls == 3:
            raise OSError("journal completion failed")
        return real_sync(fd)

    monkeypatch.setattr(o.os, "fsync", fail_third_sync)
    report = o.apply_moves()
    assert report.failed
    assert not source.exists()
    monkeypatch.setattr(o.os, "fsync", real_sync)
    assert o.undo_last() == 1
    assert source.read_bytes() == b"original"


def test_undo_preserves_preexisting_empty_directories(archive):
    _, inbox, dest = archive
    put(inbox / "new.png")
    plan = o.scan()
    existing = dest / "empty_template"
    existing.mkdir()
    existing_category = Path(plan.records[0].dst).parent
    existing_category.mkdir(parents=True)
    assert o.apply_moves().moved == 1
    assert o.undo_last() == 1
    assert existing.is_dir()
    assert existing_category.is_dir()


def test_undo_partial_move_failure_is_retryable(archive, monkeypatch):
    _, inbox, _ = archive
    sources = [put(inbox / name) for name in ("first.png", "second.png")]
    plan = o.scan()
    assert o.apply_moves().moved == 2
    failed_destination = plan.records[1].dst
    real_move = o.shutil.move

    def fail_one(src, dst, *args, **kwargs):
        if str(src) == failed_destination:
            raise PermissionError("temporarily busy")
        return real_move(src, dst, *args, **kwargs)

    monkeypatch.setattr(o.shutil, "move", fail_one)
    assert o.undo_last() == 1
    assert sources[0].exists() and not sources[1].exists()
    monkeypatch.setattr(o.shutil, "move", real_move)
    assert o.undo_last() == 1
    assert all(source.exists() for source in sources)


def test_undo_summary_failure_remains_retryable(archive):
    _, inbox, _ = archive
    put(inbox / "new.png")
    plan = o.scan()
    summary = put(Path(plan.records[0].dst).parent.parent / "归档汇总.txt", b"previous summary")
    assert o.apply_moves().moved == 1
    o.post_process_month_folders()
    summary.unlink()
    summary.mkdir()  # A real filesystem conflict prevents summary restoration.
    assert o.undo_last() == 1
    summary.rmdir()
    o.undo_last()
    assert summary.read_bytes() == b"previous summary"


def test_legacy_log_undo_preserves_existing_empty_directories(archive):
    _, inbox, dest = archive
    existing = dest / "existing_empty"
    existing.mkdir()
    moved = put(dest / "old.png")
    source = inbox / moved.name
    o._undo_log().write_text(json.dumps({"src": str(source), "dst": str(moved)}) + "\n", encoding="utf-8")
    assert o.undo_last() == 1
    assert source.exists()
    assert existing.exists()


def test_apply_worker_surfaces_postprocess_error(qapp, monkeypatch):
    from visual_workbench.ui.organizer_view import _ApplyRunnable, _ApplySignals
    monkeypatch.setattr(o, "apply_moves", lambda **kwargs: o.ApplyReport(moved=1))

    def fail(*args, **kwargs):
        raise OSError("cannot update summary")

    monkeypatch.setattr(o, "post_process_month_folders", fail)
    signals = _ApplySignals()
    results = []
    signals.done.connect(results.append)
    _ApplyRunnable(signals).run()
    assert len(results) == 1
    assert any("cannot update summary" in reason for _, reason in results[0][0].failed)


def test_database_destination_change_invalidates_plan(archive):
    _, inbox, dest = archive
    source = put(inbox / "new.png")
    o.scan()
    repo = Repository(o.database_path())
    try:
        repo.set_archive_dest(str(dest.with_name("changed-in-settings")))
    finally:
        repo.close()
    report = o.apply_moves()
    assert report.moved == 0 and report.failed
    assert source.exists()


def test_explicit_protected_drive_root_is_respected(archive):
    _, inbox, _ = archive
    source = put(inbox / "new.png")
    o.scan()
    protect(Path(inbox.anchor))
    report = o.apply_moves()
    assert report.moved == 0 and report.failed
    assert source.exists()


def test_postprocess_preserves_exact_preview_destination(archive):
    _, inbox, _ = archive
    put(inbox / "project" / "design.psd")
    plan = o.scan()
    assert o.apply_moves().moved == 1
    assert o.post_process_month_folders()[0] == 0
    assert (Path(plan.records[0].dst) / "design.psd").exists()


def test_scan_disables_actions_that_can_overlap(qapp, repository):
    from visual_workbench.ui.organizer_view import OrganizerPage

    class DeferredPool:
        def start(self, runnable):
            self.runnable = runnable

    page = OrganizerPage(repository, DeferredPool())
    page.plan = o.ScanResult("now", [o.MoveRecord("a", "b", "图片", "2026-10", 1, "now")])
    page.btn_apply.setEnabled(True)
    page.start_scan()
    assert not page.btn_apply.isEnabled()
    assert not page.btn_undo.isEnabled()
    assert not page.empty_state.action_button.isEnabled()
    page.close()


def test_torn_utf8_journal_tail_does_not_hide_durable_actions(archive):
    _, inbox, _ = archive
    source = put(inbox / "new.png")
    assert o.apply_moves().moved == 0  # no plan yet
    o.scan()
    assert o.apply_moves().moved == 1
    with o._undo_log().open("ab") as stream:
        stream.write(b'{"broken":"\xe4')
    assert o.undo_last() == 1
    assert source.exists()


def test_move_without_completion_event_is_recovered_from_write_ahead_log(archive, monkeypatch):
    _, inbox, _ = archive
    source = put(inbox / "new.png")
    plan = o.scan()
    Path(plan.records[0].dst).parent.mkdir(parents=True)

    def lose_completion(action):
        raise OSError("completion event unavailable")

    monkeypatch.setattr(o, "_finish_action", lose_completion)
    report = o.apply_moves()
    assert report.failed and not source.exists()
    assert "__done__" not in o._undo_log().read_text(encoding="utf-8")
    assert o.undo_last() == 1
    assert source.read_bytes() == b"original"


def test_unreadable_protection_settings_prevent_execution(archive, monkeypatch):
    _, inbox, _ = archive
    source = put(inbox / "new.png")
    protect(inbox / "unrelated")
    o.scan()

    def unavailable(*args, **kwargs):
        raise o.sqlite3.OperationalError("settings unavailable")

    monkeypatch.setattr(o.sqlite3, "connect", unavailable)
    report = o.apply_moves()
    assert report.moved == 0 and report.failed
    assert source.exists()


def test_postprocess_rechecks_new_protection_before_summary_write(archive):
    _, inbox, _ = archive
    put(inbox / "new.png")
    plan = o.scan()
    assert o.apply_moves().moved == 1
    month = Path(plan.records[0].dst).parent.parent
    protect(month)
    with pytest.raises(ValueError, match="受保护"):
        o.post_process_month_folders()
    assert not (month / "归档汇总.txt").exists()


def test_legacy_summary_snapshot_is_restored(archive):
    _, _, dest = archive
    summary = put(dest / "归档汇总.txt", b"new summary")
    o._undo_log().write_text(json.dumps({"__summary__": str(summary), "prev_content": "旧汇总"}) + "\n", encoding="utf-8")
    assert o.undo_last() == 0
    assert summary.read_text(encoding="utf-8") == "旧汇总"


def test_archive_works_when_library_root_equals_destination(archive):
    """素材库根目录 = 归档目录（都选同一个盘根）时必须仍能归档。

    原实现把 root_directory 当成目标校验的硬边界，而这种配置下归档目标
    全都落在 root_directory 里面，导致每一份计划都报「目标触碰受保护目录」，
    表现为「成功移动 0 个文件」。归档根内部真正的子库仍应受保护。
    """
    _, inbox, dest = archive
    source = put(inbox / "shot.png")
    repo = Repository(o.database_path())
    try:
        repo.set_setting("root_directory", str(dest))
    finally:
        repo.close()

    plan = o.scan()
    assert len(plan.records) == 1
    report = o.apply_moves()
    assert report.moved == 1, report.failed
    assert not source.exists()
    assert len(list(dest.rglob("shot.png"))) == 1

    # 汇总后处理走的是同一条目标校验，也必须通过
    o.post_process_month_folders()
    assert list(dest.rglob("归档汇总.txt"))


def test_sub_library_inside_archive_is_still_protected(archive):
    """归档根下的真实子库（如产品库）不能被当成普通归档目标。"""
    _, inbox, dest = archive
    library = dest / "劲牌产品PNG"
    library.mkdir()
    expected = put(library / "bottle.png")
    put(inbox / "shot.png")
    repo = Repository(o.database_path())
    try:
        repo.set_setting("root_directory", str(dest))
        repo.set_setting("product_library_root", str(library))
    finally:
        repo.close()

    plan = o.scan()
    for record in plan.records:
        if "shot.png" in record.dst:
            assert library not in Path(record.dst).parents
    report = o.apply_moves()
    assert report.moved >= 1
    assert expected.exists()
