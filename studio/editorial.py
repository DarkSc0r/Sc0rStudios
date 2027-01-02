from __future__ import annotations

import json
import re
from pathlib import Path

from . import core, event_sequences, local_ai, media


def editorial_options(value):
    target = value.get("target_minutes")
    retries = value.get("replan_attempts", 1)
    if target is not None and (type(target) is not int or not 1 <= target <= 60):
        raise ValueError("Set an episode target between 1 and 60 minutes")
    if type(retries) is not int or retries not in (0, 1):
        raise ValueError("Use zero or one automatic planning revision")
    name = value.get("style_editor")
    if name is not None and (not isinstance(name,str) or not name.strip() or len(name)>100):
        raise ValueError("Use a confirmed editor profile name up to 100 characters")
    objective = value.get("objective")
    if objective is not None and (not isinstance(objective,str) or len(objective)>180):
        raise ValueError("Enter an episode objective of up to 180 characters")
    return {"target_minutes":target,"replan_attempts":retries, **({"style_editor":name.strip()} if name else {}),
            **({"objective":objective.strip()} if objective and objective.strip() else {})}


def duration_review(plan):
    usable = [item for item in plan["segments"] if item["confidence"] >= .55]
    seconds = sum(item["end"] - item["start"] for item in usable)
    target = plan["target_seconds"]
    return {"evidence_seconds":round(seconds, 3), "budget_seconds":target,
            "shortfall_seconds":round(max(0,target-seconds),3),
            "target_fill_fraction":round(seconds/target,4) if target else 0,
            "status":("no_qualified_footage" if not usable else
                      "short_on_evidence" if seconds < target * .70 else "within_budget"),
            "needs_visual_review":sum(item["requires_visual_review"] for item in usable),
            "visual_review_seconds":round(sum(item["end"] - item["start"] for item in usable
                                               if item["requires_visual_review"]), 3),
            "non_visual_review_seconds":round(sum(item["end"]-item["start"] for item in usable
                                                 if not item["requires_visual_review"]),3)}


def coverage_alternate(data, candidates, target):
    """Try a bounded evidence-only plan before accepting a shortfall."""
    limit=core.episode_target_seconds(target)
    assets={asset["id"]:asset for asset in data["assets"]}
    pool=[clip for clip in candidates if clip["confidence"]>=.55 and
          0 < clip["end"]-clip["start"] <= limit and clip["asset_id"] in assets][:72]
    variants=[(0.0,0.0,())]
    for candidate in pool:
        length=candidate["end"]-candidate["start"]
        additions=[]
        for used,merit,chosen in variants:
            if used+length>limit or len(chosen)>=24:
                continue
            if any(core.overlapping_candidates(candidate,item,assets) for item in chosen):
                continue
            if candidate.get("corroborated") and any(item.get("corroborated") and
                    (item.get("event_kind"),(item.get("visual_subject") or item["label"]).casefold()) ==
                    (candidate.get("event_kind"),(candidate.get("visual_subject") or candidate["label"]).casefold())
                    for item in chosen):
                continue
            credit=length*candidate["confidence"] + (5 if candidate.get("marker") else 0)
            additions.append((used+length,merit+credit,chosen+(candidate,)))
        variants=sorted([*variants,*additions],key=lambda variant:(-(variant[0]+variant[1]),-len(variant[2])))[:16]
    return core.create_plan(data,list(variants[0][2]),target)


def editorial_trim(clip, limit):
    """Fit creator-marked shots to an approved timing profile without cutting their anchors."""
    if (not clip.get("marker") or clip.get("format")=="short"
            or clip["end"]-clip["start"]<=limit
            or "commentary" in event_sequences.evidence_sources(clip)):
        return clip
    pivot=event_sequences.marker_pivot(clip)
    phase=event_sequences.narrative_phase(clip)
    history={"setup":.68,"process":.45,"payoff":.30}.get(phase,.45)
    start=max(clip["start"],min(clip["end"]-limit,pivot-limit*history))
    return {**clip,"start":round(start,3),"end":round(start+limit,3)}


