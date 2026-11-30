# -*- coding: utf-8 -*-
"""把工作台每个页面渲染成 PNG，用来肉眼验收 UI 改动。

用法：
    python tools/render_pages.py [浅色|深色|both] [输出目录] [页面索引...]

只截取界面、不改任何数据：数据库用临时目录，素材扫描被禁掉。
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# 离屏平台默认一个字体族都找不到（全渲染成豆腐块）。指向系统字体目录后
# 就能拿到 Source Han Sans CN —— 正好是工作台字体栈里的第二顺位。
if os.name == "nt":
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

PAGE_NAMES = ["home", "library", "search", "organizer", "task", "todo", "data", "cleaner", "settings"]


def _settle(milliseconds: int = 420) -> None:
    """把事件循环真跑一会儿。

    页面切换带 180ms 淡入动画（起始 opacity=0），只调 processEvents()
    是推不动的，截出来会是一片空白。
    """
    loop = QEventLoop()
    QTimer.singleShot(milliseconds, loop.quit)
    loop.exec()


def render(theme: str, out_dir: Path, only: list[int] | None = None) -> list[Path]:
    from visual_workbench.app import build_application
    from visual_workbench.ui import file_library as fl

    fl.FileLibraryPage.start_scan = lambda self: None  # 别去扫真实磁盘

    data_dir = Path(tempfile.mkdtemp(prefix="vw_render_"))
    app, window = build_application([], data_dir=data_dir)
    window.resize(1440, 900)
    window.apply_theme(theme)
    window.show()
    _settle()

    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for index in (only if only is not None else range(len(PAGE_NAMES))):
        window.switch_page(index)
        _settle()
        pixmap = window.grab()
        path = out_dir / f"{index}-{PAGE_NAMES[index]}-{theme}.png"
        pixmap.save(str(path))
        written.append(path)
        print(f"  {path.name}  {pixmap.width()}x{pixmap.height()}")
    window.close()
    return written


def main() -> int:
    args = [a for a in sys.argv[1:]]
    themes = ["light", "dark"]
    out_dir = Path(r"C:\Users\Lenovo\WorkBuddy\2026-09-21-14-21-33\shots")
    only: list[int] | None = None

    for arg in args:
        if arg in ("浅色", "light"):
            themes = ["light"]
        elif arg in ("深色", "dark"):
            themes = ["dark"]
        elif arg == "both":
            themes = ["light", "dark"]
        elif arg.isdigit():
            only = (only or []) + [int(arg)]
        else:
            out_dir = Path(arg)

    for theme in themes:
        print(f"[{theme}]")
        render(theme, out_dir, only)
    print(f"\n输出目录：{out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
