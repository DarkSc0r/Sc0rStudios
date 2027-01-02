from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import sqlite3
import subprocess
import threading
import uuid
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

APP_ROOT = Path(__file__).resolve().parents[1]
REBRAND_ROOT = APP_ROOT.parents[1] if len(APP_ROOT.parents) > 1 else APP_ROOT
DATA = Path(os.environ["STUDIO_DATA_DIR"]).expanduser().resolve() if os.environ.get("STUDIO_DATA_DIR") else APP_ROOT / "Data"
PROJECTS = DATA / "Series"
DB = DATA / "studio.sqlite3"
def media_tool(name: str) -> Path:
    locations = [APP_ROOT / "Tools" / (name + ".exe"), REBRAND_ROOT / "References" / "tools" / (name + ".exe")]
    configured = os.environ.get("STUDIO_FFMPEG_DIR")
    if configured:
        locations.insert(0, Path(configured) / (name + ".exe"))
    found = shutil.which(name)
    if found:
        locations.append(Path(found))
    return next((path for path in locations if path.is_file()), locations[0])


FFMPEG = media_tool("ffmpeg")
FFPROBE = media_tool("ffprobe")
VIDEO = {".mp4", ".mkv", ".mov", ".webm", ".avi"}
AUDIO = {".wav", ".mp3", ".flac", ".m4a", ".aac", ".ogg"}
MARKER = {".txt", ".csv", ".log", ".json"}
SUBTITLE = {".srt", ".vtt"}
STAMP = re.compile(r"(20\d{2})[-_. ]([01]\d)[-_. ]([0-3]\d)[ T_.-]([0-2]\d)[-_.:]([0-5]\d)[-_.:]([0-5]\d)")
EVENT = re.compile(r"^(EVENT|HOTKEY):(.+?)\s*@\s*(20\d{2}-\d\d-\d\d \d\d:\d\d:\d\d)", re.I)
ELAPSED = re.compile(r"^(\d+):([0-5]\d):([0-5]\d) (Record|Stream) Time Marker(?: \((not recording|not streaming)\))?\s*$", re.I)
_lock = threading.RLock()


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def atomic_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    temp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(temp, path)


def read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def init(recover_jobs: bool = True) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    PROJECTS.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(DB)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("""CREATE TABLE IF NOT EXISTS jobs(
            id TEXT PRIMARY KEY, project_id TEXT NOT NULL, kind TEXT NOT NULL,
            state TEXT NOT NULL, stage TEXT NOT NULL, progress REAL NOT NULL,
            message TEXT NOT NULL, checkpoint INTEGER NOT NULL, error TEXT,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS cache(
            cache_key TEXT PRIMARY KEY, kind TEXT NOT NULL, data TEXT NOT NULL,
            created_at TEXT NOT NULL)""")
        db.execute("CREATE TABLE IF NOT EXISTS file_metadata (cache_key TEXT PRIMARY KEY, data TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS job_payloads (id TEXT PRIMARY KEY, data TEXT NOT NULL)")
        db.execute("""CREATE TABLE IF NOT EXISTS job_stage_runs(
            id TEXT PRIMARY KEY, job_id TEXT NOT NULL, stage TEXT NOT NULL,
            attempt INTEGER NOT NULL, state TEXT NOT NULL, started_at TEXT NOT NULL,
            updated_at TEXT NOT NULL, finished_at TEXT, progress REAL NOT NULL,
            message TEXT NOT NULL, error TEXT)""")
        db.execute("CREATE INDEX IF NOT EXISTS job_stage_runs_job ON job_stage_runs(job_id, started_at)")
        db.execute("CREATE INDEX IF NOT EXISTS job_stage_runs_history ON job_stage_runs(stage, state, finished_at)")
        if recover_jobs:
            recovery_stamp = now()
            db.execute("UPDATE jobs SET state='paused', message='Paused after application restart' "
                   "WHERE state IN ('running','queued','waiting_for_resources','pausing','cancelling')")
            db.execute("UPDATE job_stage_runs SET state='interrupted', updated_at=?, "
                       "message='Interrupted by application restart' WHERE state='running'",
                       (recovery_stamp,))
        db.commit()
    settings_path = DATA / "settings.json"
    if not settings_path.exists():
        atomic_json(settings_path, {
            "mode": "balanced", "cpu_threads": 4, "ollama_url": "http://127.0.0.1:11434",
            "ollama_model": "qwen3.5:9b-q4_K_M", "ollama_quantization": "Q4_K_M",
            "ollama_context": 16384, "ollama_inference_timeout": 120, "whisper_model_path": "",
            "use_source_audio": False,
            "source_audio_rights_confirmed": False, "hardware_encoder": "auto",
            "marker_before_seconds": 12, "marker_after_seconds": 22,
            "watch_directories": [], "auto_prepare_completed_recordings": False,
            "stable_recording_seconds": 90,
            "marker_directory": ""})
    else:
        existing = read_json(settings_path, {})
        defaults = {"ollama_url": "http://127.0.0.1:11434", "ollama_inference_timeout": 120,
                    "ollama_model": "qwen3.5:9b-q4_K_M", "ollama_quantization": "Q4_K_M",
                    "ollama_context": 16384, "watch_directories": [],
                    "auto_prepare_completed_recordings": False, "stable_recording_seconds": 90,
                    "marker_directory": ""}
        changed = False
        for key, value in defaults.items():
            if key not in existing or (key == "ollama_model" and
                                       existing.get(key) in {"", "qwen3.5:9b"}):
                existing[key] = value
                changed = True
        if changed:
            atomic_json(settings_path, existing)
    profile = DATA / "profiles" / "ftb_neotech_hardcore.json"
    if not profile.exists():
        atomic_json(profile, {
            "id": "ftb_neotech_hardcore", "name": "FTB NeoTech Hardcore",
            "game": "Minecraft", "creator": "Dark Sc0r",
            "rules": ["One life", "Complete 100% of the quest book", "No cheats or exploits"],
            "long_term_goal": "Build an organized, visually unique automated factory",
            "twitch_url": "",
            "discord_url": "",
            "vocabulary": ["FTB NeoTech", "Minecraft", "Dark Sc0r", "villager breeder",
                           "Steel Boiler", "Steel Macerator", "Steam Blast Furnace"],
            "confirmed_context": "The Episode 00 waterfront building is an unfinished villager breeder, not the main factory.",
            "next_episode": ""})
    preference_path = DATA / "creator_preferences.json"
    if not preference_path.exists():
        atomic_json(preference_path, {
            "pacing": "", "narration_style": "Casual, clear, first person",
            "music": "Only approved licensed music",
            "subtitles": "Readable, restrained, no excessive effects",
            "thumbnails": "Actual gameplay, strong small-size readability",
            "episode_structure": "", "transitions": "Simple cuts unless a transition serves the story",
            "approved_edits": [], "rejected_edits": []})