def arc_review(plan,sequences):
    chosen={segment["candidate_id"] for segment in plan["segments"]}
    grouped=[]
    for sequence in sequences:
        members=[member for member in sequence["members"] if member["candidate_id"] in chosen]
        if not members:
            continue
        phases=[member["phase"] for member in members]
        complete=any(phases[index]=="process" and "setup" in phases[:index] and "payoff" in phases[index+1:]
                     for index in range(len(phases)))
        grouped.append({"id":sequence["id"],"selected_members":len(members),"complete_arc":complete,
                        "phases":[phase for phase in event_sequences.PHASES if phase in phases],
                        "provenance":sorted({tag for member in members for tag in member["provenance"]})})
    return {"groups":grouped,"complete_arcs":sum(item["complete_arc"] for item in grouped),
            "partial_arcs":sum(not item["complete_arc"] and bool(item["phases"]) for item in grouped),
            "payoff_sequences":sum("payoff" in item["phases"] for item in grouped),
            "multi_source_sequences":sum(len(item["provenance"])>1 for item in grouped),
            "visual_only_sequences":sum(item["provenance"]==["visual review"] for item in grouped)}


def transcript_excerpt(line, evidence):
    """Require contiguous source words before displaying an automatically proposed line."""
    def words(text):
        return " " + " ".join(re.findall(r"[\w']+", text.casefold())) + " "

    phrase = words(line)
    return bool(phrase.strip()) and any(
        phrase in words(item.removeprefix("Transcript:"))
        for item in evidence if item.startswith("Transcript:")
    )


def recording_slots(plan, candidates):
    """Give the creator source and edit timecodes, keeping unverified facts out of copy."""
    clips = {clip["id"]: clip for clip in candidates}
    beats = {beat["id"]: beat for beat in plan.get("story_beats", [])}
    slots = []
    for segment in plan["segments"]:
        identifier = segment["candidate_id"]
        clip = clips.get(identifier, {})
        phase = beats.get(identifier, {}).get("phase", "unclassified")
        duration = segment["end"] - segment["start"]
        if duration < 4:
            continue
        seconds = min(12, duration - 1)
        words = int(seconds * 2.2)
        start = segment["timeline_start"] + 0.5
        note = clip.get("confirmed_observation", "") if clip.get("human_annotation") else ""
        draft = segment.get("narration") or note
        if segment.get("requires_visual_review", True) or not isinstance(draft,str) or len(draft.split()) > words:
            draft = ""
        prompt = {
            "setup": "Explain the starting state visible in this clip.",
            "process": "Describe the action viewers can see and why you took it.",
            "payoff": "Describe the visible result you can personally confirm.",
        }.get(phase, "Explain the visible moment in your own words after reviewing the footage.")
        slots.append({
            "candidate_id": identifier, "phase": phase, "asset_id": segment["asset_id"],
            "source_start": segment["start"], "source_end": segment["end"],
            "timeline_start": round(start, 3), "timeline_end": round(start + seconds, 3),
            "word_limit": words, "suggested": draft, "draft_word_count": len(draft.split()), "prompt": prompt,
            "basis": ("transcript draft" if segment.get("narration") else "human annotation")
            if draft else "review prompt",
        })
    return slots


