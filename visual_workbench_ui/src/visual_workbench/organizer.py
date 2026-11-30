# -*- coding: utf-8 -*-
"""一键归档核心逻辑：扫描(只读) -> 移动计划 -> 分批执行(带撤销日志)。

按用户既有规则归位：
- 目标位置：{归档目录}\\{YY}年{M}月文件\\{分类子文件夹}
- 系统截图（Pictures\\Screenshots）单独放 {归档目录}\\{YY}年截图
- 用户创建的项目文件夹整体保留，不拆分
安全原则：
- 只移动、永不删除；
- 用路径边界排除已配置的产品库、资产库、归档目录及其祖先/后代；
- 每次移动及归档后处理均写入撤销日志，可完整回滚；
- 每批最多移动 BATCH_SIZE 个文件并逐一校验；
- 跳过系统目录、工具软件目录、缓存目录。
"""
from __future__ import annotations

import base64
import datetime
import json
import os
import re
import shutil
import sqlite3
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Optional

from .config import app_data_dir, database_path, user_known_folders

BATCH_SIZE = 10

# 整理范围：随手存文件的四个常用目录
SCAN_ROOTS = ["Desktop", "Downloads", "Documents", "Pictures"]

# 归档目标盘（默认沿用 G 盘目录习惯；若无 G 盘则回退到用户文档下的「视觉归档库」）
# 可在「设置」页更改；各函数都在调用时读取这个全局变量，所以 set_dest_drive() 立即生效。
DEFAULT_DEST_DRIVE = Path("G:/")
DEST_DRIVE = (
    DEFAULT_DEST_DRIVE
    if DEFAULT_DEST_DRIVE.exists()
    else (user_known_folders().get("Documents", Path.home() / "Documents") / "视觉归档库")
)


def set_dest_drive(path: "Path | str | None") -> Path:
    """设置归档目标位置。传空则恢复默认的 G:/（若本机无 G 盘则回退到用户文档下的「视觉归档库」）。"""
    global DEST_DRIVE
    text = str(path).strip() if path else ""
    if text:
        DEST_DRIVE = Path(text)
    elif DEFAULT_DEST_DRIVE.exists():
        DEST_DRIVE = DEFAULT_DEST_DRIVE
    else:
        docs = user_known_folders().get("Documents", Path.home() / "Documents")
        DEST_DRIVE = docs / "视觉归档库"
    return DEST_DRIVE


def is_dest_accessible() -> bool:
    """检查当前归档目标盘符/上级目录是否可访问（未插移动硬盘时返回 False）。"""
    try:
        if DEST_DRIVE.exists():
            return True
        anchor = Path(DEST_DRIVE.anchor) if DEST_DRIVE.anchor else DEST_DRIVE.parent
        if anchor and anchor.exists():
            return True
        parent = DEST_DRIVE.parent
        return bool(parent and parent != DEST_DRIVE and parent.exists())
    except OSError:
        return False


def describe_dest_status() -> tuple[str, bool]:
    """返回 (目标路径可访问状态说明, 是否可访问)，供设置页与归档页统一调用。"""
    accessible = is_dest_accessible()
    if DEST_DRIVE.exists():
        return "可访问", True
    if accessible:
        return "就绪（首次归档时自动创建目录）", True
    return "当前访问不到（请连接移动硬盘或修改归档位置）", False


FOLDER_MONTH = "{yy}年{m}月文件"        # 所有年份统一按月
FOLDER_SCREENSHOT = "截图"
_MONTH_DIR_RE = re.compile(r"\d{2}年\d{1,2}月文件")

# 月份文件夹内的分类子文件夹名（用户指定）
CATEGORY_EXTS = {
    "设计源文件": {".psd", ".psb", ".ai", ".eps", ".cdr", ".indd", ".sketch", ".fig",
                  ".xcf", ".aep", ".prproj", ".c4d"},
    "图片": {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".svg"},
    "字体": {".ttf", ".otf", ".ttc"},
    "视频": {".mp4", ".mov", ".avi", ".mkv", ".webm"},
    "文档": {".pdf", ".xls", ".xlsx", ".doc", ".docx", ".pptx", ".csv"},
    "压缩包": {".zip", ".rar", ".7z"},
}

