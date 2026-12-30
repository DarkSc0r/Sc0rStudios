"""Local development readiness and capability-bound roadmap preparation."""
import ast
from collections import Counter
import json
import re

from . import planning, repository as repo
from .development_checks import CHECKS as INVARIANTS
from .roadmap import digest

RECEIPT = "development-readiness-v9.json"
POLICY = "studio-function-implementation-v9"
TERMINAL = {"Checkpointed","Set aside","Already satisfied"}
BOOTSTRAP = tuple(f"D{i:02}" for i in range(1,8))

# Capabilities specify existing execution boundaries and acceptance, not patches.
CAPABILITIES = {
    "M04.02": ("studio/timeline.py", "source_usage",
               "Preserve the three existing usage measurements. Add coverage_status: unknown for unknown or nonpositive duration or invalid use; unused for zero use with positive duration; complete for use at or above duration; partial otherwise. Do not round the used seconds. Use exact types and finite comparisons inline; do not call private helpers.",
               (), ("M02.04",)),
    "L03.01": ("studio/style_import.py", "compare_metrics",
               "Preserve the existing four metric records and the percentage-point delta. For median_shot_seconds add relative_change_percent, rounded to two decimals using the unrounded source measurements; return None if either measure is missing or the baseline is zero. Never substitute zero for a missing measurement.",
               (), ("L04.01",)),
    "F03.01": ("studio/footage_index.py", "gap_lengths",
               "Sort numeric in-range timestamps before measuring adjacent gaps. Exclude bool and nonfinite values. Use list concatenation for the endpoints, without starred unpacking. Preserve zero-length gaps for duplicate samples and endpoints.",
               ("F02",), ()),
    "F05.02": ("studio/editorial.py", "duration_review",
               "Keep the report shape and coverage rules. Exclude malformed or reversed clips and clips without qualifying confidence. For legacy rows missing requires_visual_review default to True. Finite nonnegative start and finite end greater than start are required.",
               (), ()),
    "T03.01": ("studio/timeline.py", "project_marker",
               "Project a source marker only for finite, nonnegative numeric clocks and a half-open source range. Return None for invalid inputs. Preserve rounding to milliseconds and reject overflow.",
               (), ()),
    "M02.04": ("studio/timeline.py", "source_usage",
               "Keep unique_seconds and unused_seconds and add coverage_fraction for a valid positive duration, clamped to 0..1. Return None for coverage when duration is unknown or zero. Validate finite nonnegative duration and used values. Keep rounded unused seconds.",
               (), ()),
    "L04.01": ("studio/style_import.py", "compare_metrics",
               "Compare legacy Style DNA profiles that may lack optional metrics. Keep all four existing keys. Return None for an absent or nonfinite value and for its difference. Preserve percentage point math for comparable coverage. Keep valid existing rounding and do not mutate profiles.",
               (), ()),
    "C04.02": ("studio/publishing.py", "_stamp",
               "Format whole seconds as MM:SS, or H:MM:SS after an hour. Round down on valid values. Raise ValueError for negative, nonfinite or nonnumeric timestamps, including bool. Preserve legitimate chapter strings.",
               (), ()),

    "F04.02": ("studio/transcribe.py", "analysis_ranges",
               "Merge overlapping or touching transcript windows after clamping. Drop empty intervals. Keep explicit empty and default full-source behavior.",
               (), ()),
    "S03.04": ("studio/scripts.py", "script_title",
               "Return an empty title for explicit null. Preserve other values and existing whitespace and length rules.",
               (), ()),
    "S03.02": ("studio/scripts.py", "export",
               "For title-only legacy drafts, iterate over draft.get('sections') or [] instead of indexing missing or null sections. Preserve ordinary text and Markdown headings, existing hooks, and the function signature.",
               (), ()),
    "F03.03": ("studio/visual.py", "away_window",
               "Classify non-gameplay windows using the union of overlapping or adjacent away intervals. A nonpositive candidate duration is never an away window.",
               ("F02",), ()),
    "F05.01": ("studio/media.py", "short_candidates",
               "Exclude zero-length, reversed and nonfinite timing or score records before sorting or selecting Shorts. Keep overlapping-source suppression, deterministic score order, the existing threshold and the five-candidate cap.",
               ("F02",), ()),
    "F03.02": ("studio/visual.py", "region",
               "Clamp grayscale frame rectangle coordinates to the image bounds before extracting pixels. Preserve row-major bytes, return empty bytes for empty rectangles, and never index past available bytes.",
               ("F02",), ()),
    "F03.05": ("studio/visual.py", "distance",
               "Return 1.0 for an empty or unequal-length pair before the existing average. Preserve the existing normalized distance calculation for nonempty equally sized frame signatures.",
               ("F02",), ()),
    "F04.01": ("studio/transcribe.py", "caption_cues",
               "Return caption cues sorted by start time, preserving input order for equal starts and without changing the text or valid timings. Skip cues with nonfinite timing.",
               (), ()),
}
# Exact replacements of an existing, unique function body. These rules cannot
# introduce paths or calls outside the existing capability validator.
RECIPES = {
    "S03.04": (
        "    return value.strip()[:150] if isinstance(value, str) else value",
        "    if value is None:\n        return \"\"\n"
        "    return value.strip()[:150] if isinstance(value, str) else value",
    ),
    "F04.02": (
        "    return [(max(0, start), min(end, duration))\n"
        "            for start, end in (windows if windows is not None else [(0, duration)])]",
        "    windows = windows if windows is not None else [(0, duration)]\n"
        "    merged = []\n"
        "    for start, end in sorted(windows):\n"
        "        start, end = max(0, start), min(end, duration)\n"
        "        if end <= start:\n"
        "            continue\n"
        "        if merged and start <= merged[-1][1]:\n"
        "            merged[-1] = (merged[-1][0], max(merged[-1][1], end))\n"
        "        else:\n"
        "            merged.append((start, end))\n"
        "    return merged",
    ),
}


