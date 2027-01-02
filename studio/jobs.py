from __future__ import annotations

import json
import sqlite3
import statistics
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from . import core, media, publishing, resources, transcribe, local_ai, music, sync, visual

_running: dict[str, dict] = {}
_guard = threading.RLock()
_production_slot = threading.Lock()


@contextmanager
def _connect():
    db = sqlite3.connect(core.DB, timeout=30)
    db.row_factory = sqlite3.Row
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def get(job_id: str) -> dict:
    with _connect() as db:
        row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    if not row:
        raise FileNotFoundError("Job not found")
    job = dict(row)
    with _connect() as db:
        payload_row = db.execute("SELECT data FROM job_payloads WHERE id=?", (job_id,)).fetchone()
        stage_rows = db.execute("SELECT * FROM job_stage_runs WHERE job_id=? ORDER BY started_at,id",
                                (job_id,)).fetchall()
        timing_rows = db.execute("SELECT stage,started_at,finished_at FROM job_stage_runs "
                                 "WHERE state='complete' ORDER BY finished_at DESC LIMIT 1200").fetchall()
    job["stage_history"] = [_stage_public(dict(item)) for item in stage_rows]
    payload = json.loads(payload_row["data"]) if payload_row else {}
    sequence = _stage_sequence(job["kind"], payload)
    job["estimated_remaining_seconds"], job["estimate_note"] = _estimate_remaining(
        job, sequence, job["stage_history"], [dict(item) for item in timing_rows])
    return job


def list_jobs(project_id: str | None = None) -> list[dict]:
    with _connect() as db:
        if project_id:
            rows = db.execute("SELECT * FROM jobs WHERE project_id=? ORDER BY created_at DESC",
                              (project_id,)).fetchall()
        else:
            rows = db.execute("SELECT * FROM jobs ORDER BY created_at DESC LIMIT 60").fetchall()
    return [dict(row) for row in rows]


def _update(job_id: str, **fields) -> None:
    fields["updated_at"] = core.now()
    keys = list(fields)
    sql = "UPDATE jobs SET " + ", ".join(k + "=?" for k in keys) + " WHERE id=?"
    with _connect() as db:
        db.execute(sql, [fields[k] for k in keys] + [job_id])
        db.commit()


TASKS = {"import", "music_import", "script", "draft_preview", "draft_export", "source_proxy", "style_reference"}
ACTIVE = {"running", "queued", "waiting_for_resources", "pausing", "cancelling"}
PRODUCTION_MODES = {"automatic", "collaborative", "manual_assist"}
SELECTABLE_STAGES = {"transcribe", "analyze", "plan", "rough", "thumbnails", "publishing",
                     "final", "music", "shorts", "subtitles", "burn_captions", "qa"}


def _stage_sequence(kind: str, payload: dict) -> list[str]:
    if kind == "produce":
        workflow = payload.get("workflow_mode", "collaborative")
        if workflow == "automatic":
            return ["transcribe", "analyze", "plan", "rough", "thumbnails",
                    "final", "shorts", "subtitles", "qa", "publishing"]
        if workflow == "manual_assist":
            return ["transcribe", "analyze", "plan"]
        return ["transcribe", "analyze", "plan", "rough", "thumbnails", "publishing"]
    if kind == "continue":
        return ["final", "shorts", "subtitles", "qa", "publishing"]
    if kind == "music":
        return ["music", "qa", "publishing"]
    if kind == "captions":
        return ["burn_captions", "qa", "publishing"]
    if kind == "stage":
        return [payload["stage"]]
    return []


def stage_prerequisite(project_id: str, stage: str) -> None:
    if stage not in SELECTABLE_STAGES:
        raise ValueError("Choose a supported production stage")
    data = core.project(project_id)
    root = core.project_path(project_id)
    videos = [item for item in data.get("assets", []) if item.get("kind") == "video"]
    plan_path = root / "Analysis" / "plan.json"
    candidates_path = root / "Analysis" / "candidates.json"
    if stage in {"analyze"} and not videos:
        raise ValueError("Import a video before analyzing footage")
    if stage == "plan" and not candidates_path.is_file():
        raise ValueError("Run footage analysis before generating the story plan")
    if stage in {"rough", "thumbnails", "final", "shorts", "publishing"} and not plan_path.is_file():
        raise ValueError("Generate an episode plan before running this stage")
    if stage == "music" and not (data.get("final_video") or data.get("rough_preview")):
        raise ValueError("Create an episode preview before mixing music")
    if stage == "subtitles" and not (data.get("final_video") or data.get("shorts")):
        raise ValueError("Render an episode or Shorts before creating captions")
    if stage == "burn_captions" and not any(item.get("subtitle_file") for item in data.get("shorts", [])):
        raise ValueError("Generate Shorts captions before burning them into video")
    if stage == "qa" and not (data.get("final_video") or data.get("shorts")):
        raise ValueError("Render an episode or Shorts before running export checks")