def plan_episode(data: dict, candidates: list[dict], should_cancel, *, connected_draft=False) -> dict:
    series = core.profile_for(data["series_id"])
    preferences = core.accepted_preferences(data["series_id"])
    options = editorial_options(data.get("editorial_options") or {})
    from . import adaptive_editor, contextual_events, creative_brief, editorial_knowledge
    shot_seconds=None
    style={}
    override=creative_brief.validate_overrides(data.get("creative_brief_overrides",{}))
    if override.get("editors"):
        from .style_import import combine_profiles
        style=combine_profiles(override["editors"],approved=True)
        preferences={**preferences,**style["shared_preferences"]}
        shot_seconds=style["measured"].get("median_shot_seconds")
    elif options.get("style_editor"):
        from .style_import import approved_preferences, approved_shot_seconds
        confirmed=approved_preferences(options["style_editor"])
        style={"editors":[options["style_editor"]],"shared_preferences":confirmed,"approved":True}
        preferences = {**preferences, **confirmed}
        shot_seconds=approved_shot_seconds(options["style_editor"])
    target = options["target_minutes"] or preferences.get("episode_duration", "short")
    target = f"{target} min" if isinstance(target, int) else target
    mode = data.get("detected_mode") or data.get("mode", "full_package")
    labels = {"funny": ("funny", "fail"), "progression": ("quest", "progress", "automation", "showcase")}
    if mode in labels:
        filtered = [clip for clip in candidates if any(word in clip["label"].lower()
                                                       for word in labels[mode])]
        if not filtered:
            raise ValueError("No matching marked footage. Import relevant markers or choose another production mode.")
        candidates = filtered
    if mode == "recap" and options["target_minutes"] is None:
        target = "short"
    if mode in {"shorts", "repurpose"}:
        marked = media.short_candidates(candidates, data)
        if not marked:
            raise ValueError("Studio found no short-form candidate from markers, speech or sparse visual screening. Add a Potential Short marker or import a source covering the event.")
        candidates = marked
    link_state=contextual_events.link_history(data)
    original_context=contextual_events.relationships(candidates,data["assets"],link_state)
    confirmed_ids={edge[key] for edge in original_context["cross_recording"]["verified"] for key in ("from","to")}
    brief=creative_brief.generate(data,candidates,core.episode_target_seconds(target),preferences,
                                  style=style,learning=editorial_knowledge.read())
    approved = {row["field"]:row["value"] for row in brief["knowledge"] if row["direction"]=="prefer"}
    shot_seconds = approved.get("shot_seconds",shot_seconds)
    pace = brief["pacing"].casefold()
    if shot_seconds and mode not in {"shorts","repurpose"}:
        candidates=[clip if clip["id"] in confirmed_ids else editorial_trim(clip,shot_seconds) for clip in candidates]
    elif brief["intensity"]=="energetic" or any(word in pace for word in ("fast", "quick", "tight")):
        tightened = []
        for clip in candidates:
            if (clip.get("marker") and clip["id"] not in confirmed_ids and clip.get("format")!="short" and
                    "commentary" not in event_sequences.evidence_sources(clip) and
                    not clip.get("human_annotation")):
                pivot = clip["marker"].get("offset")
                if pivot is not None and clip["start"] <= pivot <= clip["end"]:
                    clip = {**clip, "start": max(clip["start"], pivot - 9),
                            "end": min(clip["end"], pivot + 13)}
            tightened.append(clip)
        candidates = tightened
    objective=options.get("objective","")
    sequences=event_sequences.group_sequences(candidates)
    members={member["candidate_id"]:(sequence,member) for sequence in sequences for member in sequence["members"]}
    candidates,decisions=adaptive_editor.rank(candidates,brief,members,data.get("editorial_feedback",[]))
    context=contextual_events.relationships(candidates,data["assets"],link_state)
    candidates,unrelated=contextual_events.constrain(candidates,context)
    reserved_arc=()
    if mode not in {"shorts","repurpose"}:
        candidates,reserved_arc=contextual_events.reserve_arc(
            candidates,context,core.episode_target_seconds(target),require_cross=connected_draft)
    if connected_draft and not reserved_arc:
        raise ValueError("Confirm two compatible links sharing a subject that fit the episode target")
    plan = core.create_plan(data, candidates, target)
    review = duration_review(plan)
    original_arc=arc_review(plan,sequences)
    if (review["status"] == "short_on_evidence" and len(candidates) > len(plan["segments"])
            and options["replan_attempts"] and mode not in {"shorts", "repurpose"}):
        if should_cancel():
            raise media.Cancelled()
        alternate = coverage_alternate(data, candidates, target)
        revised = duration_review(alternate)
        alternate_arc=arc_review(alternate,sequences)
        alternate_ids = {segment["candidate_id"] for segment in alternate["segments"]}
        adopted = (alternate_ids.issuperset(reserved_arc)
                   and len(alternate["segments"]) >= len(plan["segments"])
                   and revised["evidence_seconds"] > review["evidence_seconds"] + 5
                   and revised["needs_visual_review"] <= review["needs_visual_review"]
                   and alternate_arc["complete_arcs"] >= original_arc["complete_arcs"]
                   and alternate_arc["payoff_sequences"] >= original_arc["payoff_sequences"])
        if adopted:
            plan, review = alternate, revised
        review["automatic_replan"] = "adopted" if adopted else "kept original"
    if mode not in {"shorts","repurpose"}:
        from . import draft_production
        draft_production.place_hook(plan,candidates,protected=reserved_arc)
        contextual_events.preserve_order(plan,reserved_arc)
    from . import creative_review
    removed = creative_review.remove_redundant_context(plan,{asset["id"]:asset for asset in data["assets"]}) if options["replan_attempts"] else []
    if removed:
        review.update(duration_review(plan))
    plan["creative_review"] = creative_review.assess(plan,candidates,removed)
    plan["creative_brief"]=brief
    plan["learned_cut_settings"]={
        **({"duck_music":approved["duck_music"]} if "duck_music" in approved else {}),
        **({"caption_default":approved["caption"]} if "caption" in approved else {}),
    }
    selected_ids={row["candidate_id"] for row in plan["segments"]}
    for decision in decisions:
        key=decision["candidate_id"]
        decision["selected"]=key in selected_ids
        sequence=members.get(key,({},{}))[0]
        if decision["technique"]=="montage" and sum(
                member["candidate_id"] in selected_ids for member in sequence.get("members",[]))<3:
            decision.update(technique="jump_cut",reason="The selected range uses a straight cut")
    zoom_ids={row["candidate_id"] for row in decisions if row["selected"] and row["technique"]=="punch_in"}
    for segment in plan["segments"]:
        if segment["candidate_id"] in zoom_ids:
            segment["zoom"]=110
    plan["editorial_decisions"]=decisions[:240]
    positions={row["candidate_id"]:index for index,row in enumerate(plan["segments"])}
    plan["event_context"]={**context,"unlinked_withheld":unrelated,
                           "reserved_arc":list(reserved_arc) if selected_ids.issuperset(reserved_arc) else [],
                           "selected_links":sum(edge["from"] in positions and edge["to"] in positions
                                                and positions[edge["from"]] < positions[edge["to"]]
                                                for edge in context["edges"])}
    if unrelated:
        plan["creative_review"]["findings"].append("Withheld unrelated visual context. Review the unused ranges if the story needs more support.")
    plan["editorial_roles"]={
        "researcher":"Existing indexed footage, source clocks and commentary",
        "director":"Per-production Creative Brief",
        "editor":"Sequence-specific priorities and frame-based cut",
        "audio_engineer":"Existing source consent, matched creator takes and approved music",
        "quality_reviewer":"Creative review and bounded undoable repair",
        "style_specialist":"Confirmed Style DNA and project-only corrections",
    }
    if objective:
        plan["creative_review"]["creator_objective"] = objective
    review["creator_marked_clips"] = sum(clip.get("marker") is not None and
                                         any(segment["candidate_id"]==clip["id"] for segment in plan["segments"])
                                         for clip in candidates)
    review["source_repair_families"] = len({item["edit_family"] for item in candidates if item.get("edit_family")})
    plan["editorial_review"] = review
    plan["narrative_review"] = arc_review(plan,sequences)
    plan["narrative_review"]["repair_continuations"] = sum(bool(item.get("continuation")) and
        any(clip["candidate_id"]==item["id"] for clip in plan["segments"]) for item in candidates)
    if review["status"] == "short_on_evidence" and mode not in {"shorts", "repurpose"}:
        plan["warnings"].append("The footage evidence falls short of the episode target. Review unused events or add confirmed evidence.")
    plan["duration_coverage"] = round(min(1.0, plan["duration"] / plan["target_seconds"]), 3)
    selected = {segment["candidate_id"] for segment in plan["segments"]}
    unused = {clip["id"]:clip for clip in candidates if clip["confidence"] >= .55 and clip["id"] not in selected}
    plan["unused_evidence_count"] = len(unused)
    plan["unused_evidence_seconds_unmerged"] = round(sum(clip["end"] - clip["start"] for clip in unused.values()),3)
    plan["style_snapshot"] = {
        "version": 1, "series_id": data["series_id"], "mode": mode,
        "episode_duration": target, "pacing": preferences.get("pacing", ""),
        "editor_profile": options.get("style_editor"),
        "learned_shot_seconds": shot_seconds,
        "learned_timing_status": ("not requested" if not options.get("style_editor") else
                                   "no timing applied" if shot_seconds is None or mode in {"shorts","repurpose"} else
                                   "available for eligible creator-marked footage"),
        "narration_style": preferences.get("narration_style", ""),
        "thumbnail_word_target": preferences["learned_thumbnail_words"],
        "music_gain": preferences["learned_music_gain"],
    }
    evidence = [item for item in plan["segments"] if item["confidence"] >= 0.55
                and any(text.startswith("Transcript:") and len(text.split()) >= 8
                        for text in item["evidence"])]
    if plan["segments"]:
        marker_labels = {clip["id"]: clip["label"].casefold() for clip in candidates if clip.get("marker")}
        plan["story_beats"] = [{"id": item["candidate_id"],
                                "role": "standalone" if len(plan["segments"]) == 1 else
                                        "opening" if i == 0 else
                                        "closing" if i == len(plan["segments"]) - 1 else "development",
                                "label": item["label"],
                                "sequence_id":members.get(item["candidate_id"],({},{}))[0].get("id"),
                                "phase":members.get(item["candidate_id"],({},{}))[1].get("phase","unclassified"),
                                "provenance": ("visual review" if item["requires_visual_review"] else
                                               "creator marker" if item["candidate_id"] in marker_labels else
                                               "transcript" if any(text.startswith("Transcript:") for text in item["evidence"]) else "other evidence"),
                                "event": next((kind for kind in ("quest", "automation", "progress", "showcase", "failure")
                                               if kind in marker_labels.get(item["candidate_id"], "")), item.get("event_kind")),
                                "seconds": round(item["end"] - item["start"], 3)}
                               for i, item in enumerate(plan["segments"])]
    if connected_draft or not evidence or not data.get("ollama_preflight", {}).get("available", True):
        plan["recording_slots"] = recording_slots(plan, candidates)
        return plan
    if should_cancel():
        raise media.Cancelled()
    material = [{"id": item["candidate_id"], "label": item["label"],
                 "evidence": item["evidence"],
                 "target_seconds": round(item["end"] - item["start"])}
                for item in evidence[:16]]
    prompt = (
        "Select a short contiguous quotation from each clip transcript as a suggested line to rerecord. "
        "Do not paraphrase or combine disconnected speech. Fit the available duration. "
        "Keep the footage chronological. The creator has not said these lines yet. "
        "Marker labels are production notes and must never appear as events in the narration. "
        "Do not add a milestone, object, place or action absent from speech. "
        "Favor lines that already explain purpose in the opening, action in the middle, or a visible result at the end. "
        "Return JSON with story (a brief evidence-based summary) and moments (an array of objects "
        "containing id and narration). "
        "Omit a clip if no factual line can be written. Context, style and clips follow.\n"
        + json.dumps({"series": series.get("name"), "confirmed_context": series.get("confirmed_context"),
                      "confirmed_history": series.get("episode_history", [])[-8:],
                      "style": preferences.get("narration_style"),
                      "humor": preferences.get("humor"),
                      "pacing": preferences.get("pacing"), "clips": material}, ensure_ascii=False))
    model = None
    try:
        local_ai.ensure_server()
        model = local_ai.selected_model()
        if not model:
            raise RuntimeError("No suitable local model")
        draft = local_ai.structured(prompt, ["moments", "story"], cache_kind="episode-narration",
                                    model=model)
        drafts = draft["moments"]
        approved_ids = {item["id"] for item in material}
        by_id = {item.get("id"): item["narration"].strip()[:400] for item in drafts
                 if isinstance(item, dict) and isinstance(item.get("id"), str)
                 and item["id"] in approved_ids and isinstance(item.get("narration"), str)}
        for item in evidence:
            line = by_id.get(item["candidate_id"])
            words = max(4, int((item["end"] - item["start"]) * 2.4))
            if line and len(line.split()) <= words and transcript_excerpt(line, item["evidence"]):
                item["narration"] = line
        plan["narration_generated"] = any(item.get("narration") for item in evidence)
    except (OSError, RuntimeError, ValueError) as exc:
        plan["warnings"].append("Local narration draft unavailable: " + str(exc)[:140])
    finally:
        if model:
            local_ai.unload(model)
    plan["recording_slots"] = recording_slots(plan, candidates)
    return plan