# 绝对不能动的目录（工具、软件、缓存、聊天记录、产品库等），小写匹配
EXCLUDE_DIRS = {
    # 系统与开发
    "windows", "program files", "program files (x86)", "appdata",
    "$recycle.bin", "system volume information", "node_modules", ".git",
    "__pycache__", ".venv", "venv", "build", "dist", "anaconda3",
    # 工具软件文件夹（桌面上的）
    "5347345734", "visual_workbench_windows_package", "comfyui-manager",
    "psdthumbfree-win-x64", "pstoplevelgroupexporter-portable", "格式方舟",
    "psd文件角标工具", "jimeng-liquor-visual-prompts-windows-package",
    "流量看板工具_windows打包包", "visual_workbench_ui",
    # 软件数据 / 缓存 / 聊天记录
    "adobe", "dseetem", "wechat files", "wps cloudfiles", "onedrive",
    "tencent files", "dingtalk",
    # 应用数据 / 系统用户目录（整文件夹规则必须避开，否则会搬走软件数据）
    "wxwork", "wechat", "weixin", "qq", "dwgcloudgallery", "mycad",
    "dsh-desktop", "my music", "my pictures", "my videos", "saved games",
    "favorites", "contacts", "searches", "links", "3d objects",
    "creative cloud files", "dropbox", "google drive", "icloud", "my games",
    "visual studio 2022", "intel", "hp", "lenovo", "edge", "chrome",
    "windowsapps", ".thumbnails", ".cache", "系统默认",
    # 用户指定保护：产品图库与默认归档库，不做分类搬移
    "劲牌产品png", "视觉产品库png", "视觉归档库", ".visual-workbench-data",
}
EXCLUDE_FILES = {"desktop.ini", "thumbs.db"}

CATEGORY_ORDER = list(CATEGORY_EXTS)

# ── 系统截图专用规则 ──
SCREENSHOT_DIR_NAMES = {"screenshots", "截图", "屏幕截图"}
SCREENSHOT_EXTS = {".png", ".jpg", ".jpeg"}


def _safe_resolve(path: Path) -> Path:
    try:
        return path.expanduser().resolve()
    except OSError:
        return Path(os.path.abspath(str(path)))


def _read_protection_settings(*, strict: bool = False) -> dict[str, str]:
    """单次 SQLite 读取归档/资产库相关设置，避免校验阶段重复开关数据库。"""
    settings_map: dict[str, str] = {}
    try:
        db_file = database_path()
        if db_file.exists():
            conn = sqlite3.connect(str(db_file), timeout=2.0)
            try:
                rows = conn.execute(
                    "SELECT key, value FROM settings WHERE key IN "
                    "('root_directory', 'product_library_root', 'product_folder', 'archive_dest', 'wecom_root')"
                ).fetchall()
                for key, val in rows:
                    if val is not None:
                        settings_map[str(key)] = str(val).strip()
            finally:
                conn.close()
    except (OSError, sqlite3.Error):
        if strict:
            raise
    return settings_map


def _build_protected_paths(
    settings_map: dict[str, str],
    docs: Path,
    extra_paths: Optional[Iterable[Path | str]] = None,
    *,
    include_archive: bool = True,
) -> list[Path]:
    candidates: list[Path] = [
        docs / "视觉产品库PNG",
        docs / "劲牌产品PNG",
        Path("G:/劲牌产品PNG"),
        Path("G:/视觉产品库PNG"),
    ]
    if include_archive:
        candidates.extend((DEST_DRIVE, docs / "视觉归档库"))
    try:
        candidates.append(app_data_dir())
    except OSError:
        pass

    root_dir = settings_map.get("root_directory", "")
    for key, val in settings_map.items():
        if not val:
            continue
        if key == "archive_dest" and not include_archive:
            continue
        if key == "product_folder" and not os.path.isabs(val):
            if root_dir:
                candidates.append(Path(root_dir) / val)
            candidates.append(docs / val)
        else:
            candidates.append(Path(val))

    if extra_paths:
        for p in extra_paths:
            if p:
                candidates.append(Path(p))

    resolved_list: list[Path] = []
    seen: set[str] = set()
    for c in candidates:
        res = _safe_resolve(c)
        key = str(res).lower()
        if key not in seen:
            seen.add(key)
            resolved_list.append(res)
    return resolved_list


def _protected_paths(
    extra_paths: Optional[Iterable[Path | str]] = None,
    *, include_archive: bool = True, strict: bool = False,
) -> list[Path]:
    """收集所有受保护的目录路径（产品库、资产库、归档目标目录、应用数据目录等）。"""
    docs = user_known_folders().get("Documents", Path.home() / "Documents")
    settings_map = _read_protection_settings(strict=strict)
    return _build_protected_paths(
        settings_map, docs, extra_paths, include_archive=include_archive,
    )


