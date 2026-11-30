# -*- coding: utf-8 -*-
"""PS 建文件：命名规则、预设尺寸、JSX 生成与页面选中态的回归测试。"""
import json
from datetime import date

import pytest

from visual_workbench import psd_docs
from visual_workbench.psd_docs import DocPreset, DocTarget


def test_format_date_cn_is_not_zero_padded():
    assert psd_docs.format_date_cn(date(2026, 11, 7)) == "2026年11月7日"
    assert psd_docs.format_date_cn(date(2026, 12, 25)) == "2026年12月25日"


def test_base_name_joins_date_and_type():
    day = date(2026, 11, 17)
    assert psd_docs.build_base_name(day, "主图") == "2026年11月17日主图"
    assert psd_docs.build_base_name(day, "劲牌商城 banner") == "2026年11月17日劲牌商城 banner"


def test_default_presets_match_the_screenshot_spec():
    got = {(p.label, p.width, p.height) for p in psd_docs.DEFAULT_PRESETS}
    assert got == {
        ("主图", 800, 800),
        ("劲牌商城 banner", 750, 210),
        ("小轮播", 750, 350),
        ("劲牌商城专题页", 750, 5000),
        ("详情页", 790, 5000),
        ("直播间三联图", 1206, 681),
        ("直播间贴片", 1080, 1920),
    }


def test_sanitize_name_drops_windows_illegal_chars():
    assert psd_docs.sanitize_name('a/b:c*d?"e"<f>|g') == "abcdefg"
    assert psd_docs.sanitize_name("  多  余   空格  ") == "多 余 空格"


def test_plan_docs_names_documents_not_files():
    targets = psd_docs.plan_docs([psd_docs.DEFAULT_PRESETS[0]], date(2026, 11, 17))
    assert len(targets) == 1
    assert targets[0].name == "2026年11月17日主图"
    assert not targets[0].name.endswith(".psd")      # 是文档名，不是文件名
    assert targets[0].width == 800 and targets[0].height == 800


def test_jsx_uses_pixel_units_name_and_no_saving(tmp_path):
    target = DocTarget("2026年11月17日主图", "主图", 800, 800)
    jsx = psd_docs.build_jsx([target], log_path=tmp_path / "a.log", resolution=72)

    assert 'new UnitValue(it.w, "px")' in jsx
    assert 'new UnitValue(it.h, "px")' in jsx
    assert "RESOLUTION = 72" in jsx
    assert "DocumentFill.WHITE" in jsx
    assert "app.preferences.rulerUnits = Units.PIXELS" in jsx
    assert "\\u4e3b\\u56fe" in jsx          # 中文以转义写入，避免编码问题
    assert "#target photoshop" in jsx
    # 只建文档，绝不另存 / 不写盘
    assert "saveAs" not in jsx
    assert "SAVE_DOC" not in jsx
    # 文档名整串（含日期）传给 documents.add
    assert json.dumps(target.name, ensure_ascii=True) in jsx


def test_jsx_switches_to_transparent_fill(tmp_path):
    jsx = psd_docs.build_jsx(
        [DocTarget("2026年11月17日直播间贴片", "直播间贴片", 1080, 1920)],
        log_path=tmp_path / "a.log",
        background="transparent",
    )
    assert 'FILL_MODE  = "transparent"' in jsx


def test_parse_log_reads_counts_and_failures():
    log = "\n".join([
        "=== START ===",
        "DOC_OK=2026年11月17日主图 800x800",
        "ERR_DOC=2026年11月17日详情页: canvas too large",
        "DOC_CREATED=1",
        "DOC_FAILED=1",
        "=== END ===",
    ])
    created, failed, errors = psd_docs.parse_log(log)
    assert (created, failed) == (1, 1)
    assert errors and "详情页" in errors[0]


def test_write_jsx_encodes_utf8_with_bom(tmp_path):
    target = tmp_path / "x.jsx"
    psd_docs.write_jsx("// 中文注释\nvar a = 1;\n", target)
    raw = target.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    assert "中文注释" in raw.decode("utf-8-sig")


def test_run_create_without_presets_reports_clearly():
    result = psd_docs.run_create([], date(2026, 11, 17))
    assert result.ok is False
    assert "选" in result.message


def _page():
    from visual_workbench.ui.doc_create_view import DocCreatePage

    return DocCreatePage(None)


def test_page_lists_presets_and_selects_first_by_default(qapp):
    from PySide6.QtCore import QDate

    page = _page()
    page.date_edit.setDate(QDate(2026, 11, 17))
    page._update_preview()

    assert page.table.rowCount() == len(psd_docs.DEFAULT_PRESETS)
    assert page.table.currentRow() == 0                      # 默认选中第一行
    assert page.table.item(0, 2).text() == "2026年11月17日主图"
    assert page.target_name.text() == "2026年11月17日主图"
    assert page.create_button.isEnabled()
    page.deleteLater()


def test_page_clicking_a_row_changes_the_target(qapp):
    from PySide6.QtCore import QDate

    page = _page()
    page.date_edit.setDate(QDate(2026, 11, 17))
    page.table.selectRow(4)                                  # 详情页 790×5000
    page._update_preview()

    assert page.table.item(4, 2).text() == "2026年11月17日详情页"
    assert page.target_name.text() == "2026年11月17日详情页"
    assert "790 × 5000" in page.target_meta.text()
    assert "72 ppi" in page.target_meta.text()
    page.deleteLater()


def test_page_uses_single_selection_without_checkbox_column(qapp):
    from PySide6.QtWidgets import QAbstractItemView

    page = _page()
    assert page.table.columnCount() == 3
    assert page.table.selectionMode() == QAbstractItemView.SelectionMode.SingleSelection
    page.deleteLater()


def test_page_add_custom_row_selects_it(qapp):
    from PySide6.QtCore import QDate

    page = _page()
    page.date_edit.setDate(QDate(2026, 11, 17))
    page.custom_name.setText("礼盒主图")
    page.custom_w.setValue(1200)
    page.custom_h.setValue(1200)
    page._add_custom()

    last = page.table.rowCount() - 1
    assert page.table.item(last, 0).text() == "礼盒主图"
    assert page.table.item(last, 1).text() == "1200 × 1200"
    assert page.table.currentRow() == last
    assert page.target_name.text() == "2026年11月17日礼盒主图"
    page.deleteLater()


def test_page_remove_selected_and_restore_presets(qapp):
    page = _page()
    page.table.selectRow(0)
    page._remove_selected()
    assert page.table.rowCount() == len(psd_docs.DEFAULT_PRESETS) - 1

    page._reset_rows()
    assert page.table.rowCount() == len(psd_docs.DEFAULT_PRESETS)
    page.deleteLater()
