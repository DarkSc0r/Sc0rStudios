"""Standing authorization for reviewed, exact Studio improvements."""
import json
from collections import Counter
from pathlib import Path

from .roadmap import digest
from .standing_checks import CHECKED_SCOPES

POLICY = "studio-routine-implementation-v14"
RECEIPT = "autonomous-standing-v14.json"
WINDOW = 30
FILES = {"web/app.js", "web/workspace.js", "web/style.css", "studio/scripts.py"}
PARENTS = {"S01", "S02", "S03"}
PRODUCTION_FILES = {
    "F03": {"studio/visual.py", "studio/footage_index.py", "studio/footage_intel.py",
            "studio/event_sequences.py", "studio/temporal_events.py", "studio/event_eval.py", "studio/edit_quality.py", "studio/annotations.py"},
    "F04": {"studio/editorial.py", "studio/jobs.py"},
    "F05": {"studio/editorial.py", "studio/media.py"},
}
STYLE_PARENTS = {"L01", "L03", "L04"}
STYLE_FILE = "studio/style_import.py"
NARRATIVE_SCOPE = ("P03.02", "0.7.0", "studio/editorial.py")
QUALITY_SCOPES = {"R04.03", "R05.02"}
QUALITY_FILES = {"studio/media.py", "studio/edit_quality.py"}
REVIEWED_BACKEND = {
    "T03.01": "studio/timeline.py", "M02.04": "studio/timeline.py",
    "C04.02": "studio/publishing.py", "L03.01": "studio/style_reference.py",
    "M04.02": "studio/music.py",
    "M05.01": "studio/music.py", "U02.01": "studio/music.py",
    "R04.01": "studio/media.py", "R04.02": "studio/edit_quality.py",
    "L03.05": "studio/style_import.py", "P03.01": "studio/editorial.py",
    "M02.03": "studio/timeline.py",

}
DRAFT_CONTRACTS = {
    "T03.01": "studio/cut_model.py", "M02.04": "studio/cut_model.py",
    "R04.01": "studio/cut_playback.py", "R04.03": "studio/cut_playback.py",
}
ACTIVE = {"Preparing", "Running", "Reviewing"}
FINAL = {"Checkpointed", "Set aside"}
SCOPES = json.loads(Path(__file__).with_name("rolling_scopes.json").read_text(encoding="utf8"))
EXACT_SCOPES = {}
for name in ("rolling_batch_3.json", "rolling_batch_4.json", "rolling_batch_5.json", "rolling_batch_6.json", "rolling_batch_7.json", "rolling_batch_8.json", "rolling_batch_9.json", "rolling_batch_10.json", "rolling_batch_11.json", "rolling_batch_12.json", "production_stages.json", "editing_stages.json"):
    BATCH = json.loads(Path(__file__).with_name(name).read_text(encoding="utf8"))
    if SCOPES.keys() & BATCH.keys():
        raise ValueError("Duplicate standing scope identifier")
    SCOPES.update(BATCH)
    EXACT_SCOPES.update(BATCH)


def validate_dependencies(scopes):
    """Reject unknown and circular standing-scope prerequisites at startup."""
    visited, active = set(), set()

    def check(key):
        if key not in scopes or key in active:
            raise ValueError("Invalid standing-scope prerequisite: " + key)
        if key in visited:
            return
        active.add(key)
        for dependency in scopes[key]["requires"]:
            check(dependency)
        active.remove(key)
        visited.add(key)

    for key in scopes:
        check(key)


EDITING_SCOPES = frozenset(json.loads(Path(__file__).with_name("editing_stages.json").read_text(encoding="utf8")))
validate_dependencies(SCOPES)
if not set(CHECKED_SCOPES).issubset(EXACT_SCOPES):
    raise ValueError("A standing fixture has no bounded implementation scope")


def scope(key):
    item = SCOPES[key]
    return item["child"], item["title"], item["file"], item["edits"]


def fingerprint(queue, rows, checks):
    return digest({"policy": POLICY, "catalog": queue.state["catalog_digest"], "expansion": rows,
                   "scopes": SCOPES, "files": sorted(FILES), "parents": sorted(PARENTS),
                   "production_files": {parent: sorted(files) for parent, files in PRODUCTION_FILES.items()},
                   "reviewed_backend": REVIEWED_BACKEND, "draft_contracts": DRAFT_CONTRACTS, "style_parents": sorted(STYLE_PARENTS), "style_file": STYLE_FILE,
                   "narrative_scope": NARRATIVE_SCOPE,
                   "quality_scopes": sorted(QUALITY_SCOPES), "quality_files": sorted(QUALITY_FILES),
                   "window": WINDOW, "checks": checks, "max_repairs": 2,
                   "approved_fixtures": CHECKED_SCOPES, "max_anchor_bytes": 1800, "max_replacement_bytes": 2200})


