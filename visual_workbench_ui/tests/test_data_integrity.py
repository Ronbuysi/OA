from pathlib import Path

from openpyxl import Workbook, load_workbook

from visual_workbench.cleaner_core import RULES, clean_text, clean_workbook
from visual_workbench.repository import Repository
from visual_workbench.scanner import scan_root


DEFAULT_RULES = {rule[0] for rule in RULES if rule[2]}


def test_cleaning_text_that_starts_with_equals_stays_text(tmp_path):
    path = tmp_path / "text.xlsx"
    workbook = Workbook()
    workbook.active["A1"] = "​=1+2"
    workbook.active["A2"] = "=SUM(1,2)"
    workbook.save(path)
    workbook.close()

    clean_workbook(str(path), DEFAULT_RULES, backup=False)
    checked = load_workbook(path, data_only=False)
    try:
        assert checked.active["A1"].value == "=1+2"
        assert checked.active["A1"].data_type == "s"
        assert checked.active["A2"].value == "=SUM(1,2)"
        assert checked.active["A2"].data_type == "f"
    finally:
        checked.close()


def test_control_rule_only_removes_actual_illegal_control_escapes():
    value = "报告_x0041_ line_x000A_break bad_x000B_end"
    cleaned, changes = clean_text(value, {"control"})
    assert cleaned == "报告_x0041_ line_x000A_break badend"
    assert sum(change[2] for change in changes) == 1


def test_switching_to_nested_root_recomputes_relative_path(tmp_path):
    old_root = tmp_path / "old"
    new_root = old_root / "nested"
    product = new_root / "产品库" / "bottle.png"
    product.parent.mkdir(parents=True)
    product.write_bytes(b"image")
    repo = Repository(tmp_path / "db.sqlite3")
    try:
        repo.set_root_directory(old_root)
        scan_root(old_root, repo)
        assert repo.list_files()[0].relative_path == str(Path("nested") / "产品库" / "bottle.png")
        repo.set_root_directory(new_root)
        scan_root(new_root, repo)
        assert repo.list_files()[0].relative_path == str(Path("产品库") / "bottle.png")
        assert len(repo.list_files_in_folder("产品库")) == 1
    finally:
        repo.close()


def test_switching_to_unrelated_root_hides_old_library_records(tmp_path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    (first / "a.png").write_bytes(b"a")
    (second / "b.png").write_bytes(b"b")
    repo = Repository(tmp_path / "db.sqlite3")
    try:
        repo.set_root_directory(first)
        scan_root(first, repo)
        repo.set_root_directory(second)
        scan_root(second, repo)
        assert [row.file_name for row in repo.list_files()] == ["b.png"]
    finally:
        repo.close()


def test_home_task_summary_matches_full_priority_order(repository):
    from datetime import date, timedelta

    for i in range(30):
        task_id = repository.create_task(
            f"工单 {i}", priority=("medium", "high", "low")[i % 3],
            due_date=None if i % 4 else date(2026, 11, 1) + timedelta(days=i),
        )
        if i % 5 == 0:
            repository.complete_task(task_id)
    all_open = repository.list_tasks(include_completed=False)
    count, visible = repository.home_task_summary()
    assert count == len(all_open)
    assert visible == all_open[:8]