def recipe(child, before):
    if child not in RECIPES:
        return None
    anchor, replacement = RECIPES[child]
    if before.count(anchor) != 1:
        raise ValueError("The reviewed recipe anchor has changed")
    after = before.replace(anchor, replacement, 1)
    validate_edit(child,before,after)
    return after


# Independent prototypes can consume the existing Studio interfaces; they do not certify the parents.
BASELINE_CAPABILITIES = {"F02": ("studio/core.py","recording_offset")}
CALLS = {"any","all","len","min","max","sum","sorted","enumerate","zip","range",
         "bytes","float","int","isinstance","abs","bool","round","type","ValueError","divmod"}
METHODS = {"get","append","strip","endswith","join"}
NODES = (ast.Module,ast.FunctionDef,ast.arguments,ast.arg,ast.Name,ast.Load,ast.Store,
         ast.Assign,ast.AugAssign,ast.Return,ast.If,ast.For,ast.Break,ast.Continue,ast.Expr,
         ast.Compare,ast.BoolOp,ast.BinOp,ast.UnaryOp,ast.IfExp,ast.List,ast.Dict,ast.Tuple,
         ast.Constant,ast.JoinedStr,ast.FormattedValue,ast.Raise,ast.Call,ast.keyword,ast.Attribute,ast.Subscript,ast.Slice,ast.ListComp,
         ast.DictComp,ast.GeneratorExp,ast.comprehension,ast.Lambda,ast.operator,ast.unaryop,
         ast.boolop,ast.cmpop)


def fingerprint(queue, rows, checks):
    return digest({"policy": POLICY,"catalog":queue.state["catalog_digest"],"expansion":rows,
                   "capabilities":CAPABILITIES,"interfaces":BASELINE_CAPABILITIES,"checks":checks,
                   "planning_contracts":planning.CONTRACTS,"planning_limit":planning.MAX_PROPOSALS,"max_changed_lines":32,"max_repairs":2,"post_checks":INVARIANTS,"recipes":RECIPES,
                   "syntax":[node.__name__ for node in NODES],"calls":sorted(CALLS),
                   "methods":sorted(METHODS)})


def receipt(base, queue, rows, checks):
    path = base/RECEIPT
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf8"))
    if (data.get("policy_sha256") != fingerprint(queue,rows,checks)
            or not re.fullmatch(r"[0-9a-f]{40}",data.get("baseline",""))
            or not all(queue.entries.get(key,{}).get("state") == "Verified" for key in BOOTSTRAP)):
        return {}
    return data


def satisfied_prerequisite(proof, readiness):
    """Require Docker evidence recorded under the current reviewed contract receipt."""
    return (bool(readiness) and proof.get("satisfied") is True
            and proof.get("policy_sha256") == readiness.get("policy_sha256")
            and bool(re.fullmatch("[a-f0-9]{40}", proof.get("baseline","")))
            and bool(re.fullmatch("[a-f0-9]{64}", proof.get("snapshot_sha256",""))))


def rows_for(items, rows, readiness, admission=None, evidence=None):
    admission = admission or {}
    evidence = evidence or {}
    result = []
    for key, proposal in rows.items():
        if key not in CAPABILITIES:
            continue
        filename, function, objective, interfaces, siblings = CAPABILITIES[key]
        run_id = key + "-derived"
        record = items.get(run_id,{})
        waiting = [name for name in interfaces if name not in readiness.get("interfaces",())]
        waiting.extend(name for name in siblings
                       if items.get(name+"-derived",{}).get("status") != "Checkpointed"
                       and not satisfied_prerequisite(evidence.get(name,{}),readiness))
        if not (proposal["work_type"]=="bounded_implementation" and proposal["preferred_routing"]=="ollama-first"
                and proposal["parent_risk"] in {"low","medium"} and (proposal["version"] in {"0.2.2","0.3.0"} or key in planning.MANAGED)):
            status = "Scope requires review"
        elif record.get("status") in TERMINAL:
            status = record["status"]
        elif not readiness:
            status = "Development evidence required"
        elif waiting:
            status = "Technical prerequisite"
        elif key in planning.MANAGED and key not in admission.get("admitted",{}):
            status = ("Planning limit reached" if admission.get("failed",{}).get(key,0) >= planning.MAX_PROPOSALS
                      else "Awaiting planning")
        else:
            status = record.get("status","Ready")
        result.append({"id":run_id,"child":key,"title":proposal["title"],"status":status,
                       "commit":record.get("commit","")[:12],"blocked_by":waiting,"lane":POLICY})
    return result


