from __future__ import annotations

import os
import re
import uuid
import shutil
from pathlib import Path

from . import core, jobs, media


def preserve_file(source: Path, target: Path) -> None:
    if source.suffix.lower() == ".mp4":
        try:
            os.link(source, target)
            return
        except OSError:
            pass
    shutil.copy2(source, target)


def _backup(project_id: str, files: list[Path]) -> Path:
    root = core.project_path(project_id)
    dest = root / "Revisions" / (core.now().replace(":", "-") + "-" + uuid.uuid4().hex[:6])
    dest.mkdir(parents=True, exist_ok=True)
    for source in files:
        if source.exists():
            shutil.copy2(source, dest / source.name)
    return dest


def _remember(project_id: str, instruction: str, action: str) -> None:
    path = core.DATA / "creator_preferences.json"
    prefs = core.read_json(path, {})
    prefs.setdefault("rejected_edits", []).append({
        "project_id": project_id, "at": core.now(),
        "instruction": instruction[:400], "revision_action": action})
    core.atomic_json(path, prefs)
    project = core.project(project_id)
    project.setdefault("applied_revision_decisions", []).append(action)
    core.save_project(project)


def apply(project_id: str, instruction: str, segment_index: int | None = None) -> dict:
    instruction = instruction.strip()
    if not instruction:
        raise ValueError("Describe the change you want")
    if any(j["state"] in {"queued", "running", "waiting_for_resources", "pausing", "cancelling"}
           for j in jobs.list_jobs(project_id)):
        raise ValueError("Wait for the current production job to finish")
    data = core.project(project_id)
    root = core.project_path(project_id)
    plan_path = root / "Analysis" / "plan.json"
    plan = core.read_json(plan_path)
    if not plan or not plan.get("segments"):
        raise ValueError("Produce a first cut before requesting revisions")
    normalized = instruction.lower()
    if normalized in {"undo", "undo last revision"}:
        return undo(data)
    if normalized.startswith("restore version "):
        return undo(data, instruction[len("restore version "):].strip())
    caption_edit = re.search(r'captions?.*?replace\s+"([^"]+)"\s+with\s+"([^"]*)"', instruction, re.I)
    if caption_edit:
        return correct_captions(data, *caption_edit.groups())
    if "music" in normalized:
        if not data.get("music_credit"):
            raise ValueError("This episode has no approved background music")
        backup = snapshot(data)
        data["music_gain"] = max(0.01, float(data.get("music_gain", 0.12)) * 0.65)
        data["status"] = "awaiting_voiceover"
        core.save_project(data)
        _remember(project_id, instruction, "reduced music volume")
        return {"action": "reduced music volume", "backup": str(backup),
                "job": jobs.create(project_id, "music")}
    if any(word in normalized for word in ("remove", "replace")) and (
            segment_index is not None or re.search(r"(?:clip|section)\s+\d+", normalized)):
        match = re.search(r"(?:clip|section)\s+(\d+)", normalized)
        index = segment_index if segment_index is not None else int(match.group(1)) - 1
        return change_clip(data, plan, index, "replace" in normalized)

    if "thumbnail" in normalized and any(w in normalized for w in ("clutter", "simpl", "less text", "better")):
        backup = snapshot(data)
        if "better" in normalized:
            data["thumbnail_frame_fraction"] = 0.3 if data.get("thumbnail_frame_fraction", 0.5) >= 0.5 else 0.7
        data["thumbnail_max_words"] = 2
        data["thumbnails"] = media.make_thumbnails(data, plan)
        if data.get("status") == "approved_locally":
            data["status"] = "ready_for_review"
            data.pop("approved_at", None)
        core.save_project(data)
        _remember(project_id, instruction, "simplified thumbnail text")
        return {"action": "simplified thumbnail text", "backup": str(backup),
                "job": None, "project": data}
    if "add" in normalized and any(word in normalized for word in ("build", "progress", "automation")):
        return add_progress(data, plan)
    shorter_intro = "intro" in normalized and any(w in normalized for w in ("short", "trim", "quick"))
    faster = "pacing" in normalized and any(w in normalized for w in ("fast", "quick", "tight"))
    if not shorter_intro and not faster:
        raise ValueError("Try a shorter intro, faster pacing, replace or remove a numbered clip, more building progress, a better thumbnail, lower music, a caption correction, or undo.")
    if not data.get("voice_blocks") or any(media.voice_file(data, b) is None
                                           for b in data["voice_blocks"]):
        raise ValueError("Record all voiceovers before changing the finished edit")
    segments = plan["segments"][:1] if shorter_intro else plan["segments"]
    changes = []
    settings = core.settings()
    source_audio = bool(settings.get("use_source_audio") and
                        settings.get("source_audio_rights_confirmed"))
    for segment in segments:
        old = float(segment["end"]) - float(segment["start"])
        block = data["voice_blocks"][plan["segments"].index(segment)]
        recording = media.voice_file(data, block)
        assert recording is not None
        narration_seconds = core.probe(recording)["duration"]
        new = max(3.0, narration_seconds + 0.4,
                  old * (0.72 if shorter_intro else 0.86))
        sparse = any("Sparse sample" in str(item) for item in segment.get("evidence", []))
        old_effective = min(old, narration_seconds + 1.8) if sparse and not source_audio else old
        new_effective = min(new, narration_seconds + 1.8) if sparse and not source_audio else new
        saved = old_effective - new_effective
        if saved < 0.15:
            continue
        segment["end"] = round(segment["start"] + new, 3)
        changes.append(round(saved, 3))
    if not changes or sum(changes) < 1.0:
        raise ValueError("The edit is already close to the narration length. Rerecord a shorter voiceover to shorten it further without freezing frames")
    backup = snapshot(data)
    reset_edit(data, plan)
    _remember(project_id, instruction, "shortened intro" if shorter_intro else "tightened pacing")
    job = jobs.create(project_id, "continue")
    return {"action": "shortened intro" if shorter_intro else "tightened pacing",
            "seconds_removed_from_footage": round(sum(changes), 2),
            "backup": str(backup), "job": job}


