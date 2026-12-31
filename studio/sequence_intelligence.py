"""Bounded visual evidence for editable sequences when semantic review is unavailable."""
from collections import Counter

from . import core, visual

# Sample changes above the still/noise floor but below a sustained camera sweep.
MOTION_FLOOR = .018
MOTION_CEILING = .21
MAX_UNMARKED = 5


def visual_phases(times, frames, dimensions):
    """Measure three intervals, retaining timestamps and separating evidence from inference."""
    if len(times) != len(frames) or len(times) < 15 or times[-1]-times[0] < 10:
        return {}
    if any(not (0 < right-left <= 1) for left,right in zip(times,times[1:])):
        return {}
    width,height = dimensions
    left,top,right,bottom = width//5,height//5,4*width//5,4*height//5
    center = [b"".join(frame[row*width+left:row*width+right] for row in range(top,bottom)) for frame in frames]
    boundary = [0,len(frames)//3,2*len(frames)//3,len(frames)]
    representatives = []
    phases = []
    for first,last in zip(boundary,boundary[1:]):
        middle = (first+last)//2
        representatives.append(center[middle])
        changes = [visual.distance(center[index-1],center[index]) for index in range(first+1,last)]
        activity = sum(MOTION_FLOOR <= change <= MOTION_CEILING for change in changes)/len(changes)
        sweeping = sum(change > MOTION_CEILING for change in changes)/len(changes)
        luma = sum(sum(row)/len(row) for row in center[first:last])/(last-first)
        phases.append({"start":times[first],"end":times[last-1],"activity":round(activity,3),
                       "sweeping":round(sweeping,3),"luma":round(luma,1)})
    separation = [visual.distance(representatives[0],representatives[1]),
                  visual.distance(representatives[1],representatives[2]),
                  visual.distance(representatives[0],representatives[2])]
    return {"phases":phases,"separation":[round(distance,4) for distance in separation]}


def context_bounds(index, window):
    """Extend an active edge only across measured active samples from the same recording."""
    start,end = window["start"],window["end"]
    left = [(t,state) for t,state,_ in index["states"] if start-10<=t<start]
    right = [(t,state) for t,state,_ in index["states"] if end<t<=end+10]
    if len(left)>=2 and all(state=="active" for _,state in left):
        start = max(0,left[0][0])
    if len(right)>=2 and all(state=="active" for _,state in right):
        end = min(index["duration"],right[-1][0])
    return round(start,3),round(end,3)


def evaluate(window, index):
    metrics = window.get("visual_sequence",{})
    phases = metrics.get("phases",[])
    separation = metrics.get("separation",[])
    if len(phases)!=3 or len(separation)!=3:
        return "Incomplete frame coverage"
    if any(phase["luma"]<33 for phase in phases):
        return "Dark or obscured phase"
    if sum(phase["activity"]>=.28 for phase in phases)<2 or any(phase["sweeping"]>.45 for phase in phases):
        return "Static or sweeping camera sequence"
    if separation[-1]<.043 or max(separation[:2])<.045:
        return "View returned to a similar state"
    states = Counter(state for second,state,_ in index["states"] if window["start"]<=second<=window["end"])
    if states["recurrent"]>=2 and states["recurrent"]>=states["active"]:
        return "Repeated scene in this recording"
    if not window.get("signals") and separation[-1]<.070:
        return "Weak change without a corroborating interface cue"
    return ""


def context_candidates(indexes, assets, windows, existing):
    candidates,report = [],[]
    for window in windows:
        if window.get("status")!="scanned":
            continue
        key = window["asset_id"]
        index = indexes[key]
        start,end = context_bounds(index,window)
        reason = evaluate(window,index)
        if not reason and any(item["asset_id"]==key and start<item["end"]+3 and end>item["start"]-3
                              for item in [*existing,*candidates] if item.get("confidence",0)>=.55):
            reason = "Overlaps stronger footage or another selected sequence"
        if not reason and len(candidates)>=MAX_UNMARKED:
            reason = "Visual context budget reached"
        entry = {"asset_id":key,"start":start,"end":end,"selected":not reason,
                 "reason":reason or "Distinct phases with a persistent visible change; meaning requires review"}
        report.append(entry)
        if reason:
            continue
        changes = window["visual_sequence"]["separation"]
        short = bool(window.get("signals") and changes[-1]>=.10)
        metadata = {"id":core.candidate_id(assets[key],start,end,"visual sequence"),"asset_id":key,
            "start":start,"end":end,"label":"Unmarked gameplay sequence to review","score":.72 if short else .65,
            "confidence":.57,"visual_context":True,"requires_visual_review":True,"marker":None,
            "format":"short" if short else "episode","sequence_pivot":window["center"],
            "evidence":[entry["reason"]]}
        candidates.append(metadata)
    return candidates,report
