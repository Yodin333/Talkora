"""Process timing helpers (PySide6-free, no hard psutil dependency)."""

from __future__ import annotations

import ctypes
import os

__all__ = ["ProcessCpuSampler", "sample_process_ram_mb"]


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


class _FileTime(ctypes.Structure):
    _fields_ = [("low", ctypes.c_ulong), ("high", ctypes.c_ulong)]


def _filetime_seconds(value: _FileTime) -> float:
    return float((value.high << 32) | value.low) / 10_000_000.0


def _process_cpu_seconds() -> float | None:
    """Return total user+kernel CPU seconds for this process when available."""
    try:
        if os.name == "nt":
            kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            current = kernel32.GetCurrentProcess
            current.restype = ctypes.c_void_p
            handle = current()
            func = kernel32.GetProcessTimes
            func.argtypes = [ctypes.c_void_p] + [ctypes.c_void_p] * 4
            func.restype = ctypes.c_int
            creation, exit_time, kernel, user = (_FileTime() for _ in range(4))
            ok = func(
                handle,
                ctypes.byref(creation),
                ctypes.byref(exit_time),
                ctypes.byref(kernel),
                ctypes.byref(user),
            )
            if ok:
                return _filetime_seconds(kernel) + _filetime_seconds(user)
        try:
            import psutil  # type: ignore

            times = psutil.Process(os.getpid()).cpu_times()
            return float(times.user + times.system)
        except Exception:
            return None
    except Exception:
        return None


class ProcessCpuSampler:
    """Measure average process CPU usage (percent of one core) over an interval.

    Uses Windows ``GetProcessTimes`` with a ``psutil`` fallback; no hard
    dependency and no sampling thread. ``None`` means the platform could not
    provide a measurement, which the UI displays as unavailable.
    """

    def __init__(self) -> None:
        self._start = _process_cpu_seconds()

    def percent(self, elapsed_s: float) -> float | None:
        end = _process_cpu_seconds()
        if self._start is None or end is None or elapsed_s <= 0.0:
            return None
        return max(0.0, (end - self._start) / elapsed_s * 100.0)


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