def index_clips(data: dict, candidates: list[dict]) -> None:
    assets = {asset["id"]: asset for asset in data["assets"]}
    path = core.DATA / "ClipIndex" / (data["id"] + ".json")
    records = [{"id": clip["id"], "project_id": data["id"], "series_id": data["series_id"],
                "source_path": assets[clip["asset_id"]]["path"], "start": clip["start"],
                "end": clip["end"], "label": clip["label"], "evidence": clip["evidence"],
                "visual_description": clip.get("visual_description", ""),
                "confidence": clip["confidence"], "source_fingerprint": assets[clip["asset_id"]]["fingerprint"]}
               for clip in candidates if clip["confidence"] >= 0.55]
    core.atomic_json(path, records)


def search_clips(query: str, series_id: str | None = None) -> list[dict]:
    words = set(query.casefold().split())
    matches = []
    for path in (core.DATA / "ClipIndex").glob("*.json"):
        for clip in core.read_json(path, []):
            if series_id and clip["series_id"] != series_id:
                continue
            content = " ".join([clip["label"], *clip["evidence"], clip.get("visual_description", "")]).casefold()
            score = sum(word in content for word in words)
            if score and Path(clip["source_path"]).is_file():
                matches.append((score, clip))
    matches.sort(key=lambda match: (match[0], match[1]["confidence"]), reverse=True)
    return [clip for _, clip in matches[:25]]



