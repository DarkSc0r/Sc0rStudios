"""Combine proxy evidence with marks and commentary, then review bounded native frames."""
from __future__ import annotations

from collections import Counter
from pathlib import Path
import subprocess
import time

from . import core, event_sequences, footage_index, local_ai, media, sequence_intelligence, temporal_events

REVIEW_LIMIT = 12
MIN_REVIEW_SEPARATION = 32



def record_temporal_lead(clip, observation):
    """Retain timestamped visual suggestions separately from confirmed evidence."""
    lead = {"id": observation["id"], "at": observation["at"],
            "subject": observation["subject"], "kind": observation["kind"],
            "selection": observation["selection"]}
    existing = clip.setdefault("temporal_leads", [])
    if len(existing) >= 8 or any(row["id"] == lead["id"] for row in existing):
        return
    existing.append(lead)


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
    accepted = []
    failures = 0
    structural_reviews_left = 3
    ledger = []
    for lead in leads:
        asset = assets[lead["asset_id"]]
        ledger.append({
            "id": core.candidate_id(asset, lead["at"], lead["at"], "temporal lead"),
            "asset_id": asset["id"], "source": asset["name"], "at": lead["at"],
            "signal": lead["signal"], "strength": lead["strength"],
            "discovery": "adaptive rescan" if lead.get("dense") else "recording index",
            "refines_at": lead.get("refines_at"), "selection": "pending",
            "discovery_region": lead.get("region_name"),
        })
    report["discovery"] = ledger
    loaded_before = {model}
    if model:
        try:
            loaded_before = {item.get("name") for item in local_ai._request("/api/ps").get("models", [])}
        except (OSError, ValueError, RuntimeError):
            pass
    try:
        for row in ledger:
            if stopped():
                raise media.Cancelled()
            if not model:
                row["reason"] = "Local semantic review unavailable"
                continue
            asset = assets[row["asset_id"]]
            second = row["at"]
            report["reviewed_windows"] += 1
            progress(report["reviewed_windows"] / len(ledger), "Comparing before, during and after gameplay")
            radius = 2 if row["discovery"] == "adaptive rescan" else 11
            observation = None
            try:
                observation = temporal_events.review(
                    Path(asset["path"]), asset["id"], second, cache_dir, model, radius=radius)
                if (structural_reviews_left and observation["selection"] == "review"
                        and observation.get("kind") in {"automation", "construction", "operation"}):
                    structural_reviews_left -= 1
                    structure = temporal_events.review(
                        Path(asset["path"]), asset["id"], second, cache_dir, model,
                        radius=11, work_only=True)
                    row["structural_rescan"] = structure
                    if structure["selection"] == "supporting_clip":
                        row["initial_observation"] = observation
                        observation = structure
            except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
                if isinstance(error, media.Cancelled):
                    raise
                if observation is None:
                    row.update(selection="error", reason="Local temporal comparison failed")
                else:
                    row.update(observation, structural_rescan_status="interrupted")
                failures += 1
                resource_issue = "memory" in str(error).casefold()
                report["vision_issue"] = "Resources unavailable" if resource_issue else "Frame or model response failed"
                if resource_issue or failures >= 2:
                    break
                continue
            row.update(observation)
            supported = row["selection"] in {"supporting_clip", "outcome_to_review"}
            report["events"].append({**row, "corroborated": supported, "human_verified": False})
            if not supported:
                continue
            nearby = [clip for clip in candidates if clip["asset_id"] == asset["id"]
                      and clip["confidence"] >= .55 and clip["start"] <= second <= clip["end"]]
            if nearby:
                for clip in nearby:
                    record_temporal_lead(clip,row)
                continue
            if any(clip["asset_id"] == asset["id"] and clip["start"]-5 <= second <= clip["end"]+5
                   for clip in accepted):
                continue
            start = round(max(0, second - 11), 3)
            end = round(min(indexes[asset["id"]]["duration"], second + 13), 3)
            accepted.append({
                "id": core.candidate_id(asset, start, end, row["id"]), "asset_id": asset["id"],
                "start": start, "end": end, "label": f"{row['kind'].capitalize()} clip to review",
                "visual_subject": row["subject"], "score": .76, "confidence": .60,
                "event_kind": row["kind"], "corroborated": True, "requires_visual_review": True,
                "format": "episode", "marker": None, "temporal_lead": row["id"],
                "evidence": ["The local model proposed a visible change across three phases. "
                             "Verify the source before writing a factual claim."],
            })
            record_temporal_lead(accepted[-1],row)
    finally:
        if model and model not in loaded_before:
            local_ai.unload(model)
    for row in ledger:
        if row["selection"] == "pending":
            row.setdefault("reason", "Review paused after a local model failure")
        if row["selection"] not in {"supporting_clip", "outcome_to_review"}:
            report["rejected"].append({key: row[key] for key in ("source", "at", "signal", "reason")})
    report["corroborated_events"] = sum(event["corroborated"] for event in report["events"])
    report["sequence_supported_clips"] = len(accepted)
    report["sequence_gate_rejections"] = sum(row["selection"] in {"review", "no_change"} for row in ledger)
    report["selection_counts"] = dict(Counter(row["selection"] for row in ledger))
    report["structural_review_attempts"] = 3 - structural_reviews_left
    context,measurements = sequence_intelligence.context_candidates(indexes,assets,windows,candidates+accepted)
    report["context_sequences"] = measurements
    report["context_selected"] = len(context)
    report["context_rejected"] = sum(not row["selected"] for row in measurements)
    report["rejected"].extend({"source": assets[row["asset_id"]]["name"],"at":row["start"],
                                "signal":"visual sequence","reason":row["reason"]} for row in measurements if not row["selected"])
    return candidates + accepted + context, report
