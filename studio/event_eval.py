"""Local event evaluation with explicit annotation provenance."""
from __future__ import annotations

import math


def creator_anchors(markers):
    """Preserve authored InfoWriter positives without inferring unmarked negatives."""
    labels=[]
    for marker in markers:
        at=marker.get("offset")
        if (marker.get("kind") == "HOTKEY" and marker.get("asset_id")
                and isinstance(at,(int,float)) and math.isfinite(at) and at>=0
                and marker.get("confidence",0)>=.8):
            labels.append({"asset_id":marker["asset_id"],"start":at,"end":at,
                           "label":marker["label"],"annotation_source":"creator InfoWriter hotkey"})
    return {"schema_version":1,"annotation_type":"creator editorial anchors",
            "scope_exhaustive":False,"labels":labels}


def measured_events(dataset,predictions, *, tolerance=20.0, classify=False):
    """One prediction can match one authored label and vice versa."""
    if not math.isfinite(tolerance) or tolerance<0:
        raise ValueError("Evaluation tolerance must be nonnegative and finite")
    labels=dataset["labels"]
    if len(labels)>500 or len(predictions)>20000:
        raise ValueError("Evaluate one annotated span at a time with up to 500 labels and 20,000 predictions")
    points=[]
    for index,prediction in enumerate(predictions):
        at=prediction["at"]
        if not isinstance(at,(int,float)) or not math.isfinite(at) or at<0:
            raise ValueError("Prediction time must be nonnegative and finite")
        points.append((index,prediction["asset_id"],at,prediction.get("event_kind")))
    reachable=[]
    for item in labels:
        start,end=item["start"],item["end"]
        if not all(isinstance(t,(int,float)) and math.isfinite(t) for t in (start,end)) or not 0<=start<=end:
            raise ValueError("Annotation time range must be ordered and finite")
        if classify and not item.get("event_kind"):
            raise ValueError("Classification scoring requires explicit event classes on each label")
        near=[(max(start-at,at-end,0),index) for index,asset_id,at,kind in points
              if asset_id==item["asset_id"] and start-tolerance<=at<=end+tolerance
              and (not classify or kind==item["event_kind"])]
        reachable.append([index for _,index in sorted(near)])
    assigned={}
    def assign(label,seen):
        for index in reachable[label]:
            if index in seen:
                continue
            seen.add(index)
            if index not in assigned or assign(assigned[index],seen):
                assigned[index]=label
                return True
        return False
    for label in sorted(range(len(labels)),key=lambda item:len(reachable[item])):
        assign(label,set())
    matched=len(assigned)
    errors=[]
    for point,label in assigned.items():
        item=labels[label]
        at=points[point][2]
        errors.append(max(item["start"]-at,at-item["end"],0))
    coverage=round(matched/len(labels),4) if labels else None
    exhaustive=dataset.get("scope_exhaustive") is True
    return {"annotation_type":dataset["annotation_type"],"label_count":len(labels),"prediction_count":len(points),
            "matched_labels":matched,"label_coverage":coverage,"tolerance_seconds":tolerance,
            "matched_mean_error_seconds":round(sum(errors)/matched,3) if matched else None,
            "minimum_error_seconds":round(min(errors),3) if errors else None,
            "maximum_error_seconds":round(max(errors),3) if errors else None,
            "precision":round(matched/len(points),4) if points and exhaustive else None,
            "recall":coverage if exhaustive else None,
            "unmatched_predictions":len(points)-matched,"class_scored":classify}
