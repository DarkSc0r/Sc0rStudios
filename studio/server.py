from __future__ import annotations

import hmac
import json
import os
import shutil
import subprocess
import threading
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from starlette.concurrency import run_in_threadpool
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import core, jobs, media, resources, watcher, revisions, local_ai, editorial, music, project_admin, scripts

@asynccontextmanager
async def lifespan(_: FastAPI):
    if core.settings().get("resume_interrupted_jobs", False):
        jobs.resume_interrupted()
    watcher.start()
    try:
        yield
    finally:
        watcher.stop()
        local_ai.stop_owned_server()


core.init()
app = FastAPI(title="Dark Sc0r Studio", docs_url=None, redoc_url=None,
              lifespan=lifespan)
app.mount("/static", StaticFiles(directory=core.APP_ROOT / "web"), name="static")


@app.middleware("http")
async def local_only(request: Request, call_next):
    token = os.environ.get("STUDIO_DESKTOP_TOKEN")
    if token and not hmac.compare_digest(request.headers.get("x-studio-window", "").encode(), token.encode()):
        return JSONResponse({"error": "This service belongs to the Studio desktop window"}, status_code=401)
    host = request.headers.get("host", "").split(":")[0].lower()
    if host not in {"127.0.0.1", "localhost", "testserver"}:
        return JSONResponse({"error": "Local access only"}, status_code=403)
    origin = request.headers.get("origin")
    if request.method not in {"GET", "HEAD", "OPTIONS"} and origin:
        parsed = urlparse(origin)
        if (parsed.scheme != "http" or parsed.hostname != request.url.hostname
                or parsed.port != request.url.port):
            return JSONResponse({"error": "Cross-origin write blocked"}, status_code=403)
    return await call_next(request)


def handle(exc: Exception):
    if isinstance(exc, FileNotFoundError):
        raise HTTPException(404, str(exc))
    if isinstance(exc, (ValueError, RuntimeError, OSError)):
        raise HTTPException(400, str(exc))
    raise exc


class NewProject(BaseModel):
    series_id: str = "ftb_neotech_hardcore"
    title: str = "New episode"
    mode: str = "full_package"
    music_enabled: bool = False


class ImportPaths(BaseModel):
    paths: list[str]
    background: bool = False
    recording_starts: dict[str, str] = Field(default_factory=dict)


class ProductionStart(BaseModel):
    workflow_mode: str = "collaborative"


class SettingsChange(BaseModel):
    changes: dict


class OllamaProbe(BaseModel):
    endpoint: str | None = None
    model: str = ""
    inference_timeout: int = Field(default=120, ge=5, le=900)


@app.post("/api/ollama/connection")
def ollama_connection(payload: OllamaProbe):
    try:
        return local_ai.connection_status(payload.endpoint)
    except ValueError as exc:
        handle(exc)


@app.post("/api/ollama/inference")
def ollama_inference(payload: OllamaProbe):
    try:
        endpoint = local_ai.normalize_endpoint(
            payload.endpoint or core.settings().get("ollama_url") or local_ai.DEFAULT_ENDPOINT)
        return local_ai.test_inference(endpoint, payload.model, payload.inference_timeout)
    except ValueError as exc:
        handle(exc)


class VoiceText(BaseModel):
    text: str


class Revision(BaseModel):
    instruction: str
    segment_index: int | None = None


class RecordingStart(BaseModel):
    timestamp: str
    role: str | None = None
    analysis_audio_track: int | None = Field(default=None, strict=True, ge=0)
    sync_audio_track: int | None = Field(default=None, strict=True, ge=0)


@app.get("/api/desktop-health")
def desktop_health():
    return {"ready": True, "active_jobs":sum(job["state"] in jobs.ACTIVE for job in jobs.list_jobs())}


@app.post("/api/desktop-pause")
def desktop_pause():
    if not os.environ.get("STUDIO_DESKTOP_TOKEN"):
        raise HTTPException(404, "Desktop service is not active")
    for job in jobs.list_jobs():
        if job["state"] in jobs.ACTIVE:
            jobs.pause(job["id"])
    return {"paused": True}


@app.get("/")
def home():
    return FileResponse(core.APP_ROOT / "web" / "index.html")


def project_summary(data):
    return {key: data.get(key) for key in ("id", "title", "series_id", "status", "created_at",
                                           "archived", "is_test", "mode")}


@app.get("/api/job-list")
def job_list(visible: str = ""):
    identifiers = set(visible.split(","))
    return [job for job in jobs.list_jobs() if job["project_id"] in identifiers or job["kind"] in jobs.TASKS]


@app.get("/api/bootstrap")
def bootstrap():
    projects = core.list_projects()
    visible = {project["id"] for project in projects}
    build=core.read_json(core.APP_ROOT/"BUILD.json",{})
    version_file=core.APP_ROOT/"VERSION"
    version=build.get("version") or (version_file.read_text(encoding="utf8").strip() if version_file.is_file() else None)
    return {"studio_version":version,"projects": [project_summary(project) for project in projects], "profiles": core.profiles(),
            "settings": core.settings(),
            "jobs": [job for job in jobs.list_jobs() if job["project_id"] in visible or job["kind"] in jobs.TASKS],
            "preferences": core.read_json(core.DATA / "creator_preferences.json", {}),
            "music_library": music.library()}


