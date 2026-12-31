"""Conservative repairs for automatic, picture-only review drafts."""
from copy import deepcopy
import math

from . import cut_model


def trim_holds(cut, ranges):
    if not cut.get("automatic") or len(cut["tracks"])!=1 or cut_model.draft_review(cut)["picture_gaps"]:
        return None
    track = cut["tracks"][0]
    if track["kind"]!="picture" or track.get("locked") or any(clip.get("caption") or clip.get("callout") or clip.get("preserve_hold") or clip.get("rate",1)!=1 for clip in track["clips"]):
        return None
    fps = cut["fps"]
    total = cut_model.draft_review(cut)["duration_frames"]
    spans = []
    for start,end in ranges:
        if not all(type(value) in (int,float) and math.isfinite(value) for value in (start,end)):
            continue
        left,right = max(0,round(start*fps)),min(total,round(end*fps))
        if right-left<3*fps:
            continue
        spans.append((left,right))
    compact = []
    for start,end in sorted(spans):
        if compact and compact[-1][1]>=start:
            compact[-1] = compact[-1][0],max(compact[-1][1],end)
        else:
            compact.append((start,end))
    removed = sum(end-start for start,end in compact)
    if not removed or removed>min(14*fps,total*.35) or total-removed<8*fps:
        return None
    result = deepcopy(cut)
    cursor = 0
    clips = []
    for original in sorted(track["clips"],key=lambda row:row["at"]):
        opening,finish = cut_model._bounds(original)
        left = opening
        pieces = []
        for start,end in compact:
            if end<=left or start>=finish:
                continue
            if start>left:
                pieces.append((left,start))
            left = min(finish,end)
        if left<finish:
            pieces.append((left,finish))
        for index,(begin,end) in enumerate(pieces):
            piece = {**original,"at":cursor,"in":original["in"]+begin-opening,"out":original["in"]+end-opening}
            if index:
                piece["id"] = f"{original['id'][:56]}-r{index}"
            cursor += end-begin
            clips.append(piece)
    result["tracks"][0]["clips"] = clips
    result["automatic_repair_frames"] = removed
    return result
