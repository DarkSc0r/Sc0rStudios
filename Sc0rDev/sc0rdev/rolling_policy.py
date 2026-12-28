"""Standing authorization for reviewed, exact Studio improvements."""
import json
from collections import Counter
from pathlib import Path

from .roadmap import digest

POLICY = "studio-routine-implementation-v2"
RECEIPT = "autonomous-standing-v2.json"
WINDOW = 25
FILES = {"web/app.js", "web/workspace.js", "web/style.css", "studio/scripts.py"}
PARENTS = {"S01", "S02", "S03"}
ACTIVE = {"Preparing", "Running", "Reviewing"}
FINAL = {"Checkpointed", "Set aside"}
SCOPES = json.loads(Path(__file__).with_name("rolling_scopes.json").read_text(encoding="utf8"))


def scope(key):
    item = SCOPES[key]
    return item["child"], item["title"], item["file"], item["edits"]


def fingerprint(queue, rows, checks):
    return digest({"policy": POLICY, "catalog": queue.state["catalog_digest"], "expansion": rows,
                   "scopes": SCOPES, "files": sorted(FILES), "parents": sorted(PARENTS),
                   "window": WINDOW, "checks": checks, "max_repairs": 2,
                   "max_anchor_bytes": 1800, "max_replacement_bytes": 2200})


def approved(base, queue, rows, checks):
    receipt = base / RECEIPT
    return receipt.is_file() and json.loads(receipt.read_text(encoding="utf8")).get("policy_sha256") == fingerprint(queue, rows, checks)


def allowed(key, row):
    item = SCOPES[key]
    edits = item["edits"]
    return (row["parent_id"] in PARENTS and row["parent_risk"] in {"low", "medium"}
            and row["version"] == "0.2.2" and row["work_type"] == "bounded_implementation"
            and row["preferred_routing"] == "ollama-first"
            and key.startswith(row["id"]+"-") and item["file"] in FILES
            and 1 <= len(edits) <= 2 and all(
                0 < len(old.encode()) <= 1800 and 0 < len(new.encode()) <= 2200 and old != new
                for old, new in edits)
            and all(dep in SCOPES and dep != key for dep in item["requires"]))


def plan(items, rows, *, authorized, local_window):
    result = []
    for key, item in SCOPES.items():
        child = item["child"]
        record = items.get(key, {})
        saved = record.get("status")
        waiting = [dep for dep in item["requires"] if items.get(dep, {}).get("status") != "Checkpointed"]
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
