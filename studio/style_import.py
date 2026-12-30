"""Read-only reference import and bounded source matching for Style DNA."""
from __future__ import annotations

import math
import re
from pathlib import Path

from . import core, style_reference, visual

EVENT = re.compile(r"^\s*\d+\s+(\S+)\s+(\S+)\s+(\S+)\s+(\d\d:\d\d:\d\d[:;]\d\d)\s+"
                   r"(\d\d:\d\d:\d\d[:;]\d\d)\s+(\d\d:\d\d:\d\d[:;]\d\d)\s+"
                   r"(\d\d:\d\d:\d\d[:;]\d\d)\s*$")
MAX_SHOTS = 120
MAX_MATCH_WINDOWS = 450


def timecode(value: str, fps: int) -> float:
    if type(fps) is not int or fps not in {24, 25, 30, 48, 50, 60}:
        raise ValueError("Use a supported integer non-drop timeline frame rate")
    if not re.fullmatch(r"\d\d:\d\d:\d\d:\d\d", value):
        raise ValueError("Only non-drop HH:MM:SS:FF timecode is supported")
    hours, minutes, seconds, frames = map(int, value.split(":"))
    if minutes >= 60 or seconds >= 60 or frames >= fps:
        raise ValueError("Invalid timecode for this timeline frame rate")
    return (hours * 3600 + minutes * 60 + seconds) + frames / fps


def edl_cuts(text: str, fps: int, reels: dict[str, dict], timeline_start: str | None = None) -> list[dict]:
    """Import a non-drop CMX cut-only primary video track and explicit reel timecodes."""
    if "DROP FRAME" in text.upper().replace("NON-DROP FRAME", ""):
        raise ValueError("Drop-frame EDLs require a non-drop export")
    cuts = []
    origin = timecode(timeline_start, fps) if timeline_start else None
    for line in text.splitlines():
        body = line.strip()
        if body.upper().startswith("M2 "):
            raise ValueError("EDLs containing retimed events need a flattened cuts-only mapping")
        if not body or not body[0].isdigit():
            continue
        event = EVENT.fullmatch(line)
        if not event:
            raise ValueError("Unsupported EDL event. Export a cuts-only primary video track.")
        reel, track, transition, src_in, src_out, edit_in, edit_out = event.groups()
        if track.upper() not in {"V", "V1"}:
            if track.upper().startswith("A"):
                continue
            raise ValueError("Import just the primary video track")
        if transition.upper() != "C" or reel not in reels:
            raise ValueError("Each primary video event needs a mapped reel and a straight cut")
        source = reels[reel]
        source_origin = timecode(source.get("start", "00:00:00:00"), fps)
        left, right = timecode(edit_in, fps), timecode(edit_out, fps)
        if origin is None:
            origin = left
        first, last = timecode(src_in, fps) - source_origin, timecode(src_out, fps) - source_origin
        if abs((last - first) - (right - left)) > 0.51 / fps:
            raise ValueError("A video event has different source and edit durations")
        cuts.append({"source":reel,"source_start":round(first,6),"source_end":round(last,6),
                     "cut_start":round(left-origin,6),"cut_end":round(right-origin,6)})
        if len(cuts) > MAX_SHOTS:
            raise ValueError(f"Split references into at most {MAX_SHOTS} cuts per import")
    if not cuts:
        raise ValueError("No compatible primary video cuts found")
    return cuts


