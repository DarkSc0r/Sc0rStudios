"""Map source clocks onto the actual visible picture, after timeline edits."""
import math

from . import core, cut_playback


def aligned_stems(project, cut):
    sources = {asset["id"]:asset for asset in project["assets"]}
    fps = cut["fps"]
    spans,_ = cut_playback.picture_spans(cut)
    tracks = []
    for role,gain in (("microphone",-2),("game_audio",-14)):
        candidates = [asset for asset in sources.values() if asset.get("kind")=="audio" and asset.get("role")==role]
        clips = []
        for index,span in enumerate(spans):
            if not span["asset"]:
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
