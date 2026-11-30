# -*- coding: utf-8 -*-
"""PSD 文字批量替换：按「精确整串」把指定文字图层里的内容换掉。

设计原则（对齐用户既有的 photoshop-batch-text-replace 做法，避免"乱换"）：

1. **精确整串匹配（===）**，不是正则、不是子串或关键词模糊匹配。
   jsx 里严格按 ``updated === old`` 整串比对替换，绝不误改动更长文案中包含相同片段的图层。
2. **只动 TEXT 图层**，其它图层一律不碰。
3. **查找内容必须来自真实扫描结果**（``scan_text_layers`` 的返回），
   由界面点选而不是手打：PSD 里常见全角冒号、波浪号变体、``\\r`` 软换行，
   手打几乎必错，而错一个字符就会"改 0 个图层"或误伤别处。
4. **未保存打开文档保护**：若目标文件已在 Photoshop 会话中打开且存在未保存改动（``!doc.saved``），
   脚本主动中止并报错提示，绝不连带保存用户未完成的其他修改。
5. **先备份、改后独立校验**：备份原文件；改完用 psd-tools 直接读磁盘，
   对比结构计数与内容直方图，确认只有目标字符串变了，且 ``verify_ok=True`` 才计入成功。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from string import Template
from typing import Callable, Optional


# ══════════════════════════════════════════════════════════════
#  数据结构
# ══════════════════════════════════════════════════════════════
@dataclass
class TextLayerInfo:
    path: str          # 图层路径，如 /组 128/活动时间：10月1日-10月31日
    content: str


@dataclass
class TextScanResult:
    source: str
    layers: list[TextLayerInfo] = field(default_factory=list)
    top_layers: int = 0
    leaf_layers: int = 0
    error: Optional[str] = None

    @property
    def text_count(self) -> int:
        return len(self.layers)

    def unique_contents(self) -> list[tuple[str, int]]:
        """按内容去重统计，出现次数多的在前（界面用它给用户点选）。"""
        counter = Counter(item.content for item in self.layers)
        return sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))


@dataclass
class ReplaceRule:
    old: str
    new: str


@dataclass
class ReplaceResult:
    source: str
    backup: Optional[str] = None
    changed: int = 0
    still_old: int = 0
    now_new: int = 0
    text_total: int = 0
    errors: list[str] = field(default_factory=list)
    saved: bool = False
    log_text: str = ""
    log_path: Optional[str] = None
    jsx_path: Optional[str] = None
    error: Optional[str] = None
    verify_ok: Optional[bool] = None
    verify_note: str = ""

    @property
    def ok(self) -> bool:
        return (
            self.error is None
            and self.changed > 0
            and self.still_old == 0
            and self.saved
            and (self.verify_ok is True)
        )


# ══════════════════════════════════════════════════════════════
#  Photoshop 可执行文件定位
# ══════════════════════════════════════════════════════════════
_CUSTOM_PS_EXE: Optional[Path] = None
_PS_PATH_CACHE: tuple[float, Optional[Path]] | None = None


def set_photoshop_exe(path: str | Path | None) -> Optional[Path]:
    """允许用户在设置或弹窗中手动指定 Photoshop.exe 路径（兼容便携版/非默认盘安装）。"""
    global _CUSTOM_PS_EXE, _PS_PATH_CACHE
    _PS_PATH_CACHE = None
    if path and Path(path).is_file():
        _CUSTOM_PS_EXE = Path(path)
    else:
        _CUSTOM_PS_EXE = None
    return _CUSTOM_PS_EXE


def photoshop_exe_path() -> Optional[Path]:
    """跨机器查找 Photoshop.exe：手动指定 -> 环境变量 -> Windows 注册表 App Paths -> 本地固定盘 Adobe 目录（带 30s 缓存）。"""
    global _PS_PATH_CACHE
    if _CUSTOM_PS_EXE and _CUSTOM_PS_EXE.is_file():
        return _CUSTOM_PS_EXE
    env_exe = os.environ.get("PHOTOSHOP_EXE", "").strip()
    if env_exe and Path(env_exe).is_file():
        return Path(env_exe)

    now = time.monotonic()
    if _PS_PATH_CACHE is not None and (now - _PS_PATH_CACHE[0]) < 30.0:
        cached_exe = _PS_PATH_CACHE[1]
        if cached_exe is None or cached_exe.is_file():
            return cached_exe

    found: Optional[Path] = None
    if os.name == "nt":
        try:
            import winreg
            for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    with winreg.OpenKey(
                        hive,
                        r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\Photoshop.exe",
                    ) as key:
                        val, _ = winreg.QueryValueEx(key, "")
                        if val and Path(str(val).strip('"')).is_file():
                            found = Path(str(val).strip('"'))
                            break
                except OSError:
                    continue
        except Exception:
            pass

    if found is None:
        roots: list[Path] = [
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Adobe",
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Adobe",
        ]
        fixed_drives: list[str] = []
        if os.name == "nt":
            try:
                import ctypes
                get_drive_type = ctypes.windll.kernel32.GetDriveTypeW
                for drive in ("C", "D", "E", "F", "G"):
                    # 仅扫描本地固定磁盘 (DRIVE_FIXED == 3)，绝不唤醒休眠移动盘或阻塞网络盘
                    if get_drive_type(f"{drive}:\\") == 3:
                        fixed_drives.append(drive)
            except Exception:
                fixed_drives = ["C", "D"]
        for drive in fixed_drives:
            for sub in ("Program Files/Adobe", "Program Files (x86)/Adobe", "Adobe"):
                candidate = Path(f"{drive}:/{sub}")
                if candidate not in roots:
                    roots.append(candidate)

        for root_dir in roots:
            try:
                if not root_dir.is_dir():
                    continue
                for exe in sorted(root_dir.glob("Adobe Photoshop*/Photoshop.exe"), reverse=True):
                    if exe.is_file():
                        found = exe
                        break
                if found is not None:
                    break
            except OSError:
                continue

    _PS_PATH_CACHE = (now, found)
    return found


def photoshop_is_running() -> bool:
    """PS 是否已在运行（优先使用 Win32 内存进程快照 <0.5ms，零子进程闪烁与阻塞）。"""
    if os.name != "nt":
        return False
    try:
        import ctypes
        import ctypes.wintypes as wt

        TH32CS_SNAPPROCESS = 0x00000002
        INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

        class PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [
                ("dwSize", wt.DWORD),
                ("cntUsage", wt.DWORD),
                ("th32ProcessID", wt.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t),
                ("th32ModuleID", wt.DWORD),
                ("cntThreads", wt.DWORD),
                ("th32ParentProcessID", wt.DWORD),
                ("pcPriClassBase", wt.LONG),
                ("dwFlags", wt.DWORD),
                ("szExeFile", wt.WCHAR * 260),
            ]

        k32 = ctypes.windll.kernel32
        snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if snap and snap != INVALID_HANDLE_VALUE:
            try:
                entry = PROCESSENTRY32W()
                entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
                ok = k32.Process32FirstW(snap, ctypes.byref(entry))
                while ok:
                    if entry.szExeFile.lower() == "photoshop.exe":
                        return True
                    ok = k32.Process32NextW(snap, ctypes.byref(entry))
                return False
            finally:
                k32.CloseHandle(snap)
    except Exception:
        pass

    try:
        out = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq Photoshop.exe", "/NH"],
            capture_output=True, text=True, encoding="mbcs", errors="ignore", timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
    except Exception:
        return False
    return "photoshop.exe" in (out or "").lower()


# ══════════════════════════════════════════════════════════════
#  只读扫描：列出全部文字图层内容
# ══════════════════════════════════════════════════════════════
def scan_text_layers(source: str | Path) -> TextScanResult:
    """只读扫描，列出所有 TEXT 图层的内容与路径，并给出结构计数。"""
    src = Path(source)
    result = TextScanResult(source=str(src))
    try:
        from psd_tools import PSDImage
        psd = PSDImage.open(str(src))
    except Exception as exc:
        result.error = f"无法打开 PSD：{exc}"
        return result

    try:
        result.top_layers = sum(1 for _ in psd)

        def walk(layers, prefix: str) -> None:
            for layer in layers:
                name = str(getattr(layer, "name", "") or "")
                path = f"{prefix}/{name}"
                try:
                    is_group = bool(layer.is_group())
                except Exception:
                    is_group = False
                if is_group:
                    walk(layer, path)
                    continue
                result.leaf_layers += 1
                if getattr(layer, "kind", "") == "type":
                    text = getattr(layer, "text", "") or ""
                    if isinstance(text, str):
                        result.layers.append(TextLayerInfo(path=path, content=text))

        walk(psd, "")
    except Exception as exc:
        result.error = f"扫描图层失败：{exc}"
    return result


# ══════════════════════════════════════════════════════════════
#  jsx 生成
# ══════════════════════════════════════════════════════════════
def _js_str(text: str) -> str:
    """把 Python 字符串安全地变成 JS 字符串字面量。"""
    return json.dumps(text, ensure_ascii=True)


_JSX_TEMPLATE = Template("""// Auto-generated by Visual Workbench - PSD text replace
// Exact whole-string match (===). TEXT layers only.
// Run it in Photoshop: File > Scripts > Browse...
#target photoshop

