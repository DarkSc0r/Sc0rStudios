"""Reviewed S01 refinements and fail-closed expansion eligibility."""
import json

from . import expansion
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
         'if(button){button.disabled=true;button.setAttribute("aria-busy","true");button.textContent="Opening file picker…"}'),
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


def plan(base):
    queue, rows = catalog(base)
    folder = base/"autonomous"
    path = folder/"state.json"
    items = json.loads(path.read_text(encoding="utf8"))["items"] if path.is_file() else {}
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
    return {"authorized":authorized,"paused":queue.state["paused"],"items":result,"roadmap":priorities}
