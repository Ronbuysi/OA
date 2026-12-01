import base64
import json
from pathlib import Path

import pytest


def test_picture_input_is_sent_inline_without_command_line_or_file_handoff():
    from visual_workbench.performance_draft import recognition_messages
    from visual_workbench.workbuddy_cli import encode_input

    picture = base64.b64encode(b"picture-bytes").decode()
    message = json.loads(encode_input(recognition_messages(f"data:image/png;base64,{picture}")))
    assert message["type"] == "user"
    content = message["message"]["content"]
    assert "重点工作" in content[0]["text"]
    assert content[-1] == {"type": "image", "source": {
        "type": "base64", "media_type": "image/png", "data": picture,
    }}


def test_allocation_input_preserves_record_ids_and_dates():
    from visual_workbench.performance_draft import allocation_messages, Completion, PlanItem
    from visual_workbench.workbuddy_cli import encode_input

    raw = encode_input(allocation_messages([PlanItem("会员日")], [Completion("会员日海报")]))
    content = json.loads(raw)["message"]["content"]
    submitted = json.loads(content[-1]["text"])
    assert submitted["records"] == [{"id": 1, "text": "已完成。会员日海报。"}]


def test_stream_result_handles_split_utf8_and_ignores_progress():
    from visual_workbench.workbuddy_cli import ResultStream

    stream = ResultStream()
    raw = ('{"type":"system","subtype":"init"}\n' + json.dumps({
        "type": "result", "subtype": "success", "is_error": False,
        "result": '{"plans":[{"text":"重点工作"}]}',
    }, ensure_ascii=False) + '\n').encode()
    split = raw.index("重点".encode()) + 1
    assert stream.feed(raw[:split]) is None
    assert stream.feed(raw[split:]) == {"plans": [{"text": "重点工作"}]}


@pytest.mark.parametrize("event", [
    {"type": "result", "subtype": "error_max_turns", "result": ""},
    {"type": "result", "subtype": "success", "is_error": True, "result": "登录已过期"},
    {"type": "result", "subtype": "success", "result": "不是 JSON"},
])
def test_error_or_invalid_terminal_result_never_counts_as_success(event):
    from visual_workbench.workbuddy_cli import ResultStream

    with pytest.raises(ValueError):
        ResultStream().feed((json.dumps(event) + '\n').encode())


def test_stream_rejects_oversized_output():
    from visual_workbench.workbuddy_cli import ResultStream

    with pytest.raises(ValueError, match="过大"):
        ResultStream().feed(b"x" * (2 * 1024 * 1024 + 1))


def test_bundled_windows_entry_uses_own_runtime_and_lite_bundle(tmp_path, monkeypatch):
    from visual_workbench import workbuddy_cli as cli

    executable = tmp_path / "WorkBuddy.exe"
    executable.touch()
    script = tmp_path / "resources/app.asar.unpacked/cli/bin/codebuddy"
    script.parent.mkdir(parents=True)
    script.touch()
    monkeypatch.setattr(cli, "installed_workbuddy", lambda: executable)
    command = cli.find_command()
    assert command.program == str(executable)
    assert command.arguments[0] == str(script)
    assert command.environment["ELECTRON_RUN_AS_NODE"] == "1"
    assert command.environment["CODEBUDDY_FORCE_LITE_WB_BUNDLE"] == "1"
    assert "--tools" in command.arguments
    assert command.arguments[command.arguments.index("--tools") + 1] == ""
    assert "--no-session-persistence" in command.arguments
    assert command.arguments[command.arguments.index("--permission-mode") + 1] == "dontAsk"
    assert "--dangerously-skip-permissions" not in command.arguments


def test_custom_executable_and_invalid_override(tmp_path):
    from visual_workbench.workbuddy_cli import find_command

    executable = tmp_path / "codebuddy.exe"
    executable.touch()
    assert find_command(str(executable)).program == str(executable)
    with pytest.raises(ValueError, match="路径"):
        find_command(str(tmp_path / "missing.exe"))