def snapshot(data: dict) -> Path:
    root = core.project_path(data["id"])
    dest = _backup(data["id"], [root / "project.json"])
    files = [root / "Analysis" / "plan.json", root / "QA" / "report.json"]
    for name in ("Final", "Shorts", "Rough", "Thumbnails", "Publishing"):
        files.extend(path for path in (root / name).rglob("*") if path.is_file()
                     and "Captions" not in path.parts and "Subtitles" not in path.parts
                     and ".partial" not in path.name and path.suffix != ".log")
    for source in files:
        if source.exists():
            target = dest / source.relative_to(root)
            target.parent.mkdir(parents=True, exist_ok=True)
            preserve_file(source, target)
    return dest


def reset_edit(data: dict, plan: dict) -> None:
    root = core.project_path(data["id"])
    for folder in ("Final", "Rough"):
        for path in (root / folder).rglob("*"):
            if path.is_file() and path.suffix in {".mp4", ".srt", ".vtt"}:
                path.unlink()
    cursor = 0.0
    for segment in plan["segments"]:
        segment["timeline_start"] = round(cursor, 3)
        cursor += segment["end"] - segment["start"]
    plan["duration"] = round(cursor, 3)
    core.atomic_json(root / "Analysis" / "plan.json", plan)
    for key in ("qa_report", "final_video", "rough_preview", "subtitle_file",
                "subtitle_status", "approved_at", "music_free_video", "music_credit"):
        data.pop(key, None)
    data["status"] = "awaiting_voiceover"
    core.save_project(data)


def change_clip(data: dict, plan: dict, index: int, replace: bool) -> dict:
    segments = plan["segments"]
    if not 0 <= index < len(segments):
        raise ValueError("Choose a numbered clip from the Episodes view")
    if not replace and len(segments) <= 1:
        raise ValueError("The episode must keep at least one clip")
    root = core.project_path(data["id"])
    blocks = [block for block in data["voice_blocks"] if "segment_index" in block]
    extras = [block for block in data["voice_blocks"] if "segment_index" not in block]
    if replace:
        used = {item["candidate_id"] for item in segments}
        found = core.read_json(root / "Analysis" / "candidates.json", [])
        original = segments[index]
        alternatives = [clip for clip in found if clip["id"] not in used and clip["confidence"] >= .55
                        and clip["asset_id"] == original["asset_id"]
                        and abs(clip["start"] - original["start"]) <= 180
                        and all(segment["asset_id"] != clip["asset_id"] or segment["end"] <= clip["start"]
                                or clip["end"] <= segment["start"] for segment in segments)]
        if not alternatives:
            raise ValueError("No distinct, evidence-backed replacement near this clip")
        replacement = core.create_plan(data, [max(alternatives, key=lambda clip: clip["score"])])["segments"][0]
    backup = snapshot(data)
    if replace:
        segments[index] = replacement
        new_block = core.voice_blocks({"segments": [replacement]}, {})[0]
        new_block["id"] = "vo-" + uuid.uuid4().hex[:10]
        blocks[index] = new_block
    else:
        segments.pop(index)
        blocks.pop(index)
    for number, block in enumerate(blocks):
        block["segment_index"] = number
    data["voice_blocks"] = blocks + extras
    data["selected_candidates"] = [item["candidate_id"] for item in segments]
    reset_edit(data, plan)
    action = "replaced clip" if replace else "removed section"
    _remember(data["id"], action, action)
    return {"action": action, "backup": str(backup),
            "job": None if replace else jobs.create(data["id"], "continue")}