def _stage_public(row: dict) -> dict:
    started, finished = row.get("started_at"), row.get("finished_at")
    duration = None
    if started:
        try:
            end = datetime.fromisoformat(finished) if finished else datetime.now().astimezone()
            duration = max(0.0, (end - datetime.fromisoformat(started)).total_seconds())
        except (ValueError, TypeError):
            pass
    return {key: row.get(key) for key in ("id", "stage", "attempt", "state", "started_at",
            "updated_at", "finished_at", "progress", "message", "error")} | {"duration_seconds": duration}


def _estimate_remaining(job: dict, sequence: list[str], history: list[dict], timings: list[dict]):
    if job["state"] == "complete":
        return 0, "All stages completed"
    if job["state"] == "needs_evidence":
        return None, "Production is waiting for footage evidence review"
    checkpoint = max(0, min(int(job.get("checkpoint", 0)), len(sequence)))
    current = job.get("stage")
    active_run = next((row for row in reversed(history) if row["state"] == "running"), None)
    if (current in sequence and job["state"] in ACTIVE and active_run
            and active_run["stage"] == current and checkpoint <= sequence.index(current)):
        checkpoint = sequence.index(current)
    remaining = sequence[checkpoint:]
    if not remaining:
        return None, "No remaining stage estimate"
    durations: dict[str, list[float]] = {}
    for row in timings:
        try:
            seconds = (datetime.fromisoformat(row["finished_at"]) -
                       datetime.fromisoformat(row["started_at"])).total_seconds()
        except (ValueError, TypeError):
            continue
        if 0 < seconds < 86_400:
            durations.setdefault(row["stage"], []).append(seconds)
    estimates = {name: statistics.median(samples[:40]) for name, samples in durations.items()}
    estimate = 0.0
    unknown = []
    latest = next((row for row in reversed(history) if row["state"] == "running"), None)
    if latest and latest["stage"] == remaining[0] and latest.get("progress", 0) >= .05:
        elapsed = latest.get("duration_seconds") or 0
        estimate += elapsed * (1 - latest["progress"]) / latest["progress"]
    elif remaining[0] in estimates:
        estimate += estimates[remaining[0]]
    else:
        unknown.append(remaining[0])
    for name in remaining[1:]:
        if name in estimates:
            estimate += estimates[name]
        else:
            unknown.append(name)
    if unknown:
        return None, "Estimate needs previous timings for: " + ", ".join(unknown[:4])
    return round(estimate), "Based on measured stage durations"


def _stage_run_start(job_id: str, stage: str, attempt: int) -> str:
    run_id = uuid.uuid4().hex
    stamp = datetime.now().astimezone().isoformat(timespec="microseconds")
    with _connect() as db:
        db.execute("INSERT INTO job_stage_runs VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                   (run_id, job_id, stage, attempt, "running", stamp, stamp, None,
                    0.0, "Starting stage", None))
    return run_id


def _stage_run_update(run_id: str, **fields) -> None:
    fields["updated_at"] = core.now()
    if fields.get("finished_at"):
        fields["finished_at"] = datetime.now().astimezone().isoformat(timespec="microseconds")
    keys = list(fields)
    with _connect() as db:
        db.execute("UPDATE job_stage_runs SET " + ", ".join(key + "=?" for key in keys) +
                   " WHERE id=?", [fields[key] for key in keys] + [run_id])


def create(project_id: str, kind: str, payload: dict | None = None) -> dict:
    if kind not in {"produce", "continue", "music", "captions", "stage"} | TASKS:
        raise ValueError("Invalid job kind")
    if project_id not in {"music_library", "script_studio"}:
        core.project_path(project_id)
    if kind == "produce":
        payload = dict(payload or {})
        workflow = payload.get("workflow_mode", "collaborative")
        if workflow not in PRODUCTION_MODES:
            raise ValueError("Choose automatic, collaborative, or manual AI assistance")
        payload["workflow_mode"] = workflow
    if kind == "stage":
        payload = dict(payload or {})
        stage_prerequisite(project_id, payload.get("stage", ""))
    with _guard:
        active = [j for j in list_jobs(project_id) if j["state"] in ACTIVE]
        if active:
            raise ValueError("A production job is already active for this project")
        job_id = uuid.uuid4().hex[:12]
        stamp = core.now()
        with _connect() as db:
            db.execute("INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                       (job_id, project_id, kind, "queued", "waiting", 0.0,
                        "Queued", 0, None, stamp, stamp))
            if payload is not None:
                db.execute("INSERT INTO job_payloads VALUES(?,?)", (job_id, json.dumps(payload)))
            db.commit()
        _launch(job_id)
    return get(job_id)


def _launch(job_id: str) -> None:
    cancel = threading.Event()
    pause = threading.Event()
    target = _task_worker if get(job_id)["kind"] in TASKS else _worker
    thread = threading.Thread(target=target, args=(job_id, cancel, pause),
                              daemon=True, name="studio-" + job_id)
    _running[job_id] = {"cancel": cancel, "pause": pause, "thread": thread}
    thread.start()


def pause(job_id: str) -> dict:
    with _guard:
        if job_id in _running:
            _running[job_id]["pause"].set()
            _update(job_id, state="pausing", message="Pausing after the current operation")
        else:
            _update(job_id, state="paused", message="Paused")
    return get(job_id)


