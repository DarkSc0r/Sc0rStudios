"""Editorial links require shared, inspectable evidence before they can steer a cut."""
from collections import defaultdict
from math import isfinite
import re

from . import core, event_sequences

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
            "label":str(clip.get("label") or "")[:130],"marker":str(marker)[:160],
            "commentary":speech.strip()[:280],"role":role,"subjects":sorted(observed-GENERIC)[:32],"sources":source,
            "story":clip.get("review_story") if clip.get("human_annotation") else None,
            "confidence":clip.get("confidence"),"verified":not clip.get("requires_visual_review",False),
            "visual_leads":(clip.get("temporal_leads") or [])[:8]}


def relationships(candidates, assets=(), review=None):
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
    cross = review_cross_recording(nodes, assets, review)
    return {"nodes":nodes,"edges":[*cross["verified"],*edges[:120]],"cross_recording":cross}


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


def reserve_arc(ranked, graph, limit, *, require_cross=False):
    """Put a complete verified sequence first when all three shots fit the budget."""
    creator_reviewed = {edge[key] for edge in graph["edges"] if edge.get("cross_recording")
                        for key in ("from","to")}
    eligible = {clip["id"]: clip for clip in ranked if clip["confidence"] >= .55
                and (not clip.get("requires_visual_review") or clip["id"] in creator_reviewed)}
    nodes = {node["id"]: node for node in graph["nodes"] if node["id"] in eligible}
    incoming = defaultdict(list)
    for edge in graph["edges"]:
        if edge["from"] in nodes and edge["to"] in nodes:
            incoming[edge["to"]].append(edge)
    choices = []
    for result in nodes.values():
        for last in incoming[result["id"]]:
            for first in incoming[last["from"]]:
                opening, middle = nodes[first["from"]], nodes[last["from"]]
                pair_roles = first.get("roles",[opening["role"],middle["role"]])
                final_roles = last.get("roles",[middle["role"],result["role"]])
                has_cross = bool(first.get("cross_recording") or last.get("cross_recording"))
                if (require_cross and not has_cross) or pair_roles[1]!=final_roles[0] or (
                        *pair_roles, final_roles[1]) not in ARC_PATTERNS:
                    continue
                shared = set(first["shared_subjects"]) & set(last["shared_subjects"])
                confirmed = bool(opening["story"] and opening["story"] == middle["story"] == result["story"])
                creator_links = first.get("cross_recording") and last.get("cross_recording")
                if not (shared or confirmed or (creator_links and first["subject"].casefold()==last["subject"].casefold())):
                    continue
                ids = (opening["id"], middle["id"], result["id"])
                lengths = [nodes[key]["end"] - nodes[key]["start"] for key in ids]
                if min(lengths) <= 0 or sum(lengths) > limit + 1e-6:
                    continue
                strength = sum(eligible[key]["confidence"] for key in ids)
                choices.append((-has_cross, -confirmed, -strength,
                                (first["gap_seconds"] or 0) + (last["gap_seconds"] or 0), ids))
    if not choices:
        return ranked, ()
    ids = min(choices)[-1]
    return [*(eligible[key] for key in ids), *(clip for clip in ranked if clip["id"] not in ids)], ids

MAX_LINK_EDITS = 100


class LinkConflict(ValueError):
    """A newer link decision superseded the client's revision."""


def link_history(data):
    state = data.get("event_link_history", {"revision": 0, "edits": []})
    if (not isinstance(state, dict) or type(state.get("revision")) is not int
            or state["revision"] < 0 or not isinstance(state.get("edits"), list)
            or len(state["edits"]) > MAX_LINK_EDITS):
        raise ValueError("Connected Events review history cannot be read")
    return state


def visual_role(node):
    if node["role"] != "unclassified":
        return node["role"]
    for lead in node["visual_leads"]:
        if lead.get("selection") == "supporting_clip":
            return "execution"
        if lead.get("selection") == "outcome_to_review":
            return "result"
    return "unclassified"


def cross_pair(left, right, clocks, *, corrected=False):
    if left["asset_id"] == right["asset_id"]:
        return None
    if any(type(node[key]) not in (int,float) or not isfinite(node[key])
           for node in (left,right) for key in ("start","end")):
        return None
    if any(not 0 <= node["start"] < node["end"] for node in (left,right)):
        return None
    left_role, right_role = visual_role(left), visual_role(right)
    kind = PAIRINGS.get((left_role,right_role))
    if not kind:
        return None
    start, later = clocks.get(left["asset_id"]), clocks.get(right["asset_id"])
    gap = None
    if start is not None and later is not None:
        gap = (later - start).total_seconds() + right["start"] - left["end"]
        if gap < 0:
            return None
    def subjects(node):
        return set(node["subjects"]) | (set().union(
            *(terms(lead.get("subject")) for lead in node["visual_leads"])) - GENERIC)
    shared = sorted(subjects(left) & subjects(right))
    authored_story = left["story"] and left["story"] == right["story"]
    if not (shared or authored_story or corrected):
        return None
    basis = sorted(set(left["sources"]) | set(right["sources"]) |
                   ({"visual suggestion"} if left["visual_leads"] or right["visual_leads"] else set()))
    return {"from":left["id"],"to":right["id"],"kind":kind,"cross_recording":True,
            "roles":[left_role,right_role],"shared_subjects":shared[:8],
            "gap_seconds":round(gap,3) if gap is not None else None,
            "basis":", ".join(basis) or "shared subject",
            "clock": "recording timestamps" if gap is not None else "order needs creator confirmation"}