def is_protected_boundary(
    candidate: Path,
    protected: Optional[list[Path]] = None,
    *,
    check_ancestor: bool = True,
) -> bool:
    """判断 candidate 是否触碰受保护目录的路径边界。

    - 若 candidate 等于某个受保护目录，或位于受保护目录内部（后代）-> True（绝不扫描/移动）
    - 若 check_ancestor=True 且 candidate 是某个受保护目录的祖先目录 -> True（绝不作为整文件夹搬走）
    """
    prot_list = protected if protected is not None else _protected_paths()
    cand_res = _safe_resolve(candidate)
    cand_str = str(cand_res).lower()
    for prot in prot_list:
        prot_str = str(prot).lower()
        if cand_str == prot_str:
            return True
        if prot in cand_res.parents:
            return True
        if check_ancestor and cand_res in prot.parents:
            return True
    return False


def _screenshot_dest_dir(mtime_dt: datetime.datetime) -> Path:
    """系统截图的归档目标：复用已存在的 {DEST_DRIVE}\\{yy}年截图，不存在时才新建。"""
    yy = f"{mtime_dt.year % 100:02d}"
    if DEST_DRIVE.is_dir():
        try:
            existing = [d for d in DEST_DRIVE.iterdir()
                        if d.is_dir() and d.name in (f"{yy}年截图", FOLDER_SCREENSHOT)]
            if existing:
                existing.sort(key=lambda d: (d.name != f"{yy}年截图", -d.stat().st_mtime))
                return existing[0]
        except OSError:
            pass
    return DEST_DRIVE / f"{yy}年截图"


def _is_screenshot_dir(path: Path) -> bool:
    """判断是否系统截图文件夹（按名字，含 GBK 之外的变体）。"""
    return path.name.lower() in SCREENSHOT_DIR_NAMES


def categorize(ext: str) -> str | None:
    ext = ext.lower()
    for cat, exts in CATEGORY_EXTS.items():
        if ext in exts:
            return cat
    return None


@dataclass
class MoveRecord:
    src: str
    dst: str
    category: str
    month: str
    size: int
    mtime: str


@dataclass
class ScanResult:
    generated_at: str
    records: list[MoveRecord] = field(default_factory=list)
    dest_root: str = ""
    protected_paths: list[str] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.records)

    @property
    def total_bytes(self) -> int:
        return sum(r.size for r in self.records)

    def count_by_category(self) -> dict[str, int]:
        result: dict[str, int] = {}
        for r in self.records:
            result[r.category] = result.get(r.category, 0) + 1
        ordered = {cat: result[cat] for cat in CATEGORY_ORDER if cat in result}
        for cat, count in result.items():
            if cat not in ordered:
                ordered[cat] = count
        return ordered


def _iter_roots() -> list[Path]:
    known = user_known_folders()
    home = Path.home()
    roots: list[Path] = []
    seen: set[str] = set()
    for name in SCAN_ROOTS:
        for candidate in (known.get(name), home / name):
            if candidate is not None and candidate.is_dir():
                try:
                    key = str(candidate.resolve()).lower()
                except OSError:
                    key = str(candidate).lower()
                if key not in seen:
                    seen.add(key)
                    roots.append(candidate)
    return roots


def _folder_scan(
    folder: Path,
    protected: Optional[list[Path]] = None,
) -> tuple[datetime.datetime, int, bool]:
    """一次遍历返回 (最新修改时间, 文件总大小, 是否含设计文件)。
    是否含设计文件用于判断「该文件夹是不是设计项目夹」，避免把应用/缓存目录整体搬走。"""
    newest = folder.stat().st_mtime
    total_size = 0
    has_design = False
    prot_list = protected if protected is not None else _protected_paths()
    for dirpath, dirnames, filenames in os.walk(folder):
        root_p = Path(dirpath)
        dirnames[:] = [
            d for d in dirnames
            if d.lower() not in EXCLUDE_DIRS
            and not d.startswith(".")
            and not is_protected_boundary(root_p / d, prot_list, check_ancestor=True)
        ]
        for name in filenames:
            if name.lower() in EXCLUDE_FILES or name.startswith("~$"):
                continue
            full = os.path.join(dirpath, name)
            try:
                st = os.stat(full)
            except OSError:
                continue
            total_size += st.st_size
            if st.st_mtime > newest:
                newest = st.st_mtime
            if not has_design and categorize(os.path.splitext(name)[1]):
                has_design = True
    return datetime.datetime.fromtimestamp(newest), total_size, has_design


