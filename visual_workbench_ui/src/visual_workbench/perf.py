"""按存储介质自动调节预览开销。

机械硬盘的随机读性能只有固态的百分之一量级。多个预览线程同时去读 PSD / JPG 时，
磁盘队列会被塞满，界面线程连切页面、刷新列表都要排在后面，体感就是「整个程序卡死」。
这里用 Windows 的 seek penalty 属性判断库所在卷是机械盘还是固态盘（不需要管理员权限），
再据此决定预览并发数和滚动期的派发延迟——同一份代码，在固态盘上仍保持原来的速度。
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


class _MemoryStatus(ctypes.Structure):
    _fields_ = [("length", wt.DWORD), ("load", wt.DWORD)] + [
        (name, ctypes.c_ulonglong) for name in
        ("total_phys", "avail_phys", "total_page", "avail_page", "total_virtual",
         "avail_virtual", "avail_extended")
    ]


@lru_cache(maxsize=1)
def _small_machine() -> bool:
    cpu_count = getattr(os, "process_cpu_count", os.cpu_count)()
    if os.name == "nt":
        # CPython on Windows may report the system count despite process affinity.
        kernel = ctypes.windll.kernel32
        mask, system_mask = ctypes.c_size_t(), ctypes.c_size_t()
        kernel.GetCurrentProcess.restype = wt.HANDLE
        kernel.GetProcessAffinityMask.argtypes = [
            wt.HANDLE, ctypes.POINTER(ctypes.c_size_t), ctypes.POINTER(ctypes.c_size_t)
        ]
        if kernel.GetProcessAffinityMask(kernel.GetCurrentProcess(), ctypes.byref(mask),
                                         ctypes.byref(system_mask)) and mask.value:
            available = mask.value.bit_count()
            cpu_count = min(cpu_count, available) if cpu_count else available
    if cpu_count is not None and cpu_count <= 4:
        return True
    if os.name == "nt":
        status = _MemoryStatus()
        status.length = ctypes.sizeof(status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return status.total_phys <= 8 * 1024 ** 3
    return False


def lightweight_mode(preference: str) -> bool:
    if preference in ("low", "standard"):
        return preference == "low"
    return _small_machine()


@dataclass(frozen=True)
class PreviewProfile:
    """一套预览节奏参数。字段含义见下方 FAST / SLOW 实例。"""

    threads: int            # 预览线程池并发数
    scroll_delay_ms: int    # 滚动停止后多久才实例化卡片
    dispatch_delay_ms: int  # 卡片出现后多久才派发预览任务
    label: str              # 给界面/日志看的介质名称
    slow: bool              # 是否是「慢盘」——供调试与提示使用


# 固态盘：和改动前的行为基本一致，不让优化变成降速。
FAST = PreviewProfile(threads=4, scroll_delay_ms=45, dispatch_delay_ms=80, label="固态硬盘", slow=False)
# 机械盘：并发降到 2，滚动期间完全不读盘，停稳 130ms 后才开始取图。
SLOW = PreviewProfile(threads=2, scroll_delay_ms=130, dispatch_delay_ms=320, label="机械硬盘", slow=True)
# 网络位置：并发 1，读写延迟不可控，给更长的静默窗口。
NETWORK = PreviewProfile(threads=1, scroll_delay_ms=160, dispatch_delay_ms=400, label="网络位置", slow=True)
# 拿不到结论时（非 Windows、特殊挂载点）保守一点，但不至于像机械盘那样慢。
UNKNOWN = PreviewProfile(threads=3, scroll_delay_ms=90, dispatch_delay_ms=180, label="未知介质", slow=False)


_IOCTL_STORAGE_QUERY_PROPERTY = 0x2D1400
_STORAGE_DEVICE_SEEK_PENALTY_PROPERTY = 7
_FILE_SHARE_READ = 0x00000001
_FILE_SHARE_WRITE = 0x00000002
_OPEN_EXISTING = 3
_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value


class _StoragePropertyQuery(ctypes.Structure):
    _fields_ = [
        ("PropertyId", ctypes.c_int),
        ("QueryType", ctypes.c_int),
        ("AdditionalParameters", ctypes.c_ubyte * 1),
    ]


class _DeviceSeekPenaltyDescriptor(ctypes.Structure):
    _fields_ = [
        ("Version", ctypes.c_uint),
        ("Size", ctypes.c_uint),
        ("IncursSeekPenalty", ctypes.c_ubyte),
    ]


def _kernel32():
    """延迟到真正查询时才绑定，避免在非 Windows 平台上 import 就炸。"""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.restype = wt.HANDLE
    kernel32.CreateFileW.argtypes = [
        wt.LPCWSTR, wt.DWORD, wt.DWORD, wt.LPVOID, wt.DWORD, wt.DWORD, wt.HANDLE,
    ]
    kernel32.DeviceIoControl.argtypes = [
        wt.HANDLE, wt.DWORD, wt.LPVOID, wt.DWORD, wt.LPVOID, wt.DWORD,
        ctypes.POINTER(wt.DWORD), wt.LPVOID,
    ]
    kernel32.CloseHandle.argtypes = [wt.HANDLE]
    return kernel32


@lru_cache(maxsize=32)
def _seek_penalty(letter: str) -> bool | None:
    """查询卷所在物理盘是否有寻道开销。True=机械盘，None=查不到。

    CreateFileW 用 0 访问权限打开 ``\\\\.\\X:``，普通用户就能成功，
    不需要管理员权限，也不会触发 UAC。
    """
    if os.name != "nt":
        return None
    kernel32 = _kernel32()
    handle = kernel32.CreateFileW(
        f"\\\\.\\{letter}:", 0, _FILE_SHARE_READ | _FILE_SHARE_WRITE,
        None, _OPEN_EXISTING, 0, None,
    )
    if handle == _INVALID_HANDLE_VALUE or not handle:
        return None
    try:
        query = _StoragePropertyQuery()
        query.PropertyId = _STORAGE_DEVICE_SEEK_PENALTY_PROPERTY
        query.QueryType = 0
        descriptor = _DeviceSeekPenaltyDescriptor()
        returned = wt.DWORD(0)
        ok = kernel32.DeviceIoControl(
            handle, _IOCTL_STORAGE_QUERY_PROPERTY,
            ctypes.byref(query), ctypes.sizeof(query),
            ctypes.byref(descriptor), ctypes.sizeof(descriptor),
            ctypes.byref(returned), None,
        )
        if not ok:
            return None
        return bool(descriptor.IncursSeekPenalty)
    finally:
        kernel32.CloseHandle(handle)


def drive_letter(path: Path | str) -> str | None:
    """取盘符；UNC 路径（``\\\\server\\share``）返回 None。"""
    try:
        anchor = Path(os.fspath(path)).anchor
    except (TypeError, ValueError):
        return None
    if len(anchor) >= 2 and anchor[1] == ":":
        return anchor[0].upper()
    return None


def is_unc(path: Path | str) -> bool:
    text = os.fspath(path) if path is not None else ""
    return text.startswith("\\\\")


@lru_cache(maxsize=64)
def profile_for(path: Path | str, lightweight: bool = False) -> PreviewProfile:
    """给某个路径挑一套预览节奏。路径为空或判断不了时给保守值。"""
    if lightweight:
        disk = profile_for(path)
        return PreviewProfile(1, max(140, disk.scroll_delay_ms),
                              max(320, disk.dispatch_delay_ms), disk.label, True)
    if not path:
        return UNKNOWN
    if is_unc(path):
        return NETWORK
    if os.name != "nt":
        return FAST
    letter = drive_letter(path)
    if letter is None:
        return UNKNOWN
    penalty = _seek_penalty(letter)
    if penalty is None:
        return UNKNOWN
    return SLOW if penalty else FAST


def describe(path: Path | str) -> str:
    profile = profile_for(path)
    return f"{profile.label} · 预览并发 {profile.threads}"
