"""Source and validation evidence for all imported roadmap proposals."""
from collections import Counter
from functools import lru_cache

from . import repository

# A named checked-in entry point is evidence for a component, not parent acceptance.
INTERFACES = {
    "T01.02": ("studio/cut_model.py","def execute(", "Multitrack command model wired to project drafts"),
    "T01.03": ("studio/cut_drafts.py","HISTORY_LIMIT", "Revision tokens, autosaved undo/redo and previous-file recovery"),
    "T02.02": ("studio/cut_model.py",'action=="split"', "Split and trim implemented; overwrite and render integration pending"),
    "T02.03": ("studio/cut_model.py",'"ripple-delete"', "Per-track ripple delete; roll, slip and slide pending"),
    "T02.04": ("studio/cut_model.py",'action=="mute"', "Track mute and lock state; linking and mix automation pending"),
    "T03.01": ("studio/timeline.py","def picture_index(", "Read-only source marker projection"),
    "T05.03": ("studio/style_import.py","def edl_cuts(", "Primary picture cuts-only interchange"),
    "R02.02": ("studio/cut_drafts.py","def _state(", "Timeline autosave fallback; whole-project recovery remains separate"),
    "F02.01": ("studio/sync.py","def build(", "Recording-start association and source roles"),
    "F02.03": ("studio/sync.py","def corroborated_alignment(", "Basic correlation checked at two points; drift correction pending"),
    "F03.01": ("studio/footage_index.py","def gap_lengths(", "Persistent proxy indexing and coverage checks"),
    "F03.04": ("studio/temporal_events.py","def evaluate(", "Temporal suggestions; independent event ground truth pending"),
    "F05.02": ("studio/editorial.py","def duration_review(", "Duration targets and evidence shortfall reporting"),
    "L03.05": ("studio/style_import.py","def save_profile(", "Confirmed editor measurements and preferences"),
    "L04.01": ("studio/style_import.py","def compare_metrics(", "Comparison of compatible supplied profile metrics"),
    "M02.04": ("studio/timeline.py","def source_usage(", "Time usage and cut coverage summaries"),
    "M05.01": ("studio/music.py","approved_fingerprint", "Track approval and license metadata"),
    "U02.01": ("studio/music.py","def choose(", "Selection from approved and locally available music"),
    "R04.04": ("studio/media.py","full_decode_passed", "Decode result reported; package gating separately reviewed"),
    "R05.02": ("studio/edit_quality.py","def av_alignment(", "Automated boundary review; creative review remains separate"),
    "C04.02": ("studio/publishing.py","def generate(", "Local publishing draft with chapters and attribution"),
    "S02.01": ("studio/jobs.py","def list_jobs(", "Persistent job listing and queue state"),
}


# Technical requirements independently established for the remaining implementation.
# These supplement the formal roadmap. They never authorize high-risk work.
TECHNICAL = {
    "T01.04": ["Draft-to-render mapping","Unsupported track/effect handling","Disposable export parity fixture"],
    "T01.05": ["Fractional frame-rate and mixed-rate media fixtures"],
    "T02.01": ["Proven picture and audio playback adapter","Interactive track projection"],
    "T02.04": ["Linked clip identity","Synchronized audio render adapter"],
    "T03.02": ["Cycle-checked sequence references","Nested rendering policy"],
    "T05.05": ["A real external editor round trip"],
    "R02.02": ["Disposable whole-project restart and restore fixture"],
    "M03.02": ["Proxy identity and invalidation contract","Cache quota and source relinking"],
    "M03.03": ["Explicit confirmed original-to-replacement relink"],
    "R04.04": ["Package gate consumes technical QA evidence"],
    "R05.04": ["Human-reviewed benchmark with confirmed labels"],
}


def reconcile(queue, rows, scheduled, repo, head, draft_outcomes):
    holds = set(queue.state.get("release_holds",{}))
    by_child = {}
    for item in scheduled:
        by_child.setdefault(item["child"],[]).append(item)
    sources = ({file: repository.git(repo,"show",head+":"+file)
                for file in sorted({item[0] for item in INTERFACES.values()})} if head else {})

    @lru_cache(maxsize=None)
    def roots(key):
        if key in holds:
            return {key}
        missing = queue.blockers(key)
        return set().union(*(roots(item) for item in missing)) if missing else {key}

    counts = Counter()
    details = {}
    for child,proposal in sorted(rows.items()):
        parent = proposal["parent_id"]
        stages = by_child.get(child,[])
        source = INTERFACES.get(child)
        function = bool(source and source[1] in sources.get(source[0],""))
        blockers = queue.blockers(parent)
        root_nodes = set().union(*(roots(item) for item in blockers))
        technical = list(TECHNICAL.get(child,()))
        formal_tasks = sorted(item for item in blockers if queue.nodes[item]["kind"]=="task")
        if draft_outcomes.get(child) or any(stage["status"]=="Checkpointed" for stage in stages):
            state = "Checkpointed slice"
        elif function:
            state = "Existing component"
        elif queue.entries.get(parent,{}).get("state")=="Verified":
            state = "Verified parent only"
        elif stages:
            state = "Bound implementation"
        elif proposal["parent_risk"]=="high" or proposal["work_type"]!="bounded_implementation":
            state = "Independent review"
        else:
            state = "Scope not yet reviewed"
        counts[state] += 1
        details[child] = {"title":proposal["title"],"parent":parent,"state":state,
                          "reviewed_component":source[2] if function else None,
                          "technical_requirements":technical,"formal_task_prerequisites":formal_tasks,
                          "formal_root_blockers":sorted(root_nodes),"release_holds":sorted(root_nodes & holds),
                          "stages":[{"id":stage["id"],"status":stage["status"]} for stage in stages]}
    return {"counts":dict(counts),"total":len(details),"revision":head,"entries":details}
