"""Combine proxy evidence with marks and commentary, then review bounded native frames."""
from __future__ import annotations

from collections import Counter
from pathlib import Path
import subprocess
import time

from . import core, event_sequences, footage_index, local_ai, media, visual

REVIEW_LIMIT = 12
MIN_REVIEW_SEPARATION = 32


def source_recordings(data):
    videos = [asset for asset in data["assets"] if asset["kind"] == "video"
              and asset.get("role") not in {"vertical","replay"}
              and asset.get("media",{}).get("duration",0) >= 14]
    primary = [asset for asset in videos if asset.get("role") in {"clean","gameplay","clip"}]
    chosen = {}
    for asset in primary or videos:
        chosen.setdefault(asset.get("fingerprint") or asset["id"],asset)
    return list(chosen.values())


def idle_spans(states):
    """Only flag sustained static intervals, keeping gaps and source edges out of estimates."""
    spans = []
    first, previous = None, None
    for second, activity, _ in states:
        if activity != "still" or (previous is not None and second-previous > footage_index.MAX_GAP_SECONDS):
            if first is not None and previous-first >= 18:
                spans.append((first,previous))
            first = None
        elif first is None and previous is not None:
            first = previous
        previous = second
    if first is not None and previous-first >= 18:
        spans.append((first,previous))
    return spans


