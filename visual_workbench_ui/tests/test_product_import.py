import binascii
import struct
import zlib
import time

import pytest
from PIL import Image
from PySide6.QtCore import QThreadPool

from visual_workbench.scanner import file_signature
from visual_workbench.ui.product_view import ProductPage, AddProductDialog


def write_png(path, color):
    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", binascii.crc32(kind + data) & 0xffffffff))
    rows = [b"\x00" + bytes(color if 450 <= y < 550 else (70, 80, 90)) * 300
            for y in range(1000)]
    stream = zlib.compress(b"".join(rows), level=0)
    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 300, 1000, 8, 2, 0, 0, 0))
    for offset in range(0, len(stream), 60000):
        data += chunk(b"IDAT", stream[offset:offset + 60000])
    data += chunk(b"IEND", b"")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


@pytest.fixture
def product_page(qapp, repository):
    pool = QThreadPool()
    page = ProductPage(repository, pool)
    page._scan_pool.waitForDone()
    qapp.processEvents()
    yield page
    page.prepare_shutdown()
    for worker_pool in (pool, page._scan_pool, page._render_pool, page._image_pool):
        worker_pool.waitForDone()
    page.deleteLater()
    qapp.processEvents()


def test_partial_signature_is_not_proof_of_identical_images(product_page, tmp_path):
    source = tmp_path / "incoming" / "sample.png"
    existing = product_page.root / "Example" / "sample.png"
    write_png(source, (50, 200, 50))
    write_png(existing, (100, 100, 100))
    assert file_signature(source, source.stat().st_size) == file_signature(existing, existing.stat().st_size)
    result = product_page.import_product_files([source], "Example")
    assert len(result) == 1
    assert not product_page.last_import_report["skipped"]
    with Image.open(result[0].path) as img_new:
        assert img_new.getpixel((150, 500)) == (50, 200, 50)
    with Image.open(existing) as img_old:
        assert img_old.getpixel((150, 500)) == (100, 100, 100)


@pytest.mark.parametrize("series", ["..", ".", "CON", "NUL", "bad/name", "trailing."])
def test_invalid_series_cannot_write_outside_library(product_page, tmp_path, series):
    source = tmp_path / "incoming.png"
    Image.new("RGB", (20, 20), "red").save(source)
    with pytest.raises(ValueError):
        product_page.import_product_files([source], series)
    assert not (product_page.root.parent / source.name).exists() or source == product_page.root.parent / source.name
    assert not list(product_page.root.rglob("*.png")) if product_page.root.exists() else True


def test_identical_import_is_skipped_and_preserves_source(product_page, tmp_path):
    source = tmp_path / "incoming.png"
    Image.new("RGB", (20, 20), "red").save(source)
    first = product_page.import_product_files([source], "Example")
    second = product_page.import_product_files([source], "Example", move_files=True)
    assert len(first) == 1 and not second
    assert len(product_page.last_import_report["skipped"]) == 1
    assert source.exists()


def test_dialog_runs_import_in_background(product_page, tmp_path, qapp):
    source = tmp_path / "incoming.png"
    Image.new("RGB", (200, 200), "red").save(source)
    dialog = AddProductDialog(product_page, [str(source)], default_series="Example")
    dialog._on_confirm()
    worker = getattr(product_page, "import_thread", None)
    assert worker is not None, "Confirm must schedule file work instead of blocking the GUI"
    assert dialog.cancel_btn.isEnabled(), "Cancellation must remain reachable during import"
    assert dialog.imported_shots == []
    until = time.monotonic() + 5
    while product_page.import_thread is not None and time.monotonic() < until:
        qapp.processEvents()
        time.sleep(0.01)
    assert product_page.import_thread is None
    assert len(dialog.imported_shots) == 1
    assert dialog.result() == dialog.DialogCode.Accepted
    dialog.deleteLater()
