"""Redacted projections of Sc0rDev state for local and private-network clients."""
from collections import Counter
from datetime import datetime
import http.client
import json
from pathlib import Path
import re
import shutil
import subprocess
import time

from . import autonomous_policy, expansion
from .provider import Ollama
from .resources import windows_metrics
from .review_batch import SCOPES
from .roadmap import Queue

STAGES = {"Pending","Planning","Implementing","Repairing","Testing","Reviewing","Deferred",
          "Awaiting approval","Awaiting review","Completed","Checkpointed","Failed","Blocked",
          "Set aside","Authorized","Running","Escalated","Verified","Drafting"}
EVENTS = {"verified":"Roadmap item verified","release_hold":"Release hold recorded",
          "local_scope_authorized":"Local scope authorized","scope_authorized":"Scope authorized",
          "local_revision_authorized":"Local revision authorized","dispatch":"Task dispatched",
          "proposal_ready":"Proposal ready","escalated":"Codex review requested",
          "pause":"Development paused","resume":"Development resumed",
          "resource_deferred":"Waiting for resources","imported":"Roadmap imported"}
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{0,69}")
INFERENCE = {"Planning","Implementing","Repairing","Reviewing"}


def identifier(value):
    return value if isinstance(value,str) and IDENTIFIER.fullmatch(value) else None


def read(path, base):
    try:
        if path.is_symlink() or not path.resolve().is_relative_to(base) or path.stat().st_size > 4_000_000:
            return {}
        data = json.loads(path.read_text(encoding="utf8"))
        return data if isinstance(data,dict) else {}
    except (FileNotFoundError,ValueError):
        return {}


def timestamp(value):
    try:
        return int(datetime.fromisoformat(value).timestamp())
    except (ValueError,TypeError,OverflowError):
        return 0