@app.get("/api/diagnostics")
def diagnostics():
    return {**core.diagnostics(), "resources": resources.snapshot(include_vram=True),
            "watcher": watcher.status()}


@app.post("/api/diagnostics/test-amf")
def test_amf():
    output = core.DATA / "amf-test.mp4"
    result = core.run_capture([core.FFMPEG, "-hide_banner", "-loglevel", "error",
                               "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30",
                               "-t", "1", "-c:v", "h264_amf", "-pix_fmt", "nv12",
                               "-y", output], timeout=60)
    passed = result.returncode == 0 and output.exists()
    report = {"passed": passed, "error": result.stderr[-500:] if not passed else "",
              "tested_at": core.now()}
    core.atomic_json(core.DATA / "amf-test.json", report)
    return report


@app.get("/api/resources")
def resource_status():
    return resources.snapshot()


@app.post("/api/settings")
def save_settings(payload: SettingsChange):
    try:
        return core.save_settings(payload.changes)
    except Exception as exc:
        handle(exc)


@app.post("/api/profiles")
def save_profile(payload: dict):
    try:
        return core.save_profile(payload)
    except Exception as exc:
        handle(exc)


@app.post("/api/preferences")
def save_preferences(payload: dict):
    allowed = {"pacing", "narration_style", "music", "subtitles", "thumbnails",
               "episode_structure", "transitions", "episode_duration", "humor"}
    current = core.read_json(core.DATA / "creator_preferences.json", {})
    if payload.get("reset_history") is True:
        current["approved_edits"] = []
        current["rejected_edits"] = []
        current["learned_decisions"] = []
    current.update({key: value for key, value in payload.items() if key in allowed
                    and isinstance(value, str)})
    core.atomic_json(core.DATA / "creator_preferences.json", current)
    return current


@app.post("/api/projects")
def create_project(payload: NewProject):
    try:
        data = core.create_project(payload.series_id, payload.title, payload.mode)
        data["music_enabled"] = payload.music_enabled
        core.save_project(data)
        return data
    except Exception as exc:
        handle(exc)


@app.get("/api/music")
def get_music():
    return music.library()


@app.post("/api/music")
def save_music(payload: dict):
    try:
        return music.save(payload["tracks"])
    except (KeyError, TypeError) as exc:
        raise HTTPException(400, "Supply a tracks list") from exc
    except Exception as exc:
        handle(exc)


@app.get("/api/clips")
def search_clips(q: str, series_id: str | None = None):
    return editorial.search_clips(q, series_id)


def choose_paths(folder: bool = False, audio: bool = False):
    import tkinter as tk
    from tkinter import filedialog
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        if folder:
            selected = filedialog.askdirectory(title="Choose a music folder")
            return [selected] if selected else []
        types = [("Audio", " ".join("*" + suffix for suffix in sorted(core.AUDIO)))] if audio else [("All files", "*")]
        return list(filedialog.askopenfilenames(title="Choose audio" if audio else "Choose files", filetypes=types))
    finally:
        root.destroy()


@app.post("/api/music/import")
def import_music(payload: dict):
    try:
        paths = payload.get("paths", [])
        if payload.get("picker"):
            paths = choose_paths(folder=payload["picker"] == "folder", audio=True)
        if not paths:
            return {"cancelled": True}
        return {"job": jobs.create("music_library", "music_import", {"paths": paths})}
    except Exception as exc:
        handle(exc)


@app.post("/api/music/uploads")
async def upload_music(files: list[UploadFile] = File(...)):
    folder = core.DATA / "MusicImports"
    folder.mkdir(exist_ok=True)
    paths = []
    try:
        if any(Path(item.filename or "").suffix.lower() not in core.AUDIO for item in files):
            raise ValueError("Choose supported audio files only")
        for item in files:
            original = Path(item.filename).name
            slot = folder / uuid.uuid4().hex[:12]
            slot.mkdir()
            target = slot / original
            paths.append(str(target))
            with target.open("wb") as output:
                while chunk := await item.read(4 * 1024 * 1024):
                    if (await run_in_threadpool(shutil.disk_usage, folder)).free < len(chunk) + 2 * 1024**3:
                        raise ValueError("Not enough disk space to import these tracks")
                    await run_in_threadpool(output.write, chunk)
        return {"job": jobs.create("music_library", "music_import", {"paths": paths})}
    except Exception as exc:
        for path in paths:
            Path(path).unlink(missing_ok=True)
        handle(exc)


@app.patch("/api/music/{identifier}")
def update_track(identifier: str, payload: dict):
    try:
        return music.update(identifier, payload)
    except Exception as exc:
        handle(exc)


