"""Group timestamped cues and source-backed edits into reviewable gameplay sequences."""
from __future__ import annotations

from collections import defaultdict
import hashlib
import math
from pathlib import Path
import re
import tempfile

from . import core, footage_index, sequence_intelligence

RESCAN_LIMIT = 12
WINDOW_RADIUS = 9
GROUP_GAP = 8
GROUP_MAX_SECONDS = 72
DENSE_DIMENSIONS = (160,90)
PHASES = ("setup", "process", "payoff")


def marker_pivot(clip):
    value = (clip.get("marker") or {}).get("offset")
    if isinstance(value,(int,float)) and clip["start"] <= value <= clip["end"]:
        return float(value)
    return (clip["start"]+clip["end"])/2


def rescans(indexes, candidates, leads, *, limit=RESCAN_LIMIT):
    """Spend a fixed dense-sampling budget on trusted anchors and strong unmarked cues."""
    def chosen(rows):
        for asset_id, second, origin in rows:
            if asset_id not in indexes or not math.isfinite(second):
                continue
            duration=indexes[asset_id]["duration"]
            start,end=round(max(0,second-WINDOW_RADIUS),2),round(min(duration,second+WINDOW_RADIUS),2)
            if end-start < 4:
                continue
            if any(asset_id==window["asset_id"] and start<window["end"] and window["start"]<end
                   for window in selected):
                continue
            if len(selected)>=limit:
                return
            selected.append({"asset_id":asset_id,"center":round(second,2),"start":start,"end":end,"origin":origin})

    selected=[]
    trusted=[clip for clip in candidates if clip["confidence"]>=.55 and evidence_sources(clip)]
    anchored=[]
    for clip in trusted:
        if clip.get("marker"):
            anchored.append((clip["asset_id"],marker_pivot(clip),"creator marker"))
        elif "commentary" in evidence_sources(clip):
            anchored.append((clip["asset_id"],marker_pivot(clip),"commentary"))
    indexed=[(lead["asset_id"],lead["at"],"persistent visual cue") for lead in leads]
    chosen(anchored[:max(1,limit//2)])
    chosen(indexed)
    chosen(anchored)
    return selected


def subject_words(clip):
    text = (clip.get("marker") or {}).get("label") or clip.get("visual_subject") or clip["label"]
    generic = {"short","potential","important","progress","start","setup","process","payoff","automation",
               "showcase","ending","clip","review","quest","complete","building","build","episode"}
    return set(re.findall(r"[a-z0-9]{4,}",text.casefold()))-generic


def interface_excursions(times, frames, dimensions=DENSE_DIMENSIONS):
    """Detect brief text-like overlays using a moving-scene control region."""
    width,height=dimensions
    regions=((1,1,width//4,height//4),(width//3,1,2*width//3,height//3),
             (3*width//4,1,width-1,height//4),(2*width//3,3*height//4,width-1,height-2))
    control=(width//4,height//3,3*width//4,2*height//3)

    def edges(frame, bounds):
        left,top,right,bottom=bounds
        step=max(1,(bottom-top)//12)
        lengths=0
        count=0
        for row in range(top,bottom,step):
            line=frame[row*width+left:row*width+right]
            count+=sum(abs(a-b)>=25 for a,b in zip(line,line[1:]))
            lengths+=len(line)-1
        return count/max(1,lengths)

    background=[edges(frame,control) for frame in frames]
    result=[]
    for position,region in enumerate(regions):
        levels=[edges(frame,region) for frame in frames]
        for index in range(2,len(times)-3):
            local_times=times[index-2:index+4]
            if any(right-left > .8 for left,right in zip(local_times,local_times[1:])):
                continue
            earlier=levels[index-2:index]
            active=levels[index:index+2]
            later=levels[index+2:index+4]
            base=max(earlier+later)
            lift=min(active)-base
            body=abs(sum(background[index:index+2])/2-sum(background[index-2:index])/2)
            if (lift>=.019 and min(active)>base*1.22 and lift>body+.008
                    and abs(sum(earlier)-sum(later))<=.055):
                nearby=next((signal for signal in result if abs(signal["at"]-times[index])<2
                             and signal["region"]==position),None)
                cue={"at":times[index],"end":times[index+2],"signal":"brief interface contrast",
                     "strength":round(lift,4),"region":position,
                     "region_name":("upper left","upper center","upper right","lower right")[position]}
                if not nearby:
                    result.append(cue)
                elif cue["strength"]>nearby["strength"]:
                    nearby.update(cue)
    return result


def scan_window(asset, window, cache_dir, stopped):
    source=Path(asset["path"])
    stamp=source.stat()
    token=hashlib.sha256(f"{source.resolve()}|{stamp.st_size}|{stamp.st_mtime_ns}|{window['start']}|{window['end']}|2fps-hud-sequence-v3"
                         .encode("utf8")).hexdigest()[:28]
    cache=cache_dir/"DenseScans"/(token+".json")
    previous=core.read_json(cache)
    if isinstance(previous,dict) and previous.get("sample_count",0)>0:
        return {**previous,"cached":True}
    cache.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache.parent) as scratch:
        directory=Path(scratch)
        raw,log=directory/"frames.gray",directory/"timing.log"
        times=footage_index.decode(source,window["start"],window["end"],raw,log,stopped,
                                   keyframes=False,sample_rate=2,dimensions=DENSE_DIMENSIONS)
        payload=raw.read_bytes()
    frame_bytes=math.prod(DENSE_DIMENSIONS)
    frames=[payload[at:at+frame_bytes] for at in range(0,len(payload),frame_bytes)]
    after=source.stat()
    if (after.st_size,after.st_mtime_ns)!=(stamp.st_size,stamp.st_mtime_ns):
        raise ValueError("Recording changed during local rescan")
    result={"sample_count":len(times),"signals":interface_excursions(times,frames),
            "visual_sequence":sequence_intelligence.visual_phases(times,frames,DENSE_DIMENSIONS)}
    core.atomic_json(cache,result)
    return {**result,"cached":False}


def evidence_sources(clip):
    sources=[]
    if clip.get("marker"):
        sources.append("creator marker")
    elif clip.get("continuation") and clip.get("edit_family"):
        sources.append("related source range")
    if any(isinstance(text,str) and text.startswith("Transcript:") for text in clip.get("evidence",[])):
        sources.append("commentary")
    if clip.get("human_annotation"):
        sources.append("human annotation")
    if clip.get("requires_visual_review") or clip.get("corroborated"):
        sources.append("visual review")
    return sources


def narrative_phase(clip):
    """Classify explicit editorial cues. A missing phase remains unknown."""
    if clip.get("human_annotation") and clip.get("review_phase") in PHASES:
        return clip["review_phase"]
    label=(clip.get("marker") or {}).get("label")
    label=label.casefold() if isinstance(label,str) else ""
    if any(text in label for text in ("quest complete","milestone achieved","showcase","ending","result","payoff")):
        return "payoff"
    if any(text in label for text in ("setup","intro","planning","start build","prep")):
        return "setup"
    if any(text in label for text in ("progress","automation","building","process","explain")):
        return "process"
    if clip.get("event_kind") in {"build","automation"} and clip.get("corroborated"):
        return "process"
    return "unclassified"


def group_sequences(candidates):
    by_asset=defaultdict(list)
    reviewed=defaultdict(list)
    for clip in candidates:
        if (clip.get("confidence",0)>=.55 and
                0 <= clip["start"] < clip["end"] and evidence_sources(clip)):
            story = clip.get("review_story") if clip.get("human_annotation") else None
            if story and clip.get("review_phase") in PHASES:
                reviewed[clip["asset_id"], story].append(clip)
            else:
                by_asset[clip["asset_id"]].append(clip)
    result=[]
    for asset_id, clips in sorted(by_asset.items()):
        groups=[]
        for clip in sorted(clips,key=lambda item:(item["start"],item["end"],item["id"])):
            previous=groups[-1] if groups else None
            words=subject_words(clip)
            if (not previous or clip["start"]>previous["end"]+GROUP_GAP
                    or clip["end"]-previous["start"]>GROUP_MAX_SECONDS
                    or (clip["start"]>=previous["end"] and words and previous["topics"] and not words & previous["topics"])):
                groups.append({"asset_id":asset_id,"start":clip["start"],"end":clip["end"],
                               "members":[],"topics":set()})
            current=groups[-1]
            current["topics"].update(words)
            current["end"]=max(current["end"],clip["end"])
            current["members"].append({"candidate_id":clip["id"],"phase":narrative_phase(clip),
                                       "start":clip["start"],"end":clip["end"],
                                       "provenance":evidence_sources(clip)})
        for group in groups:
            members=group["members"]
            token=asset_id+":"+":".join(item["candidate_id"] for item in members)
            group["id"]=hashlib.sha256(token.encode("utf8")).hexdigest()[:16]
            group["provenance"]=sorted({source for item in members for source in item["provenance"]})
            group["phases"]=[phase for phase in PHASES if any(item["phase"]==phase for item in members)]
            order=[item["phase"] for item in members]
            group["complete_arc"]=any(phase=="process" and "setup" in order[:index] and "payoff" in order[index+1:]
                                      for index,phase in enumerate(order))
            del group["topics"]
            result.append(group)
    for (asset_id, story), clips in sorted(reviewed.items()):
        members = [dict(candidate_id=clip["id"], phase=clip["review_phase"],
                        start=clip["start"], end=clip["end"], provenance=evidence_sources(clip))
                   for clip in sorted(clips,key=lambda item:(item["start"],item["end"],item["id"]))]
        complete = any(setup["end"] <= process["start"] and process["end"] <= payoff["start"]
                       for setup in members if setup["phase"] == "setup"
                       for process in members if process["phase"] == "process"
                       for payoff in members if payoff["phase"] == "payoff")
        result.append({"id": hashlib.sha256(f"{asset_id}:{story}".encode()).hexdigest()[:16],
                       "asset_id": asset_id, "story": story, "start": members[0]["start"],
                       "end": max(item["end"] for item in members), "members": members,
                       "phases": [phase for phase in PHASES if any(item["phase"] == phase for item in members)],
                       "provenance": sorted({source for item in members for source in item["provenance"]}),
                       "complete_arc": complete})
    return result
