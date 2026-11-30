"""Expose co-located PyInstaller DLLs before frozen Qt modules import."""
import os
import sys


if sys.platform == "win32" and getattr(sys, "frozen", False):
    # Qt6Core.dll depends on ICU DLLs collected at the bundle root. Python 3.8+
    # uses an explicit DLL search path, so PATH alone is insufficient.
    _dll_handles = []
    for _directory in (
        sys._MEIPASS,
        os.path.join(sys._MEIPASS, "PySide6"),
        os.path.join(sys._MEIPASS, "shiboken6"),
    ):
        if os.path.isdir(_directory):
            _dll_handles.append(os.add_dll_directory(_directory))
    os.environ["PATH"] = sys._MEIPASS + os.pathsep + os.environ.get("PATH", "")
