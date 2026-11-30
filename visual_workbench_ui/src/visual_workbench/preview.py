from __future__ import annotations

import hashlib
import os
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps

from .config import preview_cache_dir


@dataclass(frozen=True)
class PreviewResult:
    path: str | None
    status: str
    summary: str = ""


def _cache_path(source: Path, suffix: str = ".png",
                size: tuple[int, int] = (240, 180)) -> Path:
    stat = source.stat()
    key = f"v2:{source.resolve()}:{stat.st_size}:{stat.st_mtime_ns}:{size[0]}x{size[1]}".encode("utf-8")
    return preview_cache_dir() / f"{hashlib.sha256(key).hexdigest()}{suffix}"


def _save_preview_image(image: Image.Image, destination: Path, size: tuple[int, int]) -> None:
    """将图片按比例缩略铺在柔和浅灰底板上，并通过临时文件原子替换落盘，防止多线程写坏缓存。"""
    rgba = None
    canvas = None
    tmp = destination.with_name(f"{destination.stem}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        rgba = image.convert("RGBA")
        rgba.thumbnail(size, Image.Resampling.LANCZOS)
        canvas = Image.new("RGB", size, "#f4f6fa")
        left = (size[0] - rgba.width) // 2
        top = (size[1] - rgba.height) // 2
        canvas.paste(rgba, (left, top), rgba)
        canvas.save(tmp, "PNG")
        os.replace(tmp, destination)
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    finally:
        if canvas is not None:
            canvas.close()
        if rgba is not None and rgba is not image:
            rgba.close()


def build_preview(path: str | Path, category: str, size: tuple[int, int] = (240, 180)) -> PreviewResult:
    source = Path(path)
    if not source.exists():
        return PreviewResult(None, "unavailable", "文件不存在")
    try:
        if category == "image":
            return _image_preview(source, size)
        if category == "psd":
            return _psd_preview(source, size)
        if category == "source":
            return _vector_preview(source, size)
        if category == "workorder":
            return _workbook_preview(source)
        if category == "pdf":
            return _pdf_preview(source, size)
    except Exception as exc:
        return PreviewResult(None, "failed", f"无法生成预览：{exc}")
    return PreviewResult(None, "icon", source.suffix.upper().lstrip(".") or "文件")


def _image_preview(source: Path, size: tuple[int, int]) -> PreviewResult:
    if source.suffix.lower() == ".svg":
        return PreviewResult(None, "icon", "SVG")
    destination = _cache_path(source, ".png", size)
    if not destination.exists():
        with Image.open(source) as raw:
            # JPEG 走 libjpeg 的 1/2、1/4、1/8 解码：只解出缩略图需要的像素，
            # 一张 6000px 的大图从「解 1.08 亿像素」降到「解 1/64」，机械盘上尤其明显。
            if raw.format == "JPEG":
                try:
                    raw.draft("RGB", size)
                except Exception:
                    pass
            oriented = None
            try:
                oriented = ImageOps.exif_transpose(raw)
                _save_preview_image(oriented, destination, size)
            finally:
                if oriented is not None and oriented is not raw:
                    oriented.close()
    return PreviewResult(str(destination), "ready")


PSD_COMPOSITE_MAX_BYTES = 300 * 1024 * 1024  # 只有没有内嵌合并图、必须逐层合成时才受这个体积限制

# 内嵌缩略图长边达到目标尺寸的这个比例就直接用：最大 1.7 倍放大，网格里看不出差别。
PSD_THUMBNAIL_MIN_RATIO = 0.6


def _psd_embedded(psd, size: tuple[int, int]):
    """取 PSD 内嵌缩略图（存文件时勾了「最大兼容性」才有）。

    它躺在文件的头部资源里，读几十 KB 就够，不必解码整张合并图。
    这是机械硬盘上最划算的一条捷径：一张 5000px 的 PSD 从读几十 MB 变成读几十 KB。
    内嵌图太小（长边不足目标尺寸的六成）时返回 None，交给调用方走完整解码。
    """
    try:
        thumb = psd.thumbnail()
    except Exception:
        return None
    if thumb is None:
        return None
    try:
        if max(thumb.size) < max(size) * PSD_THUMBNAIL_MIN_RATIO:
            return None
    except Exception:
        return None
    return thumb


def _psd_preview(source: Path, size: tuple[int, int]) -> PreviewResult:
    destination = _cache_path(source, ".png", size)
    if destination.exists():
        return PreviewResult(str(destination), "ready")
    try:
        from psd_tools import PSDImage
        psd = PSDImage.open(source)
        image = _psd_embedded(psd, size)
        if image is None:
            image = psd.topil()  # 退一步：读 PSD 内嵌的合并图（“最大兼容性”数据），大文件也能秒出
        if image is None:
            if source.stat().st_size > PSD_COMPOSITE_MAX_BYTES:
                return PreviewResult(None, "failed", "PSD 没有内嵌预览且文件过大，暂不逐层合成")
            image = psd.composite()
        try:
            _save_preview_image(image, destination, size)
        finally:
            try:
                image.close()
            except Exception:
                pass
        return PreviewResult(str(destination), "ready")
    except Exception as exc:
        return PreviewResult(None, "failed", f"PSD暂时无法预览：{exc}")


# Illustrator(.ai) 和 EPS 本质是 PDF 容器，PyMuPDF 可以直接渲染。
# CorelDRAW(.cdr)、C4D、AE、PR、InDesign 是各自私有的二进制格式，渲染不了，
# 只能退回显示扩展名占位。
RENDERABLE_VECTOR_EXTENSIONS = {".ai", ".eps"}


def _vector_preview(source: Path, size: tuple[int, int]) -> PreviewResult:
    if source.suffix.lower() not in RENDERABLE_VECTOR_EXTENSIONS:
        return PreviewResult(None, "icon", source.suffix.upper().lstrip(".") or "文件")
    destination = _cache_path(source, ".png", size)
    if destination.exists():
        return PreviewResult(str(destination), "ready")
    try:
        from .pdf_render import render_pdf_preview
        render_pdf_preview(source, destination, size)
    except Exception as exc:
        return PreviewResult(None, "failed", f"源文件暂时无法预览：{exc}")
    return PreviewResult(str(destination), "ready")


def _workbook_preview(source: Path) -> PreviewResult:
    from openpyxl import load_workbook
    workbook = load_workbook(source, read_only=True, data_only=True)
    try:
        sheets = workbook.sheetnames
        first = workbook[sheets[0]] if sheets else None
        rows = []
        if first:
            for row in first.iter_rows(min_row=1, max_row=4, values_only=True):
                rows.append(" | ".join("" if value is None else str(value) for value in row[:6]))
    finally:
        workbook.close()
    summary = f"工作表：{', '.join(sheets[:5])}\n" + "\n".join(rows)
    return PreviewResult(None, "summary", summary)


def _pdf_preview(source: Path, size: tuple[int, int]) -> PreviewResult:
    destination = _cache_path(source, ".png", size)
    if not destination.exists():
        from .pdf_render import render_pdf_preview
        render_pdf_preview(source, destination, size)
    return PreviewResult(str(destination), "ready")


def open_file(path: str) -> None:
    if not path or not Path(path).exists():
        return
    if os.name == "nt":
        os.startfile(path)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        import subprocess
        subprocess.Popen(["open", path])
    else:
        import subprocess
        subprocess.Popen(["xdg-open", path])


def reveal_file(path: str) -> None:
    if not path:
        return
    target = Path(path)
    if not target.exists():
        return
    normalized = os.path.normpath(str(target))
    if os.name == "nt":
        import subprocess
        if target.is_dir():
            os.startfile(normalized)  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["explorer.exe", "/select,", normalized])
    elif sys.platform == "darwin":
        import subprocess
        subprocess.Popen(["open", "-R", normalized])
    else:
        import subprocess
        folder = normalized if target.is_dir() else os.path.normpath(str(target.parent))
        subprocess.Popen(["xdg-open", folder])
