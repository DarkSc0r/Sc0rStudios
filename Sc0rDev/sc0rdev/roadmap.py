"""Import roadmap data and dispatch only explicitly authorized scopes."""
import copy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from zipfile import ZipFile

from .repository import git
from .tasks import run, validate_task, write_json


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()


def load_catalog(archive):
    with ZipFile(archive) as zipped:
        matches = [item for item in zipped.infolist() if item.filename in {"BACKLOG.json","docs/roadmap/BACKLOG.json"}]
        if len(matches) != 1 or matches[0].file_size > 2_000_000:
            raise ValueError("Expected one bounded BACKLOG.json in the roadmap archive")
        catalog = json.loads(zipped.read(matches[0]))
    if catalog["schema_version"] not in (1,"1"):
        raise ValueError("Unsupported roadmap schema")
    return catalog


def build_graph(catalog):
    nodes, membership = {}, []
    for item in catalog["tasks"]:
        key = item["id"]
        if (not re.fullmatch(r"[A-Z][0-9]{2,4}",key) or key in nodes
                or item["risk"] not in {"low","medium","high"}
                or type(item["approval_required"]) is not bool
                or type(item["max_local_repairs"]) is not int
                or not 0 <= item["max_local_repairs"] <= 2):
            raise ValueError(f"Invalid roadmap task: {key}")
        nodes[key] = {"kind":"task", "depends_on":list(item["depends_on"]), "source":item}
    for item in catalog["milestones"]:
        key = item["gate_id"]
        if not re.fullmatch(r"GATE-[0-9]+[.][0-9]+[.][0-9]+(?:-RC)?",key) or key in nodes:
            raise ValueError(f"Invalid or duplicate gate: {key}")
        membership.extend(item["tasks"])
        nodes[key] = {"kind":"gate", "depends_on":item["requires"] + item["tasks"], "source":item}
    if sorted(membership) != sorted(k for k,v in nodes.items() if v["kind"] == "task"):
        raise ValueError("Each task must belong to exactly one milestone")
    visited, active = set(), set()

    def visit(key):
        if key in active or key not in nodes:
            raise ValueError(f"Invalid roadmap dependency: {key}")
        if key not in visited:
            active.add(key)
            for dependency in nodes[key]["depends_on"]:
                visit(dependency)
            active.remove(key)
            visited.add(key)

    for key in nodes:
        visit(key)
    return nodes