def versions(project_id: str) -> list[str]:
    root = core.project_path(project_id) / "Revisions"
    entries = sorted(root.glob("*/Analysis/plan.json"),
                     key=lambda path: path.stat().st_mtime, reverse=True)
    return [path.parent.parent.name for path in entries]


def undo(data: dict, version: str | None = None) -> dict:
    root = core.project_path(data["id"])
    available = versions(data["id"])
    if not available:
        raise ValueError("No revision is available to undo")
    if version and version not in available:
        raise ValueError("That saved edit version was not found")
    source = root / "Revisions" / (version or available[0])
    redo = snapshot(data)
    for path in source.rglob("*"):
        if path.is_file() and path != source / "project.json":
            target = root / path.relative_to(source)
            target.parent.mkdir(parents=True, exist_ok=True)
            temp = target.with_name(target.name + ".restore-" + uuid.uuid4().hex)
            try:
                preserve_file(path, temp)
                os.replace(temp, target)
            finally:
                temp.unlink(missing_ok=True)
    core.save_project(core.read_json(source / "project.json"))
    return {"action": "restored previous revision", "backup": str(redo), "job": None}



def correct_captions(data: dict, old: str, new: str) -> dict:
    root = core.project_path(data["id"])
    files = list((root / "Final").glob("episode.?tt")) + list((root / "Final").glob("episode.srt"))
    files.extend((root / "Shorts").glob("short-*.srt"))
    files.extend((root / "Shorts").glob("short-*.vtt"))
    updates = {}
    for path in files:
        original = path.read_text(encoding="utf-8")
        updated = "\n".join(line.replace(old, new)
                            if line.strip() and "-->" not in line and not line.isdecimal()
                            and line not in {"WEBVTT"} else line for line in original.split("\n"))
        if updated != original:
            updates[path] = updated
    if not updates:
        raise ValueError("That exact wording was not found in the exported captions")
    backup = snapshot(data)
    for path, text in updates.items():
        path.write_text(text, encoding="utf-8")
    if data.get("status") == "approved_locally":
        data["status"] = "ready_for_review"
        data.pop("approved_at", None)
    data.setdefault("caption_edits", {})[old] = new
    core.save_project(data)
    _remember(data["id"], f"Caption correction: {old} → {new}", "corrected captions")
    job = None
    if any(path.parent.name == "Shorts" for path in updates) and any(
            item.get("subtitle_file") for item in data.get("shorts", [])):
        data["status"] = "awaiting_voiceover"
        core.save_project(data)
        job = jobs.create(data["id"], "captions")
    return {"action": "corrected captions", "backup": str(backup), "job": job}



def add_progress(data: dict, plan: dict) -> dict:
    root = core.project_path(data["id"])
    candidates = core.read_json(root / "Analysis" / "candidates.json", [])
    segments = plan["segments"]
    chosen = {segment["candidate_id"] for segment in segments}
    options = [clip for clip in candidates if clip["id"] not in chosen and clip["confidence"] >= .55
               and any(term in clip["label"].lower()
                       for term in ("progress", "build", "factory", "automation", "showcase"))
               and all(segment["asset_id"] != clip["asset_id"] or segment["end"] <= clip["start"]
                       or clip["end"] <= segment["start"] for segment in segments)]
    if not options:
        raise ValueError("No unused, non-overlapping building progress candidate was found")
    new_segment = core.create_plan(data, [max(options, key=lambda item: item["score"])])["segments"][0]
    backup = snapshot(data)
    blocks = [block for block in data["voice_blocks"] if "segment_index" in block]
    extra = [block for block in data["voice_blocks"] if "segment_index" not in block]
    new_block = core.voice_blocks({"segments": [new_segment]}, {})[0]
    new_block["id"] = "vo-" + uuid.uuid4().hex[:10]
    pairs = list(zip(segments, blocks)) + [(new_segment, new_block)]
    pairs.sort(key=lambda pair: (pair[0]["source_path"], pair[0]["start"]))
    plan["segments"] = [segment for segment, _ in pairs]
    data["voice_blocks"] = [dict(block, segment_index=index)
                             for index, (_, block) in enumerate(pairs)] + extra
    data["selected_candidates"] = [item["candidate_id"] for item in plan["segments"]]
    reset_edit(data, plan)
    _remember(data["id"], "Add more building progress", "added building progress")
    return {"action": "Added building progress. Record the new voiceover block.", "backup": str(backup), "job": None}
