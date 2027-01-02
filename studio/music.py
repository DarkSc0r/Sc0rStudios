from __future__ import annotations

import os
import math
import hashlib
import subprocess
import threading
from pathlib import Path

from . import core, media


_lock = threading.RLock()
PLATFORMS = {"youtube", "tiktok", "twitch", "instagram"}


def track_id(path: Path) -> str:
    return hashlib.sha256(os.path.normcase(str(path.resolve())).encode()).hexdigest()[:20]


def library() -> list[dict]:
    tracks = core.read_json(core.DATA / "approved_music.json", [])
    tracks = [track for track in tracks if isinstance(track,dict) and isinstance(track.get("path"),str)
              and track["path"].strip()] if isinstance(tracks,list) else []
    for track in tracks:
        track.setdefault("id", track_id(Path(track["path"])))
        track.setdefault("artist", "")
        track.setdefault("usage", [])
        track.setdefault("favorite", False)
        track.setdefault("excluded", False)
    return tracks


def update(identifier: str, changes: dict) -> dict:
    with _lock:
        tracks = library()
        track = next((item for item in tracks if item["id"] == identifier), None)
        if not track:
            raise FileNotFoundError("Music track not found")
        edited = dict(track)
        for key in ("title", "artist", "mood", "license", "attribution"):
            if key in changes:
                edited[key] = str(changes[key]).strip()[:1000]
        for key in ("approved", "excluded", "favorite"):
            if key in changes:
                edited[key] = changes[key] is True
        if "platforms" in changes:
            edited["platforms"] = sorted(PLATFORMS.intersection(changes["platforms"]))
        if edited.get("approved") and (not edited.get("license") or not edited.get("platforms")):
            raise ValueError("Approval requires a license or permission and at least one platform")
        if edited.get("approved"):
            path = Path(edited["path"])
            if not path.is_file():
                raise ValueError("The referenced audio file is missing")
            edited["approved_fingerprint"] = core.file_metadata(path, "fingerprint", core.fingerprint)
        track.update(edited)
        core.atomic_json(core.DATA / "approved_music.json", tracks)
        return track


def analyze(path: Path) -> dict:
    # Analyze a bounded sample. Tempo is a suggestion, never a licensing signal.
    result = subprocess.run([str(core.FFMPEG), "-v", "error", "-i", str(path), "-t", "75",
                             "-vn", "-ac", "1", "-ar", "2000", "-f", "s16le", "-"],
                            capture_output=True, timeout=90, check=True)
    from array import array
    samples = array("h")
    samples.frombytes(result.stdout)
    bins = [math.sqrt(sum(value*value for value in samples[i:i+40])/40)
            for i in range(0, len(samples)-39, 40)]
    if len(bins) < 100:
        return {"tempo_bpm": None, "energy": "unknown", "suggested_mood": "unknown"}
    rms = math.sqrt(sum(value*value for value in bins)/len(bins))/32768
    energy = "high" if rms > .19 else "medium" if rms > .07 else "low"
    onsets = [max(0, current-last) for last, current in zip(bins, bins[1:])]
    mean = sum(onsets)/len(onsets)
    centered = [value-mean for value in onsets]
    power = sum(value*value for value in centered)
    scores = [(sum(a*b for a,b in zip(centered, centered[lag:]))/power, lag)
              for lag in range(15, 51)] if power else []
    confidence, lag = max(scores, default=(0, 30))
    ordered = sorted(bins)
    dynamics = (ordered[int(len(bins)*.9)]-ordered[int(len(bins)*.1)]) / max(rms*32768, 1)
    bpm = round(3000/lag) if confidence >= .24 and dynamics >= .14 else None
    return {"tempo_bpm": bpm, "tempo_confidence": round(confidence, 2), "energy": energy,
            "suggested_mood": "upbeat" if bpm and bpm >= 112 and energy != "low"
                              else "calm" if energy == "low" else "focused"}


