from datetime import date
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest


def test_month_records_use_completion_dates_and_deduplicate_weekly_reports(repository):
    from visual_workbench.performance_draft import collect_month_records

    task_id = repository.create_task("商城会员日海报。")
    repository.complete_task(task_id, date(2026, 10, 1))
    earlier = repository.create_task("上月产品主图")
    repository.complete_task(earlier, date(2026, 9, 30))
    repository.create_task("仍在制作的详情页")
    repository.save_weekly_report(
        date(2026, 9, 28),
        "已完成。9月30日完成上月产品主图。\n"
        "已完成。10月1日完成商城会员日海报。\n"
        "已完成。10月2日完成社群推广素材。\n"
        "10月3日 计划完成商城主图。\n"
        "未完成。10月2日完成另一张海报。",
    )

    records = collect_month_records(repository, date(2026, 10, 1), date(2026, 10, 31))
    assert [record.line for record in records] == [
        "已完成。10月1日完成商城会员日海报。", "已完成。10月2日完成社群推广素材。",
    ]


def test_draft_groups_many_records_into_exactly_eight_populated_rows():
    from visual_workbench.performance_draft import group_draft, parse_allocation, parse_plans, parse_records

    plans = parse_plans("\n".join(f"{n}. 重点事项第 {n} 项" for n in (6, 7, 8, 10, 11, 12, 13, 14)))
    records = parse_records(
        "\n".join(f"已完成。10月{n}日完成登记事项 {n}。" for n in range(1, 25)), date(2026, 10, 1),
    )
    buckets = [list(range(i + 1, 25, 8)) for i in range(8)]
    allocation = parse_allocation(len(records), {"groups": buckets, "review": [1]})
    bodies = group_draft(plans, records, allocation.targets)
    assert plans[-1].label == "14. 重点事项第 14 项"
    assert len(bodies) == 8 and all(len(body.splitlines()) == 3 for body in bodies)
    assert sorted("\n".join(bodies).splitlines()) == sorted(record.line for record in records)
    assert allocation.review == {0}


@pytest.mark.parametrize("record_id", [0, 9, True, 2])
def test_assignment_rejects_duplicate_or_unknown_ids(record_id):
    from visual_workbench.performance_draft import parse_allocation

    with pytest.raises(ValueError):
        parse_allocation(8, {"groups": [[record_id], [2], [3], [4], [5], [6], [7], [8]]})


def test_missing_record_and_empty_plan_must_be_resolved_before_filling():
    from visual_workbench.performance_draft import group_draft, parse_allocation, parse_plans, parse_records

    plans = parse_plans("\n".join(f"工作 {index}" for index in range(8)))
    records = parse_records("\n".join(f"工单 {index}" for index in range(9)), date(2026, 10, 1))
    allocation = parse_allocation(9, {"groups": [[1, 8], [2], [3], [4], [5], [6], [7], []]})
    assert allocation.targets[-1] is None
    assert allocation.empty_plans == (7,)
    with pytest.raises(ValueError, match="分配"):
        group_draft(plans, records, allocation.targets)


def test_manual_record_with_a_different_month_is_flagged():
    from visual_workbench.performance_draft import parse_records

    with pytest.raises(ValueError, match="本月"):
        parse_records("已完成。11月1日完成直播贴片。", date(2026, 10, 1))


def test_month_page_recognizes_assigns_and_saves_a_draft(repository, qtbot, tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QImage
    from visual_workbench.ui.performance_draft_dialog import (
        PerformanceDraftDialog, _AllocationReviewDialog, _PlanSelectionDialog,
    )
    from visual_workbench.ui.report_view import ReportPage

    requests = []
    plans = [{"number": str(row), "text": f"同事自定义的工作 {row}"} for row in range(6, 15)]
    responses = [
        {"plans": plans},
        {"groups": [[1, 8], [2], [3], [4], [5], [6], [7], []]},
    ]

    class ModelServer(BaseHTTPRequestHandler):
        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append((self.path, request))
            result = responses[len(requests) - 1]
            payload = json.dumps({
                "choices": [{"message": {"content": json.dumps(result, ensure_ascii=False)}}],
            }).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), ModelServer)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        repository.set_setting("performance_ai_url", f"http://127.0.0.1:{server.server_port}/v1")
        repository.set_setting("performance_ai_model", "test-vision")
        for title, day in [
            ("会员日海报", date(2026, 10, 13)),
            *[(f"已登记产出 {i}", date(2026, 10, 14)) for i in range(2, 9)],
            ("参考资料整理", date(2026, 10, 15)),
            ("跨月记录", date(2026, 11, 1)),
        ]:
            repository.complete_task(repository.create_task(title), day)
        page = ReportPage(repository)
        qtbot.addWidget(page)
        page.year.setValue(2026)
        page.month.setCurrentIndex(9)
        page._switch_subtab(2)
        page.show()
        page.performance_draft_button.click()
        dialog = page.findChild(PerformanceDraftDialog)
        assert dialog is not None and "参考资料整理" in dialog.records_editor.toPlainText()

        image = QImage(80, 30, QImage.Format.Format_RGB32)
        image.fill(QColor("#ffffff"))
        screenshot = tmp_path / "计划.png"
        assert image.save(str(screenshot))
        dialog.load_screenshot(screenshot)
        dialog.recognize_button.click()
        qtbot.waitUntil(lambda: "14. 同事自定义的工作 14" in dialog.plans_editor.toPlainText(), timeout=5000)
        dialog.generate_button.click()
        picker = dialog.findChild(_PlanSelectionDialog)
        assert picker is not None and not picker.confirm.isEnabled()
        picker.plan_list.item(3).setCheckState(Qt.CheckState.Unchecked)
        picker.confirm.click()
        qtbot.waitUntil(lambda: dialog.findChild(_AllocationReviewDialog) is not None, timeout=5000)
        review = dialog.findChild(_AllocationReviewDialog)
        assert not review.confirm.isEnabled()
        assert review.record_list.currentRow() == 8
        review.plan_choice.setCurrentIndex(8)
        review.plan_choice.activated.emit(8)
        assert review.confirm.isEnabled()
        review.confirm.click()
        assert dialog.result_list.count() == 8 and all(dialog._bodies)
        assert dialog.result_list.item(3).text() == "10. 同事自定义的工作 10"
        assert dialog.result_editor.toPlainText().startswith("已完成。10月13日完成会员日海报。")
        dialog.result_editor.setPlainText(dialog.result_editor.toPlainText().replace("会员日海报", "会员日主视觉海报"))
        dialog.result_list.setCurrentRow(7)
        assert "参考资料整理" in dialog.result_editor.toPlainText()
        assert repository.get_monthly_evaluation("2026-10").summary_text == ""
        dialog.apply_button.click()
        assert "会员日主视觉海报" in page.month_text.toPlainText()
        assert "9. 同事自定义的工作 9" not in page.month_text.toPlainText()
        assert page.month_text.toPlainText().count("已完成。") == 9
        page.save_month()
        assert repository.get_monthly_evaluation("2026-10").summary_text == page.month_text.toPlainText()

        assert [path for path, _ in requests] == ["/v1/chat/completions"] * 2
        assert "data:image/png;base64," in json.dumps(requests[0][1])
        submitted = json.dumps(requests[1][1], ensure_ascii=False)
        assert "跨月记录" not in submitted and "data:image/" not in submitted
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