def cancel(job_id: str) -> dict:
    with _guard:
        if job_id in _running:
            _running[job_id]["cancel"].set()
            _update(job_id, state="cancelling", message="Stopping safely")
        else:
            _update(job_id, state="cancelled", message="Cancelled")
    return get(job_id)


def resume(job_id: str) -> dict:
    with _guard:
        state = get(job_id)["state"]
        if state not in {"paused", "failed", "cancelled"}:
            raise ValueError("Only paused, failed, or cancelled jobs can resume")
        if job_id in _running:
            raise ValueError("Job is still winding down")
        if any(item["state"] in ACTIVE for item in list_jobs(get(job_id)["project_id"])):
            raise ValueError("Another operation is active for this project")
        _update(job_id, state="queued", error=None, message="Resuming")
        _launch(job_id)
    return get(job_id)


def resume_interrupted() -> None:
    with _connect() as db:
        rows = db.execute("SELECT id, project_id FROM jobs WHERE state='paused' "
                          "AND message='Paused after application restart' ORDER BY created_at").fetchall()
    seen = set()
    for row in rows:
        if row["project_id"] not in seen:
            resume(row["id"])
            seen.add(row["project_id"])


def remove(job_id: str) -> None:
    with _guard, _connect() as db:
        if job_id in _running or get(job_id)["state"] not in {"failed", "cancelled"}:
            raise ValueError("Only stopped, failed or cancelled jobs can be removed")
        db.execute("DELETE FROM job_payloads WHERE id=?", (job_id,))
        db.execute("DELETE FROM job_stage_runs WHERE job_id=?", (job_id,))
        db.execute("DELETE FROM jobs WHERE id=?", (job_id,))


def _task_worker(job_id, cancel, pause):
    job = get(job_id)
    def progress(value, message):
        if cancel.is_set():
            raise media.Cancelled()
        if pause.is_set():
            raise InterruptedError()
        _update(job_id, progress=value, message=message)
    def stopped():
        return cancel.is_set() or pause.is_set()
    try:
        with _connect() as db:
            row = db.execute("SELECT data FROM job_payloads WHERE id=?", (job_id,)).fetchone()
        payload = json.loads(row["data"])
        action = job["kind"]
        _update(job_id, state="running", stage=action)
        if action == "import":
            initial = len(core.project(job["project_id"])["assets"])
            result = core.add_paths(job["project_id"], payload["paths"], payload.get("starts"),
                                    progress=progress, should_cancel=stopped)
            message = f"Imported {len(result['assets'])-initial} file reference(s)"
        elif action == "music_import":
            message = music.import_tracks(payload, progress)
        elif action in {"draft_preview","draft_export","source_proxy","style_reference"}:
            from . import workspace_render
            while not _production_slot.acquire(timeout=.25):
                progress(0, "Waiting for production slot")
            try:
                if action=="style_reference":
                    from . import style_learning
                    message = style_learning.run_reference(job["project_id"],payload,progress,stopped)
                else:
                    message = workspace_render.execute(job,payload,progress,stopped)
            finally:
                _production_slot.release()
        else:
            from . import scripts
            while not _production_slot.acquire(timeout=.25):
                progress(0, "Waiting for local inference")
            try:
                progress(.15, "Generating script with local Ollama")
                scripts.generate(payload, stopped)
                message = "Script generated and saved"
            finally:
                _production_slot.release()
        _update(job_id, state="complete", stage="complete", progress=1, message=message)
    except (media.Cancelled, InterruptedError):
        _update(job_id, state="paused" if pause.is_set() else "cancelled", message="Operation stopped")
    except Exception as exc:
        _update(job_id, state="failed", message=str(exc)[:250], error=str(exc))
    finally:
        with _guard:
            _running.pop(job_id, None)