def unique_dest(dst: Path) -> Path:
    if not dst.exists():
        return dst
    stem, suffix = dst.stem, dst.suffix
    i = 1
    while (dst.with_name(f"{stem}_{i}{suffix}")).exists():
        i += 1
    return dst.with_name(f"{stem}_{i}{suffix}")


def scan(
    on_progress: Optional[Callable[[int, int], None]] = None,
    on_done: Optional[Callable[[ScanResult], None]] = None,
    extra_protected: Optional[Iterable[Path | str]] = None,
) -> ScanResult:
    """只读扫描，生成移动计划（不写库不移动）。

    规则：
    - 散落的单文件 → 按修改时间归入 {归档目录}\\{yy}年{m}月文件\\{分类}\\
    - 用户创建的文件夹 → 不拆分，整个文件夹归入 {归档目录}\\{yy}年{m}月文件\\（按夹内最新修改时间定月份）
    - Pictures\\Screenshots 系统截图：不整体搬运文件夹；只移动里面的散截图，
      并入已有的 {归档目录}\\{yy}年截图（无则新建），避免反复归档产生 截图_1/_2/_3
    - 已配置的产品库（如 文档/视觉产品库PNG）、资产库、归档目录及其祖先/后代严格排除。
    """
    records: list[MoveRecord] = []
    extra_protected = list(extra_protected or [])
    entries: list[tuple[Path, bool]] = []  # (path, is_dir)
    shot_files: list[Path] = []            # 系统截图文件夹内的散截图
    protected = _protected_paths(extra_protected)

    for root in _iter_roots():
        # 如果某个扫描根目录本身就在归档盘/受保护目录内部（不含祖先关系），直接跳过
        if is_protected_boundary(root, protected, check_ancestor=False):
            continue
        try:
            children = list(root.iterdir())
        except OSError:
            continue
        for entry in sorted(children, key=lambda p: p.name):
            name = entry.name
            if name.lower() in EXCLUDE_FILES or name.startswith(("~$", ".")):
                continue
            try:
                entry.stat()
            except OSError:
                continue
            if entry.is_symlink() or (hasattr(os.path, "isjunction") and os.path.isjunction(entry)):
                continue
            if entry.is_dir():
                if name.lower() in EXCLUDE_DIRS:
                    continue
                # 路径边界保护：排除产品库、资产库、归档目录及其祖先/后代
                if is_protected_boundary(entry, protected, check_ancestor=True):
                    continue
                # 系统截图文件夹：只收集里面的散截图，文件夹本身不进计划
                if _is_screenshot_dir(entry):
                    try:
                        for f in entry.iterdir():
                            if (f.is_file() and f.suffix.lower() in SCREENSHOT_EXTS
                                    and f.name.lower() not in EXCLUDE_FILES):
                                shot_files.append(f)
                    except OSError:
                        pass
                    continue
                entries.append((entry, True))
            else:
                if is_protected_boundary(entry, protected, check_ancestor=False):
                    continue
                if categorize(entry.suffix):
                    entries.append((entry, False))
    # 系统截图：并入已有的 YY年截图 文件夹（按年份缓存目标目录，避免重复扫描 DEST_DRIVE）
    shot_dest_cache: dict[str, Path] = {}
    for f in shot_files:
        try:
            st = f.stat()
        except OSError:
            continue
        mt_dt = datetime.datetime.fromtimestamp(st.st_mtime)
        yy = f"{mt_dt.year % 100:02d}"
        dest_dir = shot_dest_cache.get(yy)
        if dest_dir is None:
            dest_dir = _screenshot_dest_dir(mt_dt)
            shot_dest_cache[yy] = dest_dir
        records.append(MoveRecord(
            src=str(f), dst=str(dest_dir / f.name),
            category="系统截图", month=mt_dt.strftime("%Y-%m"),
            size=st.st_size, mtime=mt_dt.strftime("%Y-%m-%d %H:%M"),
        ))
    total = len(entries)
    for idx, (entry, is_dir) in enumerate(entries, start=1):
        name = entry.name
        try:
            st = entry.stat()
        except OSError:
            if on_progress:
                on_progress(idx, total)
            continue
        if is_dir:
            mt_dt, size, has_design = _folder_scan(entry, protected=protected)
            if not has_design:
                # 不含任何设计文件的文件夹（应用/缓存/普通资料夹）→ 不归档，避免搬走软件数据
                if on_progress:
                    on_progress(idx, total)
                continue
            yy, m = f"{mt_dt.year % 100:02d}", mt_dt.month
            month = mt_dt.strftime("%Y-%m")
            dest_dir = DEST_DRIVE / FOLDER_MONTH.format(yy=yy, m=m) / name
            cat_label = "整文件夹"
            records.append(MoveRecord(
                src=str(entry), dst=str(dest_dir), category=cat_label,
                month=month, size=size, mtime=mt_dt.strftime("%Y-%m-%d %H:%M"),
            ))
        else:
            cat = categorize(entry.suffix)
            if not cat:
                if on_progress:
                    on_progress(idx, total)
                continue
            mt_dt = datetime.datetime.fromtimestamp(st.st_mtime)
            yy, m = f"{mt_dt.year % 100:02d}", mt_dt.month
            dest_dir = DEST_DRIVE / FOLDER_MONTH.format(yy=yy, m=m) / cat
            month = mt_dt.strftime("%Y-%m")
            records.append(MoveRecord(
                src=str(entry), dst=str(dest_dir / entry.name),
                category=cat, month=month, size=st.st_size,
                mtime=mt_dt.strftime("%Y-%m-%d %H:%M"),
            ))
        if on_progress:
            on_progress(idx, total)
    result = ScanResult(
        generated_at=datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        records=records,
        dest_root=str(_safe_resolve(DEST_DRIVE)),
        protected_paths=[str(p) for p in (extra_protected or [])],
    )
    save_plan(result)
    if on_done:
        on_done(result)
    return result


