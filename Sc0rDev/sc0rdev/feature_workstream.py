"""Run reviewed implementation contracts in detached worktrees for local review."""
import json
from pathlib import Path
import time

from . import repository as repo, telemetry
from .resources import LockBusy, lock
from .tasks import TERMINAL, run, validate_task, write_json

CATALOG = {"audio":("audio05-","Sc0rDev/sc0rdev/audio_workstream.json"),
           "style":("style06-","Sc0rDev/sc0rdev/style_workstream.json")}
FILES = frozenset({
    "studio/commentary.py", "studio/core.py", "studio/cut_model.py", "studio/cut_playback.py",
    "studio/draft_audio.py", "studio/draft_captions.py", "studio/workspace_render.py",
    "studio/editorial_knowledge.py","studio/style_learning.py","studio/style_import.py",
    "studio/creative_brief.py","studio/adaptive_editor.py","studio/cut_drafts.py",
})


def scopes(root, revision, lane="audio"):
    prefix,catalog=CATALOG[lane]
    rows = json.loads(repo.git(root,"show",revision+":"+catalog))
    if not isinstance(rows,list) or len(rows)>32:
        raise ValueError("Invalid audio implementation catalog")
    result = []
    seen = set()
    for stage in rows:
        key,path = stage["id"],stage["file"]
        if key in seen or not key.startswith(prefix) or path not in FILES or not set(stage["context"])<=FILES:
            raise ValueError("Audio workstream contract exceeds reviewed scope")
        seen.add(key)
        task = {"id":key,"role":"Sc0rDev","risk":"low","objective":stage["objective"],
                "requirements":["Make one focused edit. Keep caller compatibility, audio rights and protected QA."],
                "allowed":[path],"forbidden":["tests/","Sc0rDev/","tools/","desktop/","studio/server.py"],
                "context":stage["context"],"required_tests":["studio-unittest"],
                "permitted_commands":["studio-unittest"],"dependency_policy":"no changes","max_repairs":2,
                "acceptance":[{"path":path,"op":"contains","text":stage["acceptance"]}],
                "completion":["Review proposed diff after Docker tests pass."],
                "escalation":["Set aside after two repairs and continue independent stages."]}
        validate_task(task)
        body = repo.git(root,"show",revision+":"+path)
        result.append((task,stage["anchor"] in body))
    return result


def watch(root, base, config, *, follow=False, lane="audio"):
    root = root.resolve()
    base = base.resolve()
    if base.is_relative_to(root):
        raise ValueError("Keep local task state outside Studio source")
    base.mkdir(parents=True,exist_ok=True)
    revision = repo.git(root,"rev-parse","HEAD").strip()
    contracts = scopes(root,revision,lane)
    with lock(base/"feature-workstream.lock"), telemetry.session(base,"feature-workstream") as update:
        previous = None
        while True:
            if repo.git(root,"rev-parse","HEAD").strip()!=revision or repo.git(root,"status","--porcelain"):
                raise ValueError("The reviewed source checkout changed. Resume on a reviewed baseline.")
            report = {}
            for task,ready in contracts:
                path = base/task["id"]/"state.json"
                current = json.loads(path.read_text(encoding="utf8")) if path.is_file() else {}
                status = current.get("state")
                if status in TERMINAL:
                    report[task["id"]] = {"state":status,"reason":current.get("reason")}
                    continue
                if current and current.get("baseline")!=revision:
                    report[task["id"]] = {"state":"Earlier baseline needs review",
                                          "reason":"The existing task state remains on its original source revision"}
                    continue
                if not ready:
                    report[task["id"]] = {"state":"Technical prerequisite"}
                    continue
                update("Running "+task["id"])
                try:
                    with lock():
                        state = run(root,task,config,base,isolated=True,expected_revision=revision)
                    report[task["id"]] = {"state":state["state"],"reason":state.get("reason")}
                except LockBusy:
                    report[task["id"]] = {"state":"Waiting for another local worker"}
                write_json(base/"feature-review.json",report)
            write_json(base/"feature-review.json",report)
            if report!=previous:
                print(json.dumps(report,ensure_ascii=True),flush=True)
            previous = report
            if not follow:
                return report
            update("Waiting for eligible "+lane+" work")
            time.sleep(20)
