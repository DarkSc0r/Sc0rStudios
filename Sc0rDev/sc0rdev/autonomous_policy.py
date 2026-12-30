"""Reviewed S01 refinements and fail-closed expansion eligibility."""
from collections import Counter
import json
from statistics import median

from . import discovery, expansion, planning, roadmap_evidence, rolling_policy as rolling
from .roadmap import Queue, digest

GATE = "GATE-0.2.1"
SCOPES = {
    "S01.04-save-status": ("S01.04","Expose unsaved status from the Settings save button","web/app.js",[
        ('  if(indicator)indicator.hidden=!value;',
         """  if(indicator)indicator.hidden=!value;
  const save = document.querySelector('button[onclick="saveAllSettings()"]');
  if(save){
    if(value)save.setAttribute("aria-describedby","unsaved");
    else save.removeAttribute("aria-describedby");
  }""")]),
    "S01.05-focus-spacing": ("S01.05","Give focused sidebar items room when the navigation scrolls","web/style.css",[
        ("nav button:focus-visible{outline-offset:-3px}",
         "nav button:focus-visible{outline-offset:-3px;scroll-margin-inline:8px}")]),
    "S01.06-picker-progress": ("S01.06","Show and restore the native file-picker button label","web/app.js",[
        ('if(button){button.disabled=true;button.setAttribute("aria-busy","true")}',
         'if(button){button.disabled=true;button.setAttribute("aria-busy","true");button.textContent="Opening file pickerâ€¦"}'),
        ('if(button){button.removeAttribute("aria-busy");button.disabled=false}',
         'if(button){button.removeAttribute("aria-busy");button.disabled=false;button.textContent="Choose files"}')]),
}
CHECKS = ["studio-unittest","studio-browser"]
POLICY = "S01 local frontend refinements v1"
APPROVAL = "autonomous-policy.json"


def catalog(base, queue=None):
    queue = queue or Queue(base)
    imported = json.loads((base/expansion.CATALOG).read_text(encoding="utf8"))
    if imported["base_catalog"] != queue.state["catalog_digest"]:
        raise ValueError("The expansion no longer matches the approved parent catalog")
    return queue,{row["id"]:row for row in imported["data"]["children"]}


def fingerprint(queue):
    return digest({"policy":POLICY,"scopes":SCOPES,"checks":CHECKS,
                   "catalog":queue.state["catalog_digest"],"gate":GATE,"max_repairs":2})


def approved(base, queue):
    path = base/APPROVAL
    if not path.is_file():
        return False
    return json.loads(path.read_text(encoding="utf8")).get("policy_sha256") == fingerprint(queue)


def scope(key, folder=None):
    if folder is not None and key.endswith("-derived"):
        return discovery.stored_scope(folder,key)
    return SCOPES[key] if key in SCOPES else rolling.scope(key)


def workload(folder, entries, availability, stages=()):
    """Estimate queued worker time from recent local contract-to-result durations."""
    measured, current = [], []
    for key, record in entries.items():
        if record.get("status") != "Checkpointed":
            continue
        run = folder / ("auto-" + key.lower().replace(".", "-"))
        try:
            end = record.get("checkpointed_at") or (run / "report.json").stat().st_mtime
            start = (run / "contract.json").stat().st_mtime
        except OSError:
            continue
        if 0 < end - start <= 3600:
            measured.append((end, end - start))
            if key in stages:
                current.append((end,end-start))
    matched = len(current) >= 2
    seconds = [duration for _, duration in sorted(current if matched else measured, reverse=True)[:20]]
    ready = availability.get("Ready", 0) + availability.get("Ready reserve", 0)
    estimate = round(median(seconds)) if seconds else None
    return {"samples": len(seconds), "median_seconds": estimate, "ready": ready,
            "basis":"production stages" if matched else "recent checkpoints",
            "estimated_ready_seconds": ready * estimate if estimate is not None else None}