@app.get("/api/music/{identifier}/audio")
def preview_track(identifier: str):
    track = next((item for item in music.library() if item["id"] == identifier), None)
    if not track or not Path(track["path"]).is_file():
        raise HTTPException(404, "The track file is missing")
    return FileResponse(track["path"])


@app.get("/api/scripts")
def script_library():
    return scripts.library()


@app.post("/api/scripts")
def save_script(payload: dict):
    try:
        return scripts.save(payload)
    except Exception as exc:
        handle(exc)


@app.post("/api/scripts/generate")
def generate_script(payload: dict):
    try:
        brief = payload.get("brief", {})
        if not payload.get("id") and (not brief.get("topic") or brief.get("format") not in scripts.FORMATS):
            raise ValueError("Choose a script format and enter a topic")
        return {"job": jobs.create("script_studio", "script", payload)}
    except Exception as exc:
        handle(exc)


@app.get("/api/scripts/{identifier}/export/{file_type}")
def export_script(identifier: str, file_type: str):
    try:
        if file_type not in {"txt", "md"}:
            raise ValueError("Choose TXT or Markdown")
        return PlainTextResponse(scripts.export(scripts.get(identifier), file_type == "md"),
                                 headers={"Content-Disposition": f'attachment; filename="script-{identifier}.{file_type}"'})
    except Exception as exc:
        handle(exc)


@app.post("/api/scripts/{identifier}/attach")
def attach_script(identifier: str, payload: dict):
    try:
        draft = scripts.get(identifier)
        with jobs._guard:
            project_admin.idle(payload["project_id"])
            project = core.project(payload["project_id"])
            attached = project.setdefault("attached_scripts", {})
            attached[identifier] = draft["title"]
            core.save_project(project)
        return {"attached": True}
    except Exception as exc:
        handle(exc)


@app.get("/api/project-library")
def project_library():
    return [project_summary(project) for project in core.list_projects(include_hidden=True)]


@app.post("/api/projects/{project_id}/manage")
def manage_project(project_id: str, payload: dict):
    try:
        return project_admin.change(project_id, payload.get("action", ""),
                                    payload.get("title", ""), payload.get("confirm", ""))
    except Exception as exc:
        handle(exc)


@app.delete("/api/jobs/{job_id}")
def delete_job(job_id: str):
    try:
        jobs.remove(job_id)
        return {"removed": True}
    except Exception as exc:
        handle(exc)


@app.get("/api/projects/{project_id}")
def get_project(project_id: str):
    try:
        data = core.project(project_id)
        folder = core.project_path(project_id)
        data["candidates"] = core.read_json(folder / "Analysis" / "candidates.json", [])
        from . import contextual_events,creative_techniques,draft_production
        assets = {asset["id"]:asset for asset in data["assets"]}
        review_nodes = [contextual_events.describe(row) for row in data["candidates"][:240]
                        if draft_production.valid_range(row,assets)]
        data["connected_events"] = contextual_events.review_cross_recording(
            review_nodes,assets.values(),contextual_events.link_history(data))
        data["connected_event_moments"] = review_nodes
        data.pop("event_link_history",None)
        data["creative_techniques"]=creative_techniques.catalog()
        data["draft_candidates"] = draft_production.draft_candidates(data,data["candidates"])
        data["plan"] = core.read_json(folder / "Analysis" / "plan.json")
        data["marker_matches"] = core.read_json(folder / "Analysis" / "marker-matches.json", [])
        from . import timeline
        data["picture_index"] = timeline.picture_index(data["plan"], data.get("assets", []), data["marker_matches"])
        data["jobs"] = jobs.list_jobs(project_id)
        data["versions"] = revisions.versions(project_id)
        data["qa"] = core.read_json(folder / "QA" / "report.json")
        return data
    except Exception as exc:
        handle(exc)


@app.post("/api/projects/{project_id}/footage-confirmation")
def confirm_footage(project_id: str, payload: dict):
    from . import annotations,draft_production
    try:
        kind = payload.get("kind")
        note = payload.get("note")
        if kind not in {"quest","construction","automation","discovery","progression"}:
            raise ValueError("Choose an observable footage label")
        if not isinstance(note,str) or not note.strip() or len(note)>140:
            raise ValueError("Describe the action you verified in 1 to 140 characters")
        with core._lock:
            project = core.project(project_id)
            path = core.project_path(project_id)/"Analysis"/"footage-annotations.json"
            row = {"asset_id":payload.get("asset"),"start":annotations.seconds(payload.get("start")),
                   "end":annotations.seconds(payload.get("end"))}
            if not draft_production.valid_range(row,{a["id"]:a for a in project["assets"]}):
                raise ValueError("Choose a range within an imported recording")
            if not 3<=row["end"]-row["start"]<=70:
                raise ValueError("Confirm one event interval from 3 to 70 seconds")
            dataset = core.read_json(path,{"version":1,"annotations":[]})
            if not isinstance(dataset,dict) or not isinstance(dataset.get("annotations"),list):
                raise ValueError("Preserve the existing annotation dataset before editing")
            for item in dataset["annotations"]:
                if item.get("status")=="human-confirmed" and all(item.get(key)==value for key,value in row.items()):
                    return item
            item=annotations.add_annotation(dataset,**row,kind=kind,note=note,status="human-confirmed",reviewer="Creator")
            core.atomic_json(path,dataset)
            return item
    except Exception as exc:
        handle(exc)