def import_tracks(payload: dict, progress) -> str:
    paths = []
    for raw in payload.get("paths", []):
        supplied = Path(raw).expanduser().resolve(strict=True)
        if supplied.is_dir():
            progress(0, "Scanning " + supplied.name)
            for directory, children, files in os.walk(supplied, followlinks=False):
                progress(0, "Scanning " + Path(directory).name)
                children[:] = [child for child in children if not (Path(directory)/child).is_symlink()
                               and not (getattr((Path(directory)/child).lstat(), "st_file_attributes", 0) & 0x400)]
                paths.extend(Path(directory)/name for name in files if Path(name).suffix.lower() in core.AUDIO)
        elif supplied.suffix.lower() in core.AUDIO:
            paths.append(supplied)
    paths = list(dict.fromkeys(paths))
    if not paths:
        raise ValueError("No supported audio files found")
    known = {track["id"] for track in library()}
    imported, errors = [], []
    for i, path in enumerate(paths):
        progress(i/len(paths), f"Analyzing {i+1} of {len(paths)}: {path.name}")
        identifier = track_id(path)
        if identifier in known:
            continue
        try:
            info = core.file_metadata(path, "probe", core.probe)
            if not info["audio_streams"] or info["duration"] <= 0:
                raise ValueError("No readable audio")
            try:
                analysis = core.file_metadata(path, "music-analysis-v2", analyze)
            except (OSError, subprocess.SubprocessError, ValueError):
                analysis = {"energy": "unknown", "suggested_mood": "", "tempo_bpm": None}
            imported.append({"id": identifier, "path": str(path.resolve()), "title": path.stem,
                             "artist": "", "duration": info["duration"], "approved": False,
                             "favorite": False, "excluded": False, "platforms": [], "mood": "",
                             "license": "", "attribution": "", "usage": [], **analysis})
            known.add(identifier)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            errors.append(f"{path.name}: {exc}")
    if not imported and errors:
        raise ValueError("No tracks imported. " + errors[0])
    with _lock:
        current = library()
        present = {track["id"] for track in current}
        core.atomic_json(core.DATA / "approved_music.json", current + [
            track for track in imported if track["id"] not in present])
    return f"Imported {len(imported)} track(s)" + (f". {len(errors)} failed: {errors[0]}" if errors else "")


def mark_used(track: dict, data: dict):
    with _lock:
        tracks = library()
        active = next((item for item in tracks if item["id"] == track["id"]), None)
        if active:
            usage = active.setdefault("usage", [])
            if not any(item["project_id"] == data["id"] for item in usage):
                usage.append({"project_id": data["id"], "title": data["title"], "at": core.now()})
                core.atomic_json(core.DATA / "approved_music.json", tracks)


def save(tracks: list[dict]) -> list[dict]:
    verified = []
    for track in tracks:
        path = Path(str(track.get("path", ""))).expanduser()
        platforms = track.get("platforms", [])
        if (track.get("approved") is not True or not path.is_file()
                or path.suffix.lower() not in core.AUDIO or not str(track.get("license", "")).strip()
                or not isinstance(platforms, list) or not platforms):
            raise ValueError("Each track needs a local audio file, approval, a license and allowed platforms")
        duration = core.probe(path)["duration"]
        if duration <= 0:
            raise ValueError("Music duration is unknown: " + path.name)
        verified.append({"path": str(path.resolve()), "title": str(track.get("title") or path.stem),
                         "mood": str(track.get("mood", "")), "energy": str(track.get("energy", "")),
                         "license": str(track["license"]), "attribution": str(track.get("attribution", "")),
                         "platforms": [str(platform).lower() for platform in platforms],
                         "duration": duration, "approved": True})
    core.atomic_json(core.DATA / "approved_music.json", verified)
    return verified