var LOG_PATH   = $log_path;
var FILE_PATH  = $file_path;
var TARGET_DOC = $target_doc;
var SAVE_DOC   = $save_doc;
var RULES = [$rules];

var lf = new File(LOG_PATH);
lf.encoding = "UTF-8";
lf.open("w");
function L(s) { lf.writeln(s); }

function main() {
    var t0 = new Date().getTime();
    L("=== START " + new Date().toString() + " ===");
    L("PS_VERSION=" + app.version);
    L("DOCS_AT_START=" + app.documents.length);
    for (var i = 0; i < app.documents.length; i++) {
        L("  OPEN_DOC[" + i + "]=" + app.documents[i].name);
    }

    var prevActiveName = "";
    try { prevActiveName = app.activeDocument.name; } catch (e) {}
    var prevDD = null;
    try { prevDD = app.displayDialogs; app.displayDialogs = DialogModes.NO; } catch (e) {}
    L("PREV_ACTIVE_DOC=" + prevActiveName);

    var changed = 0;
    try {
        // 1) 定位目标文档：优先按完整路径比对已打开的文档（Windows 下忽略大小写避免绕过脏文档保护）
        var f = new File(FILE_PATH);
        var isWin = (File.fs == "Windows");
        var targetFs = isWin ? f.fsName.toLowerCase() : f.fsName;
        var doc = null;
        for (var j = 0; j < app.documents.length; j++) {
            try {
                if (app.documents[j].fullName) {
                    var openFs = isWin ? app.documents[j].fullName.fsName.toLowerCase() : app.documents[j].fullName.fsName;
                    if (openFs == targetFs) {
                        doc = app.documents[j];
                        break;
                    }
                }
            } catch (e) {}
        }
        var openedByScript = 0;
        if (doc == null) {
            L("NOT_OPEN_OPENING_FILE SRC_EXISTS=" + f.exists);
            if (!f.exists) { L("ABORT: source file not found"); return "ABORT_NOFILE"; }
            doc = app.open(f);
            openedByScript = 1;
        } else {
            L("REUSED_OPEN_DOC");
            var isDirty = false;
            try { isDirty = !doc.saved; } catch (e) { isDirty = true; }
            if (isDirty) {
                L("ABORT_DIRTY_OPEN_DOC: target document has unsaved user edits");
                L("SAVE_ERR_DIRTY_OPEN_DOC");
                return "ABORT_DIRTY_OPEN_DOC";
            }
        }
        L("OPENED_BY_SCRIPT=" + openedByScript);
        L("DOC=" + doc.name + "  " + doc.width + "x" + doc.height + "  mode=" + doc.mode);
        L("TOP_LAYERS=" + doc.layers.length);

        // 2) 递归遍历全部图层（含隐藏组），只对 TEXT 图层做精确整串匹配替换（updated === o）
        // expectedTexts records the single-pass result for each original text layer.
        // This makes A→B + B→C valid: original A becomes B and original B becomes C.
        var totalText = 0, errs = [], leafCount = 0, expectedTexts = [];
        function walk(layers, pathStr) {
            for (var i = 0; i < layers.length; i++) {
                var lyr = layers[i];
                var cur = pathStr + "/" + lyr.name;
                try {
                    if (lyr.typename === "LayerSet") {
                        walk(lyr.layers, cur);
                    } else {
                        leafCount++;
                        if (lyr.kind == LayerKind.TEXT) {
                            totalText++;
                            var c = lyr.textItem.contents;
                            if (c !== null && c !== undefined) {
                                var updated = c;
                                if (c !== "") {
                                    for (var r = 0; r < RULES.length; r++) {
                                        var o = RULES[r].old, n = RULES[r]["new"];
                                        if (o && updated === o) {
                                            updated = n;
                                            break;
                                        }
                                    }
                                }
                                expectedTexts.push(updated);
                                if (updated !== c) {
                                    lyr.textItem.contents = updated;
                                    changed++;
                                    L("CHANGED[" + changed + "] " + cur);
                                }
                            }
                        }
                    }
                } catch (e) {
                    errs.push(cur + "  ::  " + e);
                }
            }
        }
        walk(doc.layers, "");

        L("---");
        L("LEAF_TOTAL=" + leafCount);
        L("TEXT_TOTAL=" + totalText);
        L("CHANGED=" + changed);
        L("ERRORS=" + errs.length);
        for (var k = 0; k < errs.length; k++) { L("  ERR " + errs[k]); }

        // 3) 复核：逐层和“原始内容经过一次映射”的期望结果比较。
        var stillOld = 0, nowNew = 0, verifyIndex = 0;
        function check(layers) {
            for (var i = 0; i < layers.length; i++) {
                var lyr = layers[i];
                try {
                    if (lyr.typename === "LayerSet") { check(lyr.layers); }
                    else if (lyr.kind == LayerKind.TEXT) {
                        var c = lyr.textItem.contents;
                        if (c !== null && c !== undefined) {
                            if (verifyIndex >= expectedTexts.length || c !== expectedTexts[verifyIndex]) stillOld++;
                            verifyIndex++;
                            for (var r = 0; r < RULES.length; r++) {
                                if (RULES[r]["new"] && c === RULES[r]["new"]) { nowNew++; break; }
                            }
                        }
                    }
                } catch (e) {}
            }
        }
        check(doc.layers);
        L("---");
        L("VERIFY_STILL_OLD=" + stillOld);
        L("VERIFY_NOW_NEW=" + nowNew);

        // 4) 只保存目标文档；若是由脚本新打开的文档，保存后自动关闭释放内存
        var saveMsg = "";
        if (SAVE_DOC) {
            var t1 = new Date().getTime();
            try {
                app.activeDocument = doc;
                doc.save();
                saveMsg = "SAVE_OK";
            } catch (e) {
                saveMsg = "SAVE_ERR: " + e;
            }
            L(saveMsg + "  ms=" + (new Date().getTime() - t1));
            if (openedByScript == 1 && saveMsg == "SAVE_OK") {
                try { doc.close(SaveOptions.DONOTSAVECHANGES); } catch (e) {}
            }
        } else {
            saveMsg = "SAVE_SKIPPED";
            L(saveMsg);
        }
    } catch (fatal) {
        L("  ERR 致命错误: " + fatal);
    } finally {
        // 5) 还原使用者环境并确保写入结束标记
        try { if (prevDD !== null) app.displayDialogs = prevDD; } catch (e) {}
        if (prevActiveName !== "" && prevActiveName !== TARGET_DOC) {
            try {
                for (var m = 0; m < app.documents.length; m++) {
                    if (app.documents[m].name == prevActiveName) {
                        app.activeDocument = app.documents[m]; break;
                    }
                }
            } catch (e) {}
        }
        L("TOTAL_MS=" + (new Date().getTime() - t0));
        L("=== END ===");
        try { lf.close(); } catch (e) {}
    }
    return "CHANGED=" + changed;
}
main();
""")


def build_jsx(
    jsx_path: str | Path,
    *,
    log_path: str | Path,
    psd_path: str | Path,
    rules: list[ReplaceRule],
    save: bool = True,
) -> Path:
    """生成替换脚本（UTF-8 with BOM）。"""
    psd = Path(psd_path)
    rules_js = ", ".join(
        '{"old": ' + _js_str(r.old) + ', "new": ' + _js_str(r.new) + "}"
        for r in rules
    )
    body = _JSX_TEMPLATE.substitute(
        log_path=_js_str(str(Path(log_path)).replace("\\", "/")),
        file_path=_js_str(str(psd).replace("\\", "/")),
        target_doc=_js_str(psd.name),
        save_doc="true" if save else "false",
        rules=rules_js,
    )
    out = Path(jsx_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8-sig", newline="\r\n") as handle:
        handle.write(body)
    return out


# ══════════════════════════════════════════════════════════════
#  执行
# ══════════════════════════════════════════════════════════════
def run_script(jsx_path: str | Path, exe: Optional[Path] = None) -> subprocess.Popen:
    """把 jsx 递给 Photoshop。优先尝试通过 PowerShell COM 直接唤醒运行中的 PS 执行，失败再退回 CLI。"""
    jsx_abs = str(Path(jsx_path).resolve())
    if os.name == "nt" and photoshop_is_running():
        try:
            escaped = jsx_abs.replace("'", "''")
            ps_cmd = (
                f"$app = New-Object -ComObject Photoshop.Application; "
                f"$null = $app.DoJavaScriptFile('{escaped}')"
            )
            return subprocess.Popen(
                ["powershell", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", ps_cmd],
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except Exception:
            pass
    exe = exe or photoshop_exe_path()
    if exe is None:
        raise FileNotFoundError("没找到 Photoshop.exe")
    return subprocess.Popen(
        [str(exe), jsx_abs],
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def _read_log(log_path: Path) -> str:
    try:
        return log_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


_LOG_INT_PATTERNS = {
    key.lower(): re.compile(rf"^{key}=(-?\d+)", re.MULTILINE)
    for key in ("TEXT_TOTAL", "CHANGED", "LEAF_TOTAL", "TOP_LAYERS",
                "VERIFY_STILL_OLD", "VERIFY_NOW_NEW", "ERRORS", "TOTAL_MS")
}
_LOG_ERR_RE = re.compile(r"^  ERR (.+)$", re.MULTILINE)
_LOG_SAVE_RE = re.compile(r"^(SAVE_OK|SAVE_ERR[^\n]*|SAVE_SKIPPED)", re.MULTILINE)


def wait_for_log(
    log_path: str | Path,
    *,
    timeout: float = 3600,
    started_within: Optional[float] = None,
    on_log: Optional[Callable[[str], None]] = None,
    should_cancel: Optional[Callable[[], bool]] = None,
) -> tuple[bool, str]:
    """轮询日志直到出现 ``=== END ===``。返回 (是否跑完, 日志全文)。"""
    log = Path(log_path)
    now = time.monotonic()
    deadline = now + timeout
    probe_deadline = (now + started_within) if started_within else None
    last_len = -1
    while time.monotonic() < deadline:
        if should_cancel and should_cancel():
            return False, _read_log(log)
        text = _read_log(log)
        if text:
            if "=== END ===" in text:
                return True, text
            if on_log and len(text) != last_len:
                last_len = len(text)
                on_log(text)
        elif probe_deadline and time.monotonic() > probe_deadline:
            return False, ""
        time.sleep(0.6)
    return False, _read_log(log)


def _parse_log(text: str) -> dict:
    """从日志里抠出关键计数。"""
    out: dict[str, object] = {}
    for field_name, pattern in _LOG_INT_PATTERNS.items():
        m = pattern.search(text)
        if m:
            out[field_name] = int(m.group(1))
    out["errors"] = _LOG_ERR_RE.findall(text)
    out["dirty_abort"] = "ABORT_DIRTY_OPEN_DOC" in text or "SAVE_ERR_DIRTY_OPEN_DOC" in text
    m = _LOG_SAVE_RE.search(text)
    out["save"] = m.group(1) if m else ""
    return out


def verify_replacement(source: str | Path, rules: list[ReplaceRule],
                       before: Optional[TextScanResult] = None) -> tuple[bool, str]:
    """改完独立校验：不信脚本自己的报告，直接读磁盘上的文件（按精确整串匹配校验）。

    检查：① 旧串（整串匹配）剩 0 条 ② 新串出现数 ≥ 预计命中数 ③ 结构计数与改前一致。
    """
    after = scan_text_layers(source)
    if after.error:
        return False, f"校验读取失败：{after.error}"
    if before is not None:
        if (before.top_layers, before.leaf_layers, before.text_count) != (
                after.top_layers, after.leaf_layers, after.text_count):
            return False, (
                "图层结构变了："
                f"改前 {before.top_layers}/{before.leaf_layers}/{before.text_count}"
                f" → 改后 {after.top_layers}/{after.leaf_layers}/{after.text_count}")
        mapping = {}
        for rule in rules:
            if rule.old and rule.old not in mapping:
                mapping[rule.old] = rule.new
        expected = Counter(
            (item.path, mapping.get(item.content, item.content))
            for item in before.layers
        )
        actual = Counter((item.path, item.content) for item in after.layers)
        if actual != expected:
            missing = list((expected - actual).elements())
            sample = f"（例如 {missing[0][0]} 应为「{missing[0][1]}」）" if missing else ""
            return False, f"文字层结果与单次映射规则不一致{sample}"
    else:
        target_news = {r.new for r in rules if r.new}
        stale_olds = {r.old for r in rules if r.old and r.old not in target_news}
        remaining = [item for item in after.layers if item.content in stale_olds]
        if remaining:
            return False, f"仍有 {len(remaining)} 个图层残留旧文案（例如 {remaining[0].path}）"
    return True, "文字层内容与单次映射结果一致，图层结构未变"


# ══════════════════════════════════════════════════════════════
#  编排
# ══════════════════════════════════════════════════════════════
def replace_text_in_psd(
    source: str | Path,
    rules: list[ReplaceRule],
    *,
    work_dir: str | Path,
    backup: bool = True,
    save: bool = True,
    try_auto: bool = True,
    auto_probe_timeout: float = 20,
    wait_timeout: float = 3600,
    on_stage: Optional[Callable[[str], None]] = None,
    on_log: Optional[Callable[[str], None]] = None,
    on_need_manual: Optional[Callable[[str, str], None]] = None,
    should_cancel: Optional[Callable[[], bool]] = None,
) -> ReplaceResult:
    """对一个 PSD 执行批量文字替换。"""
    src = Path(source)
    result = ReplaceResult(source=str(src))
    work = Path(work_dir)
    work.mkdir(parents=True, exist_ok=True)

    def stage(text: str) -> None:
        if on_stage:
            on_stage(text)

    if not src.is_file():
        result.error = "文件不存在"
        return result
    valid_rules = [r for r in rules if r.old]
    if not valid_rules:
        result.error = "没有有效的替换规则（「查找内容」不能为空）"
        return result

    stage("读取改前状态…")
    before = scan_text_layers(src)
    if before.error:
        result.error = before.error
        return result

    if backup:
        stage("备份原文件…")
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        target = src.with_name(f"{src.name}.bak_{stamp}")
        suffix = 1
        while target.exists():
            target = src.with_name(f"{src.name}.bak_{stamp}_{suffix}")
            suffix += 1
        try:
            shutil.copy2(src, target)
            if target.stat().st_size != src.stat().st_size:
                raise OSError("备份大小与原文件不一致")
            result.backup = str(target)
        except OSError as exc:
            result.error = f"备份失败，已中止（未做任何修改）：{exc}"
            return result

    stem = re.sub(r"[^0-9A-Za-z]+", "_", src.stem).strip("_")[:32] or "psd"
    short_hash = hashlib.sha256(str(src.resolve()).encode("utf-8")).hexdigest()[:8]
    jsx = work / f"replace_{stem}_{short_hash}.jsx"
    log = work / f"replace_{stem}_{short_hash}.log"
    try:
        log.unlink()
    except OSError:
        pass
    build_jsx(jsx, log_path=log, psd_path=src, rules=valid_rules, save=save)
    result.jsx_path = str(jsx)
    result.log_path = str(log)

    moved_forward = False
    done = False
    text = ""
    if try_auto:
        exe = photoshop_exe_path()
        if exe is None:
            stage("未定位 Photoshop.exe，改为手动运行脚本")
        else:
            stage("尝试自动递交给 Photoshop…")
            try:
                run_script(jsx, exe)
                done, text = wait_for_log(
                    log, timeout=auto_probe_timeout, started_within=auto_probe_timeout,
                    on_log=on_log, should_cancel=should_cancel)
                moved_forward = bool(text)
            except Exception as exc:
                stage(f"自动递交失败（{exc}），改为手动运行")
        if not moved_forward and should_cancel and should_cancel():
            result.error = "已取消"
            return result

    if not moved_forward and on_need_manual:
        on_need_manual(str(jsx), str(log))
        if should_cancel and should_cancel():
            result.error = "已取消"
            return result
        stage("等待你在 Photoshop 中运行脚本…")
        done, text = wait_for_log(
            log, timeout=wait_timeout, started_within=None,
            on_log=on_log, should_cancel=should_cancel)
        if should_cancel and should_cancel():
            result.log_text = text
            result.error = "已取消"
            return result
        if not text:
            result.error = ("等待超时：没有读到脚本日志。请确认已在 Photoshop 里"
                            "「文件 > 脚本 > 浏览」运行了脚本。")
            return result
    elif moved_forward:
        if not done:
            stage("Photoshop 已开始执行（自动通道）…")
            done, text = wait_for_log(
                log, timeout=wait_timeout, started_within=None,
                on_log=on_log, should_cancel=should_cancel)
            if should_cancel and should_cancel():
                result.log_text = text
                result.error = "已取消"
                return result
    else:
        result.error = "没有可用的执行通道"
        return result

    result.log_text = text
    parsed = _parse_log(text)
    if parsed.get("dirty_abort"):
        result.error = (
            "目标 PSD 已在 Photoshop 中打开且存在未保存的改动。"
            "为防止连带保存你的未完成修改，请先在 Photoshop 中保存或关闭该文档后再试。"
        )
        result.saved = False
        result.verify_ok = False
        result.verify_note = "已中止：目标文档在 PS 中有未保存改动"
        return result

    result.text_total = int(parsed.get("text_total", 0) or 0)
    result.changed = int(parsed.get("changed", 0) or 0)
    result.still_old = int(parsed.get("verify_still_old", 0) or 0)
    result.now_new = int(parsed.get("verify_now_new", 0) or 0)
    result.errors = list(parsed.get("errors", []) or [])
    result.saved = str(parsed.get("save", "")).startswith("SAVE_OK")

    if not done:
        result.error = "等待超时：Photoshop 可能仍在处理，请稍后手动确认文件状态"
        return result

    if save and result.saved:
        stage("独立校验改后文件…")
        ok, note = verify_replacement(src, valid_rules, before)
        result.verify_ok, result.verify_note = ok, note
        if not ok:
            result.error = f"改后独立校验未通过：{note}"
    else:
        result.verify_ok, result.verify_note = False, "文件未成功保存，跳过磁盘校验"
        if save and not result.saved:
            result.error = f"Photoshop 未能保存文件（{parsed.get('save', '未知错误')}）"
    return result
