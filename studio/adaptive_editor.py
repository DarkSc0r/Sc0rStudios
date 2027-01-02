"""Deterministic editorial roles using bounded, source-backed observations."""
from . import creative_brief, creative_techniques, event_sequences


def score_clip(clip,brief,member=None,sequence_size=0):
    label=creative_brief.words(clip.get("label"))
    sources=event_sequences.evidence_sources(clip)
    speech="commentary" in sources
    verified=not clip.get("requires_visual_review",False)
    phase=(member or {}).get("phase") or event_sequences.narrative_phase(clip)
    objective=creative_brief.words(brief["purpose"])
    overrides=brief.get("override_fields",[])
    if "preserve" in overrides:
        objective |= creative_brief.words(brief["preserve"])
    descriptors=creative_brief.words(clip.get("label"))
    if verified:
        for note in clip.get("evidence",[])[:4]:
            descriptors |= creative_brief.words(note)
    relevance=bool(objective & descriptors)
    reactions=bool(label & {"funny","fail","surprise","reaction"})
    proof={
        "entertainment": .85 if reactions else .53 if clip.get("format")=="short" else .27,
        "story_progression": .85 if phase in {"setup","process","payoff"} and verified else .55 if sequence_size>1 else .26,
        "information": .9 if speech else .73 if relevance and verified else .25,
        "emotional_impact": .75 if reactions and verified else .25,
        "visual_quality": .35 if clip.get("requires_visual_review") else .56,
        "originality": .56 if verified and clip.get("visual_subject") else .3,
    }
    priorities=dict(brief["priorities"])
    if speech and not reactions:
        priorities["information"]*=1.7
    if phase=="payoff" and verified:
        priorities["story_progression"]*=1.4
    if reactions:
        priorities["entertainment"]*=1.5
    priorities=creative_brief.normalize(priorities)
    technique,intensity,reason=creative_techniques.choose(clip,brief,sequence_size=sequence_size)
    preferred = {row["value"] for row in brief.get("knowledge",[]) if row["field"]=="technique" and row["direction"]=="prefer"}
    if "punch_in" in preferred and verified and clip.get("human_annotation") and not speech and (
            creative_brief.words(clip.get("confirmed_observation")) & {"detail","interface","readout","diagram"}):
        technique,reason = "punch_in","Approved zoom makes a creator-confirmed detail easier to see"
    elif "montage" in preferred and sequence_size>=3 and not speech and verified:
        technique,reason = "montage","Approved montage matches several supported stages"
    disabled = {row["value"] for row in brief.get("knowledge",[]) if row["field"]=="technique" and row["direction"]=="avoid"}
    if technique in disabled:
        technique = "straight_cut"
        reason = "A reviewed knowledge entry disabled the proposed technique for this production"
    return {"candidate_id":clip["id"],"asset_id":clip["asset_id"],"start":clip["start"],"end":clip["end"],
            "editorial_score":round(sum(proof[key]*priorities[key] for key in priorities)+.12*relevance,4),
            "detection_confidence":clip.get("confidence"),"category_scores":proof,"priorities":priorities,
            "phase":phase,"evidence_sources":sources,"reason":reason,"technique":technique,"intensity":intensity,
            "requires_review":not verified}


def rank(candidates,brief,members,feedback):
    excluded={item.get("candidate_id") for item in feedback if item.get("action")=="reject"}
    kept={item.get("candidate_id") for item in feedback if item.get("action")=="keep"}
    scored=[]
    for clip in candidates:
        sequence,member=members.get(clip["id"],({},{}))
        decision=score_clip(clip,brief,member,len(sequence.get("members",[])))
        if any(item.get("action")=="reject_technique" and item.get("candidate_id")==clip["id"]
               and item.get("technique")==decision["technique"] for item in feedback):
            decision.update(technique="jump_cut",intensity="restrained",reason="Creator requested a simpler cut for this range")
        directives=brief.get("override_fields",[])
        label=" ".join(clip.get("label","").casefold().split())
        avoid=[" ".join(item.casefold().split()) for item in brief["avoid"].split(",") if item.strip()] if "avoid" in directives else []
        preserve=[" ".join(item.casefold().split()) for item in brief["preserve"].split(",") if item.strip()] if "preserve" in directives else []
        decision["excluded_by_creator"]=clip["id"] in excluded or (label in avoid and clip["id"] not in kept)
        decision["retained_by_creator"]=clip["id"] in kept or label in preserve
        if label in avoid or label in preserve:
            decision["directive_match"]="Exact candidate label"
        scored.append((clip,decision))
    ranked=sorted((pair for pair in scored if not pair[1]["excluded_by_creator"]),
                  key=lambda pair:(not pair[1]["retained_by_creator"],-pair[1]["editorial_score"]))
    return [pair[0] for pair in ranked],[pair[1] for pair in scored]