def settings() -> dict:
    return read_json(DATA / "settings.json", {})


def save_settings(changes: dict) -> dict:
    current = settings()
    allowed = {"mode", "cpu_threads", "ollama_url", "ollama_model", "whisper_model_path",
               "use_source_audio", "source_audio_rights_confirmed", "hardware_encoder",
               "marker_before_seconds", "marker_after_seconds", "ollama_quantization",
               "ollama_context", "ollama_inference_timeout", "watch_directories", "auto_prepare_completed_recordings",
               "stable_recording_seconds", "marker_directory", "auto_start_production", "watch_series_id", "processing_schedule", "watch_roles", "allow_archive_broll", "resume_interrupted_jobs", "finish_after_voiceover", "visual_analysis", "burn_short_captions"}
    for key, value in changes.items():
        if key in allowed:
            current[key] = value
    current["cpu_threads"] = max(1, min(16, int(current.get("cpu_threads", 4))))
    if current.get("mode") not in {"fast", "balanced", "high_quality", "low_resource"}:
        current["mode"] = "balanced"
    from .local_ai import normalize_endpoint
    current["ollama_url"] = normalize_endpoint(current.get("ollama_url") or "http://127.0.0.1:11434")
    current["ollama_inference_timeout"] = max(5, min(900, int(current.get("ollama_inference_timeout", 120))))
    current["ollama_context"] = max(2048, min(32768, int(current.get("ollama_context", 16384))))
    current["stable_recording_seconds"] = max(30, min(3600, int(
        current.get("stable_recording_seconds", 90))))
    current["watch_directories"] = [str(Path(value).expanduser()) for value in
                                    current.get("watch_directories", []) if isinstance(value, str) and value.strip()]
    if current.get("use_source_audio") and not current.get("source_audio_rights_confirmed"):
        current["use_source_audio"] = False
    atomic_json(DATA / "settings.json", current)
    return current


def accepted_preferences(series_id: str) -> dict:
    prefs = read_json(DATA / "creator_preferences.json", {})
    decisions = [item for item in prefs.get("learned_decisions", [])
                 if item.get("series_id") == series_id][-8:]
    counts = {}
    for item in decisions:
        for action in set(item.get("actions", [])):
            counts[action] = counts.get(action, 0) + 1
    if not prefs.get("pacing") and counts.get("tightened pacing", 0) >= 2:
        prefs["pacing"] = "Tighter pacing"
    prefs["learned_thumbnail_words"] = 2 if counts.get("simplified thumbnail text", 0) >= 2 else 4
    prefs["learned_music_gain"] = 0.08 if counts.get("reduced music volume", 0) >= 2 else 0.12
    return prefs