def test_workbuddy_desktop_handoff_reads_a_result(qtbot, monkeypatch, tmp_path):
    from PySide6.QtCore import QProcess
    from PySide6.QtGui import QColor, QImage
    from visual_workbench.performance_draft import ModelConfig
    from visual_workbench.ui import performance_draft_dialog as ui

    copied = []
    launches = []

    class Clipboard:
        setText = staticmethod(copied.append)

    monkeypatch.setattr(ui, "installed_workbuddy", lambda: tmp_path / "WorkBuddy.exe")
    monkeypatch.setattr(ui.QApplication, "clipboard", Clipboard)
    monkeypatch.setattr(QProcess, "startDetached", lambda *args: (launches.append(args) or True, 1))
    dialog = ui.PerformanceDraftDialog(date(2026, 10, 1), [], ModelConfig(provider="workbuddy"), lambda _: True)
    qtbot.addWidget(dialog)
    dialog.show()
    image = QImage(20, 10, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    screenshot = tmp_path / "计划.png"
    assert image.save(str(screenshot))
    dialog.load_screenshot(screenshot)
    dialog.recognize_button.click()
    task = dialog._workbuddy_task
    assert task is not None
    assert not copied and not launches
    assert not dialog._timeout.isActive()
    dialog.workbuddy_button.click()
    assert len(copied) == 1 and str(task.result_path) in copied[0]
    assert not launches and not dialog._timeout.isActive()
    assert (task.folder / "计划截图.png").is_file()
    task.result_path.write_text('{"plans":', encoding="utf-8")
    dialog._read_workbuddy_result()
    assert dialog._workbuddy_task is task
    task.result_path.write_text('{"plans":[{"number":"6","text":"同事的重点工作"}]}', encoding="utf-8")
    qtbot.waitUntil(lambda: dialog._workbuddy_task is None, timeout=2500)
    assert dialog.plans_editor.toPlainText() == "6. 同事的重点工作" and not task.folder.exists()


def test_authorized_workbuddy_sends_a_task_to_local_assistant(qtbot, monkeypatch, tmp_path):
    from pathlib import Path
    from visual_workbench.performance_draft import ModelConfig
    from visual_workbench.ui import performance_draft_dialog as ui

    received = []

    class LocalAssistant(BaseHTTPRequestHandler):
        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            received.append((self.path, self.headers["Authorization"], request))
            answer = b'{"code":0,"data":{"message_id":"test"}}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), LocalAssistant)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    monkeypatch.setattr(ui, "installed_workbuddy", lambda: tmp_path / "WorkBuddy.exe")
    monkeypatch.setattr(ui, "WORKBUDDY_ASSISTANT_URL", f"http://127.0.0.1:{server.server_port}/openapi/v2/localassistant/message")
    try:
        dialog = ui.PerformanceDraftDialog(
            date(2026, 10, 1), [], ModelConfig(provider="workbuddy", workbuddy_token="fake-token"), lambda _: True,
        )
        qtbot.addWidget(dialog)
        dialog.show()
        dialog.plans_editor.setPlainText("\n".join(f"计划 {i}" for i in range(8)))
        dialog.records_editor.setPlainText("\n".join(f"示例工作 {i}" for i in range(8)))
        dialog.generate_button.click()
        qtbot.waitUntil(lambda: "任务已发送" in dialog.status.text(), timeout=3500)
        task = dialog._workbuddy_task
        assert task is not None
        path, bearer, request = received[0]
        assert path.endswith("/localassistant/message") and bearer == "Bearer fake-token"
        assert request["msg_type"] == "text" and str(task.result_path) in request["content"]
        assert "示例工作 1" not in request["content"]
        records = json.loads((Path(task.folder) / "任务.json").read_text(encoding="utf-8"))["资料"]["records"]
        assert len(records) == 8
        task.result_path.write_text('{"groups":[[1],[2],[3],[4],[5],[6],[7],[8]]}', encoding="utf-8")
        qtbot.waitUntil(lambda: dialog.result_list.count() == 8, timeout=2500)
        assert not task.folder.exists()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