def choose(data: dict, duration: float = 0) -> dict | None:
    if not data.get("music_enabled"):
        return None
    prefs = core.accepted_preferences(data.get("series_id", ""))
    preference = prefs.get("music", "").casefold()
    pace = prefs.get("pacing", "").casefold()
    tone = data.get("music_mood") or {"funny": "upbeat", "progression": "focused",
                                     "recap": "calm"}.get(data.get("mode"), "calm")
    duration = duration if type(duration) in (int,float) and math.isfinite(duration) and duration > 0 else 0
    eligible = []
    for track in library():
        path = Path(track["path"])
        if (not track.get("approved") or track.get("excluded") or not track.get("license")
                or "youtube" not in track.get("platforms", []) or not path.is_file()):
            continue
        seconds = track.get("duration")
        if type(seconds) not in (int,float) or not math.isfinite(seconds) or seconds <= 0:
            continue
        approved = track.get("approved_fingerprint")
        if approved and approved != core.file_metadata(path, "fingerprint", core.fingerprint):
            continue
        eligible.append(track)
    def rank(track):
        mood = (track.get("mood") or track.get("suggested_mood") or "").casefold()
        energy = track.get("energy", "")
        pace_score = 1 if ("fast" in pace and energy == "high" or "slow" in pace and energy == "low") else 0
        coverage = min(1, track["duration"]/max(duration, 1))
        return (3*(tone.casefold() == mood) + 2*bool(mood and mood in preference) + pace_score
                + coverage + .5*track.get("favorite", False) - .12*len(track.get("usage", [])))
    selected = data.get("_workspace_track_id")
    if selected:
        return next((track for track in eligible if track.get("id")==selected),None)
    return max(eligible, key=lambda track: (rank(track), -len(track.get("usage") or []),
                                             track.get("id", "")), default=None)


def mix(data: dict, source: Path, progress, should_cancel, *, record_usage=True, voice_key=None) -> Path:
    if not data.get("music_enabled"):
        return source
    duration = core.probe(source)["duration"]
    track = choose(data, duration)
    if not track:
        data.pop("music_credit", None)
        return source
    learned = core.accepted_preferences(data["series_id"]) if data.get("series_id") else {}
    gain = max(0.01, min(0.25, float(data.get("music_gain", learned.get("learned_music_gain", 0.12)))))
    start = data.get("_workspace_music_start",0)
    end = min(duration,data.get("_workspace_music_end") or duration)
    if start>=end:
        raise ValueError("Approved music region falls outside the rendered timeline")
    length = end-start
    fade = min(1.8,length/3)
    target = source.with_name("episode-with-approved-music.mp4")
    temp = target.with_suffix(".partial.mp4")
    inputs = ["-i",source,"-stream_loop","-1","-i",track["path"]]
    bed = (f"[1:a]atrim=duration={length},asetpts=PTS-STARTPTS,volume={gain},"
           f"afade=t=in:d={fade},afade=t=out:st={length-fade}:d={fade},"
           f"adelay={round(start*1000)}:all=1,apad,atrim=duration={duration}[bed];")
    dry, wet = "[0:a]", "[bed]"
    if data.get("_workspace_duck",True):
        if voice_key is not None:
            inputs += ["-i",voice_key]
            bed += "[2:a]anull[key];"
        else:
            bed += "[0:a]asplit=2[voice][key];"
            dry = "[voice]"
        bed += "[bed][key]sidechaincompress=threshold=0.03:ratio=7:attack=15:release=320[ducked];"
        wet = "[ducked]"
    audio = bed+dry+wet+"amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.89:level=0:latency=1[a]"
    media.ffmpeg([*inputs, "-filter_complex", audio,
                  "-map", "0:v:0", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                  "-t", duration, temp], temp, duration, progress, should_cancel)
    os.replace(temp, target)
    data["music_free_video"] = str(source)
    data["music_credit"] = track["attribution"] or (" / ".join(filter(None, [track["title"], track.get("artist")]))
                                                    + " (" + track["license"] + ")")
    if record_usage:
        mark_used(track, data)
    return target
