"""Editorial links require shared, inspectable evidence before they can steer a cut."""
from collections import defaultdict
import re

from . import event_sequences

VOCABULARY = {
    "objective": {"goal","objective","planning","prepare","plan"},
    "obstacle": {"failed","failure","bug","broken","error","stuck"},
    "investigation": {"debug","debugging","investigate","check","checking","test","testing"},
    "explanation": {"explain","explanation","tutorial","walkthrough","because","step"},
    "execution": {"build","building","install","construction","coding","implement","connect","configure"},
    "reaction": {"reaction","funny","surprise","unexpected"},
    "result": {"result","payoff","achievement","completion","showcase"},
}
PAIRINGS = {
    ("objective","investigation"):"objective to investigation",
    ("objective","execution"):"objective to action",
    ("objective","result"):"objective to result",
    ("obstacle","investigation"):"problem to investigation",
    ("obstacle","execution"):"problem to attempted solution",
    ("investigation","execution"):"investigation to action",
    ("investigation","result"):"test to result",
    ("explanation","execution"):"explanation to demonstration",
    ("execution","result"):"work to result",
    ("obstacle","reaction"):"setback to reaction",
}
GENERIC = set().union(*VOCABULARY.values()) | {
    "about","after","again","around","before","could","episode","first","going","important","moment",
    "potential","progress","right","short","start","their","there","these","things","think","those",
    "using","video","visible","where","which","would","review","view","here","real","just",
}


def terms(text):
    aliases = {"built":"build","building":"build","completed":"completion",
               "complete":"completion","connected":"connect","tested":"test"}
    return {aliases.get(word,word) for word in re.findall(r"[a-z0-9]{4,}",text.casefold())} if isinstance(text,str) else set()


def describe(clip):
    source=event_sequences.evidence_sources(clip)
    marker=(clip.get("marker") or {}).get("label") or ""
    speech=" ".join(line.removeprefix("Transcript:") for line in clip.get("evidence",[])
                    if isinstance(line,str) and line.startswith("Transcript:"))
    note=clip.get("confirmed_observation","") if clip.get("human_annotation") else ""
    factual=" ".join(str(value or "")[:280] for value in (marker,speech,note))
    observed=terms(factual)
    role=next((key for key,words in VOCABULARY.items() if words & observed),"unclassified")
    phase=event_sequences.narrative_phase(clip)
    if phase in {"setup","process","payoff"} and (role=="unclassified" or
            (clip.get("human_annotation") and clip.get("review_phase")==phase)):
        role={"setup":"objective","process":"execution","payoff":"result"}[phase]
    if role=="result" and not clip.get("human_annotation") and str(marker).casefold() in {"episode ending","end of episode","outro","closing"}:
        role="unclassified"
    return {"id":clip["id"],"asset_id":clip["asset_id"],"start":clip["start"],"end":clip["end"],
            "role":role,"subjects":sorted(observed-GENERIC)[:32],"sources":source,
            "story":clip.get("review_story") if clip.get("human_annotation") else None,
            "confidence":clip.get("confidence"),"verified":not clip.get("requires_visual_review",False),
            "visual_leads":(clip.get("temporal_leads") or [])[:8]}


def relationships(candidates):
    nodes=[describe(item) for item in candidates[:240]]
    by_asset=defaultdict(list)
    for node in nodes:
        by_asset[node["asset_id"]].append(node)
    edges=[]
    for timeline in by_asset.values():
        ordered=sorted(timeline,key=lambda item:item["start"])
        for i,left in enumerate(ordered):
            for right in ordered[i+1:i+17]:
                gap=right["start"]-left["end"]
                if gap>300:break
                if gap<0:continue
                same_story=bool(left["story"] and left["story"]==right["story"])
                subject=sorted(set(left["subjects"])&set(right["subjects"]))
                kind=PAIRINGS.get((left["role"],right["role"]))
                if not (same_story or (subject and left["verified"] and right["verified"])) or not kind:
                    continue
                edges.append({"from":left["id"],"to":right["id"],"kind":kind,
                              "gap_seconds":round(gap,3),"shared_subjects":subject[:8],
                              "basis":"creator-confirmed story" if same_story else "shared marker or speech language"})
    return {"nodes":nodes,"edges":edges[:120]}


def constrain(ranked, graph):
    """A lone visual cue can provide review context, but cannot become a whole story by itself."""
    related={edge[key] for edge in graph["edges"] for key in ("from","to")}
    anchored=[row for row in ranked if row.get("marker") or row.get("human_annotation") or
              "commentary" in event_sequences.evidence_sources(row)]
    available=[]; withheld=[]
    unlinked=0
    for row in ranked:
        if row.get("visual_context") and not row.get("human_annotation") and row["id"] not in related:
            if anchored and unlinked>=1:
                withheld.append(row["id"])
                continue
            unlinked+=1
        available.append(row)
    return sorted(available,key=lambda row:row["id"] not in related),withheld


ARC_PATTERNS = {
    ("objective", "execution", "result"),
    ("objective", "investigation", "result"),
    ("obstacle", "investigation", "result"),
    ("explanation", "execution", "result"),
}


def reserve_arc(ranked, graph, limit):
    """Put a complete verified sequence first when all three shots fit the budget."""
    eligible = {clip["id"]: clip for clip in ranked if clip["confidence"] >= .55
                and not clip.get("requires_visual_review")}
    nodes = {node["id"]: node for node in graph["nodes"] if node["id"] in eligible}
    incoming = defaultdict(list)
    for edge in graph["edges"]:
        if edge["from"] in nodes and edge["to"] in nodes:
            incoming[edge["to"]].append(edge)
    choices = []
    for result in nodes.values():
        if result["role"] != "result":
            continue
        for last in incoming[result["id"]]:
            for first in incoming[last["from"]]:
                opening, middle = nodes[first["from"]], nodes[last["from"]]
                if (opening["role"], middle["role"], result["role"]) not in ARC_PATTERNS:
                    continue
                shared = set(first["shared_subjects"]) & set(last["shared_subjects"])
                confirmed = bool(opening["story"] and opening["story"] == middle["story"] == result["story"])
                if not (shared or confirmed):
                    continue
                ids = (opening["id"], middle["id"], result["id"])
                lengths = [nodes[key]["end"] - nodes[key]["start"] for key in ids]
                if min(lengths) <= 0 or sum(lengths) > limit:
                    continue
                strength = sum(eligible[key]["confidence"] for key in ids)
                choices.append((-confirmed, -strength, first["gap_seconds"] + last["gap_seconds"], ids))
    if not choices:
        return ranked, ()
    ids = min(choices)[-1]
    return [*(eligible[key] for key in ids), *(clip for clip in ranked if clip["id"] not in ids)], ids
