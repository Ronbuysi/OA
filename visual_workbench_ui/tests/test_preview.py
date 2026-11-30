from pathlib import Path

from PIL import Image
from visual_workbench.preview import build_preview


def test_preview_size_has_its_own_cache(tmp_path):
    source = tmp_path / "asset.png"
    Image.new("RGB", (800, 800), "red").save(source)
    small = build_preview(source, "image", (240, 180))
    large = build_preview(source, "image", (960, 720))
    assert small.path != large.path
    with Image.open(large.path) as image:
        assert image.size == (960, 720)


def test_transparent_preview_uses_canvas_background(tmp_path):
    source = tmp_path / "transparent.png"
    Image.new("RGBA", (20, 20), (0, 0, 0, 0)).save(source)
    result = build_preview(source, "image", (20, 20))
    with Image.open(result.path) as image:
        assert image.getpixel((10, 10)) == (244, 246, 250)


def make_one_page_pdf(path):
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 100] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length 41 >>\nstream\n"
        b"0 0 1 rg 20 20 160 60 re f\nBT /F1 16 Tf 40 45 Td (Preview) Tj ET\n"
        b"endstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, content in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(f"{number} 0 obj\n".encode())
        pdf.extend(content + b"\nendobj\n")
    xref = len(pdf)
    pdf.extend(f"xref\n0 {len(offsets)}\n".encode())
    pdf.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010} 00000 n \n".encode())
    pdf.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\n"
        f"startxref\n{xref}\n%%EOF\n".encode()
    )
    path.write_bytes(pdf)


def test_pdf_preview_uses_packaged_qtpdf_renderer(tmp_path):
    source = tmp_path / "artwork.pdf"
    make_one_page_pdf(source)
    result = build_preview(source, "pdf", (240, 180))
    assert result.status == "ready", result.summary
    with Image.open(result.path) as image:
        assert image.size == (240, 180)
        assert image.getpixel((120, 90))[:3] != (244, 246, 250)
