"""Local capacity checks and a process-held, per-user lock."""
from contextlib import contextmanager
import ctypes
import errno
import os
from pathlib import Path
import shutil
import time

DEFAULTS = {"gaming": {"model_gb": 0, "ram_gb": 6, "cpu": 100, "vram_ceiling": 0},
            "balanced": {"model_gb": 10, "ram_gb": 7, "cpu": 85, "vram_ceiling": 10},
            "overnight": {"model_gb": 20, "ram_gb": 10, "cpu": 90, "vram_ceiling": 12}}

def windows_metrics(*, gpu_engines=False):
    if os.name != "nt":
        return {}
    class Memory(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("load", ctypes.c_uint32)] + [
            (name, ctypes.c_uint64) for name in
            ("total", "free", "page", "freepage", "virtual", "freevirtual", "extended")]
    status = Memory(ctypes.sizeof(Memory))
    kernel = ctypes.windll.kernel32
    def counters():
        values = [ctypes.c_uint64() for _ in range(3)]
        if kernel.GetSystemTimes(*(ctypes.byref(item) for item in values)):
            return [item.value for item in values]
    out = {}
    if kernel.GlobalMemoryStatusEx(ctypes.byref(status)):
        out["ram_free_gb"] = round(status.free/1e9, 2)
        out["ram_total_gb"] = round(status.total/1e9, 2)
        out["ram_percent"] = int(status.load)
    before = counters()
    time.sleep(.12)
    after = counters()
    if before and after:
        idle, system, user = [b-a for a,b in zip(before, after)]
        if system+user:
            out["cpu_percent"] = round(100*(1-idle/(system+user)), 1)
    from .repository import command
    powershell = Path(os.environ.get("WINDIR", "C:/Windows"))/"System32/WindowsPowerShell/v1.0/powershell.exe"
    if powershell.is_file():
        try:
            call = command([str(powershell), "-NoProfile", "-Command",
                            r"(Get-Counter '\GPU Adapter Memory(*)\Dedicated Usage' -ErrorAction Stop).CounterSamples | Measure-Object CookedValue -Sum | Select-Object -ExpandProperty Sum"],
                           Path.cwd(), 8)
            if not call.returncode:
                out["vram_used_gb"] = round(float(call.stdout.strip())/1e9, 2)
            if gpu_engines:
                gpu = command([str(powershell), "-NoProfile", "-Command",
                               r"""$s=(Get-Counter '\GPU Engine(*)\Utilization Percentage' -ErrorAction Stop).CounterSamples; ($s | Group-Object { $_.InstanceName -replace '^pid_\d+_', '' } | ForEach-Object { ($_.Group | Measure-Object CookedValue -Sum).Sum } | Measure-Object -Maximum).Maximum"""],
                              Path.cwd(), 7)
                if not gpu.returncode and gpu.stdout.strip():
                    out["gpu_busiest_engine_percent"] = round(min(100,max(0,float(gpu.stdout.strip()))),1)
        except (OSError, ValueError, __import__("subprocess").TimeoutExpired):
            pass
    return out

class ResourceDeferred(RuntimeError):
    """Resource pressure is temporary and does not consume a repair attempt."""


def check(root, profile, overrides):
    policy = {**DEFAULTS[profile], **overrides.get(profile, {})}
    metrics = {"disk_free_gb": round(shutil.disk_usage(root).free/1e9, 2), **windows_metrics()}
    if profile == "gaming":
        raise ResourceDeferred("Gaming mode defers all local inference")
    if (metrics["disk_free_gb"] < 4 or metrics.get("ram_free_gb", 999) < policy["ram_gb"]
            or metrics.get("cpu_percent", 0) > policy["cpu"]
            or metrics.get("vram_used_gb", 0) >= policy["vram_ceiling"]):
        raise ResourceDeferred("Resource threshold exceeded: " + str(metrics))
    return policy, metrics

class LockBusy(RuntimeError):
    """The file opened successfully, but another process holds its lock."""

    def __init__(self, path):
        self.path = path
        super().__init__(f"Another Sc0rDev process holds {path.name}. Wait for its task boundary.")


@contextmanager
def lock(path=None):
    path = Path(path) if path is not None else Path(__file__).resolve().parents[1]/".sc0rdev.lock"
    # Keep errors from opening the file separate from a nonblocking lock conflict.
    with path.open("a+b") as file:
        file.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in {errno.EACCES, errno.EAGAIN} or getattr(exc, "winerror", None) == 33:
                raise LockBusy(path) from exc
            raise
        yield