def review_cross_recording(nodes, assets, state=None):
    state = state or {"revision":0,"edits":[]}
    clocks = {asset["id"]:core.recording_clock(asset.get("recording_start_local")) for asset in assets}
    by_id = {node["id"]:node for node in nodes}
    decisions = {}
    for edit in state["edits"]:
        if edit.get("replaces"):
            decisions[tuple(edit["replaces"])] = {"action":"reject"}
        decisions[(edit["from"],edit["to"])] = edit
    verified, rejected = [], []
    unavailable = 0
    for (first,second), decision in decisions.items():
        left, right = by_id.get(first), by_id.get(second)
        edge = cross_pair(left,right,clocks,corrected=True) if left and right else None
        if edge is None:
            unavailable += 1
        elif decision["action"] == "confirm":
            verified.append({**edge,"basis":"creator confirmed","subject":decision["subject"],
                             "clock":edge["clock"] if edge["gap_seconds"] is not None else "creator-confirmed order"})
        else:
            rejected.append(edge)

    suggested = []
    possible_targets = defaultdict(list)
    for node in nodes:
        possible_targets[visual_role(node)].append(node)
    if len({node["asset_id"] for node in nodes}) > 1:
        for first_role, last_role in PAIRINGS:
            for left in possible_targets[first_role]:
                for right in possible_targets[last_role]:
                    if (left["id"],right["id"]) in decisions:
                        continue
                    edge = cross_pair(left,right,clocks)
                    if edge:
                        suggested.append(edge)
    suggested.sort(key=lambda e:(e["gap_seconds"] is None,-len(e["shared_subjects"]),
                                 e["gap_seconds"] or 0,e["from"],e["to"]))
    return {"revision":state["revision"],"can_undo":bool(state["edits"]),"unavailable":unavailable,
            "suggested":suggested[:40],"verified":verified,"rejected":rejected}


def edit_links(data, candidates, request):
    state = link_history(data)
    if type(request.get("revision")) is not int or request["revision"] != state["revision"]:
        raise LinkConflict("Connected Events changed. Refresh and retry.")
    edits = state["edits"]
    action = request.get("action")
    if action == "undo":
        if not edits:
            raise ValueError("There is no Connected Events edit to undo")
        return {"revision":state["revision"]+1,"edits":edits[:-1]}
    if action not in ("confirm","reject","correct"):
        raise ValueError("Choose confirm, reject, correct or undo")
    if len(edits) >= MAX_LINK_EDITS:
        raise ValueError("Connected Events review is full. Undo an edit before saving another.")
    from .draft_production import valid_range
    assets = {asset["id"]:asset for asset in data["assets"]}
    nodes = [describe(row) for row in candidates[:240] if valid_range(row,assets)]
    by_id = {node["id"]:node for node in nodes}
    graph = review_cross_recording(nodes, assets.values(), state)
    origin = (request.get("from"),request.get("to"))
    if any(not isinstance(key,str) for key in origin) or not any(
            (row["from"],row["to"])==origin for key in ("suggested","verified") for row in graph[key]):
        raise ValueError("Choose a current cross-recording link")
    chosen = (request.get("new_from"),request.get("new_to")) if action=="correct" else origin
    if any(not isinstance(key,str) or key not in by_id for key in chosen):
        raise ValueError("Choose two analyzed moments from this project")
    clocks = {key:core.recording_clock(asset.get("recording_start_local")) for key,asset in assets.items()}
    edge = cross_pair(*(by_id[key] for key in chosen),clocks,corrected=action=="correct")
    if not edge and action=="confirm":
        edge = cross_pair(*(by_id[key] for key in chosen),clocks,corrected=True)
    if not edge and action!="reject":
        raise ValueError("Choose different recordings with compatible phases and forward time order")
    subject = request.get("subject")
    if action!="reject" and (not isinstance(subject,str) or not 1 <= len(subject.strip()) <= 100):
        raise ValueError("Enter a shared subject up to 100 characters")
    record = {"from":chosen[0],"to":chosen[1],"action":"reject" if action=="reject" else "confirm"}
    if action!="reject":
        record["subject"] = subject.strip()
    if chosen != origin:
        record["replaces"] = list(origin)
    return {"revision":state["revision"]+1,"edits":[*edits,record]}


def preserve_order(plan, ids):
    """Keep the reviewed arc relative order even when independent shots lack timestamps."""
    by_id = {row["candidate_id"]:row for row in plan["segments"]}
    if not ids or not by_id.keys() >= set(ids):
        return
    ordered = iter(by_id[key] for key in ids)
    cursor = 0.0
    for index, row in enumerate(plan["segments"]):
        if row["candidate_id"] in ids:
            row = plan["segments"][index] = next(ordered)
        row["timeline_start"] = round(cursor,3)
        cursor += row["end"] - row["start"]