def test_custom_bundled_script_keeps_same_runtime_as_auto_detection(tmp_path, monkeypatch):
    from visual_workbench import workbuddy_cli as cli

    executable = tmp_path / "WorkBuddy.exe"
    executable.touch()
    script = tmp_path / "resources/app.asar.unpacked/cli/bin/codebuddy"
    script.parent.mkdir(parents=True)
    script.touch()
    monkeypatch.setattr(cli, "installed_workbuddy", lambda: executable)
    assert cli.find_command(str(script)) == cli.find_command()


def test_extensionless_native_override_does_not_run_in_node(tmp_path):
    from visual_workbench.workbuddy_cli import find_command

    executable = tmp_path / "codebuddy"
    executable.write_bytes(b"\x7fELF\x00native-cli")
    assert find_command(str(executable)).program == str(executable)


def test_chinese_login_error_has_actionable_message():
    from visual_workbench.workbuddy_cli import ResultStream

    event = {"type": "result", "is_error": True, "errors": ["登录失效"]}
    with pytest.raises(ValueError, match="尚未登录"):
        ResultStream().feed((json.dumps(event) + '\n').encode())


def test_final_event_without_newline_and_structured_output():
    from visual_workbench.workbuddy_cli import ResultStream

    stream = ResultStream()
    raw = json.dumps({"type": "result", "subtype": "success", "structured_output": {"groups": []}}).encode()
    assert stream.feed(raw) is None
    assert stream.feed(b"", final=True) == {"groups": []}


@pytest.fixture
def simulated_cli(tmp_path, monkeypatch):
    import sys
    from visual_workbench import workbuddy_cli as cli

    script = tmp_path / "assistant.py"
    requests = tmp_path / "requests.jsonl"
    script.write_text('''import json, sys
from pathlib import Path
message = json.loads(sys.stdin.buffer.read())
with Path(sys.argv[1]).open("a", encoding="utf-8") as log:
    log.write(json.dumps(message, ensure_ascii=False) + "\\n")
content = message["message"]["content"]
if any(part["type"] == "image" for part in content):
    result = {"plans": [{"number": str(i+1), "text": f"计划 {i+1}"} for i in range(8)]}
else:
    result = {"groups": [[i+1] for i in range(8)], "review": []}
print(json.dumps({"type":"result", "subtype":"success", "result":json.dumps(result)}), flush=True)
''')
    monkeypatch.setattr(cli, "find_command", lambda *_: cli.Command(
        sys.executable, (str(script), str(requests)), {},
    ))
    return script, requests


