"""Persistent roadmap planning for reviewed, capability-bound implementation slices."""
import json
import time
from pathlib import Path

from .tasks import write_json

STATE = "contract-planning-v1.json"
CONTRACTS = {
    "timeline": {
        "foundation": "Asset IDs, half-open source intervals, edit positions and frame-rate policy",
        "implementation": ["T03.01"],
        "integration": "Connect read-only timeline to the episode review and verify source relinking",
        "acceptance": "Preserve marker ownership at adjoining shot boundaries and validate legacy ranges",
    },
    "undo": {
        "foundation": "Immutable revision IDs, parent revisions and project ownership",
        "implementation": [],
        "integration": "Atomic restore across plan, preview, voiceover metadata and job queue",
        "acceptance": "Crash recovery, stale revision rejection and no writes to original media",
    },
    "style-dna": {
        "foundation": "Distinct source and edit clocks, explicit editor confirmation and nullable measurements",
        "implementation": ["L04.01","L03.01"],
        "integration": "Show comparable traits without promoting unconfirmed preferences",
        "acceptance": "Mixed-generation profiles retain measured traits and explicitly identify missing metrics",
    },
    "asset-library": {
        "foundation": "Stable asset identity, duration in seconds, usage and rights kept separate",
        "implementation": ["M02.04","M04.02"],
        "integration": "Read usage projections into the asset library without rescanning original media",
        "acceptance": "Unused assets are discoverable and invalid media durations never become estimates",
    },
    "multitrack-audio": {
        "foundation": "Track identity, source offsets, analysis-only versus export permission and overlap",
        "implementation": [],
        "integration": "Preview and export share the authorized audio and time mapping",
        "acceptance": "Mixed rates, gaps, missing stems and unauthorized source audio",
    },
    "visual-automation": {
        "foundation": "Versioned workflow node types, immutable inputs and explicit permissions",
        "implementation": [],
        "integration": "Map validated graph nodes to existing authorized job types",
        "acceptance": "Reject cycles, unknown nodes, unauthorized actions and duplicate dispatch on restart",
    },
    "footage-index": {
        "foundation": "Cache keys identify a source and analyze time ranges using finite source seconds",
        "implementation": ["F03.01"],
        "integration": "Feed duration coverage and gaps to full-recording visual discovery",
        "acceptance": "Unordered and duplicate sample times cannot create false outages",
    },
    "editorial-evidence": {
        "foundation": "Evidence review reports time coverage only for well-formed usable source intervals",
        "implementation": ["F05.02"],
        "integration": "Use corrected evidence duration when reviewing episode target shortfall",
        "acceptance": "Legacy clip fields and malformed intervals cannot inflate or poison the duration report",
    },
    "publishing": {
        "foundation": "Draft-only package, planned chapter times and explicit evidence",
        "implementation": ["C04.02"],
        "integration": "Preserve manual review and use measured timings when available",
        "acceptance": "Whole-second chapter formatting preserves long timelines and partial timing cannot appear precise",
    },
}
MANAGED = frozenset(child for contract in CONTRACTS.values() for child in contract["implementation"])
MAX_PROPOSALS = 2


def read(base):
    path = Path(base)/STATE
    if not path.exists():
        return {"admitted": {}, "failed": {}, "events": []}
    if path.is_symlink() or path.stat().st_size > 250_000:
        raise ValueError("Planning journal is outside its safe format")
    value = json.loads(path.read_text(encoding="utf8"))
    if (not isinstance(value,dict) or set(value) != {"admitted","failed","events"}
            or not isinstance(value["admitted"],dict) or not isinstance(value["failed"],dict)
            or not isinstance(value["events"],list)
            or (value["admitted"].keys() | value["failed"].keys()) - MANAGED
            or any(type(number) is not int or number < 0 for key in ("admitted","failed")
                   for number in value[key].values())):
        raise ValueError("Planning journal contains an unreviewed capability")
    return value


def eligible(drafts, journal):
    return [item for item in drafts if item["status"]=="Awaiting planning" and item["child"] in MANAGED
            and journal["failed"].get(item["child"],0) < MAX_PROPOSALS]


def validate(result, choices):
    if not isinstance(result,dict) or set(result)!={"capability"}:
        raise ValueError("Expected one capability ID")
    child = result["capability"]
    if not isinstance(child,str) or child not in choices or child not in MANAGED:
        raise ValueError("Proposal is outside the reviewed capability set")
    return child


def prepare(base, drafts, generate):
    """Admit one existing reviewed capability; proposals cannot supply code, paths or tests."""
    journal = read(base)
    choices = {item["child"]: item["title"] for item in eligible(drafts,journal)}
    if not choices:
        return None
    fallback = next(iter(choices))
    # Consume the planning attempt durably before asking the model, including on interruption.
    journal["failed"][fallback] = journal["failed"].get(fallback,0)+1
    write_json(Path(base)/STATE,journal)
    started = time.monotonic()
    selected = None
    try:
        result = generate(choices)
        selected = validate(result,choices)
        journal["admitted"][selected] = int(time.time())
        journal["failed"][fallback] -= 1
    except (ValueError, RuntimeError):
        pass
    journal["events"].append({"at":int(time.time()),"child":selected or fallback,
                              "status":"Admitted" if selected else "Rejected",
                              "seconds":round(time.monotonic()-started,2)})
    journal["events"] = journal["events"][-100:]
    write_json(Path(base)/STATE,journal)
    return {"status":"Scope prepared" if selected else "Planning proposal rejected","id":selected or fallback}


def decomposition(drafts, *, ready):
    """Project phase prerequisites without promoting a parent milestone."""
    by_child = {row["child"]:row for row in drafts}
    result = []
    for key, contract in CONTRACTS.items():
        foundation = key + "-foundation"
        integration = key + "-integration"
        implementation = [by_child.get(child, {"child":child,"status":"Needs review"})
                          for child in contract["implementation"]]
        result.append({
            "id":key,
            "stages":[
                {"id":foundation,"phase":"Architectural foundation","objective":contract["foundation"],
                 "status":"Reviewed interface" if ready and implementation else "Independent review","depends_on":[]},
                *[{"id":row["child"],"phase":"Implementation","objective":row.get("title",row["child"]),
                   "status":row["status"],"depends_on":[foundation,*row.get("blocked_by",[])]}
                  for row in implementation],
                {"id":integration,"phase":"Integration","objective":contract["integration"],
                 "status":"Independent review","depends_on":[foundation,*contract["implementation"]]},
                {"id":key+"-acceptance","phase":"Feature acceptance","objective":contract["acceptance"],
                 "status":"Independent review","depends_on":[integration]},
            ],
        })
    return result


def summary(base, drafts):
    journal = read(base)
    managed = [row for row in drafts if row["child"] in MANAGED]
    return {"completed":sum(row["status"]=="Checkpointed" for row in managed),
            "implementation_parked":sum(row["status"]=="Set aside" for row in managed),
            "contracts":len(CONTRACTS),"review_only":sum(not item["implementation"] for item in CONTRACTS.values()),
            "eligible":len(eligible(drafts,journal)),"admitted":len(journal["admitted"]),
            "exhausted":sum(count>=MAX_PROPOSALS for count in journal["failed"].values()),
            "recent_proposals":journal["events"][-12:]}