@app.get("/api/projects/{project_id}/timeline-drafts/{kind}")
def timeline_draft(project_id: str, kind: str):
    from . import cut_drafts
    try:
        return cut_drafts.load(project_id,kind)
    except Exception as exc:
        handle(exc)


@app.post("/api/projects/{project_id}/timeline-drafts/{kind}")
def update_timeline_draft(project_id: str, kind: str, payload: dict):
    from . import cut_drafts
    try:
        return cut_drafts.update(project_id,kind,payload)
    except cut_drafts.DraftConflict as exc:
        raise HTTPException(409,str(exc)) from exc
    except Exception as exc:
        handle(exc)


@app.post("/api/projects/{project_id}/workspace/{action}")
def request_workspace_job(project_id: str, action: str, payload: dict):
    from . import cut_drafts, workspace_render
    try:
        if action=="align_stem":
            return workspace_render.stem_position(project_id,payload.get("asset"),payload.get("picture"),
                                                  payload.get("source_at"),payload.get("edit_at"))
        return workspace_render.request_job(project_id,action,payload)
    except cut_drafts.DraftConflict as exc:
        raise HTTPException(409,str(exc)) from exc
    except Exception as exc:
        handle(exc)


@app.get("/api/projects/{project_id}/workspace-results/{job_id}")
def workspace_result(project_id: str, job_id: str):
    from . import workspace_render
    try:
        return workspace_render.result(project_id,job_id)
    except Exception as exc:
        handle(exc)


@app.get("/api/projects/{project_id}/workspace-media/{job_id}")
def workspace_media(project_id: str, job_id: str):
    from . import workspace_render
    try:
        return FileResponse(workspace_render.file(project_id,job_id),media_type="video/mp4")
    except Exception as exc:
        handle(exc)


@app.get("/api/projects/{project_id}/workspace-captions/{job_id}/{extension}")
def workspace_captions(project_id: str, job_id: str, extension: str):
    from . import workspace_render
    try:
        return FileResponse(workspace_render.caption_file(project_id,job_id,extension),
                            media_type="text/vtt" if extension=="vtt" else "text/plain")
    except Exception as exc:
        handle(exc)


@app.post("/api/projects/{project_id}/import")
def import_paths(project_id: str, payload: ImportPaths):
    try:
        if payload.background:
            return {"job": jobs.create(project_id, "import", {"paths": payload.paths, "starts": payload.recording_starts})}
        project_admin.idle(project_id)
        return core.add_paths(project_id, payload.paths, payload.recording_starts)
    except Exception as exc:
        handle(exc)


@app.post("/api/projects/{project_id}/assets/{asset_id}/start")
def set_recording_start(project_id: str, asset_id: str, payload: RecordingStart):
    try:
        data = core.project(project_id)
        if data["status"] not in {"importing", "imported", "needs_evidence"}:
            raise ValueError("Set recording times before Produce Episode starts")
        asset = next((item for item in data["assets"]
                      if item["id"] == asset_id and item["kind"] in {"video", "audio"}), None)
        if asset is None:
            raise FileNotFoundError("Video or audio asset not found")
        value = payload.timestamp.strip()
        if value:
            datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
        valid = ({"clean", "vod", "vertical", "replay", "gameplay", "clip"} if asset["kind"] == "video"
                 else {"microphone", "game_audio", "desktop", "audio"})
        if payload.role is not None and payload.role not in valid:
            raise ValueError("Choose a valid media role")
        tracks = {key: getattr(payload, key) for key in ("analysis_audio_track", "sync_audio_track")
                  if getattr(payload, key) is not None}
        if any(track >= asset.get("media", {}).get("audio_streams", 0) for track in tracks.values()):
            raise ValueError("Select an audio track present in the recording")
        if "analysis_audio_track" in payload.model_fields_set:
            previous_track = asset.get("analysis_audio_track", 0)
            if (payload.analysis_audio_track or 0) != previous_track:
                asset.pop("transcript", None)
            if payload.analysis_audio_track is None:
                asset.pop("analysis_audio_track", None)
        asset.update(tracks)
        asset["recording_start_local"] = value or None
        if payload.role:
            asset["role"] = payload.role
        core.save_project(data)
        return asset
    except Exception as exc:
        handle(exc)


@app.post("/api/projects/{project_id}/pick")
def pick_files(project_id: str):
    core.project_path(project_id)
    try:
        selected = choose_paths()
        return {"job": jobs.create(project_id, "import", {"paths": list(selected)})} if selected else {"cancelled": True}
    except Exception as exc:
        handle(exc)


