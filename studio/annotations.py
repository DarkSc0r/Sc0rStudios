"""Maintain a local timestamp annotation dataset with explicit review provenance."""
from __future__ import annotations

import math
import re

from . import core,event_eval

KINDS=("quest","construction","automation","discovery","progression","idle","repetitive",
       "interface","false_positive","ordinary")


def seconds(value):
    parts=str(value).strip().split(":")
    if not 1<=len(parts)<=3 or any(not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?",part)
                                   for part in parts):
        raise ValueError("Enter seconds or a timestamp such as 01:02:03.5")
    numbers=[float(part) for part in parts]
    if any(not math.isfinite(number) for number in numbers):
        raise ValueError("Timestamp must be finite")
    if len(numbers)>1 and (any(number>=60 for number in numbers[1:])
                           or any(number!=int(number) for number in numbers[:-1])):
        raise ValueError("Timestamp minutes and seconds must be under 60")
    return round(sum(number*60**index for index,number in enumerate(reversed(numbers))),4)


def add_annotation(dataset, *, asset_id,start,end,kind,note,status,reviewer=None):
    if not isinstance(asset_id,str) or not asset_id.strip():
        raise ValueError("Enter the original recording asset ID")
    left,right=seconds(start),seconds(end)
    if right<left or kind not in KINDS:
        raise ValueError("Use an ascending interval and a supported footage label")
    if status not in {"suggestion","human-confirmed"}:
        raise ValueError("Choose suggestion or human-confirmed")
    if status=="human-confirmed" and (not reviewer or not reviewer.strip()):
        raise ValueError("A human-reviewed annotation needs the reviewer's name")
    items=dataset.setdefault("annotations",[])
    item={"id":max((item["id"] for item in items),default=0)+1,
          "asset_id":asset_id.strip(),"start":left,"end":right,"event_kind":kind,
          "note":str(note).strip(),"status":status}
    if reviewer:
        item["reviewer"]=reviewer.strip()
    items.append(item)
    items.sort(key=lambda row:(row["asset_id"],row["start"],row["id"]))
    return item


def confirm_annotation(dataset,identifier,reviewer, *, kind=None,note=None, story=None, phase=None):
    item=next((item for item in dataset["annotations"] if item["id"]==identifier),None)
    if item is None:
        raise ValueError("Unknown annotation ID")
    if item["status"]!="suggestion":
        raise ValueError("This annotation already has a review record")
    if not reviewer or not reviewer.strip():
        raise ValueError("A human review needs the reviewer's name")
    if kind is not None and kind not in KINDS:
        raise ValueError("Use a supported footage label")
    if story is not None or phase is not None:
        if not story or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}",story) or phase not in {"setup","process","payoff"}:
            raise ValueError("Use a story ID (lowercase letters, digits, underscores or hyphens) and a narrative phase")
        item.update(story=story, phase=phase)
    item["proposal"]={"event_kind":item["event_kind"],"note":item["note"]}
    item.update(status="human-confirmed",reviewer=reviewer.strip())
    if kind is not None:
        item["event_kind"]=kind
    if note is not None:
        item["note"]=note.strip()
    return item


def import_temporal_suggestions(dataset, rows):
    """Keep automated observations separate from human ground truth, including on reimport."""
    known = {item.get("lead_id") for item in dataset.get("annotations", [])}
    imported = []
    aliases = {"operation": "automation", "state_change": "progression", "none": "ordinary"}
    for row in rows:
        key = row["id"]
        if key in known:
            continue
        clock = row.get("frame_times") or [row["at"]]
        if "window_start" in row and "window_end" in row:
            clock = [row["window_start"], row["window_end"]]
        kind = aliases.get(row.get("kind"), row.get("kind"))
        item = add_annotation(
            dataset, asset_id=row["asset_id"], start=min(clock), end=max(clock),
            kind=kind if kind in KINDS else "ordinary", note=row.get("reason", ""),
            status="suggestion",
        )
        item.update(lead_id=key, temporal_observation={
            field: row[field] for field in ("selection", "discovery", "discovery_region", "before", "during", "after", "frame_times")
            if field in row
        })
        imported.append(item)
        known.add(key)
    return imported


def score_confirmed(dataset,predictions, *, tolerance, exhaustive=False):
    labels=[item for item in dataset.get("annotations",[]) if item.get("status")=="human-confirmed"]
    if not labels:
        raise ValueError("No independently confirmed human annotations are available to score")
    scoring={"annotation_type":"human-reviewed timestamp intervals",
             "scope_exhaustive":exhaustive,"labels":labels}
    result=event_eval.measured_events(scoring,predictions,tolerance=tolerance,classify=True)
    result["suggestions_excluded"]=sum(item.get("status")=="suggestion" for item in dataset.get("annotations",[]))
    return result


def confirmed_candidates(dataset, assets):
    """Use explicit human labels as evidence without promoting suggestions or negatives."""
    indexed={asset["id"]:asset for asset in assets if asset["kind"]=="video"}
    candidates=[]
    if not isinstance(dataset,dict):
        return candidates
    for item in dataset.get("annotations",[]):
        if not isinstance(item,dict) or type(item.get("id")) is not int:
            continue
        if (item.get("status")!="human-confirmed" or not str(item.get("reviewer","")).strip()
                or item.get("event_kind") not in {"quest","construction","automation","discovery","progression"}
                or item.get("asset_id") not in indexed):
            continue
        asset=indexed[item["asset_id"]]
        start,end=item.get("start"),item.get("end")
        if (type(start) not in (int,float) or type(end) not in (int,float)
                or not 0<=start<end<=asset.get("media",{}).get("duration",0) or not 3<=end-start<=70):
            continue
        kind=item["event_kind"]
        label=(str(item.get("note") or "").strip() or ("Reviewed "+kind+" event"))[:110]
        candidates.append({"id":core.candidate_id(asset,start,end,label),"asset_id":asset["id"],
                           "start":start,"end":end,"label":label,"score":.95,"confidence":.91,
                           "requires_visual_review":False,"human_annotation":item["id"],"event_kind":kind,
                           "confirmed_observation":str(item.get("note") or "").strip()[:400],
                           "review_story":item.get("story"),"review_phase":item.get("phase"),
                           "format":"episode","marker":None,
                           "evidence":["Source interval and activity were explicitly confirmed by a human editor."]})
    return candidates