def describe_dest() -> str:
    """给界面展示的目标位置说明（动态使用当前年月与真实归档根目录）。"""
    now = datetime.datetime.now()
    yy = f"{now.year % 100:02d}"
    m = now.month
    base = str(DEST_DRIVE).rstrip("\\/")
    sep = "\\" if ("\\" in base or os.name == "nt") else "/"
    return f"{base}{sep}{yy}年{m}月文件{sep}{{设计源文件|图片|…|整个文件夹}}"


# ---------- 计划持久化 ----------

def _plan_file() -> Path:
    return app_data_dir() / "organizer_plan.json"


def _undo_log() -> Path:
    return app_data_dir() / "organizer_undo.jsonl"


def save_plan(result: ScanResult) -> None:
    data = {
        "generated_at": result.generated_at,
        "dest_root": result.dest_root or str(_safe_resolve(DEST_DRIVE)),
        "protected_paths": result.protected_paths,
        "moves": [r.__dict__ for r in result.records],
    }
    _atomic_write(_plan_file(), json.dumps(data, ensure_ascii=False).encode("utf-8"))


def load_plan() -> ScanResult | None:
    f = _plan_file()
    if not f.exists():
        return None
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
        records = [MoveRecord(**m) for m in data.get("moves", [])]
        return ScanResult(
            generated_at=data.get("generated_at", ""), records=records,
            dest_root=data.get("dest_root", ""),
            protected_paths=data.get("protected_paths", []),
        )
    except (OSError, ValueError, TypeError, AttributeError):
        return None


# ---------- 执行 / 回滚 ----------

@dataclass
class ApplyReport:
    moved: int = 0
    failed: list[tuple[str, str]] = field(default_factory=list)
    session_id: str = ""


def _append_journal(entry: dict) -> None:
    """Write-ahead journal: an action is never started until its intent is durable."""
    with _undo_log().open("a+b") as stream:
        stream.seek(0, os.SEEK_END)
        if stream.tell():
            stream.seek(-1, os.SEEK_END)
            if stream.read(1) != b"\n":
                stream.write(b"\n")  # Keep a torn final line separate from new events.
        stream.write((json.dumps(entry, ensure_ascii=False) + "\n").encode("utf-8"))
        stream.flush()
        os.fsync(stream.fileno())


def _begin_action(kind: str, **fields) -> dict:
    action = {"op_id": uuid.uuid4().hex, "kind": kind, **fields}
    _append_journal(action)
    return action


def _finish_action(action: dict) -> None:
    _append_journal({"__done__": action["op_id"]})