def ollama_status(endpoint):
    provider = Ollama(endpoint,5,2048)
    connection = http.client.HTTPConnection(provider.host,provider.port,timeout=.8)
    try:
        connection.request("GET","/api/ps")
        response = connection.getresponse()
        if response.status != 200:
            return {"state":"Unavailable","models":[]}
        data = json.loads(response.read(65_536))
        names = [item.get("name","") for item in data.get("models",[]) if isinstance(item,dict)]
        return {"state":"Online","models":[name for name in names if isinstance(name,str)
                and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,79}",name)][:8]}
    except (OSError,ValueError,AttributeError,http.client.HTTPException):
        return {"state":"Offline","models":[]}
    finally:
        connection.close()


def docker_status():
    executable = shutil.which("docker.exe") or shutil.which("docker")
    if not executable:
        return {"state":"Unavailable","message":"Docker CLI is not installed or not on PATH."}
    try:
        result = subprocess.run([executable,"info","--format","{{.OSType}}"],
                                capture_output=True,text=True,timeout=1.5,check=False)
    except (OSError,subprocess.TimeoutExpired):
        return {"state":"Unavailable","message":"Docker Desktop's Linux engine is not responding. Start Docker Desktop and retry."}
    if result.returncode == 0 and result.stdout.strip().lower() == "linux":
        return {"state":"Online","message":"Docker Linux engine responds. Sc0rDev still requires a passing isolation probe before dispatch."}
    return {"state":"Unavailable","message":"Docker Desktop's Linux engine is not responding. Start Docker Desktop and retry."}


def snapshot(base, endpoint="http://127.0.0.1:11434"):
    base = base.resolve()
    queue = Queue(base)
    now = int(time.time())
    standing = read(base/"unattended-s01"/"state.json",base).get("items",{})
    review = read(base/"review-v020"/"state.json",base)
    checkpoints = []
    for key,item in {**standing,**review.get("items",{})}.items():
        status = item.get("status")
        commit = item.get("commit","")
        if identifier(key) and status in STAGES:
            checkpoints.append({"id":key,"status":status,
                                "commit":commit[:8] if re.fullmatch(r"[a-f0-9]{40,64}",commit) else ""})
    sessions = [read(base/("monitor-"+mode+".json"),base) for mode in ("watcher","review","autonomous")]
    live = [s for s in sessions if s and s.get("status") != "Stopped"
            and 0 <= now-int(s.get("heartbeat",0)) <= 25]
    last_session = max(live or sessions,key=lambda s:s.get("heartbeat",0),default={})
    tasks = []
    model_work = Counter()
    models = {}
    escalations = []
    for folder in (base,base/"unattended-s01",base/"review-v020",base/"autonomous"):
        if not folder.is_dir():
            continue
        for path in folder.glob("*/state.json"):
            state = read(path,base)
            ident = identifier(state.get("id"))
            if not ident:
                continue
            at = int(path.stat().st_mtime)
            stage = state.get("state","")
            if stage not in STAGES:
                continue
            attempts = state.get("attempts",[])
            tasks.append({"id":ident,"stage":stage,"attempts":len(attempts),"updated":at})
            if folder.name=="autonomous":
                for attempt in attempts:
                    seconds=attempt.get("seconds")
                    if type(seconds) in (int,float) and 0 <= seconds <= 10000:
                        model_work["seconds"] += seconds
                        model_work["attempts"] += 1
                        passed = attempt.get("outcome") == "passed"
                        model_work["passed"] += passed
                        name = attempt.get("model")
                        if isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,79}", name):
                            row = models.setdefault(name, Counter())
                            row["attempts"] += 1
                            row["passed"] += passed
                            row["seconds"] += seconds
                            for field in ("output_tokens", "load_seconds"):
                                value = attempt.get(field)
                                if type(value) in (int, float) and 0 <= value <= 1_000_000:
                                    row[field] += value
            if stage in {"Failed","Blocked","Escalated"}:
                escalations.append({"id":ident,"stage":stage})
    tasks.sort(key=lambda item:item["updated"],reverse=True)
    active = [task for task in tasks if any(task["updated"] >= s.get("started",now) for s in live)
              and task["stage"] in {"Planning","Implementing","Repairing","Testing","Reviewing","Deferred"}]
    roadmap = []
    ready = []
    membership = {child: key.removeprefix("GATE-") for key, node in queue.nodes.items()
                  if node["kind"] == "gate" for child in node["source"].get("tasks", [])}
    for key,node in queue.nodes.items():
        entry = queue.entries.get(key,{})
        blockers = queue.blockers(key)
        state = entry.get("state")
        if state in {"Authorized","Running"} and not queue.dispatch_blockers(key,entry):
            ready.append(key)
        if state == "Escalated":
            escalations.append({"id":key,"stage":"Escalated"})
        if key in queue.state.get("release_holds",{}):
            status = "Release hold"
        elif state in STAGES:
            status = state
        elif blockers:
            status = "Blocked"
        else:
            status = "Unverified"
        roadmap.append({"id":key,"kind":node["kind"],"status":status,"blocked_by":blockers,
                        "title": str(node["source"].get("title") or node["source"].get("name") or key)[:160],
                        "version": membership.get(key, key.removeprefix("GATE-"))})
    events = [{"id":identifier(row.get("id")),"activity":EVENTS[row["event"]],"at":timestamp(row.get("at"))}
              for row in queue.state["events"][-30:] if row.get("event") in EVENTS]
    events.extend({"id":item["id"],"activity":item["stage"],"at":item["updated"]}
                  for item in tasks[:12])
    events.sort(key=lambda row:row["at"],reverse=True)
    auto = {"authorized":False,"items":[],"roadmap":[]}
    groups = {}
    if (base/expansion.CATALOG).is_file():
        auto = autonomous_policy.plan(base)
        auto["items"] = [{key:value for key,value in item.items() if key!="evidence"} for item in auto["items"]]
        auto["running"] = any(s.get("mode")=="autonomous" for s in live)
        plan = expansion.preview(base)
        groups = plan["other_children"]
    metrics = {"disk_free_gb":round(shutil.disk_usage(base).free/1e9,2),**windows_metrics(gpu_engines=True)}
    llm = ollama_status(endpoint)
    dependencies = {
        "docker":docker_status(),
        "ollama":{"state":llm["state"],"message":
                  "Installed local Ollama service is available; no cloud fallback is configured."
                  if llm["state"] == "Online" else
                  "Local Ollama is unavailable. Sc0rDev will not use a cloud model."},
    }
    assignments = read(base/"autonomous-model-status.json",base)
    assigned = assignments.get("implementation")
    if live and isinstance(assigned,str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,79}",assigned):
        llm["worker_model"] = assigned
    llm["inference"] = "Local generation or review stage" if any(t["stage"] in INFERENCE for t in active) else "No Sc0rDev inference stage"
    last_activity = max([int(last_session.get("last_activity",0)),*[t["updated"] for t in tasks],
                         *[row["at"] for row in events]])
    escalations.extend({"id":item["id"],"stage":"Set aside"} for item in auto["items"] if item["status"]=="Set aside")
    run = read(base/"autonomous"/"state.json",base).get("items",{})
    workstreams={"S":"Stabilization","F":"Footage analysis","C":"Shorts and publishing",
                 "L":"Style DNA","M":"Media management","A":"Local AI","U":"Script and audio","R":"Reliability"}
    working = [{"id":item["id"],"stage":item["status"],"workstream":workstreams.get(item["child"][:1],"Studio"),
                "elapsed_seconds":max(0,now-run.get(item["id"],{}).get("started_at",now))}
               for item in auto["items"] if auto.get("running")
               and item["status"] in {"Preparing","Running","Reviewing"}]
    from .discovery import POLICY as development_lane
    from .rolling_policy import BATCH as standing_scopes
    standing = [item for item in auto["items"] if item["id"] in standing_scopes]
    derived = [item for item in auto["items"] if item.get("lane")==development_lane]
    batch = standing or derived or auto["items"]
    available = Counter(item["status"] for item in batch)
    outcomes = {"Checkpointed", "Set aside", "Already satisfied"}
    progress = {"finished":sum(available.get(state,0) for state in outcomes),
                "completed":available.get("Checkpointed",0), "parked":available.get("Set aside",0),
                "scoped":len(batch),"eligible":available.get("Ready",0)}
    rank = {task["id"]:task["updated"] for task in tasks}
    history = [
        {"id":item["id"],"status":item["status"],"commit":item["commit"],"title":item["title"],
         "at":rank.get("auto-"+item["id"].lower().replace(".","-"))}
        for item in auto["items"] if item["status"] in outcomes
    ]
    history.sort(key=lambda item:item["at"] or 0,reverse=True)
    for row in history:
        if row["status"] != "Set aside" or not identifier(row["id"]):
            continue
        failure = read(base/"autonomous"/(row["id"]+"-escalation.json"),base)
        reason = failure.get("reason","")
        # Keep model text, logs, source and paths out of the remote response.
        categories = (
            ("Local review", "Local review did not approve the patch"),
            ("Sandbox", "Docker validation did not pass"),
            ("Resource", "Insufficient resources or worker availability"),
            ("Prepared", "The prepared scope no longer matched its baseline"),
        )
        row["failure"] = next((label for prefix,label in categories if isinstance(reason,str)
                               and reason.startswith(prefix)), "Requires local review")
    worker_status = last_session.get("status")
    idle_messages = {"Waiting for eligible work":"Waiting for eligible work",
                     "Waiting for resources":"Waiting for CPU, memory or disk headroom",
                     "Waiting for another local worker":"Waiting for the current local job",
                     "Standing policy approval required":"Waiting for an authorized scope",
                     "Starting":"Starting and checking Docker isolation"}
    audit = read(base/"autonomous-roadmap-audit.json",base).get("implementation",{})
    auto["reviewed_coverage"] = audit.get("counts",{})
    available_work = auto.get("availability",{})
    if worker_status == "Waiting for eligible work":
        if available_work.get("Source anchor pending"):
            idle_messages[worker_status] = "Waiting for reviewed source anchors"
        elif available_work.get("Technical prerequisite"):
            idle_messages[worker_status] = "Waiting for technical prerequisites; see Queue blockers"
        else:
            idle_messages[worker_status] = "Reviewed implementation scopes are exhausted"
    elif worker_status == "Waiting for local Ollama models":
        idle_messages[worker_status] = "Waiting for a compatible installed local Ollama model"
    published = read(base/"monitor-public-checkpoints.json",base).get("commits", [])
    safe_public = [commit for commit in published[:12] if isinstance(commit,str)
                   and re.fullmatch(r"[a-f0-9]{40}",commit)] if isinstance(published,list) else []
    return {"updated":now,"paused":queue.state["paused"],"public_checkpoints":safe_public,"session":{
             "status":"Paused" if queue.state["paused"] and not any(s.get("mode")=="review" for s in live)
             else "Active" if active or working or any(s.get("status")=="Running" for s in live)
             else "Idle" if live else "Watcher offline",
             "runtime_seconds":max(0,(now if live else int(last_session.get("heartbeat",now)))
                                   -int(last_session.get("started",now))) if last_session else None,
             "last_activity":last_activity or None,"watcher_online":any(s.get("mode") in {"watcher","autonomous"} for s in live)},
            "worker_detail":idle_messages.get(worker_status,"Worker is between tasks") if live and not active
                            and not queue.state["paused"] else "",
            "queue_progress":progress,"history":history,"development_active":working,
            "model_performance":[{"name":name,**values} for name,values in sorted(models.items())],
            "implementation_benchmark":{"inference_seconds":round(model_work["seconds"],1),
                                        "attempts":model_work["attempts"],"passed":model_work["passed"]},
            "autonomous":auto,"ready":ready,"review_remaining":len(set(SCOPES)-set(review.get("items",{}))) if review else 0,
            "roadmap":roadmap,"counts":dict(Counter(item["status"] for item in roadmap)),
            "expansion":groups,"resources":metrics,"ollama":llm,"dependencies":dependencies,"active":active[:8],
            "events":events[:12],"tasks":tasks[:30],"checkpoints":checkpoints,
            "escalations":list({item["id"]:item for item in escalations}.values())[:15]}