def export_edl(plan: dict, fps: int) -> tuple[str, dict]:
    """Export primary picture cuts and a separate local relinking manifest."""
    timecode("00:00:00:00", fps)
    segments = plan["segments"]
    if not 1 <= len(segments) <= MAX_SHOTS:
        raise ValueError(f"Export between 1 and {MAX_SHOTS} cuts per timeline")

    def stamp(frames):
        seconds, frame = divmod(frames, fps)
        minutes, second = divmod(seconds, 60)
        hour, minute = divmod(minutes, 60)
        if not 0 <= hour < 24:
            raise ValueError("EDL source and edit timecodes must fit within one day")
        return f"{hour:02}:{minute:02}:{second:02}:{frame:02}"

    rows = ["TITLE: STUDIO REVIEW", "FCM: NON-DROP FRAME", ""]
    reels, aliases = {}, {}
    origin = 3600 * fps
    cursor = 0
    for number, shot in enumerate(segments, 1):
        asset_id = shot["asset_id"]
        if asset_id not in aliases:
            reel = f"R{len(aliases)+1:05}"
            aliases[asset_id] = reel
            reels[reel] = {"asset_id": asset_id, "start": "00:00:00:00", "track": "primary-picture"}
        reel = aliases[asset_id]
        left = round(shot["start"] * fps)
        count = round((shot["timeline_start"] + shot["end"] - shot["start"]) * fps) - cursor
        if count <= 0 or left < 0 or abs(shot["timeline_start"] * fps - cursor) > .51:
            raise ValueError("Export requires positive-duration, consecutive straight cuts")
        source_range = f"{stamp(left)} {stamp(left + count)}"
        edit_range = f"{stamp(origin + cursor)} {stamp(origin + cursor + count)}"
        rows.append(f"{number:03}  {reel:<8} V     C        {source_range} {edit_range}")
        cursor += count
    return "\n".join(rows) + "\n", {"fps": fps, "timeline_start": stamp(origin), "duration_frames": cursor, "reels": reels}


def match_edits(reference: Path, sources: dict[str, Path], cuts: list[dict], windows: list[dict],
                *, sample=visual.frame, step: float = 1.0) -> dict:
    """Locate unchanged picture sequences in supplied original ranges. Leave ambiguous cuts unresolved."""
    if not math.isfinite(step) or not .25 <= step <= 4 or len(cuts)>MAX_SHOTS:
        raise ValueError("Use a search stride from 0.25 to 4 seconds and up to 120 cuts")
    total = 0
    for window in windows:
        left, right = window["start"], window["end"]
        if not all(math.isfinite(value) for value in (left, right)) or not 0 <= left < right:
            raise ValueError("Each source search range must have finite ascending times")
        total += math.ceil((right-left)/step)
    if total * len(cuts) > MAX_MATCH_WINDOWS:
        raise ValueError("Narrow the original search windows, reduce the worked cuts, or use a larger stride")
    frames = {}

    def snapshot(path, second):
        key = path, round(second, 3)
        if key not in frames:
            frames[key] = sample(*key)
        return frames[key]

    def comparable(a, b):
        if not a or not b:
            return 1.0
        return visual.distance(a, b)

    matched, unresolved = [], []
    for cut in cuts:
        start, end = cut["cut_start"], cut["cut_end"]
        if not all(math.isfinite(value) for value in (start, end)) or not 0 <= start < end:
            raise ValueError("Invalid reference cut range")
        duration = end-start
        offsets = (duration*.22, duration*.52, duration*.79)
        look = [snapshot(reference,start+delta) for delta in offsets]
        if not all(look) or max(comparable(look[0], item) for item in look[1:]) < .025:
            unresolved.append({**cut,"reason":"Insufficient distinct reference frames"})
            continue
        scores = []
        for window in windows:
            name = window["source"]
            source = sources[name]
            left, last = window["start"], window["end"]-duration
            for index in range(max(0, math.floor((last-left)/step)+1)):
                at = round(left+index*step,3)
                first = comparable(look[0],snapshot(source, at+offsets[0]))
                if first > .042:
                    continue
                worst = max(first, *(comparable(target,snapshot(source,at+delta))
                                     for target,delta in zip(look[1:],offsets[1:])))
                if worst <= .042:
                    scores.append((worst,name,at))
        scores.sort()
        if not scores or any(error-scores[0][0] < .021 for error,_name,_at in scores[1:]):
            unresolved.append({**cut,"reason":"No unique three-frame match"})
            continue
        error, name, at = scores[0]
        matched.append({**cut,"source":name,"source_start":at,"source_end":round(at+duration,3),
                        "visual_distance":round(error,4)})
    return {"matched":matched,"unresolved":unresolved,"search_positions_per_cut":total,
            "automatic_matches_require_confirmation":True}


def compare_metrics(reference, studio):
    def measured(profile, key):
        value = profile.get(key)
        return value if type(value) in (int, float) and math.isfinite(value) else None

    keys = ("mapped_fraction", "median_shot_seconds", "median_speed_ratio", "unmapped_seconds")
    result = {}
    for key in keys:
        baseline, observed = measured(reference, key), measured(studio, key)
        difference = round(observed-baseline, 4) if baseline is not None and observed is not None else None
        result[key] = {"reference": baseline, "studio": observed, "difference": difference}
    coverage = result["mapped_fraction"]
    difference = coverage["difference"]
    coverage["difference_percentage_points"] = round(difference*100, 2) if difference is not None else None
    return result


