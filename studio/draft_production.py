"""Select evidence for editable drafts without promoting uncertain footage to fact."""
import math
import re

from . import media

KINDS = ("episode", "short", "short-2", "short-3")


def valid_range(row, assets):
    if not isinstance(row,dict) or not isinstance(row.get("asset_id"),str):
        return False
    asset = assets.get(row["asset_id"])
    if not asset or asset.get("kind")!="video":
        return False
    metadata = asset.get("media")
    duration = metadata.get("duration") if isinstance(metadata,dict) else None
    start,end = row.get("start"),row.get("end")
    return (all(type(value) in (int,float) and math.isfinite(value) for value in (start,end,duration)) and
            0 <= start < end <= duration)


def draft_candidates(data, found):
    assets = {asset["id"]:asset for asset in data["assets"]}
    eligible = [row for row in found if valid_range(row,assets) and
                isinstance(row.get("id"),str) and re.fullmatch("[a-zA-Z0-9_-]{1,64}",row["id"])]
    shorts = {row["id"]:index+1 for index,row in enumerate(media.short_candidates(eligible,data))}
    items = []
    for row in sorted(eligible,key=lambda item:shorts.get(item["id"],999))[:120]:
        asset = assets[row["asset_id"]]
        items.append({"id":row["id"],"asset_id":row["asset_id"],"source":asset.get("name","Recording"),
                      "start":row["start"],"end":row["end"],"label":str(row.get("label") or "Review footage")[:130],
                      "review":bool(row.get("requires_visual_review", True)),
                      "short_rank":shorts.get(row["id"]),"evidence":row.get("evidence",[])[:4]})
    return sorted(items,key=lambda item:(item["short_rank"] is None,item["short_rank"] or 0))


def seed_short(project, found, seed, native=False):
    assets = {asset["id"]:asset for asset in project["assets"]}
    selected = next((row for row in found if isinstance(row,dict) and row.get("id")==seed),None)
    if not valid_range(selected,assets):
        raise ValueError("Choose an available Shorts candidate")
    source = assets[selected["asset_id"]]
    start = selected["start"]
    duration = min(selected["end"]-start,60)
    if native:
        source,start = media.short_picture(project,source,start,duration)
    return {"segments":[{**selected,"asset_id":source["id"],"start":start,"end":start+duration,"timeline_start":0}]}


def place_hook(plan, eligible, *, protected=()):
    """Open with one distinct marked or confirmed moment and keep the remaining chronology."""
    if len(plan["segments"]) < 3:
        return
    indexed = {item["id"]:item for item in eligible}
    segments = plan["segments"]
    last_by_recording = {}
    for item in segments:
        key = item.get("asset_id")
        last_by_recording[key] = max(item["end"],last_by_recording.get(key,0))
    def ending(segment):
        if segment["candidate_id"] in protected:
            return False
        label = segment["label"].casefold()
        return (any(text in label for text in ("episode ending","end of episode","outro","closing"))
                and last_by_recording[segment.get("asset_id")]-segment["end"]<=45)
    hook = next((item for item in segments[1:] if item["candidate_id"] not in protected and not ending(item) and
                 not item.get("requires_visual_review",True) and
                 indexed.get(item["candidate_id"],{}).get("marker") and
                 indexed[item["candidate_id"]].get("format")=="short"),None)
    normal = [item for item in segments if item is not hook and not ending(item)]
    closing = [item for item in segments if item is not hook and ending(item)]
    if not normal:
        return
    segments[:] = ([hook] if hook else []) + normal + closing
    cursor = 0
    for item in segments:
        item["timeline_start"] = round(cursor,3)
        cursor += item["end"]-item["start"]
