from __future__ import annotations

import ctypes
import shutil
import subprocess
import time
from ctypes import wintypes

from . import core

_vram_cache = (0.0, None)


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


def memory() -> dict:
    if not hasattr(ctypes, "windll"):
        return {"available_gb": None, "total_gb": None}
    status = MEMORYSTATUSEX()
    status.dwLength = ctypes.sizeof(status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return {"available_gb": None, "total_gb": None}
    return {"available_gb": round(status.ullAvailPhys / 1e9, 2),
            "total_gb": round(status.ullTotalPhys / 1e9, 2),
            "load_percent": int(status.dwMemoryLoad)}


def cpu_percent(delay: float = 0.15) -> float | None:
    if not hasattr(ctypes, "windll"):
        return None
    def sample():
        idle = wintypes.FILETIME()
        kernel = wintypes.FILETIME()
        user = wintypes.FILETIME()
        ok = ctypes.windll.kernel32.GetSystemTimes(
            ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))
        if not ok:
            return None
        def value(ft):
            return (ft.dwHighDateTime << 32) + ft.dwLowDateTime
        return value(idle), value(kernel), value(user)
    a = sample()
    time.sleep(delay)
    b = sample()
    if not a or not b:
        return None
    idle, kernel, user = [b[i] - a[i] for i in range(3)]
    return round(100 * (1 - idle / max(1, kernel + user)), 1)


def vram_usage() -> dict:
    global _vram_cache
    stamp, cached = _vram_cache
    if cached is not None and time.monotonic() - stamp < 15:
        return cached
    # Windows GPU performance counters can be unavailable on some driver builds.
    # Return unknown rather than treating missing counter data as zero usage.
    command = ("$x=Get-Counter '\\GPU Adapter Memory(*)\\Dedicated Usage' "
               "-ErrorAction SilentlyContinue; if($x){"
               "($x.CounterSamples | Measure-Object CookedValue -Sum).Sum}")
    try:
        result = subprocess.run(["powershell", "-NoProfile", "-Command", command],
                                capture_output=True, text=True, timeout=5)
        raw = result.stdout.strip().splitlines()
        if result.returncode == 0 and raw:
            telemetry = {"used_gb": round(float(raw[-1]) / 1e9, 2)}
            _vram_cache = (time.monotonic(), telemetry)
            return telemetry
    except (OSError, subprocess.TimeoutExpired, ValueError):
        pass
    telemetry = {"used_gb": None, "reason": "GPU usage counter unavailable"}
    _vram_cache = (time.monotonic(), telemetry)
    return telemetry


def snapshot(include_vram: bool = False) -> dict:
    result = {"cpu_percent": cpu_percent(), "ram": memory(),
              "disk_free_gb": round(shutil.disk_usage(core.DATA).free / 1e9, 2)}
    result["vram"] = vram_usage() if include_vram else {"used_gb": None, "reason": "Refresh on demand"}
    return result


def idle_seconds() -> float | None:
    if not hasattr(ctypes, "windll"):
        return None
    class LastInput(ctypes.Structure):
        _fields_ = [("size", wintypes.UINT), ("tick", wintypes.DWORD)]
    state = LastInput(ctypes.sizeof(LastInput), 0)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(state)):
        return None
    current = ctypes.windll.kernel32.GetTickCount()
    return ((current - state.tick) & 0xffffffff) / 1000


def can_start_heavy(mode: str) -> tuple[bool, str]:
    from datetime import datetime
    config = core.settings()
    schedule = config.get("processing_schedule", "anytime")
    if schedule == "idle":
        idle = idle_seconds()
        if idle is not None and idle < 180:
            return False, "Waiting until you have been idle for three minutes"
    elif schedule == "overnight" and not (datetime.now().hour >= 23 or datetime.now().hour < 7):
        return False, "Waiting for the overnight window (11 PM–7 AM)"
    state = snapshot(False)
    free_ram = state["ram"].get("available_gb")
    if state["disk_free_gb"] < 8:
        return False, "Less than 8 GB free disk space"
    if free_ram is not None and free_ram < (7 if mode == "low_resource" else 5):
        return False, "Waiting for free RAM"
    cpu = state["cpu_percent"]
    if cpu is not None and cpu > (55 if mode == "low_resource" else 88):
        return False, "Waiting for CPU load to fall"
    return True, "Resources available"
