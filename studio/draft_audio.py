"""Map source clocks onto the actual visible picture, after timeline edits."""
import math

from . import core, cut_playback, media


def aligned_stems(project, cut):
    sources = {asset["id"]:asset for asset in project["assets"]}
    fps = cut["fps"]
    spans,_ = cut_playback.picture_spans(cut)
    tracks = []
    for role,gain in (("microphone",-2),("game_audio",-14)):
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
            tracks.append({"id":"linked-"+role,"kind":"audio","gain_db":gain,"clips":clips})
    return tracks


def creator_narration(project,cut):
    """Map recorded takes by candidate ID. A take too long for its edited shot stays pending."""
    if not any(block.get("recording") for block in project.get("voice_blocks",[])):
        return {},[],[]
    folder = core.project_path(project["id"])/"Voiceovers"
    if folder.resolve()!=folder.parent.resolve()/"Voiceovers":
        raise ValueError("Linked voiceover storage cannot be mixed")
    fps = cut["fps"]
    spans,_ = cut_playback.picture_spans(cut)
    inputs,clips,warnings = {},[],[]
    for index,block in enumerate(project.get("voice_blocks",[])):
        candidate = block.get("candidate_id")
        if not candidate:
            continue
        matching = [span for span in spans if span.get("candidate_id")==candidate and span.get("rate",1)==1]
        if not matching:
            continue
        recording = media.voice_file(project,block)
        if not recording:
            continue
        info = core.file_metadata(recording,"probe",core.probe)
        frames = math.floor(info["duration"]*fps)
        span = max(matching,key=lambda item:item["end"]-item["start"])
        lead = fps//5
        if not info.get("audio_streams") or frames<1 or frames>span["end"]-span["start"]-lead:
            warnings.append("A recorded take no longer fits its visible shot. Extend the shot or record a shorter take.")
            continue
        key = f"creator-voice-{index}"
        inputs[key] = {"id":key,"path":str(recording),"kind":"audio","media":info}
        clips.append({"id":key,"asset":key,"at":span["start"]+lead,"in":0,"out":frames,"creator_voice":True})
    track = [{"id":"creator-narration","kind":"audio","clips":clips}] if clips else []
    return inputs,track,list(dict.fromkeys(warnings))