@app.post("/api/projects/{project_id}/upload")
async def upload_files(project_id: str, files: list[UploadFile] = File(...)):
    folder = core.project_path(project_id) / "Incoming"
    folder.mkdir(exist_ok=True)
    paths = []
    for item in files:
        name = Path(item.filename or "upload").name
        target = folder / (uuid.uuid4().hex[:8] + "-" + name)
        try:
            with target.open("wb") as output:
                while chunk := await item.read(4 * 1024 * 1024):
                    if (await run_in_threadpool(shutil.disk_usage, folder)).free < len(chunk) + 2 * 1024**3:
                        raise ValueError("Not enough disk space for this upload")
                    await run_in_threadpool(output.write, chunk)
            paths.append(str(target))
        except Exception:
            target.unlink(missing_ok=True)
            raise
    try:
        return {"job": jobs.create(project_id, "import", {"paths": paths})}
    except Exception as exc:
        handle(exc)


@app.post("/api/projects/{project_id}/produce")
def produce(project_id: str, payload: ProductionStart | None = None):
    try:
        if not any(a["kind"] == "video" for a in core.project(project_id)["assets"]):
            raise ValueError("Import at least one video first")
        return jobs.create(project_id, "produce", {"workflow_mode":
                           payload.workflow_mode if payload else "collaborative"})
    except Exception as exc:
        handle(exc)


@app.post("/api/projects/{project_id}/stages/{stage}")
def run_production_stage(project_id: str, stage: str):
    try:
        return jobs.create(project_id, "stage", {"stage": stage})
    except Exception as exc:
        handle(exc)


@app.post("/api/projects/{project_id}/continue")
def continue_production(project_id: str):
    try:
        data = core.project(project_id)
        latest = next((job for job in jobs.list_jobs(project_id) if job["kind"] == "continue"), None)
        if latest and latest["state"] in {"queued", "waiting_for_resources", "running", "pausing"}:
            return latest
        if data.get("status") != "awaiting_voiceover":
            if latest and latest["state"] == "complete":
                return latest
            raise ValueError("Finish Produce Episode first")
        return jobs.create(project_id, "continue")
    except Exception as exc:
        handle(exc)


@app.post("/api/projects/{project_id}/revise")
def revise_project(project_id: str, payload: Revision):
    try:
        return revisions.apply(project_id, payload.instruction, payload.segment_index)
    except Exception as exc:
        handle(exc)


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    try:
        return jobs.get(job_id)
    except Exception as exc:
        handle(exc)


@app.post("/api/jobs/{job_id}/{action}")
def job_action(job_id: str, action: str):
    try:
        if action == "pause":
            return jobs.pause(job_id)
        if action == "cancel":
            return jobs.cancel(job_id)
        if action in {"resume", "retry"}:
            return jobs.resume(job_id)
        raise ValueError("Unknown job action")
    except Exception as exc:
        handle(exc)


@app.post("/api/projects/{project_id}/voice/{block_id}/text")
def save_voice_text(project_id: str, block_id: str, payload: VoiceText):
    data = core.project(project_id)
    for block in data["voice_blocks"]:
        if block["id"] == block_id:
            block["suggested"] = payload.text.strip()
            data["voice_feedback"]=[*data.get("voice_feedback",[]),{"id":uuid.uuid4().hex,
                "action":"narration script","block":block_id,"at":core.now()}][-100:]
            core.save_project(data)
            return block
    raise HTTPException(404, "Voice block not found")


