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
    return set(re.findall(r"[a-z0-9]{4,}",text.casefold()))


def describe(clip):
    source=event_sequences.evidence_sources(clip)
    marker=(clip.get("marker") or {}).get("label","")
    speech=" ".join(line.removeprefix("Transcript:") for line in clip.get("evidence",[])[:4]
                    if isinstance(line,str) and line.startswith("Transcript:"))
    note=clip.get("confirmed_observation","") if clip.get("human_annotation") else ""
    factual=" ".join(str(value or "")[:280] for value in (marker,speech,note))
    observed=terms(factual)
    role=next((key for key,words in VOCABULARY.items() if words & observed),"unclassified")
    phase=event_sequences.narrative_phase(clip)
    if role=="unclassified" and phase in {"setup","process","payoff"}:
        role={"setup":"objective","process":"execution","payoff":"result"}[phase]
    if role=="result" and marker.casefold() in {"episode ending","end of episode","outro","closing"}:
        role="unclassified"
    return {"id":clip["id"],"asset_id":clip["asset_id"],"start":clip["start"],"end":clip["end"],
            "role":role,"subjects":sorted(observed-GENERIC)[:32],"sources":source,
            "story":clip.get("review_story") if clip.get("human_annotation") else None,
            "confidence":clip.get("confidence"),"verified":not clip.get("requires_visual_review",False)}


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
        if row.get("visual_context") and row["id"] not in related:
            if anchored and unlinked>=1:
                withheld.append(row["id"])
                continue
            unlinked+=1
        available.append(row)
    return sorted(available,key=lambda row:row["id"] not in related),withheld
