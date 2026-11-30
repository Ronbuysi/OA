# -*- coding: utf-8 -*-
"""工单建组：读 Excel 工单里的产品名，在 Photoshop 里批量建同名图层组。

审查与加固要点：
1. 修复 Photoshop 标尺单位陷阱：JSX 内显式保存并切换 `app.preferences.rulerUnits = Units.PIXELS`，且 `app.documents.add` 使用 `new UnitValue(DOC_W, "px")`，彻底杜绝用户 PS 标尺设为厘米/英寸时建出 800cm 巨型画布导致卡死的问题；
2. 智能多行表头识别（`find_header_row`）：支持扫描前 10 行自动跳过顶部合并大标题行（如「10月电商设计工单」），准确识别真正的「序号 / 产品名称」表头行与最大列宽；
3. 精细化日志回传：逐组记录成功/失败及 `SAVE_ERR`（如对尚未落盘的新文档勾选保存），确保界面状态列逐行精确反馈。
"""
from __future__ import annotations

import json
import re
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from string import Template
from typing import Optional

from . import psd_text

# 组名上限：Photoshop 本身不限制，但面板显示会被截断，这里留一个可读上限
GROUP_NAME_MAX = 120

# 全角标点 → 半角，避免组名里混进奇怪的字符
_PUNCT_MAP = {
    "（": "(", "）": ")", "＊": "*", "：": ":", "，": ",", "　": " ",
    "【": "[", "】": "]", "、": ",", "；": ";", "？": "?", "！": "!",
}
_PUNCT_TRANS = str.maketrans(_PUNCT_MAP)
_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\ufeff]")
_CTRL_WS_RE = re.compile(r"[\r\n\t\x00-\x1f]+")
_ILLEGAL_RE = re.compile(r'[\\/:*?"<>|]')
# 末尾的「*1」「*6」「_1」「*1*6」这类数量/序号后缀
_QTY_SUFFIX_RE = re.compile(r"(?:[\*x×]\s*\d{1,3})+$", re.IGNORECASE)
_SEQ_SUFFIX_RE = re.compile(r"[_\-]\s*\d{1,2}$")
_SPACE_RE = re.compile(r"\s{2,}")
_GROUP_ADDED_RE = re.compile(r"^GROUP_ADDED=(\d+)", re.MULTILINE)
_GROUP_FAILED_RE = re.compile(r"^GROUP_FAILED=(\d+)", re.MULTILINE)
_ERR_RE = re.compile(r"^(?:  )?ERR (.+)$", re.MULTILINE)
_ERR_GROUP_RE = re.compile(r"^ERR_GROUP=(.+)$", re.MULTILINE)
_SAVE_ERR_RE = re.compile(r"^SAVE_ERR=(.+)$", re.MULTILINE)

HEADER_HINTS = ("产品名称", "商品名称", "产品名", "商品名", "品名", "物料名称", "名称", "产品", "sku")
INDEX_HINTS = ("序号", "编号", "序列", "项次", "no.", "no")


@dataclass(frozen=True)
class NameRow:
    """一行工单：序号 + 原始名称 + 清理后的组名。"""

    index: str
    raw: str
    name: str
    note: str = ""


@dataclass
class BuildResult:
    ok: bool
    log: str
    jsx_path: Optional[Path] = None
    added: int = 0
    failed: int = 0
    message: str = ""
    failed_names: list[str] = field(default_factory=list)
    save_error: str = ""


def clean_group_name(raw: str, *, strip_qty: bool = True, strip_seq: bool = True) -> str:
    """把工单里的产品名清理成适合当图层组名的文本。"""
    text = _ZERO_WIDTH_RE.sub("", str(raw or ""))
    text = _CTRL_WS_RE.sub(" ", text).translate(_PUNCT_TRANS)
    text = _SPACE_RE.sub(" ", text).strip()
    if strip_qty:
        text = _QTY_SUFFIX_RE.sub("", text).strip()
    if strip_seq:
        text = _SEQ_SUFFIX_RE.sub("", text).strip()
    # 再清理一次可能排在序号前面的数量后缀（例如 "*1_1"）
    if strip_qty:
        text = _QTY_SUFFIX_RE.sub("", text).strip()
    # 文件名/图层名里不安全的字符换成中划线（PS 组名允许，但避免后续按组导出时文件名冲突）
    text = _ILLEGAL_RE.sub("-", text)
    return text[:GROUP_NAME_MAX].strip() or "未命名"