def plan(base, *, include_audit=False):
    queue, rows = catalog(base)
    folder = base/"autonomous"
    path = folder/"state.json"
    state = json.loads(path.read_text(encoding="utf8")) if path.is_file() else {}
    items = state.get("items",{})
    evidence = state.get("dependency_evidence",{})
    reviewed_path = base/"review-v020"/"state.json"
    reviewed = json.loads(reviewed_path.read_text(encoding="utf8")).get("items",{}) if reviewed_path.is_file() else {}
    authorized = approved(base,queue)
    local_window = (list(queue.blockers("S01")) == [GATE] and GATE in queue.state.get("release_holds",{})
                    and not queue.blockers(GATE))
    result = []
    for key,(child,title,_,_) in SCOPES.items():
        row = rows[child]
        item = items.get(key,{})
        if item.get("status") in {"Checkpointed","Set aside"}:
            status = item["status"]
        elif not authorized:
            status = "Policy approval required"
        elif (row["parent_id"] != "S01" or row["parent_risk"] != "low"
                or row["work_type"] != "bounded_implementation" or row["preferred_routing"] != "ollama-first"):
            status = "Scope requires review"
        elif queue.blockers("S01") and not local_window:
            status = "Dependency blocked"
        elif reviewed.get(child,{}).get("status") != "Checkpointed":
            status = "Review evidence required"
        else:
            status = item.get("status","Ready")
        result.append({"id":key,"child":child,"title":title,"status":status,
                       "commit":item.get("commit","")[:12],
                       "evidence":reviewed.get(child,{}).get("commit","")})
    priorities = []
    for version in ("0.2.2","0.3.0"):
        for key,node in queue.nodes.items():
            if node["kind"] != "task" or node["source"]["version"] != version:
                continue
            if queue.entries.get(key,{}).get("state") == "Verified":
                continue
            blockers = queue.blockers(key)
            risk = node["source"]["risk"]
            priorities.append({"id":key,"version":version,"risk":risk,"blocked_by":blockers,
                               "status":"Dependencies pending" if blockers else
                               ("Policy binding required" if risk == "low" else "Independent review required")})
    rolling_approved = rolling.approved(base,queue,rows,CHECKS)
    verified_gate = queue.entries.get(GATE,{}).get("state") == "Verified"
    sources = None
    if rolling_approved and (folder/"branch").is_dir() and path.is_file():
        from . import repository
        head = json.loads(path.read_text(encoding="utf8"))["head"]
        if len(head)!=40 or any(char not in "0123456789abcdef" for char in head):
            raise ValueError("Invalid autonomous source revision")
        pending_files = {item["file"] for key,item in rolling.EXACT_SCOPES.items() if key not in items}
        sources = {name:repository.git(folder/"branch","show",head+":"+name) for name in pending_files}
    scheduled = rolling.plan(items,rows,authorized=rolling_approved,
                             local_window=local_window or verified_gate,files=sources)
    readiness = discovery.receipt(base,queue,rows,CHECKS)
    derived = discovery.rows_for(items,rows,readiness,planning.read(base) if readiness else {}, evidence)
    all_items = result + scheduled + derived
    roots = discovery.roots(queue,all_items,readiness)
    edges = roots.pop("edges")
    payload = {"authorized":authorized or rolling_approved or bool(readiness), "paused":queue.state["paused"],
               "root_blockers":roots, "development_ready":bool(readiness),
               "items":all_items, "roadmap":priorities,
               "availability":dict(Counter(row["status"] for row in all_items)),
               "proposals_reviewed":len(rows), "window":rolling.WINDOW}
    payload["planning"] = planning.summary(base,derived)
    payload["planning"]["verified_prerequisites"] = sorted(
        key for key, proof in evidence.items() if discovery.satisfied_prerequisite(proof,readiness))
    payload["planning"]["decomposition"] = planning.decomposition(derived,ready=bool(readiness))
    payload["workload"] = workload(folder, items, payload["availability"], rolling.CHECKED_SCOPES)
    if include_audit:
        existing = {child:"Existing reviewed implementation" for child in reviewed
                    if reviewed[child].get("status") == "Checkpointed"}
        previous = base/"unattended-s01"/"state.json"
        if previous.is_file():
            old = json.loads(previous.read_text(encoding="utf8")).get("items",{})
            for child, key in (("S01.01","current-page-r2"),("S01.02","import-picker-hint"),
                               ("S01.03","import-layout")):
                status = old.get(key,{}).get("status")
                if status in {"Checkpointed","Set aside"}:
                    existing[child] = "Existing reviewed implementation" if status == "Checkpointed" else "Parked; existing attempt record retained"
        for item in all_items:
            if item["status"] == "Checkpointed":
                existing[item["child"]] = "Checkpointed independent slice; review parent acceptance separately"
        payload["audit"] = rolling.audit(queue,rows,scheduled+derived,existing)
        branch = folder/"branch"
        payload["audit"]["implementation"] = roadmap_evidence.reconcile(
            queue, rows, all_items, branch, state.get("head") if branch.is_dir() else None,
            {child: outcome for child,outcome in existing.items() if "Parked" not in outcome})
        payload["audit"]["work_types"] = dict(Counter(row["work_type"] for row in rows.values()))
        payload["audit"]["development_graph"] = {**roots,"edges":edges,
            "independent_slices":{key:{"interfaces":rule[3],"siblings":rule[4]}
                                  for key,rule in discovery.CAPABILITIES.items()}}
    return payload
