from __future__ import annotations

import ctypes
import os
import threading
from datetime import datetime
import time
from pathlib import Path

from . import core, jobs

_thread: threading.Thread | None = None
_stop = threading.Event()
_seen: dict[str, tuple[int, float, float]] = {}
_state = {"enabled": False, "last_scan": None, "last_import": None, "error": None}


def status() -> dict:
    return dict(_state)


def start() -> None:
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, daemon=True, name="studio-recording-watcher")
    _thread.start()


def stop() -> None:
    _stop.set()
    if _thread and _thread.is_alive() and threading.current_thread() is not _thread:
        _thread.join(timeout=3)


def _loop() -> None:
    baseline = False
    while not _stop.is_set():
        cfg = core.settings()
        enabled = bool(cfg.get("auto_prepare_completed_recordings"))
        _state["enabled"] = enabled
        folders = [Path(value) for value in cfg.get("watch_directories", []) if isinstance(value, str)]
        if not enabled or not folders:
            _stop.wait(20)
            continue
        try:
            _scan(folders, int(cfg.get("stable_recording_seconds", 90)), baseline)
            baseline = True
            _state["last_scan"] = core.now()
        except Exception as exc:
            _state["error"] = str(exc)[:250]
        _stop.wait(20)


def _closed(path: Path) -> bool:
    if os.name != "nt":
        return True
    from ctypes import wintypes
    kernel = ctypes.windll.kernel32
    create = kernel.CreateFileW
    create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                       wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    create.restype = wintypes.HANDLE
    handle = create(str(path), 0x80000000, 1, None, 3, 0x80, None)
    if handle == ctypes.c_void_p(-1).value:
        return False
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle(handle)
    return True


_folder_entries = {}
_marker_cache = {}


def _entries(folder: Path):
    key = str(folder.resolve())
    stamp = folder.stat().st_mtime_ns
    previous = _folder_entries.get(key)
    if previous and previous[0] == stamp:
        return previous[1]
    paths = [path for path in folder.iterdir()
             if path.suffix.lower() in core.VIDEO | core.AUDIO | core.MARKER]
    _folder_entries[key] = (stamp, paths)
    return paths


def _parse_marker(path: Path):
    stat = path.stat()
    key = str(path)
    sig = (stat.st_size, stat.st_mtime_ns)
    previous = _marker_cache.get(key)
    if not previous or previous[0] != sig:
        previous = (sig, core.parse_infowriter(path))
        _marker_cache[key] = previous
    return previous[1]


def _session_start(path: Path):
    stamp = core.inferred_start(path)
    if path.suffix.lower() in core.MARKER:
        stamp = _parse_marker(path).get("recording_start_local") or stamp
    return datetime.fromisoformat(stamp) if stamp else None


def _scan(folders: list[Path], stable_seconds: int, baseline: bool) -> None:
    current = time.time()
    cfg = core.settings()
    folders = list(folders)
    if cfg.get("marker_directory"):
        folders.append(Path(cfg["marker_directory"]))
    paths = {}
    for folder in folders:
        if folder.is_dir():
            for path in _entries(folder):
                if path.is_file():
                    paths[str(path.resolve())] = path
    pending = {}
    _state["error"] = None
    for key, path in paths.items():
        stat = path.stat()
        signature = (stat.st_size, stat.st_mtime)
        previous = _seen.get(key)
        if previous is None or previous[:2] != signature:
            _seen[key] = (*signature, current if baseline or previous else -1)
            continue
        if previous[2] < 0:
            continue
        if current - max(previous[2], stat.st_mtime) >= stable_seconds:
            if path.suffix.lower() in core.MARKER or _closed(path):
                pending[key] = path
    if not pending:
        return
    imported = [asset for project in core.list_projects(include_hidden=True) for asset in project["assets"]]
    used = {str(Path(asset["path"]).resolve()) for asset in imported}
    fingerprints = {}
    for asset in imported:
        fingerprints.setdefault(asset["fingerprint"], []).append(Path(asset["path"]))
    starts = {key: _session_start(path) for key, path in paths.items() if
              _seen[key][2] >= 0 or path.suffix.lower() in core.MARKER}
    for key, path in pending.items():
        if key in used or path.suffix.lower() not in core.VIDEO:
            continue
        start = starts.get(key)
        related = [other for other, stamp in starts.items() if other != key and
                   start is not None and stamp is not None and
                   abs((stamp - start).total_seconds()) <= 12 and other not in used]
        if any(other not in pending and paths[other].suffix.lower() not in core.MARKER
               for other in related):
            continue
        try:
            fingerprint = core.file_metadata(path, "fingerprint", core.fingerprint)
            copies = [old for old in fingerprints.get(fingerprint, []) if old.is_file()]
            if copies:
                digest = core.file_metadata(path, "complete hash", core.full_hash)
                if any(core.file_metadata(old, "complete hash", core.full_hash) == digest for old in copies):
                    _seen[key] = (*_seen[key][:2], -1)
                    continue
            info = core.file_metadata(path, "probe", core.probe)
            if info["duration"] < 2 or not info["width"]:
                continue
            media_keys = [key] + [other for other in related if other in pending and
                                   paths[other].suffix.lower() not in core.MARKER]
            if not all(_readable_end(paths[other]) for other in media_keys):
                continue
            marker_keys = []
            if start:
                for other, marker in paths.items():
                    if marker.suffix.lower() not in core.MARKER:
                        continue
                    session_starts = _parse_marker(marker).get("recording_sessions", [])
                    if any(abs((datetime.fromisoformat(session["start"]) - start).total_seconds()) <= 12
                           for session in session_starts):
                        marker_keys.append(other)
            selected = media_keys + marker_keys
            if any((paths[other].stat().st_size, paths[other].stat().st_mtime) !=
                   _seen[other][:2] for other in selected):
                continue
            profile = cfg.get("watch_series_id") or core.profiles()[0]["id"]
            project = core.create_project(profile, path.stem)
            data = core.add_paths(project["id"], selected)
            roles = cfg.get("watch_roles", {})
            role_keys = {str(Path(folder).resolve()).casefold(): role for folder, role in roles.items()}
            for asset in data.get("assets", []) if isinstance(data, dict) else []:
                role = role_keys.get(str(Path(asset["path"]).parent).casefold())
                if role in {"clean", "vod", "vertical", "replay", "microphone", "game_audio"}:
                    asset["role"] = role
            if role_keys:
                core.save_project(data)
            for other in selected:
                _seen[other] = (*_seen[other][:2], -1)
                used.add(other)
            fingerprints.setdefault(fingerprint, []).append(path)
            _state["last_import"] = {"project_id": project["id"], "file": key,
                                      "at": core.now()}
            if cfg.get("auto_start_production", True):
                jobs.create(project["id"], "produce")
        except Exception as exc:
            _state["error"] = str(exc)[:250]


def _readable_end(path: Path) -> bool:
    video = path.suffix.lower() in core.VIDEO
    stream = ["-map", "0:v:0", "-frames:v", "1"] if video else ["-map", "0:a:0", "-t", "0.5"]
    result = core.run_capture([core.FFMPEG, "-hide_banner", "-loglevel", "error", "-xerror",
                               "-sseof", "-1", "-i", path, *stream, "-f", "null", "-"],
                              timeout=45)
    return result.returncode == 0
