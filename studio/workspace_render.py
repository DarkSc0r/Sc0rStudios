"""Workspace job orchestration and safe serving of its own generated artifacts."""
from pathlib import Path
import os
import re
import tempfile
import time

from . import core, cut_drafts, cut_playback, jobs, media, resources

KINDS = {"draft_preview","draft_export","source_proxy"}
JOB_ID = re.compile(r"[a-f0-9]{12}")


def storage(project_id, folder):
    root = core.project_path(project_id).resolve()
    if not root.is_relative_to(core.PROJECTS.resolve()):
        raise ValueError("Workspace is outside project storage")
    directory = root/"WorkspaceRenders"
    target = directory/folder
    for item in (directory,target):
        try:
            status = item.lstat()
        except FileNotFoundError:
            continue
        if item.is_symlink() or getattr(status,"st_file_attributes",0)&0x400:
            raise ValueError("Linked workspace storage is not supported")
    if not target.resolve().is_relative_to(root):
        raise ValueError("Workspace render directory is invalid")
    return target


def approved_audio():
    settings = core.settings()
    return bool(settings.get("use_source_audio") and settings.get("source_audio_rights_confirmed"))


def request_job(project_id, action, payload):
    if action not in KINDS:
        raise ValueError("Unknown workspace operation")
    if action=="source_proxy":
        project = core.project(project_id)
        if not any(asset["id"]==payload.get("asset") and asset["kind"] in {"video","audio"} for asset in project["assets"]):
            raise ValueError("Select imported picture or audio")
        source = next(asset for asset in project["assets"] if asset["id"]==payload["asset"])
        stream = payload.get("stream",0)
        count = (source.get("media") or {}).get("audio_streams",0)
        if type(stream) is not int or not 0<=stream<max(1,count):
            raise ValueError("Select an audio stream present in this source")
        request = {"asset":payload["asset"],"at":payload.get("at",0),"stream":stream}
    else:
        kind = payload.get("kind")
        draft = cut_drafts.load(project_id,kind)
        if not draft or draft["revision"]!=payload.get("revision"):
            raise cut_drafts.DraftConflict("Reload the current draft before rendering")
        cut = draft["cut"]
        experiment = payload.get("experiment")
        if experiment is not None:
            variant = draft.get("experiment")
            if action!="draft_preview" or not variant or variant["id"]!=experiment:
                raise ValueError("Choose the current experiment for a preview")
            cut = variant["cut"]
        request = {"revision":draft["revision"],"kind":kind,"experiment":experiment,"cut":{**cut,"portrait":kind!="episode",
                                                        "portrait_crop":payload.get("portrait_crop") is True},
                   "mix_approved_music":payload.get("mix_approved_music") is True,
                   "follow_picture_audio":payload.get("follow_picture_audio") is True,
                   "include_narration":payload.get("include_narration") is True}
    return jobs.create(project_id,action,request)


def result(project_id, job_id):
    if not JOB_ID.fullmatch(job_id):
        raise FileNotFoundError("Workspace result not found")
    job = jobs.get(job_id)
    if job["project_id"]!=project_id or job["kind"] not in KINDS:
        raise FileNotFoundError("Workspace result not found")
    if job["state"]!="complete":
        return {"state":job["state"],"progress":job["progress"],"message":job["message"]}
    payload = core.read_json(storage(project_id,job_id)/"result.json")
    if not isinstance(payload,dict):
        raise FileNotFoundError("Workspace result not found")
    return {"state":"complete",**payload}


def file(project_id, job_id):
    info = result(project_id,job_id)
    if info["state"]!="complete":
        raise FileNotFoundError("Workspace result not found")
    name = info.get("proxy")
    if name and not re.fullmatch(r"[a-f0-9]{24}",name):
        raise FileNotFoundError("Workspace result not found")
    root = storage(project_id,"source" if name else job_id)
    filename = "review-repaired.mp4" if info.get("qa",{}).get("automatic_repair_frames") else "review.mp4"
    path = root/(name+".mp4" if name else filename)
    if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(root.resolve()):
        raise FileNotFoundError("Workspace result not found")
    return path


def caption_file(project_id, job_id, extension):
    if extension not in {"vtt","srt"} or not result(project_id,job_id).get("qa",{}).get("captions"):
        raise FileNotFoundError("There are no captions for this render")
    root = storage(project_id,job_id)
    path = root/("captions."+extension)
    if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
        raise FileNotFoundError("There are no captions for this render")
    return path