class Queue:
    def __init__(self, base, catalog=None):
        self.base = base.resolve()
        self.path = self.base/"roadmap-state.json"
        if self.path.exists():
            self.state = json.loads(self.path.read_text(encoding="utf8"))
            if catalog is not None and digest(catalog) != self.state["catalog_digest"]:
                raise ValueError("A different roadmap is already imported. Explicit migration is required.")
        elif catalog is not None:
            self.state = {"catalog":catalog, "catalog_digest":digest(catalog),
                          "entries":{}, "paused":False, "events":[]}
        else:
            raise ValueError("Import a roadmap first")
        if digest(self.state["catalog"]) != self.state["catalog_digest"]:
            raise ValueError("The imported roadmap catalog has changed")
        self.nodes = build_graph(self.state["catalog"])
        self.entries = self.state["entries"]
        if catalog is not None and not self.path.exists():
            self.save("imported")

    def save(self, event, **details):
        self.state["events"].append({"at":stamp(),"event":event,**details})
        self.base.mkdir(parents=True,exist_ok=True)
        write_json(self.path,self.state)

    def attach(self, root):
        root = root.resolve()
        if self.base.is_relative_to(root) or Path(git(root,"rev-parse","--show-toplevel").strip()).resolve() != root:
            raise ValueError("Select a Git root and keep queue storage outside that repository")
        bound = self.state.get("repository")
        if bound and root != Path(bound):
            raise ValueError("This queue is bound to a different repository")
        self.state["repository"] = str(root)
        return root

    def blockers(self, key):
        return [d for d in self.nodes[key]["depends_on"]
                if self.entries.get(d,{}).get("state") != "Verified"]

    def hold_release(self, key, reason):
        if self.nodes[key]["kind"] != "gate" or len(reason.strip()) < 20:
            raise ValueError("A release hold needs a milestone gate and a documented reason")
        if self.entries.get(key,{}).get("state") == "Verified":
            raise ValueError("A previously verified release requires independent incident review")
        self.state.setdefault("release_holds",{})[key] = reason.strip()
        self.save("release_hold",id=key,reason=reason.strip())

    def dispatch_blockers(self, key, entry):
        blocked = self.blockers(key)
        gate = entry.get("local_gate")
        if gate in blocked and gate in self.state.get("release_holds",{}) and not self.blockers(gate):
            blocked.remove(gate)
        return blocked

    def authorize(self, key, root, task, *, local_only=False, revision_note=None):
        root = self.attach(root)
        node = self.nodes[key]
        if node["kind"] != "task" or (node["source"]["risk"] == "high" or node["source"].get("preferred_executor") != "ollama-first"):
            raise ValueError("High-risk tasks, reviewer-assigned tasks and milestone gates require independent review")
        prior = self.entries.get(key,{})
        history = list(prior.get("review_history",[]))
        if prior.get("state") == "Awaiting review":
            if not local_only or not prior.get("local_gate") or not revision_note or len(revision_note.strip()) < 20:
                raise ValueError("An awaiting local proposal needs an explicit rejection note before revision")
            previous = prior["task"]
            previous_id = previous["id"]
            state = json.loads((self.base/previous_id/"state.json").read_text(encoding="utf8"))
            if state["state"] != "Awaiting approval":
                raise ValueError("Only an unapproved local proposal can be rejected for revision")
            history.append({"run_id":previous_id,"report":prior["report"],
                            "attempts":len(state["attempts"]),"reason":revision_note.strip()})
        elif revision_note is not None or prior.get("state") not in {None,"Authorized","Escalated"}:
            raise ValueError("Resolve the existing review before changing the scope")
        validate_task(task)
        local_gate = None
        if local_only:
            if (node["source"]["risk"] != "low" or task["risk"] != "low"
                    or task["role"] != "Sc0rUI" or task["required_tests"] != ["studio-unittest"]
                    or task["permitted_commands"] != ["studio-unittest"]
                    or any(not re.fullmatch(r"web/[A-Za-z0-9_-]+[.](html|css|js)",name)
                           for name in task["allowed"])):
                raise ValueError("Local development during a release hold is limited to low-risk Studio UI files and isolated unit tests")
            blocked = self.blockers(key)
            if (len(blocked) != 1 or blocked[0] not in self.state.get("release_holds",{})
                    or self.blockers(blocked[0])):
                raise ValueError("A documented release hold must be the only outstanding dependency")
            local_gate = blocked[0]
        if not task["id"].startswith("roadmap-"+key.lower()+"-"):
            raise ValueError("Use a unique run ID beginning with roadmap-"+key.lower()+"-")
        if (self.base/task["id"]/"state.json").exists():
            raise ValueError("A previous run exists. Approve a new ID to retry.")
        if any(v.get("task",{}).get("id") == task["id"] for k,v in self.entries.items() if k != key):
            raise ValueError("Run ID is already reserved")
        if task.get("max_repairs",2) > node["source"]["max_local_repairs"]:
            raise ValueError("Scope exceeds the roadmap repair limit")
        if history:
            previous_scope = prior["task"]
            if (not local_only or set(task["allowed"])-set(previous_scope["allowed"])
                    or set(previous_scope["forbidden"])-set(task["forbidden"])):
                raise ValueError("The approved local revision cannot expand the previous file scope")
            attempt_limit = prior.get("attempt_limit",1+previous_scope.get("max_repairs",2))
            if sum(item["attempts"] for item in history) + 1 + task.get("max_repairs",2) > attempt_limit:
                raise ValueError("Revision exceeds the original attempt budget")
        self.entries[key] = {"state":"Authorized","task":copy.deepcopy(task),"scope":digest(task),
                             "revision":git(root,"rev-parse","HEAD").strip(),"approved_at":stamp()}
        if local_gate:
            self.entries[key]["local_gate"] = local_gate
        if history:
            self.entries[key].update(review_history=history,attempt_limit=attempt_limit)
        event = "local_revision_authorized" if revision_note else "local_scope_authorized" if local_gate else "scope_authorized"
        self.save(event,id=key,run_id=task["id"])

    def verify(self, key, root, revision, note):
        root = self.attach(root)
        prior = self.entries.get(key,{})
        hold = self.state.get("release_holds",{}).get(key)
        if hold:
            raise ValueError("Release hold: " + hold)
        if self.blockers(key):
            raise ValueError("Verify dependencies first: " + ", ".join(self.blockers(key)))
        if prior.get("state") in {"Running","Authorized","Verified"}:
            raise ValueError("This task cannot be verified in its current state")
        if not re.fullmatch(r"[a-f0-9]{40,64}",revision) or len(note.strip()) < 20:
            raise ValueError("Supply a full commit ID and a review note describing the evidence")
        if git(root,"rev-parse","--verify",revision+"^{commit}").strip() != revision:
            raise ValueError("Review must reference a commit")
        git(root,"merge-base","--is-ancestor",revision,"HEAD")
        for dependency in self.nodes[key]["depends_on"]:
            git(root,"merge-base","--is-ancestor",self.entries[dependency]["verified_revision"],revision)
        if prior.get("state") == "Awaiting review":
            folder = self.base/prior["task"]["id"]
            run_state = json.loads((folder/"state.json").read_text(encoding="utf8"))
            if run_state["state"] != "Completed":
                raise ValueError("Approve the validated proposal before recording its integration")
            for name, hashes in run_state["owned"].items():
                content = git(root,"show",revision+":"+name)
                # Git normalizes line endings for the reviewed patch.
                actual = hashlib.sha256(content.encode("utf8")).hexdigest()
                if actual != hashes[1]:
                    raise ValueError("The commit does not contain the exact reviewed file: " + name)
        self.entries[key] = {**prior,"state":"Verified","verified_revision":revision,"review":note.strip()}
        self.save("verified",id=key,revision=revision)

    def status(self):
        return {"paused":self.state["paused"], "last_event":self.state["events"][-1],
                "items":[{"id":key,"kind":node["kind"],"title":node["source"].get("title",key),
                          "state":self.entries.get(key,{}).get("state","Unverified"),
                          "blocked_by":self.blockers(key),
                          "local_blocked_by":self.dispatch_blockers(key,self.entries.get(key,{})),
                          "local_only":bool(self.entries.get(key,{}).get("local_gate")),
                          "release_hold":self.state.get("release_holds",{}).get(key),
                          "reason":self.entries.get(key,{}).get("reason",""),
                          "report":self.entries.get(key,{}).get("report")}
                         for key,node in self.nodes.items()]}

    def advance(self, root, config, limit):
        root = self.attach(root)
        if not 1 <= limit <= 20:
            raise ValueError("Limit must be 1ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Å“20")
        if self.state["paused"]:
            return {"stop":"Paused","runs":[]}
        for item in self.entries.values():
            if item["state"] == "Verified":
                git(root,"merge-base","--is-ancestor",item["verified_revision"],"HEAD")
        for key, entry in self.entries.items():
            if entry["state"] == "Escalated":
                return {"stop":"Escalated","id":key,"reason":entry["reason"],"runs":[]}
        if all(self.entries.get(key,{}).get("state") == "Verified" for key in self.nodes):
            return {"stop":"Complete","runs":[]}
        results = []
        revision = git(root,"rev-parse","HEAD").strip()
        for key in self.nodes:
            entry = self.entries.get(key,{})
            if entry.get("state") not in {"Authorized","Running"} or self.dispatch_blockers(key,entry):
                continue
            task = entry["task"]
            if revision != entry["revision"] or digest(task) != entry["scope"]:
                entry.update(state="Escalated",reason="Approval no longer matches the repository revision or scope")
                self.save("escalated",id=key)
                return {"stop":"Escalated","id":key,"reason":entry["reason"],"runs":results}
            entry["state"] = "Running"
            self.save("dispatch",id=key)
            try:
                result = run(root,task,config,self.base,isolated=True,expected_revision=revision)
            except (OSError,ValueError,RuntimeError) as exc:
                result = {"state":"Blocked","reason":str(exc)[:1000]}
            outcome = result["state"]
            reason = result.get("reason","")
            if outcome == "Deferred":
                entry.update(state="Authorized",reason=reason,report=task["id"]+"/report.json")
                self.save("resource_deferred",id=key)
                return {"stop":"Waiting for resources","id":key,"reason":reason,"runs":results}
            entry.update(state="Awaiting review" if outcome in {"Awaiting approval","Completed"} else "Escalated",
                         reason=reason,report=task["id"]+"/report.json")
            self.save("proposal_ready" if entry["state"] == "Awaiting review" else "escalated",id=key,outcome=outcome)
            results.append({"id":key,"state":entry["state"],"reason":reason,"report":entry["report"]})
            if entry["state"] == "Escalated" or len(results) >= limit:
                break
        if results and results[-1]["state"] == "Escalated":
            return {"stop":"Escalated","runs":results}
        awaiting = [key for key,entry in self.entries.items() if entry.get("state") == "Awaiting review"]
        if awaiting:
            return {"stop":"Awaiting review","review_required":awaiting,"runs":results}
        return {"stop":"No approved dependency-ready tasks","runs":results}