def function_source(body, function):
    nodes = [node for node in ast.parse(body).body if isinstance(node,ast.FunctionDef) and node.name==function]
    if len(nodes)!=1 or nodes[0].decorator_list:
        raise ValueError("The declared function is missing or has decorators")
    node = nodes[0]
    return "\n".join(body.splitlines()[node.lineno-1:node.end_lineno])


def validate_edit(child, before, after):
    _,function,_,_,_=CAPABILITIES[child]
    try:
        old_tree, new_tree = ast.parse(before), ast.parse(after)
    except SyntaxError as exc:
        raise ValueError("Replacement function is not valid Python") from exc
    if len(old_tree.body)!=1 or len(new_tree.body)!=1 or not isinstance(new_tree.body[0],ast.FunctionDef):
        raise ValueError("Expected exactly one function")
    old, new = old_tree.body[0], new_tree.body[0]
    if (new.name!=function or old.name!=function or ast.dump(old.args)!=ast.dump(new.args)
            or bool(new.decorator_list) or ast.dump(old.returns or ast.Constant(None)) != ast.dump(new.returns or ast.Constant(None))):
        raise ValueError("The function signature and decorators are fixed")
    from difflib import SequenceMatcher
    delta = sum((j-i)+(n-m) for tag,i,j,m,n in SequenceMatcher(None,before.splitlines(),after.splitlines()).get_opcodes()
                if tag!="equal")
    if not 0 < delta <=32 or len(after.encode())>3900 or repo.SECRET.search(after):
        raise ValueError("The generated function exceeds its change limit")
    for node in ast.walk(new_tree):
        if not isinstance(node,NODES) or isinstance(node,ast.Name) and node.id.startswith("_"):
            raise ValueError("Only bounded data processing is permitted")
        if isinstance(node,ast.Attribute) and node.attr not in METHODS | {"overlapping_candidates"}:
            raise ValueError("Attribute outside the approved data operations")
        if isinstance(node,ast.Call):
            func=node.func
            if isinstance(func,ast.Name) and func.id in CALLS:
                continue
            if isinstance(func,ast.Attribute) and func.attr in METHODS and isinstance(func.value,(ast.Name,ast.Constant,ast.Call,ast.Subscript)):
                continue
            if (child=="F05.01" and isinstance(func,ast.Attribute) and func.attr=="overlapping_candidates"
                    and isinstance(func.value,ast.Name) and func.value.id=="core"):
                continue
            raise ValueError("Call outside the approved data operations")


def stored_scope(folder, key):
    child = key.removesuffix("-derived")
    file,_,objective,_,_=CAPABILITIES[child]
    value = json.loads((folder/("auto-"+key.lower().replace(".","-"))/"derived.json").read_text(encoding="utf8"))
    validate_edit(child,value["before"],value["after"])
    return child,objective,file,[(value["before"],value["after"])]


def roots(queue, items, readiness):
    """Separate release roots from local evidence and surface transitive fanout once."""
    counts=Counter()
    edges=[]
    for key,node in queue.nodes.items():
        for dep in node["depends_on"]:
            edges.append({"task":key,"requires":dep,
                          "policy":"release verification" if node["kind"]=="gate" or queue.nodes[dep]["kind"]=="gate"
                          else "formal prerequisite retained"})
    from functools import lru_cache

    @lru_cache(None)
    def ancestors(key):
        if key in queue.state.get("release_holds",{}):
            return {key}
        pending = queue.blockers(key)
        return {root for parent in pending for root in ancestors(parent)} if pending else {key}

    for key in queue.nodes:
        if queue.entries.get(key,{}).get("state")!="Verified":
            counts.update(ancestors(key))
    local = Counter()
    for item in items:
        if item["status"] in {"Development evidence required","Policy approval required","Bootstrap evidence required"}:
            local[item["status"]] += 1
        if item["status"]=="Technical prerequisite":
            local.update(item["blocked_by"])
    return {"edge_count":len(edges),"edges":edges,"verification_roots":dict(counts),
            "development_roots":dict(local),"approvals":{"release_hold":sorted(queue.state.get("release_holds",{})),
                                                        "s01_development":bool(readiness.get("s01"))}}