def _read_sessions() -> list[dict]:
    """Read v2 and original JSONL logs without rewriting or discarding failures."""
    if not _undo_log().exists():
        return []
    sessions: list[dict] = []
    current = {"actions": [], "done": set(), "undone": set()}
    actions: dict[str, tuple[dict, dict]] = {}
    # A crash can leave a partial UTF-8 code point at the tail. Replacement
    # keeps all earlier durable records readable; the malformed line is then
    # ignored by JSON parsing.
    for line_no, line in enumerate(
            _undo_log().read_text(encoding="utf-8", errors="replace").splitlines()):
        try:
            entry = json.loads(line)
        except (ValueError, TypeError):
            continue
        if not isinstance(entry, dict):
            continue
        if entry.get("__session__"):
            if current["actions"] or current.get("session_id"):
                sessions.append(current)
            current = {**entry, "actions": [], "done": set(), "undone": set()}
        elif "__done__" in entry or "__undone__" in entry:
            key = "__done__" if "__done__" in entry else "__undone__"
            found = actions.get(entry[key])
            if found:
                found[0]["done" if key == "__done__" else "undone"].add(entry[key])
        elif "kind" in entry or "__summary__" in entry or ("src" in entry and "dst" in entry):
            if "op_id" not in entry:
                entry["op_id"] = f"legacy:{line_no}"
                entry["legacy"] = True
                entry["kind"] = "summary" if "__summary__" in entry else "move"
                current["done"].add(entry["op_id"])
            current["actions"].append(entry)
            actions[entry["op_id"]] = (current, entry)
    if current["actions"] or current.get("session_id"):
        sessions.append(current)
    return sessions


def _journal_mkdir(directory: Path) -> None:
    missing = []
    current = directory
    while not current.exists() and current != current.parent:
        missing.append(current)
        current = current.parent
    if not current.exists():
        raise OSError(f"目标根路径不可访问：{current}")
    for path in reversed(missing):
        action = _begin_action("mkdir", path=str(path))
        path.mkdir()  # Do not claim ownership of a directory created by another process.
        _finish_action(action)


def _journal_move(src: Path, dst: Path, *, post_process: bool = False) -> Path:
    _journal_mkdir(dst.parent)
    final_dst = unique_dest(dst)
    action = _begin_action("move", src=str(src), dst=str(final_dst), post_process=post_process)
    shutil.move(str(src), str(final_dst))
    if src.exists() or not final_dst.exists():
        raise OSError(f"移动后校验失败：{src} → {final_dst}")
    _finish_action(action)
    return final_dst


