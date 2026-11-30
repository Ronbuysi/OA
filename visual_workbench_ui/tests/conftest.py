import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest


@pytest.fixture(autouse=True)
def isolated_app_data(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtGui import QFontDatabase
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    font = Path("C:/Windows/Fonts/msyh.ttc")
    if font.exists():
        QFontDatabase.addApplicationFont(str(font))
    yield app


@pytest.fixture
def repository(tmp_path):
    from visual_workbench.repository import Repository
    repo = Repository(tmp_path / "workbench.sqlite3")
    repo.set_setting("product_library_root", str(tmp_path / "products"))
    repo.set_setting("startup_splash", "0")
    repo.set_archive_dest(str(tmp_path / "archive"))
    yield repo
    repo.close()
