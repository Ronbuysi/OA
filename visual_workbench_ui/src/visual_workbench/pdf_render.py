"""Render the first page of PDF-compatible artwork through QtPdf."""
from __future__ import annotations

import os
import uuid
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtPdf import QPdfDocument


def render_pdf_preview(source: Path, destination: Path,
                       size: tuple[int, int]) -> None:
    document = QPdfDocument()
    try:
        error = document.load(str(source))
        if error != QPdfDocument.Error.None_:
            raise OSError(f"PDF 无法读取（QtPdf 错误 {error.value}）")
        if document.pageCount() < 1:
            raise ValueError("PDF没有页面")

        points = document.pagePointSize(0)
        longest = max(points.width(), points.height())
        if longest <= 0:
            raise ValueError("PDF页面尺寸无效")
        zoom = min(1.5, 1400.0 / longest)
        render_size = QSize(
            max(1, round(points.width() * zoom)),
            max(1, round(points.height() * zoom)),
        )
        rendered = document.render(0, render_size)
        if rendered.isNull():
            raise OSError("PDF页面渲染失败")
    finally:
        document.close()

    canvas = QImage(size[0], size[1], QImage.Format.Format_ARGB32)
    canvas.fill(QColor("#f4f6fa"))
    scaled = rendered.scaled(
        QSize(*size), Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    painter = QPainter(canvas)
    try:
        painter.drawImage(
            (size[0] - scaled.width()) // 2,
            (size[1] - scaled.height()) // 2,
            scaled,
        )
    finally:
        painter.end()

    tmp = destination.with_name(f"{destination.stem}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        if not canvas.save(str(tmp), "PNG"):
            raise OSError(f"无法写入 PDF 预览：{destination}")
        os.replace(tmp, destination)
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
