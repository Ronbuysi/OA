"""File and database work for product import, independent of widget state."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from PySide6.QtGui import QImageReader

from .classifier import classify_extension
from .image_analysis import analyze_alpha, judge_transparent
from .models import FileRecord
from .scanner import file_signature

IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")
_RESERVED = re.compile(r"^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\.|$)", re.I)


def validate_component(value: str, label: str = "系列名称") -> str:
    value = value.strip()
    if (not value or value in (".", "..") or value.endswith((".", " "))
            or len(value) > 120 or _RESERVED.match(value)
            or any(ord(c) < 32 or c in '\\/:*?"<>|' for c in value)):
        raise ValueError(f"{label}无效：不能使用路径、保留名称或以点结尾的名称")
    return value


def series_directory(root: Path, series: str) -> Path:
    root = root.resolve()
    candidate = root / validate_component(series)
    resolved = candidate.resolve()
    if resolved == root or not resolved.is_relative_to(root):
        raise ValueError("系列目录必须位于产品库内")
    return candidate


@dataclass(frozen=True)
class ImportRequest:
    root: Path
    paths: tuple[str, ...]
    series: str
    custom_name: str = ""
    move_files: bool = False


@dataclass(frozen=True)
class ImportedImage:
    path: str
    name: str
    size: int
    mtime: float
    width: int
    height: int
    has_alpha: bool


@dataclass
class ImportResult:
    series: str
    images: list[ImportedImage] = field(default_factory=list)
    succeeded: list[tuple[str, str]] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)
    failed: list[tuple[str, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    db_error: str | None = None
    cancelled: bool = False

    def report(self) -> dict:
        return {key: getattr(self, key) for key in
                ("series", "succeeded", "skipped", "failed", "warnings", "db_error", "cancelled")}


def same_content(first: Path, second: Path) -> bool:
    size = first.stat().st_size
    if size != second.stat().st_size:
        return False
    if file_signature(first, size) != file_signature(second, size):
        return False
    def digest(path: Path) -> bytes:
        result = hashlib.sha256()
        with path.open("rb") as stream:
            while block := stream.read(1024 * 1024):
                result.update(block)
        return result.digest()

    return digest(first) == digest(second)


def _copy_exclusive(source: Path, destination: Path, root: Path) -> Path:
    resolved_root = root.resolve()
    source_stat = source.stat()
    for count in range(100000):
        target = destination if count == 0 else destination.with_name(f"{destination.stem}_{count}{destination.suffix}")
        if not target.resolve().is_relative_to(resolved_root):
            raise ValueError("目标文件必须位于产品库内")
        try:
            handle = target.open("xb")
        except FileExistsError:
            continue
        try:
            with handle, source.open("rb") as incoming:
                shutil.copyfileobj(incoming, handle, length=1024 * 1024)
                handle.flush()
                os.fsync(handle.fileno())
            try:
                os.utime(target, ns=(source_stat.st_atime_ns, source_stat.st_mtime_ns))
            except OSError:
                pass
            return target
        except BaseException:
            target.unlink(missing_ok=True)
            raise
    raise OSError("同名文件过多，无法分配新文件名")


def import_images(request: ImportRequest, repository, *,
                  on_progress: Callable[[int, int, str], None] | None = None,
                  should_cancel: Callable[[], bool] | None = None) -> ImportResult:
    folder = series_directory(request.root, request.series)
    result = ImportResult(request.series)
    paths: list[Path] = []
    seen = set()
    for raw in request.paths:
        parent = Path(raw)
        try:
            is_dir = parent.is_dir()
        except OSError:
            continue
        if is_dir:
            def _iter_dir(root_dir: Path):
                for dirpath, _dirnames, filenames in os.walk(root_dir, onerror=lambda _e: None):
                    for fn in filenames:
                        yield Path(dirpath) / fn
            candidates = _iter_dir(parent)
        else:
            candidates = (parent,)
        for path in candidates:
            if should_cancel and should_cancel():
                result.cancelled = True
                return result
            try:
                if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES:
                    key = str(path.resolve()).casefold()
                    if key not in seen:
                        seen.add(key)
                        paths.append(path)
            except OSError:
                continue
    if not paths:
        return result
    folder.mkdir(parents=True, exist_ok=True)
    custom = request.custom_name.strip()
    if custom:
        validate_component(custom, "产品名称/前缀")
    records = []
    asset_root = repository.get_root_directory()
    root_base = Path(asset_root).resolve() if asset_root else request.root.resolve()
    for index, source in enumerate(paths):
        if should_cancel and should_cancel():
            result.cancelled = True
            break
        if on_progress:
            on_progress(index, len(paths), source.name)
        try:
            name = source.name
            if custom and len(paths) == 1:
                stem = Path(custom).stem if custom.lower().endswith(IMAGE_SUFFIXES) else custom
                name = f"{stem}{source.suffix.lower()}"
            elif custom:
                name = f"{custom}{source.stem}{source.suffix.lower()}"
            validate_component(Path(name).stem, "产品文件名")
            destination = folder / name
            same_file = destination.exists() and source.samefile(destination)
            if not same_file and destination.is_file() and same_content(source, destination):
                result.skipped.append((source.name, f"与库内「{destination.name}」逐字节内容一致，已跳过"))
                continue
            reader = QImageReader(str(source))
            dimensions = reader.size()
            if not dimensions.isValid():
                raise ValueError("图片无法读取")
            alpha = judge_transparent(analyze_alpha(source))
            if not same_file:
                source_stat = source.stat()
                destination = _copy_exclusive(source, destination, request.root)
                if request.move_files:
                    current = source.stat()
                    if ((current.st_size, current.st_mtime_ns) !=
                            (source_stat.st_size, source_stat.st_mtime_ns)
                            or not same_content(source, destination)):
                        result.warnings.append(f"{source.name}：复制期间源文件变化，已保留原文件")
                    else:
                        try:
                            source.unlink()
                        except OSError as exc:
                            result.warnings.append(f"{source.name}：已入库，但原文件未删除：{exc}")
            # Preserve source modification time: imports are not new artwork.
            stat = destination.stat()
            path = destination.resolve()
            item = ImportedImage(str(path), path.name, stat.st_size, stat.st_mtime,
                                 dimensions.width(), dimensions.height(), alpha)
            result.images.append(item)
            result.succeeded.append((source.name, path.name))
            relative = str(path.relative_to(root_base)) if path.is_relative_to(root_base) else f"{request.series}/{path.name}"
            records.append(FileRecord(
                absolute_path=str(path), relative_path=relative, file_name=path.name,
                extension=path.suffix.lower(), category=classify_extension(path.suffix),
                size_bytes=stat.st_size, modified_at=stat.st_mtime,
                last_scanned_at=time.time(), content_hash=file_signature(path, stat.st_size),
            ))
        except (OSError, ValueError) as exc:
            result.failed.append((source.name, str(exc)))
    if records:
        try:
            repository.upsert_files(records)
        except Exception as exc:
            result.db_error = str(exc)
            failed_records = 0
            for record in records:
                try:
                    repository.upsert_file(record)
                except Exception as item_exc:
                    failed_records += 1
                    result.warnings.append(
                        f"{record.file_name}：索引写入失败：{item_exc}")
            if failed_records == 0:
                result.db_error = None
                result.warnings.append("批量索引失败，已逐条补写完成")
    if on_progress:
        on_progress(len(paths) if not result.cancelled else len(result.succeeded) + len(result.skipped) + len(result.failed),
                    len(paths), "已取消后续导入" if result.cancelled else "完成")
    return result