# ──────────────────────────────────────────────
#  Excel 读取与智能表头定位
# ──────────────────────────────────────────────
def list_sheets(path: str | Path) -> list[str]:
    from openpyxl import load_workbook

    workbook = load_workbook(Path(path), read_only=True, data_only=True)
    try:
        return list(workbook.sheetnames)
    finally:
        workbook.close()


def read_rows(path: str | Path, sheet: Optional[str] = None) -> list[list[str]]:
    """把工作表读成二维文本数组（空单元格为空串，统一对齐列宽）。"""
    from openpyxl import load_workbook

    workbook = load_workbook(Path(path), read_only=True, data_only=True)
    try:
        if not workbook.worksheets:
            return []
        worksheet = workbook[sheet] if sheet and sheet in workbook.sheetnames else workbook.worksheets[0]
        raw_rows: list[list[str]] = []
        max_cols = 0
        for row in worksheet.iter_rows(values_only=True):
            cells = ["" if value is None else str(value).strip() for value in row]
            # 去掉行尾多余空列
            while cells and not cells[-1]:
                cells.pop()
            if any(cells):
                max_cols = max(max_cols, len(cells))
                raw_rows.append(cells)
        if max_cols > 0:
            for r in raw_rows:
                if len(r) < max_cols:
                    r.extend([""] * (max_cols - len(r)))
        return raw_rows
    finally:
        workbook.close()


def find_header_row(rows: list[list[str]]) -> int:
    """扫描前 10 行定位真实表头行（跳过顶部合并大标题行）。"""
    if not rows:
        return 0
    for r_idx, row in enumerate(rows[:10]):
        lowered = [c.lower() for c in row if c]
        if len(lowered) < 2 and len(rows) > 1:
            continue
        for cell in lowered:
            if any(h.lower() in cell for h in HEADER_HINTS):
                return r_idx
    # 若前 10 行无明确关键词，挑前 5 行里非空单元格最多的一行作为表头
    best_idx = 0
    best_non_empty = -1
    for r_idx, row in enumerate(rows[:5]):
        non_empty = sum(1 for c in row if c)
        if non_empty > best_non_empty:
            best_non_empty = non_empty
            best_idx = r_idx
    return best_idx


def guess_columns(rows: list[list[str]]) -> tuple[int, int]:
    """猜「名称列」和「序号列」的索引（找不到序号列返回 -1）。"""
    if not rows:
        return 0, -1
    hdr_idx = find_header_row(rows)
    header = [cell.lower() for cell in rows[hdr_idx]]

    def _find(hints: tuple[str, ...]) -> int:
        for i, cell in enumerate(header):
            if any(hint.lower() in cell for hint in hints):
                return i
        return -1

    name_col = _find(HEADER_HINTS)
    index_col = _find(INDEX_HINTS)
    if name_col < 0:
        # 表头认不出来：取数据行中「平均文本最长」的一列，通常就是产品名称
        data_rows = rows[hdr_idx + 1:hdr_idx + 51] or rows[:50]
        width = max((len(r) for r in data_rows), default=1)
        best, best_len = 0, -1.0
        for col in range(width):
            if col == index_col:
                continue
            samples = [r[col] for r in data_rows if col < len(r) and r[col]]
            if not samples:
                continue
            avg = sum(len(s) for s in samples) / len(samples)
            if avg > best_len:
                best, best_len = col, avg
        name_col = best
    return name_col, index_col


def collect_names(
    rows: list[list[str]],
    name_col: int,
    index_col: int = -1,
    *,
    strip_qty: bool = True,
    strip_seq: bool = True,
    skip_header: bool = True,
    header_row: int | None = None,
) -> list[NameRow]:
    """从二维表里抽出「序号 + 名称 + 组名」。"""
    if not rows:
        return []
    hdr_idx = find_header_row(rows) if header_row is None else header_row
    out: list[NameRow] = []
    seen: dict[str, int] = {}
    for position, row in enumerate(rows):
        if skip_header and position <= hdr_idx:
            continue
        raw = row[name_col] if 0 <= name_col < len(row) else ""
        if not raw:
            continue
        if any(raw.strip().lower() == hint.lower() for hint in HEADER_HINTS):
            continue
        name = clean_group_name(raw, strip_qty=strip_qty, strip_seq=strip_seq)
        index = row[index_col] if 0 <= index_col < len(row) else ""
        note = ""
        if name in seen:
            seen[name] += 1
            note = f"重名 ×{seen[name]}"
        else:
            seen[name] = 1
        out.append(NameRow(index=index, raw=raw, name=name, note=note))
    return out