@app.post("/api/projects/{project_id}/voice/{block_id}/recording")
async def save_voice_recording(project_id: str, block_id: str,
                               file: UploadFile = File(...)):
    data = core.project(project_id)
    if any(job["state"] in {"queued", "running", "waiting_for_resources", "pausing", "cancelling"}
           for job in jobs.list_jobs(project_id)):
        raise HTTPException(409, "Pause production before replacing a recording")
    block = next((b for b in data["voice_blocks"] if b["id"] == block_id), None)
    if not block:
        raise HTTPException(404, "Voice block not found")
    folder = core.project_path(project_id) / "Voiceovers"
    take = block_id + "-" + uuid.uuid4().hex[:12]
    raw = folder / (take + "-incoming")
    written = 0
    with raw.open("xb") as output:
        while chunk := await file.read(1024 * 1024):
            written += len(chunk)
            if written>256*1024*1024:
                raise HTTPException(413,"Narration takes are limited to 256 MiB")
            output.write(chunk)
    target = folder / (take + ".wav")
    temp = folder / (take + ".partial.wav")
    result = await run_in_threadpool(core.run_capture, [core.FFMPEG, "-hide_banner", "-loglevel", "error",
                               "-i", raw, "-vn", "-ac", "1", "-ar", "48000",
                               "-af", "silenceremove=start_periods=1:start_duration=0.08:start_threshold=-45dB,"
                                      "areverse,silenceremove=start_periods=1:start_duration=0.08:start_threshold=-45dB,areverse",
                               "-y", temp], timeout=300)
    if result.returncode or not temp.exists():
        raise HTTPException(400, "Could not convert recording: " + result.stderr[-300:])
    os.replace(temp, target)
    duration = (await run_in_threadpool(core.probe, target))["duration"]
    with jobs._guard,core._lock:
        project_admin.idle(project_id)
        data = core.project(project_id)
        block = next((b for b in data["voice_blocks"] if b["id"]==block_id),None)
        if block is None:
            raise HTTPException(409,"The narration block changed while importing")
        remember_voice_edit(block)
        if block.get("recording") and not block.get("takes"):
            prior = Path(block["recording"])
            block["takes"] = [{"id":prior.stem,"recording":str(prior),"duration":block.get("duration",0)}]
        block.setdefault("takes",[]).append({"id":take,"recording":str(target),"duration":duration})
        block.update(recording=str(target),duration=duration,active_take=take)
        data["voice_feedback"]=[*data.get("voice_feedback",[]),{"id":uuid.uuid4().hex,
            "action":"saved narration take","block":block_id,"at":core.now()}][-100:]
        core.save_project(data)
    if (data.get("status") == "awaiting_voiceover" and
            core.settings().get("finish_after_voiceover", True) and
            all(media.voice_file(data, item) is not None for item in data["voice_blocks"])):
        try:
            return {**block, "production_job": jobs.create(project_id, "continue")}
        except ValueError:
            pass
    return block


def remember_voice_edit(block):
    current = {key:block.get(key) for key in ("recording","duration","active_take","timeline_at")}
    block["take_undo"] = [*block.get("take_undo",[]),current][-20:]


@app.post("/api/projects/{project_id}/voice/{block_id}/take")
def edit_voice_take(project_id: str, block_id: str, payload: dict):
    try:
        with jobs._guard,core._lock:
            project_admin.idle(project_id)
            data = core.project(project_id)
            block = next((b for b in data["voice_blocks"] if b["id"]==block_id),None)
            if block is None:
                raise FileNotFoundError("Voice block not found")
            action = payload.get("action")
            if action=="undo":
                if not block.get("take_undo"):
                    raise ValueError("No narration change to undo")
                block.update(block["take_undo"].pop())
            elif action=="select":
                take = next((item for item in block.get("takes",[]) if item["id"]==payload.get("id")),None)
                if take is None or media.voice_file(data,take) is None:
                    raise ValueError("Select an available take for this narration block")
                remember_voice_edit(block)
                block.update(recording=take["recording"],duration=take["duration"],active_take=take["id"])
            elif action=="place":
                at = payload.get("at")
                if at is not None and (type(at) not in (int,float) or not 0<=at<24*3600):
                    raise ValueError("Choose a timeline time in seconds")
                remember_voice_edit(block)
                block["timeline_at"] = at
            else:
                raise ValueError("Choose a take, set placement, or undo a narration edit")
            data["voice_feedback"]=[*data.get("voice_feedback",[]),{"id":uuid.uuid4().hex,
                "action":"narration "+action,"block":block_id,"timeline_at":block.get("timeline_at"),
                "at":core.now()}][-100:]
            core.save_project(data)
            return block
    except Exception as exc:
        handle(exc)


@app.get("/api/editorial-knowledge")
def knowledge_view(project: str = "", q: str = "", editor: str = "", status: str = ""):
    from . import cut_drafts, editorial_knowledge
    try:
        data=editorial_knowledge.read()
        changes=[]
        applied=[]
        if project:
            production=core.project(project)
            path=core.project_path(project)
            plan=core.read_json(path/"Analysis"/"plan.json",{}) or {}
            applied=plan.get("creative_brief",{}).get("knowledge",[])
            for kind in sorted(cut_drafts.DRAFT_KINDS):
                draft=cut_drafts.load(project,kind)
                if draft:
                    changes.extend({**row,"draft":kind} for row in draft.get("changes",[]))
            changes.extend(production.get("voice_feedback",[]))
            changes.extend(row for row in production.get("editorial_feedback",[]) if row.get("id"))
        return {**data,"entries":editorial_knowledge.search(data,q,editor,status),
                "changes":sorted(changes,key=lambda row:row.get("at",""),reverse=True)[:100],"applied":applied}
    except Exception as exc:
        handle(exc)


@app.get("/api/editorial-knowledge/export")
def knowledge_export(project: str = ""):
    data=knowledge_view(project)
    return JSONResponse(data,headers={"Content-Disposition":"attachment; filename=studio-editorial-feedback.json"})


