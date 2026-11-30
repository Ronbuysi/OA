# -*- mode: python ; coding: utf-8 -*-
"""电商视觉工作台 PyInstaller onefile 打包配置（v1.5.1）。

相对旧版的改动（吸收 v1.5.1 交付包 release.spec 的修复）：
1. 用 collect_all("psd_tools") 全量收集其数据文件与原生库——composite() 渲染
   渐变/蒙版/描边时按需 import 的 scipy/aggdraw/skimage 依赖之外，psd_tools 自身
   也带 .json/.npz 数据文件，仅 hiddenimports 会漏。
2. 新增 runtime hook tools/pyi_rth_workbench.py：打包环境下先把 _MEIPASS 及
   PySide6/shiboken6 目录加进 DLL 搜索路径再 import Qt 模块，解决共存 DLL
   （Qt6Core 依赖 ICU）解析失败的问题。
3. 过滤 PyInstaller 误收集的 Poppler ICU DLL（icuuc/icuin/icudt78*.dll）：
   构建机 PATH 里的 Poppler ICU 78 与 Qt6Core 导入表冲突，交给 Windows 从
   System32 加载自己的 ICU。
"""
from pathlib import Path
import os

from PyInstaller.utils.hooks import collect_all

project_root = Path(SPECPATH).parent

datas = []
binaries = []
hiddenimports = [
    "psd_tools",
    "openpyxl",
    "fitz",
    "PySide6.QtCharts",
    "scipy",
    "scipy.interpolate",
    "aggdraw",
    "skimage",
    "skimage.morphology",
]

# psd_tools 的数据文件与动态 import 依赖全量收集
package_datas, package_binaries, package_hiddenimports = collect_all("psd_tools")
datas += package_datas
binaries += package_binaries
hiddenimports += package_hiddenimports

# Poppler 的 ICU 与 Qt6Core 冲突，剔除（构建机 PATH 上有 Poppler 时）
bundled_icu = {"icuuc.dll", "icuin.dll", "icudt78.dll"}
binaries = [item for item in binaries if Path(item[0]).name.casefold() not in bundled_icu]

a = Analysis(
    [str(project_root / "packaging" / "launcher.py")],
    pathex=[str(project_root / "src")],
    binaries=binaries,
    datas=[
        (
            str(project_root / "src" / "visual_workbench" / "ui" / "resources"),
            "visual_workbench/ui/resources",
        )
    ] + datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[str(project_root / "tools" / "pyi_rth_workbench.py")],
    excludes=["tkinter"],
    noarchive=False,
    optimize=1,
)

# Analysis 自身的二进制扫描结果也要再过滤一次 ICU（Qt6Core 按名导入 ICU）
a.binaries = type(a.binaries)(
    item for item in a.binaries
    if Path(item[0]).name.casefold() not in bundled_icu
)
pyz = PYZ(a.pure)

# 环境变量 WORKBENCH_ONEDIR=1 时产出「免解压目录版」：EXE 只带入口，
# 依赖收集到同名目录，启动无需每次把 123MiB 运行环境解压到临时目录。
one_dir = os.environ.get("WORKBENCH_ONEDIR", "") == "1"

if one_dir:
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name="电商视觉工作台",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=True,
        console=False,
        disable_windowed_traceback=False,
        argv_emulation=False,
        icon=str(project_root / "src" / "visual_workbench" / "ui" / "resources" / "logo.png"),
    )
    coll = COLLECT(
        exe,
        a.binaries,
        a.datas,
        strip=False,
        upx=True,
        name="电商视觉工作台",
    )
else:
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.datas,
        [],
        name="电商视觉工作台",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=True,
        console=False,
        disable_windowed_traceback=False,
        argv_emulation=False,
        icon=str(project_root / "src" / "visual_workbench" / "ui" / "resources" / "logo.png"),
    )