def archive_clip(data: dict, segment: dict, seconds: float, used: list[dict]) -> dict | None:
    if not core.settings().get("allow_archive_broll") or not 1 <= seconds <= 12:
        return None
    speech = " ".join(text.removeprefix("Transcript:") for text in segment["evidence"]
                      if text.startswith("Transcript:"))
    terms = set(re.findall(r"[a-z]{5,}", speech.lower())) - {
        "there", "here", "about", "going", "thing", "think", "really", "today",
        "these", "those", "actually", "because", "probably", "already"}
    if len(terms) < 2:
        return None
    approved = {item["id"] for item in core.list_projects() if item["status"] == "approved_locally"}
    used_keys = {(item["source_path"], item["start"]) for item in used}
    recent = core.read_json(core.DATA / "BrollUsage.json", {})
    ranked = search_clips(" ".join(terms), data["series_id"])
    for clip in sorted(ranked, key=lambda item: recent.get(item["id"], 0)):
        words = set(re.findall(r"[a-z]{5,}", " ".join(clip["evidence"]).lower()))
        if (clip["project_id"] in approved and clip["project_id"] != data["id"]
                and (clip["source_path"], clip["start"]) not in used_keys
                and clip["source_path"] != segment["source_path"]
                and len(terms & words) >= 2 and clip["end"] - clip["start"] >= seconds
                and clip.get("source_fingerprint") == core.fingerprint(Path(clip["source_path"]))):
            return clip
    return None