def execute(job, payload, progress, stopped):
    project_id, action, job_id = job["project_id"],job["kind"],job["id"]
    while True:
        if stopped():
            raise media.Cancelled()
        okay, reason = resources.can_start_heavy(core.settings().get("mode","balanced"))
        if okay:
            break
        progress(0,reason)
        time.sleep(2)
    directory = storage(project_id,job_id)
    project = core.project(project_id)
    assets = {asset["id"]:asset for asset in project["assets"]}
    audio_allowed = approved_audio()
    if action=="source_proxy":
        source = assets.get(payload["asset"])
        if not source:
            raise ValueError("The imported source is missing")
        stream = payload.get("stream",0)
        proxy = cut_playback.proxy(source,storage(project_id,"source"),payload["at"],audio_allowed,progress,stopped,stream=stream)
        peaks = []
        if audio_allowed and source.get("media",{}).get("audio_streams"):
            start,duration = proxy["start"],proxy["duration"]
            peaks = core.file_metadata(Path(source["path"]),f"waveform-v1:{stream}:{start}:{duration}",
                                       lambda path:cut_playback.waveform(path,start,duration,stream=stream))
        has_signal = bool(peaks and any(p != 0 for p in peaks))
        data = {"proxy":proxy["id"],"start":proxy["start"],"duration":proxy["duration"],"peaks":peaks,"has_signal":has_signal}
    else:
        from . import cut_model, draft_audio, draft_repair, music
        cut = payload["cut"]
        linked = []
        if audio_allowed and payload.get("follow_picture_audio") and not any(
                track["kind"]=="audio" and track["clips"] for track in cut["tracks"]):
            linked = draft_audio.aligned_stems(project,cut)
            linked += draft_audio.embedded_tracks(project,cut,{track["role"] for track in linked})
            cut = {**cut,"tracks":[*cut["tracks"],*linked]}
        creator_takes,narration,voice_notes = {},[],[]
        if payload.get("include_narration"):
            creator_takes,narration,voice_notes = draft_audio.creator_narration(project,cut)
            assets.update(creator_takes)
            cut = {**cut,"tracks":[*cut["tracks"],*narration]}
        music_project = None
        if payload.get("mix_approved_music"):
            music_project = {**project,"music_enabled":True}
            music_project.pop("music_credit",None)
            selected = music.choose(music_project,cut_model.draft_review(cut)["duration_frames"]/cut["fps"])
            if not selected:
                raise ValueError("Approve an eligible local track for YouTube in Music Library first")
            music_project["_workspace_track_id"] = selected["id"]
        report = cut_playback.render(cut,assets,directory,preview=action=="draft_preview",
                                     audio_allowed=audio_allowed,progress=progress,stopped=stopped,
                                     music_project=music_project,creator_takes=creator_takes)
        revision = payload["revision"]
        repaired = draft_repair.trim_holds(cut,report["freeze_ranges"]) if not (linked or narration or payload.get("experiment")) else None
        if repaired:
            progress(.94,"Checking a bounded frozen-footage repair")
            try:
                with tempfile.TemporaryDirectory(prefix="hold-review-",dir=directory) as working:
                    location = Path(working)
                    trial = cut_playback.render(repaired,assets,location,preview=action=="draft_preview",
                                                audio_allowed=audio_allowed,progress=lambda *_:None,stopped=stopped,
                                                music_project=dict(music_project) if music_project else None,
                                                record_music_usage=False)
                    if trial["frozen_seconds"]<report["frozen_seconds"] and not trial["black_intervals"]:
                        os.replace(location/"review.mp4",directory/"review-repaired.mp4")
                        revised = cut_drafts.update(project_id,payload["kind"],{"revision":revision},repaired=repaired)
                        trial["automatic_repair_frames"] = repaired["automatic_repair_frames"]
                        report,revision = trial,revised["revision"]
                        core.atomic_json(directory/"qa.json",report)
            except cut_drafts.DraftConflict:
                report["technical_warnings"].append("The draft changed during automatic repair. This export uses the original revision.")
            except (OSError,RuntimeError,ValueError):
                report["technical_warnings"].append("The bounded repair could not be applied. Review the original export.")
        report["technical_warnings"].extend(voice_notes)
        report["creator_takes"] = len(creator_takes)
        report["linked_stem_tracks"] = [track["id"] for track in linked]
        if payload.get("follow_picture_audio") and not linked and not report["audio_clips"]:
            report["technical_warnings"].append("No permitted OBS stem covered this draft")
        data = {"revision":revision,"qa":report}
    core.atomic_json(directory/"result.json",data)
    return "Source proxy ready" if action=="source_proxy" else "Edited timeline passed export validation"


def stem_position(project_id, asset_id, picture_id, source_at, edit_at):
    """Return a preview of an OBS timestamp/correlation map without modifying a draft."""
    if any(type(value) not in (int,float) or not 0<=value<24*3600 for value in (source_at,edit_at)):
        raise ValueError("Source and edit positions must be finite nonnegative seconds")
    project = core.project(project_id)
    assets = {asset["id"]:asset for asset in project["assets"]}
    source,picture = assets.get(asset_id),assets.get(picture_id)
    if not source or not picture or source.get("kind")!="audio" or picture.get("kind")!="video":
        raise ValueError("Select an imported OBS audio stem and picture source")
    offset = core.recording_offset(source,picture)
    if offset is None:
        raise ValueError("Set recording start timestamps before aligning the stem")
    cached = project.get("audio_sync",{}).get(source["id"]+":"+picture["id"],{})
    method = "OBS recording start timestamps"
    adjustment = cached.get("offset")
    if (cached.get("timestamp_offset")==offset and type(adjustment) in (int,float)
            and -24*3600 < adjustment < 24*3600):
        offset = adjustment
        method = cached.get("method",method)
    at = edit_at+offset-source_at
    return {"source_in":max(0,-at),"edit_at":max(0,at),"method":method}