def _worker(job_id: str, cancel: threading.Event, pause: threading.Event) -> None:
    job = get(job_id)
    project_id = job["project_id"]
    with _connect() as db:
        row = db.execute("SELECT data FROM job_payloads WHERE id=?", (job_id,)).fetchone()
    payload = json.loads(row["data"]) if row else {}
    stages = _stage_sequence(job["kind"], payload)
    if not stages:
        _update(job_id, state="failed", error="No production stages were selected",
                message="No production stages were selected")
        return
    acquired = False
    try:
        while not acquired:
            if cancel.is_set():
                raise media.Cancelled()
            if pause.is_set():
                _update(job_id, state="paused", message="Paused in the queue")
                return
            acquired = _production_slot.acquire(timeout=0.25)
        if job["kind"] == "produce" and not cancel.is_set() and not pause.is_set():
            _update(job_id, state="running", message="Checking local Ollama connection")
            data = core.project(project_id)
            try:
                result = local_ai.connection_status(start=True)
            except (ValueError, OSError) as exc:
                result = {"available": False, "phase": "connection", "reason": str(exc)}
            data["ollama_preflight"] = result
            warnings = [item for item in data.get("warnings", [])
                        if not item.startswith("Ollama preflight:")]
            if not result["available"]:
                warnings.append("Ollama preflight: " + result["reason"] + ". Using local evidence without model analysis.")
            elif not result["selected_model"]:
                warnings.append("Ollama preflight: server reachable, but no compatible installed model was selected.")
            data["warnings"] = warnings
            core.save_project(data)
        for index in range(job["checkpoint"], len(stages)):
            if cancel.is_set():
                raise media.Cancelled()
            if pause.is_set():
                _update(job_id, state="paused", message="Paused at a checkpoint")
                return
            stage = stages[index]
            if stage in {"transcribe", "analyze", "rough", "final", "shorts", "subtitles", "qa", "music", "burn_captions"}:
                while True:
                    if cancel.is_set():
                        raise media.Cancelled()
                    if pause.is_set():
                        _update(job_id, state="paused", message="Paused before " + stage)
                        return
                    okay, reason = resources.can_start_heavy(core.settings().get("mode", "balanced"))
                    if okay:
                        break
                    _update(job_id, state="waiting_for_resources", stage=stage, message=reason)
                    time.sleep(5)
            _update(job_id, state="running", stage=stage, message=stage.capitalize(),
                    progress=index / len(stages))
            def progress(value: float, message: str) -> None:
                _update(job_id, progress=(index + min(1, max(0, value))) / len(stages),
                        message=message)
            for attempt in range(3):
                run_id = _stage_run_start(job_id, stage, attempt + 1)
                try:
                    def stage_progress(value, message):
                        _stage_run_update(run_id, progress=value, message=message)
                        progress(value, message)
                    _stage(stage, project_id, stage_progress, cancel.is_set)
                    _stage_run_update(run_id, state="complete", progress=1,
                                      message="Stage completed", finished_at=True)
                    break
                except media.Cancelled as exc:
                    _stage_run_update(run_id, state="cancelled", error=str(exc),
                                      message="Cancelled at a safe checkpoint", finished_at=True)
                    raise
                except (TimeoutError, PermissionError) as exc:
                    _stage_run_update(run_id, state="failed", error=str(exc)[:500],
                                      message="Retrying this stage", finished_at=True)
                    if attempt == 2:
                        raise
                    progress(0, "Retrying " + stage + " after " + type(exc).__name__)
                    if cancel.wait(2 ** attempt):
                        raise media.Cancelled()
                except Exception as exc:
                    _stage_run_update(run_id, state="failed", error=str(exc)[:500],
                                      message="Stage failed", finished_at=True)
                    raise
            _update(job_id, checkpoint=index + 1, progress=(index + 1) / len(stages))
            if job["kind"] == "produce" and stage == "plan":
                data = core.project(project_id)
                if data.get("production_quality") == "diagnostic":
                    data["status"] = "needs_evidence"
                    core.save_project(data)
                    _update(job_id,state="needs_evidence",stage="plan",
                            message="Analysis finished without enough verified progression. Review the evidence and retry.")
                    return
        data = core.project(project_id)
        quality = data.get("production_quality")
        workflow = payload.get("workflow_mode", "collaborative")
        if job["kind"] == "produce" and workflow == "collaborative":
            data["status"] = "awaiting_voiceover"
            completion_message = "Plan and review points are ready for your voiceover session"
        elif job["kind"] == "produce" and workflow == "manual_assist":
            data["status"] = "ready_for_manual_edit"
            completion_message = "Analysis and editable timeline are ready for manual editing"
        elif job["kind"] == "produce" and workflow == "automatic":
            data["status"] = "diagnostic_review" if quality == "diagnostic" else "ready_for_review"
            completion_message = "Automatic editable draft is ready for review"
        elif job["kind"] == "stage":
            completion_message = "Selected production stage completed"
        else:
            data["status"] = "diagnostic_review" if quality == "diagnostic" else "ready_for_review"
            completion_message = "Finished outputs ready for review"
        core.save_project(data)
        _update(job_id, state="complete", stage="complete", progress=1.0, message=completion_message)
    except media.Cancelled:
        _update(job_id, state="cancelled", message="Stopped without changing source files")
    except Exception as exc:
        _update(job_id, state="failed", error=str(exc), message=str(exc)[:200])
    finally:
        if acquired:
            _production_slot.release()
        with _guard:
            _running.pop(job_id, None)


def transcription_windows(data: dict, asset: dict):
    duration = asset["media"]["duration"]
    if duration <= 600:
        return None
    from datetime import datetime
    spans = []
    start = core.recording_clock(asset.get("recording_start_local"))
    if start:
        for marker in core.match_markers(data):
            at=core.recording_clock(marker.get("at_local"))
            if at is None:
                continue
            elapsed = (at - start).total_seconds()
            if 0 <= elapsed < duration and marker["confidence"] >= .8:
                spans.append((max(0, elapsed - 28), min(duration, elapsed + 38)))
    if not spans:
        spans = [(max(0, duration * fraction - 28), min(duration, duration * fraction + 28))
                 for fraction in (0.015, 0.12, 0.28, 0.44, 0.60, 0.76, 0.90, 0.98)]
    merged = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


def analysis_audio_sources(data):
    return [asset for asset in data["assets"] if asset["kind"] in {"audio", "video"}
            and asset.get("media", {}).get("audio_streams")
            and (asset.get("role") not in {"game_audio","desktop"} or "analysis_audio_track" in asset)
            and (asset.get("role") not in {"clean", "vertical", "replay"}
                 or "analysis_audio_track" in asset)]


