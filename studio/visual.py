"""Bounded, audio-independent screening of gameplay windows."""
from __future__ import annotations

from collections import Counter
from pathlib import Path
import subprocess

from . import core, media

WIDTH, HEIGHT = 96, 54
VERSION = 2
MAX_ASSETS = 4
MAX_WINDOWS = 12
AWAY_SCENES = {"brb", "be right back", "starting soon", "ending", "stream ending", "intermission"}


def away_ranges(data, asset):
    """Program scene transitions apply to the VOD, where those scenes were visible."""
    start = core.recording_clock(asset.get("recording_start_local"))
    if start is None or asset.get("role") != "vod":
        return []
    duration = asset["media"]["duration"]
    spans = []
    for log in data["assets"]:
        if log["kind"] != "marker":
            continue
        away_since = None
        for event in core.parse_infowriter(Path(log["path"]))["events"]:
            if event["kind"] != "EVENT" or not event.get("stream_start_local"):
                continue
            label = event["label"].casefold()
            scene = label.removeprefix("scene changed to ").strip()
            if label == scene and not label.startswith("stop stream"):
                continue
            clock = core.recording_clock(event["at_local"])
            offset = (clock - start).total_seconds()
            if scene in AWAY_SCENES:
                if away_since is None:
                    away_since = offset
            elif away_since is not None:
                first, last = max(0, away_since), min(duration, offset)
                if first < last:
                    spans.append((first, last))
                away_since = None
    return spans


def away_window(start, end, spans):
    if end <= start:
        return False
    covered = 0
    last_counted = start
    for first, last in sorted(spans):
        left = max(start, first, last_counted)
        right = min(end, last)
        if right > left:
            covered += right - left
            last_counted = right
    return covered >= (end - start) / 2


def frame(path, second):
    result = subprocess.run([
        str(core.FFMPEG), "-nostdin", "-v", "error", "-threads", "1", "-ss", f"{second:.3f}",
        "-i", str(path), "-map", "0:v:0", "-frames:v", "1", "-an", "-sn", "-dn", "-filter_threads", "1",
        "-vf", f"scale={WIDTH}:{HEIGHT}:flags=area,format=gray", "-threads", "1", "-f", "rawvideo", "-",
    ], capture_output=True, timeout=12)
    if result.returncode or len(result.stdout) != WIDTH * HEIGHT:
        return None
    return result.stdout


def region(frame, x1, y1, x2, y2):
    left, right = max(0, x1), min(WIDTH, x2)
    if left >= right:
        return b""
    return b"".join(frame[y * WIDTH + left:y * WIDTH + right] for y in range(max(0, y1), min(HEIGHT, y2)))


def compare_frames(frames):
    body = [region(image, 8, 6, 88, 48) for image in frames]
    state, change = classify(body)
    if state == "persistent transition":
        return state, change, body[1], body[2]
    # A stable corner panel can appear over moving gameplay. This flags the image change
    # without claiming that the panel is a quest, achievement or other semantic event.
    for x1, x2 in ((1, 24), (72, 95)):
        a, b, c, d = (region(image, x1, 1, x2, 7) for image in frames)
        jump = min(distance(x, y) for x in (a, b) for y in (c, d))
        drift = max(distance(a, b), distance(c, d))
        if (jump >= .23 and drift <= .16 and jump >= 2 * drift and jump >= 1.5 * change
                and min(abs(sum(x) - sum(y)) for x in (a, b) for y in (c, d)) >= len(a) * 45):
            return "persistent corner change", jump, b, c
    return state, change, body[1], body[2]


def distance(first, second):
    return sum(abs(a - b) for a, b in zip(first, second)) / (255 * len(first))


def classify(frames):
    left, before, after, right = frames
    stability = max(distance(left, before), distance(after, right))
    change = min(distance(a, b) for a in (left, before) for b in (after, right))
    if max(stability, change) < .025:
        return "static", change
    if change >= .095 and stability < .055 and change >= stability * 2.2:
        return "persistent transition", change
    return "motion without a clear transition", change


