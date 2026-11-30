from __future__ import annotations

import hashlib
import os
import re
import time
from pathlib import Path
from typing import Callable, Iterator, Optional

from .classifier import RECORDED_CATEGORIES, classify_extension
from .models import FileRecord
from .repository import Repository


# 算内容签名时每个文件最多读多少：头、尾各读这么多字节
SIGNATURE_CHUNK = 256 * 1024


def file_signature(path: Path, size: int) -> Optional[str]:
    """算一个内容签名，用来找重复素材。

    小文件整份读；大文件只读「头部 + 尾部」各 256KB，再把体积拼进哈希。
    这样几万个素材总共只读几百 MB，而不是几十 GB —— 对设计文件来说
    （PSD / AI 开头是结构头、结尾是收尾数据），头尾和体积都一致基本就是同一个文件。

    严格讲这是「疑似重复」的判据，不是密码学意义上的全文件哈希。
    读不了（占用 / 权限 / 0 字节）返回 None，不影响扫描继续。
    """
    if size <= 0:
        return None
    digest = hashlib.sha256()
    try:
        with open(path, "rb") as handle:
            if size <= SIGNATURE_CHUNK * 2:
                digest.update(handle.read())
            else:
                digest.update(handle.read(SIGNATURE_CHUNK))
                handle.seek(-SIGNATURE_CHUNK, os.SEEK_END)
                digest.update(handle.read(SIGNATURE_CHUNK))
    except OSError:
        return None
    digest.update(str(size).encode("ascii"))
    return digest.hexdigest()


def scan_root(
    root: Path | str,
    repository: Repository,
    on_progress: Optional[Callable[[int, int], None]] = None,
) -> list[int]:
    """增量扫描：遍历目录是必须的（用于发现新文件），但只有「新增/修改过」的文件
    才会写库——未变化的文件靠内存快照比对直接跳过，只刷新扫描时间戳。
    耗时从「∝文件总数」降为「∝变化量」，文件再多启动扫描也快。

    若扫描中途遇到无权限或 I/O 异常的子目录，记录错误并跳过 `mark_unavailable_not_seen`，
    避免把因权限暂时无法读取的存量素材误标为不可用。
    """
    root = Path(root).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(root)
    scan_time = time.time()
    snapshot = repository.get_file_snapshot()  # {path: (id, size, mtime, available, hash)}
    walk_errors: list[str] = []
    entries = list(_iter_recorded_entries(root, walk_errors))
    total = len(entries)
    changed: list[FileRecord] = []
    seen_paths: list[str] = []  # 未变化文件：只刷新扫描时间戳，避免被误判删除
    pending_hashes: list[tuple[int, str]] = []  # 存量文件补算的签名
    result: list[int] = []
    had_stat_error = False
    for index, (path, entry, category) in enumerate(entries, start=1):
        try:
            stat = entry.stat(follow_symlinks=True)
        except OSError:
            # 扫描过程中文件被移动/删除或无权访问，跳过而不是中断整个扫描
            had_stat_error = True
            if on_progress:
                on_progress(index, total)
            continue
        key = str(path)
        known = snapshot.get(key)
        relative_path = str(path.relative_to(root))
        if (
            known is not None
            and known[1] == stat.st_size
            and known[2] == stat.st_mtime
            and known[3]  # 已可用（未被标记删除）
            and known[5] == relative_path
        ):
            # 未变化：跳过写库，保留预览缓存，仅刷新时间戳
            seen_paths.append(key)
            if known[0] is not None:
                result.append(known[0])
                if known[4] is None:
                    signature = file_signature(path, stat.st_size)
                    if signature:
                        pending_hashes.append((known[0], signature))
        else:
            changed.append(FileRecord(
                absolute_path=key,
                relative_path=relative_path,
                file_name=path.name,
                extension=path.suffix.lower(),
                category=category,
                size_bytes=stat.st_size,
                modified_at=stat.st_mtime,
                last_scanned_at=scan_time,
                content_hash=file_signature(path, stat.st_size),
            ))
        if on_progress:
            on_progress(index, total)
    result.extend(repository.upsert_files(changed))
    repository.update_hashes(pending_hashes)
    repository.touch_seen_paths(seen_paths, scan_time)
    if not walk_errors and not had_stat_error:
        repository.mark_unavailable_not_seen(root, scan_time)
    return result


def _iter_recorded_entries(
    root: Path,
    error_collector: Optional[list[str]] = None,
) -> Iterator[tuple[Path, os.DirEntry[str], str]]:
    """使用 os.scandir 递归遍历 root，仅产出纳入素材库的文件条目（免去对无关文件的 stat 开销）。"""
    stack: list[Path] = [root]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                entries = list(it)
        except OSError as error:
            if error_collector is not None:
                error_collector.append(str(error))
            continue
        subdirs: list[Path] = []
        for entry in entries:
            name = entry.name
            if _skip_name(name):
                continue
            try:
                is_dir = entry.is_dir(follow_symlinks=False)
            except OSError as error:
                if error_collector is not None:
                    error_collector.append(str(error))
                continue
            if is_dir:
                if name.lower() not in _SKIP_DIRS and not _SCREENSHOT_DIR_RE.match(name):
                    subdirs.append(Path(entry.path))
                continue
            _, ext = os.path.splitext(name)
            category = classify_extension(ext)
            if category not in RECORDED_CATEGORIES:
                continue
            yield Path(entry.path), entry, category
        if subdirs:
            stack.extend(reversed(subdirs))


def _iter_files(
    root: Path,
    error_collector: Optional[list[str]] = None,
) -> Iterator[Path]:
    """遍历 root 下的文件；目录在遍历中途消失或无权限时记录错误并跳过，不抛出异常。"""

    def _on_error(error: OSError) -> None:
        if error_collector is not None:
            error_collector.append(str(error))
        return None

    for dirpath, dirnames, filenames in os.walk(root, onerror=_on_error):
        dirnames[:] = [
            name for name in dirnames
            if not _skip_name(name) and name.lower() not in _SKIP_DIRS
            and not _SCREENSHOT_DIR_RE.match(name)
        ]
        for name in filenames:
            if _skip_name(name):
                continue
            yield Path(dirpath) / name


_SKIP_DIRS = {
    "__pycache__", ".venv", "venv", "build", "dist", "node_modules",
    # 系统目录（扫整个 G 盘时跳过）
    "$recycle.bin", "system volume information", "$baksd", "$lbak",
    # 截图文件夹不进文件库
    "screenshots", "截图", "屏幕截图", "大屏截图",
}

# 系统截图文件夹（26年截图/25年截图…），不算设计素材，不入库
_SCREENSHOT_DIR_RE = re.compile(r"^\d{2}年截图$")

# 截图类文件名不入库
_SCREENSHOT_NAME_RE = re.compile(r"(屏幕截图|screenshot|截图)", re.IGNORECASE)


def _skip_name(name: str) -> bool:
    return bool(
        name.startswith("~$")
        or name.startswith(".")
        or name == "__pycache__"
        or _SCREENSHOT_NAME_RE.search(name)
    )
