import argparse
import hashlib
from zipfile import BadZipFile
import json
from pathlib import Path
import subprocess
import sys
import time

from . import __version__, autonomous, autonomous_policy, batch, dashboard, expansion, feature_workstream, notifications, review_batch, telemetry
from .provider import Ollama
from .roadmap import Queue, load_catalog
from .sandbox import Docker, engine_for
from .repository import git
from .resources import lock
from .tasks import run, rollback, write_json


def main():
    parser = argparse.ArgumentParser(description="Sc0rDev: local patch proposals with bounded validation")
    parser.add_argument("--version",action="version",version=__version__)
    parser.add_argument("--config",type=Path,default=Path(__file__).resolve().parents[1]/"sc0rdev.example.json")
    parser.add_argument("--state",type=Path,default=Path(__file__).resolve().parents[1]/"runs")
    subs = parser.add_subparsers(dest="action",required=True)
    subs.add_parser("models")
    for lane in ("audio","style"):
        feature = subs.add_parser(lane+"-workstream")
        feature.add_argument("--repo",type=Path,required=True)
        feature.add_argument("--watch",action="store_true")
    auto = subs.add_parser("autonomous")
    auto.add_argument("operation",choices=("plan","authorize-policy","authorize-standing","record-readiness","start"))
    auto.add_argument("--repo",type=Path)
    auto.add_argument("--watch",action="store_true")
    auto.add_argument("--baseline")
    auto.add_argument("--evidence",type=Path)
    review = subs.add_parser("review-batch")
    review.add_argument("operation",choices=("prepare","authorize","run"))
    review.add_argument("--repo",type=Path,required=True)
    monitor = subs.add_parser("dashboard")
    monitor.add_argument("--port",type=int,default=8766)
    monitor.add_argument("--remote-controls",action="store_true",help="Opt in to authenticated pause and resume")
    discord = subs.add_parser("discord-notify")
    discord.add_argument("--watch",action="store_true")
    work = subs.add_parser("run")
    work.add_argument("--repo",required=True,type=Path)
    work.add_argument("--task",required=True,type=Path)
    work.add_argument("--trust-baseline",action="store_true")
    work.add_argument("--isolated",action="store_true",help="Require live isolation and run checks in Docker")
    subs.add_parser("sandbox-check")
    web = subs.add_parser("browser-check")
    web.add_argument("--repo",type=Path,required=True)
    queue = subs.add_parser("queue").add_subparsers(dest="queue_action",required=True)
    queue.add_parser("import").add_argument("archive",type=Path)
    queue.add_parser("plan",help="Explain imported proposal readiness without changing the queue")
    hold = queue.add_parser("hold-release",help="Record a release blocker without changing roadmap verification")
    hold.add_argument("key")
    hold.add_argument("--reason",required=True)
    for name in ("status","pause","resume"):
        queue.add_parser(name)
    for name in ("authorize","verify","run"):
        command = queue.add_parser(name)
        command.add_argument("--repo",type=Path,required=True)
        if name != "run":
            command.add_argument("key")
        if name == "authorize":
            command.add_argument("--task",type=Path,required=True)
            command.add_argument("--local-only",action="store_true",help="Authorize an isolated UI proposal while a release hold is active")
            command.add_argument("--revision-note",help="Record why the previous unapproved local proposal was rejected")
        elif name == "verify":
            command.add_argument("--revision",required=True)
            command.add_argument("--evidence",required=True,help="Owner review note with test evidence")
        else:
            command.add_argument("--limit",type=int,default=1)
            command.add_argument("--standing",action="store_true",help="Process the standing low-risk S01 batch")
            command.add_argument("--watch",action="store_true",help="Wait for future approvals between sequential runs")
            command.add_argument("--interval",type=int,default=30,help="Seconds between queue checks in watch mode")
    for name in ("status","rollback","approve"):
        item = subs.add_parser(name)
        item.add_argument("id")
    args = parser.parse_args()
    try:
        cfg = json.loads(args.config.read_text(encoding="utf-8"))
        if not 5 <= cfg["timeout_seconds"] <= 900 or not 2048 <= cfg["context_tokens"] <= 32768:
            raise ValueError("Timeout must be 5ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Å“900 seconds and context 2,048ÃƒÂ¢Ã¢â€šÂ¬Ã¢â‚¬Å“32,768 tokens")
        if args.action == "models":
            provider = Ollama(cfg["endpoint"],cfg["timeout_seconds"],cfg["context_tokens"])
            print(json.dumps({name:round(item["size"]/1e9,2) for name,item in provider.models().items()},indent=2))
            return 0
        base = args.state.resolve()
        if args.action in {"audio-workstream","style-workstream"}:
            feature_workstream.watch(args.repo,base,cfg,follow=args.watch,lane=args.action.split("-")[0])
            return 0
        if args.action == "autonomous":
            if args.operation == "plan":
                result = autonomous_policy.plan(base)
            elif args.operation == "authorize-policy":
                with lock():
                    result = autonomous.authorize(base)
            elif args.operation == "authorize-standing":
                with lock():
                    result = autonomous.authorize_standing(base)
            elif args.operation == "record-readiness":
                if not (args.repo and args.baseline and args.evidence):
                    raise ValueError("Supply the repository, integrated baseline, and S01 validation evidence")
                with lock():
                    result = autonomous.record_readiness(args.repo.resolve(),base,args.baseline,
                                                         json.loads(args.evidence.read_text(encoding="utf8")))
            else:
                if args.repo is None:
                    raise ValueError("Select the Studio Git checkout with --repo")
                autonomous.run_loop(args.repo.resolve(),base,cfg,watch=args.watch)
                return 0
            print(json.dumps(result,indent=2,ensure_ascii=True))
            return 0
        if args.action == "review-batch":
            root = args.repo.resolve()
            with lock():
                action = {"prepare":lambda:review_batch.prepare(root,base),
                          "authorize":lambda:review_batch.authorize(root,base),
                          "run":lambda:review_batch.execute(root,base,cfg)}[args.operation]
                if args.operation == "run":
                    with telemetry.session(base,"review") as update:
                        update("Running")
                        result = action()
                else:
                    result = action()
                print(json.dumps(result,indent=2,ensure_ascii=True))
            return 0
        if args.action == "discord-notify":
            notifications.run_notifications(base,args.watch)
            return 0
        if args.action == "dashboard":
            dashboard.serve(base,args.port,cfg,controls=args.remote_controls,config_path=args.config.resolve())
            return 0
        if args.action == "browser-check":
            base.mkdir(parents=True,exist_ok=True)
            proof = base/"studio-browser.json"
            engine_for(cfg,"studio-browser").validate(args.repo.resolve(),"studio-browser",evidence=proof)
            print(json.loads(proof.read_text(encoding="utf8"))["output"])
            return 0
        if args.action == "sandbox-check":
            print(json.dumps(Docker(cfg).probe(),indent=2))
            return 0
        if args.action == "queue" and args.queue_action == "run":
            if not 5 <= args.interval <= 300:
                raise ValueError("Queue poll interval must be 5â€“300 seconds")
            previous = None
            with telemetry.session(base,"watcher") as update:
                while True:
                    with lock():
                        result = (batch.advance(args.repo,base,cfg) if args.standing
                                  else Queue(base).advance(args.repo,cfg,args.limit))
                    update(result["stop"])
                    if result != previous:
                        print(json.dumps(result,indent=2,ensure_ascii=True),flush=True)
                        previous = result
                    if not args.watch or result["stop"] in {"Escalated","Complete"}:
                        return int(result["stop"] == "Escalated")
                    if result["stop"] not in {"Checkpointed","Task set aside"}:
                        time.sleep(args.interval)
        if args.action == "queue" and args.queue_action == "plan":
            print(json.dumps(expansion.preview(base),indent=2,ensure_ascii=True))
            return 0
        if args.action == "queue" and args.queue_action == "status":
            print(json.dumps(Queue(base).status(),indent=2,ensure_ascii=True))
            return 0
        if args.action == "queue":
            with lock():
                operation = args.queue_action
                queue = Queue(base, load_catalog(args.archive) if operation == "import" else None)
                if operation in {"pause","resume"}:
                    queue.state["paused"] = operation == "pause"
                    queue.save(operation)
                elif operation == "hold-release":
                    queue.hold_release(args.key,args.reason)
                elif operation == "authorize":
                    queue.authorize(args.key,args.repo,json.loads(args.task.read_text(encoding="utf8")),
                                    local_only=args.local_only,revision_note=args.revision_note)
                elif operation == "verify":
                    queue.verify(args.key,args.repo,args.revision,args.evidence)
                result = queue.status()
                result["tasks"] = sum(item["kind"] == "task" for item in result["items"])
                result["gates"] = len(result.pop("items")) - result["tasks"]
                print(json.dumps(result,indent=2,ensure_ascii=True))
            return 0
        if args.action == "run":
            if base.is_relative_to(args.repo.resolve()):
                raise ValueError("Run storage must be outside the selected repository")
            base.mkdir(parents=True,exist_ok=True)
            with lock():
                result = run(args.repo,json.loads(args.task.read_text(encoding="utf-8")),cfg,base,args.trust_baseline,isolated=args.isolated)
        else:
            import re
            if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,48}",args.id):
                raise ValueError("Invalid task ID")
            folder = base/args.id
            state = folder/"state.json"
            result = json.loads(state.read_text(encoding="utf-8"))
            if args.action == "rollback":
                with lock():
                    rollback(folder/"worktree",folder,result["baseline"])
                    result = json.loads(state.read_text(encoding="utf-8"))
                    result["state"] = "Pending"
                    result["attempts"] = []
                    write_json(state,result)
            elif args.action == "approve":
                with lock():
                    if (base/"roadmap-state.json").is_file():
                        queue = Queue(base)
                        if any(item["run_id"] == args.id for entry in queue.entries.values()
                               for item in entry.get("review_history", [])):
                            raise ValueError("A rejected proposal cannot be approved")
                    result = json.loads(state.read_text(encoding="utf8"))
                    if result["state"] != "Awaiting approval":
                        raise ValueError("Task is not awaiting approval")
                    tree = folder/"worktree"
                    diff = git(tree,"diff","--no-ext-diff","--no-textconv")
                    saved = (folder/"changes.patch").read_text(encoding="utf-8")
                    if not saved.startswith("diff --git ") and "\ndiff --git " in saved:
                        saved = "diff --git " + saved.split("\ndiff --git ",1)[1]
                    if diff != saved:
                        raise ValueError("Worktree differs from the reviewed patch")
                    if any(not file.lower().endswith(".md") for file in result["files"]):
                        if (not result.get("isolation") or
                                result.get("patch_sha256") != hashlib.sha256(diff.encode()).hexdigest()):
                            raise ValueError("Generated code needs passing isolation evidence for the exact patch")
                    result["state"] = "Completed"
                    write_json(state,result)
        print(json.dumps(result,indent=2,ensure_ascii=True))
        return 0 if result["state"] not in {"Failed","Blocked","Deferred"} else 1
    except KeyboardInterrupt:
        return 130
    except PermissionError as exc:
        location = f" at {exc.filename}" if exc.filename else ""
        print(f"Sc0rDev: Filesystem access denied{location}. Check that the current user can access the configured path.",file=sys.stderr)
        return 2
    except (ValueError,RuntimeError,OSError,KeyError,BadZipFile,subprocess.TimeoutExpired) as exc:
        print(f"Sc0rDev: {exc}",file=sys.stderr)
        return 2

if __name__ == "__main__":
    sys.exit(main())
