"""Map source clocks onto the actual visible picture, after timeline edits."""
import math
import re

from . import core, cut_model, cut_playback, media


def source_streams(asset):
    """Detect embedded audio ordinals and recognize explicitly labelled buses."""
    info = asset.get("media") or {}
    roles = {
        "mic":"microphone","microphone":"microphone","voice":"microphone",
        "game":"game_audio","game audio":"game_audio","gameplay":"game_audio","gameplay audio":"game_audio",
        "desktop":"desktop","desktop audio":"desktop","music":"music","narration":"narration",
        "sound effects":"effects","sfx":"effects",
    }
    metadata = {row.get("ordinal"):row for row in info.get("audio_tracks",[])}
    return [{"ordinal":ordinal,"title":title,"role":roles.get(
                 re.sub(r"[_-]+"," ",title).strip().casefold(),"mixed")}
            for ordinal in range(info.get("audio_streams",0))
            for title in [str(metadata.get(ordinal,{}).get("title") or "")]]


def embedded_tracks(project,cut,excluded):
    fps = cut["fps"]
    sources = {asset["id"]:asset for asset in project["assets"]}
    spans,_ = cut_playback.picture_spans(cut)
    tracks = {}
    for index, span in enumerate(spans):
        if not span["asset"] or span.get("rate",1)!=1:
            continue
        streams = source_streams(sources[span["asset"]])
        isolated = [stream for stream in streams if stream["role"]!="mixed"]
        selected = isolated or (streams if len(streams)==1 and not excluded else [])
        seen = set(excluded)
        for stream in selected:
            role = stream["role"]
            if role in seen:
                continue
            seen.add(role)
            source = sources[span["asset"]]
            metadata = (source.get("media") or {}).get("audio_tracks",[])
            track_duration = next((row.get("duration") for row in metadata if row["ordinal"]==stream["ordinal"]),None)
            stop = span["source"]+span["end"]-span["start"]
            if type(track_duration) in (int,float) and math.isfinite(track_duration) and track_duration>0:
                stop = min(stop,math.floor(track_duration*fps))
            if stop<=span["source"]:
                continue
            track = tracks.setdefault(role,{"id":"embedded-"+role,"kind":"audio","role":role,"clips":[]})
            track["clips"].append({"id":f"embedded-{role}-{index}","asset":span["asset"],"stream":stream["ordinal"],
                                  "at":span["start"],"in":span["source"],"out":stop})
    return list(tracks.values())


def aligned_stems(project, cut):
    sources = {asset["id"]:asset for asset in project["assets"]}
    fps = cut["fps"]
    spans,_ = cut_playback.picture_spans(cut)
    tracks = []
    for role,gain in (("microphone",-2),("game_audio",-14),("desktop",-14)):
        candidates = [asset for asset in sources.values() if asset.get("kind")=="audio" and asset.get("role")==role]
        clips = []
        for index,span in enumerate(spans):
            if not span["asset"] or span.get("rate",1)!=1:
                continue
            picture = sources[span["asset"]]
            for stem in candidates:
                offset = core.recording_offset(stem,picture)
                if offset is None:
                    continue
                match = project.get("audio_sync",{}).get(stem["id"]+":"+picture["id"],{})
                cached = match.get("offset")
                if match.get("timestamp_offset")==offset and type(cached) in (int,float) and math.isfinite(cached):
                    offset = cached
                start = span["source"]-round(offset*fps)
                extent = math.floor(stem["media"]["duration"]*fps)
                begin = max(0,-start)
                length = min(span["end"]-span["start"],extent-start)
                if length>begin:
                    clips.append({"id":f"linked-{role}-{index}","asset":stem["id"],"at":span["start"]+begin,
                                  "in":start+begin,"out":start+length})
                    break
        if clips:
            tracks.append({"id":"linked-"+role,"kind":"audio","role":role,"gain_db":gain,"clips":clips})
    return tracks


def creator_narration(project,cut):
    """Map recorded takes by candidate ID. A take too long for its edited shot stays pending."""
    if not any(block.get("recording") for block in project.get("voice_blocks",[])):
        return {},[],[]
    folder = core.project_path(project["id"])/"Voiceovers"
    if folder.resolve()!=folder.parent.resolve()/"Voiceovers":
        raise ValueError("Linked voiceover storage cannot be mixed")
    fps = cut["fps"]
    spans, timeline_end = cut_playback.picture_spans(cut)
    inputs,clips,warnings = {},[],[]
    for index,block in enumerate(project.get("voice_blocks",[])):
        candidate = block.get("candidate_id")
        if not candidate and block.get("timeline_at") is None:
            continue
        matching = [span for span in spans if span.get("candidate_id")==candidate and span.get("rate",1)==1]
        explicit = block.get("timeline_at")
        if not matching and explicit is None:
            continue
        recording = media.voice_file(project,block)
        if not recording:
            continue
        info = core.file_metadata(recording,"probe",core.probe)
        frames = math.floor(info["duration"]*fps)
        span = max(matching,key=lambda item:item["end"]-item["start"],default=None)
        at = round(explicit*fps) if explicit is not None else span["start"]+fps//5
        end = timeline_end if explicit is not None else span["end"]
        room = end-at
        if not info.get("audio_streams") or frames<1 or room<1 or frames/room>1.10:
            warnings.append("A recorded take no longer fits its visible shot. Extend the shot or record a shorter take.")
            continue
        occupy = min(frames,room)
        if any(at < cut_model._bounds(clip)[1] and clip["at"] < at+occupy for clip in clips):
            warnings.append("Two narration takes overlap. Move one take before rendering.")
            continue
        key = f"creator-voice-{index}"
        inputs[key] = {"id":key,"path":str(recording),"kind":"audio","media":info}
        clips.append({"id":key,"asset":key,"at":at,"in":0,"out":frames,"creator_voice":True,
                      **({"voice_tempo":frames/room} if frames>room else {})})
        if frames>room:
            warnings.append("A narration take used pitch-preserving fitting within 10% of its recorded pace.")
    track = [{"id":"creator-narration","kind":"audio","role":"narration","clips":clips}] if clips else []
    return inputs,track,list(dict.fromkeys(warnings))