def screen(data, candidates, cache_dir, should_cancel, progress=lambda *_: None):
    by_id = {asset["id"]: asset for asset in data["assets"]}
    usable = [asset for asset in by_id.values() if asset["kind"] == "video"
              and asset.get("media", {}).get("duration", 0) >= 14
              and asset.get("role") not in {"vertical", "replay"}]
    priority = {"clean": 0, "gameplay": 1, "clip": 2, "vod": 3}
    assets = sorted(usable, key=lambda asset: priority.get(asset.get("role"), 2))[:MAX_ASSETS]
    counts = Counter()
    spans = {a["id"]: away_ranges(data, a) for a in assets}
    kept = [clip for clip in candidates if clip.get("marker") or
            not away_window(clip["start"], clip["end"], spans.get(clip["asset_id"], []))]
    counts["program away windows skipped"] = len(candidates) - len(kept)
    if not assets:
        return kept, dict(counts)
    budget = MAX_WINDOWS // len(assets)
    signatures = []
    transitions = []
    for n, asset in enumerate(assets):
        length = asset["media"]["duration"]
        old_sparse = [clip for clip in kept if clip["asset_id"] == asset["id"] and clip["confidence"] < .5]
        anchors = [round((clip["start"] + clip["end"]) / 2, 2) for clip in old_sparse]
        if length <= 45:
            anchors = [6, *anchors, round(length - 6, 2)]
        spacing = 5 if length <= 45 else 12
        anchors.extend(round(6 + (length - 12) * (i + .5) / budget, 2) for i in range(budget))
        centers = []
        for anchor in anchors:
            if 6 <= anchor <= length - 6 and all(abs(anchor - old) >= spacing for old in centers):
                centers.append(anchor)
            if len(centers) >= budget:
                break
        source = Path(asset["path"])
        try:
            stat = source.stat()
        except OSError:
            counts["source unavailable"] += 1
            continue
        cache_path = cache_dir / (asset["id"] + ".json")
        identity = [VERSION, stat.st_size, stat.st_mtime_ns, str(core.FFMPEG)]
        cache = core.read_json(cache_path, {})
        stored = cache.get("windows", {}) if cache.get("source") == identity else {}
        updated = False
        for i, center in enumerate(centers):
            if should_cancel():
                raise media.Cancelled()
            progress((n + i / max(1, len(centers))) / len(assets), "Screening sparse gameplay frames")
            if away_window(center - 6, center + 6, spans[asset["id"]]):
                counts["program away windows skipped"] += 1
                continue
            key = f"{center:.2f}"
            sample = stored.get(key)
            if sample is None:
                try:
                    frames = [frame(source, center + delta) for delta in (-5, -2, 2, 5)]
                except (OSError, subprocess.TimeoutExpired):
                    frames = []
                if not frames or any(item is None for item in frames):
                    counts["window unreadable"] += 1
                    continue
                state, strength, before, after = compare_frames(frames)
                sample = [state, strength, before.hex(), after.hex()]
                stored[key] = sample
                updated = True
            else:
                counts["cached windows"] += 1
            state, strength, before, after = sample
            counts[state] += 1
            if state == "static":
                kept = [clip for clip in kept if clip not in old_sparse or
                        abs((clip["start"] + clip["end"]) / 2 - center) > 2]
            if state not in {"persistent transition", "persistent corner change"}:
                continue
            pair = bytes.fromhex(before), bytes.fromhex(after)
            if any(len(pair[0]) == len(old[0]) and
                   max(distance(a, b) for a, b in zip(pair, old)) < .045 for old in signatures):
                counts["repeated transition skipped"] += 1
                continue
            signatures.append(pair)
            start, end = max(0, center - 9), min(length, center + 12)
            if any(clip["asset_id"] == asset["id"] and clip.get("marker") and
                   clip["start"] < end and start < clip["end"] for clip in kept):
                counts["already covered by marker"] += 1
                continue
            transitions.append({
                "id": core.candidate_id(asset, start, end, "visual-transition"),
                "asset_id": asset["id"], "start": round(start, 3), "end": round(end, 3),
                "label": "Visual change to review", "score": round(min(.79, .70 + strength / 4), 3),
                "confidence": .50, "marker": None, "format": "short", "requires_visual_review": True,
                "evidence": [f"{state.capitalize()} in a sparse sample; review the event and add narration if needed."],
            })
        if updated:
            try:
                current = source.stat()
            except OSError:
                counts["source unavailable"] += 1
                continue
            if (current.st_size, current.st_mtime_ns) == tuple(identity[1:3]):
                core.atomic_json(cache_path, {"source": identity, "windows": dict(list(stored.items())[-96:])})
    counts["visual review candidates"] = len(transitions)
    return sorted(kept + transitions, key=lambda clip: (-clip["score"], clip["asset_id"], clip["start"])), dict(counts)
