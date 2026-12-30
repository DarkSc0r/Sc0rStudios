"""Localized source and export quality measurements for evidence-backed edits."""
from __future__ import annotations

import hashlib
import math
from pathlib import Path
import re
import subprocess
import tempfile
import time

from . import core


def intervals(log, kind, duration):
    """Read complete and open FFmpeg detector ranges and clamp them to the clip."""
    message=re.compile(rf"\b{kind}_(start|end):\s*(-?\d+(?:\.\d+)?)")
    opened=None
    result=[]
    for edge,value in message.findall(log):
        at=max(0,min(duration,float(value)))
        if edge=="start":
            opened=at
        elif opened is not None:
            if at>opened:
                result.append([round(opened,4),round(at,4)])
            opened=None
    if opened is not None and duration>opened:
        result.append([round(opened,4),round(duration,4)])
    return result


def av_alignment(info):
    def measured(field):
        value = info.get(field)
        return value if type(value) in (int,float) and math.isfinite(value) else None

    video=measured("video_start")
    audio=measured("audio_start")
    vlength=measured("video_duration")
    alength=measured("audio_duration")
    start = audio-video if video is not None and audio is not None else None
    end = start+alength-vlength if all(t is not None for t in (start,vlength,alength)) else None
    return {"start_delta_seconds":round(start,4) if start is not None else None,
            "end_delta_seconds":round(end,4) if end is not None else None,
            "measurement_complete":start is not None and end is not None,
            "largest_boundary_delta_ms":round(max((abs(t) for t in (start,end) if t is not None),default=0)*1000,2),
            "timing_warning":any(t is not None and abs(t)>.12 for t in (start,end))}


def timeline_concerns(plan):
    prior_end={}
    concerns=[]
    cursor=0.0
    for number,segment in enumerate(plan.get("segments",[]),1):
        start,end=segment.get("start"),segment.get("end")
        asset=segment.get("asset_id")
        if (not isinstance(asset,str) or not all(type(value) in (int,float) and math.isfinite(value)
                                                 for value in (start,end)) or not 0 <= start < end):
            concerns.append({"clip":number,"reason":"Invalid original source range"})
            continue
        if end-start<2:
            concerns.append({"clip":number,"reason":"Very short cut needs continuity review"})
        if start<prior_end.get(asset,start)-.05:
            concerns.append({"clip":number,"reason":"An original source interval is replayed or out of order",
                             "overlap_seconds":round(prior_end[asset]-start,3)})
        if abs(segment.get("timeline_start",cursor)-cursor)>.10:
            concerns.append({"clip":number,"reason":"Timeline has an unintended gap or overlap"})
        cursor+=end-start
        prior_end[asset]=max(end,prior_end.get(asset,end))
    return concerns


