from pathlib import Path
from unittest.mock import patch

from PIL import Image

from visual_workbench import psd_export, psd_text
from visual_workbench.psd_text import ReplaceRule, TextLayerInfo, TextScanResult
from visual_workbench.ui.psd_text_view import PsdTextPage
from visual_workbench.ui.psd_tool_view import PsdToolPage


def scan(contents):
    return TextScanResult(
        "synthetic.psd",
        [TextLayerInfo(f"/{index}", value) for index, value in enumerate(contents)],
        top_layers=len(contents), leaf_layers=len(contents),
    )


def test_overlapping_rules_verify_single_pass_mapping():
    rules = [ReplaceRule("A", "B"), ReplaceRule("B", "C")]
    before = scan(["A", "B"])
    after = scan(["B", "C"])
    with patch.object(psd_text, "scan_text_layers", return_value=after):
        ok, note = psd_text.verify_replacement("synthetic.psd", rules, before)
    assert ok, note


def test_manual_fallback_is_reached_when_photoshop_is_not_located(tmp_path):
    source = tmp_path / "sample.psd"
    source.write_bytes(b"placeholder")
    manual = []
    finished_log = "CHANGED=1\nVERIFY_STILL_OLD=0\nSAVE_OK\n=== END ==="
    with (
        patch.object(psd_text, "scan_text_layers", side_effect=[scan(["A"]), scan(["B"])]),
        patch.object(psd_text, "photoshop_exe_path", return_value=None),
        patch.object(psd_text, "wait_for_log", return_value=(True, finished_log)),
    ):
        result = psd_text.replace_text_in_psd(
            source, [ReplaceRule("A", "B")], work_dir=tmp_path / "scripts",
            backup=False, on_need_manual=lambda *args: manual.append(args),
        )
    assert len(manual) == 1
    assert Path(result.jsx_path).is_file()
    assert result.error is None


def test_empty_group_with_public_background_is_skipped(tmp_path):
    from psd_tools import PSDImage
    from psd_tools.api.layers import Group, PixelLayer

    psd = PSDImage.new("RGB", (8, 8))
    background = PixelLayer.frompil(Image.new("RGB", (8, 8), "#ff0000"), psd, name="background")
    background.lock()
    Group.new(psd, name="empty")
    source = tmp_path / "empty.psd"
    psd.save(source)
    result = psd_export.export_psd_groups(
        source, psd_export.ExportOptions(out_dir=tmp_path / "out"))
    assert result.groups_ok == 0
    assert result.groups_empty == 1
    assert not list((tmp_path / "out").glob("*.png"))


def test_text_page_busy_state_freezes_inputs(qapp):
    page = PsdTextPage()
    page.add_files(["A.psd"])
    page.rule_table.setRowCount(1)
    page._set_busy(True)
    page.add_files(["B.psd"])
    page.rule_table.selectRow(0)
    page._remove_rule()
    page._update_step_states()
    assert page._files == ["A.psd"]
    assert page.rule_table.rowCount() == 1
    assert not page.btn_run.isEnabled()
    assert not page.btn_scan.isEnabled()
    page.close()


def test_export_page_busy_state_freezes_file_list(qapp):
    page = PsdToolPage()
    page.add_files(["A.psd"])
    page._set_busy(True)
    page.add_files(["B.psd"])
    page._clear_files()
    page._sync_files_bar()
    assert page._files == ["A.psd"]
    assert not page.btn_export.isEnabled()
    assert not page.btn_preview.isEnabled()
    page.close()