@app.post("/api/editorial-knowledge")
def knowledge_change(payload: dict):
    from . import editorial_knowledge
    try:
        source = None
        if payload.get("action")=="add" and payload.get("change"):
            project=payload.get("project")
            if not isinstance(project,str):
                raise ValueError("Select a project for this correction")
            row=next((row for row in knowledge_view(project)["changes"] if row["id"]==payload["change"]),None)
            if row is None:
                raise ValueError("Select a correction from this project")
            source={"kind":"creator correction","project":project,"change":row["id"],
                    "operation":row.get("action"),"confidence":"observed edit"}
        with core._lock:
            store=editorial_knowledge.read()
            if payload.get("action")=="add" and payload.get("reference") is not None:
                index=payload["reference"]
                profile=next((row for row in store["editors"] if row["name"]==payload.get("reference_editor")),None)
                if not profile or type(index) is not int or not 0<=index<len(profile["references"]):
                    raise ValueError("Choose a reference from that editor profile")
                reference=profile["references"][index]
                summary=reference["observations"]
                if payload.get("field")!="shot_seconds" or payload.get("value")!=summary.get("median_shot_seconds"):
                    raise ValueError("A timing suggestion must match the measured value")
                if payload.get("editor")!=profile["name"]:
                    raise ValueError("Keep the source editor on a reference suggestion")
                source={**reference["source"],"editor":profile["name"],"reference":index,
                        "confidence":"observed timeline timing"}
            return editorial_knowledge.write(editorial_knowledge.modify(store,payload,source))
    except Exception as exc:
        handle(exc)


@app.put("/api/projects/{project_id}/knowledge-editors")
def set_knowledge_editors(project_id: str, payload: dict):
    from . import editorial_knowledge
    try:
        with jobs._guard, core._lock:
            project_admin.idle(project_id)
            names = payload.get("editors")
            known = {profile["name"] for profile in editorial_knowledge.read()["editors"]}
            if not isinstance(names,list) or len(names)>5 or any(not isinstance(name,str) or name not in known for name in names):
                raise ValueError("Select up to five known editor profiles")
            project=core.project(project_id)
            project["knowledge_editors"]=list(dict.fromkeys(names))
            core.save_project(project)
            return {"editors":project["knowledge_editors"]}
    except Exception as exc:
        handle(exc)


@app.post("/api/projects/{project_id}/style-reference")
def import_style_reference(project_id: str, payload: dict):
    from . import editorial_knowledge, style_learning
    try:
        project=core.project(project_id)
        editor=payload.get("editor")
        if not any(row["name"]==editor for row in editorial_knowledge.read()["editors"]):
            raise ValueError("Select a human editor profile")
        if payload.get("format")=="video":
            asset=next((row for row in project["assets"] if row["id"]==payload.get("asset") and row["kind"]=="video"),None)
            if not asset:
                raise ValueError("Select an imported finished video")
            return {"job":jobs.create(project_id,"style_reference",{"asset":asset["id"],"editor":editor})}
        summary=style_learning.import_timeline(project,payload)
        source={"kind":"timeline export","project":project_id,"format":payload["format"]}
        with core._lock:
            return editorial_knowledge.write(editorial_knowledge.add_reference(
                editorial_knowledge.read(),editor,summary,source=source))
    except Exception as exc:
        handle(exc)


@app.put("/api/projects/{project_id}/creative-brief")
def save_creative_brief(project_id: str, payload: dict):
    from . import creative_brief,style_import
    try:
        with jobs._guard,core._lock:
            project_admin.idle(project_id)
            data=core.project(project_id)
            proposed=creative_brief.validate_overrides(payload)
            if proposed.get("editors"):
                style_import.combine_profiles(proposed["editors"],approved=True)
            data["creative_brief_overrides"]=proposed
            core.save_project(data)
        return proposed
    except Exception as exc:
        handle(exc)


@app.post("/api/projects/{project_id}/connected-events")
def edit_connected_events(project_id: str, payload: dict):
    from . import contextual_events
    try:
        with jobs._guard, core._lock:
            project_admin.idle(project_id)
            data = core.project(project_id)
            root = core.project_path(project_id)
            found = core.read_json(root/"Analysis"/"candidates.json",[])
            data["event_link_history"] = contextual_events.edit_links(data,found,payload)
            core.save_project(data)
            return {"revision":data["event_link_history"]["revision"]}
    except contextual_events.LinkConflict as exc:
        raise HTTPException(409,str(exc)) from exc
    except Exception as exc:
        handle(exc)


