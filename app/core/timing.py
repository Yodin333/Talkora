"""Process timing helpers (PySide6-free, no hard psutil dependency)."""

from __future__ import annotations

import ctypes
import os

__all__ = ["sample_process_ram_mb"]


class _ProcessMemoryCounters(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.c_ulong),
        ("PageFaultCount", ctypes.c_ulong),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def sample_process_ram_mb() -> float | None:
    """Return the process working set in MB when available, else ``None``."""
    try:
        try:
            import psutil  # type: ignore

            return float(psutil.Process(os.getpid()).memory_info().rss) / (1024.0 * 1024.0)
        except Exception:
            pass
        if os.name == "nt":
            counters = _ProcessMemoryCounters()
            counters.cb = ctypes.sizeof(counters)
            kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            handle = kernel32.GetCurrentProcess()
            func = getattr(kernel32, "K32GetProcessMemoryInfo", None)
            if func is None:
                psapi = ctypes.windll.psapi  # type: ignore[attr-defined]
                func = psapi.GetProcessMemoryInfo
            func.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
            func.restype = ctypes.c_int
            ok = func(handle, ctypes.byref(counters), counters.cb)
            if ok:
                return float(counters.WorkingSetSize) / (1024.0 * 1024.0)
    except Exception:
        return None
    return None
