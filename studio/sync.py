from __future__ import annotations

import subprocess

from . import core

RATE = 2000
WINDOW_SECONDS = 12


def _sample(asset: dict, start: float, duration: float):
    import numpy as np
    result = subprocess.run([str(core.FFMPEG), "-hide_banner", "-loglevel", "error", "-ss",
                             str(start), "-i", asset["path"], "-t", str(duration), "-vn",
                             "-map", f"0:a:{core.audio_track(asset, 'sync')}", "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"],
                            capture_output=True, timeout=25)
    if result.returncode:
        return np.array([])
    return np.frombuffer(result.stdout, dtype="<i2").astype("float64")


def correlate(source: dict, target: dict, offset: float, *, anchor: float = 2.0) -> dict | None:
    """Refine a timestamp offset only when both tracks contain the same sound."""
    try:
        import numpy as np
    except ImportError:
        return None
    source_start = max(anchor, 2.0 - offset)
    target_start = source_start + offset - 2
    if (source_start + WINDOW_SECONDS > source["media"]["duration"]
            or target_start + WINDOW_SECONDS + 4 > target["media"]["duration"]):
        return None
    reference = _sample(source, source_start, WINDOW_SECONDS)
    search = _sample(target, target_start, WINDOW_SECONDS + 4)
    n = len(reference)
    if n < RATE * 5 or len(search) < n:
        return None
    reference -= reference.mean()
    energy = np.linalg.norm(reference)
    if energy < n ** 0.5 * 30:
        return None
    fft_size = 1 << (len(search) + n - 1).bit_length()
    cross = np.fft.irfft(np.fft.rfft(search, fft_size) *
                         np.fft.rfft(reference[::-1], fft_size), fft_size)[n-1:len(search)]
    total = np.concatenate(([0.0], np.cumsum(search)))
    squares = np.concatenate(([0.0], np.cumsum(search ** 2)))
    sums = total[n:] - total[:-n]
    variance = squares[n:] - squares[:-n] - (sums ** 2 / n)
    scores = np.abs(cross) / (energy * np.sqrt(np.maximum(variance, 1)))
    peak = int(scores.argmax())
    competing = scores.copy()
    competing[max(0, peak-RATE//10):peak+RATE//10] = 0
    confidence = float(scores[peak])
    if confidence < 0.45 or float(competing.max()) > confidence * .86:
        return None
    return {"offset": round(target_start + peak / RATE - source_start, 4),
            "confidence": round(confidence, 3), "method": "audio correlation"}


def corroborated_alignment(source, target, offset, should_cancel):
    from .media import Cancelled

    first = correlate(source,target,offset)
    usable = min(source["media"]["duration"], target["media"]["duration"] - offset) - max(0, -offset)
    if usable < 120:
        return first
    if should_cancel():
        raise Cancelled()
    second = correlate(source,target,offset,anchor=max(2.0, -offset) + usable * .70)
    if first and second and abs(first["offset"] - second["offset"]) <= .15:
        return {"offset":round((first["offset"] + second["offset"])/2,4),
                "confidence":min(first["confidence"],second["confidence"]),
                "method":"audio correlation at two points"}
    return {"offset":offset,"method":"recording timestamps",
            "note":"A shared audio offset could not be confirmed near both ends"}


def build(data: dict, should_cancel) -> None:
    from .media import Cancelled

    picture = [asset for asset in data["assets"] if asset["kind"] == "video"
               and asset.get("role") in {"clean", "gameplay"}]
    previous = core.read_json(core.project_path(data["id"]) / "Analysis" / "sync.json", {})
    links = {}
    for asset in data["assets"]:
        stamp = asset.get("recording_start_local")
        if not stamp or asset.get("role") == "clean" or asset["kind"] not in {"video", "audio"}:
            continue
        matches = [(target, offset) for target in picture if target["id"] != asset["id"]
                   and (offset := core.recording_offset(asset, target)) is not None]
        clean = [match for match in matches if match[0]["role"] == "clean"]
        matches = clean or matches
        if len(matches) != 1:
            continue
        if should_cancel():
            raise Cancelled()
        target, offset = matches[0]
        key = asset["id"] + ":" + target["id"]
        identity = [asset.get("file_stamp") or asset.get("fingerprint"),
                    target.get("file_stamp") or target.get("fingerprint"), asset.get("role"), 2]
        tracks = [asset.get("sync_audio_track", 0), target.get("sync_audio_track", 0)]
        if key in previous and previous[key].get("timestamp_offset") == offset and (
                all(identity) and previous[key].get("sources") == identity
                and previous[key].get("tracks", [0, 0]) == tracks):
            links[key] = previous[key]
            continue
        refined = None
        # An isolated mic and a clean game track usually contain different signals.
        # A lucky correlation there is weaker than explicit OBS recording timestamps.
        if (asset.get("role") != "microphone" and asset["media"]["audio_streams"]
                and target["media"]["audio_streams"]):
            try:
                refined = corroborated_alignment(asset, target, offset, should_cancel)
            except (OSError, subprocess.TimeoutExpired):
                pass
        links[key] = {**(refined or {"offset": offset, "method": "recording timestamps"}),
                      "timestamp_offset": offset, "sources": identity, "tracks": tracks}
    data["audio_sync"] = links
    core.atomic_json(core.project_path(data["id"]) / "Analysis" / "sync.json", links)