def approved(base, queue, rows, checks):
    receipt = base / RECEIPT
    return receipt.is_file() and json.loads(receipt.read_text(encoding="utf8")).get("policy_sha256") == fingerprint(queue, rows, checks)


def allowed(key, row):
    item = SCOPES[key]
    edits = item["edits"]
    parent, filename = row["parent_id"], item["file"]
    stable_ui = parent in PARENTS and row["version"] == "0.2.2" and filename in FILES
    production = key in EXACT_SCOPES and row["version"] == "0.3.0" and filename in PRODUCTION_FILES.get(parent, ())
    style = key in EXACT_SCOPES and row["version"] == "0.4.0" and parent in STYLE_PARENTS and filename == STYLE_FILE
    narrative = key in EXACT_SCOPES and (row["id"], row["version"], filename) == NARRATIVE_SCOPE
    quality = key in EXACT_SCOPES and row["version"] == "0.9.0" and row["id"] in QUALITY_SCOPES and filename in QUALITY_FILES
    reviewed = key in EXACT_SCOPES and REVIEWED_BACKEND.get(row["id"]) == filename
    reviewed = reviewed or (key in EDITING_SCOPES and DRAFT_CONTRACTS.get(row["id"]) == filename)
    return ((stable_ui or production or style or narrative or quality or reviewed) and row["parent_risk"] in {"low", "medium"}
            and row["work_type"] == "bounded_implementation" and row["preferred_routing"] == "ollama-first"
            and key.startswith(row["id"]+"-")
            and 1 <= len(edits) <= 2 and all(
                0 < len(old.encode()) <= 1800 and 0 < len(new.encode()) <= 2200 and old != new
                for old, new in edits)
            and all(dep in SCOPES and dep != key for dep in item["requires"]))


def applicability(body, changes):
    """Require unique source anchors and avoid re-applying a completed transformation."""
    # An edit can append to its own original anchor. Detect the final text first.
    if all(body.count(new) == 1 for _,new in changes):
        return "Already satisfied"
    if any(body.count(old) != 1 for old,_ in changes):
        return "Source anchor pending"
    return "Ready"


def integrated_prerequisite(key,record,rows,body):
    """A reviewed exact replacement on the current baseline can satisfy a fresh prerequisite."""
    if record or key not in EXACT_SCOPES or body is None:
        return False
    child=SCOPES[key]["child"]
    return child in rows and allowed(key,rows[child]) and applicability(body,SCOPES[key]["edits"])=="Already satisfied"


def plan(items, rows, *, authorized, local_window, files=None):
    result = []
    for key, item in SCOPES.items():
        child = item["child"]
        record = items.get(key, {})
        saved = record.get("status")
        waiting = [dep for dep in item["requires"] if items.get(dep, {}).get("status") != "Checkpointed"
                   and not (authorized and local_window and integrated_prerequisite(
                       dep,items.get(dep),rows,(files or {}).get(SCOPES[dep]["file"])))]
        if saved in FINAL:
            status = saved
        elif not authorized:
            status = "Policy approval required"
        elif child not in rows or not allowed(key, rows[child]):
            status = "Scope requires review"
        elif not local_window:
            status = "Bootstrap evidence required"
        elif waiting:
            status = "Technical prerequisite"
        elif not saved and files is not None and key in EXACT_SCOPES:
            status = applicability(files[SCOPES[key]["file"]],SCOPES[key]["edits"])
        else:
            status = saved or "Ready"
        result.append({"id": key, "child": child, "title": item["title"], "status": status,
                       "blocked_by": waiting, "lane": POLICY, "commit": record.get("commit", "")[:12]})
    slots = max(0, WINDOW - sum(row["status"] in ACTIVE for row in result))
    for row in result:
        if row["status"] == "Ready":
            if slots:
                slots -= 1
            else:
                row["status"] = "Ready reserve"
    return result


def audit(queue, rows, scheduled, reconciled):
    bound = {item["child"] for item in scheduled}
    result = {}
    for key, row in rows.items():
        parent = row["parent_id"]
        if key in reconciled:
            decision = reconciled[key]
        elif queue.entries.get(parent, {}).get("state") == "Verified":
            decision = "Verified parent; child evidence not independently credited"
        elif key in bound:
            decision = "Bound independent slice; formal acceptance pending"
        elif row["parent_risk"] == "high" or row["work_type"] == "architecture_or_high_risk_implementation":
            decision = "Independent review required"
        elif queue.blockers(parent):
            decision = "Formal dependencies pending"
        else:
            decision = "Reviewed execution scope needed"
        result[key] = decision
    return {"total": len(result), "counts": dict(Counter(result.values())), "proposals": result}