def _atomic_write(path: Path, data: bytes) -> None:
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temporary.open("xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _target_boundaries(dest_root: Path, protected: list[Path]) -> list[Path]:
    """目标校验用的保护边界：剔除「归档根自身及其祖先」。

    常见配置是素材库根目录 = 归档目录（例如两者都是 G:\\）。这时
    root_directory 会出现在保护列表里，而归档目标恰好全都位于它下面——
    如果不剔除，任何归档都会被判成「目标触碰受保护目录」，表现为
    「成功移动 0 个文件」。归档根内部真正需要保护的子目录（产品库、
    资产库等）仍然保留在边界里。
    """
    root = _safe_resolve(dest_root)
    boundaries: list[Path] = []
    for path in protected:
        resolved = _safe_resolve(path)
        if resolved == root or resolved in root.parents:
            continue
        boundaries.append(path)
    return boundaries


def _validate_target(
    path: Path,
    dest_root: Path,
    protected: list[Path],
    *,
    boundaries: list[Path] | None = None,
) -> None:
    resolved = _safe_resolve(path)
    if resolved == dest_root or dest_root not in resolved.parents:
        raise ValueError(f"目标不在当前归档目录内，请重新扫描：{path}")
    effective = boundaries if boundaries is not None else _target_boundaries(dest_root, protected)
    if is_protected_boundary(resolved, effective):
        raise ValueError(f"目标触碰受保护目录，请重新扫描：{path}")


def _validate_destination(
    dest_root: str,
    *,
    settings_map: dict[str, str] | None = None,
    docs: Path | None = None,
) -> None:
    if not dest_root or _safe_resolve(Path(dest_root)) != _safe_resolve(DEST_DRIVE):
        raise ValueError("归档位置已变更或旧计划缺少目标信息，请重新扫描")
    if settings_map is None:
        settings_map = _read_protection_settings(strict=True)
    if "archive_dest" in settings_map:
        configured = settings_map["archive_dest"]
        docs_dir = docs if docs is not None else user_known_folders().get("Documents", Path.home() / "Documents")
        default = DEFAULT_DEST_DRIVE if DEFAULT_DEST_DRIVE.exists() else (docs_dir / "视觉归档库")
        if _safe_resolve(Path(configured) if configured else default) != _safe_resolve(Path(dest_root)):
            raise ValueError("设置中的归档位置已变更，请重新扫描")


def _validate_plan(plan: ScanResult) -> None:
    docs = user_known_folders().get("Documents", Path.home() / "Documents")
    settings_map = _read_protection_settings(strict=True)
    _validate_destination(plan.dest_root, settings_map=settings_map, docs=docs)
    protected = _build_protected_paths(settings_map, docs, plan.protected_paths, include_archive=True)
    target_protected = _build_protected_paths(settings_map, docs, plan.protected_paths, include_archive=False)
    root = _safe_resolve(DEST_DRIVE)
    boundaries = _target_boundaries(root, target_protected)
    for rec in plan.records:
        source = Path(rec.src)
        if is_protected_boundary(source, protected):
            raise ValueError(f"源路径触碰当前受保护目录，请重新扫描：{source}")
        _validate_target(Path(rec.dst), root, target_protected, boundaries=boundaries)
        if not source.exists():
            raise ValueError(f"源路径已变化，请重新扫描：{source}")


def apply_moves(on_progress: Optional[Callable[[int, int], None]] = None,
                on_batch: Optional[Callable[[int], None]] = None) -> ApplyReport:
    """Revalidate the whole preview, then journal each operation before mutation."""
    plan = load_plan()
    report = ApplyReport()
    if not plan:
        report.failed.append(("", "没有可用的整理计划，请先扫描"))
        return report
    try:
        _validate_plan(plan)
        if not plan.records:
            return report
        report.session_id = uuid.uuid4().hex
        _append_journal({"__session__": True, "version": 2, "session_id": report.session_id,
                         "dest_root": plan.dest_root, "protected_paths": plan.protected_paths})
    except Exception as exc:
        report.failed.append(("", str(exc)))
        return report
    total = len(plan.records)
    for i, rec in enumerate(plan.records, 1):
        try:
            # Settings may also change while a batch is running.
            _validate_plan(ScanResult(plan.generated_at, [rec], plan.dest_root, plan.protected_paths))
            _journal_move(Path(rec.src), Path(rec.dst))
            report.moved += 1
        except Exception as exc:
            report.failed.append((rec.src, str(exc)))
            # A journal failure can leave an action pending; do not start more actions.
            break
        if on_batch and (i % BATCH_SIZE == 0 or i == total):
            on_batch(report.moved)
        if on_progress:
            on_progress(i, total)
    return report


def _undo_action(entry: dict, completed: bool) -> bool:
    """Return True only for an original move that has been restored."""
    kind = entry["kind"]
    if kind == "mkdir":
        directory = Path(entry["path"])
        # A pending mkdir cannot prove directory ownership after a crash.
        if completed and directory.exists():
            directory.rmdir()  # Empty only; never delete contents or historic directories.
        return False
    if kind == "summary":
        path = Path(entry["__summary__"])
        if "prev_bytes" in entry:
            previous = entry["prev_bytes"]
            content = base64.b64decode(previous) if previous is not None else None
        else:  # Original logs stored UTF-8 text.
            previous = entry.get("prev_content")
            content = str(previous).encode("utf-8") if previous is not None else None
        if content is None:
            path.unlink(missing_ok=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            _atomic_write(path, content)
        return False
    if kind != "move":
        raise ValueError(f"未知撤销动作：{kind}")
    src, dst = Path(entry["src"]), Path(entry["dst"])
    if entry.get("legacy") and not dst.exists() and not src.exists():
        for sub in ("归档汇总", *CATEGORY_EXTS):
            candidate = dst.parent / sub / dst.name
            if candidate.exists():
                dst = candidate
                break
    if dst.exists():
        if src.exists():
            raise FileExistsError(f"原位置已存在，未覆盖；请解决冲突后重试：{src}")
        src.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(dst), str(src))
        if dst.exists() or not src.exists():
            raise OSError(f"撤销后校验失败：{src}")
        return not entry.get("post_process", False)
    if not src.exists():
        raise FileNotFoundError(f"源与目标均不存在，保留记录供重试：{src} / {dst}")
    # A pending action that never ran, or an undo completed just before a crash.
    return completed and not entry.get("post_process", False)


def undo_last(on_progress: Optional[Callable[[int, int], None]] = None,
              on_error: Optional[Callable[[str, str], None]] = None) -> int:
    """Undo the last unfinished session. Failed actions stay retryable in the log."""
    sessions = _read_sessions()
    session = next((s for s in reversed(sessions)
                    if any(a["op_id"] not in s["undone"] for a in s["actions"])), None)
    if session is None:
        return 0
    pending = [a for a in reversed(session["actions"]) if a["op_id"] not in session["undone"]]
    restored = 0
    for index, entry in enumerate(pending, 1):
        try:
            moved = _undo_action(entry, entry["op_id"] in session["done"])
            _append_journal({"__undone__": entry["op_id"]})
            restored += int(moved)
        except Exception as exc:
            if on_error:
                on_error(entry.get("src", entry.get("path", entry.get("__summary__", ""))), str(exc))
        if on_progress:
            on_progress(index, len(pending))
    return restored


def _generate_summary(month_dir: Path) -> dict:
    """Snapshot original bytes before replacing a summary, regardless of encoding."""
    summary = month_dir / "归档汇总.txt"
    previous = summary.read_bytes() if summary.exists() else None
    lines = ["=" * 50, f"  {month_dir.name} · 归档汇总", "=" * 50, "", "【分类文件夹】"]
    total = 0
    for category in CATEGORY_EXTS:
        folder = month_dir / category
        count = sum(1 for path in folder.rglob("*") if path.is_file()) if folder.is_dir() else 0
        if count:
            lines.append(f"  {category}/  {count} 个文件")
            total += count
    project_folders = [p for p in month_dir.iterdir()
                       if p.is_dir() and p.name not in CATEGORY_EXTS and p.name != "归档汇总"]
    legacy_projects = month_dir / "归档汇总"
    if legacy_projects.is_dir():
        project_folders.extend(p for p in legacy_projects.iterdir() if p.is_dir())
    if project_folders:
        lines.extend(("", "【归档汇总（项目文件夹，整体保留）】"))
        for folder in sorted(project_folders):
            count = sum(1 for path in folder.rglob("*") if path.is_file())
            lines.append(f"  {folder.name}/  {count} 个文件")
            total += count
    lines.extend(("", f"【合计】{total} 个文件"))
    action = _begin_action("summary", __summary__=str(summary),
                           prev_bytes=base64.b64encode(previous).decode("ascii") if previous is not None else None)
    _atomic_write(summary, "\n".join(lines).encode("utf-8"))
    _finish_action(action)
    return action


def post_process_month_folders(
    on_progress: Optional[Callable[[int, int], None]] = None,
    *, session_id: str | None = None,
) -> tuple[int, int]:
    """Update summaries only for this session's months; never rearrange any entries."""
    sessions = _read_sessions()
    if not sessions:
        return 0, 0
    session = sessions[-1]
    # Legacy journals lack reliable ownership. They can be undone, not post-processed.
    if session.get("version") != 2 or (session_id is not None and session.get("session_id") != session_id):
        return 0, 0
    if session["undone"]:
        raise ValueError("本次整理已开始撤销，不能继续后处理")
    _validate_destination(session["dest_root"])
    root = _safe_resolve(Path(session["dest_root"]))
    original_moves = [a for a in session["actions"] if a["kind"] == "move"
                      and not a.get("post_process") and a["op_id"] in session["done"]]
    touched: set[Path] = set()
    for action in original_moves:
        resolved_entry = _safe_resolve(Path(action["dst"]))
        if not resolved_entry.is_relative_to(root):
            continue
        relative = resolved_entry.relative_to(root)
        if not relative.parts or not _MONTH_DIR_RE.fullmatch(relative.parts[0]):
            continue
        month_dir = root / relative.parts[0]
        touched.add(month_dir)
    for index, month_dir in enumerate(sorted(touched), 1):
        # Re-read protection settings before every write, including summary updates.
        _validate_destination(session["dest_root"])
        protected = _protected_paths(session.get("protected_paths"), include_archive=False, strict=True)
        _validate_target(month_dir / "归档汇总.txt", root, protected)
        _generate_summary(month_dir)
        if on_progress:
            on_progress(index, len(touched))
    return 0, len(touched)


def fmt_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f}{unit}" if unit == "B" else f"{n:.1f}{unit}"
        n /= 1024
    return f"{n:.1f}GB"