def ranked_leads(indexes,candidates, *, limit=REVIEW_LIMIT):
    """Distribute the visual-review budget across timeline regions and distinct cues."""
    queued = []
    kinds = {"persistent corner change":.12,"persistent transition":0}
    for asset_id, index in indexes.items():
        support = [clip for clip in candidates if clip["asset_id"] == asset_id and clip["confidence"] >= .55]
        idle = idle_spans(index["states"])
        for event in index["signals"]:
            at = event["at"]
            if at < 12 or at > index["duration"]-12:
                continue
            if any(start+4 < at < end-4 for start,end in idle):
                continue
            marked = any(clip.get("marker") and clip["start"]-12 <= at <= clip["end"]+12 for clip in support)
            spoken = any(not clip.get("marker") and clip["start"] <= at <= clip["end"] for clip in support)
            recurrence = sum(state=="recurrent" and abs(second-at)<=12 for second,state,_ in index["states"])
            if recurrence >= 2 and not (marked or spoken):
                continue
            score = event["strength"] + kinds.get(event["signal"],0) + .17*marked + .09*spoken
            queued.append((score,asset_id,at,event,marked,spoken))
    selected, buckets, fingerprints = [], set(), set()
    if limit <= 0:
        return selected
    for score,asset_id,second,event,marked,spoken in sorted(queued,key=lambda item:(-item[0],item[1],item[2])):
        region = (asset_id,int(second//240))
        key = (asset_id,event["key"])
        if region in buckets or key in fingerprints or any(lead["asset_id"]==asset_id and
                abs(lead["at"]-second)<MIN_REVIEW_SEPARATION for lead in selected):
            continue
        buckets.add(region)
        fingerprints.add(key)
        selected.append({**event,"asset_id":asset_id,"marked_nearby":marked,"spoken_nearby":spoken})
        if len(selected)>=limit:
            break
    return selected


def index_sources(data,stopped,progress):
    recordings = source_recordings(data)
    indexes, reports = {}, []
    for position, asset in enumerate(recordings):
        if stopped():
            raise media.Cancelled()
        try:
            index,cached = footage_index.index_recording(asset,stopped,
                lambda fraction,message: progress((position+fraction)/len(recordings),message))
        except (OSError,ValueError,RuntimeError) as error:
            if isinstance(error,media.Cancelled):
                raise
            reports.append({"asset_id":asset["id"],"source":asset["name"],
                            "status":"unavailable","reason":str(error)[:180]})
            continue
        indexes[asset["id"]] = index
        reports.append({"asset_id":asset["id"],"source":asset["name"],"status":"indexed",
                        **{key:index[key] for key in ("key","duration","chunks","samples","largest_gap","cadence_coverage","proxy_bytes")},
                        "proxy_signals":len(index["signals"]),"cached":cached,
                        "uncovered_seconds":index.get("uncovered_seconds",0),
                        "oversized_gaps":index.get("oversized_gaps",0),
                        "idle_seconds":round(sum(end-start for start,end in idle_spans(index["states"])),2),
                        "observations":dict(Counter(state for _,state,_ in index["states"]))})
    return indexes,reports


def adaptive_review(assets,indexes,candidates,leads,cache_dir,stopped):
    dense,notes=[],[]
    for window in event_sequences.rescans(indexes,candidates,leads):
        if stopped():
            raise media.Cancelled()
        asset=assets[window["asset_id"]]
        try:
            result=event_sequences.scan_window(asset,window,cache_dir,stopped)
        except (OSError,RuntimeError,ValueError):
            notes.append({**window,"status":"unavailable"})
            continue
        notes.append({**window,"status":"scanned",**result})
        for signal in result["signals"]:
            at=signal["at"]
            if at<3 or at+3>indexes[asset["id"]]["duration"]:
                continue
            dense.append({**signal,"asset_id":asset["id"],"dense":True})
    appended=[]
    refined=set()
    for lead in sorted(dense,key=lambda item:(-item["strength"],item["asset_id"],item["at"])):
        nearby=[item for item in leads if item["asset_id"]==lead["asset_id"]
                and abs(item["at"]-lead["at"])<7]
        if any(item["asset_id"]==lead["asset_id"] and abs(item["at"]-lead["at"])<7 for item in appended):
            continue
        if nearby:
            at=min(nearby,key=lambda item:abs(item["at"]-lead["at"]))["at"]
            key=(lead["asset_id"],at)
            if key in refined:
                continue
            refined.add(key)
            lead={**lead,"refines_at":at}
        appended.append(lead)
        if len(appended)==3:
            break
    return appended,notes


def inspect(data,indexes,candidates,cache_dir,stopped,progress, *, vision):
    leads=ranked_leads(indexes,candidates)
    report={"ran":True,"windows":len(leads),"indexed_samples":sum(index["samples"] for index in indexes.values()),
            "reviewed_windows":0,"events":[],"rejected":[]}
    assets={asset["id"]:asset for asset in data["assets"]}
    scan_start=time.monotonic()
    added,windows=adaptive_review(assets,indexes,candidates,leads,cache_dir,stopped)
    report["adaptive_scan_seconds"]=round(time.monotonic()-scan_start,3)
    report["adaptive_reused_windows"]=sum(window.get("cached",False) for window in windows)
    report["adaptive_unavailable_windows"]=sum(window["status"]=="unavailable" for window in windows)
    report["adaptive_windows"]=windows
    report["adaptive_leads"]=len(added)
    leads.extend(added)
    report["windows"]=len(leads)
    model=None
    if vision:
        try:
            model=local_ai.vision_model()
        except (OSError,ValueError,RuntimeError):
            pass
    report["vision_status"]="available" if model else "unavailable" if vision else "disabled"
    accepted=[]
    failures=0
    loaded_before = {model}
    if model:
        try:
            loaded_before = {item.get("name") for item in local_ai._request("/api/ps").get("models",[])}
        except (OSError,ValueError,RuntimeError):
            pass
    try:
        for lead in leads:
            if stopped():
                raise media.Cancelled()
            asset=assets[lead["asset_id"]]
            second=lead["at"]
            location={"source":asset["name"],"at":second,"signal":lead["signal"]}
            if "refines_at" in lead:
                location["refines_at"]=lead["refines_at"]
            if not model:
                report["rejected"].append({**location,"reason":"Local semantic review unavailable"})
                continue
            report["reviewed_windows"]+=1
            progress(report["reviewed_windows"]/max(1,len(leads)),"Reviewing indexed gameplay changes")
            source=Path(asset["path"])
            try:
                if lead.get("dense"):
                    first=visual.confirm_progress(source,asset["id"],second,cache_dir,model,spread=1,detail=True)
                    second_view=visual.confirm_progress(source,asset["id"],second,cache_dir,model,spread=2,detail=True) if first else None
                else:
                    first=visual.confirm_progress(source,asset["id"],second,cache_dir,model,detail=True)
                    second_view=visual.confirm_progress(source,asset["id"],second,cache_dir,model,spread=11,detail=True) if first else None
            except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired) as error:
                report["rejected"].append({**location,"reason":"Local visual comparison failed"})
                failures += 1
                resource_issue = "memory" in str(error).casefold()
                report["vision_issue"]="Resources unavailable" if resource_issue else "Frame or model response failed"
                if resource_issue or failures >= 2:
                    break
                continue
            if not first:
                report["rejected"].append({**location,"reason":"No visible gameplay outcome"})
                continue
            corroborated=visual.corroborate(first,second_view)
            report["events"].append({**location,**first,"corroborated":corroborated})
            if not corroborated:
                report["rejected"].append({**location,"reason":"Other frames did not corroborate the event"})
                continue
            nearby=[clip for clip in candidates if clip["asset_id"]==asset["id"] and clip["confidence"]>=.55
                    and clip["start"]<=second<=clip["end"]]
            if nearby:
                for clip in nearby:
                    clip["evidence"].append("Indexed visual cue overlaps this marked or spoken moment; review original frames.")
                continue
            if any(clip["asset_id"]==asset["id"] and clip["start"]-5<=second<=clip["end"]+5
                   for clip in accepted):
                continue
            radius=2 if lead.get("dense") else 11
            try:
                support=visual.confirm_sequence_work(source,asset["id"],second,cache_dir,model,radius=radius)
            except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired):
                report["rejected"].append({**location,"reason":"Four-frame verification unavailable"})
                continue
            report["events"][-1]["sequence_support"]=support
            if not support or (first["kind"]=="quest" and support["status"]!="outcome_visible"):
                report["rejected"].append({**location,"reason":"Four frames do not establish the proposed event"})
                continue
            start,end=round(max(0,second-11),3),round(min(indexes[asset["id"]]["duration"],second+13),3)
            short = first["kind"] in {"quest","automation","discovery"}
            accepted.append({"id":core.candidate_id(asset,start,end,first["subject"]),"asset_id":asset["id"],
                             "start":start,"end":end,"label":f"{first['kind'].capitalize()} clip to review",
                             "visual_subject":first["subject"],"score":.78 if short else .75,
                             "confidence":.64,"event_kind":first["kind"],"corroborated":True,
                             "requires_visual_review":True,"format":"short" if short else "episode","marker":None,
                             "evidence":["The visual model found a matching cue in two time ranges. "
                                         "Check the original footage before writing claims or titles."]})
    finally:
        if model and model not in loaded_before:
            local_ai.unload(model)
    report["corroborated_events"]=sum(event["corroborated"] for event in report["events"])
    report["sequence_supported_clips"]=len(accepted)
    return candidates+accepted,report