@app.post("/api/projects/{project_id}/editorial-feedback")
def save_editorial_feedback(project_id: str, payload: dict):
    from . import creative_brief
    try:
        with jobs._guard,core._lock:
            project_admin.idle(project_id)
            data=core.project(project_id)
            action=payload.get("action")
            candidate=payload.get("candidate_id")
            category=payload.get("category")
            if action not in {"keep","reject","emphasize","reject_technique"}:
                raise ValueError("Choose an editorial feedback action")
            note=payload.get("note","")
            if not isinstance(note,str) or len(note)>320:
                raise ValueError("Use a feedback note up to 320 characters")
            plan=core.read_json(core.project_path(project_id)/"Analysis"/"plan.json",{})
            rows=plan.get("editorial_decisions",[])
            known=next((row for row in rows if row["candidate_id"]==candidate),None)
            if action=="emphasize":
                if category not in creative_brief.CATEGORIES:
                    raise ValueError("Choose a Creative Brief category")
            elif known is None:
                raise ValueError("Select an analyzed candidate in this project")
            record={"id":uuid.uuid4().hex,"action":action,"candidate_id":candidate,"category":category,"note":note.strip(),"at":core.now()}
            if known:
                record["technique"]=known["technique"]
                record["asset_id"]=known["asset_id"]
                record["start"],record["end"]=known["start"],known["end"]
            history=data.get("editorial_feedback",[])
            if action in {"keep","reject"}:
                history=[item for item in history if not (item.get("candidate_id")==candidate and item.get("action") in {"keep","reject"})]
            data["editorial_feedback"]=[*history,record][-100:]
            core.save_project(data)
        return record
    except Exception as exc:
        handle(exc)


@app.patch("/api/projects/{project_id}/editorial")
def save_editorial_options(project_id: str, payload: dict):
    from . import editorial
    data = core.project(project_id)
    if any(job["state"] in {"queued", "running", "waiting_for_resources", "pausing", "cancelling"}
           for job in jobs.list_jobs(project_id)):
        raise HTTPException(409, "Wait for active production before changing planning settings")
    try:
        options = editorial.editorial_options({**data.get("editorial_options", {}), **payload})
        if options.get("style_editor"):
            from .style_import import approved_preferences
            approved_preferences(options["style_editor"])
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    data["editorial_options"] = options
    core.save_project(data)
    return options


@app.post("/api/projects/{project_id}/approve")
def approve(project_id: str, payload: dict):
    data = core.project(project_id)
    if data.get("status") != "ready_for_review":
        raise HTTPException(400, "Finished outputs must be reviewed first")
    qa = core.read_json(core.project_path(project_id) / "QA" / "report.json", {})
    exports = ([qa["episode"]] if qa.get("episode") else []) + qa.get("shorts", [])
    if not exports or any(not output.get("full_decode_passed") or
                          "Incorrect output resolution" in output.get("technical_warnings", [])
                          for output in exports):
        raise HTTPException(400, "Resolve the export validation failure before approval")
    if any(output.get("audio_expected",True) and output.get("full_track_silent") for output in exports):
        raise HTTPException(400, "Expected narration or approved audio is silent. Check the mix before approval.")
    data["status"] = "approved_locally"
    data["approved_at"] = core.now()
    if data.get("broll_usage"):
        usage_path = core.DATA / "BrollUsage.json"
        usage = core.read_json(usage_path, {})
        for clip in data["broll_usage"]:
            usage[clip["id"]] = usage.get(clip["id"], 0) + 1
        core.atomic_json(usage_path, usage)
    core.save_project(data)
    continuity = str(payload.get("confirmed_continuity", "")).strip()
    if continuity or data.get("caption_edits"):
        series = core.profile_for(data["series_id"])
        if continuity:
            series.setdefault("episode_history", []).append({
                "project_id": project_id, "episode": data["title"], "confirmed_notes": continuity[:2500]})
        if data.get("caption_edits"):
            series.setdefault("caption_corrections", {}).update(data["caption_edits"])
        core.save_profile(series)
    preferences = core.read_json(core.DATA / "creator_preferences.json", {})
    prior = data.get("applied_revision_decisions", [])
    if prior:
        decisions = preferences.setdefault("learned_decisions", [])
        decisions[:] = [item for item in decisions if item.get("project_id") != project_id]
        decisions.append({"project_id": project_id, "series_id": data["series_id"],
                          "actions": sorted(set(prior)), "at": core.now()})
    preferences.setdefault("approved_edits", []).append({
        "project_id": project_id, "at": core.now(), "note": str(payload.get("note", ""))[:500]})
    core.atomic_json(core.DATA / "creator_preferences.json", preferences)
    return data


@app.post("/api/projects/{project_id}/publishing")
def save_publishing(project_id: str, payload: dict):
    data = core.project(project_id)
    current = data.get("publishing")
    if not current:
        raise HTTPException(400, "Publishing draft is not ready")
    allowed = {"title", "description", "pinned_comment", "discord", "tiktok", "youtube_shorts"}
    for key, value in payload.items():
        if key in allowed:
            current[key] = str(value)[:20000]
    folder = core.project_path(project_id) / "Publishing"
    core.atomic_json(folder / "publishing.json", current)
    data["publishing"] = current
    core.save_project(data)
    return current


@app.get("/files/{project_id}/{folder}/{name}")
def project_file(project_id: str, folder: str, name: str):
    if folder not in {"Rough", "Final", "Shorts", "Thumbnails", "Publishing", "QA",
                      "Analysis", "Voiceovers"}:
        raise HTTPException(404, "File not found")
    root = core.project_path(project_id).resolve()
    path = (root / folder / name).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise HTTPException(404, "File not found")
    return FileResponse(path)