def profiles() -> list[dict]:
    return [read_json(p, {}) for p in sorted((DATA / "profiles").glob("*.json"))]


def save_profile(profile: dict) -> dict:
    profile_id = re.sub(r"[^a-z0-9_]+", "_", str(profile.get("id") or profile.get("name") or "series").lower()).strip("_")
    if not profile_id or not profile.get("name"):
        raise ValueError("Series name is required")
    profile["id"] = profile_id
    atomic_json(DATA / "profiles" / (profile_id + ".json"), profile)
    return profile


def profile_for(profile_id: str) -> dict:
    profile = read_json(DATA / "profiles" / (profile_id + ".json"))
    if not profile:
        raise ValueError("Unknown series profile")
    return profile


def project_path(project_id: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{12}", project_id):
        raise ValueError("Invalid project id")
    for path in PROJECTS.glob("*/Episodes/" + project_id):
        if path.is_dir():
            return path
    raise FileNotFoundError("Project not found")


def project(project_id: str) -> dict:
    return read_json(project_path(project_id) / "project.json", {})


def save_project(data: dict) -> None:
    with _lock:
        atomic_json(project_path(data["id"]) / "project.json", data)


PRODUCTION_MODES = {"full_package", "episode", "shorts", "recap", "funny",
                    "progression", "repurpose", "automatic"}


def create_project(profile_id: str, title: str, mode: str = "full_package") -> dict:
    profile_for(profile_id)
    if mode not in PRODUCTION_MODES:
        raise ValueError("Unknown production mode")
    project_id = uuid.uuid4().hex[:12]
    folder = PROJECTS / profile_id / "Episodes" / project_id
    folder.mkdir(parents=True, exist_ok=False)
    for sub in ("Analysis", "Previews", "Rough", "Voiceovers", "Final", "Shorts",
                "Thumbnails", "Publishing", "QA", "Logs", "Cache"):
        (folder / sub).mkdir()
    data = {"id": project_id, "series_id": profile_id, "title": title.strip() or "Untitled episode",
            "created_at": now(), "status": "importing", "mode": mode, "assets": [], "warnings": [],
            "voice_blocks": [], "selected_candidates": []}
    atomic_json(folder / "project.json", data)
    return data


def list_projects(include_hidden=False) -> list[dict]:
    results = []
    for path in PROJECTS.glob("*/Episodes/*/project.json"):
        data = read_json(path, {})
        if data and (include_hidden or not (data.get("is_test") or data.get("archived"))):
            results.append(data)
    return sorted(results, key=lambda item: item.get("created_at", ""), reverse=True)


def run_capture(args: list[str], timeout: int = 60) -> subprocess.CompletedProcess:
    return subprocess.run([str(a) for a in args], capture_output=True, text=True,
                          timeout=timeout, encoding="utf-8", errors="replace")


def audio_track(asset, purpose):
    """Validate a zero-based audio ordinal separately for analysis and synchronization."""
    count = asset.get("media", {}).get("audio_streams", 0)
    key = purpose + "_audio_track"
    track = asset.get(key)
    if key not in asset:
        from .draft_audio import source_streams
        found = next((row["ordinal"] for row in source_streams(asset)
                      if row["role"]=="microphone"),0) if purpose=="analysis" else 0
        track = found
    if type(track) is not int or track < 0 or track >= count:
        raise ValueError("Select an audio track present in the recording")
    return track


def probe(path: Path) -> dict:
    if not FFPROBE.exists():
        raise RuntimeError("FFprobe is missing; check Diagnostics")
    result = run_capture([FFPROBE, "-v", "error", "-show_format", "-show_streams",
                          "-of", "json", path], timeout=90)
    if result.returncode:
        raise ValueError("FFprobe could not read " + path.name + ": " + result.stderr[-500:])
    raw = json.loads(result.stdout)
    video = next((s for s in raw.get("streams", []) if s.get("codec_type") == "video"), {})
    audio = [s for s in raw.get("streams", []) if s.get("codec_type") == "audio"]
    ratio = video.get("avg_frame_rate") or video.get("r_frame_rate") or "0/1"
    try:
        num, den = ratio.split("/")
        fps = round(int(num) / int(den), 3) if int(den) else 0.0
    except (ValueError, ZeroDivisionError):
        fps = 0.0
    duration = raw.get("format", {}).get("duration") or video.get("duration") or 0

    def stream_duration(stream):
        try:
            seconds=float(stream.get("duration"))
        except (TypeError,ValueError):
            return None
        return seconds if math.isfinite(seconds) and seconds>=0 else None

    return {"duration": float(duration), "width": int(video.get("width") or 0),
            "height": int(video.get("height") or 0), "fps": fps,
            "video_codec": video.get("codec_name"), "audio_codec": audio[0].get("codec_name") if audio else None,
            "audio_streams": len(audio),
            "audio_tracks": [{"ordinal": index, "stream_index": stream.get("index"),
                              "codec": stream.get("codec_name"), "channels": stream.get("channels"),
                              "duration": stream_duration(stream),
                              "title": stream.get("tags", {}).get("title", "")}
                             for index, stream in enumerate(audio)],
            "format": raw.get("format", {}).get("format_name", ""),
            "video_start": float(video.get("start_time") or 0),
            "audio_start": float(audio[0].get("start_time") or 0) if audio else None,
            "video_duration": stream_duration(video),
            "audio_duration": stream_duration(audio[0]) if audio else None,
            "size": path.stat().st_size}


def fingerprint(path: Path) -> str:
    """Fast content fingerprint from size and end samples."""
    digest = hashlib.sha256()
    size = path.stat().st_size
    digest.update(str(size).encode())
    with path.open("rb") as stream:
        digest.update(stream.read(1024 * 1024))
        if size > 1024 * 1024:
            stream.seek(max(0, size - 1024 * 1024))
            digest.update(stream.read(1024 * 1024))
    return digest.hexdigest()


def full_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(8 * 1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def file_kind(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in VIDEO:
        return "video"
    if ext in AUDIO:
        return "audio"
    if ext in SUBTITLE:
        return "subtitle"
    if ext in MARKER:
        return "marker"
    raise ValueError("Unsupported file type: " + ext)


def inferred_start(path: Path) -> str | None:
    match = STAMP.search(path.name)
    if not match:
        return None
    try:
        return datetime(*map(int, match.groups())).isoformat(sep=" ", timespec="seconds")
    except ValueError:
        return None


def file_metadata(path: Path, operation: str, calculate):
    before = path.stat()
    identity = [str(path.resolve()), before.st_size, before.st_mtime_ns, before.st_ctime_ns,
                operation, ["audio-tracks-v2", str(FFPROBE)] if operation == "probe" else ""]
    key = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
    with closing(sqlite3.connect(DB, timeout=20)) as db:
        cached = db.execute("SELECT data FROM file_metadata WHERE cache_key=?", (key,)).fetchone()
    if cached:
        return json.loads(cached[0])
    result = calculate(path)
    after = path.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise ValueError("File is still changing: " + path.name)
    with closing(sqlite3.connect(DB, timeout=20)) as db:
        db.execute("INSERT OR IGNORE INTO file_metadata VALUES(?,?)", (key, json.dumps(result)))
        db.commit()
    return result


def add_paths(project_id: str, paths: list[str], recording_starts: dict[str, str] | None = None,
              *, progress=lambda *_: None, should_cancel=lambda: False) -> dict:
    data = project(project_id)
    seen = {a["fingerprint"] for a in data["assets"]}
    starts = recording_starts or {}
    existing_paths = {os.path.normcase(asset["path"]): asset for asset in data["assets"]}
    updated = False
    changed = False
    for index, raw in enumerate(paths):
        if should_cancel():
            from .media import Cancelled
            raise Cancelled()
        progress(index / max(1, len(paths)), f"Checking {index+1} of {len(paths)}: {Path(raw).name}")
        path = Path(raw).expanduser().resolve(strict=True)
        if not path.is_file():
            raise ValueError("Not a file: " + str(path))
        kind = file_kind(path)
        existing = existing_paths.get(os.path.normcase(str(path)))
        stat = path.stat()
        stamp = [stat.st_size, stat.st_mtime_ns]
        explicit_start = starts.get(str(path)) or starts.get(raw)
        if explicit_start:
            try:
                explicit_start = datetime.strptime(explicit_start, "%Y-%m-%d %H:%M:%S").isoformat(sep=" ")
            except ValueError as exc:
                raise ValueError("Use YYYY-MM-DD HH:MM:SS for the recording start") from exc
        if existing and existing.get("file_stamp") == stamp:
            if explicit_start and existing.get("recording_start_local") != explicit_start:
                existing["recording_start_local"] = explicit_start
                updated = True
            continue
        tag = file_metadata(path, "fingerprint", fingerprint)
        if tag in seen:
            matches = [a for a in data["assets"] if a["fingerprint"] == tag]
            if existing and existing["fingerprint"] == tag:
                if not existing.get("file_stamp"):
                    existing["file_stamp"] = stamp
                    if explicit_start:
                        existing["recording_start_local"] = explicit_start
                    updated = True
                    continue
                # An in-place rewrite with the same sampled bytes still needs a fresh probe.
                matches = [asset for asset in matches if asset is not existing]
            candidate_hash = file_metadata(path, "complete hash", full_hash)
            if any(file_metadata(Path(a["path"]), "complete hash", full_hash) == candidate_hash
                   for a in matches if Path(a["path"]).is_file()):
                continue
        item = {"id": existing["id"] if existing else uuid.uuid4().hex[:12], "path": str(path), "name": path.name,
                "file_stamp": stamp,
                "kind": kind, "fingerprint": tag,
                "recording_start_local": explicit_start or inferred_start(path),
                "imported_at": now()}
        if kind in {"video", "audio"}:
            item["media"] = file_metadata(path, "probe", probe)
            if kind == "video" and not item["media"]["width"]:
                item["warning"] = "No video stream detected"
            if kind == "video":
                item["role"] = ("vertical" if item["media"]["height"] > item["media"]["width"]
                                else "clip" if item["media"]["duration"] < 90
                                else "gameplay")
                name = path.stem.lower()
                if item["role"] != "vertical":
                    if re.search(r"^clean(?:[ _.-]|$)", name) or any(label in name for label in ("source record", "source_record", "clean gameplay")):
                        item["role"] = "clean"
                    elif "replay" in name:
                        item["role"] = "replay"
                    elif "vod" in name:
                        item["role"] = "vod"
            else:
                item["role"] = "microphone" if any(
                    name in path.stem.lower() for name in ("mic", "voice", "narration")) else (
                        "desktop" if re.search(r"(?:^|[ _.-])desktop(?:[ _.-]|$)",path.stem.lower()) else
                        "game_audio" if re.search(r"(?:^|[ _.-])(?:game(?:play)?|desktop)[ _.-]+(?:audio|stem)(?:[ _.-]|$)|^(?:game|desktop)(?:[ _.-]|$)", path.stem.lower())
                        else "audio")
        if existing:
            item["role"] = existing.get("role", item.get("role"))
            item["recording_start_local"] = (explicit_start or existing.get("recording_start_local")
                                             or item["recording_start_local"])
            for key in ("analysis_audio_track", "sync_audio_track"):
                track = existing.get(key)
                if type(track) is int and 0 <= track < item.get("media", {}).get("audio_streams", 0):
                    item[key] = track
            data["assets"][data["assets"].index(existing)] = item
        else:
            data["assets"].append(item)
        changed = True
        seen.add(tag)
        existing_paths[os.path.normcase(str(path))] = item
    if changed:
        data["status"] = "imported"
    if changed or updated:
        save_project(data)
    progress(1, "Imported file references")
    return data


def check_sources(data: dict) -> None:
    for asset in data.get("assets", []):
        path = Path(asset["path"])
        if not path.is_file():
            raise FileNotFoundError("Imported source is missing: " + str(path))
        media = asset.get("media")
        if media and path.stat().st_size != media["size"]:
            raise ValueError("Imported source changed after import: " + str(path))


def recording_clock(value) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        clock = datetime.fromisoformat(value)
    except ValueError:
        return None
    return clock if clock.tzinfo is None else None


def recording_offset(source: dict, target: dict) -> float | None:
    start = recording_clock(source.get("recording_start_local"))
    other = recording_clock(target.get("recording_start_local"))
    if start is None or other is None:
        return None
    offset = (start - other).total_seconds()
    source_duration = source.get("media", {}).get("duration")
    target_duration = target.get("media", {}).get("duration")
    if target_duration is None or offset >= target_duration or (
            source_duration is not None and offset + source_duration <= 0):
        return None
    return offset


def parse_infowriter(path: Path) -> dict:
    events: list[dict] = []
    sessions: list[dict] = []
    start_recording: datetime | None = None
    start_stream: datetime | None = None
    first_stream: datetime | None = None
    current: dict | None = None
    for line in path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        match = EVENT.match(line)
        if match:
            kind, label, stamp = match.groups()
            instant = recording_clock(stamp)
            if instant is None:
                current = None
                continue
            action = label.strip().upper()
            if kind.upper() == "EVENT" and action.startswith("START RECORDING"):
                start_recording = instant
                sessions.append({"start": stamp, "end": None})
            if kind.upper() == "EVENT" and action.startswith("STOP RECORDING") and start_recording:
                sessions[-1]["end"] = stamp
            if kind.upper() == "EVENT" and action.startswith("START STREAM"):
                start_stream = instant
                first_stream = first_stream or instant
            current = {"kind": kind.upper(), "label": label.strip(), "at_local": stamp,
                       "record_seconds": None, "stream_seconds": None,
                       "recording_start_local": start_recording.isoformat(sep=" ") if start_recording else None,
                       "stream_start_local": start_stream.isoformat(sep=" ") if start_stream else None}
            if start_stream and instant >= start_stream:
                current["stream_seconds"] = (instant - start_stream).total_seconds()
            if kind.upper() == "EVENT" and action.startswith("STOP RECORDING"):
                start_recording = None
            if kind.upper() == "EVENT" and action.startswith("STOP STREAM"):
                start_stream = None
            events.append(current)
            continue
        elapsed = ELAPSED.match(line)
        if elapsed and current:
            hours, minutes, seconds = map(int, elapsed.groups()[:3])
            domain, inactive = elapsed.groups()[3:]
            key = domain.lower() + "_seconds"
            start_key = "recording_start_local" if domain.lower() == "record" else "stream_start_local"
            if inactive:
                current[key] = None
            elif current[start_key]:
                current[key] = hours * 3600 + minutes * 60 + seconds
    return {"path": str(path),
            "recording_start_local": sessions[0]["start"] if sessions else None,
            "recording_sessions": sessions,
            "stream_start_local": first_stream.isoformat(sep=" ") if first_stream else None,
            "events": events}


def session_marker_logs(data, directory):
    """Match closed InfoWriter sessions whose end agrees with the recording end."""
    if not directory or not Path(directory).is_dir():
        return []
    imported = {Path(asset["path"]).resolve() for asset in data["assets"] if asset["kind"] == "marker"}
    spans = []
    for asset in data["assets"]:
        start = recording_clock(asset.get("recording_start_local"))
        duration = asset.get("media", {}).get("duration", 0)
        if asset["kind"] == "video" and asset.get("role") in {"clean", "gameplay", "vod"} and start and duration > 0:
            spans.append((start, start + timedelta(seconds=duration)))
    matches = {span: [] for span in spans}
    if not matches:
        return []
    for path in Path(directory).iterdir():
        # InfoWriter's date-bearing filenames keep unrelated archives out of this lane.
        start_hint = recording_clock(inferred_start(path))
        if path.suffix.lower() not in {".txt", ".log"} or not start_hint or path.resolve() in imported:
            continue
        if not any(left - timedelta(hours=12) <= start_hint <= right for left, right in spans):
            continue
        try:
            if not path.is_file() or path.stat().st_size > 2_000_000:
                continue
            parsed = parse_infowriter(path)
        except (OSError, ValueError):
            continue
        if not any(event["kind"] == "HOTKEY" for event in parsed["events"]):
            continue
        sessions = [(recording_clock(item["start"]), recording_clock(item["end"]))
                    for item in parsed["recording_sessions"]]
        sessions.extend((recording_clock(event["stream_start_local"]), recording_clock(event["at_local"]))
                        for event in parsed["events"] if event["kind"] == "EVENT"
                        and event["label"].casefold().startswith("stop stream"))
        for start, end in matches:
            if any(left and right and left <= start + timedelta(seconds=3)
                   and abs((end - right).total_seconds()) <= 20 for left, right in sessions):
                matches[(start, end)].append(path.resolve())
    return sorted({paths[0] for paths in matches.values() if len(paths) == 1})


def match_markers(data: dict, extra_logs=()) -> list[dict]:
    videos = [a for a in data["assets"] if a["kind"] == "video"
              and a.get("role") not in {"vertical", "replay"}]
    results: list[dict] = []
    sources = [(Path(asset["path"]), False) for asset in data["assets"] if asset["kind"] == "marker"]
    sources.extend((path, True) for path in extra_logs)
    seen = set()
    for path, discovered in sources:
        parsed = parse_infowriter(path)
        for event in parsed["events"]:
            if event["kind"] != "HOTKEY":
                continue
            token = event["at_local"], event["label"]
            if token in seen:
                continue
            seen.add(token)
            event = {**event, "log_name":path.name, "discovered":discovered}
            when = datetime.fromisoformat(event["at_local"])
            matches = []
            usable_starts = 0
            for video in videos:
                start_text = video.get("recording_start_local")
                if not start_text:
                    continue
                start = recording_clock(start_text)
                if start is None:
                    continue
                usable_starts += 1
                seconds = (when - start).total_seconds()
                domain = "stream" if video.get("role") == "vod" else "record"
                anchor = recording_clock(event.get("stream_start_local" if domain == "stream"
                                                   else "recording_start_local"))
                explicit = event.get(domain + "_seconds")
                reason = "Absolute InfoWriter time matched recording start"
                if anchor and explicit is not None and abs((start - anchor).total_seconds()) <= 2:
                    if abs(explicit - seconds) <= 3:
                        seconds = float(explicit)
                        reason = f"InfoWriter {domain} timer corroborated recording start"
                if 0 <= seconds < video["media"]["duration"]:
                    matches.append((video, seconds, reason))
            clean = [match for match in matches if match[0].get("role") == "clean"]
            if len(clean) == 1:
                matches = clean
            if len(matches) == 1:
                video, seconds, reason = matches[0]
                results.append({**event, "asset_id": video["id"], "offset": seconds,
                                "confidence": 0.95, "reason": reason})
            else:
                if matches:
                    reason = "Multiple recordings cover this marker; verify recording starts and roles"
                elif not usable_starts:
                    reason = "No valid recording start; set the OBS recording start in Import Stream"
                else:
                    reason = "Marker outside recorded ranges; verify recording start rather than stream start"
                results.append({**event, "asset_id": None, "offset": None, "confidence": 0.0,
                                "reason": reason})
    return results


def gameplay_for(data: dict, source: dict, second: float):
    if source.get("role") == "clean":
        return source, 0
    matches = []
    for asset in data["assets"]:
        if (asset.get("role") != "clean" and
                not (source["kind"] == "audio" and asset.get("role") == "gameplay")):
            continue
        if asset["id"] == source["id"] or asset["kind"] != "video":
            continue
        offset = recording_offset(source, asset)
        if offset is None:
            continue
        link = data.get("audio_sync", {}).get(source["id"] + ":" + asset["id"])
        if link and link.get("timestamp_offset", offset) == offset:
            offset = link["offset"]
        if 0 <= second + offset < asset["media"]["duration"]:
            matches.append((asset, offset))
    clean = [match for match in matches if match[0]["role"] == "clean"]
    preferred = clean or matches
    if len(preferred) == 1:
        return preferred[0]
    if source["kind"] == "video":
        return source, 0
    return None, 0


def candidate_id(asset: dict, start: float, end: float, evidence: str) -> str:
    identity = f"{asset.get('fingerprint', asset['id'])}:{start:.3f}:{end:.3f}:{evidence}"
    return hashlib.sha256(identity.encode()).hexdigest()[:16]


def candidates(data: dict, *, markers=None) -> list[dict]:
    cfg = settings()
    videos = [a for a in data["assets"]
              if a["kind"] == "video" and a.get("media", {}).get("duration", 0) > 2
              and a.get("role") not in {"vertical", "replay"}]
    if not videos:
        videos = [a for a in data["assets"] if a["kind"] == "video"
                  and a.get("media", {}).get("duration", 0) > 2]
    by_id = {a["id"]: a for a in videos}
    result: list[dict] = []
    scores = {"potential short": 0.97, "funny": 0.93, "quest": 0.88,
              "automation": 0.86, "progress": 0.82, "showcase": 0.8,
              "explanation": 0.75, "failure": 0.78, "ending": 0.7}
    for marker in match_markers(data) if markers is None else markers:
        if marker["asset_id"] is None:
            continue
        if marker["asset_id"] not in by_id:
            continue
        target, offset_delta = gameplay_for(data, by_id[marker["asset_id"]], marker["offset"])
        if target is None:
            continue
        media = target["media"]
        offset = marker["offset"] + offset_delta
        before = float(cfg.get("marker_before_seconds", 12))
        after = float(cfg.get("marker_after_seconds", 22))
        start = max(0.0, offset - before)
        end = min(media["duration"], offset + after)
        label = marker["label"]
        score = max((v for k, v in scores.items() if k in label.lower()), default=0.72)
        result.append({"id": candidate_id(target, start, end, label), "asset_id": target["id"],
                       "start": round(start, 3), "end": round(end, 3),
                       "label": label, "score": score, "confidence": 0.92,
                       "evidence": ["InfoWriter HOTKEY at " + marker["at_local"], marker.get("reason", ""),
                                    "Log: " + marker.get("log_name", "Imported InfoWriter log")],
                       "marker": marker,
                       "format": "short" if "short" in label.lower() else "episode"})
    marked_ids = {c["asset_id"] for c in result}
    for asset in videos:
        duration = asset["media"]["duration"]
        if duration <= 90:
            points = [(0.0, min(duration, 28.0))]
        elif asset["id"] not in marked_ids:
            points = [(max(0.0, duration * frac - 12),
                       min(duration, duration * frac + 12))
                      for frac in (0.15, 0.45, 0.75)]
        else:
            points = []
        for start, end in points:
            result.append({"id": candidate_id(asset, start, end, "sparse"), "asset_id": asset["id"],
                           "start": round(start, 3), "end": round(end, 3),
                           "label": asset["name"].rsplit(".", 1)[0].replace("_", " "),
                           "score": 0.3, "confidence": 0.25,
                           "evidence": ["Sparse sample only; visual content requires review"],
                           "marker": None, "format": "episode"})
    return sorted(result, key=lambda c: (-c["score"], c["asset_id"], c["start"]))


def overlapping_candidates(first, second, assets):
    if first["asset_id"] == second["asset_id"]:
        return first["start"] < second["end"] and second["start"] < first["end"]
    source = assets.get(first["asset_id"], {})
    target = assets.get(second["asset_id"], {})
    roles = {source.get("role"), target.get("role")}
    if roles not in ({"clean", "vod"}, {"clean", "gameplay"}):
        return False
    offset = recording_offset(source, target)
    if offset is None:
        return False
    shared = min(first["end"] + offset, second["end"]) - max(first["start"] + offset, second["start"])
    return shared > 0 and shared >= .6 * min(first["end"] - first["start"], second["end"] - second["start"])


def episode_target_seconds(value: str) -> float:
    if not isinstance(value, str):
        return 360.0
    normalized = value.strip().casefold()
    durations = {"short": 360.0, "standard": 1080.0, "extended": 1800.0}
    if normalized in durations:
        return durations[normalized]
    match = re.fullmatch(r"([1-9][0-9]?)\s*(?:min(?:ute)?s?)?", normalized)
    if match and 1 <= int(match[1]) <= 60:
        return int(match[1]) * 60.0
    return 360.0


def create_plan(data: dict, found: list[dict], duration_target: str = "short") -> dict:
    limit = episode_target_seconds(duration_target)
    assets = {asset["id"]: asset for asset in data["assets"]}
    chosen = []
    total = 0.0
    qualified = [clip for clip in found if clip["confidence"] >= .55]
    for candidate in qualified or found:
        length = candidate["end"] - candidate["start"]
        if total + length > limit + 1e-6 and chosen:
            continue
        if any(overlapping_candidates(candidate, old, assets) for old in chosen):
            continue
        chosen.append(candidate)
        total += length
        if len(chosen) >= 24:
            break
    recorded = all(recording_clock(assets[c["asset_id"]].get("recording_start_local")) for c in chosen)
    imported_order = {asset["id"]: index for index, asset in enumerate(data["assets"])}
    def chronology(candidate):
        if recorded:
            local_start = recording_clock(assets[candidate["asset_id"]]["recording_start_local"])
            return (local_start + timedelta(seconds=candidate["start"]),)
        return imported_order[candidate["asset_id"]], candidate["start"]
    chosen.sort(key=chronology)
    timeline = []
    cursor = 0.0
    for candidate in chosen:
        length = candidate["end"] - candidate["start"]
        timeline.append({"candidate_id": candidate["id"], "asset_id": candidate["asset_id"],
                         "source_path": assets[candidate["asset_id"]]["path"],
                         "start": candidate["start"], "end": candidate["end"],
                         "timeline_start": round(cursor, 3), "label": candidate["label"],
                         "confidence": candidate["confidence"],
                         "event_kind": candidate.get("event_kind"),
                         "requires_visual_review": bool(candidate.get("requires_visual_review")),
                         "evidence": candidate["evidence"],"speech": candidate.get("speech",[])})
        cursor += length
    return {"production_quality": "evidence_based" if any(
                segment["confidence"] >= 0.55 for segment in timeline) else "diagnostic",
            "target": duration_target, "target_seconds": limit, "duration": round(cursor, 3), "segments": timeline,
            "warnings": ["Sparse and visual-only candidates need review before factual narration"]
            if any(c["confidence"] < 0.55 for c in chosen) else []}


def voice_blocks(plan: dict, series: dict) -> list[dict]:
    blocks = []
    rules = ", ".join(series.get("rules", []))
    for index, seg in enumerate(plan["segments"]):
        suggested = ""
        if index == 0 and rules and not series.get("episode_history"):
            suggested = (f"I'm {series.get('creator', 'the creator')}, and this is "
                         f"{series.get('name', 'the series')}. The plan is {rules.lower()}.")
        blocks.append({"id": f"vo-{index+1:02d}", "segment_index": index,
                       "screen": seg["label"], "candidate_id": seg["candidate_id"], "suggested": suggested,
                       "recording": None,
                       "target_seconds": round(seg["end"] - seg["start"], 1),
                       "note": "Describe only what you can verify in this clip." if not suggested
                               else "Series rules come from your profile; adjust to sound like you."})
    return blocks


def diagnostics() -> dict:
    from . import local_ai, transcribe
    try:
        ollama = local_ai.connection_status()
    except ValueError as exc:
        ollama = {"available": False, "reachable": False, "kind": "configuration", "reason": str(exc)}
    manifests = Path.home() / ".ollama" / "models" / "manifests" / "registry.ollama.ai" / "library"
    offline_models = [str(p.relative_to(manifests)).replace("\\", ":") for p in manifests.glob("*/*")
                      if p.is_file()] if manifests.is_dir() else []
    return {"ffmpeg": str(FFMPEG) if FFMPEG.exists() else None,
            "ffprobe": str(FFPROBE) if FFPROBE.exists() else None,
            "ollama": {**ollama, "local_manifests": offline_models},
            "whisper": {"available": transcribe.ready(),
                        "local_model_exists": transcribe.ready(),
                        "model_directory": str(transcribe.model_directory())},
            "cpu_threads": os.cpu_count(),
            "disk_free_gb": round(shutil.disk_usage(DATA).free / 1e9, 1),
            "amf_compiled": "h264_amf" in run_capture(
                [FFMPEG, "-hide_banner", "-encoders"]).stdout if FFMPEG.exists() else False,
            "amf_tested": read_json(DATA / "amf-test.json")}