# ──────────────────────────────────────────────
#  JSX 生成（含标尺单位保护与逐组状态记录）
# ──────────────────────────────────────────────
_JSX_TEMPLATE = Template("""// Auto-generated by Visual Workbench - 工单建组
// 按 Excel 工单里的产品名，在目标文档里逐个建一级图层组。
#target photoshop

var LOG_PATH  = $log_path;
var NAMES     = [$names];
var MODE      = $mode;
var FILE_PATH = $file_path;
var DOC_W     = $doc_w;
var DOC_H     = $doc_h;
var ADD_TEXT  = $add_text;
var REVERSE   = $reverse;
var SAVE_DOC  = $save_doc;

var lf = new File(LOG_PATH);
lf.encoding = "UTF-8";
lf.open("w");
function L(s) { lf.writeln(s); }

function findOpenDoc(path) {
    var f = new File(path);
    var isWin = (File.fs == "Windows");
    var targetFs = isWin ? f.fsName.toLowerCase() : f.fsName;
    for (var i = 0; i < app.documents.length; i++) {
        try {
            if (app.documents[i].fullName) {
                var openFs = isWin ? app.documents[i].fullName.fsName.toLowerCase() : app.documents[i].fullName.fsName;
                if (openFs == targetFs) {
                    return app.documents[i];
                }
            }
        } catch (e) {}
    }
    return null;
}

function main() {
    var t0 = new Date().getTime();
    L("=== START " + new Date().toString() + " ===");
    L("PS_VERSION=" + app.version);
    L("MODE=" + MODE);
    L("NAMES=" + NAMES.length);

    var prevDD = null;
    var prevUnits = null;
    try { prevDD = app.displayDialogs; app.displayDialogs = DialogModes.NO; } catch (e) {}
    try { prevUnits = app.preferences.rulerUnits; app.preferences.rulerUnits = Units.PIXELS; } catch (e) {}

    try {
        var doc = null;
        try {
            if (MODE == "new") {
                doc = app.documents.add(
                    new UnitValue(DOC_W, "px"),
                    new UnitValue(DOC_H, "px"),
                    72,
                    "工单建组",
                    NewDocumentMode.RGB,
                    DocumentFill.WHITE
                );
            } else if (MODE == "open") {
                doc = findOpenDoc(FILE_PATH);
                if (doc == null) { doc = app.open(new File(FILE_PATH)); }
            } else {
                if (app.documents.length == 0) {
                    throw new Error("Photoshop 当前没有已打开的文档，请先打开一个文档或切换为「新建文档」模式");
                }
                doc = app.activeDocument;
            }
        } catch (e) {
            L("ERR 打开目标文档失败: " + e.message);
        }
        if (doc == null) {
            L("GROUP_ADDED=0");
            L("GROUP_FAILED=" + NAMES.length);
            return;
        }
        L("TARGET_DOC=" + doc.name);

        var order = [];
        for (var i = 0; i < NAMES.length; i++) { order.push(i); }
        if (REVERSE) { order.reverse(); }

        var added = 0, failed = 0;
        for (var k = 0; k < order.length; k++) {
            var idx = order[k];
            var nm = NAMES[idx];
            try {
                var g = doc.layerSets.add();
                g.name = nm;
                if (ADD_TEXT) {
                    try {
                        var t = g.artLayers.add();
                        t.name = "标注";
                        t.kind = LayerKind.TEXT;
                        t.textItem.contents = nm;
                        try { t.textItem.size = new UnitValue(24, "pt"); } catch (e2) {}
                        try {
                            t.textItem.position = [
                                new UnitValue(doc.width.as("px") / 2, "px"),
                                new UnitValue(120, "px")
                            ];
                        } catch (e3) {}
                        try { t.textItem.justification = Justification.CENTER; } catch (e4) {}
                    } catch (e5) {
                        L("WARN 文字层失败 " + nm + ": " + e5.message);
                    }
                }
                added++;
            } catch (e) {
                failed++;
                L("ERR_GROUP=" + nm);
                L("ERR 建组失败 " + nm + ": " + e.message);
            }
        }

        L("GROUP_ADDED=" + added);
        L("GROUP_FAILED=" + failed);
        if (SAVE_DOC) {
            try { doc.save(); L("SAVE_OK"); }
            catch (e) { L("SAVE_ERR=" + e.message); }
        }
    } catch (fatal) {
        L("ERR 致命错误: " + fatal.message);
    } finally {
        try { if (prevUnits != null) { app.preferences.rulerUnits = prevUnits; } } catch (e) {}
        try { if (prevDD != null) { app.displayDialogs = prevDD; } } catch (e) {}
        L("TOTAL_MS=" + (new Date().getTime() - t0));
        L("=== END ===");
        try { lf.close(); } catch (e) {}
    }
}

main();
""")