def test_workbuddy_automatically_recognizes_and_generates_without_clipboard(qtbot, simulated_cli, monkeypatch):
    from datetime import date
    from PySide6.QtGui import QColor, QImage
    from visual_workbench.performance_draft import Completion, ModelConfig
    from visual_workbench.ui.performance_draft_dialog import PerformanceDraftDialog

    def unexpected_clipboard(*_):
        raise AssertionError("Automatic WorkBuddy must not use the clipboard")
    from PySide6.QtWidgets import QApplication
    monkeypatch.setattr(QApplication, "clipboard", unexpected_clipboard)
    dialog = PerformanceDraftDialog(date(2026, 11, 1), [
        Completion(f"真实记录 {i+1}", date(2026, 11, i+1)) for i in range(8)
    ], ModelConfig(provider="workbuddy"), lambda _: True)
    qtbot.addWidget(dialog)
    dialog.show()
    image = QImage(20, 10, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    dialog._set_screenshot(image, "OA 计划截图")
    dialog.recognize_button.click()
    qtbot.waitUntil(lambda: "8. 计划 8" in dialog.plans_editor.toPlainText(), timeout=5000)
    dialog.generate_button.click()
    qtbot.waitUntil(lambda: dialog.result_list.count() == 8, timeout=5000)
    assert "真实记录 1" in dialog.result_editor.toPlainText()
    assert dialog._workbuddy_job is None
    requests = [json.loads(line) for line in simulated_cli[1].read_text().splitlines()]
    assert len(requests) == 2
    assert requests[0]["message"]["content"][-1]["type"] == "image"
    assert "真实记录 8" in requests[1]["message"]["content"][-1]["text"]


@pytest.mark.parametrize("action", ["stop", "timeout", "close"])
def test_stopping_workbuddy_terminates_child_and_keeps_inputs(qtbot, simulated_cli, action):
    from datetime import date
    from visual_workbench.performance_draft import ModelConfig
    from visual_workbench.ui.performance_draft_dialog import PerformanceDraftDialog

    simulated_cli[0].write_text('import sys, time\nsys.stdin.buffer.read()\ntime.sleep(30)\n')
    dialog = PerformanceDraftDialog(date(2026, 11, 1), [], ModelConfig(provider="workbuddy"), lambda _: True)
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.plans_editor.setPlainText("\n".join(f"计划 {i}" for i in range(8)))
    dialog.records_editor.setPlainText("\n".join(f"真实记录 {i}" for i in range(8)))
    dialog.generate_button.click()
    child = dialog._workbuddy_job
    qtbot.waitUntil(lambda: child.running, timeout=3000)
    folder = child.folder
    if action == "stop":
        dialog.stop_button.click()
    elif action == "timeout":
        dialog._request_timed_out()
    else:
        dialog.reject()
    assert dialog._workbuddy_job is None
    assert not folder.exists()
    assert dialog.generate_button.isEnabled()
    assert "真实记录 7" in dialog.records_editor.toPlainText()


def test_failed_process_start_restores_controls_and_keeps_inputs(qtbot, simulated_cli, monkeypatch, tmp_path):
    from datetime import date
    from visual_workbench import workbuddy_cli as cli
    from visual_workbench.performance_draft import ModelConfig
    from visual_workbench.ui.performance_draft_dialog import PerformanceDraftDialog

    monkeypatch.setattr(cli, "find_command", lambda *_: cli.Command(str(tmp_path / "not-installed"), (), {}))
    dialog = PerformanceDraftDialog(date(2026, 11, 1), [], ModelConfig(provider="workbuddy"), lambda _: True)
    qtbot.addWidget(dialog)
    dialog.plans_editor.setPlainText("\n".join(f"计划 {i}" for i in range(8)))
    dialog.records_editor.setPlainText("\n".join(f"真实记录 {i}" for i in range(8)))
    dialog.generate_button.click()
    folder = dialog._workbuddy_job.folder
    qtbot.waitUntil(lambda: "无法启动" in dialog.status.text(), timeout=3000)
    assert dialog._workbuddy_job is None
    assert not folder.exists()
    assert dialog.inputs.isEnabled() and "真实记录 7" in dialog.records_editor.toPlainText()


def test_login_error_is_reported_without_manual_copy_fallback(qtbot, simulated_cli):
    from datetime import date
    from visual_workbench.performance_draft import ModelConfig
    from visual_workbench.ui.performance_draft_dialog import PerformanceDraftDialog

    simulated_cli[0].write_text('''import json, sys
sys.stdin.buffer.read()
print(json.dumps({"type":"result","is_error":True,"errors":["Authentication required. Please use /login"]}))
''')
    dialog = PerformanceDraftDialog(date(2026, 11, 1), [], ModelConfig(provider="workbuddy"), lambda _: True)
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.plans_editor.setPlainText("\n".join(f"计划 {i}" for i in range(8)))
    dialog.records_editor.setPlainText("\n".join(f"真实记录 {i}" for i in range(8)))
    dialog.generate_button.click()
    qtbot.waitUntil(lambda: "登录" in dialog.status.text(), timeout=5000)
    assert "复制" not in dialog.status.text()
    assert dialog.generate_button.isEnabled()
    assert dialog.inputs.isEnabled()


def test_destroying_dialog_also_stops_background_job(qtbot, simulated_cli):
    from datetime import date
    from visual_workbench.performance_draft import ModelConfig
    from visual_workbench.ui.performance_draft_dialog import PerformanceDraftDialog

    simulated_cli[0].write_text('import sys, time\nsys.stdin.buffer.read()\ntime.sleep(30)\n')
    dialog = PerformanceDraftDialog(date(2026, 11, 1), [], ModelConfig(provider="workbuddy"), lambda _: True)
    dialog.plans_editor.setPlainText("\n".join(f"计划 {i}" for i in range(8)))
    dialog.records_editor.setPlainText("\n".join(f"真实记录 {i}" for i in range(8)))
    dialog.generate_button.click()
    job = dialog._workbuddy_job
    dialog.deleteLater()
    try:
        qtbot.waitUntil(lambda: not job.running, timeout=2500)
        assert not job.folder.exists()
    finally:
        job.close()
