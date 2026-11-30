"""PyInstaller 打包入口。

PyInstaller 会把入口文件当作顶层脚本执行，不能直接入口包内的
__main__.py（相对导入会失败），所以用这个启动器做绝对导入。
"""

import sys
from pathlib import Path

# 打包环境下，资源文件位于 _MEIPASS 目录
if getattr(sys, 'frozen', False):
    base_path = Path(sys._MEIPASS)
else:
    base_path = Path(__file__).resolve().parent.parent / "src"

# 确保资源目录存在
resources_dir = base_path / "visual_workbench" / "ui" / "resources"
if not resources_dir.exists():
    resources_dir.mkdir(parents=True, exist_ok=True)

from visual_workbench.app import main

if __name__ == "__main__":
    raise SystemExit(main())