def save_profile(editor: str, metrics: dict, preferences: dict, *, confirmed: bool) -> dict:
    editor = editor.strip()
    if not editor:
        raise ValueError("Enter an editor name")
    if not confirmed:
        raise ValueError("Confirm the editor and source mappings before saving learned metrics")
    path = profile_path(editor)
    previous = core.read_json(path, {})
    if previous and previous["editor"] != editor:
        raise ValueError("Choose an editor name that has a distinct file identifier")
    profile = {"schema_version":1,"editor":editor,"confirmed":True,"measured":metrics,
               "preferences":preferences,"updated_at":core.now()}
    profile["timing_reference_clips"] = metrics.get("clip_count",0)
    profile["timing_reference_coverage"] = metrics.get("mapped_fraction")
    core.atomic_json(path, profile)
    return profile


def profile_path(editor: str) -> Path:
    identifier = re.sub(r"[^a-z0-9]+", "-", editor.casefold()).strip("-")[:70]
    if not identifier:
        raise ValueError("Use an editor name with letters or digits")
    return core.DATA / "StyleDNA" / (identifier + ".json")


def combine_profiles(editors: list[str], *, approved: bool) -> dict:
    if not approved or len({name.casefold() for name in editors}) < 2:
        raise ValueError("Approve a combination of at least two distinct confirmed editor profiles")
    if len(set(name.casefold() for name in editors)) != len(editors):
        raise ValueError("List each editor only once")
    profiles = [core.read_json(profile_path(name),{}) for name in editors]
    if any(not profile.get("confirmed") or profile.get("editor") != name for name,profile in zip(editors,profiles)):
        raise ValueError("Only exact, confirmed editor profiles may be combined")
    weights = [max(1,profile["measured"]["clip_count"]) for profile in profiles]
    metrics = {"clip_count":sum(weights)}
    for key in ("mapped_fraction","median_shot_seconds","median_speed_ratio"):
        metrics[key] = round(sum(profile["measured"][key]*weight for profile,weight in zip(profiles,weights))/sum(weights),4)
    shot_lengths = [profile["measured"]["median_shot_seconds"] for profile in profiles]
    metrics["editor_shot_seconds_spread"] = round(max(shot_lengths)-min(shot_lengths),3)
    metrics["editor_shot_seconds_min"] = min(shot_lengths)
    metrics["editor_shot_seconds_max"] = max(shot_lengths)
    shared_preferences = {key:value for key,value in profiles[0]["preferences"].items()
                          if all(key in p["preferences"] and p["preferences"][key]==value for p in profiles[1:])}
    return {"editors":editors,"approved":True,"measured":metrics,"shared_preferences":shared_preferences}


def approved_preferences(editor: str) -> dict:
    profile = core.read_json(profile_path(editor),{})
    if not profile.get("confirmed") or profile.get("editor") != editor:
        raise ValueError("The requested Style DNA profile needs explicit confirmation")
    keys = {"pacing","narration_style","humor"}
    preferences = profile.get("preferences")
    return {key:value.strip()[:200] for key,value in preferences.items()
            if key in keys and isinstance(value,str) and value.strip()} if isinstance(preferences,dict) else {}


def approved_shot_seconds(editor: str) -> float | None:
    approved_preferences(editor)
    profile=core.read_json(profile_path(editor),{})
    measured=profile.get("measured")
    if not isinstance(measured,dict):
        return None
    seconds=measured.get("median_shot_seconds")
    count=measured.get("clip_count")
    coverage=measured.get("mapped_fraction")
    if (type(seconds) not in (int,float) or not math.isfinite(seconds) or seconds<=0
            or type(count) is not int or count<3 or type(coverage) not in (int,float) or not .60<=coverage<=1):
        return None
    return round(max(8,min(35,seconds)),2)


def reference_metrics(reference: Path, sources: dict[str, Path], cuts: list[dict]) -> dict:
    return style_reference.summarize(core.probe(reference)["duration"],
                                     {name:core.probe(source)["duration"] for name,source in sources.items()},cuts)