def _stage(stage: str, project_id: str, progress, should_cancel) -> None:
    data = core.project(project_id)
    folder = core.project_path(project_id)
    if stage in {"transcribe", "analyze", "rough", "final", "shorts"}:
        core.check_sources(data)
    if stage == "transcribe":
        targets = analysis_audio_sources(data)
        if not targets:
            data["transcription_status"] = "No commentary track selected. Using markers and visuals."
            core.save_project(data)
            progress(1.0, data["transcription_status"])
            return
        if not transcribe.ready():
            data["transcription_status"] = "Unavailable: install local faster-whisper and select an existing model folder"
            core.save_project(data)
            progress(1.0, data["transcription_status"])
            return
        for index, asset in enumerate(targets):
            if should_cancel():
                raise media.Cancelled()
            output = folder / "Analysis" / "transcripts" / asset["id"]
            transcribe.transcribe(
                Path(asset["path"]), output, core.profile_for(data["series_id"]).get("vocabulary", []),
                lambda fraction: progress((index + fraction) / len(targets), "Transcribing locally"),
                should_cancel, windows=transcription_windows(data, asset),
                audio_track=core.audio_track(asset,"analysis"))
            asset["transcript"] = str(output / "transcript.json")
            core.save_project(data)
        data["transcription_status"] = "Local transcript available" if targets else "No usable audio stream"
        core.save_project(data)
        progress(1.0, "Transcription complete")
    elif stage == "analyze":
        sync.build(data, should_cancel)
        markers = core.match_markers(data)
        discovered = []
        if sum(marker["asset_id"] is not None for marker in markers) < 3:
            discovered = core.session_marker_logs(data,core.settings().get("marker_directory"))
            if discovered:
                markers = core.match_markers(data,discovered)
        from . import annotations, footage_intel
        found = core.candidates(data, markers=markers)
        hand_review = core.read_json(folder/"Analysis"/"footage-annotations.json", {})
        approved_clips = annotations.confirmed_candidates(hand_review,data["assets"])
        found.extend(approved_clips)
        indexes, footage_reports = footage_intel.index_sources(
            data, should_cancel, lambda fraction,message: progress(fraction * .60,message))
        visual_stats = {"indexed frames":sum(index["samples"] for index in indexes.values())}
        if indexes:
            found = [clip for clip in found if clip["asset_id"] not in indexes or clip["confidence"] >= .5]
        else:
            found, visual_stats = visual.screen(data, found, folder / "Analysis" / "visual-screen",
                                                should_cancel, lambda fraction,message: progress(fraction * .60,message))
        core.atomic_json(folder / "Analysis" / "marker-matches.json", markers)
        speech_segments = 0
        assets = {a["id"]: a for a in data["assets"]}
        preflight = data.get("ollama_preflight", {})
        ai_ready = bool(preflight.get("selected_model")) if preflight else None
        for asset in analysis_audio_sources(data):
            transcript_path = asset.get("transcript")
            if not transcript_path:
                continue
            transcript = core.read_json(Path(transcript_path), {})
            from . import commentary, draft_audio
            ordinal = transcript.get("audio_track",0)
            isolated = asset.get("role")=="microphone" or any(
                row["ordinal"]==ordinal and row["role"]=="microphone" for row in draft_audio.source_streams(asset))
            segments = commentary.speech_intervals(transcript.get("segments", []))
            speech_segments += len(segments)
            if not segments:
                continue
            for line in segments:
                target, offset = core.gameplay_for(data, asset, line["start"])
                if target is None:
                    continue
                for clip in found:
                    start,end = line["start"]+offset,line["end"]+offset
                    if clip["asset_id"] == target["id"] and clip["start"]<end and start<clip["end"]:
                        speech = clip.setdefault("speech",[])
                        if len(speech)<64:
                            speech.append({**line,"start":max(0,start),"end":end,
                                           "mixed":not isolated})
                        if clip["start"]<=start<clip["end"] and len(clip["evidence"])<4:
                            clip["evidence"].append("Transcript: " + line["text"])
            moments = []
            try:
                if ai_ready is None:
                    ai_ready = False
                    local_ai.ensure_server()
                    ai_ready = bool(local_ai.selected_model())
                if ai_ready:
                    moments = local_ai.analyze_transcript(segments, should_cancel)
            except media.Cancelled:
                raise
            except Exception as exc:
                data.setdefault("warnings", []).append(
                    "Local AI analysis unavailable: " + str(exc)[:120])
            if not moments:
                keywords = ("finally", "quest", "finished", "built", "building", "look at", "what happened")
                moments = [{"start": s["start"], "end": s["end"],
                            "quote": s["text"], "reason": "Transcript keyword candidate",
                            "confidence": 0.35}
                           for s in segments if any(k in s["text"].lower() for k in keywords)][:20]
            for moment in moments[:30]:
                target, offset = core.gameplay_for(data, asset, float(moment["start"]))
                if target is None:
                    continue
                start = max(0, float(moment["start"]) + offset - 6)
                end = min(target["media"]["duration"], float(moment["end"]) + offset + 8)
                if end <= start:
                    continue
                found.append({"id": core.candidate_id(target, start, end, moment["quote"]), "asset_id": target["id"],
                              "start": round(start, 3), "end": round(end, 3),
                              "label": "Spoken moment",
                              "score": 0.74 if moment["confidence"] >= .78 else 0.55,
                              "confidence": min(0.75, float(moment["confidence"])),
                              "evidence": [moment["reason"], "Transcript: " +
                                           moment["quote"][:180]],
                              "marker": None,
                              "format": "short" if moment["confidence"] >= .78 and end-start >= 10
                              else "episode"})
        deep_report = {"ran":False,"rejected":[],"events":[]}
        clean_seconds = sum(float(asset["media"]["duration"]) for asset in data["assets"]
                            if asset["kind"] == "video" and asset.get("role") in {"clean", "gameplay"}
                            and asset.get("media", {}).get("duration"))
        use_vision = bool(core.settings().get("visual_analysis"))
        if indexes:
            found, deep_report = footage_intel.inspect(
                data,indexes,found,folder/"Analysis"/"visual-screen",should_cancel,
                lambda fraction,message: progress(.60 + fraction * .29,message),vision=use_vision)
        elif (sum(clip["confidence"] >= .55 for clip in found) < 3 or discovered
                or (speech_segments == 0 and clean_seconds >= 1800)):
            found, deep_report = visual.deep_screen(data,found,folder/"Analysis"/"visual-screen",
                                                    should_cancel,progress,vision=use_vision)
        from . import edit_quality
        found, inactive = visual.trim_inactive(data,found,should_cancel,
                                                lambda _, message: progress(.90,message))
        found, source_quality=edit_quality.repair_candidates(
            data,found,folder/"Analysis"/"SourceQuality",should_cancel,
            lambda _,message:progress(.92,message))
        deep_report["rejected"].extend(inactive)
        found.sort(key=lambda candidate: -candidate["score"])
        visual_model = None
        if not deep_report["ran"] and core.settings().get("visual_analysis") and preflight.get("available", True):
            try:
                local_ai.ensure_server()
                visual_model = local_ai.vision_model()
            except (OSError, RuntimeError):
                pass
            if not visual_model:
                data.setdefault("warnings", []).append("Visual tagging needs an installed compatible local model.")
        vision_loaded = visual_model
        for index, candidate in enumerate(found[:12]):
            if should_cancel():
                raise media.Cancelled()
            src = Path(assets[candidate["asset_id"]]["path"])
            try:
                still = folder / "Analysis" / "frames" / (candidate["id"] + ".jpg")
                if not still.is_file():
                    media.frame(src, (candidate["start"] + candidate["end"]) / 2, still)
                if visual_model and index < 4:
                    from io import BytesIO
                    from PIL import Image
                    with Image.open(still) as picture:
                        picture.thumbnail((768, 432))
                        blob = BytesIO()
                        picture.convert("RGB").save(blob, format="JPEG", quality=78)
                    try:
                        candidate["visual_description"] = local_ai.describe_frame(blob.getvalue(), visual_model)
                    except (OSError, RuntimeError) as exc:
                        visual_model = None
                        data.setdefault("warnings", []).append("Visual tagging stopped: " + str(exc)[:140])
            except (RuntimeError, OSError) as exc:
                candidate["evidence"].append("Frame unavailable: " + str(exc)[:100])
            progress(.90 + .10 * (index + 1) / max(1, min(len(found), 12)), "Inspecting selected frames")
        if vision_loaded:
            local_ai.unload(vision_loaded)
        from . import event_sequences
        sequence_index = event_sequences.group_sequences(found)
        core.atomic_json(folder / "Analysis" / "event-sequences.json", sequence_index)
        core.atomic_json(folder / "Analysis" / "event-review.json", deep_report.get("discovery", []))
        core.atomic_json(folder / "Analysis" / "candidates.json", found)
        data["candidate_count"] = len(found)
        data["analysis_summary"] = {
            "audio_streams": sum(a.get("media", {}).get("audio_streams", 0) for a in data["assets"]),
            "microphone_sources": sum(a.get("role") == "microphone" for a in data["assets"]),
            "transcribed_segments": speech_segments,
            "markers_matched": sum(marker["asset_id"] is not None for marker in markers),
            "markers_unmatched": sum(marker["asset_id"] is None for marker in markers),
            "visual_screen": visual_stats,
            "source_quality": source_quality,
            "footage_index": footage_reports,
            "discovered_logs": [path.name for path in discovered],
            "deep_screen": deep_report,
            "event_sequences": len(sequence_index),
            "confirmed_footage_annotations":len(approved_clips),
            "complete_event_arcs": sum(sequence["complete_arc"] for sequence in sequence_index),
            "shorts_candidates": len(media.short_candidates(found, data)),
        }
        core.save_project(data)
    elif stage == "plan":
        found = core.read_json(folder / "Analysis" / "candidates.json", [])
        from . import editorial
        if data.get("mode") == "automatic":
            strong = [clip for clip in found if clip["confidence"] >= .55]
            data["detected_mode"] = ("full_package" if any(clip["format"] == "short" for clip in strong)
                                     else "recap" if len(strong) >= 2 else "episode")
        plan = editorial.plan_episode(data, found, should_cancel)
        video_seconds = sum(asset.get("media", {}).get("duration",0) for asset in data["assets"]
                            if asset["kind"] == "video" and asset.get("role") not in {"vertical","replay"})
        qualifies = sum(segment["confidence"] >= .55 for segment in plan["segments"])
        if video_seconds >= 1800 and data.get("mode") not in {"shorts","repurpose"} and qualifies < 2:
            plan["production_quality"] = "diagnostic"
            plan["warnings"].append("A long episode needs at least two distinct footage events. Add a matching marker log or a commentary track and retry.")
        core.atomic_json(folder / "Analysis" / "plan.json", plan)
        data["production_quality"] = plan["production_quality"]
        saved_takes = {block["candidate_id"]:block for block in data.get("voice_blocks",[])
                       if block.get("candidate_id") and (block.get("recording") or block.get("takes")
                                                        or block.get("timeline_at") is not None)}
        data["voice_blocks"] = core.voice_blocks(plan, core.profile_for(data["series_id"]))
        recording_slots = {slot["candidate_id"]: slot for slot in plan.get("recording_slots", [])}
        for block in data["voice_blocks"]:
            slot = recording_slots.get(block["candidate_id"])
            if slot:
                block["recording_slot"] = slot
                block["suggested"] = slot["suggested"] or block["suggested"]
                block["note"] = slot["prompt"]
        if data.get("mode") != "episode":
            main_ids = set(item["candidate_id"] for item in plan["segments"])
            for clip in media.short_candidates(found, data):
                if clip["id"] not in main_ids:
                    data["voice_blocks"].append({
                        "id": "short-" + clip["id"], "candidate_id": clip["id"],
                        "screen": "Short: " + clip["label"], "suggested": "", "recording": None,
                        "target_seconds": round(clip["end"] - clip["start"], 1),
                        "note": "Narrate this moment in your own words. " + " ".join(clip["evidence"])})
        for block in data["voice_blocks"]:
            prior = saved_takes.get(block["candidate_id"])
            if prior:
                for key in ("takes","timeline_at","take_undo"):
                    if key in prior:
                        block[key] = prior[key]
                if media.voice_file(data,prior):
                    block.update({key:prior[key] for key in ("recording","duration","active_take") if key in prior})
        editorial.index_clips(data, found)
        data["selected_candidates"] = [s["candidate_id"] for s in plan["segments"]]
        data["warnings"] = list(dict.fromkeys(data.get("warnings", []) + plan["warnings"]))
        core.save_project(data)
        from . import cut_drafts
        try:
            cut_drafts.seed_automatic(project_id,found,episode=bool(plan["segments"])
                                      and plan["production_quality"]!="diagnostic" and data.get("mode") not in {"shorts","repurpose"},
                                      shorts=data.get("mode")!="episode")
        except (ValueError,OSError) as error:
            data["warnings"].append("A saved editing draft could not be created: "+str(error)[:160])
            core.save_project(data)
        progress(1.0, "Evidence-linked story plan and editable drafts ready")
    elif stage == "rough":
        plan = core.read_json(folder / "Analysis" / "plan.json")
        output = media.rough_cut(data, plan, progress, should_cancel)
        data["rough_preview"] = str(output)
        core.save_project(data)
    elif stage == "thumbnails":
        plan = core.read_json(folder / "Analysis" / "plan.json")
        data["thumbnails"] = media.make_thumbnails(data, plan)
        core.save_project(data)
        progress(1.0, "Three real-footage thumbnail options ready")
    elif stage == "publishing":
        plan = core.read_json(folder / "Analysis" / "plan.json")
        video = Path(data["final_video"]) if data.get("final_video") else None
        data["publishing"] = publishing.generate(data, plan, video)
        core.save_project(data)
        progress(1.0, "Publishing draft ready")
    elif stage == "final":
        plan = core.read_json(folder / "Analysis" / "plan.json")
        if data.get("mode") in {"shorts", "repurpose"}:
            return
        output = media.final_cut(data, plan, progress, should_cancel)
        labels = " ".join(clip.get("label", "") for clip in plan.get("segments", [])).casefold()
        if any(word in labels for word in ("funny", "laugh", "comedy")):
            data["music_mood"] = "upbeat"
        elif any(word in labels for word in ("build", "automation", "quest", "progress")):
            data["music_mood"] = "focused"
        data["final_video"] = str(music.mix(data, output, progress, should_cancel))
        core.save_project(data)
    elif stage == "music":
        source = folder / "Final" / "episode-review.mp4"
        if not source.is_file():
            raise ValueError("The music-free episode is missing")
        data["final_video"] = str(music.mix(data, source, progress, should_cancel))
        core.save_project(data)
    elif stage == "shorts":
        found = core.read_json(folder / "Analysis" / "candidates.json", [])
        data["shorts"] = [] if (data.get("detected_mode") or data.get("mode")) == "episode" else media.short_covers(
            data, found, progress, should_cancel)
        core.save_project(data)
        progress(1.0, "Eligible Shorts rendered")
    elif stage == "subtitles":
        import shutil
        profile = core.profile_for(data["series_id"])
        corrections = {**profile.get("caption_corrections", {}), **data.get("caption_edits", {})}
        if transcribe.ready():
            for item in data.get("shorts", []):
                if item["status"] != "needs_audio":
                    video = Path(item["video"])
                    output = folder / "Shorts" / "Captions" / video.stem
                    transcribe.transcribe(video, output, profile.get("vocabulary", []), None, should_cancel,
                                          corrections=corrections)
                    dest = video.with_suffix(".srt")
                    shutil.copy2(output / "transcript.srt", dest)
                    item["subtitle_file"] = str(dest)
                    shutil.copy2(output / "transcript.vtt", video.with_suffix(".vtt"))
                    item["caption_track"] = str(video.with_suffix(".vtt"))
            burn_short_captions(data, progress, should_cancel)
        if not data.get("final_video"):
            core.save_project(data)
            progress(1, "Shorts caption stage complete")
            return
        if not transcribe.ready():
            data["subtitle_status"] = "Unavailable: configure local faster-whisper and an existing model folder"
        else:
            output = folder / "Final" / "Subtitles"
            try:
                transcribe.transcribe(Path(data["final_video"]), output,
                                     core.profile_for(data["series_id"]).get("vocabulary", []),
                                     lambda value: progress(value, "Transcribing finished narration"),
                                     should_cancel, corrections=corrections)
                shutil.copy2(output / "transcript.srt", folder / "Final" / "episode.srt")
                shutil.copy2(output / "transcript.vtt", folder / "Final" / "episode.vtt")
                data["subtitle_status"] = "Ready for review"
                data["subtitle_file"] = str(folder / "Final" / "episode.srt")
            except media.Cancelled:
                raise
            except Exception as exc:
                data["subtitle_status"] = "Failed: " + str(exc)[:200]
                data.setdefault("warnings", []).append(data["subtitle_status"])
        core.save_project(data)
        progress(1.0, data["subtitle_status"])
    elif stage == "burn_captions":
        burn_short_captions(data, progress, should_cancel)
        core.save_project(data)
    elif stage == "qa":
        from . import edit_quality
        if not data.get("final_video") and not data.get("shorts"):
            raise ValueError("No finished export to validate")
        plan = core.read_json(folder / "Analysis" / "plan.json", {})
        segments = [folder / "Final" / "segments" / f"segment-{index+1:03d}.mp4"
                    for index in range(len(plan.get("segments", [])))] if data.get("final_video") else []
        expected_duration = sum(core.probe(p)["duration"] for p in segments)
        report = {"episode": media.verify_video(Path(data["final_video"]),
                                                media.output_format(data)[:2],
                                                expected_duration) if data.get("final_video") else None,
                  "shorts": [], "subtitles": {"status": data.get("subtitle_status", "Not generated")}}
        if data.get("subtitle_file") and Path(data["subtitle_file"]).is_file():
            report["subtitles"] = media.verify_subtitles(
                Path(data["subtitle_file"]), report["episode"]["media"]["duration"])
        for item in data.get("shorts", []):
            result = media.verify_video(Path(item.get("captioned_video") or item["video"]), (1080, 1920),
                                        audio_expected=item["status"]!="needs_audio")
            if item.get("subtitle_file"):
                result["subtitles"] = media.verify_subtitles(
                    Path(item["subtitle_file"]), result["media"]["duration"])
            report["shorts"].append(result)
        plan = core.read_json(folder / "Analysis" / "plan.json", {})
        concerns = []
        if data.get("production_quality") == "diagnostic":
            concerns.append("Sparse footage only. This is a diagnostic sample.")
        if any(item.get("confidence", 0) < 0.55 for item in plan.get("segments", [])):
            concerns.append("Some selected footage has limited evidence. Check the story and visual context.")
        if any(item["status"] == "needs_audio" for item in data.get("shorts", [])):
            concerns.append("One or more Shorts need usable narration or approved source audio.")
        if any(not item.get("subtitle_file") for item in data.get("shorts", [])):
            concerns.append("One or more Shorts have no caption file.")
        if data.get("broll_usage"):
            concerns.append("Check that the labeled earlier footage supports the current narration.")
        if data.get("final_video") and not data.get("subtitle_file"):
            concerns.append("The episode has no caption file.")
        report["timeline_concerns"] = edit_quality.timeline_concerns(plan)
        report["creative_review"] = concerns
        core.atomic_json(folder / "QA" / "report.json", report)
        data["qa_report"] = str(folder / "QA" / "report.json")
        core.save_project(data)
        progress(1.0, "Technical QA complete; creative review remains")



def burn_short_captions(data, progress, should_cancel):
    if not core.settings().get("burn_short_captions", True):
        return
    for item in data.get("shorts", []):
        if not item.get("subtitle_file"):
            continue
        try:
            rendered = media.caption_short(Path(item["video"]), Path(item["subtitle_file"]),
                                           progress, should_cancel)
            if rendered:
                item["captioned_video"] = str(rendered)
        except (ValueError, RuntimeError) as exc:
            item.pop("captioned_video", None)
            warning = "Captioned Short unavailable. The clean video and SRT are ready. " + str(exc)[:140]
            if warning not in data.get("warnings", []):
                data.setdefault("warnings", []).append(warning)