def source_freezes(source, start, end, cache_dir, stopped, *, portrait=False):
    from .media import Cancelled
    stamp=source.stat()
    token=hashlib.sha256(repr((str(source.resolve()),stamp.st_size,stamp.st_mtime_ns,start,end,
                              str(core.FFMPEG),"portrait-freeze-v1" if portrait else "rough-freeze-v1")).encode("utf8")).hexdigest()[:32]
    result_path=cache_dir/(token+".json")
    cached=core.read_json(result_path)
    if isinstance(cached,list):
        return cached
    cache_dir.mkdir(parents=True,exist_ok=True)
    dims=(540,960) if portrait else (640,360)
    width,height=dims
    filters=(f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
             f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=0x303030,fps=30,freezedetect=n=-50dB:d=3")
    args=[str(core.FFMPEG),"-nostdin","-hide_banner","-nostats","-ss",str(start),"-threads","2",
          "-t",str(end-start),"-i",str(source),"-map","0:v:0","-an","-sn","-dn","-filter_threads","1",
          "-vf",filters,"-f","null","-"]
    with tempfile.TemporaryFile() as notes:
        proc=subprocess.Popen(args,stdout=subprocess.DEVNULL,stderr=notes,
                              creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        limit=time.monotonic()+65
        try:
            while proc.poll() is None:
                if stopped():
                    raise Cancelled()
                if time.monotonic()>=limit:
                    raise TimeoutError("Source freeze scan timed out")
                time.sleep(.15)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        if proc.returncode:
            raise RuntimeError("Source freeze scan could not decode the candidate")
        notes.seek(0)
        log=notes.read(750000).decode("utf8","replace")
    current=source.stat()
    if (current.st_size,current.st_mtime_ns)!=(stamp.st_size,stamp.st_mtime_ns):
        raise ValueError("Recording changed during quality analysis")
    result=[[round(start+a,4),round(start+b,4)] for a,b in intervals(log,"freeze",end-start)]
    core.atomic_json(result_path,result)
    return result


def active_parts(start,end,stalls,pivot=None, *, minimum=3.0):
    """Remove long holds, keeping a small lead and exit and preserving a marked moment."""
    if not (math.isfinite(start) and math.isfinite(end) and end>start):
        raise ValueError("Candidate range must be positive and finite")
    ranges=[]
    merged=[]
    for left,right in sorted(stalls):
        if merged and left<=merged[-1][1]:
            merged[-1]=(merged[-1][0],max(right,merged[-1][1]))
        else:
            merged.append((left,right))
    cursor=start
    for left,right in merged:
        if right-left < 3 or (pivot is not None and left-.30<=pivot<=right+.30):
            continue
        cut_start=max(cursor,left+.33)
        cut_end=min(end,right-.20)
        if cut_start>=cut_end:
            continue
        if cut_start>cursor:
            ranges.append((cursor,cut_start))
        cursor=cut_end
    if cursor<end:
        ranges.append((cursor,end))
    if cursor==start and len(ranges)==1:
        return ranges
    return [(a,b) for a,b in ranges if b-a>=minimum or
            (pivot is not None and a<=pivot<=b and b-a>=1.5)]


def repair_candidates(data, candidates, cache_dir, stopped, progress=lambda *_:None):
    from . import event_sequences, media
    assets={asset["id"]:asset for asset in data["assets"]}
    selected=sorted((clip for clip in candidates if clip.get("confidence",0)>=.55
                     and 8<=clip["end"]-clip["start"]<=70
                     and "commentary" not in event_sequences.evidence_sources(clip)),
                    key=lambda clip:-clip["score"])[:12]
    scans={clip["id"] for clip in selected}
    proof,output=[],[]
    for clip in candidates:
        if clip["id"] not in scans:
            output.append(clip)
            continue
        if stopped():
            raise media.Cancelled()
        asset=assets[clip["asset_id"]]
        start,end=clip["start"],clip["end"]
        try:
            stalls=source_freezes(Path(asset["path"]),start,end,cache_dir,stopped)
        except (OSError,RuntimeError,ValueError):
            proof.append({"candidate_id":clip["id"],"asset_id":clip["asset_id"],"status":"source check unavailable"})
            output.append(clip)
            continue
        pivot=event_sequences.marker_pivot(clip) if clip.get("marker") else None
        parts=active_parts(start,end,stalls,pivot)
        if clip["format"]=="short" and parts:
            parts=[max(parts,key=lambda row:(pivot is not None and row[0]<=pivot<=row[1],row[1]-row[0]))]
        if parts==[(start,end)] or not parts or (pivot is not None and not any(a<=pivot<=b for a,b in parts)):
            output.append(clip)
            if stalls:
                proof.append({"candidate_id":clip["id"],"status":"review retained holds","source_ranges":stalls})
            continue
        main=next((index for index,(a,b) in enumerate(parts) if pivot is not None and a<=pivot<=b),0)
        family=clip.get("edit_family") or clip["id"]
        for index,(a,b) in enumerate(parts):
            evidence=[*clip.get("evidence",[]),"Source-level still intervals removed before the edit."]
            marker=clip.get("marker") if index==main else None
            output.append({**clip,"id":core.candidate_id(asset,a,b,clip["label"]),
                           "start":round(a,3),"end":round(b,3),"marker":marker,"edit_family":family,
                           "continuation":index!=main,"evidence":evidence,
                           "label":clip["label"] if index==main else "Continuation of "+clip["label"]})
        proof.append({"candidate_id":clip["id"],"status":"trimmed source holds","source_ranges":stalls,
                      "removed_seconds":round(end-start-sum(b-a for a,b in parts),3)})
        progress(1,"Checking source-backed cuts for frozen footage")
    return output,proof