def _js_str(text: str) -> str:
    return json.dumps(str(text), ensure_ascii=True)


def build_jsx(
    names: list[str],
    *,
    log_path: str | Path,
    mode: str = "new",
    file_path: str = "",
    width: int = 800,
    height: int = 800,
    add_text: bool = False,
    reverse: bool = True,
    save: bool = False,
) -> str:
    return _JSX_TEMPLATE.substitute(
        log_path=_js_str(str(log_path).replace("\\", "/")),
        names=", ".join(_js_str(n) for n in names),
        mode=_js_str(mode),
        file_path=_js_str(str(file_path).replace("\\", "/")),
        doc_w=int(width),
        doc_h=int(height),
        add_text="true" if add_text else "false",
        reverse="true" if reverse else "false",
        save_doc="true" if save else "false",
    )


def write_jsx(content: str, target: str | Path) -> Path:
    out = Path(target)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8-sig", newline="\r\n") as handle:
        handle.write(content)
    return out


def script_dir() -> Path:
    from .config import app_data_dir

    folder = app_data_dir() / "scripts"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def parse_log(text: str) -> tuple[int, int, list[str], list[str], str]:
    m_added = _GROUP_ADDED_RE.search(text)
    m_failed = _GROUP_FAILED_RE.search(text)
    added = int(m_added.group(1)) if m_added else 0
    failed = int(m_failed.group(1)) if m_failed else 0
    errors = _ERR_RE.findall(text)
    failed_names = [m.strip() for m in _ERR_GROUP_RE.findall(text)]
    save_err_match = _SAVE_ERR_RE.search(text)
    save_err = save_err_match.group(1).strip() if save_err_match else ""
    return added, failed, errors, failed_names, save_err


def run_build(
    names: list[str],
    *,
    mode: str = "new",
    file_path: str = "",
    width: int = 800,
    height: int = 800,
    add_text: bool = False,
    reverse: bool = True,
    save: bool = False,
    timeout: float = 600,
    on_log=None,
    should_cancel=None,
) -> BuildResult:
    """生成并执行 JSX，等待日志结束。没有 Photoshop 时抛 FileNotFoundError。"""
    if not names:
        return BuildResult(ok=False, log="", message="没有可建组的产品名")

    stamp = f"{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    workdir = script_dir()
    jsx_path = workdir / f"build_groups_{stamp}.jsx"
    log_path = workdir / f"build_groups_{stamp}.log"
    log_path.unlink(missing_ok=True)

    content = build_jsx(
        names,
        log_path=log_path,
        mode=mode,
        file_path=file_path,
        width=width,
        height=height,
        add_text=add_text,
        reverse=reverse,
        save=save,
    )
    write_jsx(content, jsx_path)

    psd_text.run_script(jsx_path)  # 找不到 PS 会抛 FileNotFoundError
    ok, log = psd_text.wait_for_log(
        log_path,
        timeout=timeout,
        started_within=90,
        on_log=on_log,
        should_cancel=should_cancel,
    )
    added, failed, errors, failed_names, save_err = parse_log(log)
    if should_cancel and should_cancel():
        return BuildResult(
            ok=False, log=log, jsx_path=jsx_path, added=added, failed=failed,
            failed_names=failed_names, save_error=save_err,
            message="已取消等待（若 Photoshop 脚本仍在运行，可在 PS 中查看结果）",
        )
    if not ok:
        return BuildResult(
            ok=False, log=log, jsx_path=jsx_path, added=added, failed=failed,
            failed_names=failed_names, save_error=save_err,
            message="脚本没有在预期时间内跑完（可能 Photoshop 未响应或弹窗阻塞）",
        )
    if added == 0:
        return BuildResult(
            ok=False, log=log, jsx_path=jsx_path, added=0, failed=failed,
            failed_names=failed_names, save_error=save_err,
            message=errors[0] if errors else "一个组都没建成，请查看下方日志",
        )
    message = f"成功创建 {added} 个图层组"
    if failed:
        message += f"（{failed} 个失败）"
    if save_err:
        message += f" · 注意：自动保存未成功（{save_err}），请在 PS 中手动 Ctrl+S 保存"
    return BuildResult(
        ok=True, log=log, jsx_path=jsx_path, added=added, failed=failed,
        failed_names=failed_names, save_error=save_err, message=message,
    )
