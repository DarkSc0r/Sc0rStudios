"""Editorial checks on observable evidence; unresolved creative judgments stay explicit."""
from . import core, event_sequences


def editorial_roles(plan,candidates):
    by_id = {row["id"]:row for row in candidates}
    segments = plan["segments"]
    beats = []
    for index,item in enumerate(segments):
        candidate = by_id.get(item["candidate_id"],{})
        phase = event_sequences.narrative_phase(candidate or item)
        marker_label = (candidate.get("marker") or {}).get("label")
        label = marker_label.casefold() if isinstance(marker_label,str) else ""
        if phase=="payoff" and not candidate.get("human_annotation") and label in {"episode ending","end of episode","outro","closing"}:
            phase = "unclassified"
        role = ("hook" if index==0 else "conclusion" if index==len(segments)-1 else
                "context" if index==1 or phase=="setup" else "payoff" if phase=="payoff" else "progression")
        beats.append({"id":item["candidate_id"],"role":role,"phase":phase,
                      "sources":event_sequences.evidence_sources(candidate),
                      "requires_review":bool(item.get("requires_visual_review",True))})
    return beats


def remove_redundant_context(plan,assets):
    """At most one correction pass. Preserve the earliest edit of overlapping source."""
    kept = []
    duplicates = []
    for item in plan["segments"]:
        if any(core.overlapping_candidates(item,prior,assets) for prior in kept):
            duplicates.append(item["candidate_id"])
        else:
            kept.append(item)
    if not duplicates:
        return []
    cursor = 0
    for item in kept:
        item["timeline_start"] = round(cursor,3)
        cursor += item["end"]-item["start"]
    plan["segments"] = kept
    plan["duration"] = round(cursor,3)
    return duplicates


def assess(plan,candidates,removals):
    beats = editorial_roles(plan,candidates)
    segments = plan["segments"]
    findings = []
    if not beats or beats[0]["requires_review"] or not set(beats[0]["sources"]) & {"creator marker","commentary","human annotation"}:
        findings.append("Review the opening and explain why this moment matters.")
    if len(beats)<3 or not any(beat["phase"]=="setup" for beat in beats):
        findings.append("No explicit setup was verified. Check whether a viewer can understand the starting state.")
    if len(segments)==1:
        findings.append("A single excerpt offers no distinct ending.")
    if "payoff" not in {beat["phase"] for beat in beats}:
        findings.append("The visible payoff is unconfirmed. Review the ending before claiming a completed objective.")
    seen = {}
    for item in segments[1:]:
        source = item.get("asset_id")
        previous = seen.get(source)
        if source and previous is not None and item["start"] < previous:
            findings.append("The body returns to earlier footage. Check that the time jump is easy to follow.")
            break
        seen[source] = item["start"]
    if any(item["end"]-item["start"]<3 for item in segments):
        findings.append("Check short cuts for interrupted actions or reactions.")
    if any(beat["requires_review"] for beat in beats):
        findings.append("Watch visual context clips before writing factual narration or captions.")
    if not any("commentary" in beat["sources"] for beat in beats):
        findings.append("No selected clip has verified commentary. Record supplemental voiceover if a beat needs explanation.")
    return {"beats":beats,"findings":findings,"repeated_ranges_removed":removals,
            "revision_passes":int(bool(removals)),"requires_creator_review":True,
            "review_seconds":round(sum(s["end"]-s["start"] for s,b in zip(segments,beats) if b["requires_review"]),3)}
