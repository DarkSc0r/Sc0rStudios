"""Measure explicit edit choices and mark estimated observations separately."""
from collections import Counter
from pathlib import Path
import re
from statistics import median

from . import core, cut_model, editorial_knowledge, style_import, style_reference


def section_timing(ranges, duration):
    groups = {"opening":[],"body":[],"closing":[]}
    for start,end in ranges:
        center = (start+end)/2
        group = "opening" if center<duration*.2 else "closing" if center>=duration*.8 else "body"
        groups[group].append(end-start)
    return {key:{"shots":len(values),"median_seconds":round(median(values),3) if values else None}
            for key,values in groups.items()}


def observed_timeline(cut, assets):
    cut_model.validate(cut,assets)
    from .cut_playback import picture_spans
    spans,frames = picture_spans(cut)
    fps = cut["fps"]
    if not frames or not any(span["asset"] for span in spans):
        raise ValueError("The reference needs visible picture")
    picture = [span for span in spans if span["asset"]]
    ranges = [(span["start"]/fps,span["end"]/fps) for span in picture]
    audio = []
    treatments = Counter()
    for track in cut["tracks"]:
        if track["kind"]=="audio":
            audio.append({"role":track.get("role","mixed"),"mute":bool(track.get("muted")),
                          "solo":bool(track.get("solo")),"gain_db":track.get("gain_db",0),
                          "regions":[{"source":clip["asset"],"start":round(clip["at"]/fps,3),
                                      "end":round(cut_model._bounds(clip)[1]/fps,3),
                                      "fade_in":round(clip.get("fade_in",0)/fps,3),
                                      "fade_out":round(clip.get("fade_out",0)/fps,3)}
                                     for clip in track["clips"][:80]]})
        else:
            for clip in track["clips"]:
                for key in ("animate_zoom","caption","dip","callout","dissolve","speech_frames"):
                    if clip.get(key):
                        treatments[key] += 1
                if clip.get("rate",1)!=1:
                    treatments["speed_change"] += 1
    return {"evidence":"observed timeline settings and source times","duration":round(frames/fps,3),
            "median_shot_seconds":round(median(end-start for start,end in ranges),3),
            "timing":section_timing(ranges,frames/fps),
            "shots":[{"source":span["asset"],"source_start":round(span["source"]/fps,3),
                      "source_end":round((span["source"]+span.get("source_frames",span["end"]-span["start"]))/fps,3),
                      "edit_start":round(span["start"]/fps,3),"edit_end":round(span["end"]/fps,3)} for span in picture[:120]],
            "audio":audio,"treatments":dict(treatments),"intent":"unknown"}


def import_timeline(project, payload):
    assets = {row["id"]:row for row in project["assets"]}
    if payload.get("format")=="studio":
        cut = payload.get("timeline")
        if not isinstance(cut,dict):
            raise ValueError("Supply a Studio draft JSON object")
        return observed_timeline(cut.get("cut",cut),assets)
    if payload.get("format")!="edl":
        raise ValueError("Choose a Studio draft or CMX EDL")
    reels = payload.get("reels")
    edl = payload.get("edl")
    if (not isinstance(reels,dict) or len(reels)>120 or not isinstance(edl,str) or len(edl)>40_000 or
            any(not isinstance(source,str) or source not in assets or assets[source]["kind"]!="video"
                for source in reels.values())):
        raise ValueError("Map every EDL reel to an imported video source")
    cuts = style_import.edl_cuts(edl,payload.get("fps",30),{name:{} for name in reels})
    for cut in cuts:
        cut["source"] = reels[cut["source"]]
    duration = max(cut["cut_end"] for cut in cuts)
    measured = style_reference.summarize(duration,{key:row["media"]["duration"] for key,row in assets.items()
                                                    if row["kind"]=="video"},cuts)
    return {**measured,"shots":cuts,"timing":section_timing([(row["cut_start"],row["cut_end"]) for row in cuts],duration),
            "evidence":"observed source mapping and primary picture cuts","audio":None,"intent":"unknown"}


def windows(duration):
    length = min(duration,30)
    starts = sorted({0,max(0,(duration-length)/2),max(0,duration-length)}) if duration>90 else [0]
    return [(start,min(length if duration>90 else duration,duration-start)) for start in starts]


def video_observations(asset, progress, stopped):
    from . import media, resources
    source = Path(asset["path"])
    duration = asset["media"]["duration"]
    if not duration>0:
        raise ValueError("Reference duration is unavailable")
    stamp = source.stat()
    if stamp.st_size != asset["media"]["size"]:
        raise ValueError("The imported reference changed")
    spans,cuts = [],[]
    for index,(start,length) in enumerate(windows(duration)):
        if stopped():
            raise media.Cancelled()
        okay,reason = resources.can_start_heavy(core.settings().get("mode","balanced"))
        if not okay:
            raise ValueError(reason)
        result = core.run_capture([core.FFMPEG,"-v","info","-threads","1","-ss",start,"-t",length,
                                   "-i",source,"-an","-vf","fps=8,scale=320:-2,select='gt(scene,0.32)',showinfo",
                                   "-f","null","-"],timeout=120)
        if result.returncode:
            raise ValueError("Could not inspect the imported reference picture")
        observed = sorted({float(value) for value in re.findall(r"pts_time:([0-9.]+)",result.stderr)
                           if 0<float(value)<length})
        cuts.extend(round(start+second,3) for second in observed)
        points = [0,*observed,length]
        spans.extend((start+left,start+right) for left,right in zip(points,points[1:]))
        progress((index+1)/len(windows(duration)),"Measuring visible cut candidates")
    if stopped():
        raise media.Cancelled()
    after = source.stat()
    if (after.st_size,after.st_mtime_ns)!=(stamp.st_size,stamp.st_mtime_ns):
        raise ValueError("The reference changed during inspection")
    return {"evidence":"estimated scene changes","intent":"unknown",
            "estimated_cuts":cuts,"timing":section_timing(spans,duration),
            "duration":duration,"sampled_seconds":round(sum(length for _,length in windows(duration)),3),
            "audio_streams":asset["media"].get("audio_streams",0),
            "limitations":"A scene change may be a camera move or lighting change. Audio placement and technique intent are unknown."}


def run_reference(project_id,payload,progress,stopped):
    project = core.project(project_id)
    asset = next((row for row in project["assets"] if row["id"]==payload["asset"] and row["kind"]=="video"),None)
    if not asset:
        raise ValueError("Choose an imported video reference")
    observations = video_observations(asset,progress,stopped)
    with core._lock:
        store = editorial_knowledge.read()
        source = {"kind":"finished video","project":project_id,"asset":asset["id"],"label":asset.get("name","Reference")}
        editorial_knowledge.write(editorial_knowledge.add_reference(store,payload["editor"],observations,source=source))
    return "Reference observations are ready for review"
